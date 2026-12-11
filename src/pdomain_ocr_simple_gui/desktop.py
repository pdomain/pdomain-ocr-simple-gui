"""Launch one desktop-managed backend or show its existing browser client."""

from __future__ import annotations

import http.client
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import TYPE_CHECKING

from filelock import FileLock, Timeout
from pydantic import TypeAdapter, ValidationError

from pdomain_ocr_simple_gui.desktop_shell.instance import InstanceStore, new_instance_record, request_instance
from pdomain_ocr_simple_gui.desktop_shell.ports import bind_listening_socket, resolve_start_port

if TYPE_CHECKING:
    from pdomain_ocr_simple_gui.desktop_shell.instance import InstanceRecord
    from pdomain_ocr_simple_gui.desktop_shell.startup_page import StartupPageProcess

logger = logging.getLogger(__name__)


def wait_for_instance(store: InstanceStore, *, timeout: float = 15.0) -> InstanceRecord:
    """Wait for a lifetime-lock owner's authenticated server without replacing it."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            record = store.read()
            if record is not None:
                reply = request_instance(
                    record, "status", timeout=min(2.0, max(0.05, deadline - time.monotonic()))
                )
                if reply.accepted:
                    return record
        except (OSError, ValueError, http.client.HTTPException):
            if time.monotonic() >= deadline:
                break
        time.sleep(min(0.1, max(0.0, deadline - time.monotonic())))
    raise RuntimeError("The running app is unresponsive. No second backend was started.")


def show_existing(record: InstanceRecord) -> None:
    """Ask a live page to show itself, opening one browser fallback if needed."""
    reply = request_instance(record, "show")
    if not reply.accepted and not webbrowser.open(record.origin):
        raise RuntimeError("The browser could not open the running app")


def _open_when_ready(record: InstanceRecord) -> None:
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            reply = request_instance(record, "status")
            if reply.accepted:
                if not webbrowser.open(record.origin):
                    logger.error("The browser could not open %s", record.origin)
                return
        except (OSError, ValueError, http.client.HTTPException):
            time.sleep(0.25)
    logger.error("App startup did not finish before the browser-open deadline")


def _open_startup_page(startup: StartupPageProcess, origin: str, failed: threading.Event) -> None:
    try:
        opened = webbrowser.open(origin)
    except (OSError, webbrowser.Error):
        logger.exception("The startup page could not open")
        failed.set()
        startup.close()
        return
    if not opened:
        failed.set()
        startup.close()


def _redirect_startup_when_ready(
    startup: StartupPageProcess,
    record: InstanceRecord,
    startup_open_failed: threading.Event | None = None,
) -> None:
    """Point the already open startup page at the app once it answers."""
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        try:
            reply = request_instance(record, "status")
        except (OSError, ValueError, http.client.HTTPException):
            reply = None
        if reply is not None and reply.accepted:
            open_failed = startup_open_failed is not None and startup_open_failed.is_set()
            if open_failed or not startup.set_ready(record.origin):
                try:
                    opened = webbrowser.open(record.origin)
                except (OSError, webbrowser.Error):
                    logger.exception("The browser could not open %s", record.origin)
                else:
                    if not opened:
                        logger.error("The browser could not open %s", record.origin)
            return
        time.sleep(0.25)
    startup.set_message("The app did not finish starting. Close this page and open the app again.")


def serve_new_instance(store: InstanceStore) -> None:
    """Run one loopback backend while retaining its lifetime lock."""
    from pdomain_ocr_simple_gui.cache_configuration import apply_saved_model_cache_location
    from pdomain_ocr_simple_gui.desktop_shell.startup_page import StartupPageProcess

    startup = StartupPageProcess()
    startup_started = False
    startup_open_failed = threading.Event()
    update_boot = os.environ.get("PD_OCR_UPDATE_BOOT") == "1"
    open_browser = not update_boot and os.environ.get("PD_OCR_NATIVE_WINDOW_SERVER") != "1"
    try:
        if open_browser:
            try:
                origin = startup.start()
            except OSError:
                logger.exception("The startup page could not open")
                startup.close()
            else:
                startup_started = True
                startup.set_message("Loading the OCR engines. The first start can take a minute.")
                startup_browser_thread = threading.Thread(
                    target=_open_startup_page,
                    args=(startup, origin, startup_open_failed),
                    name="ocr-startup-browser",
                    daemon=True,
                )
                startup_browser_thread.start()

        apply_saved_model_cache_location()

        import uvicorn
        from pdomain_ops.suite import register_self
        from pdomain_ops.suite.prefs import LocalFilePrefs

        from pdomain_ocr_simple_gui.app import app
        from pdomain_ocr_simple_gui.app_preferences import AppPreferencesStore
        from pdomain_ocr_simple_gui.constants import APP_ID
        from pdomain_ocr_simple_gui.desktop_shell.desktop_runtime import DesktopRuntime
        from pdomain_ocr_simple_gui.desktop_shell.lifecycle import LifecycleController
        from pdomain_ocr_simple_gui.locations import get_locations

        sock = bind_listening_socket("127.0.0.1", resolve_start_port(None, os.environ))
        record: InstanceRecord | None = None
        published = False
        try:
            _, port = TypeAdapter(tuple[str, int]).validate_python(sock.getsockname())
            record = new_instance_record(f"http://127.0.0.1:{port}")
            config = uvicorn.Config(
                app, host="127.0.0.1", access_log=False, ws_ping_interval=20, ws_ping_timeout=60
            )
            server = uvicorn.Server(config)

            def request_exit() -> None:
                server.should_exit = True

            legacy_preferences: dict[str, object] = dict(LocalFilePrefs().read().apps.get(APP_ID, {}))
            preferences = AppPreferencesStore(get_locations().preferences_path).read_app(legacy_preferences)
            controller = LifecycleController(
                record.instance_id,
                request_exit=request_exit,
                keep_running=preferences.get("keep_running") is True,
            )
            app.state.desktop_runtime = DesktopRuntime(record, controller)
            config.load()
            store.publish(record)
            published = True
            store.startup_lock.release()
            try:
                register_self(_caller_package="pdomain_ocr_simple_gui", actual_port=port)
            except Exception:
                logger.exception("Suite registration failed; app launch will continue")
            if startup_started and not startup_open_failed.is_set():
                redirect_thread = threading.Thread(
                    target=_redirect_startup_when_ready,
                    args=(startup, record, startup_open_failed),
                    daemon=True,
                )
                redirect_thread.start()
            elif open_browser:
                browser_thread = threading.Thread(target=_open_when_ready, args=(record,), daemon=True)
                browser_thread.start()
            server.run(sockets=[sock])
            if not server.started:
                raise RuntimeError("The app server could not start; see the launcher log")
        finally:
            sock.close()
            if published and record is not None:
                _ = store.remove_owned(record)
    finally:
        startup.close()


def run_desktop(state_root: Path) -> None:
    """Serialize discovery and startup without killing an unresponsive owner."""
    store = InstanceStore(state_root)
    show_running = False
    with store.startup_lock.acquire(timeout=30):
        marker = state_root / "uninstall-in-progress.json"
        if marker.exists() or marker.is_symlink():
            raise RuntimeError("An uninstall is incomplete. Use Uninstall to retry.")
        try:
            _ = store.lifetime_lock.acquire(timeout=0)
        except Timeout:
            show_running = os.environ.get("PD_OCR_NATIVE_WINDOW_SERVER") != "1"
        else:
            try:
                updater_lock = state_root / "updates" / "run.lock"
                if updater_lock.exists() and os.environ.get("PD_OCR_UPDATE_BOOT") != "1":
                    try:
                        with FileLock(updater_lock).acquire(timeout=0):
                            pass
                    except Timeout as exc:
                        raise RuntimeError(
                            "OCR Simple GUI is restarting for an update. Try again in a moment."
                        ) from exc
                serve_new_instance(store)
            finally:
                store.lifetime_lock.release()
            return
    if show_running:
        show_existing(wait_for_instance(store))


def native_window_origin(state_root: Path) -> str:
    """Find the authenticated local backend or start one for the Mac window."""
    state_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    store = InstanceStore(state_root)
    with store.startup_lock.acquire(timeout=30):
        marker = state_root / "uninstall-in-progress.json"
        if marker.exists() or marker.is_symlink():
            raise RuntimeError("An uninstall is incomplete. Use Uninstall to retry.")
        try:
            _ = store.lifetime_lock.acquire(timeout=0)
        except Timeout:
            pass
        else:
            store.lifetime_lock.release()
            # The native window may close while jobs run. The instance owns
            # its own lifetime and exits through the normal browser leases.
            _ = subprocess.Popen(
                [sys.executable, "-I", "-m", "pdomain_ocr_simple_gui.desktop"],
                env={**os.environ, "PD_OCR_NATIVE_WINDOW_SERVER": "1"},
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
    return wait_for_instance(store, timeout=90).origin


def show_launch_error(message: str) -> None:
    """Report a launcher failure through the platform's graphical dialog."""
    environment = dict(os.environ)
    environment["PD_OCR_LAUNCH_ERROR"] = message
    flags = 0
    if sys.platform == "win32":
        name = "powershell.exe"
        flags = subprocess.CREATE_NO_WINDOW
        arguments = [
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "Add-Type -AssemblyName PresentationFramework;[System.Windows.MessageBox]::Show($env:PD_OCR_LAUNCH_ERROR, 'OCR Simple GUI', 'OK', 'Error')",
        ]
    elif sys.platform == "darwin":
        name = "osascript"
        arguments = [
            "-e",
            'on run argv\ndisplay alert "OCR Simple GUI" message (item 1 of argv) as critical\nend run',
            "--",
            message,
        ]
    elif shutil.which("zenity"):
        name = "zenity"
        arguments = ["--error", "--title=OCR Simple GUI", f"--text={message}"]
    elif shutil.which("kdialog"):
        name = "kdialog"
        arguments = ["--error", message, "--title", "OCR Simple GUI"]
    else:
        logger.error("Graphical error dialog unavailable: %s", message)
        return
    executable = shutil.which(name)
    if executable is None:
        logger.error("Graphical error dialog executable unavailable: %s", name)
        return
    try:
        _ = subprocess.run(  # noqa: S603 # Resolved OS dialog allowlist; message stays argv/env data, shell=False.
            [executable, *arguments],
            env=environment,
            check=False,
            timeout=120,
            creationflags=flags,
        )
    except (OSError, subprocess.TimeoutExpired):
        logger.exception("Could not display the launcher error dialog")


def _activated_python(state_root: Path) -> Path | None:
    if os.environ.get("PD_OCR_UPDATE_BOOT") == "1":
        return None
    updates = state_root / "updates"
    try:
        pointer = TypeAdapter(dict[str, str]).validate_json((updates / "current.json").read_bytes())
        candidate = Path(pointer["python"])
        relative = candidate.parent.resolve().relative_to(updates.resolve())
        expected = ("environment", "Scripts" if os.name == "nt" else "bin")
        if len(relative.parts) != 3 or relative.parts[1:] != expected:
            raise ValueError("Invalid desktop update interpreter directory")
        if candidate.name != ("python.exe" if os.name == "nt" else "python") or not candidate.is_file():
            raise ValueError("The updated desktop interpreter is missing")
        return candidate if candidate.parent.resolve() != Path(sys.executable).parent.resolve() else None
    except FileNotFoundError:
        return None
    except (OSError, KeyError, ValidationError, ValueError):
        logger.warning(
            "The active update could not be opened. Starting the original installation.", exc_info=True
        )
        return None


def main() -> None:
    """Start the app from a desktop icon without requiring a terminal."""
    from pdomain_ocr_simple_gui.locations import get_locations

    try:
        locations = get_locations()
        if sys.argv[1:] == ["--native-window-origin"]:
            _ = sys.stdout.write(native_window_origin(locations.state_root) + "\n")
            return
        locations.state_root.mkdir(mode=0o700, parents=True, exist_ok=True)
        python = _activated_python(locations.state_root)
        if python is not None:
            result = subprocess.run(  # noqa: S603 - validated app-owned interpreter and fixed module
                [str(python), "-I", "-m", "pdomain_ocr_simple_gui.desktop"],
                check=False,
            )
            if result.returncode != 0:
                raise RuntimeError("The updated desktop app could not start.")
            return
        log_path = locations.state_root / "launcher.log"
        if log_path.exists() and log_path.stat().st_size > 4 * 1024 * 1024:
            _ = log_path.replace(log_path.with_suffix(".previous.log"))
        descriptor = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(descriptor, "a", encoding="utf-8") as log, redirect_stdout(log), redirect_stderr(log):
            try:
                run_desktop(locations.state_root)
            except Exception:
                logger.exception("Desktop launch failed")
                raise
    except Exception as exc:
        if sys.argv[1:] == ["--native-window-origin"]:
            _ = sys.stderr.write(str(exc) + "\n")
        elif os.environ.get("PD_OCR_NATIVE_WINDOW_SERVER") == "1":
            logger.exception("The native window server could not start")
        else:
            show_launch_error(str(exc))
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
