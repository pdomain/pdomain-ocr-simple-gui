"""Admit OCR work and coordinate runs for each project."""

from __future__ import annotations

import asyncio
import errno
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import TYPE_CHECKING, final

from pdomain_ocr_simple_gui import storage
from pdomain_ocr_simple_gui.jobs import job_status
from pdomain_ocr_simple_gui.jobs.job_ownership import (
    LOCK_NAME,
    claim_abandoned_job,
    claim_job,
    is_claimed,
    release_job,
)
from pdomain_ocr_simple_gui.jobs.layout_pass import LayoutSession
from pdomain_ocr_simple_gui.jobs.pipeline import (
    NO_IMAGES_ERROR,
    batch_timeout_s,
    collect_images,
    first_page_dict,
    process_ocr_page,
    resolve_device,
    run_project,
)
from pdomain_ocr_simple_gui.models import PageResult
from pdomain_ocr_simple_gui.runtime.ocr_engines import (
    is_engine_request_available,
    resolve_engine_language,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from typing import Literal

    from filelock import FileLock
    from pdomain_ops.gpu import LocalStageDispatcher

    from pdomain_ocr_simple_gui.models import ProjectSpec, ProjectStatus

logger = logging.getLogger("pdomain_ocr_simple_gui.job_service")


class JobConflictError(RuntimeError):
    """A project already has a reserved OCR run."""


class BatchCapacityError(RuntimeError):
    """All batch slots are reserved."""


class JobInputError(ValueError):
    """The requested OCR operation has invalid input."""


class JobNotFoundError(LookupError):
    """A requested project, page, or source is missing."""


def batch_capacity() -> int:
    """Read the full-job concurrency limit."""
    try:
        return max(0, int(os.environ.get("PDOMAIN_MAX_CONCURRENT_JOBS", "3")))
    except ValueError:
        return 3


class JobStorageError(RuntimeError):
    """The job folder cannot be locked or changed."""


_NO_LOCK_ERRORS = frozenset({errno.ENOSYS, errno.ENOLCK, errno.EOPNOTSUPP, errno.ENOTSUP})
_OTHER_COPY_RUNS = "Another copy of the app is running this job"


def _refuse_unfinished(status: ProjectStatus) -> None:
    if status.state in job_status.UNFINISHED_STATES:
        raise JobConflictError(
            _OTHER_COPY_RUNS
            if status.run_lock
            else "Version 0.5.7 or earlier started this job and may still be running it"
        )


async def _ignore_progress(_status: ProjectStatus) -> None:
    pass


@final
@dataclass
class _ActiveRun:
    """One reserved run, with the stop signal of a full run."""

    stop: Event | None = None
    lock: FileLock | None = None


@final
class JobService:
    """Keep one OCR run per project on the app event loop."""

    def __init__(self, get_dispatcher: Callable[[], LocalStageDispatcher | None], max_batches: int) -> None:
        self._get_dispatcher = get_dispatcher
        self._max_batches = max_batches
        self._active: dict[str, _ActiveRun] = {}
        self._active_batches = 0

    def _check_available(self, project_id: str) -> None:
        if project_id in self._active:
            raise JobConflictError("OCR is already in progress for this project")

    def _reserve_batch(self, project_id: str) -> None:
        self._check_available(project_id)
        if self._active_batches >= self._max_batches:
            raise BatchCapacityError("Too many concurrent jobs; try again later")
        self._active[project_id] = _ActiveRun(stop=Event())
        self._active_batches += 1

    def _release_batch(self, project_id: str) -> None:
        self._release(project_id)
        self._active_batches -= 1

    def _claim(self, project_id: str) -> None:
        """Lock a reserved project against other copies of the app."""
        try:
            lock = claim_job(project_id)
        except OSError as exc:
            folder = storage.get_projects_root()
            reason = f"The app cannot lock this job in {folder}: {exc.strerror or exc}."
            if exc.errno in _NO_LOCK_ERRORS:
                reason = (
                    f"The drive of {folder} does not support file locks. Choose another folder in Settings."
                )
            raise JobStorageError(reason) from exc
        if lock is None:
            raise JobConflictError(_OTHER_COPY_RUNS)
        self._active[project_id].lock = lock

    def _claim_finished(self, project_id: str) -> tuple[ProjectSpec, ProjectStatus]:
        """Lock a reserved project, then read it again: another copy may have changed it."""
        self._claim(project_id)
        try:
            spec, status = storage.read_project(project_id)
        except FileNotFoundError as exc:
            raise JobNotFoundError("Project not found") from exc
        _refuse_unfinished(status)
        return spec, status

    def _release(self, project_id: str) -> None:
        run = self._active.pop(project_id)
        if run.lock is not None:
            release_job(run.lock)

    def _view(self, spec: ProjectSpec, status: ProjectStatus) -> tuple[ProjectSpec, ProjectStatus]:
        """Fail a job whose owner is gone, and add what this copy can do with it."""
        if status.state not in job_status.UNFINISHED_STATES:
            return spec, status
        run = self._active.get(spec.project_id)
        if run is not None:
            return spec, status.model_copy(
                update={
                    "can_cancel": run.stop is not None,
                    "cancel_requested": run.stop is not None and run.stop.is_set(),
                }
            )
        if not status.run_lock:
            # A version without locks wrote this status and can still be running the job.
            left = not is_claimed(spec.project_id)
            return spec, status.model_copy(update={"left_by_old_version": left})
        lock = claim_abandoned_job(spec.project_id)
        if lock is None:
            return spec, status
        try:
            # The owner can have finished between the read and the claim.
            spec, status = storage.read_project(spec.project_id)
            if status.state in job_status.UNFINISHED_STATES and status.run_lock:
                logger.warning("Job %s was left unfinished by an app that stopped", spec.project_id)
                status = job_status.fail_abandoned(spec, status)
        except (OSError, ValueError):
            logger.exception("Could not settle unfinished job %s", spec.project_id)
        finally:
            release_job(lock)
        return spec, status

    def get(self, project_id: str) -> tuple[ProjectSpec, ProjectStatus]:
        """Read one job; raises FileNotFoundError when it is missing."""
        return self._view(*storage.read_project(project_id))

    def list_all(self) -> list[tuple[ProjectSpec, ProjectStatus]]:
        """Read every job."""
        return [self._view(spec, status) for spec, status in storage.list_projects()]

    def delete_job(self, project_id: str, *, old_version_closed: bool = False) -> ProjectSpec | None:
        """Delete the files of a job that no copy is running, and return its spec.

        An unfinished job of v0.5.7 or earlier needs the user's word that this
        version is closed, because that version holds no lock.
        A folder that holds no job is cleared too, and returns ``None``.
        """
        self._validate_id(project_id)
        self._check_available(project_id)
        if not storage.get_project_dir(project_id).is_dir():
            raise JobNotFoundError("Project not found")
        # Check before locking too, so that a refusal leaves no lock file.
        spec = self._read_deletable(project_id, old_version_closed)
        self._active[project_id] = _ActiveRun()
        try:
            self._claim(project_id)
            if self._read_deletable(project_id, old_version_closed) is None and spec is not None:
                raise JobNotFoundError("Project not found")
            try:
                storage.delete_project(project_id, keep=LOCK_NAME)
            except OSError as exc:
                raise JobStorageError(
                    f"Some files are still there: {exc.strerror or exc}. Close programs that use them, then try again."
                ) from exc
        finally:
            # This also removes the lock file and the folder.
            self._release(project_id)
        return spec

    @staticmethod
    def _read_deletable(project_id: str, old_version_closed: bool) -> ProjectSpec | None:
        try:
            spec, status = storage.read_project(project_id)
        except FileNotFoundError:
            return None
        # With a mark, the lock tells whether the job is still running.
        if not status.run_lock and not old_version_closed:
            _refuse_unfinished(status)
        return spec

    @staticmethod
    def _validate_id(project_id: str) -> None:
        try:
            storage.validate_project_id(project_id)
        except ValueError as exc:
            raise JobInputError(str(exc)) from exc

    def cancel_job(self, project_id: str) -> None:
        """Ask a full run to stop after the pages it is reading now."""
        self._validate_id(project_id)
        try:
            _, status = self.get(project_id)
        except FileNotFoundError as exc:
            raise JobNotFoundError("Project not found") from exc
        run = self._active.get(project_id)
        if run is not None and run.stop is not None:
            run.stop.set()
        elif run is not None:
            raise JobConflictError("A single-page run cannot be cancelled")
        else:
            _refuse_unfinished(status)
            raise JobConflictError("This job is not running")

    def _read_finished(self, project_id: str) -> tuple[ProjectSpec, ProjectStatus]:
        """Read a job that a new run may change. Refuse others before any file is written."""
        self._validate_id(project_id)
        self._check_available(project_id)
        try:
            spec, status = self.get(project_id)
        except FileNotFoundError as exc:
            raise JobNotFoundError("Project not found") from exc
        _refuse_unfinished(status)
        return spec, status

    def _dispatcher(self) -> LocalStageDispatcher:
        dispatcher = self._get_dispatcher()
        if dispatcher is not None:
            return dispatcher
        from pdomain_ops.gpu import LocalStageDispatcher

        return LocalStageDispatcher()

    async def create_job(
        self,
        project_id: str,
        *,
        prepare: Callable[[], Awaitable[ProjectSpec]],
        on_queued: Callable[[ProjectSpec, ProjectStatus], Awaitable[None]],
        schedule: Callable[[Callable[[], Awaitable[None]]], None],
        stop_requested: Callable[[], bool] | None = None,
    ) -> None:
        """Reserve a batch slot before preparing a new job."""
        self._reserve_batch(project_id)
        try:
            spec = await prepare()
            status = job_status.queued_status(spec)
            self._claim(project_id)
            storage.write_project(spec, status)
            try:
                await on_queued(spec, status)
                self._schedule_batch(spec, schedule, stop_requested)
            except (asyncio.CancelledError, Exception) as exc:
                self._record_batch_error(spec, str(exc) or "OCR job did not start")
                raise
        except BaseException:
            self._release_batch(project_id)
            raise

    def rerun_job(
        self,
        project_id: str,
        schedule: Callable[[Callable[[], Awaitable[None]]], None],
        *,
        stop_requested: Callable[[], bool] | None = None,
    ) -> ProjectStatus:
        """Queue another full run of a terminal project."""
        _ = self._read_finished(project_id)
        self._reserve_batch(project_id)
        try:
            spec, previous = self._claim_finished(project_id)
            status = job_status.queued_status(spec, previous)
            storage.write_project(spec, status)
            try:
                self._schedule_batch(spec, schedule, stop_requested)
            except Exception as exc:
                self._record_batch_error(spec, str(exc))
                raise
        except BaseException:
            self._release_batch(project_id)
            raise
        return status

    def _schedule_batch(
        self,
        spec: ProjectSpec,
        schedule: Callable[[Callable[[], Awaitable[None]]], None],
        stop_requested: Callable[[], bool] | None,
    ) -> None:
        cancelled = self._active[spec.project_id].stop

        def should_stop() -> bool:
            return (cancelled is not None and cancelled.is_set()) or (
                stop_requested is not None and stop_requested()
            )

        async def run() -> None:
            try:
                await self._run_batch(spec, should_stop)
            finally:
                self._release_batch(spec.project_id)

        schedule(run)

    async def _run_batch(
        self,
        spec: ProjectSpec,
        stop_requested: Callable[[], bool] | None,
    ) -> None:
        try:
            images = await collect_images(spec.source_path)
            job_status.seed_batch(spec, images, no_images_error=NO_IMAGES_ERROR)
            if not images:
                logger.warning("No supported images for job %s", spec.project_id)
                return
            from pdomain_ocr_simple_gui.model_download import prepare_ocr_dispatch

            dispatcher = self._dispatcher()
            revision = await prepare_ocr_dispatch(spec.engine, dispatcher)
            await run_project(
                spec,
                dispatcher,
                _ignore_progress,
                stop_requested=stop_requested,
                model_revision=revision,
            )
        except asyncio.CancelledError:
            self._record_batch_error(spec, "OCR job was interrupted")
            raise
        except Exception as exc:
            logger.exception("Background OCR failed for job %s", spec.project_id)
            self._record_batch_error(spec, str(exc))

    @staticmethod
    def _record_batch_error(spec: ProjectSpec, message: str) -> None:
        try:
            job_status.fail_batch(spec, message)
        except Exception:
            logger.exception("Could not record failed status for job %s", spec.project_id)

    async def rerun_page(
        self,
        project_id: str,
        page_idx: int,
        engine: Literal["doctr", "tesseract"] | None,
    ) -> PageResult:
        """Reserve the project for a single-page rerun and refresh its outputs."""
        spec, status = self._read_finished(project_id)
        page = next((page for page in status.pages if page.page_idx == page_idx), None)
        if page is None:
            raise JobNotFoundError("Page not found")
        source = Path(spec.source_path)
        image = source if source.is_file() else source / page.page_name
        if not image.exists():
            raise JobNotFoundError("Image file not found")

        self._active[project_id] = _ActiveRun()
        try:
            job_status.validate_page_rerun(self._claim_finished(project_id)[1])
            return await self._run_page(spec, page, image, engine or spec.engine)
        finally:
            self._release(project_id)

    async def _run_page(
        self,
        spec: ProjectSpec,
        page: PageResult,
        image: Path,
        engine: Literal["doctr", "tesseract"],
    ) -> PageResult:
        available, reason = await asyncio.to_thread(is_engine_request_available, engine, spec.language)
        if not available:
            raise JobInputError(f"engine: {reason}")
        language = resolve_engine_language(engine, spec.language)
        dispatcher = self._dispatcher()
        page_idx = page.page_idx
        running = PageResult(page_idx=page_idx, page_name=page.page_name, state="running")
        stamp = storage.scan_stamp(image.stat(), image.read_bytes())
        job_status.update_page_result(spec, running)
        try:
            from pdomain_ocr_simple_gui.model_download import prepare_ocr_dispatch

            revision = await prepare_ocr_dispatch(engine, dispatcher)
            stage = await asyncio.wait_for(
                dispatcher.run_stage(
                    "ocr",
                    f"{spec.project_id}/{page_idx}",
                    image_path=str(image),
                    engine=engine,
                    language=language,
                    device=resolve_device(spec.device),
                    **({"model_revision": revision} if revision is not None else {}),
                ),
                timeout=batch_timeout_s(),
            )
            text, sidecar = await process_ocr_page(
                first_page_dict(stage.metadata),
                image,
                spec=spec,
                layout_session=LayoutSession(spec.device),
            )
            _ = storage.write_page_artifacts(spec, page_idx, sidecar, text, preserve_edit=True, scan=stamp)
        except asyncio.CancelledError:
            job_status.update_page_result(
                spec,
                running.model_copy(update={"state": "failed", "error": "OCR rerun was interrupted"}),
            )
            raise
        except Exception as exc:
            logger.exception("OCR rerun failed for job %s, page %s", spec.project_id, page_idx)
            error = "OCR rerun timed out" if isinstance(exc, TimeoutError) else str(exc)
            result = running.model_copy(update={"state": "failed", "error": error})
        else:
            try:
                storage.refresh_page_outputs(spec, page_idx)
            except Exception as exc:
                job_status.update_page_result(
                    spec,
                    running.model_copy(update={"state": "failed", "error": str(exc)}),
                )
                raise
            result = running.model_copy(update={"state": "succeeded", "text_preview": text[:60]})
        job_status.update_page_result(spec, result)
        return result
