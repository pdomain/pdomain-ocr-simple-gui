"""Browser-facing desktop release updates."""

from __future__ import annotations

import importlib.metadata
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from filelock import FileLock, Timeout
from pdomain_ops.suite.update import check_latest, compare_versions
from pydantic import BaseModel, ValidationError

from pdomain_ocr_simple_gui.activity_gate import StorageBusyError, StorageGate
from pdomain_ocr_simple_gui.auth import require_token
from pdomain_ocr_simple_gui.constants import APP_ID
from pdomain_ocr_simple_gui.desktop_shell.desktop_runtime import DesktopRuntime
from pdomain_ocr_simple_gui.desktop_shell.lifecycle import LifecycleRejectedError
from pdomain_ocr_simple_gui.locations import get_locations

if TYPE_CHECKING:
    from pdomain_ocr_simple_gui.desktop_shell.desktop_update_worker import Candidate
    from pdomain_ocr_simple_gui.desktop_shell.lifecycle import ActivityToken

router = APIRouter(prefix="/api/updates", tags=["updates"])
logger = logging.getLogger(__name__)
_start_lock = threading.Lock()
_managing: set[Path] = set()
_index = "https://pdomain.github.io/pdomain-index-pip/simple/"


class UpdateStatus(BaseModel):
    """The phase and result of a desktop update."""

    phase: Literal[
        "idle",
        "waiting",
        "downloading",
        "ready",
        "restarting",
        "verifying",
        "updated",
        "rolled_back",
        "failed",
    ] = "idle"
    version: str | None = None
    message: str | None = None


class UpdateOffer(BaseModel):
    """The latest release and whether this installation can apply it."""

    current: str
    latest: str
    update_available: bool
    can_apply: bool
    changelog_url: str | None = None
    message: str | None = None


class UpdateSelection(BaseModel):
    """The version approved in the browser."""

    version: str


def _version() -> str:
    return importlib.metadata.version(APP_ID)


def _runtime(request: Request) -> DesktopRuntime | None:
    app: object = request.scope.get("app")
    state: object = getattr(app, "state", None)
    runtime: object = getattr(state, "desktop_runtime", None)
    return runtime if isinstance(runtime, DesktopRuntime) else None


def _manifest() -> Path | None:
    raw = os.environ.get("PDOMAIN_OCR_UPDATE_MANIFEST")
    return Path(raw).expanduser().resolve() if raw else None


def _candidate(manifest: Path) -> Candidate:
    from pdomain_ocr_simple_gui.desktop_shell.desktop_update_worker import read_candidate

    return read_candidate(manifest)


def _read_status(directory: Path) -> UpdateStatus:
    path = directory / "run.json"
    try:
        return UpdateStatus.model_validate_json(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return UpdateStatus()
    except (OSError, ValidationError):
        logger.warning("Cannot read the desktop update status", exc_info=True)
        return UpdateStatus(phase="failed", message="Could not read update progress.")


def _write_status(directory: Path, status: UpdateStatus) -> None:
    path = directory / f".run-{uuid4().hex}.tmp"
    try:
        _ = path.write_text(status.model_dump_json(), encoding="utf-8")
        _ = path.replace(directory / "run.json")
    finally:
        path.unlink(missing_ok=True)


def _running_elsewhere(directory: Path) -> bool:
    try:
        with FileLock(directory / "run.lock").acquire(timeout=0):
            return False
    except Timeout:
        return True


@router.get("/check", dependencies=[Depends(require_token)])
def check_update(request: Request) -> UpdateOffer:
    """Check the configured package or fall back to index discovery."""
    current = _version()
    manifest = _manifest()
    if manifest is not None:
        try:
            candidate = _candidate(manifest)
            available = compare_versions(current=current, latest=candidate.version)
            managed = _runtime(request) is not None
            return UpdateOffer(
                current=current,
                latest=candidate.version,
                update_available=available,
                can_apply=available and managed,
                message=candidate.notes
                if managed
                else "Open OCR Simple GUI from its desktop shortcut to update.",
            )
        except (OSError, ValueError):
            logger.warning("Could not read the configured desktop update manifest", exc_info=True)
            return UpdateOffer(
                current=current,
                latest=current,
                update_available=False,
                can_apply=False,
                message="The configured update package could not be checked.",
            )
    check = check_latest(dist_name=APP_ID, index_url=os.environ.get("PDOMAIN_INDEX_URL", _index))
    available = check["update_available"] is True
    changelog = check.get("changelog_url")
    message = None
    if not changelog:
        message = "Could not confirm the latest release from the pdomain index."
    elif available:
        message = "A newer release is listed. A desktop update package is required to install it here."
    return UpdateOffer(
        current=current,
        latest=str(check["latest"]),
        update_available=available,
        can_apply=False,
        changelog_url=changelog if isinstance(changelog, str) else None,
        message=message,
    )


@router.get("/status", dependencies=[Depends(require_token)])
def update_status() -> UpdateStatus:
    """Read the persisted update status, including after restart."""
    directory = get_locations().state_root / "updates"
    with _start_lock:
        status = _read_status(directory)
        if (
            status.phase in {"waiting", "downloading", "ready", "restarting", "verifying"}
            and directory not in _managing
            and not _running_elsewhere(directory)
        ):
            status.phase = "failed"
            status.message = "The update was interrupted. You can try again."
        return status


@router.get("/health")
def update_health(request: Request) -> dict[str, str]:
    """Identify this process for the detached updater's readiness check."""
    runtime = _runtime(request)
    return {
        "version": _version(),
        "boot_id": os.environ.get("PD_OCR_UPDATE_BOOT_ID", ""),
        "instance_id": runtime.record.instance_id if runtime is not None else "",
    }


def _monitor_update(
    directory: Path,
    manifest: Path,
    version: str,
    runtime: DesktopRuntime,
    activity: ActivityToken,
    *,
    storage_gate: StorageGate,
) -> None:
    controller = runtime.controller
    try:
        while controller.snapshot().activity_count > 1 or storage_gate.migrating:
            time.sleep(0.2)

        _write_status(directory, UpdateStatus(phase="downloading", version=version))
        port = runtime.record.origin.rsplit(":", 1)[-1]
        with (directory / "worker.log").open("a", encoding="utf-8") as log:
            worker = subprocess.Popen(  # noqa: S603 - fixed app module, operator-configured manifest stays argv data
                [
                    sys.executable,
                    "-I",
                    "-m",
                    "pdomain_ocr_simple_gui.desktop_shell.desktop_update_worker",
                    "--state-dir",
                    str(directory),
                    "--manifest",
                    str(manifest),
                    "--target",
                    version,
                    "--port",
                    port,
                ],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=os.name != "nt",
                creationflags=0x208 if os.name == "nt" else 0,
            )
        while worker.poll() is None:
            if _read_status(directory).phase == "ready":
                try:
                    with storage_gate.exclusive():
                        if controller.request_update_exit(activity, (directory / "switch").touch):
                            return
                except StorageBusyError:
                    pass
            time.sleep(0.2)
        if _read_status(directory).phase not in {"failed", "updated", "rolled_back"}:
            _write_status(
                directory,
                UpdateStatus(
                    phase="failed",
                    version=version,
                    message="The updater stopped. See the update log for details.",
                ),
            )
    except (OSError, RuntimeError):
        logger.exception("Desktop update handoff failed")
        _write_status(
            directory,
            UpdateStatus(
                phase="failed",
                version=version,
                message="Could not start or hand off the desktop update.",
            ),
        )
    finally:
        _ = controller.end_activity(activity)
        with _start_lock:
            _managing.discard(directory)


@router.post("/start", status_code=202, dependencies=[Depends(require_token)])
def start_update(request: Request, selection: UpdateSelection) -> UpdateStatus:
    """Queue one locally approved desktop update."""
    runtime = _runtime(request)
    if runtime is None or not runtime.same_browser_origin(
        request.headers.get("origin"), request.headers.get("host")
    ):
        raise HTTPException(403, "Start updates from the desktop app's browser window.")
    manifest = _manifest()
    if manifest is None:
        raise HTTPException(409, "No desktop update package is configured.")
    try:
        version = _candidate(manifest).version
        if version != selection.version:
            raise HTTPException(409, "The available update changed. Check for updates again.")
        if not compare_versions(current=_version(), latest=version):
            raise HTTPException(409, "The configured release is not newer than the installed version.")
    except (OSError, ValueError) as exc:
        raise HTTPException(409, "The configured update package could not be read.") from exc

    directory = get_locations().state_root / "updates"
    app: object = request.scope.get("app")
    state: object = getattr(app, "state", None)
    storage_gate: object = getattr(state, "storage_gate", None)
    if not isinstance(storage_gate, StorageGate):
        raise HTTPException(503, "The desktop update service is unavailable.")
    with _start_lock:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        (directory / ".nobackup").touch()
        if directory in _managing or _running_elsewhere(directory):
            raise HTTPException(409, "An update is already running.")
        (directory / "switch").unlink(missing_ok=True)
        try:
            activity = runtime.controller.begin_activity(runtime.record.instance_id, "desktop_update")
        except LifecycleRejectedError as exc:
            raise HTTPException(409, "The app is already closing.") from exc
        status = UpdateStatus(phase="waiting", version=version, message="Waiting for OCR work to finish.")
        try:
            _write_status(directory, status)
            _managing.add(directory)
            threading.Thread(
                target=_monitor_update,
                args=(directory, manifest, version, runtime, activity),
                kwargs={"storage_gate": storage_gate},
                daemon=True,
                name="desktop-update",
            ).start()
        except (OSError, RuntimeError):
            _ = runtime.controller.end_activity(activity)
            _managing.discard(directory)
            raise
    return status
