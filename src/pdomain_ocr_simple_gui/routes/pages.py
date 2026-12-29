"""Pages routes — GET/PUT/POST /api/pages."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
from typing import TYPE_CHECKING, Literal, cast

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from pdomain_ocr_simple_gui.auth import require_token
from pdomain_ocr_simple_gui.jobs.viewer_images import read_viewer_image, resolve_page_image
from pdomain_ocr_simple_gui.models import PageResponse, PageResult, ProjectSpec
from pdomain_ocr_simple_gui.routes.job_context import JobServiceDependency, job_http_errors
from pdomain_ocr_simple_gui.storage import (
    EDIT_SCAN_KEY,
    REPLACED_EDIT_KEY,
    UNVERIFIED_EDIT_KEY,
    edit_is_of_another_scan,
    read_page_sidecar,
    read_project,
    refresh_page_outputs,
    scan_sha256,
    validate_project_id,
    write_page_artifacts,
)

if TYPE_CHECKING:
    from pathlib import Path

    from pdomain_ocr_simple_gui.jobs.pipeline import JsonObject
    from pdomain_ocr_simple_gui.jobs.viewer_images import ViewerImageFormat
    from pdomain_ocr_simple_gui.storage import JSONObject

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/pages", tags=["pages"])


class SaveTextRequest(BaseModel):
    """Request body for PUT /api/pages/{project_id}/{page_idx}/text."""

    text: str
    # The scan_sha256 that came with the page the person was looking at.
    scan_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    # Set only by the button that says the text matches the scan. An ordinary
    # save never confirms an edit.
    confirm: bool = False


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

    # Hashed before the page file is read: if a rerun lands in between, the old
    # hash goes with the new text, and a save is set aside rather than lost.
    shown_scan = await asyncio.to_thread(_shown_scan_hash, spec, page_entry.page_name)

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
        # Also a save from a page that still showed an earlier scan.
        unverified_edit=sidecar.get(UNVERIFIED_EDIT_KEY) is True
        or edit_is_of_another_scan(cast("JSONObject", sidecar), shown_scan),
        scan_sha256=shown_scan,
        width=width,
        height=height,
    )


def _client_accepts_webp(accept_header: str | None) -> bool:
    if not accept_header:
        return False
    return "image/webp" in accept_header.lower()


def _load_viewer_image(
    image_path: Path, fmt: ViewerImageFormat, *, project_id: str, scan: str | None
) -> bytes:
    """Return the scan for the browser, refusing when it is not the *scan* asked for.

    The check and the image use the same bytes, so the scan cannot change in between.
    """
    content = image_path.read_bytes()
    if scan is not None and hashlib.sha256(content).hexdigest() != scan:
        raise HTTPException(status_code=409, detail="The scan was replaced. Reload the page.")
    return read_viewer_image(image_path, content, fmt, project_id)


@router.get("/{project_id}/{page_idx}/image", response_class=Response)
async def get_page_image(
    project_id: str, page_idx: int, request: Request, scan: str | None = None
) -> Response:
    """Return the page image, transcoded to WebP (preferred) or PNG.

    Content negotiation: if the request's ``Accept`` header lists
    ``image/webp``, the cached WebP transcode is served; otherwise PNG.
    The original source file is preserved untouched on disk — only the
    in-browser viewer sees the transcoded copy. *scan* is the hash that came
    with the page, so that another image is never shown beside its text.
    """
    spec, page = _get_project_page(project_id, page_idx)
    try:
        image_path = resolve_page_image(spec.source_path, page.page_name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Image file not found") from exc

    fmt: ViewerImageFormat = "WEBP" if _client_accepts_webp(request.headers.get("accept")) else "PNG"
    try:
        content = await asyncio.to_thread(
            _load_viewer_image, image_path, fmt, project_id=project_id, scan=scan
        )
    except HTTPException:
        raise
    except Exception as exc:  # Pillow can raise several errors for malformed images.
        logger.exception(
            "Failed to transcode page image for browser",
            extra={"context": f"project_id={project_id!r}, page_idx={page_idx}, fmt={fmt}"},
        )
        raise HTTPException(status_code=500, detail="Image transcode failed") from exc
    return Response(content, media_type=f"image/{fmt.lower()}")


def _shown_scan_hash(spec: ProjectSpec, page_name: str) -> str | None:
    """Return the hash of a page's scan, or None when it cannot be read."""
    try:
        return scan_sha256(resolve_page_image(spec.source_path, page_name))
    except OSError:
        logger.warning("Cannot read the scan of %s", page_name, exc_info=True)
        return None


@router.put(
    "/{project_id}/{page_idx}/text", response_model=dict[str, str], dependencies=[Depends(require_token)]
)
async def put_page_text(project_id: str, page_idx: int, body: SaveTextRequest) -> dict[str, str]:
    """Save edited text for the given page.

    Nothing is awaited here, so saves apply in the order they arrive.
    """
    spec, _ = _get_project_page(project_id, page_idx)
    try:
        sidecar: JsonObject = _read_sidecar(spec, page_idx)
        if not sidecar:
            sidecar = {"page_idx": page_idx}
        sidecar["edited_text"] = body.text
        _ = sidecar.pop(REPLACED_EDIT_KEY, None)
        if body.confirm and body.scan_sha256 is not None:
            _ = sidecar.pop(UNVERIFIED_EDIT_KEY, None)
        # Only the browser knows which scan it showed. Without its word, keep
        # the record that is there.
        if body.scan_sha256 is not None:
            sidecar[EDIT_SCAN_KEY] = {"sha256": body.scan_sha256}
        _ = write_page_artifacts(spec, page_idx, sidecar, body.text)
        refresh_page_outputs(spec, page_idx)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Project not found") from exc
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
