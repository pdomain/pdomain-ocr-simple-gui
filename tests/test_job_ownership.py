"""Crashed, foreign and cancelled jobs: only the copy that owns a job may change it."""

from __future__ import annotations

import asyncio
import errno
import json
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from unittest.mock import AsyncMock, patch

import pytest

from pdomain_ocr_simple_gui.jobs.job_ownership import claim_job, release_job
from pdomain_ocr_simple_gui.models import PageResult, ProjectSpec, ProjectStatus
from pdomain_ocr_simple_gui.storage import get_project_dir, read_project, write_project

if TYPE_CHECKING:
    from collections.abc import Generator

    from filelock import FileLock
    from httpx import AsyncClient

# Another copy of the app: it owns the job until the process ends.
_OTHER_COPY = """
import sys, time
from pdomain_ocr_simple_gui.jobs.job_ownership import claim_job
lock = claim_job(sys.argv[1])
print("claimed", flush=True)
time.sleep(60)
"""


@pytest.fixture(autouse=True)
def _use_local_doctr_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("pdomain_ocr_simple_gui.model_download.ensure_doctr_model_revision", lambda: "a" * 40)


def _write_unfinished_job(source: str, state: Literal["queued", "running"] = "running") -> str:
    now = datetime.now(UTC)
    spec = ProjectSpec(
        project_id="job-1",
        name="Unfinished",
        source_path=source,
        output_dir="",
        engine="doctr",
        language="en",
        created_at=now,
        last_opened_at=now,
    )
    pages = [
        PageResult(page_idx=0, page_name="page0.png", state="succeeded", text_preview="done"),
        PageResult(page_idx=1, page_name="page1.png", state=state),
        PageResult(page_idx=2, page_name="page2.png", state="queued"),
    ]
    write_project(
        spec, ProjectStatus(project_id="job-1", state=state, page_count=3, pages_done=1, pages=pages)
    )
    return "job-1"


def _drop_new_version_mark() -> None:
    """Rewrite job-1 as v0.5.7 does: it drops the fields that it does not know."""
    path = get_project_dir("job-1") / "project.json"
    data = json.loads(path.read_text())
    del data["status"]["run_lock"]
    _ = path.write_text(json.dumps(data))


def _job_files() -> dict[str, bytes]:
    folder = get_project_dir("job-1")
    return {str(path.relative_to(folder)): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


@pytest.fixture
def other_copy(client_with_source: tuple[AsyncClient, str]) -> Generator[subprocess.Popen[str]]:
    """A second process that owns job-1."""
    _ = _write_unfinished_job(client_with_source[1])
    process = subprocess.Popen(
        [sys.executable, "-c", _OTHER_COPY, "job-1"], stdout=subprocess.PIPE, text=True
    )
    assert process.stdout is not None
    assert process.stdout.readline() == "claimed\n"
    yield process
    process.kill()
    _ = process.wait()
    process.stdout.close()


@pytest.mark.usefixtures("use_fake_dispatcher")
async def test_job_of_a_killed_copy_fails_and_can_run_again(
    client_with_source: tuple[AsyncClient, str], other_copy: subprocess.Popen[str]
) -> None:
    client, _ = client_with_source
    other_copy.kill()
    _ = other_copy.wait()

    listed = (await client.get("/api/jobs")).json()[0]
    assert listed["state"] == "failed"
    assert "stopped before this job finished" in listed["error"]
    assert [page["state"] for page in listed["pages"]] == ["succeeded", "failed", "failed"]
    assert listed["pages_done"] == 1

    assert (await client.post("/api/jobs/job-1/rerun")).status_code == 202
    assert (await client.get("/api/jobs/job-1")).json()["state"] == "succeeded"
    assert (await client.delete("/api/jobs/job-1")).status_code == 200


async def test_job_of_a_live_copy_is_left_alone(
    client_with_source: tuple[AsyncClient, str], other_copy: subprocess.Popen[str]
) -> None:
    client, _ = client_with_source
    stored = (get_project_dir("job-1") / "project.json").read_bytes()

    assert (await client.get("/api/jobs")).json()[0]["state"] == "running"
    shown = (await client.get("/api/jobs/job-1")).json()
    assert (shown["state"], shown["can_cancel"]) == ("running", False)
    for method, path in (("POST", "/rerun"), ("POST", "/cancel"), ("DELETE", "")):
        assert (await client.request(method, f"/api/jobs/job-1{path}")).status_code == 409, path
    assert (await client.post("/api/pages/job-1/0/rerun")).status_code == 409

    assert other_copy.poll() is None
    assert (get_project_dir("job-1") / "project.json").read_bytes() == stored


@pytest.mark.parametrize("lock_file_left", [False, True])
async def test_job_of_an_old_version_is_left_alone(
    client_with_source: tuple[AsyncClient, str], lock_file_left: bool
) -> None:
    """Versions up to v0.5.7 hold no lock, so such a job can still be live.

    A lock file can be there from an earlier run by a newer version.
    """
    client, source = client_with_source
    _ = _write_unfinished_job(source)
    _drop_new_version_mark()
    if lock_file_left:
        (get_project_dir("job-1") / "run.lock").touch()
    stored = _job_files()

    for method, path in (("POST", "/rerun"), ("POST", "/cancel"), ("DELETE", "")):
        assert (await client.request(method, f"/api/jobs/job-1{path}")).status_code == 409, path
    assert (await client.post("/api/pages/job-1/0/rerun")).status_code == 409

    assert (await client.get("/api/jobs/job-1")).json()["state"] == "running"
    assert (await client.get("/api/jobs")).json()[0]["state"] == "running"
    left = _job_files()
    if lock_file_left:
        _ = left.pop("run.lock", None), stored.pop("run.lock")
    assert left == stored


@pytest.mark.usefixtures("use_fake_dispatcher")
async def test_a_run_leaves_no_lock_file(client_with_source: tuple[AsyncClient, str]) -> None:
    client, source = client_with_source
    payload = {"name": "Job", "source_path": source, "engine": "doctr"}
    job_id = (await client.post("/api/jobs", json=payload)).json()["project_id"]

    assert (await client.get(f"/api/jobs/{job_id}")).json()["state"] == "succeeded"
    assert not (get_project_dir(job_id) / "run.lock").exists()


async def test_job_of_an_old_version_can_be_deleted_after_a_warning(
    client_with_source: tuple[AsyncClient, str],
) -> None:
    client, source = client_with_source
    _ = _write_unfinished_job(source)
    _drop_new_version_mark()

    assert (await client.get("/api/jobs/job-1")).json()["left_by_old_version"] is True
    assert (await client.delete("/api/jobs/job-1")).status_code == 409
    assert (await client.delete("/api/jobs/job-1?old_version_closed=true")).status_code == 200
    assert not get_project_dir("job-1").exists()


@pytest.mark.parametrize("marked", [True, False])
async def test_a_locked_job_is_never_offered_as_an_old_one(
    client_with_source: tuple[AsyncClient, str], other_copy: subprocess.Popen[str], marked: bool
) -> None:
    client, _ = client_with_source
    if not marked:
        _drop_new_version_mark()
    stored = _job_files()

    assert (await client.get("/api/jobs/job-1")).json()["left_by_old_version"] is False
    assert (await client.delete("/api/jobs/job-1?old_version_closed=true")).status_code == 409
    assert _job_files() == stored
    assert other_copy.poll() is None


async def test_a_finished_job_of_an_old_version_is_deleted_as_usual(
    client_with_source: tuple[AsyncClient, str],
) -> None:
    client, source = client_with_source
    _write_finished_job(source)
    _drop_new_version_mark()

    assert (await client.get("/api/jobs/job-1")).json()["left_by_old_version"] is False
    assert (await client.delete("/api/jobs/job-1")).status_code == 200


def _write_finished_job(source: str) -> None:
    _ = _write_unfinished_job(source)
    spec, status = read_project("job-1")
    write_project(spec, status.model_copy(update={"state": "succeeded"}))


async def test_delete_refuses_a_job_that_another_copy_started_again(
    client_with_source: tuple[AsyncClient, str], other_copy: subprocess.Popen[str]
) -> None:
    """The other copy holds the lock, but has not stored the new state yet."""
    client, source = client_with_source
    _write_finished_job(source)
    stored = _job_files()

    reply = await client.delete("/api/jobs/job-1")

    assert (reply.status_code, reply.json()["detail"]) == (409, "Another copy of the app is running this job")
    assert _job_files() == stored
    assert other_copy.poll() is None


@pytest.mark.parametrize(("method", "path"), [("DELETE", ""), ("POST", "/rerun")])
async def test_job_deleted_by_another_copy_is_not_found(
    client_with_source: tuple[AsyncClient, str], monkeypatch: pytest.MonkeyPatch, method: str, path: str
) -> None:
    """The job disappears after the first check, before this copy holds the lock."""
    client, source = client_with_source
    _write_finished_job(source)

    def claim_too_late(project_id: str) -> object:
        shutil.rmtree(get_project_dir(project_id))
        return claim_job(project_id)

    monkeypatch.setattr("pdomain_ocr_simple_gui.jobs.job_service.claim_job", claim_too_late)

    assert (await client.request(method, f"/api/jobs/job-1{path}")).status_code == 404
    assert not get_project_dir("job-1").exists()


async def test_delete_clears_a_folder_without_a_job(client_with_source: tuple[AsyncClient, str]) -> None:
    client, _ = client_with_source
    get_project_dir("job-1").mkdir()
    (get_project_dir("job-1") / "run.lock").touch()

    assert (await client.delete("/api/jobs/job-1")).status_code == 200
    assert not get_project_dir("job-1").exists()
    assert (await client.delete("/api/jobs/job-1")).status_code == 404


async def test_delete_holds_the_lock_until_the_job_files_are_gone(
    client_with_source: tuple[AsyncClient, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows cannot remove the open lock file, so it must go last."""
    client, source = client_with_source
    _write_finished_job(source)
    pages = get_project_dir("job-1") / "pages"
    pages.mkdir()
    (pages / "page0.png.txt").touch()
    left: list[str] = []

    def release(lock: FileLock) -> None:
        left.extend(path.name for path in get_project_dir("job-1").iterdir())
        release_job(lock)

    monkeypatch.setattr("pdomain_ocr_simple_gui.jobs.job_service.release_job", release)

    assert (await client.delete("/api/jobs/job-1")).status_code == 200
    assert left == ["run.lock"]
    assert not get_project_dir("job-1").exists()


async def test_failed_delete_keeps_the_job_and_can_be_tried_again(
    client_with_source: tuple[AsyncClient, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """On Windows a file that another program has open cannot be removed."""
    client, source = client_with_source
    _write_finished_job(source)
    remove_recent = AsyncMock()
    monkeypatch.setattr("pdomain_ocr_simple_gui.routes.jobs.remove_recent_project", remove_recent)

    with patch("pathlib.Path.unlink", side_effect=PermissionError(13, "The file is in use")):
        reply = await client.delete("/api/jobs/job-1")

    assert reply.status_code == 503
    assert "The file is in use" in reply.json()["detail"]
    remove_recent.assert_not_awaited()
    assert (await client.get("/api/jobs/job-1")).json()["state"] == "succeeded"
    assert (await client.delete("/api/jobs/job-1")).status_code == 200


async def test_delete_waits_for_a_file_that_is_briefly_open(
    client_with_source: tuple[AsyncClient, str],
) -> None:
    client, source = client_with_source
    _write_finished_job(source)
    unlink = Path.unlink
    failures = [PermissionError(13, "in use"), PermissionError(13, "in use")]

    def busy_unlink(path: Path, *, missing_ok: bool = False) -> None:
        if path.name == "project.json" and failures:
            raise failures.pop()
        unlink(path, missing_ok=missing_ok)

    with patch("pathlib.Path.unlink", busy_unlink):
        assert (await client.delete("/api/jobs/job-1")).status_code == 200
    assert not get_project_dir("job-1").exists()


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (OSError(errno.ENOSYS, "Function not implemented"), "does not support file locks"),
        (OSError(errno.ENOLCK, "No locks available"), "does not support file locks"),
        (PermissionError(errno.EACCES, "Permission denied"), "Permission denied"),
    ],
)
async def test_a_lock_error_is_explained(
    client_with_source: tuple[AsyncClient, str], error: OSError, message: str
) -> None:
    client, source = client_with_source
    _write_finished_job(source)
    payload = {"name": "Job", "source_path": source, "engine": "doctr"}

    with patch("filelock.FileLock.acquire", side_effect=error):
        replies = [
            await client.post("/api/jobs", json=payload),
            await client.post("/api/jobs/job-1/rerun"),
            await client.post("/api/pages/job-1/0/rerun"),
            await client.delete("/api/jobs/job-1"),
        ]

    assert [reply.status_code for reply in replies] == [503] * 4
    for reply in replies:
        assert message in reply.json()["detail"]


async def _start_job(client: AsyncClient, source: str) -> tuple[asyncio.Task[object], str]:
    task: asyncio.Task[object] = asyncio.create_task(
        client.post("/api/jobs", json={"name": "Job", "source_path": source, "engine": "doctr"})
    )
    for _ in range(200):
        await asyncio.sleep(0.01)
        jobs = (await client.get("/api/jobs")).json()
        if jobs and jobs[0]["state"] == "running" and jobs[0]["pages"][0]["state"] == "running":
            return task, jobs[0]["project_id"]
    raise AssertionError("the job did not start")


async def test_cancel_stops_a_running_job_after_the_current_pages(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path
) -> None:
    client, source = client_with_source
    for index in range(1, 10):
        (tmp_path / f"source/page{index}.png").touch()
    release = asyncio.Event()

    async def read_pages(request: object) -> list[dict[str, object]]:
        _ = await release.wait()
        return [{"type": "Page", "items": []} for _ in request.images]  # pyright: ignore[reportAttributeAccessIssue]

    dispatcher = AsyncMock(run_ocr_batch=AsyncMock(side_effect=read_pages))
    with patch("pdomain_ocr_simple_gui.app.get_dispatcher", return_value=dispatcher):
        task, job_id = await _start_job(client, source)
        url = f"/api/jobs/{job_id}"
        before = (await client.get(url)).json()
        assert (before["can_cancel"], before["cancel_requested"]) == (True, False)
        assert (await client.delete(url)).status_code == 409

        assert (await client.post(f"{url}/cancel")).status_code == 202
        assert (await client.post(f"{url}/cancel")).status_code == 202
        during = (await client.get(url)).json()
        assert (during["state"], during["cancel_requested"]) == ("running", True)

        release.set()
        _ = await task

    after = (await client.get(url)).json()
    assert (after["state"], after["can_cancel"], after["cancel_requested"]) == ("cancelled", False, False)
    assert [page["state"] for page in after["pages"]].count("cancelled") == 2
    _, stored = read_project(job_id)
    assert stored.state == "cancelled"
    assert (await client.post(f"{url}/cancel")).status_code == 409


async def test_cancel_reports_a_missing_job(client_with_source: tuple[AsyncClient, str]) -> None:
    client, _ = client_with_source
    assert (await client.post("/api/jobs/missing/cancel")).status_code == 404
