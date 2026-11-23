"""Persist job output choices and remove managed job output."""

from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path
from typing import cast

from pdomain_ocr_simple_gui.locations import get_locations
from pdomain_ocr_simple_gui.storage import write_text_atomic

logger = logging.getLogger(__name__)


def _jobs_meta_root() -> Path:
    """Return the root for per-job sidecar metadata files (PD_OCR_SIMPLE_GUI_JOBS_META_ROOT)."""
    root = get_locations().jobs_root
    root.mkdir(parents=True, exist_ok=True)
    return root


def write_job_output_mode(job_id: str, output_mode: str) -> None:
    """Persist a small output_mode sidecar JSON for job_id."""
    meta_dir = _jobs_meta_root() / job_id
    meta_dir.mkdir(parents=True, exist_ok=True)
    # Atomic publish — read_job_output_mode swallows parse errors, so a
    # torn truncate-in-place write would silently degrade to mode=None.
    write_text_atomic(meta_dir / "output_mode.json", json.dumps({"mode": output_mode}))


def read_job_output_mode(job_id: str) -> str | None:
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


def _delete_job_meta(job_id: str) -> None:
    """Remove the job metadata directory if it exists."""
    meta_dir = _jobs_meta_root() / job_id
    if meta_dir.exists():
        shutil.rmtree(meta_dir, ignore_errors=True)


def _delete_output_mirror(project_id: str, output_dir: str, output_mode: str | None) -> None:
    """Remove a verified app-managed output mirror. Best-effort."""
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


def remove_job_outputs(project_id: str, output_dir: str, output_mode: str | None) -> None:
    """Remove the managed mirror and metadata for a validated project ID."""
    _delete_output_mirror(project_id, output_dir, output_mode)
    _delete_job_meta(project_id)
