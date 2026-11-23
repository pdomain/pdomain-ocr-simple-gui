"""Admit OCR work and coordinate runs for each project."""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING, final

from pdomain_ocr_simple_gui import job_status, storage
from pdomain_ocr_simple_gui.layout_pass import LayoutSession
from pdomain_ocr_simple_gui.models import PageResult
from pdomain_ocr_simple_gui.pipeline import (
    NO_IMAGES_ERROR,
    batch_timeout_s,
    collect_images,
    first_page_dict,
    process_ocr_page,
    resolve_device,
    run_project,
)
from pdomain_ocr_simple_gui.runtime.ocr_engines import (
    is_engine_request_available,
    resolve_engine_language,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from typing import Literal

    from pdomain_ops.gpu import LocalStageDispatcher

    from pdomain_ocr_simple_gui.models import ProjectSpec, ProjectStatus

logger = logging.getLogger(__name__)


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


async def _ignore_progress(_status: ProjectStatus) -> None:
    pass


@final
class JobService:
    """Keep one OCR run per project on the app event loop."""

    def __init__(self, get_dispatcher: Callable[[], LocalStageDispatcher | None], max_batches: int) -> None:
        self._get_dispatcher = get_dispatcher
        self._max_batches = max_batches
        self._active_projects: set[str] = set()
        self._active_batches = 0

    def _check_available(self, project_id: str) -> None:
        if project_id in self._active_projects:
            raise JobConflictError("OCR is already in progress for this project")

    def _reserve_batch(self, project_id: str) -> None:
        self._check_available(project_id)
        if self._active_batches >= self._max_batches:
            raise BatchCapacityError("Too many concurrent jobs; try again later")
        self._active_projects.add(project_id)
        self._active_batches += 1

    def _release_batch(self, project_id: str) -> None:
        self._active_projects.remove(project_id)
        self._active_batches -= 1

    def _read_project(self, project_id: str) -> tuple[ProjectSpec, ProjectStatus]:
        try:
            storage.validate_project_id(project_id)
        except ValueError as exc:
            raise JobInputError(str(exc)) from exc
        self._check_available(project_id)
        try:
            return storage.read_project(project_id)
        except FileNotFoundError as exc:
            raise JobNotFoundError("Project not found") from exc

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
        spec, previous = self._read_project(project_id)
        status = job_status.queued_status(spec, previous)
        self._reserve_batch(project_id)
        try:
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
        async def run() -> None:
            try:
                await self._run_batch(spec, stop_requested)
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
        spec, status = self._read_project(project_id)
        page = next((page for page in status.pages if page.page_idx == page_idx), None)
        if page is None:
            raise JobNotFoundError("Page not found")
        job_status.validate_page_rerun(status)
        source = Path(spec.source_path)
        image = source if source.is_file() else source / page.page_name
        if not image.exists():
            raise JobNotFoundError("Image file not found")

        self._active_projects.add(project_id)
        try:
            return await self._run_page(spec, page, image, engine or spec.engine)
        finally:
            self._active_projects.remove(project_id)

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
            effective_text = text
            with suppress(FileNotFoundError):
                edit = storage.read_page_sidecar(spec, page_idx).get("edited_text")
                if isinstance(edit, str):
                    sidecar["edited_text"] = edit
                    effective_text = edit
            storage.write_page_sidecar(spec, page_idx, sidecar)
            storage.write_txt(spec, page_idx, effective_text)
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
