"""Pydantic models for pdomain-ocr-simple-gui."""

from __future__ import annotations

# TC002/TC003 suppressed: these are runtime imports — Pydantic needs the
# concrete types at runtime for field introspection, not type-checking only.
from datetime import datetime  # noqa: TC003
from typing import Literal

from pdomain_ops.suite.types import (
    CommonUIPrefs,  # noqa: TC002
)
from pydantic import BaseModel

ApiJobState = Literal["queued", "running", "succeeded", "failed", "cancelled"]


class ProjectSpec(BaseModel):
    """Specification for an OCR project."""

    project_id: str
    name: str
    source_path: str
    output_dir: str
    engine: Literal["doctr", "tesseract"]
    language: str
    # NOTE: there is intentionally NO save_json / combined_txt knob. Per-page
    # sidecars (pages/<name>.json) AND combined.txt are ALWAYS written — the
    # bbox overlay + combined download depend on both (B-HOME-011 cleanup).
    straight_quotes: bool = True
    em_dash_to_double_hyphen: bool = True
    emit_illustration_placeholders: bool = False
    # Device choice: "auto" (use detection), "cpu", or "gpu".
    device: str = "auto"
    # Pages per batch; None = use default (_DEFAULT_BATCH_PAGES = 8).
    batch_pages: int | None = None
    created_at: datetime
    last_opened_at: datetime


class PageResult(BaseModel):
    """Result for a single page in a project."""

    page_idx: int
    page_name: str
    state: ApiJobState
    text_preview: str = ""
    error: str | None = None


class ProjectStatus(BaseModel):
    """Aggregated status for a project."""

    project_id: str
    name: str = ""
    output_dir: str = ""
    output_mode: str | None = None
    state: ApiJobState
    # Set on API replies from the copy of the app that runs the job.
    can_cancel: bool = False
    cancel_requested: bool = False
    # An unfinished job that v0.5.7 or earlier started. Nobody can tell whether it still runs.
    left_by_old_version: bool = False
    # True in every status stored by a version that locks the jobs it runs.
    # Versions up to v0.5.7 drop this field when they rewrite project.json.
    run_lock: bool = False
    # Set when a page rerun starts on a cancelled or interrupted job, so that a
    # failed page does not hide that other work was left unfinished.
    unfinished: bool = False
    page_count: int
    pages_done: int
    pages: list[PageResult]
    error: str | None = None
    progress_message: str | None = None


class PageResponse(BaseModel):
    """Structured page data returned by GET /api/pages/{project_id}/{page_idx}."""

    page_idx: int
    page_name: str
    state: ApiJobState
    text: str = ""
    # File that holds the earlier edit of a replaced scan, until a new save.
    replaced_edit: str | None = None
    # An edit with no record of its scan, until the person saves the page.
    unverified_edit: bool = False
    scan_sha256: str | None = None
    width: int = 800
    height: int = 1200


class AppPrefs(BaseModel):
    """Application-level preferences for pdomain-ocr-simple-gui."""

    default_engine: str = "doctr"
    default_language: str = "en"
    default_output_dir: str = ""
    # NOTE: there is intentionally NO save_json_default / combined_txt_default
    # knob. Per-page sidecars AND combined.txt are ALWAYS written — nothing
    # ever read these fields (B-HOME-011 cleanup). Old prefs.json files that
    # still contain them parse fine: BaseModel's default extra="ignore"
    # silently drops unknown fields.
    recent_projects: list[dict[str, object]] = []
    ui_prefs: CommonUIPrefs | None = None
    # Where new OCR jobs/projects are stored. Empty = use env var or default.
    # Precedence at resolution time: env var > this pref > shipped default.
    # Switch-not-migrate: changing this affects NEW jobs only; existing jobs
    # in the previous location are not moved.
    jobs_location: str = ""
    keep_running: bool = False
    auto_check_updates: bool = True
    model_cache_location: str = ""


class AppPrefsResponse(AppPrefs):
    """GET /api/prefs response — AppPrefs plus the resolved effective root.

    ``effective_jobs_location`` is a read-only echo of the projects root the
    backend would use *right now* (after applying env > pref > default
    precedence).  It is never persisted; PUT accepts a plain ``AppPrefs``.
    """

    effective_jobs_location: str = ""
