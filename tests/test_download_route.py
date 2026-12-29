"""Tests for GET /api/jobs/{id}/download — streams a results zip."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pdomain_ocr_simple_gui.app import create_app
from pdomain_ocr_simple_gui.models import PageResult, ProjectSpec, ProjectStatus
from pdomain_ocr_simple_gui.storage import get_project_dir, read_project, write_project


def _make_job(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    job_id: str = "job-1",
    *,
    txt_files: list[str] | None = None,
    json_files: list[str] | None = None,
    image_files: list[str] | None = None,
) -> Path:
    """Materialize a one-page job: its own files in storage + populate output_dir.

    Returns the output_dir path.
    """
    projects_root = tmp_path / "projects"
    output_dir = tmp_path / "outputs" / job_id
    output_dir.mkdir(parents=True)
    monkeypatch.setenv("PD_OCR_SIMPLE_GUI_PROJECTS_ROOT", str(projects_root))
    monkeypatch.setenv("PD_OCR_SIMPLE_GUI_OUTPUT_ROOT", str(tmp_path / "outputs"))

    now = datetime.now(UTC)
    spec = ProjectSpec(
        project_id=job_id,
        name="combined",
        source_path=str(tmp_path / "src"),
        output_dir=str(output_dir),
        engine="doctr",
        language="en",
        created_at=now,
        last_opened_at=now,
    )
    status = ProjectStatus(
        project_id=job_id,
        state="succeeded",
        page_count=1,
        pages_done=1,
        pages=[PageResult(page_idx=0, page_name="page-001.png", state="succeeded")],
    )
    write_project(spec, status)
    project = get_project_dir(job_id)
    (project / "pages").mkdir()
    for own in ("pages/page-001.png.txt", "pages/page-001.png.json", "combined.txt"):
        (project / own).touch()

    for name in txt_files or []:
        (output_dir / name).write_text("text content")
    for name in json_files or []:
        (output_dir / name).write_text(json.dumps({"k": "v"}))
    for name in image_files or []:
        (output_dir / name).write_bytes(b"\x89PNG fake")

    return output_dir


def test_download_streams_zip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Happy path: job output dir exists → 200 with a valid zip containing all files."""
    _make_job(
        tmp_path,
        monkeypatch,
        txt_files=["page-001.txt", "combined.txt"],
        json_files=["page-001.json"],
    )
    client = TestClient(create_app())
    resp = client.get("/api/jobs/job-1/download")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/zip"
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    names = set(zf.namelist())
    assert "page-001.txt" in names
    assert "combined.txt" in names
    assert "page-001.json" in names


def test_download_leaves_out_other_files_in_the_output_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A folder that the user chose can hold text and JSON that is not from this job."""
    output = _make_job(
        tmp_path,
        monkeypatch,
        txt_files=["page-001.txt", "page-002.txt", "combined.txt", "my-notes.txt"],
        json_files=["page-001.json", "settings.json"],
    )
    (output / "private").mkdir()
    (output / "private/page-001.txt").touch()
    # Page 2 was never read, so its text file is not from this job.
    spec, status = read_project("job-1")
    unread = PageResult(page_idx=1, page_name="page-002.png", state="cancelled")
    write_project(spec, status.model_copy(update={"pages": [*status.pages, unread]}))

    resp = TestClient(create_app()).get("/api/jobs/job-1/download")

    with zipfile.ZipFile(io.BytesIO(resp.content)) as archive:
        assert sorted(archive.namelist()) == ["combined.txt", "page-001.json", "page-001.txt"]


def test_download_missing_job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """404 when the job (or its output directory) does not exist."""
    monkeypatch.setenv("PD_OCR_SIMPLE_GUI_PROJECTS_ROOT", str(tmp_path / "projects"))
    monkeypatch.setenv("PD_OCR_SIMPLE_GUI_OUTPUT_ROOT", str(tmp_path / "outputs"))
    client = TestClient(create_app())
    resp = client.get("/api/jobs/missing/download")
    assert resp.status_code == 404


def test_download_finds_legacy_job_in_configured_data_root(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "relocated"
    monkeypatch.setenv("PD_OCR_SIMPLE_GUI_DATA_ROOT", str(root))
    monkeypatch.delenv("PD_OCR_SIMPLE_GUI_OUTPUT_ROOT")
    output = root / "outputs" / "legacy-job"
    output.mkdir(parents=True)
    _ = (output / "page.txt").write_text("relocated OCR")

    response = TestClient(create_app()).get("/api/jobs/legacy-job/download")

    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert archive.read("page.txt") == b"relocated OCR"


def test_download_include_text_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """?include=text returns only .txt files and no images."""
    _make_job(
        tmp_path,
        monkeypatch,
        txt_files=["page-001.txt", "combined.txt"],
        json_files=["page-001.json"],
        image_files=["page-001.png"],
    )
    client = TestClient(create_app())
    resp = client.get("/api/jobs/job-1/download?include=text")
    assert resp.status_code == 200
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    names = set(zf.namelist())
    assert "page-001.txt" in names
    assert "combined.txt" in names
    assert "page-001.json" not in names
    assert "page-001.png" not in names


def test_download_include_json_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """?include=json returns only .json files (plus images)."""
    _make_job(
        tmp_path,
        monkeypatch,
        txt_files=["page-001.txt"],
        json_files=["page-001.json"],
        image_files=["page-001.png"],
    )
    client = TestClient(create_app())
    resp = client.get("/api/jobs/job-1/download?include=json")
    assert resp.status_code == 200
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    names = set(zf.namelist())
    assert "page-001.json" in names
    assert "page-001.txt" not in names
    assert "page-001.png" not in names


def test_download_include_both_explicit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """?include=text,json (and text+json) returns both."""
    _make_job(
        tmp_path,
        monkeypatch,
        txt_files=["page-001.txt"],
        json_files=["page-001.json"],
    )
    client = TestClient(create_app())
    for value in ("text,json", "text+json", "json,text"):
        resp = client.get(f"/api/jobs/job-1/download?include={value}")
        assert resp.status_code == 200, f"include={value} got {resp.status_code}"
        zf = zipfile.ZipFile(io.BytesIO(resp.content))
        names = set(zf.namelist())
        assert "page-001.txt" in names
        assert "page-001.json" in names


def test_download_default_is_both(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No ?include returns text + json (default)."""
    _make_job(
        tmp_path,
        monkeypatch,
        txt_files=["page-001.txt"],
        json_files=["page-001.json"],
    )
    client = TestClient(create_app())
    resp = client.get("/api/jobs/job-1/download")
    assert resp.status_code == 200
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    names = set(zf.namelist())
    assert "page-001.txt" in names
    assert "page-001.json" in names


def test_download_invalid_include_value(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """?include=garbage returns 400 with a clear message."""
    _make_job(
        tmp_path,
        monkeypatch,
        txt_files=["page-001.txt"],
    )
    client = TestClient(create_app())
    resp = client.get("/api/jobs/job-1/download?include=garbage")
    assert resp.status_code == 400
    body = resp.json()
    assert "include" in str(body).lower()
