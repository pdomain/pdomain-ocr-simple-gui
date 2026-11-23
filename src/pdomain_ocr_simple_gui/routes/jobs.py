"""Jobs routes — POST/GET/LIST/DELETE /api/jobs."""

from __future__ import annotations

import asyncio
import logging
import uuid
from functools import partial

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import Response

from pdomain_ocr_simple_gui.auth import require_token
from pdomain_ocr_simple_gui.constants import APP_ID as _APP_ID
from pdomain_ocr_simple_gui.job_creation import CreateJobRequest, prepare_job
from pdomain_ocr_simple_gui.models import AppPrefs, ProjectSpec, ProjectStatus
from pdomain_ocr_simple_gui.output import artifacts
from pdomain_ocr_simple_gui.routes.job_context import (
    JobServiceDependency,
    batch_stop_requested,
    job_http_errors,
)
from pdomain_ocr_simple_gui.storage import (
    delete_project,
    list_projects,
    read_project,
    validate_project_id,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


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

    with job_http_errors():
        await jobs.create_job(
            project_id,
            prepare=partial(prepare_job, project_id, body),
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
    output_mode = artifacts.read_job_output_mode(project_id)
    update: dict[str, object] = {"name": spec.name, "output_dir": spec.output_dir}
    if output_mode is not None:
        update["output_mode"] = output_mode
    return status.model_copy(update=update)


@router.delete("/{project_id}", response_class=Response, dependencies=[Depends(require_token)])
async def delete_job(project_id: str) -> Response:
    """Delete the project, its managed output, and its job metadata."""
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
        output_mode = artifacts.read_job_output_mode(project_id)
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
    artifacts.remove_job_outputs(project_id, output_dir, output_mode)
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
