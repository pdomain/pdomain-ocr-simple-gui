"""Pages routes — GET/PUT/POST /api/pages."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import TYPE_CHECKING, Literal, cast

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from pdomain_ocr_simple_gui.auth import require_token
from pdomain_ocr_simple_gui.jobs.viewer_images import prepare_viewer_image, resolve_page_image
from pdomain_ocr_simple_gui.models import PageResponse, PageResult, ProjectSpec
from pdomain_ocr_simple_gui.routes.job_context import JobServiceDependency, job_http_errors
from pdomain_ocr_simple_gui.storage import (
    EDIT_SCAN_KEY,
    REPLACED_EDIT_KEY,
    UNVERIFIED_EDIT_KEY,
    read_page_sidecar,
    read_project,
    refresh_page_outputs,
    stamp_file,
    validate_project_id,
    write_page_artifacts,
)

if TYPE_CHECKING:
    from pdomain_ocr_simple_gui.jobs.pipeline import JsonObject, JsonValue
    from pdomain_ocr_simple_gui.jobs.viewer_images import ViewerImageFormat
    from pdomain_ocr_simple_gui.storage import JSONObject

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/pages", tags=["pages"])


class SaveTextRequest(BaseModel):
    """Request body for PUT /api/pages/{project_id}/{page_idx}/text."""

    text: str


def _read_sidecar(spec: ProjectSpec, page_idx: int) -> JsonObject:
    """Best-effort JSON object reader for page sidecars."""
    with contextlib.suppress(FileNotFoundError):
        sidecar = read_page_sidecar(spec, page_idx)
        return cast("JsonObject", sidecar)
    return {}


def _json_str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _json_int(value: object, *, default: int) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        with contextlib.suppress(ValueError):
            return int(value)
    return default


def _get_project_page(project_id: str, page_idx: int) -> tuple[ProjectSpec, PageResult]:
    try:
        validate_project_id(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        spec, status = read_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Project not found") from exc

    page_entry = next((p for p in status.pages if p.page_idx == page_idx), None)
    if page_entry is None:
        raise HTTPException(status_code=404, detail="Page not found")
    return spec, page_entry


@router.get("/{project_id}/{page_idx}", response_model=PageResponse)
async def get_page(project_id: str, page_idx: int) -> PageResponse:
    """Return structured PageResponse for the given page."""
    spec, page_entry = _get_project_page(project_id, page_idx)

    # Read sidecar for text/dimensions (best-effort)
    sidecar = _read_sidecar(spec, page_idx)

    # edited_text takes priority when the key holds a string (including the
    # empty string — the user may have intentionally cleared the field).
    # When edited_text is absent or None, fall through to the OCR text.
    edited = _json_str(sidecar.get("edited_text"))
    text = (
        edited
        if edited is not None
        else (
            _json_str(sidecar.get("text"))
            # Older jobs (pre-build_sidecar_payload) wrote a DocTR Page.to_dict()
            # tree without a top-level "text" key.  Fall back to the page
            # text_preview baked into status.json so the editor pane isn't blank
            # while the user re-runs to refresh the sidecar.
            or page_entry.text_preview
            or ""
        )
    )
    width = _json_int(sidecar.get("width"), default=800)
    height = _json_int(sidecar.get("height"), default=1200)

    return PageResponse(
        page_idx=page_idx,
        page_name=page_entry.page_name,
        state=page_entry.state,
        text=text,
        replaced_edit=_json_str(sidecar.get(REPLACED_EDIT_KEY)),
        unverified_edit=sidecar.get(UNVERIFIED_EDIT_KEY) is True,
        width=width,
        height=height,
    )


def _client_accepts_webp(accept_header: str | None) -> bool:
    if not accept_header:
        return False
    return "image/webp" in accept_header.lower()


@router.get("/{project_id}/{page_idx}/image", response_class=FileResponse)
async def get_page_image(project_id: str, page_idx: int, request: Request) -> FileResponse:
    """Stream the page image, transcoded to WebP (preferred) or PNG.

    Content negotiation: if the request's ``Accept`` header lists
    ``image/webp``, the cached WebP transcode is served; otherwise PNG.
    The original source file is preserved untouched on disk — only the
    in-browser viewer sees the transcoded copy.
    """
    spec, page = _get_project_page(project_id, page_idx)
    try:
        image_path = resolve_page_image(spec.source_path, page.page_name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Image file not found") from exc

    fmt: ViewerImageFormat = "WEBP" if _client_accepts_webp(request.headers.get("accept")) else "PNG"
    try:
        served = prepare_viewer_image(image_path, fmt, project_id)
    except Exception as exc:  # Pillow can raise several errors for malformed images.
        logger.exception(
            "Failed to transcode page image for browser",
            extra={"context": f"project_id={project_id!r}, page_idx={page_idx}, fmt={fmt}"},
        )
        raise HTTPException(status_code=500, detail="Image transcode failed") from exc
    return FileResponse(str(served), media_type=f"image/{fmt.lower()}")


def _stamp_scan(spec: ProjectSpec, page_name: str) -> JSONObject | None:
    """Record the scan of a page, or None when it cannot be read."""
    try:
        return stamp_file(resolve_page_image(spec.source_path, page_name))
    except OSError:
        logger.warning("No scan record for the edit of %s", page_name, exc_info=True)
        return None


@router.put(
    "/{project_id}/{page_idx}/text", response_model=dict[str, str], dependencies=[Depends(require_token)]
)
async def put_page_text(project_id: str, page_idx: int, body: SaveTextRequest) -> dict[str, str]:
    """Save edited text for the given page."""
    spec, page = _get_project_page(project_id, page_idx)
    # Hash off the event loop, and before the page file is read: nothing may
    # come between that read and the write.
    scan = await asyncio.to_thread(_stamp_scan, spec, page.page_name)
    sidecar: JsonObject = _read_sidecar(spec, page_idx)
    if not sidecar:
        sidecar = {"page_idx": page_idx}
    sidecar["edited_text"] = body.text
    _ = sidecar.pop(REPLACED_EDIT_KEY, None)
    _ = sidecar.pop(UNVERIFIED_EDIT_KEY, None)
    _ = sidecar.pop(EDIT_SCAN_KEY, None)
    if scan is not None:
        sidecar[EDIT_SCAN_KEY] = cast("JsonValue", scan)
    _ = write_page_artifacts(spec, page_idx, sidecar, body.text)
    refresh_page_outputs(spec, page_idx)
    return {"status": "saved"}


class RerunRequest(BaseModel):
    """Optional body for POST /api/pages/{id}/{idx}/rerun."""

    engine: Literal["doctr", "tesseract"] | None = None


@router.post(
    "/{project_id}/{page_idx}/rerun",
    response_model=PageResult,
    responses={409: {"description": "OCR is already in progress for this project"}},
    dependencies=[Depends(require_token)],
)
async def rerun_page(
    project_id: str,
    page_idx: int,
    jobs: JobServiceDependency,
    body: RerunRequest | None = None,
) -> PageResult:
    """Run OCR on a single page."""
    with job_http_errors():
        return await jobs.rerun_page(project_id, page_idx, body.engine if body else None)
