"""Update the recent project list in app preferences."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from pdomain_ocr_simple_gui.constants import APP_ID
from pdomain_ocr_simple_gui.models import AppPrefs

if TYPE_CHECKING:
    from collections.abc import Callable

    from pdomain_ops.suite.prefs import PrefsAdapter

    from pdomain_ocr_simple_gui.models import ProjectSpec, ProjectStatus

logger = logging.getLogger(__name__)


async def add_recent_project(
    get_adapter: Callable[[], PrefsAdapter | None], spec: ProjectSpec, status: ProjectStatus
) -> None:
    """Record a newly queued project."""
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
    await _update_recent_projects(get_adapter, spec.project_id, entry=entry)


async def remove_recent_project(get_adapter: Callable[[], PrefsAdapter | None], project_id: str) -> None:
    """Remove the recent entry for a deleted project."""
    await _update_recent_projects(get_adapter, project_id)


async def _update_recent_projects(
    get_adapter: Callable[[], PrefsAdapter | None],
    project_id: str,
    *,
    entry: dict[str, object] | None = None,
) -> None:
    try:
        adapter = get_adapter()
        if adapter is None:
            return
        snapshot = await asyncio.to_thread(adapter.read)
        raw = snapshot.apps.get(APP_ID, {})
        prefs = AppPrefs.model_validate(raw) if raw else AppPrefs()
        remaining = [
            project
            for project in prefs.recent_projects
            if project.get("project_id") != project_id
            and (entry is None or project.get("source_path") != entry["source_path"])
        ]
        prefs.recent_projects = [entry, *remaining][:10] if entry is not None else remaining
        await asyncio.to_thread(adapter.write_app, APP_ID, prefs.model_dump())
    except Exception:  # Preference storage must not prevent jobs from starting or being deleted.
        logger.exception("Failed to update recent projects", extra={"context": f"{project_id=}"})
