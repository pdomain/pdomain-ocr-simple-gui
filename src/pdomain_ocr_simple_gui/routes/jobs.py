"""Jobs routes — POST/GET/LIST/DELETE /api/jobs."""

from __future__ import annotations

import uuid
from functools import partial

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import Response

from pdomain_ocr_simple_gui.auth import require_token
from pdomain_ocr_simple_gui.jobs.job_creation import CreateJobRequest, prepare_job
from pdomain_ocr_simple_gui.models import ProjectStatus
from pdomain_ocr_simple_gui.output import artifacts
from pdomain_ocr_simple_gui.recent_projects import add_recent_project, remove_recent_project
from pdomain_ocr_simple_gui.routes.job_context import (
    JobServiceDependency,
    batch_stop_requested,
    job_http_errors,
)
from pdomain_ocr_simple_gui.storage import validate_project_id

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
    from pdomain_ocr_simple_gui.app import get_prefs_adapter

    project_id = str(uuid.uuid4())

    with job_http_errors():
        await jobs.create_job(
            project_id,
            prepare=partial(prepare_job, project_id, body),
            on_queued=partial(add_recent_project, get_prefs_adapter),
            schedule=background_tasks.add_task,
            stop_requested=batch_stop_requested(request),
        )
    return {"project_id": project_id}


@router.get("", response_model=list[ProjectStatus], dependencies=[Depends(require_token)])
async def list_jobs(jobs: JobServiceDependency) -> list[ProjectStatus]:
    """Return all projects as a list of ProjectStatus enriched with name and output_dir."""
    return [
        status.model_copy(update={"name": spec.name, "output_dir": spec.output_dir})
        for spec, status in jobs.list_all()
    ]


@router.get("/{project_id}", response_model=ProjectStatus, dependencies=[Depends(require_token)])
async def get_job(project_id: str, jobs: JobServiceDependency) -> ProjectStatus:
    """Return ProjectStatus enriched with name, output_dir, and output_mode from sidecar."""
    try:
        validate_project_id(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        spec, status = jobs.get(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Project not found") from exc
    output_mode = artifacts.read_job_output_mode(project_id)
    update: dict[str, object] = {"name": spec.name, "output_dir": spec.output_dir}
    if output_mode is not None:
        update["output_mode"] = output_mode
    return status.model_copy(update=update)


@router.delete(
    "/{project_id}",
    response_class=Response,
    responses={
        404: {"description": "Project not found"},
        409: {"description": "The job is still running"},
        503: {"description": "The job files cannot be locked or removed"},
    },
    dependencies=[Depends(require_token)],
)
async def delete_job(
    project_id: str, jobs: JobServiceDependency, *, old_version_closed: bool = False
) -> Response:
    """Delete the project, its managed output, and its job metadata.

    *old_version_closed* also allows a job that v0.5.7 or earlier left unfinished.
    """
    from pdomain_ocr_simple_gui.app import get_prefs_adapter

    with job_http_errors():
        spec = jobs.delete_job(project_id, old_version_closed=old_version_closed)
    # The output mirror of a folder without a readable job cannot be located.
    output_dir = "" if spec is None else spec.output_dir
    artifacts.remove_job_outputs(project_id, output_dir, artifacts.read_job_output_mode(project_id))
    await remove_recent_project(get_prefs_adapter, project_id)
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


@router.post(
    "/{project_id}/cancel",
    status_code=202,
    response_model=dict[str, str],
    responses={
        404: {"description": "Project not found"},
        409: {"description": "This copy of the app is not running the job"},
    },
    dependencies=[Depends(require_token)],
)
async def cancel_job(project_id: str, jobs: JobServiceDependency) -> dict[str, str]:
    """Stop one job after the pages it is reading now. The app keeps running."""
    with job_http_errors():
        jobs.cancel_job(project_id)
    return {"project_id": project_id}
