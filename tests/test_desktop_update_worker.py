"""Exercise staged updates and rollback with local fixtures."""

from __future__ import annotations

import hashlib
import json
import shutil
import socket
from typing import TYPE_CHECKING
from zipfile import ZipFile

import pytest

from pdomain_ocr_simple_gui import desktop_update_worker as worker

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize("healthy", [True, False])
def test_keeps_previous_environment_until_candidate_is_verified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, healthy: bool
) -> None:
    state = tmp_path / "updates"
    state.mkdir()
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "version": "2.0",
                "platforms": {worker.platform_key(): {"requirements": "lock.txt", "sha256": "0" * 64}},
            }
        ),
        encoding="utf-8",
    )
    python = state / "candidate-python"
    previous = state / "previous-python"
    pointer = state / "current.json"
    old_pointer = {"python": str(previous), "version": "1.0"}
    pointer.write_text(json.dumps(old_pointer), encoding="utf-8")
    launches: list[str] = []

    def launch(_python: Path, *, version: str, **_kwargs: object) -> None:
        assert json.loads(pointer.read_text(encoding="utf-8")) == old_pointer
        launches.append(version)
        if version == "2.0" and not healthy:
            raise RuntimeError("startup failure")

    monkeypatch.setattr(worker.importlib.metadata, "version", lambda _name: "1.0")
    monkeypatch.setattr(worker, "_stage", lambda *_args: python)
    monkeypatch.setattr(worker, "_wait_switch", lambda *_args: None)
    monkeypatch.setattr(worker, "_launch_and_verify", launch)
    worker.run_update(state, manifest, "2.0", 8004)
    result = json.loads((state / "run.json").read_text(encoding="utf-8"))
    assert result["phase"] == ("updated" if healthy else "rolled_back")
    assert launches == (["2.0"] if healthy else ["2.0", "1.0"])
    assert json.loads(pointer.read_text(encoding="utf-8")) == (
        {"python": str(python), "version": "2.0"} if healthy else old_pointer
    )


def test_stage_rejects_modified_requirements_before_running_uv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = tmp_path / "updates"
    state.mkdir()
    (tmp_path / "lock.txt").write_text("unexpected", encoding="utf-8")
    candidate = worker.Candidate(
        schema_version=1,
        version="2.0",
        platforms={worker.platform_key(): worker.Artifact(requirements="lock.txt", sha256="0" * 64)},
    )

    def unexpected_uv(_command: str) -> str:
        pytest.fail("uv was looked up before verifying the lock")

    monkeypatch.setattr(worker.shutil, "which", unexpected_uv)
    with pytest.raises(ValueError, match="failed the SHA-256 check"):
        worker._stage(state, tmp_path / "manifest.json", candidate)
    assert list(state.iterdir()) == []


def _write_candidate(tmp_path: Path, requirements: str, sha256: str = "0" * 64) -> Path:
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "version": "2.0",
                "platforms": {worker.platform_key(): {"requirements": requirements, "sha256": sha256}},
            }
        ),
        encoding="utf-8",
    )
    return manifest


def test_candidate_accepts_nested_relative_requirements(tmp_path: Path) -> None:
    release = tmp_path / "release"
    release.mkdir()
    manifest = _write_candidate(release, "locks/linux/requirements.txt")
    candidate = worker.read_candidate(manifest)
    assert candidate.platforms[worker.platform_key()].requirements == "locks/linux/requirements.txt"


@pytest.mark.parametrize("absolute", [True, False])
def test_candidate_rejects_requirements_outside_release(tmp_path: Path, absolute: bool) -> None:
    release = tmp_path / "release"
    release.mkdir()
    outside = tmp_path / "requirements.txt"
    outside.touch()
    manifest = _write_candidate(release, str(outside) if absolute else "../requirements.txt")
    with pytest.raises(ValueError, match="inside the manifest directory"):
        worker.read_candidate(manifest)


def test_stage_rechecks_requirements_after_candidate_discovery(tmp_path: Path) -> None:
    release = tmp_path / "release"
    release.mkdir()
    outside = tmp_path / "requirements.txt"
    outside.touch()
    requirements = release / "requirements.txt"
    requirements.touch()
    manifest = _write_candidate(release, requirements.name)
    candidate = worker.read_candidate(manifest)
    requirements.unlink()
    try:
        requirements.symlink_to(outside)
    except OSError:
        pytest.skip("Creating symbolic links requires extra permissions on this platform.")

    with pytest.raises(ValueError, match="inside the manifest directory"):
        worker.read_candidate(manifest)
    with pytest.raises(ValueError, match="inside the manifest directory"):
        worker._stage(tmp_path, manifest, candidate)


_FIXTURE_DESKTOP = """
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

port = int(os.environ["PD_OCR_SIMPLE_GUI_PORT"])
instance_id = "1" * 32
boot_id = os.environ["PD_OCR_UPDATE_BOOT_ID"]

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/api/updates/health":
            self.send_error(404)
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(
            {"version": "2.0", "instance_id": instance_id, "boot_id": boot_id}
        ).encode())

with HTTPServer(("127.0.0.1", port), Handler) as server:
    record = Path(os.environ["OCR_UPDATE_TEST_RECORD"])
    record.touch(mode=0o600)
    record.write_text(json.dumps({
        "app_id": "pdomain-ocr-simple-gui",
        "instance_id": instance_id,
        "pid": os.getpid(),
        "origin": f"http://127.0.0.1:{port}",
        "capability": "0" * 64,
    }))
    server.serve_forever()
"""


def test_stages_local_wheel_and_verifies_replacement_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if shutil.which("uv") is None:
        pytest.skip("uv is required to stage the update fixture.")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    locks = tmp_path / "locks"
    locks.mkdir()
    wheel = locks / "pdomain_ocr_simple_gui-2.0-py3-none-any.whl"
    metadata = "pdomain_ocr_simple_gui-2.0.dist-info"
    with ZipFile(wheel, "w") as archive:
        archive.writestr("pdomain_ocr_simple_gui/__init__.py", "")
        archive.writestr("pdomain_ocr_simple_gui/desktop.py", _FIXTURE_DESKTOP)
        archive.writestr("torch.py", "")
        archive.writestr(
            f"{metadata}/METADATA",
            "Metadata-Version: 2.1\nName: pdomain-ocr-simple-gui\nVersion: 2.0\n",
        )
        archive.writestr(
            f"{metadata}/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
        )
        archive.writestr(f"{metadata}/RECORD", "")
    wheel_hash = hashlib.sha256(wheel.read_bytes()).hexdigest()
    requirements = f"./{wheel.name} --hash=sha256:{wheel_hash}\n".encode()
    (locks / "requirements.txt").write_bytes(requirements)
    manifest = _write_candidate(tmp_path, "locks/requirements.txt", hashlib.sha256(requirements).hexdigest())
    store = worker.InstanceStore(tmp_path / "desktop")
    state = tmp_path / "updates"
    state.mkdir()
    monkeypatch.setenv("UV_OFFLINE", "1")
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "uv-cache"))
    monkeypatch.setenv("OCR_UPDATE_TEST_RECORD", str(store.record_path))

    python = worker._stage(state, manifest, worker.read_candidate(manifest))
    child = worker._launch_and_verify(python, port=port, version="2.0", store=store)
    try:
        record = store.read()
        assert record is not None
        assert record.pid == child.pid
    finally:
        worker._stop_child(child)
