"""Validate and prepare the inputs for a new OCR job."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from pdomain_ocr_simple_gui.jobs.job_service import JobInputError
from pdomain_ocr_simple_gui.locations import get_locations
from pdomain_ocr_simple_gui.models import ProjectSpec
from pdomain_ocr_simple_gui.output import artifacts
from pdomain_ocr_simple_gui.output.config import (
    OutputConfig,
    OutputConfigError,
    resolve_output_dir,
    validate_output_destination,
)
from pdomain_ocr_simple_gui.runtime.mode import Mode, read_mode
from pdomain_ocr_simple_gui.runtime.ocr_engines import (
    is_engine_request_available,
    resolve_engine_language,
)
from pdomain_ocr_simple_gui.sources import SourceError
from pdomain_ocr_simple_gui.sources.local_path import LocalPathSource
from pdomain_ocr_simple_gui.sources.uploaded_files import UploadedFilesSource, get_upload_root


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


def _resolve_source(body: CreateJobRequest, mode: Mode) -> tuple[Path, bool]:
    """Resolve the input and whether it supports output next to the source."""
    if body.upload_id:
        try:
            src = UploadedFilesSource(body.upload_id, root=get_upload_root())
            materialized = src.materialize()
        except SourceError as exc:
            raise JobInputError(f"source: {exc}") from exc
        # Uploads are never "next to source" folders
        return materialized, False

    if not body.source_path:
        raise JobInputError("must supply source_path or upload_id")
    if mode is Mode.MANAGED:
        raise JobInputError("source_path is local-mode only")

    path = Path(body.source_path)
    try:
        src = LocalPathSource(path)
        materialized = src.materialize()
    except SourceError as exc:
        raise JobInputError(f"source: {exc}") from exc
    return materialized, path.is_dir()


async def prepare_job(project_id: str, body: CreateJobRequest) -> ProjectSpec:
    """Validate job inputs and prepare the spec before it is queued."""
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
        raise JobInputError(f"engine: {engine_reason}")
    resolved_language = resolve_engine_language(body.engine, body.language)

    if body.output is not None:
        # New path: resolve source via Source adapter, then resolve output via OutputConfig.
        source_dir, source_is_folder = _resolve_source(body, mode)
        try:
            output_path = resolve_output_dir(
                body.output,
                mode=mode,
                source_dir=source_dir,
                managed_root=get_locations().outputs_root,
                job_id=project_id,
                source_is_folder=source_is_folder,
            )
        except OutputConfigError as exc:
            raise JobInputError(f"output: {exc}") from exc
        resolved_output_dir = str(output_path)
        resolved_source_path = str(source_dir)
        artifacts.write_job_output_mode(project_id, body.output.mode)
    else:
        # Legacy path: source_path and output_dir are used as-is.
        resolved_source_path = body.source_path
        try:
            if body.output_dir:
                validate_output_destination(Path(body.output_dir))
            resolved_output_dir = body.output_dir
        except OutputConfigError as exc:
            raise JobInputError(f"output: {exc}") from exc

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
