"""Stage and verify a locally supplied desktop update outside the app process."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from uuid import uuid4

import httpx
from filelock import FileLock
from packaging.version import Version
from pydantic import BaseModel, Field

from pdomain_ocr_simple_gui.constants import APP_ID
from pdomain_ocr_simple_gui.desktop_shell.instance import InstanceStore

if TYPE_CHECKING:
    from collections.abc import Mapping


class Artifact(BaseModel):
    """Identify a complete, hash-pinned requirements file."""

    requirements: str
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    python: str | None = Field(default=None, pattern=r"^3\.\d+\.\d+$")


class Candidate(BaseModel):
    """Describe a release supplied by the local operator."""

    schema_version: Literal[1]
    version: str
    notes: str = ""
    platforms: dict[str, Artifact]


class Health(BaseModel):
    """Identify the desktop process that answered the probe."""

    version: str
    instance_id: str
    boot_id: str


def platform_key() -> str:
    """Return the platform identifier used in candidate manifests."""
    machine = platform.machine().lower()
    if machine in {"amd64", "x86_64"}:
        machine = "amd64" if sys.platform == "win32" else "x86_64"
    return f"{sys.platform}-{machine}"


def _requirements_path(manifest_path: Path, value: str) -> Path:
    relative = Path(value)
    error = "The update requirements must use a relative path inside the manifest directory."
    if relative.anchor:
        raise ValueError(error)
    try:
        root = manifest_path.parent.resolve()
        requirements = (root / relative).resolve()
    except RuntimeError as exc:
        raise ValueError(error) from exc
    if requirements == root or not requirements.is_relative_to(root):
        raise ValueError(error)
    return requirements


def read_candidate(manifest_path: Path) -> Candidate:
    """Read a local candidate without contacting a remote service."""
    candidate = Candidate.model_validate_json(manifest_path.read_bytes())
    _ = Version(candidate.version)
    artifact = candidate.platforms.get(platform_key())
    if artifact is None:
        raise ValueError("No update package is available for this platform.")
    _ = _requirements_path(manifest_path, artifact.requirements)
    return candidate


def _write_json(path: Path, value: Mapping[str, str]) -> None:
    staged = path.with_name(f".{path.name}.{uuid4().hex}")
    try:
        _ = staged.write_text(json.dumps(dict(value)), encoding="utf-8")
        _ = staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)


def _stage(state_dir: Path, manifest_path: Path, candidate: Candidate) -> Path:
    artifact = candidate.platforms[platform_key()]
    requirements = _requirements_path(manifest_path, artifact.requirements)
    contents = requirements.read_bytes()
    if hashlib.sha256(contents).hexdigest() != artifact.sha256:
        raise ValueError("The update requirements failed the SHA-256 check.")
    uv = shutil.which("uv")
    if uv is None:
        executable = "uv.exe" if os.name == "nt" else "uv"
        for bin_dir in (".local/bin", ".cargo/bin"):
            uv = shutil.which(str(Path.home() / bin_dir / executable))
            if uv is not None:
                break
    if uv is None:
        raise RuntimeError("uv is unavailable. Reopen the app after restoring uv.")
    stage = state_dir / uuid4().hex
    stage.mkdir(mode=0o700)
    (stage / ".nobackup").touch()
    lock = stage / "requirements.txt"
    _ = lock.write_bytes(contents)
    venv = stage / "environment"
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python_args = ["--python", sys.executable]
    environment = os.environ.copy()
    if artifact.python is not None:
        python_args = ["--managed-python", "--python", artifact.python]
        environment["UV_PYTHON_INSTALL_DIR"] = str(stage / "python")
    try:
        _ = subprocess.run(  # noqa: S603 - fixed argv using the resolved uv or staged interpreter
            [uv, "--no-config", "venv", *python_args, str(venv)],
            env=environment,
            check=True,
            timeout=300,
        )
        _ = subprocess.run(  # noqa: S603 - fixed argv using the resolved uv or staged interpreter
            [
                uv,
                "--no-config",
                "pip",
                "sync",
                "--require-hashes",
                "--only-binary",
                ":all:",
                "--python",
                str(python),
                str(lock),
            ],
            cwd=requirements.parent,
            check=True,
            timeout=1800,
        )
        result = subprocess.run(  # noqa: S603 - fixed argv using the resolved uv or staged interpreter
            [
                str(python),
                "-I",
                "-c",
                "from importlib.metadata import version; import torch; print(version('pdomain-ocr-simple-gui'))",
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=120,
        )
        if result.stdout.strip().splitlines()[-1:] != [candidate.version]:
            raise ValueError("The staged application version differs from the update manifest.")
    except (OSError, ValueError, subprocess.SubprocessError):
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return python


def _wait_switch(state_dir: Path, store: InstanceStore) -> None:
    marker = state_dir / "switch"
    deadline = time.monotonic() + 3600
    while time.monotonic() < deadline:
        if marker.is_file():
            with store.lifetime_lock.acquire(timeout=90):
                marker.unlink()
            return
        time.sleep(0.25)
    raise RuntimeError("The app did not become ready to restart.")


def _stop_child(child: subprocess.Popen[bytes]) -> None:
    if child.poll() is None:
        child.terminate()
        try:
            _ = child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            child.kill()
            _ = child.wait(timeout=10)


def _launch_and_verify(
    python: Path, *, port: int, version: str, store: InstanceStore
) -> subprocess.Popen[bytes]:
    boot_id = uuid4().hex
    origin = f"http://127.0.0.1:{port}"
    child = subprocess.Popen(  # noqa: S603 - run the staged or previous interpreter, never a shell
        [str(python), "-I", "-m", "pdomain_ocr_simple_gui.desktop"],
        env={
            **os.environ,
            "PD_OCR_UPDATE_BOOT": "1",
            "PD_OCR_UPDATE_BOOT_ID": boot_id,
            "PD_OCR_SIMPLE_GUI_PORT": str(port),
        },
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline and child.poll() is None:
            try:
                record = store.read()
                if record is not None and record.origin == origin:
                    response = httpx.get(f"{origin}/api/updates/health", timeout=2, trust_env=False)
                    _ = response.raise_for_status()
                    health = Health.model_validate_json(response.content)
                    if (health.version, health.instance_id, health.boot_id) == (
                        version,
                        record.instance_id,
                        boot_id,
                    ):
                        return child
            except (httpx.HTTPError, OSError, ValueError):
                pass
            time.sleep(0.25)
        raise RuntimeError(f"Version {version} did not pass its startup check.")
    except (OSError, ValueError, RuntimeError):
        _stop_child(child)
        raise


def run_update(state_dir: Path, manifest_path: Path, target: str, port: int) -> None:
    """Install a candidate side by side and switch after the old process exits."""
    run_state = state_dir / "run.json"
    store = InstanceStore(state_dir.parent)

    def publish(phase: str, message: str = "") -> None:
        _write_json(run_state, {"phase": phase, "version": target, "message": message})

    previous = importlib.metadata.version(APP_ID)
    try:
        candidate = read_candidate(manifest_path)
        if candidate.version != target or Version(target) <= Version(previous):
            raise ValueError("The update target changed or is no longer newer.")
        publish("downloading")
        python = _stage(state_dir, manifest_path, candidate)
        publish("ready")
        _wait_switch(state_dir, store)
        publish("restarting")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        publish("failed", str(exc))
        return

    replacement = None
    try:
        publish("verifying")
        replacement = _launch_and_verify(python, port=port, version=target, store=store)
        _write_json(state_dir / "current.json", {"python": str(python), "version": target})
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        try:
            if replacement is not None:
                _stop_child(replacement)
            _ = _launch_and_verify(Path(sys.executable), port=port, version=previous, store=store)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as restore_error:
            publish("failed", f"{exc} The previous version could not restart: {restore_error}")
        else:
            publish("rolled_back", str(exc))
        return

    publish("updated")


def main() -> None:
    """Run the updater for one approved release."""
    parser = argparse.ArgumentParser()
    _ = parser.add_argument("--state-dir", required=True, type=Path)
    _ = parser.add_argument("--manifest", required=True, type=Path)
    _ = parser.add_argument("--target", required=True)
    _ = parser.add_argument("--port", required=True, type=int)

    class Arguments(argparse.Namespace):
        state_dir: Path = Path()
        manifest: Path = Path()
        target: str = ""
        port: int = 0

    args = Arguments()
    _ = parser.parse_args(namespace=args)
    lock = FileLock(args.state_dir / "run.lock", mode=0o600)
    with lock.acquire(timeout=0):
        run_update(args.state_dir, args.manifest, args.target, args.port)


if __name__ == "__main__":
    main()
