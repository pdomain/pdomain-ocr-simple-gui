"""Download endpoint — streams a job's output files as a zip archive.

Supports filtering by content type via ``?include=`` query param:
- ``text`` — only ``.txt`` files
- ``json`` — only ``.json`` files
- ``text,json`` / ``text+json`` (default) — both

Files that the job did not write are left out: a folder that the user chose can
hold scans, notes and the output of other jobs. The choice of text-vs-JSON has moved from
job-creation time to download time — see ``CreateJobRequest`` for the
deprecated flags.
"""

from __future__ import annotations

import io
import zipfile
from contextlib import suppress
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse

from pdomain_ocr_simple_gui.locations import get_locations
from pdomain_ocr_simple_gui.storage import list_output_files, read_project, validate_project_id

router = APIRouter()


_VALID_INCLUDE_TOKENS = frozenset({"text", "json"})


def _parse_include(value: str) -> set[str]:
    """Parse the include query param into a set of {"text", "json"}.

    Accepts comma-separated, plus-separated, or single-token forms. Raises
    HTTPException(400) on unknown tokens.
    """
    # Normalize: + arrives URL-decoded as a space; treat both as separators
    # alongside the canonical comma form.
    normalized = value.replace("+", ",").replace(" ", ",")
    raw_tokens = [t.strip() for t in normalized.split(",") if t.strip()]
    if not raw_tokens:
        raise HTTPException(
            status_code=400,
            detail="include must be one of: text, json, text+json (or text,json)",
        )
    tokens = set(raw_tokens)
    unknown = tokens - _VALID_INCLUDE_TOKENS
    if unknown:
        raise HTTPException(
            status_code=400,
            detail=(
                f"include has unknown token(s) {sorted(unknown)!r}; must be one of: text, json, text+json"
            ),
        )
    return tokens


def _job_output_files(job_id: str) -> tuple[Path, list[Path]] | None:
    """Return the output directory of job_id and its files, or None if not found.

    Prefers spec.output_dir from the stored project, falling back to the
    managed outputs root for backwards compatibility with jobs created before
    output_dir was always populated. Only the app writes to that root.
    """
    try:
        validate_project_id(job_id)
    except ValueError:
        return None
    with suppress(FileNotFoundError):
        spec, status = read_project(job_id)
        if spec.output_dir and (output_dir := Path(spec.output_dir)).is_dir():
            return output_dir, list_output_files(spec, status)
    legacy = get_locations().outputs_root / job_id
    if not legacy.is_dir():
        return None
    return legacy, sorted(path for path in legacy.rglob("*") if path.is_file())


def _should_include(path: Path, tokens: set[str]) -> bool:
    """Decide whether *path* belongs in the zip given the include tokens."""
    token = {".txt": "text", ".json": "json"}.get(path.suffix.lower())
    return token in tokens


@router.get("/api/jobs/{job_id}/download")
def download_job(
    job_id: str,
    include: str = Query(  # pyright: ignore[reportCallInDefaultInitializer]
        "text,json",
        description="Comma- or plus-separated list of {text, json}. Default: text,json.",
    ),
) -> StreamingResponse:
    """Stream the job's output files as a zip attachment.

    Returns 404 when the job output directory does not exist, 400 when the
    ``include`` query parameter is malformed.
    """
    tokens = _parse_include(include)

    output = _job_output_files(job_id)
    if output is None:
        raise HTTPException(status_code=404, detail="job output not found")
    job_dir, files = output

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in files:
            if _should_include(path, tokens):
                zf.write(path, arcname=path.relative_to(job_dir))
    _ = buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{job_id}.zip"',
        },
    )
