"""Apply and persist OCR job status changes."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pdomain_ocr_simple_gui import storage
from pdomain_ocr_simple_gui.models import PageResult, ProjectStatus
from pdomain_ocr_simple_gui.statecharts.job_lifecycle import (
    InvalidJobTransition,
    aggregate_pages_state,
    assert_job_transition,
    narrow_job_state,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from pdomain_ocr_simple_gui.models import ApiJobState, ProjectSpec
    from pdomain_ocr_simple_gui.statecharts.job_lifecycle import JobState


UNFINISHED_STATES = frozenset({"queued", "running"})


def queued_status(spec: ProjectSpec, previous: ProjectStatus | None = None) -> ProjectStatus:
    """Build the initial status or reset a terminal job for another full run.

    A cancelled or interrupted job keeps the pages it has read. Only an
    interrupted job has an error of its own. A page error does not count.
    """
    current = "new" if previous is None else narrow_job_state(previous.state)
    state = assert_job_transition(current, "queue" if previous is None else "rerun_requested")
    pages: list[PageResult] = []
    if previous is not None:
        unfinished = _is_unfinished(previous)
        pages = [
            page
            if unfinished and page.state == "succeeded"
            else PageResult(page_idx=page.page_idx, page_name=page.page_name, state="queued")
            for page in previous.pages
        ]
    return ProjectStatus(
        project_id=spec.project_id,
        state=_stored_state(state),
        page_count=len(pages),
        pages_done=_count_done(pages),
        pages=pages,
    )


def _is_unfinished(status: ProjectStatus) -> bool:
    """Return whether a job was cancelled or interrupted, and has not succeeded since."""
    return status.unfinished or status.state == "cancelled" or status.error is not None


def _count_done(pages: Sequence[PageResult]) -> int:
    return sum(page.state == "succeeded" for page in pages)


def seed_batch(spec: ProjectSpec, images: Sequence[Path], *, no_images_error: str) -> None:
    """Record the pages found at batch startup, with the pages already read.

    A page stays read only while its scan is the one that was read.
    """
    _, current = storage.read_project(spec.project_id)
    read = {page.page_name: page for page in current.pages if page.state == "succeeded"}
    done = {
        image.name: read[image.name]
        for image in images
        if image.name in read and storage.confirm_page_scan(spec, image)
    }
    pages = [
        done[image.name].model_copy(update={"page_idx": idx})
        if image.name in done
        else PageResult(page_idx=idx, page_name=image.name, state="queued")
        for idx, image in enumerate(images)
    ]
    state = current.state if images else assert_job_transition(narrow_job_state(current.state), "fail")
    storage.write_project(
        spec,
        ProjectStatus(
            project_id=spec.project_id,
            state=_stored_state(state),
            page_count=len(pages),
            pages_done=_count_done(pages),
            pages=pages,
            error=None if images else no_images_error,
        ),
    )


def start_batch(spec: ProjectSpec, page_count: int) -> None:
    """Move a queued batch to running."""
    _, current = storage.read_project(spec.project_id)
    storage.write_project(
        spec,
        ProjectStatus(
            project_id=spec.project_id,
            state=_stored_state(assert_job_transition(narrow_job_state(current.state), "start")),
            page_count=page_count,
            pages_done=_count_done(current.pages),
            pages=current.pages,
        ),
    )


def set_progress(spec: ProjectSpec, message: str) -> ProjectStatus:
    """Persist the current batch progress message."""
    _, current = storage.read_project(spec.project_id)
    status = current.model_copy(update={"progress_message": message})
    storage.write_project(spec, status)
    return status


def validate_page_rerun(status: ProjectStatus) -> None:
    """Check that a page rerun may start from the stored job state."""
    _ = assert_job_transition(narrow_job_state(status.state), "page_rerun")


def update_page_result(spec: ProjectSpec, result: PageResult, *, in_batch: bool = False) -> None:
    """Record a page result and keep a batch running through output publication."""
    stored_spec, current = storage.read_project(spec.project_id)
    pages = [result if page.page_idx == result.page_idx else page for page in current.pages]
    pages_done = _count_done(pages)
    if in_batch:
        status = current.model_copy(update={"pages": pages, "pages_done": pages_done})
    else:
        state = aggregate_pages_state(pages, narrow_job_state(current.state))
        status = ProjectStatus(
            project_id=current.project_id,
            state=_stored_state(state),
            page_count=current.page_count,
            pages_done=pages_done,
            pages=pages,
            # The other pages of an interrupted job are still missing.
            error=None if state == "succeeded" else current.error,
            progress_message=current.progress_message,
            unfinished=state != "succeeded" and _is_unfinished(current),
        )
    storage.write_project(stored_spec, status)


def finish_batch(
    spec: ProjectSpec,
    status: ProjectStatus,
    page_count: int,
    *,
    stopped: bool = False,
) -> None:
    """Publish terminal status after the batch outputs have been written."""
    pages_done = _count_done(status.pages)
    pages = status.pages
    if stopped:
        event = "cancel"
        pages = [
            page.model_copy(update={"state": "cancelled"}) if page.state == "queued" else page
            for page in pages
        ]
    else:
        event = "succeed" if pages_done == len(pages) else "fail"
    state = assert_job_transition(narrow_job_state(status.state), event)
    storage.write_project(
        spec,
        ProjectStatus(
            project_id=spec.project_id,
            state=_stored_state(state),
            page_count=page_count,
            pages_done=pages_done,
            pages=pages,
        ),
    )


def fail_batch(spec: ProjectSpec, error: str) -> None:
    """Record an error before a batch can complete."""
    _, current = storage.read_project(spec.project_id)
    state = (
        current.state
        if current.state == "failed"
        else assert_job_transition(
            narrow_job_state(current.state),
            "fail",
        )
    )
    storage.write_project(
        spec,
        ProjectStatus(
            project_id=spec.project_id,
            state=_stored_state(state),
            page_count=current.page_count,
            pages_done=current.pages_done,
            pages=current.pages,
            error=error,
        ),
    )


def fail_abandoned(spec: ProjectSpec, status: ProjectStatus) -> ProjectStatus:
    """Fail a job whose app stopped, so that it can be run again or deleted."""
    state = assert_job_transition(narrow_job_state(status.state), "fail")
    failed = status.model_copy(
        update={
            "state": _stored_state(state),
            "error": "The app stopped before this job finished. Run the job again.",
            "progress_message": None,
            "pages": [
                page.model_copy(
                    update={"state": "failed", "error": "The app stopped before this page was read."}
                )
                if page.state in UNFINISHED_STATES
                else page
                for page in status.pages
            ],
        }
    )
    storage.write_project(spec, failed)
    return failed


def _stored_state(state: JobState | ApiJobState) -> ApiJobState:
    if state == "new":
        raise InvalidJobTransition("cannot persist a job in the new state")
    return state
