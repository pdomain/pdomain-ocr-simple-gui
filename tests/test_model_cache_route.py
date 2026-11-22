from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import TypedDict

from fastapi.testclient import TestClient

from pdomain_ocr_simple_gui import model_download
from pdomain_ocr_simple_gui.app import create_app
from pdomain_ocr_simple_gui.desktop_runtime import DesktopRuntime
from pdomain_ocr_simple_gui.instance import new_instance_record
from pdomain_ocr_simple_gui.lifecycle import ActivityToken, LifecycleController, LifecycleRejectedError
from pdomain_ocr_simple_gui.routes import model_cache


class _DownloadFileBody(TypedDict):
    filename: str
    state: str


class _DownloadBody(TypedDict):
    id: str
    name: str
    state: str
    progress_message: str | None
    error: str | None
    files: list[_DownloadFileBody]


def _clear_hf_cache_env(monkeypatch) -> None:
    monkeypatch.delenv("HF_HUB_CACHE", raising=False)
    monkeypatch.delenv("HUGGINGFACE_HUB_CACHE", raising=False)
    monkeypatch.delenv("HF_HOME", raising=False)
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)


def test_incomplete_download_bytes_counts_only_unfinished_blobs(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    blobs = tmp_path / "models--pdomain--pdomain-ocr-models" / "blobs"
    blobs.mkdir(parents=True)
    (blobs / "weights.incomplete").write_bytes(b"12345")
    (blobs / "done").write_bytes(b"finished-file")

    assert model_cache.incomplete_download_bytes() == 5


def test_download_progress_names_the_growing_file() -> None:
    model_download.reset_model_download_state()
    try:
        model_download.note_download_bytes(12_000_000)
        assert model_download.snapshot().progress_message is None
        with model_download._lock:
            model_download._job.state = "running"
            model_download._job.files[0].state = "downloading"
        model_download.note_download_bytes(12_000_000)
        assert model_download.snapshot().progress_message == (
            "Downloading detection/pdomain-all-detection-model-finetuned.pt — 12 MB"
        )
        model_download.note_download_bytes(0)
        assert (
            model_download.snapshot().progress_message
            == "Downloading detection/pdomain-all-detection-model-finetuned.pt"
        )
        model_download.note_download_bytes(50_000_000, 200_000_000)
        snapshot = model_download.snapshot()
        assert snapshot.bytes_downloaded == 50_000_000
        assert snapshot.bytes_total == 200_000_000
    finally:
        model_download.reset_model_download_state()


def test_hub_progress_reports_bytes_before_the_file_grows() -> None:
    model_download.reset_model_download_state()
    try:
        with model_download._lock:
            model_download._job.state = "running"
            model_download._job.files[0].state = "downloading"
        with model_download._follow_hub_progress():
            from huggingface_hub.utils.tqdm import tqdm

            bar = tqdm(total=200_000_000, disable=True)
            bar.update(50_000_000)
            midway = model_download.snapshot()
            bar.update(150_000_000)
            small = tqdm(total=2_000, disable=True)
            small.update(2_000)
        assert midway.bytes_downloaded == 50_000_000
        snapshot = model_download.snapshot()
        assert snapshot.bytes_downloaded == 200_000_000
        assert snapshot.bytes_total == 200_000_000
        assert snapshot.progress_message == (
            "Downloading detection/pdomain-all-detection-model-finetuned.pt — 200 MB"
        )
    finally:
        model_download.reset_model_download_state()


def test_get_model_cache_status_reports_uncached_paths(monkeypatch, tmp_path: Path) -> None:
    _clear_hf_cache_env(monkeypatch)
    monkeypatch.delenv("PDOMAIN_API_TOKEN", raising=False)
    monkeypatch.setenv("HF_HOME", str(tmp_path / "hf"))
    monkeypatch.setattr(model_cache, "_try_cached_path", lambda filename: None)

    client = TestClient(create_app())
    resp = client.get("/api/models/cache")

    assert resp.status_code == 200
    data = resp.json()
    assert data == {
        "repo": "pdomain/pdomain-ocr-models",
        "cache_root": str(tmp_path / "hf" / "hub"),
        "cached": False,
        "files": [
            {
                "filename": "detection/pdomain-all-detection-model-finetuned.pt",
                "cached": False,
                "path": None,
            },
            {
                "filename": "recognition/pdomain-all-recognition-model-finetuned.pt",
                "cached": False,
                "path": None,
            },
        ],
    }


def test_get_model_cache_status_expands_hf_hub_cache(monkeypatch, tmp_path: Path) -> None:
    _clear_hf_cache_env(monkeypatch)
    monkeypatch.delenv("PDOMAIN_API_TOKEN", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HF_HUB_CACHE", "~/hf-hub")
    monkeypatch.setattr(model_cache, "_try_cached_path", lambda filename: None)

    client = TestClient(create_app())
    resp = client.get("/api/models/cache")

    assert resp.status_code == 200
    assert resp.json()["cache_root"] == str(tmp_path / "home" / "hf-hub")


def test_get_model_cache_status_honors_legacy_huggingface_hub_cache(monkeypatch, tmp_path: Path) -> None:
    _clear_hf_cache_env(monkeypatch)
    monkeypatch.delenv("PDOMAIN_API_TOKEN", raising=False)
    monkeypatch.setenv("HUGGINGFACE_HUB_CACHE", str(tmp_path / "legacy-hub"))
    monkeypatch.setenv("HF_HOME", str(tmp_path / "hf-home"))
    monkeypatch.setattr(model_cache, "_try_cached_path", lambda filename: None)

    client = TestClient(create_app())
    resp = client.get("/api/models/cache")

    assert resp.status_code == 200
    assert resp.json()["cache_root"] == str(tmp_path / "legacy-hub")


def test_get_model_cache_status_expands_hf_home(monkeypatch, tmp_path: Path) -> None:
    _clear_hf_cache_env(monkeypatch)
    monkeypatch.delenv("PDOMAIN_API_TOKEN", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HF_HOME", "~/hf")
    monkeypatch.setattr(model_cache, "_try_cached_path", lambda filename: None)

    client = TestClient(create_app())
    resp = client.get("/api/models/cache")

    assert resp.status_code == 200
    assert resp.json()["cache_root"] == str(tmp_path / "home" / "hf" / "hub")


def test_post_precache_downloads_and_returns_paths(monkeypatch, tmp_path: Path) -> None:
    _clear_hf_cache_env(monkeypatch)
    monkeypatch.delenv("PDOMAIN_API_TOKEN", raising=False)
    det = tmp_path / "det.pt"
    reco = tmp_path / "reco.pt"
    det.write_bytes(b"det")
    reco.write_bytes(b"reco")
    monkeypatch.setenv("HF_HOME", str(tmp_path / "hf"))
    monkeypatch.setattr(model_cache, "resolve_ocr_models", lambda: (det, reco))

    client = TestClient(create_app())
    resp = client.post("/api/models/precache")

    assert resp.status_code == 200
    data = resp.json()
    assert data == {
        "repo": "pdomain/pdomain-ocr-models",
        "cache_root": str(tmp_path / "hf" / "hub"),
        "cached": True,
        "files": [
            {
                "filename": "detection/pdomain-all-detection-model-finetuned.pt",
                "cached": True,
                "path": str(det),
            },
            {
                "filename": "recognition/pdomain-all-recognition-model-finetuned.pt",
                "cached": True,
                "path": str(reco),
            },
        ],
    }


def _download_body(payload: object) -> _DownloadBody:
    if not isinstance(payload, dict):
        raise AssertionError("download status is not an object")
    job_id = payload.get("id")
    name = payload.get("name")
    state = payload.get("state")
    progress_message = payload.get("progress_message")
    error = payload.get("error")
    files = payload.get("files")
    if not isinstance(job_id, str) or not isinstance(name, str) or not isinstance(state, str):
        raise AssertionError("download status is missing its job fields")
    if progress_message is not None and not isinstance(progress_message, str):
        raise AssertionError("progress_message is not a string")
    if error is not None and not isinstance(error, str):
        raise AssertionError("error is not a string")
    if not isinstance(files, list):
        raise AssertionError("download status has no files")
    parsed_files: list[_DownloadFileBody] = []
    for item in files:
        if not isinstance(item, dict):
            raise AssertionError("file status is not an object")
        filename = item.get("filename")
        file_state = item.get("state")
        if not isinstance(filename, str) or not isinstance(file_state, str):
            raise AssertionError("file status fields are not strings")
        parsed_files.append({"filename": filename, "state": file_state})
    return {
        "id": job_id,
        "name": name,
        "state": state,
        "progress_message": progress_message,
        "error": error,
        "files": parsed_files,
    }


def _wait_for_download(client: TestClient) -> _DownloadBody:
    body = _download_body(client.get("/api/models/download").json())
    for _ in range(50):
        if body["state"] in {"succeeded", "failed"}:
            return body
        time.sleep(0.02)
        body = _download_body(client.get("/api/models/download").json())
    return body


def test_model_download_job_skips_when_cached(monkeypatch, tmp_path: Path) -> None:
    model_download.reset_model_download_state()
    monkeypatch.delenv("PDOMAIN_API_TOKEN", raising=False)
    cached = tmp_path / "model.pt"
    cached.write_bytes(b"model")
    monkeypatch.setattr(model_cache, "_try_cached_path", lambda filename: cached)
    seen: list[str] = []

    def fake_download(repo: str, filename: str, revision: str | None, sidecars: tuple[str, ...] = ()) -> Path:
        seen.append(filename)
        return cached

    monkeypatch.setattr("pdomain_book_tools.hf.download.hf_download", fake_download)
    client = TestClient(create_app())
    started = client.post("/api/models/download")

    assert started.status_code == 200
    body = _download_body(started.json())
    model_download.reset_model_download_state()
    assert body["state"] == "succeeded"
    assert body["progress_message"] == "OCR models are ready."
    assert seen == []


def test_second_download_request_does_not_start_another_job(monkeypatch, tmp_path: Path) -> None:
    model_download.reset_model_download_state()
    monkeypatch.delenv("PDOMAIN_API_TOKEN", raising=False)
    monkeypatch.setattr(model_cache, "_try_cached_path", lambda filename: None)
    started = threading.Event()
    release = threading.Event()
    seen: list[str] = []

    def fake_download(repo: str, filename: str, revision: str | None, sidecars: tuple[str, ...] = ()) -> Path:
        seen.append(filename)
        started.set()
        if not release.wait(timeout=2):
            message = "download test timed out"
            raise OSError(message)
        return tmp_path / filename

    monkeypatch.setattr("pdomain_book_tools.hf.download.hf_download", fake_download)
    client = TestClient(create_app())
    _ = client.post("/api/models/download")
    assert started.wait(timeout=2)
    second = client.post("/api/models/download")
    assert second.status_code == 200
    assert _download_body(second.json())["state"] in {"queued", "running"}
    release.set()
    body = _wait_for_download(client)
    model_download.reset_model_download_state()
    assert body["state"] == "succeeded"
    assert seen == [
        "detection/pdomain-all-detection-model-finetuned.pt",
        "recognition/pdomain-all-recognition-model-finetuned.pt",
    ]


def test_model_download_job_reports_each_file(monkeypatch, tmp_path: Path) -> None:
    model_download.reset_model_download_state()
    monkeypatch.delenv("PDOMAIN_API_TOKEN", raising=False)
    monkeypatch.setattr(model_cache, "_try_cached_path", lambda filename: None)
    seen: list[str] = []

    def fake_download(repo: str, filename: str, revision: str | None, sidecars: tuple[str, ...] = ()) -> Path:
        seen.append(filename)
        return tmp_path / filename

    monkeypatch.setattr("pdomain_book_tools.hf.download.hf_download", fake_download)
    client = TestClient(create_app())
    started = client.post("/api/models/download")

    assert started.status_code == 200
    assert started.json()["id"] == "model-download"
    assert started.json()["name"] == "Download OCR models"
    body = _wait_for_download(client)
    model_download.reset_model_download_state()
    assert body["state"] == "succeeded"
    assert body["progress_message"] == "OCR models are ready."
    assert [item["state"] for item in body["files"]] == ["cached", "cached"]
    assert seen == [
        "detection/pdomain-all-detection-model-finetuned.pt",
        "recognition/pdomain-all-recognition-model-finetuned.pt",
    ]


def test_model_download_job_records_a_failure(monkeypatch) -> None:
    model_download.reset_model_download_state()
    monkeypatch.delenv("PDOMAIN_API_TOKEN", raising=False)
    monkeypatch.setattr(model_cache, "_try_cached_path", lambda filename: None)

    def fail_download(repo: str, filename: str, revision: str | None, sidecars: tuple[str, ...] = ()) -> Path:
        raise OSError(f"could not download {filename}")

    monkeypatch.setattr("pdomain_book_tools.hf.download.hf_download", fail_download)
    client = TestClient(create_app())
    _ = client.post("/api/models/download")
    body = _wait_for_download(client)
    model_download.reset_model_download_state()
    assert body["state"] == "failed"
    assert body["progress_message"] == "The OCR model download failed."
    assert body["error"] == "could not download detection/pdomain-all-detection-model-finetuned.pt"
    assert body["files"][0]["state"] == "failed"


def test_model_download_holds_desktop_activity_until_finished(monkeypatch, tmp_path: Path) -> None:
    model_download.reset_model_download_state()
    monkeypatch.delenv("PDOMAIN_API_TOKEN", raising=False)
    monkeypatch.setattr(model_cache, "_try_cached_path", lambda filename: None)
    started = threading.Event()
    release = threading.Event()

    def fake_download(repo: str, filename: str, revision: str | None, sidecars: tuple[str, ...] = ()) -> Path:
        started.set()
        if not release.wait(timeout=2):
            message = "download test timed out"
            raise OSError(message)
        return tmp_path / filename

    monkeypatch.setattr("pdomain_book_tools.hf.download.hf_download", fake_download)
    record = new_instance_record("http://127.0.0.1:8765")
    controller = LifecycleController(
        record.instance_id,
        request_exit=threading.Event().set,
        keep_running=True,
    )
    app = create_app()
    app.state.desktop_runtime = DesktopRuntime(record, controller)
    with TestClient(app) as client:
        _ = client.post("/api/models/download")
        assert started.wait(timeout=2)
        assert "model_download" in controller.snapshot().activity_kinds
        worker = model_download._runtime.thread
        assert worker is not None
        assert worker.daemon is False
        release.set()
        body = _wait_for_download(client)
    model_download.reset_model_download_state()
    assert body["state"] == "succeeded"
    assert controller.snapshot().activity_count == 0


def test_model_download_rejects_start_when_desktop_activity_is_rejected(monkeypatch) -> None:
    model_download.reset_model_download_state()
    monkeypatch.delenv("PDOMAIN_API_TOKEN", raising=False)
    monkeypatch.setattr(model_cache, "_try_cached_path", lambda filename: None)
    record = new_instance_record("http://127.0.0.1:8765")
    controller = LifecycleController(
        record.instance_id,
        request_exit=threading.Event().set,
        keep_running=True,
    )

    begin_activity = controller.begin_activity

    def reject_download_activity(instance_id: str, kind: str) -> ActivityToken:
        if kind == "model_download":
            raise LifecycleRejectedError("test lifecycle rejection")
        return begin_activity(instance_id, kind)

    monkeypatch.setattr(controller, "begin_activity", reject_download_activity)
    app = create_app()
    app.state.desktop_runtime = DesktopRuntime(record, controller)
    with TestClient(app) as client:
        response = client.post("/api/models/download")

    assert response.status_code == 503
    assert response.json()["detail"] == "server shutdown is in progress"
    assert model_download._runtime.thread is None
    assert model_download.snapshot().state == "idle"


def test_failed_download_releases_its_own_activity_after_retry_starts(monkeypatch, tmp_path: Path) -> None:
    model_download.reset_model_download_state()
    monkeypatch.setattr(model_cache, "_try_cached_path", lambda filename: None)
    failure_published = threading.Event()
    release_failed_worker = threading.Event()
    release_retry_worker = threading.Event()
    calls: list[str] = []
    finish = model_download._finish

    def pause_after_failure(
        state: model_download.DownloadState, message: str | None, error: str | None
    ) -> None:
        finish(state, message, error)
        if state == "failed":
            failure_published.set()
            assert release_failed_worker.wait(timeout=2)

    def fake_download(repo: str, filename: str, revision: str | None, sidecars: tuple[str, ...] = ()) -> Path:
        if not failure_published.is_set():
            raise OSError("first attempt failed")
        assert release_retry_worker.wait(timeout=2)
        return tmp_path / filename

    monkeypatch.setattr(model_download, "_finish", pause_after_failure)
    monkeypatch.setattr("pdomain_book_tools.hf.download.hf_download", fake_download)
    try:
        model_download.ensure_model_download(lambda: calls.append("failed"))
        failed_worker = model_download._runtime.thread
        assert failed_worker is not None
        assert failure_published.wait(timeout=2)
        model_download.ensure_model_download(lambda: calls.append("retry"))
        retry_worker = model_download._runtime.thread
        assert retry_worker is not None and retry_worker is not failed_worker
        release_failed_worker.set()
        failed_worker.join(timeout=2)
        assert calls == ["failed"]
        release_retry_worker.set()
        retry_worker.join(timeout=2)
        assert calls == ["failed", "retry"]
        assert model_download.snapshot().state == "succeeded"
    finally:
        release_failed_worker.set()
        release_retry_worker.set()
        model_download.reset_model_download_state()
