"""Jobs routes — POST/GET/LIST/DELETE /api/jobs."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from pdomain_ocr_simple_gui.auth import require_token
from pdomain_ocr_simple_gui.constants import APP_ID as _APP_ID
from pdomain_ocr_simple_gui.locations import get_locations
from pdomain_ocr_simple_gui.models import AppPrefs, ProjectSpec, ProjectStatus
from pdomain_ocr_simple_gui.output.config import (
    OutputConfig,
    OutputConfigError,
    resolve_output_dir,
    validate_output_destination,
)
from pdomain_ocr_simple_gui.routes.job_context import (
    JobServiceDependency,
    batch_stop_requested,
    job_http_errors,
)
from pdomain_ocr_simple_gui.runtime.mode import Mode, read_mode
from pdomain_ocr_simple_gui.runtime.ocr_engines import (
    is_engine_request_available,
    resolve_engine_language,
)
from pdomain_ocr_simple_gui.sources import SourceError
from pdomain_ocr_simple_gui.sources.local_path import LocalPathSource
from pdomain_ocr_simple_gui.sources.uploaded_files import UploadedFilesSource
from pdomain_ocr_simple_gui.storage import (
    delete_project,
    list_projects,
    read_project,
    validate_project_id,
    write_text_atomic,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


def _jobs_meta_root() -> Path:
    """Return the root for per-job sidecar metadata files (PD_OCR_SIMPLE_GUI_JOBS_META_ROOT)."""
    root = get_locations().jobs_root
    root.mkdir(parents=True, exist_ok=True)
    return root


def _write_job_meta(job_id: str, output_mode: str) -> None:
    """Persist a small output_mode sidecar JSON for job_id."""
    meta_dir = _jobs_meta_root() / job_id
    meta_dir.mkdir(parents=True, exist_ok=True)
    # Atomic publish — _read_job_meta_output_mode swallows parse errors, so a
    # torn truncate-in-place write would silently degrade to mode=None.
    write_text_atomic(meta_dir / "output_mode.json", json.dumps({"mode": output_mode}))


def _read_job_meta_output_mode(job_id: str) -> str | None:
    """Read the persisted output_mode for job_id, returning None if absent."""
    meta_file = _jobs_meta_root() / job_id / "output_mode.json"
    if not meta_file.exists():
        return None
    try:
        data = cast("object", json.loads(meta_file.read_text(encoding="utf-8")))
        if isinstance(data, dict):
            typed_data = cast("dict[str, object]", data)
            mode = typed_data.get("mode")
            if mode is not None:
                return str(mode)
    except Exception:  # sidecar read is best-effort; pass is intentional
        logger.exception(
            "Failed to read output_mode sidecar; returning None",
            extra={"context": f"meta_file={meta_file!r}"},
        )
    return None


def _managed_output_root() -> Path:
    """Return the server-managed output root directory (PD_OCR_SIMPLE_GUI_OUTPUT_ROOT)."""
    root = get_locations().outputs_root
    root.mkdir(parents=True, exist_ok=True)
    return root


def _upload_root() -> Path:
    """Return the upload staging root directory (PD_OCR_SIMPLE_GUI_UPLOAD_ROOT)."""
    root = get_locations().uploads_root
    root.mkdir(parents=True, exist_ok=True)
    return root


class CreateJobRequest(BaseModel):
    """Request body for POST /api/jobs.

    Accepts either source_path (local-mode folder/image/zip) or upload_id
    (from POST /api/uploads). At least one must be provided.

    The output field controls where OCR results land. When omitted, output_dir
    is used directly (legacy behaviour preserved for backward compatibility).
    """

    name: str = ""
    # Source — one of:
    source_path: str = ""
    upload_id: str = ""
    # Output location — optional; when absent, output_dir is used directly.
    output_dir: str = ""
    output: OutputConfig | None = None
    # Job options:
    engine: Literal["doctr", "tesseract"] = "doctr"
    language: str = "en"
    # NOTE: no save_json / combined_txt knob — sidecars + combined.txt are
    # always written (B-HOME-011 cleanup). A stale save_json/combined_txt in a
    # POST body is simply ignored (extra fields ignored by default).
    # Post-OCR text normalization toggles (mirrors pdomain-ocr-cli flags)
    straight_quotes: bool = True
    em_dash_to_double_hyphen: bool = True
    # Reorganize-page knob (illustration block emission)
    emit_illustration_placeholders: bool = False
    # Device choice: "auto" (detection), "cpu", or "gpu".
    device: Literal["auto", "cpu", "gpu"] = "auto"
    # Pages per batch; None/absent = use default (8).
    batch_pages: int | None = None


def _build_source_and_flags(body: CreateJobRequest, mode: Mode) -> tuple[str, bool]:
    """Resolve the source directory and source_is_folder flag.

    Returns (source_dir_str, source_is_folder).
    Raises HTTPException on invalid combinations.
    """
    if body.upload_id:
        try:
            src = UploadedFilesSource(body.upload_id, root=_upload_root())
            materialized = src.materialize()
        except SourceError as exc:
            raise HTTPException(status_code=400, detail=f"source: {exc}") from exc
        # Uploads are never "next to source" folders
        return str(materialized), False

    if not body.source_path:
        raise HTTPException(status_code=400, detail="must supply source_path or upload_id")
    if mode is Mode.MANAGED:
        raise HTTPException(status_code=400, detail="source_path is local-mode only")

    path = Path(body.source_path)
    try:
        src = LocalPathSource(path)
        materialized = src.materialize()
    except SourceError as exc:
        raise HTTPException(status_code=400, detail=f"source: {exc}") from exc
    return str(materialized), path.is_dir()


@router.post(
    "",
    status_code=202,
    response_model=dict[str, str],
    responses={429: {"description": "All batch OCR slots are busy"}},
    dependencies=[Depends(require_token)],
)
async def create_job(
    body: CreateJobRequest,
    background_tasks: BackgroundTasks,
    request: Request,
    jobs: JobServiceDependency,
) -> dict[str, str]:
    """Create a new OCR project and enqueue it.

    Accepts either source_path (local mode) or upload_id. Output destination
    is controlled by the output field (OutputConfig); when absent, output_dir
    is used directly for backward compatibility.
    """
    project_id = str(uuid.uuid4())

    async def prepare() -> ProjectSpec:
        mode = read_mode()
        now = datetime.now(UTC)
        # The first DocTR check imports torch, which took 52 s on a cold
        # Windows start; keep it off the event loop.
        engine_available, engine_reason = await asyncio.to_thread(
            is_engine_request_available,
            body.engine,
            body.language,
        )
        if not engine_available:
            raise HTTPException(status_code=400, detail=f"engine: {engine_reason}")
        resolved_language = resolve_engine_language(body.engine, body.language)

        if body.output is not None:
            # New path: resolve source via Source adapter, then resolve output via OutputConfig.
            source_dir_str, source_is_folder = _build_source_and_flags(body, mode)
            try:
                output_path = resolve_output_dir(
                    body.output,
                    mode=mode,
                    source_dir=Path(source_dir_str),
                    managed_root=get_locations().outputs_root,
                    job_id=project_id,
                    source_is_folder=source_is_folder,
                )
            except OutputConfigError as exc:
                raise HTTPException(status_code=400, detail=f"output: {exc}") from exc
            resolved_output_dir = str(output_path)
            resolved_source_path = source_dir_str
            _write_job_meta(project_id, body.output.mode)
        else:
            # Legacy path: source_path and output_dir are used as-is.
            resolved_source_path = body.source_path
            try:
                if body.output_dir:
                    validate_output_destination(Path(body.output_dir))
                resolved_output_dir = body.output_dir
            except OutputConfigError as exc:
                raise HTTPException(status_code=400, detail=f"output: {exc}") from exc

        return ProjectSpec(
            project_id=project_id,
            name=body.name,
            source_path=resolved_source_path,
            output_dir=resolved_output_dir,
            engine=body.engine,
            language=resolved_language,
            straight_quotes=body.straight_quotes,
            em_dash_to_double_hyphen=body.em_dash_to_double_hyphen,
            emit_illustration_placeholders=body.emit_illustration_placeholders,
            device=body.device,
            batch_pages=body.batch_pages,
            created_at=now,
            last_opened_at=now,
        )

    with job_http_errors():
        await jobs.create_job(
            project_id,
            prepare=prepare,
            on_queued=_add_to_recent_projects,
            schedule=background_tasks.add_task,
            stop_requested=batch_stop_requested(request),
        )
    return {"project_id": project_id}


@router.get("", response_model=list[ProjectStatus], dependencies=[Depends(require_token)])
async def list_jobs() -> list[ProjectStatus]:
    """Return all projects as a list of ProjectStatus enriched with name and output_dir."""
    projects = list_projects()
    return [
        status.model_copy(update={"name": spec.name, "output_dir": spec.output_dir})
        for spec, status in projects
    ]


@router.get("/{project_id}", response_model=ProjectStatus, dependencies=[Depends(require_token)])
async def get_job(project_id: str) -> ProjectStatus:
    """Return ProjectStatus enriched with name, output_dir, and output_mode from sidecar."""
    try:
        validate_project_id(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        spec, status = read_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Project not found") from exc
    output_mode = _read_job_meta_output_mode(project_id)
    update: dict[str, object] = {"name": spec.name, "output_dir": spec.output_dir}
    if output_mode is not None:
        update["output_mode"] = output_mode
    return status.model_copy(update=update)


def _delete_job_meta(job_id: str) -> None:
    """Remove the per-job meta sidecar dir (<JOBS_META_ROOT>/<id>/). Best-effort.

    Without this, deleting a job left the output_mode sidecar orphaned
    (B-RESULTS-014).
    """
    import shutil

    meta_dir = _jobs_meta_root() / job_id
    if meta_dir.exists():
        shutil.rmtree(meta_dir, ignore_errors=True)


def _delete_output_mirror(project_id: str, output_dir: str, output_mode: str | None) -> None:
    """Remove a verified app-managed output mirror. Best-effort."""
    import shutil

    if output_mode != "managed" or not output_dir:
        return

    managed_root = _managed_output_root()
    mirror = Path(output_dir)
    expected_mirror = managed_root / project_id
    if (
        managed_root.is_symlink()
        or expected_mirror.is_symlink()
        or mirror.is_symlink()
        or not mirror.is_dir()
    ):
        return

    try:
        managed_root_resolved = managed_root.resolve(strict=True)
        mirror_resolved = mirror.resolve(strict=True)
        expected_mirror_resolved = expected_mirror.resolve(strict=True)
    except OSError:
        return

    if (
        mirror_resolved != expected_mirror_resolved
        or mirror_resolved == managed_root_resolved
        or managed_root_resolved not in mirror_resolved.parents
    ):
        return
    shutil.rmtree(mirror, ignore_errors=True)


@router.delete("/{project_id}", response_class=Response, dependencies=[Depends(require_token)])
async def delete_job(project_id: str) -> Response:
    """Delete a project. Returns 200 if it existed, 204 if it didn't.

    Removes ALL on-disk artifacts for the job: the canonical project dir, the
    user-visible output mirror (spec.output_dir), and the per-job meta sidecar
    (<JOBS_META_ROOT>/<id>/). Previously only the canonical dir was removed,
    leaving the mirror + meta orphaned so a deleted job's ZIP still downloaded
    (B-RESULTS-014). ResultsPage has no delete control; the shared AppShell jobs
    dock owns the current delete affordance (docs/context/intent-map.md).
    """
    from pdomain_ocr_simple_gui.storage import get_project_dir

    try:
        validate_project_id(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    proj_dir = get_project_dir(project_id)
    if not proj_dir.exists():
        return Response(status_code=204)

    # Read the spec and mode before rmtree removes the project and its sidecar.
    output_dir = ""
    output_mode: str | None = None
    try:
        spec, _ = read_project(project_id)
        output_dir = spec.output_dir
        output_mode = _read_job_meta_output_mode(project_id)
    except FileNotFoundError:
        # No readable spec — canonical dir exists but project.json is gone;
        # we can still remove the canonical dir + meta below.
        logger.warning(
            "delete_job: project dir present but project.json unreadable; output mirror cannot be located",
            extra={"context": f"project_id={project_id!r}"},
        )

    # Remove from recent_projects in prefs (best-effort)
    await _remove_from_recent_projects(project_id)
    delete_project(project_id)
    _delete_output_mirror(project_id, output_dir, output_mode)
    _delete_job_meta(project_id)
    return Response(status_code=200, content='{"status": "deleted"}', media_type="application/json")


@router.post(
    "/{project_id}/rerun",
    status_code=202,
    response_model=dict[str, str],
    responses={
        409: {"description": "OCR is already in progress for this project"},
        429: {"description": "All batch OCR slots are busy"},
    },
    dependencies=[Depends(require_token)],
)
async def rerun_job(
    project_id: str,
    background_tasks: BackgroundTasks,
    request: Request,
    jobs: JobServiceDependency,
) -> dict[str, str]:
    """Queue a full project rerun."""
    with job_http_errors():
        status = jobs.rerun_job(
            project_id,
            background_tasks.add_task,
            stop_requested=batch_stop_requested(request),
        )
    return {"project_id": project_id, "state": status.state}


async def _remove_from_recent_projects(project_id: str) -> None:
    """Remove project_id from prefs recent_projects (best-effort, no-op on error).

    Uses asyncio.to_thread for the blocking filelock operations so the
    asyncio event loop is not stalled while the prefs lock is held.
    """
    try:
        from pdomain_ocr_simple_gui.app import get_prefs_adapter

        adapter = get_prefs_adapter()
        if adapter is None:
            return
        prefs_data = await asyncio.to_thread(adapter.read)
        raw = prefs_data.apps.get(_APP_ID, {})
        prefs = AppPrefs.model_validate(raw) if raw else AppPrefs()
        prefs.recent_projects = [p for p in prefs.recent_projects if p.get("project_id") != project_id]
        await asyncio.to_thread(adapter.write_app, _APP_ID, prefs.model_dump())
    except Exception:  # recent-projects prefs update is best-effort
        logger.exception(
            "Failed to remove project from recent-projects prefs",
            extra={"context": f"project_id={project_id!r}"},
        )


async def _add_to_recent_projects(spec: ProjectSpec, status: ProjectStatus) -> None:
    """Add a created project to prefs recent_projects (best-effort, no-op on error).

    Uses asyncio.to_thread for the blocking filelock operations so the
    asyncio event loop is not stalled while the prefs lock is held.
    """
    try:
        from pdomain_ocr_simple_gui.app import get_prefs_adapter

        adapter = get_prefs_adapter()
        if adapter is None:
            return

        prefs_data = await asyncio.to_thread(adapter.read)
        raw = prefs_data.apps.get(_APP_ID, {})
        prefs = AppPrefs.model_validate(raw) if raw else AppPrefs()
        entry: dict[str, object] = {
            "project_id": spec.project_id,
            "name": spec.name,
            "source_path": spec.source_path,
            "output_dir": spec.output_dir,
            "last_opened_at": spec.last_opened_at.isoformat(),
            "page_count": status.page_count,
            "engine": spec.engine,
            "status": status.state,
        }
        prefs.recent_projects = [
            entry,
            *[
                project
                for project in prefs.recent_projects
                if project.get("project_id") != spec.project_id
                and project.get("source_path") != spec.source_path
            ],
        ][:10]
        await asyncio.to_thread(adapter.write_app, _APP_ID, prefs.model_dump())
    except Exception:  # recent-projects prefs update is best-effort
        logger.exception(
            "Failed to add project to recent-projects prefs",
            extra={"context": f"project_id={spec.project_id!r}"},
        )
