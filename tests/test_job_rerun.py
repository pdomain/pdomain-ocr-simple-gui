"""A full rerun keeps saved edits, and an unfinished job reads only the pages it still needs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest

from pdomain_ocr_simple_gui.storage import read_project, write_project

if TYPE_CHECKING:
    from collections.abc import Generator

    from httpx import AsyncClient
    from pdomain_ops.gpu.types import OcrBatchRequest

    from pdomain_ocr_simple_gui.models import ApiJobState
    from pdomain_ocr_simple_gui.testing.fake_dispatcher import FakeStageDispatcher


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
