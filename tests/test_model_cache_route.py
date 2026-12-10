from __future__ import annotations

import sys
import threading
import time
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict

import pytest
from fastapi.testclient import TestClient

from pdomain_ocr_simple_gui import model_download
from pdomain_ocr_simple_gui.app import create_app
from pdomain_ocr_simple_gui.desktop_runtime import DesktopRuntime
from pdomain_ocr_simple_gui.instance import new_instance_record
from pdomain_ocr_simple_gui.lifecycle import ActivityToken, LifecycleController, LifecycleRejectedError
from pdomain_ocr_simple_gui.routes import model_cache

if TYPE_CHECKING:
    from collections.abc import Callable

_installed_model_components = model_download._model_components
# Waits return as soon as the event fires; the bound only stops a hung test on a loaded machine.
_EVENT_TIMEOUT = 30.0


@pytest.fixture(autouse=True)
def _disable_registry_for_mock_hf_download(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(model_download, "_model_components", lambda: None)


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
    monkeypatch.setenv("HF_HOME", str(tmp_path / "hf"))
    paths = {model_cache.DEFAULT_DET_FILENAME: det, model_cache.DEFAULT_RECO_FILENAME: reco}

    def fetch(_repo: str, filename: str, _revision: str | None, *, sidecars: tuple[str, ...]) -> Path:
        assert sidecars
        path = paths[filename]
        path.write_bytes(b"model")
        return path

    def cached_path(filename: str) -> Path | None:
        path = paths[filename]
        return path if path.is_file() else None

    monkeypatch.setattr("pdomain_book_tools.hf.download.hf_download", fetch)
    monkeypatch.setattr(model_cache, "_try_cached_path", cached_path)
    model_download.reset_model_download_state()
    client = TestClient(create_app())
    try:
        resp = client.post("/api/models/precache")
    finally:
        model_download.reset_model_download_state()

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


def test_macos_cached_model_claims_only_registered_entries(monkeypatch, tmp_path: Path) -> None:
    from importlib import import_module

    registry_module = pytest.importorskip("pdomain_ops.suite.components")
    model_components = import_module("pdomain_ops.suite.model_components")
    from pdomain_ocr_simple_gui.constants import APP_ID

    monkeypatch.setenv("PD_SUITE_DATA_DIR", str(tmp_path / "suite"))
    monkeypatch.setattr(model_download, "_model_components", _installed_model_components)
    cache = tmp_path / "hub"
    revision = "1" * 40
    detection = model_components.ModelCacheEntry(
        cache, model_cache.DEFAULT_HF_REPO, revision, model_cache.DEFAULT_DET_FILENAME
    )
    recognition = model_components.ModelCacheEntry(
        cache, model_cache.DEFAULT_HF_REPO, revision, model_cache.DEFAULT_RECO_FILENAME
    )
    registry = registry_module.ComponentRegistry()
    detection.path.parent.mkdir(parents=True)
    recognition.path.parent.mkdir(parents=True)
    recognition.path.write_bytes(b"pre-existing")
    registry.acquire(
        "model",
        detection.identity,
        "pdomain-ocr-cli",
        "installer",
        probe=detection.fingerprint,
        install=lambda: detection.path.write_bytes(b"tracked"),
    )
    paths = {
        model_cache.DEFAULT_DET_FILENAME: detection.path,
        model_cache.DEFAULT_RECO_FILENAME: recognition.path,
    }
    monkeypatch.setenv("HF_HUB_CACHE", str(cache))
    monkeypatch.setattr(model_cache, "_try_cached_path", paths.get)
    with monkeypatch.context() as macos:
        macos.setattr(sys, "platform", "darwin")
        model_download.claim_cached_models(source="installer")

    (record,) = registry.list()
    assert record.identity == detection.identity
    assert record.claims == ("pdomain-ocr-cli", APP_ID)
    assert record.installed_by == "pdomain-ocr-cli"


@pytest.mark.parametrize("existing_detection", [False, True])
def test_legacy_download_does_not_adopt_unverified_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, existing_detection: bool
) -> None:
    from importlib import import_module

    registry_module = pytest.importorskip("pdomain_ops.suite.components")
    model_components = import_module("pdomain_ops.suite.model_components")

    monkeypatch.setenv("PD_SUITE_DATA_DIR", str(tmp_path / "suite"))
    monkeypatch.setattr(model_download, "_model_components", _installed_model_components)
    monkeypatch.setattr(model_download, "_guarded_fetcher", lambda _source: None)
    cache = tmp_path / "hub"
    monkeypatch.setenv("HF_HUB_CACHE", str(cache))
    revision = "a" * 40
    names = (model_cache.DEFAULT_DET_FILENAME, model_cache.DEFAULT_RECO_FILENAME)
    entries = {
        name: model_components.ModelCacheEntry(cache, model_cache.DEFAULT_HF_REPO, revision, name)
        for name in names
    }
    paths = {name: entry.path for name, entry in entries.items()}
    detection = paths[names[0]]
    if existing_detection:
        detection.parent.mkdir(parents=True)
        detection.write_bytes(b"external detection model")

    def resolve(repo: str, *, cache_dir: str, ignore_patterns: str) -> str:
        assert repo == model_cache.DEFAULT_HF_REPO
        assert Path(cache_dir) == cache
        assert ignore_patterns == "*"
        return str(detection.parents[1])

    fetched: list[str] = []

    def fetch(repo: str, filename: str, requested: str, *, sidecars: tuple[str, ...]) -> Path:
        assert repo == model_cache.DEFAULT_HF_REPO
        assert requested == revision
        assert sidecars
        path = paths[filename]
        if not path.is_file():
            digest = sha256(filename.encode()).hexdigest()
            shared_blob = cache / "blobs" / digest[:2] / digest
            shared_blob.parent.mkdir(parents=True, exist_ok=True)
            shared_blob.write_bytes(b"new model")
            alias = path.parents[3] / "blobs" / digest
            alias.parent.mkdir(parents=True, exist_ok=True)
            alias.symlink_to(shared_blob)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.symlink_to(Path("../../..") / "blobs" / digest)
        fetched.append(filename)
        return path

    monkeypatch.setattr("huggingface_hub.snapshot_download", resolve)
    monkeypatch.setattr("pdomain_book_tools.hf.download.hf_download", fetch)

    def cached_path(filename: str) -> Path | None:
        path = paths[filename]
        return path if path.is_file() else None

    monkeypatch.setattr(model_cache, "_try_cached_path", cached_path)
    with monkeypatch.context() as macos:
        macos.setattr(sys, "platform", "darwin")
        model_download.reset_model_download_state()
        try:
            done = threading.Event()
            _ = model_download.ensure_model_download(done.set, source="installer")
            assert done.wait(timeout=_EVENT_TIMEOUT)
            assert model_download.snapshot().state == "succeeded"
        finally:
            model_download.reset_model_download_state()

    assert fetched == list(names)
    registry = registry_module.ComponentRegistry()
    assert not registry.list()
    if existing_detection:
        assert detection.read_bytes() == b"external detection model"


@pytest.mark.parametrize("failure", ["registry-before", "registry-after", "download"])
def test_model_registry_failure_does_not_fail_or_repeat_download(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failure: str
) -> None:
    calls: list[str] = []
    finished = threading.Event()

    def track(source: str, download: Callable[[], None], *, revision: str | None) -> None:
        assert source == "installer"
        assert revision is None
        if failure == "registry-before":
            raise OSError("Could not read registry")
        download()
        if failure == "registry-after":
            raise OSError("Could not write registry")

    def download(_repo: str, filename: str, _revision: str | None, *, sidecars: tuple[str, ...]) -> Path:
        assert sidecars
        calls.append(filename)
        if failure == "download":
            raise OSError("Could not fetch model")
        return tmp_path / filename

    monkeypatch.setattr(model_cache, "_try_cached_path", lambda _filename: None)
    monkeypatch.setattr(model_download, "_track_model_entries", track)
    monkeypatch.setattr("pdomain_book_tools.hf.download.hf_download", download)
    model_download.reset_model_download_state()
    try:
        _ = model_download.ensure_model_download(finished.set, source="installer")
        assert finished.wait(timeout=_EVENT_TIMEOUT)
        status = model_download.snapshot()
        if failure == "download":
            assert status.state == "failed"
            assert status.error == "Could not fetch model"
            assert calls == [model_cache.DEFAULT_DET_FILENAME]
        else:
            assert status.state == "succeeded"
            assert calls == [model_cache.DEFAULT_DET_FILENAME, model_cache.DEFAULT_RECO_FILENAME]
    finally:
        model_download.reset_model_download_state()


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
        if not release.wait(timeout=_EVENT_TIMEOUT):
            message = "download test timed out"
            raise OSError(message)
        return tmp_path / filename

    monkeypatch.setattr("pdomain_book_tools.hf.download.hf_download", fake_download)
    client = TestClient(create_app())
    _ = client.post("/api/models/download")
    assert started.wait(timeout=_EVENT_TIMEOUT)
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
        if not release.wait(timeout=_EVENT_TIMEOUT):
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
        assert started.wait(timeout=_EVENT_TIMEOUT)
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
            assert release_failed_worker.wait(timeout=_EVENT_TIMEOUT)

    def fake_download(repo: str, filename: str, revision: str | None, sidecars: tuple[str, ...] = ()) -> Path:
        if not failure_published.is_set():
            raise OSError("first attempt failed")
        assert release_retry_worker.wait(timeout=_EVENT_TIMEOUT)
        return tmp_path / filename

    monkeypatch.setattr(model_download, "_finish", pause_after_failure)
    monkeypatch.setattr("pdomain_book_tools.hf.download.hf_download", fake_download)
    try:
        model_download.ensure_model_download(lambda: calls.append("failed"))
        failed_worker = model_download._runtime.thread
        assert failed_worker is not None
        assert failure_published.wait(timeout=_EVENT_TIMEOUT)
        model_download.ensure_model_download(lambda: calls.append("retry"))
        retry_worker = model_download._runtime.thread
        assert retry_worker is not None and retry_worker is not failed_worker
        release_failed_worker.set()
        failed_worker.join(timeout=_EVENT_TIMEOUT)
        assert calls == ["failed"]
        release_retry_worker.set()
        retry_worker.join(timeout=_EVENT_TIMEOUT)
        assert calls == ["failed", "retry"]
        assert model_download.snapshot().state == "succeeded"
    finally:
        release_failed_worker.set()
        release_retry_worker.set()
        model_download.reset_model_download_state()


def test_layout_prefetch_tracks_exact_files_and_does_not_redownload_when_warm(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from importlib import import_module

    from pdomain_ocr_simple_gui.model_catalog import LAYOUT_MODEL_FILES, LAYOUT_REPO, LAYOUT_REVISION

    registry_module = pytest.importorskip("pdomain_ops.suite.components")
    models = import_module("pdomain_ops.suite.model_components")
    cache = tmp_path / "hub"
    monkeypatch.setenv("PD_SUITE_DATA_DIR", str(tmp_path / "suite"))
    monkeypatch.setattr(model_download, "_model_components", _installed_model_components)
    monkeypatch.setattr(model_download, "_guarded_fetcher", lambda _source: None)
    monkeypatch.setenv("HF_HUB_CACHE", str(cache))
    entries = {
        filename: models.ModelCacheEntry(cache, LAYOUT_REPO, LAYOUT_REVISION, filename)
        for filename in LAYOUT_MODEL_FILES
    }
    existing = entries["config.json"].path
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"preexisting configuration")
    fetches: list[str] = []

    def cached_path(filename: str, *, repo: str = model_cache.DEFAULT_HF_REPO, revision: str | None = None):
        if repo != LAYOUT_REPO:
            return None
        assert revision == LAYOUT_REVISION
        path = entries[filename].path
        return path if path.is_file() else None

    def fetch(repo: str, filename: str, revision: str | None) -> Path:
        assert repo == LAYOUT_REPO and revision == LAYOUT_REVISION
        fetches.append(filename)
        path = entries[filename].path
        path.write_bytes(b"new layout file")
        return path

    monkeypatch.setattr(model_cache, "_try_cached_path", cached_path)
    monkeypatch.setattr("pdomain_book_tools.hf.download.hf_download", fetch)
    with monkeypatch.context() as macos:
        macos.setattr(sys, "platform", "darwin")
        model_download.ensure_layout_models()
        model_download.ensure_layout_models()

    assert fetches == ["preprocessor_config.json", "model.safetensors"]
    records = registry_module.ComponentRegistry().list()
    assert not records
    assert existing.read_bytes() == b"preexisting configuration"


@pytest.mark.parametrize("guarded", [False, True])
def test_preflight_download_includes_page_layout_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, guarded: bool
) -> None:
    from pdomain_ocr_simple_gui.model_catalog import LAYOUT_MODEL_FILES, LAYOUT_REPO, LAYOUT_REVISION

    cache = tmp_path / "hub"
    monkeypatch.setenv("HF_HUB_CACHE", str(cache))
    monkeypatch.setattr(model_cache, "_try_cached_path", lambda *_args, **_kwargs: None)
    calls: list[tuple[str, str, str | None]] = []

    def guarded_fetch(repo: str, filename: str, revision: str | None) -> Path:
        calls.append((repo, filename, revision))
        return cache / filename

    def fetch(
        repo: str,
        filename: str,
        revision: str | None,
        *,
        sidecars: tuple[str, ...] = (),
    ) -> Path:
        assert not guarded
        assert bool(sidecars) == (repo != LAYOUT_REPO)
        return guarded_fetch(repo, filename, revision)

    monkeypatch.setattr(
        model_download, "_guarded_fetcher", lambda _source: guarded_fetch if guarded else None
    )

    monkeypatch.setattr("pdomain_book_tools.hf.download.hf_download", fetch)
    model_download.reset_model_download_state()
    try:
        done = threading.Event()
        model_download.ensure_model_download(done.set, source="installer", include_layout=True)
        assert done.wait(timeout=_EVENT_TIMEOUT)
        job = model_download.snapshot()
    finally:
        model_download.reset_model_download_state()

    assert job.state == "succeeded"
    assert all(file.state == "cached" for file in job.files)
    assert [(name, revision) for repo, name, revision in calls if repo == LAYOUT_REPO] == [
        (name, LAYOUT_REVISION) for name in LAYOUT_MODEL_FILES
    ]
    expected_sidecars = 2 * len(model_download.OCR_MODEL_SIDECARS) if guarded else 0
    assert len(calls) == 2 + len(LAYOUT_MODEL_FILES) + expected_sidecars


def test_layout_uses_guarded_fetcher_before_reuse_claims(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:

    from pdomain_ocr_simple_gui.constants import APP_ID
    from pdomain_ocr_simple_gui.model_catalog import LAYOUT_MODEL_FILES, LAYOUT_REPO, LAYOUT_REVISION

    ops = pytest.importorskip("pdomain_ops.suite.model_components")
    events: list[str] = []

    def guarded(repo: str, filename: str, revision: str | None) -> Path:
        assert (repo, revision) == (LAYOUT_REPO, LAYOUT_REVISION)
        events.append(filename)
        return tmp_path / filename

    def factory(app: str, source: str) -> Callable[[str, str, str | None], Path]:
        assert (app, source) == (APP_ID, "runtime")
        return guarded

    def claim(app: str, source: str, entries: tuple[object, ...], action: Callable[[], None]) -> None:
        assert (app, source, len(entries)) == (APP_ID, "runtime", len(LAYOUT_MODEL_FILES))
        events.append("claim")
        action()

    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    monkeypatch.setattr(model_download, "_model_components", _installed_model_components)
    monkeypatch.setattr(ops, "make_model_file_fetcher", factory, raising=False)
    monkeypatch.setattr(ops, "track_model_download", claim)
    monkeypatch.setattr(model_cache, "_try_cached_path", lambda *_args, **_kwargs: None)
    with monkeypatch.context() as macos:
        macos.setattr(sys, "platform", "darwin")
        model_download.ensure_layout_models()

    assert events == [*LAYOUT_MODEL_FILES, "claim"]


@pytest.mark.parametrize("platform", ["darwin", "linux", "win32"])
@pytest.mark.parametrize("source", ["installer", "runtime"])
def test_installed_resolver_records_new_downloads_without_adopting_old_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, platform: str, source: str
) -> None:
    from importlib import import_module

    from pdomain_ocr_simple_gui.constants import APP_ID
    from pdomain_ocr_simple_gui.model_catalog import LAYOUT_MODEL_FILES, LAYOUT_REPO, LAYOUT_REVISION

    registry_module = pytest.importorskip("pdomain_ops.suite.components")
    models = import_module("pdomain_ops.suite.model_components")
    hub = import_module("huggingface_hub.file_download")
    constants = import_module("huggingface_hub.constants")
    cache = tmp_path / "hub"
    monkeypatch.setenv("PD_SUITE_DATA_DIR", str(tmp_path / "suite"))
    monkeypatch.setattr(model_download, "_model_components", _installed_model_components)
    monkeypatch.setenv("HF_HUB_CACHE", str(cache))
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(cache))
    revision = "b" * 40
    detection = models.ModelCacheEntry(
        cache, model_cache.DEFAULT_HF_REPO, revision, model_cache.DEFAULT_DET_FILENAME
    )
    detection.path.parent.mkdir(parents=True)
    detection.path.write_bytes(b"external file")
    calls: list[tuple[str, str]] = []

    def download(*, repo_id: str, filename: str, revision: str, cache_dir: Path = cache) -> str:
        calls.append((repo_id, filename))
        entry = models.ModelCacheEntry(Path(cache_dir), repo_id, revision, filename)
        entry.path.parent.mkdir(parents=True, exist_ok=True)
        entry.path.write_bytes(b"downloaded model")
        return str(entry.path)

    def cached(
        filename: str, *, repo: str = model_cache.DEFAULT_HF_REPO, revision: str | None = None
    ) -> Path | None:
        entry = models.ModelCacheEntry(cache, repo, revision or "b" * 40, filename)
        return entry.path if entry.path.is_file() else None

    monkeypatch.setattr(hub, "hf_hub_download", download)
    monkeypatch.setattr("huggingface_hub.hf_hub_download", download)
    monkeypatch.setattr(model_download, "_resolve_download_revision", lambda: revision)
    monkeypatch.setattr(model_cache, "_try_cached_path", cached)
    monkeypatch.setattr(sys, "platform", platform)
    model_download.reset_model_download_state()
    try:
        job = model_download.wait_for_model_download(include_layout=True) if source == "runtime" else None
        if job is None:
            done = threading.Event()
            _ = model_download.ensure_model_download(done.set, source="installer", include_layout=True)
            assert done.wait(timeout=_EVENT_TIMEOUT)
            job = model_download.snapshot()
        assert job.state == "succeeded", job.error
    finally:
        model_download.reset_model_download_state()

    registry = registry_module.ComponentRegistry()
    records = registry.list()
    assert {record.source for record in records} == {source}
    assert all(record.installed_by == APP_ID and record.claims == (APP_ID,) for record in records)
    assert not any(record.identity == detection.identity for record in records)
    assert detection.path.read_bytes() == b"external file"
    assert all(
        models.ModelCacheEntry(cache, LAYOUT_REPO, LAYOUT_REVISION, name).identity
        in {record.identity for record in records}
        for name in LAYOUT_MODEL_FILES
    )
    assert (model_cache.DEFAULT_HF_REPO, model_cache.DEFAULT_RECO_FILENAME) in calls
