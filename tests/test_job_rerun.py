"""A full rerun keeps saved edits, and an unfinished job reads only the pages it still needs."""

from __future__ import annotations

import json
import locale
import os
import shutil
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, patch

import pytest
from PIL import Image

from pdomain_ocr_simple_gui.storage import (
    get_project_dir,
    read_project,
    write_combined_txt,
    write_project,
)
from pdomain_ocr_simple_gui.testing.fake_dispatcher import FakeStageDispatcher

if TYPE_CHECKING:
    from collections.abc import Generator

    from httpx import AsyncClient
    from pdomain_ops.gpu.types import OcrBatchRequest

    from pdomain_ocr_simple_gui.models import ApiJobState


@pytest.fixture
def read_pages(use_fake_dispatcher: FakeStageDispatcher) -> Generator[list[str]]:
    """The pages sent to the OCR engine, as their index."""
    pages: list[str] = []
    run_ocr_batch = use_fake_dispatcher.run_ocr_batch

    async def record(request: OcrBatchRequest) -> list[dict[str, object]]:
        pages.extend(source.rsplit("/", 1)[1] for source in request.source_identifiers)
        return await run_ocr_batch(request)

    with patch.object(use_fake_dispatcher, "run_ocr_batch", record):
        yield pages


async def _shown_scan(client: AsyncClient, job_id: str, index: int) -> str | None:
    """The scan hash that a browser gets when it loads the page."""
    return (await client.get(f"/api/pages/{job_id}/{index}")).json()["scan_sha256"]


async def _save(client: AsyncClient, job_id: str, index: int, *, text: str, scan: str | None) -> None:
    body = {"text": text} if scan is None else {"text": text, "scan_sha256": scan}
    assert (await client.put(f"/api/pages/{job_id}/{index}/text", json=body)).status_code == 200


async def _save_from_the_page(client: AsyncClient, job_id: str, index: int, text: str) -> None:
    """Load the page and save, as the browser does."""
    await _save(client, job_id, index, text=text, scan=await _shown_scan(client, job_id, index))


async def _confirm(client: AsyncClient, job_id: str, *, text: str, scan: str | None) -> None:
    """Press the button that says the text matches the scan."""
    body = {"text": text, "confirm": True} | ({} if scan is None else {"scan_sha256": scan})
    assert (await client.put(f"/api/pages/{job_id}/0/text", json=body)).status_code == 200


async def _unverified(client: AsyncClient, job_id: str) -> bool:
    return (await client.get(f"/api/pages/{job_id}/0")).json()["unverified_edit"]


async def _run_three_pages(client: AsyncClient, source: str, output: Path) -> str:
    for index in (1, 2):
        Path(source, f"page{index}.png").touch()
    payload = {"name": "Book", "source_path": source, "output_dir": str(output), "engine": "doctr"}
    job_id = (await client.post("/api/jobs", json=payload)).json()["project_id"]
    assert (await client.get(f"/api/jobs/{job_id}")).json()["state"] == "succeeded"
    return job_id


def _stop_after_first_page(job_id: str, state: ApiJobState, error: str | None) -> None:
    spec, status = read_project(job_id)
    pages = [
        page if page.page_idx == 0 else page.model_copy(update={"state": state}) for page in status.pages
    ]
    write_project(spec, status.model_copy(update={"state": state, "pages": pages, "error": error}))


async def test_rerun_of_a_finished_job_keeps_saved_edits(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path, read_pages: list[str]
) -> None:
    client, source = client_with_source
    output = tmp_path / "out"
    job_id = await _run_three_pages(client, source, output)
    _ = await client.put(f"/api/pages/{job_id}/0/text", json={"text": "MY EDIT"})
    read_pages.clear()

    assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202

    assert read_pages == ["0", "1", "2"]
    assert (await client.get(f"/api/pages/{job_id}/0")).json()["text"] == "MY EDIT"
    assert (output / "page0.txt").read_text() == "MY EDIT"
    assert json.loads((output / "page0.json").read_text())["edited_text"] == "MY EDIT"
    assert (output / "Book.txt").read_text().startswith("MY EDIT\n")
    assert "MY EDIT" not in (output / "page1.txt").read_text()


@pytest.mark.parametrize(
    ("state", "error"), [("cancelled", None), ("failed", "The app stopped before this job finished.")]
)
async def test_rerun_of_an_unfinished_job_reads_only_the_other_pages(
    client_with_source: tuple[AsyncClient, str],
    tmp_path: Path,
    read_pages: list[str],
    state: ApiJobState,
    error: str | None,
) -> None:
    client, source = client_with_source
    output = tmp_path / "out"
    job_id = await _run_three_pages(client, source, output)
    _ = await client.put(f"/api/pages/{job_id}/0/text", json={"text": "MY EDIT"})
    _stop_after_first_page(job_id, state, error)
    # Page numbers shift, and the finished page is found by its name.
    Path(source, "a-new-first-page.png").touch()
    read_pages.clear()

    assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202

    assert read_pages == ["0", "2", "3"]
    job = (await client.get(f"/api/jobs/{job_id}")).json()
    assert (job["state"], job["pages_done"], job["error"]) == ("succeeded", 4, None)
    assert (output / "page0.txt").read_text() == "MY EDIT"
    assert "MY EDIT" in (output / "Book.txt").read_text()


async def test_page_rerun_does_not_forget_that_the_job_was_interrupted(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path, read_pages: list[str]
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    _stop_after_first_page(job_id, "failed", "The app stopped before this job finished.")
    assert (await client.post(f"/api/pages/{job_id}/1/rerun")).status_code == 200
    read_pages.clear()

    assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202

    assert "2" in read_pages
    assert "0" not in read_pages


async def test_rerun_after_a_page_error_reads_all_pages(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path, read_pages: list[str]
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    _stop_after_first_page(job_id, "failed", None)
    read_pages.clear()

    assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202

    assert read_pages == ["0", "1", "2"]


def _cancel_after(job_id: str, finished: int) -> None:
    """Store the job as cancelled with only its first *finished* pages read."""
    spec, status = read_project(job_id)
    pages = [
        page if page.page_idx < finished else page.model_copy(update={"state": "cancelled"})
        for page in status.pages
    ]
    write_project(spec, status.model_copy(update={"state": "cancelled", "pages": pages}))


def _sidecar(job_id: str, page: str) -> Path:
    return get_project_dir(job_id) / "pages" / f"{page}.json"


@pytest.mark.parametrize("replacement_mtime_ns", [None, 1_000_000_000])
async def test_rerun_reads_a_finished_page_whose_scan_was_replaced(
    client_with_source: tuple[AsyncClient, str],
    *,
    tmp_path: Path,
    read_pages: list[str],
    use_fake_dispatcher: FakeStageDispatcher,
    replacement_mtime_ns: int | None,
) -> None:
    client, source = client_with_source
    output = tmp_path / "out"
    job_id = await _run_three_pages(client, source, output)
    _ = await client.put(f"/api/pages/{job_id}/1/text", json={"text": "EDIT OF OLD SCAN"})
    _cancel_after(job_id, 2)
    scan = Path(source, "page1.png")
    _ = scan.write_bytes(b"another image")
    if replacement_mtime_ns is not None:  # a copy that keeps an older time
        os.utime(scan, ns=(replacement_mtime_ns, replacement_mtime_ns))
    read_pages.clear()

    with patch.object(use_fake_dispatcher, "_text", "new scan text"):
        assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202

    assert read_pages == ["1", "2"]
    assert "new scan text" in (await client.get(f"/api/pages/{job_id}/1")).json()["text"]
    assert "new scan text" in (output / "page1.txt").read_text(encoding="utf-8")
    kept = get_project_dir(job_id) / "pages" / "page1.png.old-scan-edit.txt"
    assert kept.read_text(encoding="utf-8") == "EDIT OF OLD SCAN"
    assert (output / "page1.old-scan-edit.txt").read_text(encoding="utf-8") == "EDIT OF OLD SCAN"


async def test_page_rerun_sets_aside_the_edit_of_a_replaced_scan(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path, read_pages: list[str]
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    _ = await client.put(f"/api/pages/{job_id}/0/text", json={"text": "EDIT OF OLD SCAN"})
    _ = Path(source, "page0.png").write_bytes(b"another image")

    stage = AsyncMock(return_value=AsyncMock(metadata={"pages": [{"type": "Page", "items": []}]}))
    with patch.object(FakeStageDispatcher, "run_stage", stage, create=True):
        assert (await client.post(f"/api/pages/{job_id}/0/rerun")).json()["state"] == "succeeded"

    assert (await client.get(f"/api/pages/{job_id}/0")).json()["text"] != "EDIT OF OLD SCAN"
    kept = get_project_dir(job_id) / "pages" / "page0.png.old-scan-edit.txt"
    assert kept.read_text(encoding="utf-8") == "EDIT OF OLD SCAN"


@pytest.mark.parametrize("replaced", [False, True])
async def test_rerun_reads_a_page_with_no_record_of_its_scan(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path, read_pages: list[str], replaced: bool
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    _ = await client.put(f"/api/pages/{job_id}/0/text", json={"text": "MY EDIT"})
    _cancel_after(job_id, 1)
    _forget_scan_record(job_id, "page0.png")
    sidecar = _sidecar(job_id, "page0.png")
    if replaced:
        later = sidecar.stat().st_mtime_ns + 1_000_000_000
        os.utime(Path(source, "page0.png"), ns=(later, later))
    read_pages.clear()

    assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202

    assert read_pages == ["0", "1", "2"]
    text = (await client.get(f"/api/pages/{job_id}/0")).json()["text"]
    kept = get_project_dir(job_id) / "pages" / "page0.png.old-scan-edit.txt"
    assert (text == "MY EDIT") is not replaced
    assert kept.exists() is replaced


@pytest.mark.parametrize("damage", [b"{not json", b"[]", b"\xff\xfe\x00"])
@pytest.mark.parametrize("cancelled", [False, True])
async def test_rerun_survives_a_damaged_page_file_and_keeps_a_copy(
    client_with_source: tuple[AsyncClient, str],
    *,
    tmp_path: Path,
    read_pages: list[str],
    damage: bytes,
    cancelled: bool,
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    _ = await client.put(f"/api/pages/{job_id}/0/text", json={"text": "MY EDIT"})
    if cancelled:
        _cancel_after(job_id, 2)
    sidecar = _sidecar(job_id, "page0.png")
    _ = sidecar.write_bytes(damage)
    read_pages.clear()

    assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202

    job = (await client.get(f"/api/jobs/{job_id}")).json()
    assert (job["state"], job["pages_done"]) == ("succeeded", 3)
    assert read_pages == (["0", "2"] if cancelled else ["0", "1", "2"])
    assert sidecar.with_name("page0.png.json.damaged").read_bytes() == damage
    assert sidecar.with_name("page0.png.txt.damaged").read_text(encoding="utf-8") == "MY EDIT"
    assert json.loads(sidecar.read_text(encoding="utf-8"))["text"]


async def test_rerun_restores_the_outputs_of_finished_pages(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path, read_pages: list[str]
) -> None:
    client, source = client_with_source
    output = tmp_path / "out"
    job_id = await _run_three_pages(client, source, output)
    _ = await client.put(f"/api/pages/{job_id}/0/text", json={"text": "MY EDIT"})
    _cancel_after(job_id, 2)
    (output / "page0.txt").unlink()
    (output / "page0.json").unlink()
    _ = (output / "page1.txt").write_text("stale", encoding="utf-8")
    right = (output / "page1.json").stat().st_ino

    assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202

    assert (output / "page0.txt").read_text(encoding="utf-8") == "MY EDIT"
    assert json.loads((output / "page0.json").read_text(encoding="utf-8"))["edited_text"] == "MY EDIT"
    assert (output / "page1.txt").read_text(encoding="utf-8") == _sidecar(job_id, "page1.png").with_suffix(
        ".txt"
    ).read_text(encoding="utf-8")
    assert (output / "page1.json").stat().st_ino == right  # a right file is left alone


@pytest.mark.parametrize("finished", [1, 2])
async def test_failed_page_rerun_of_a_cancelled_job_keeps_finished_pages(
    client_with_source: tuple[AsyncClient, str],
    tmp_path: Path,
    read_pages: list[str],
    finished: int,
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    _cancel_after(job_id, finished)
    broken = AsyncMock(side_effect=RuntimeError("engine broke"))
    with patch.object(FakeStageDispatcher, "run_stage", broken, create=True):
        assert (await client.post(f"/api/pages/{job_id}/2/rerun")).json()["state"] == "failed"
    read_pages.clear()

    assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202

    assert read_pages == ["0", "1", "2"][finished:]
    read_pages.clear()
    assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202
    assert read_pages == ["0", "1", "2"]


def _touch_later(scan: Path) -> None:
    later = scan.stat().st_mtime_ns + 1_000_000_000
    os.utime(scan, ns=(later, later))


async def test_rerun_does_not_read_a_copied_scan_with_the_same_content(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path, read_pages: list[str]
) -> None:
    client, source = client_with_source
    output = tmp_path / "out"
    job_id = await _run_three_pages(client, source, output)
    _ = await client.put(f"/api/pages/{job_id}/1/text", json={"text": "MY EDIT"})
    _cancel_after(job_id, 2)
    scan = Path(source, "page1.png")
    _touch_later(scan)
    read_pages.clear()

    assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202

    assert read_pages == ["2"]
    page = (await client.get(f"/api/pages/{job_id}/1")).json()
    assert (page["text"], page["replaced_edit"]) == ("MY EDIT", None)
    for sidecar in (_sidecar(job_id, "page1.png"), output / "page1.json"):
        record = json.loads(sidecar.read_text(encoding="utf-8"))["source_image"]
        assert record["mtime_ns"] == scan.stat().st_mtime_ns


async def test_full_rerun_of_a_finished_job_keeps_the_edit_of_a_copied_scan(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path, read_pages: list[str]
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    _ = await client.put(f"/api/pages/{job_id}/0/text", json={"text": "MY EDIT"})
    _touch_later(Path(source, "page0.png"))

    assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202

    assert (await client.get(f"/api/pages/{job_id}/0")).json()["text"] == "MY EDIT"


async def test_the_page_names_the_edit_that_was_set_aside_until_a_new_save(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path, read_pages: list[str]
) -> None:
    client, source = client_with_source
    scan = Path(source, "page0.png")
    _ = scan.write_bytes(b"first image")
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    page_url = f"/api/pages/{job_id}/0"
    assert (await client.get(page_url)).json()["replaced_edit"] is None
    _ = await client.put(f"{page_url}/text", json={"text": "EDIT OF OLD SCAN"})
    _ = scan.write_bytes(b"other image")  # the same size
    _touch_later(scan)

    for _attempt in range(2):  # the notice outlasts a further run
        assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202
        assert (await client.get(page_url)).json()["replaced_edit"] == "page0.old-scan-edit.txt"

    _ = await client.put(f"{page_url}/text", json={"text": "NEW EDIT"})
    assert (await client.get(page_url)).json()["replaced_edit"] is None


def _forget_scan_record(job_id: str, page: str) -> None:
    """Leave the page file as v0.5.7 wrote it, with no record of its scan."""
    sidecar = _sidecar(job_id, page)
    data = json.loads(sidecar.read_text(encoding="utf-8"))
    del data["source_image"]
    _ = data.pop("edit_scan", None)
    _ = sidecar.write_text(json.dumps(data), encoding="utf-8")


async def test_an_edit_from_an_earlier_version_asks_to_be_checked_until_saved(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path, read_pages: list[str]
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    page_url = f"/api/pages/{job_id}/0"
    _ = await client.put(f"{page_url}/text", json={"text": "OLD EDIT"})
    _forget_scan_record(job_id, "page0.png")
    scan = Path(source, "page0.png")
    _ = scan.write_bytes(b"a different image")
    os.utime(scan, ns=(1_000_000_000, 1_000_000_000))  # a copy that keeps an older time

    for _attempt in range(2):  # the line outlasts a further run
        assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202
        page = (await client.get(page_url)).json()
        assert (page["text"], page["unverified_edit"]) == ("OLD EDIT", True)

    _ = await client.put(f"{page_url}/text", json={"text": "OLD EDIT"})
    assert await _unverified(client, job_id) is True  # a save does not confirm
    await _save_from_the_page(client, job_id, 0, "OLD EDIT")
    assert await _unverified(client, job_id) is True
    await _confirm(client, job_id, text="OLD EDIT", scan=None)
    assert await _unverified(client, job_id) is True  # nothing was shown
    await _confirm(client, job_id, text="OLD EDIT", scan=await _shown_scan(client, job_id, 0))
    assert await _unverified(client, job_id) is False
    assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202
    assert (await client.get(page_url)).json()["unverified_edit"] is False


async def test_a_save_before_the_first_rerun_confirms_an_old_page(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path, read_pages: list[str]
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    _forget_scan_record(job_id, "page0.png")
    await _save_from_the_page(client, job_id, 0, "MY EDIT")

    assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202

    assert (await client.get(f"/api/pages/{job_id}/0")).json()["unverified_edit"] is False


async def test_different_hashes_set_the_edit_aside_despite_equal_size_and_time(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path, read_pages: list[str]
) -> None:
    client, source = client_with_source
    scan = Path(source, "page0.png")
    _ = scan.write_bytes(b"first image")
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    _ = await client.put(f"/api/pages/{job_id}/0/text", json={"text": "EDIT OF OLD SCAN"})
    before = scan.stat()
    _ = scan.write_bytes(b"other image")
    os.utime(scan, ns=(before.st_atime_ns, before.st_mtime_ns))

    assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202

    page = (await client.get(f"/api/pages/{job_id}/0")).json()
    assert page["replaced_edit"] == "page0.old-scan-edit.txt"
    assert page["text"] != "EDIT OF OLD SCAN"


@pytest.mark.parametrize("cancelled", [False, True])
async def test_rerun_reads_a_page_again_when_its_text_file_cannot_be_decoded(
    client_with_source: tuple[AsyncClient, str],
    tmp_path: Path,
    read_pages: list[str],
    monkeypatch: pytest.MonkeyPatch,
    *,
    cancelled: bool,
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    if cancelled:
        _cancel_after(job_id, 2)
    monkeypatch.setattr(locale, "getencoding", lambda: "cp1252")
    text_file = get_project_dir(job_id) / "pages" / "page0.png.txt"
    _ = text_file.write_bytes(b"\x81\xff")  # neither UTF-8 nor cp1252
    read_pages.clear()

    assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202

    job = (await client.get(f"/api/jobs/{job_id}")).json()
    assert (job["state"], job["error"]) == ("succeeded", None)
    assert read_pages == (["0", "2"] if cancelled else ["0", "1", "2"])
    assert text_file.with_name("page0.png.txt.damaged").read_bytes() == b"\x81\xff"


async def test_combined_text_comes_from_the_page_files(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path, read_pages: list[str]
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    pages_dir = get_project_dir(job_id) / "pages"
    # cp1252 text whose bytes are also valid UTF-8, and a page with no JSON.
    _ = (pages_dir / "page0.png.txt").write_bytes("Ã©".encode("cp1252"))
    _ = _sidecar(job_id, "page0.png").write_text(json.dumps({"text": "Ã©"}), encoding="utf-8")
    _sidecar(job_id, "page1.png").unlink()
    _ = (pages_dir / "page1.png.txt").write_text("from the text file", encoding="utf-8")
    spec, status = read_project(job_id)

    write_combined_txt(spec, status)

    combined = (get_project_dir(job_id) / "combined.txt").read_text(encoding="utf-8")
    assert combined.startswith("Ã©\n\nfrom the text file\n\n")


def _replace_with_an_older_scan(scan: Path) -> None:
    _ = scan.write_bytes(b"a different image")
    os.utime(scan, ns=(1_000_000_000, 1_000_000_000))  # a copy that keeps an older time


async def _assert_set_aside(client: AsyncClient, job_id: str, index: int) -> None:
    page = (await client.get(f"/api/pages/{job_id}/{index}")).json()
    assert page["replaced_edit"] == f"page{index}.old-scan-edit.txt"
    assert page["unverified_edit"] is False
    assert page["text"] != "MY EDIT"
    kept = get_project_dir(job_id) / "pages" / f"page{index}.png.old-scan-edit.txt"
    assert kept.read_text(encoding="utf-8") == "MY EDIT"


async def test_a_save_on_an_old_page_is_tied_to_the_scan_it_was_made_on(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path, read_pages: list[str]
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    _forget_scan_record(job_id, "page0.png")  # as v0.5.7 left it
    await _save_from_the_page(client, job_id, 0, "MY EDIT")
    _replace_with_an_older_scan(Path(source, "page0.png"))

    assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202

    await _assert_set_aside(client, job_id, 0)


@pytest.mark.parametrize("replaced", [False, True])
async def test_a_save_on_an_unread_page_is_tied_to_its_scan(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path, read_pages: list[str], *, replaced: bool
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    _cancel_after(job_id, 1)
    for suffix in ("json", "txt"):
        (get_project_dir(job_id) / "pages" / f"page1.png.{suffix}").unlink()
    await _save_from_the_page(client, job_id, 1, "MY EDIT")
    if replaced:
        _replace_with_an_older_scan(Path(source, "page1.png"))
    read_pages.clear()

    assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202

    assert read_pages == ["1", "2"]  # the save does not make the page a read one
    if replaced:
        await _assert_set_aside(client, job_id, 1)
    else:
        page = (await client.get(f"/api/pages/{job_id}/1")).json()
        assert (page["text"], page["replaced_edit"], page["unverified_edit"]) == ("MY EDIT", None, False)


async def test_an_identical_copy_keeps_an_edit_saved_on_an_old_page(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path, read_pages: list[str]
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    _forget_scan_record(job_id, "page0.png")
    await _save_from_the_page(client, job_id, 0, "MY EDIT")
    _touch_later(Path(source, "page0.png"))

    assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202

    page = (await client.get(f"/api/pages/{job_id}/0")).json()
    assert (page["text"], page["replaced_edit"], page["unverified_edit"]) == ("MY EDIT", None, False)


async def test_a_save_while_the_page_is_being_read_is_kept(
    client_with_source: tuple[AsyncClient, str],
    tmp_path: Path,
    use_fake_dispatcher: FakeStageDispatcher,
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    run_ocr_batch = use_fake_dispatcher.run_ocr_batch

    async def save_during_read(request: OcrBatchRequest) -> list[dict[str, object]]:
        saved = await client.put(f"/api/pages/{job_id}/0/text", json={"text": "MY EDIT"})
        assert saved.status_code == 200
        return await run_ocr_batch(request)

    with patch.object(use_fake_dispatcher, "run_ocr_batch", save_during_read):
        assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202

    page = (await client.get(f"/api/pages/{job_id}/0")).json()
    assert (page["text"], page["replaced_edit"], page["unverified_edit"]) == ("MY EDIT", None, False)


@pytest.mark.parametrize("saved_before", [False, True])
async def test_a_save_from_a_page_left_open_is_set_aside_after_its_scan_is_replaced(
    client_with_source: tuple[AsyncClient, str],
    tmp_path: Path,
    read_pages: list[str],
    *,
    saved_before: bool,
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    shown = await _shown_scan(client, job_id, 0)
    if saved_before:
        await _save(client, job_id, 0, text="FIRST EDIT", scan=shown)
    _replace_with_an_older_scan(Path(source, "page0.png"))
    await _save(client, job_id, 0, text="MY EDIT", scan=shown)

    assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202

    await _assert_set_aside(client, job_id, 0)


async def test_a_save_of_the_old_text_while_the_new_scan_is_read_is_set_aside(
    client_with_source: tuple[AsyncClient, str],
    tmp_path: Path,
    use_fake_dispatcher: FakeStageDispatcher,
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    shown = await _shown_scan(client, job_id, 0)
    _replace_with_an_older_scan(Path(source, "page0.png"))
    run_ocr_batch = use_fake_dispatcher.run_ocr_batch

    async def save_during_read(request: OcrBatchRequest) -> list[dict[str, object]]:
        await _save(client, job_id, 0, text="MY EDIT", scan=shown)
        return await run_ocr_batch(request)

    with patch.object(use_fake_dispatcher, "run_ocr_batch", save_during_read):
        assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202

    await _assert_set_aside(client, job_id, 0)


@pytest.mark.parametrize("record", ["source_image", "edit_scan"])
async def test_a_save_without_a_value_keeps_the_record_of_the_page(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path, read_pages: list[str], record: str
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    if record == "edit_scan":
        _forget_scan_record(job_id, "page0.png")
        await _save_from_the_page(client, job_id, 0, "first")
    before = json.loads(_sidecar(job_id, "page0.png").read_text(encoding="utf-8"))[record]
    _replace_with_an_older_scan(Path(source, "page0.png"))

    await _save(client, job_id, 0, text="MY EDIT", scan=None)

    after = json.loads(_sidecar(job_id, "page0.png").read_text(encoding="utf-8"))
    assert after[record] == before
    assert ("edit_scan" in after) is (record == "edit_scan")
    assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202
    await _assert_set_aside(client, job_id, 0)


async def test_a_save_without_a_value_on_an_old_page_asks_to_be_checked(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path, read_pages: list[str]
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    _forget_scan_record(job_id, "page0.png")

    await _save(client, job_id, 0, text="MY EDIT", scan=None)

    assert "edit_scan" not in json.loads(_sidecar(job_id, "page0.png").read_text(encoding="utf-8"))
    assert (await client.post(f"/api/jobs/{job_id}/rerun")).status_code == 202
    page = (await client.get(f"/api/pages/{job_id}/0")).json()
    assert (page["text"], page["unverified_edit"]) == ("MY EDIT", True)


@pytest.mark.parametrize("value", ["", "abc", "g" * 64, "A" * 64, "0" * 65, 7])
async def test_a_malformed_scan_value_is_refused(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path, read_pages: list[str], value: object
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")

    saved = await client.put(f"/api/pages/{job_id}/0/text", json={"text": "x", "scan_sha256": value})

    assert saved.status_code == 422


@pytest.mark.parametrize("unreadable", [False, True])
async def test_a_page_whose_scan_cannot_be_read_gives_no_value_and_saves(
    client_with_source: tuple[AsyncClient, str],
    tmp_path: Path,
    read_pages: list[str],
    *,
    unreadable: bool,
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    scan = Path(source, "page0.png")
    scan.unlink()
    if unreadable:
        scan.mkdir()  # exists, and cannot be read as a file

    assert await _shown_scan(client, job_id, 0) is None
    await _save_from_the_page(client, job_id, 0, "MY EDIT")


async def test_a_reload_of_an_unchanged_scan_does_not_hash_it_again(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path, read_pages: list[str]
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    first = await _shown_scan(client, job_id, 0)

    with patch("hashlib.file_digest", side_effect=AssertionError("hashed again")):
        assert await _shown_scan(client, job_id, 0) == first
        await _save(client, job_id, 0, text="MY EDIT", scan=first)


@pytest.mark.parametrize("suffix", ["png", "jpg"])
async def test_the_image_of_a_replaced_scan_is_not_served_under_the_old_value(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path, read_pages: list[str], suffix: str
) -> None:
    client, source = client_with_source
    scan = Path(source, f"page0.{suffix}")
    with Image.new("RGB", (8, 8), "red") as image:
        image.save(scan)
    if suffix == "jpg":
        Path(source, "page0.png").unlink()
    payload = {"name": "Book", "source_path": source, "output_dir": "", "engine": "doctr"}
    job_id = (await client.post("/api/jobs", json=payload)).json()["project_id"]
    shown = await _shown_scan(client, job_id, 0)
    url = f"/api/pages/{job_id}/0/image"
    first = await client.get(url, params={"scan": shown})
    assert first.status_code == 200
    with Image.new("RGB", (8, 8), "blue") as image:
        image.save(scan)
    os.utime(scan, ns=(1_000_000_000, 1_000_000_000))  # older than the cached transcode

    assert (await client.get(url, params={"scan": shown})).status_code == 409
    new = await _shown_scan(client, job_id, 0)
    assert new != shown
    served = await client.get(url, params={"scan": new})
    assert served.status_code == 200
    assert served.content != first.content
    assert (await client.get(url)).content == served.content


async def test_deleting_the_job_during_a_save_answers_404(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path, read_pages: list[str]
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")

    def delete_then_read(_spec: object, _page_idx: int) -> dict[str, object]:
        shutil.rmtree(get_project_dir(job_id))
        return {}

    with patch("pdomain_ocr_simple_gui.routes.pages._read_sidecar", delete_then_read):
        saved = await client.put(f"/api/pages/{job_id}/0/text", json={"text": "x"})

    assert saved.status_code == 404
    assert not get_project_dir(job_id).exists()


@pytest.mark.parametrize("whole_job", [True, False])
async def test_a_save_after_the_rerun_finished_says_to_check_it_until_confirmed(
    client_with_source: tuple[AsyncClient, str],
    tmp_path: Path,
    read_pages: list[str],
    *,
    whole_job: bool,
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    page_url = f"/api/pages/{job_id}/0"
    shown = await _shown_scan(client, job_id, 0)
    _replace_with_an_older_scan(Path(source, "page0.png"))
    stage = AsyncMock(return_value=AsyncMock(metadata={"pages": [{"type": "Page", "items": []}]}))
    rerun_url = f"/api/jobs/{job_id}/rerun" if whole_job else f"{page_url}/rerun"
    with patch.object(FakeStageDispatcher, "run_stage", stage, create=True):
        assert (await client.post(rerun_url)).status_code in (200, 202)
    new_text = (await client.get(page_url)).json()["text"]

    await _save(client, job_id, 0, text="OLD TEXT", scan=shown)

    page = (await client.get(page_url)).json()
    assert (page["text"], page["unverified_edit"]) == ("OLD TEXT", True)
    mirrored = json.loads((tmp_path / "out" / "page0.json").read_text(encoding="utf-8"))
    assert mirrored["text"] == new_text  # the new OCR text is still there

    await _save(client, job_id, 0, text="OLD TEXT", scan=None)
    assert await _unverified(client, job_id) is True
    notice_scan = await _shown_scan(client, job_id, 0)
    _ = Path(source, "page0.png").write_bytes(b"replaced once more")
    await _confirm(client, job_id, text="OLD TEXT", scan=notice_scan)
    assert await _unverified(client, job_id) is True  # the notice comes back

    await _confirm(client, job_id, text="OLD TEXT", scan=await _shown_scan(client, job_id, 0))

    assert await _unverified(client, job_id) is False


async def test_a_page_loaded_after_its_scan_was_replaced_says_to_check_the_edit(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path, read_pages: list[str]
) -> None:
    client, source = client_with_source
    job_id = await _run_three_pages(client, source, tmp_path / "out")
    await _save_from_the_page(client, job_id, 0, "MY EDIT")
    assert (await client.get(f"/api/pages/{job_id}/0")).json()["unverified_edit"] is False
    _replace_with_an_older_scan(Path(source, "page0.png"))

    assert (await client.get(f"/api/pages/{job_id}/0")).json()["unverified_edit"] is True


async def test_a_scan_with_a_long_name_can_be_shown(
    client_with_source: tuple[AsyncClient, str], tmp_path: Path, read_pages: list[str]
) -> None:
    client, source = client_with_source
    Path(source, "page0.png").unlink()
    with Image.new("RGB", (8, 8), "red") as image:
        image.save(Path(source, "p" * 194 + ".tiff"))
    payload = {"name": "Book", "source_path": source, "output_dir": "", "engine": "doctr"}
    job_id = (await client.post("/api/jobs", json=payload)).json()["project_id"]

    assert (await client.get(f"/api/pages/{job_id}/0/image")).status_code == 200
    (cached,) = get_project_dir(job_id).glob("*.viewer.png")
    assert len(cached.name) < 40
