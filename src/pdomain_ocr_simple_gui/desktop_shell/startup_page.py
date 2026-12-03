"""A loopback page that opens before the OCR app finishes starting.

The page runs in its own process. The desktop process then imports the OCR
libraries, and that import holds the interpreter lock long enough that a
thread in the same process could not answer the browser.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TypedDict, TypeGuard, cast, override

logger = logging.getLogger("pdomain_ocr_simple_gui.startup_page")
_LOCAL_APP_URL = re.compile(r"^http://127\.0\.0\.1:\d+/?$")
_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>OCR Simple GUI</title>
<style>
body { font-family: sans-serif; margin: 2rem; }
</style>
</head>
<body>
<h1>OCR Simple GUI</h1>
<p id="status" role="status">Starting the Python app.</p>
<script>
function isLocalApp(url) {
  return typeof url === "string" && /^http:\\/\\/127\\.0\\.0\\.1:\\d+\\/?$/.test(url);
}
async function poll() {
  const response = await fetch("/status", { cache: "no-store" });
  const body = await response.json();
  const status = document.getElementById("status");
  if (status && typeof body.message === "string") status.textContent = body.message;
  if (isLocalApp(body.url)) location.replace(body.url);
}
setInterval(() => { poll().catch(() => {}); }, 400);
poll().catch(() => {});
</script>
</body>
</html>
"""


class StartupStatus:
    """Serve one local page and the short status it displays."""

    def __init__(self) -> None:
        self._lock: threading.Lock = threading.Lock()
        self._message: str = "Starting the Python app."
        self._url: str | None = None
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def set_message(self, message: str) -> None:
        """Replace the sentence shown on the startup page."""
        with self._lock:
            if self._url is None:
                self._message = message

    def set_ready(self, url: str) -> None:
        """Tell the page to open the running app."""
        with self._lock:
            self._url = url
            self._message = "The app is ready."

    def snapshot(self) -> tuple[str, str | None]:
        """Return the current sentence and the app URL, if it is ready."""
        with self._lock:
            return self._message, self._url

    def start(self) -> str:
        """Listen on loopback and return the page URL."""
        status = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                path = self.path.split("?", 1)[0]
                if path == "/status":
                    message, url = status.snapshot()
                    payload = json.dumps({"message": message, "url": url}).encode("utf-8")
                    self._send(payload, "application/json")
                    return
                if path in {"/", "/index.html"}:
                    self._send(_PAGE.encode("utf-8"), "text/html; charset=utf-8")
                    return
                self.send_error(404)

            def _send(self, payload: bytes, content_type: str) -> None:
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                _ = self.wfile.write(payload)

            @override
            def log_message(self, format: str, *args: object) -> None:
                _ = (format, args)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, name="ocr-startup-page", daemon=True)
        thread.start()
        self._server = server
        self._thread = thread
        port = int(server.server_address[1])
        return f"http://127.0.0.1:{port}/"

    def close(self) -> None:
        """Stop the page. A second call does nothing."""
        server = self._server
        self._server = None
        if server is None:
            return
        server.shutdown()
        server.server_close()


class _StatusFile(TypedDict):
    message: str
    url: str | None


def _is_local_app_url(url: object) -> TypeGuard[str]:
    return isinstance(url, str) and _LOCAL_APP_URL.fullmatch(url) is not None


def _read_status(raw: str) -> _StatusFile | None:
    try:
        value = cast("object", json.loads(raw))
    except json.JSONDecodeError:
        return None
    if not isinstance(value, dict):
        return None
    fields = cast("dict[object, object]", value)
    message = fields.get("message")
    url = fields.get("url")
    if not isinstance(message, str):
        return None
    if url is not None and _is_local_app_url(url):
        return {"message": message, "url": url}
    return {"message": message, "url": None}


def _exit_when_stdin_closes(stop: threading.Event) -> None:
    try:
        while sys.stdin.buffer.read(1) != b"":
            continue
    except OSError:
        logger.exception("The startup page lost the launcher")
    finally:
        stop.set()


def _serve_directory(directory: Path) -> None:
    stop = threading.Event()
    watcher = threading.Thread(
        target=_exit_when_stdin_closes, args=(stop,), name="ocr-startup-parent", daemon=True
    )
    watcher.start()
    page = StartupStatus()
    try:
        origin = page.start()
        port = origin.rsplit(":", 1)[-1].strip("/")
        temporary = directory / "port.tmp"
        _ = temporary.write_text(port, encoding="utf-8")
        _ = temporary.replace(directory / "port")
        seen = ""
        while not stop.is_set():
            try:
                raw = (directory / "status.json").read_text(encoding="utf-8")
            except OSError:
                raw = ""
            if raw and raw != seen:
                seen = raw
                status = _read_status(raw)
                if status is not None and status["url"]:
                    page.set_ready(status["url"])
                elif status is not None:
                    page.set_message(status["message"])
            _ = stop.wait(0.2)
    finally:
        page.close()


def main() -> None:
    """Serve the startup page until the launcher closes its input."""
    if len(sys.argv) != 2:
        raise SystemExit(2)
    directory = Path(sys.argv[1])
    if not directory.is_dir():
        raise SystemExit(2)
    _serve_directory(directory)


class StartupPageProcess:
    """Open the startup page in a separate process and update its sentence."""

    def __init__(self) -> None:
        self._lock: threading.Lock = threading.Lock()
        self._directory: tempfile.TemporaryDirectory[str] | None = None
        self._proc: subprocess.Popen[bytes] | None = None

    def start(self) -> str:
        """Start the page process and return its loopback URL."""
        directory = tempfile.TemporaryDirectory(prefix="ocr-startup-")
        root = Path(directory.name)
        (root / ".nobackup").touch()
        window_flag = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        flags = window_flag if isinstance(window_flag, int) else 0
        try:
            proc = subprocess.Popen(  # noqa: S603 - this interpreter serving one local page
                [sys.executable, "-m", "pdomain_ocr_simple_gui.desktop_shell.startup_page", str(root)],
                stdin=subprocess.PIPE,
                creationflags=flags,
            )
        except OSError:
            directory.cleanup()
            raise
        with self._lock:
            self._directory = directory
            self._proc = proc
        port_path = root / "port"
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                self.close()
                raise OSError("The startup page stopped before it opened")
            if port_path.is_file():
                try:
                    port = port_path.read_text(encoding="utf-8").strip()
                except (OSError, UnicodeError):
                    port = ""
                if port.isdigit():
                    return f"http://127.0.0.1:{port}/"
            time.sleep(0.05)
        self.close()
        raise OSError("The startup page did not open")

    def set_message(self, message: str) -> None:
        """Replace the sentence shown on the startup page."""
        _ = self._write({"message": message, "url": None})

    def set_ready(self, url: str) -> bool:
        """Tell the page to open one loopback app URL."""
        if not _is_local_app_url(url):
            logger.error("The startup page refused a non-local app URL")
            return False
        return self._write({"message": "The app is ready.", "url": url})

    def close(self) -> None:
        """Stop the page process. A second call does nothing."""
        with self._lock:
            proc = self._proc
            directory = self._directory
            self._proc = None
            self._directory = None
        if proc is not None and proc.stdin is not None:
            try:
                proc.stdin.close()
            except OSError:
                logger.exception("The startup page input could not be closed")
        if proc is not None and proc.poll() is None:
            try:
                _ = proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    _ = proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    _ = proc.wait(timeout=3)
        if directory is not None:
            try:
                directory.cleanup()
            except OSError:
                logger.exception("The startup page directory could not be removed")

    def _write(self, payload: _StatusFile) -> bool:
        for attempt in range(3):
            with self._lock:
                directory = self._directory
                if directory is None:
                    return False
                root = Path(directory.name)
                temporary = root / "status.json.tmp"
                target = root / "status.json"
                try:
                    _ = temporary.write_text(json.dumps(payload), encoding="utf-8")
                    _ = temporary.replace(target)
                except OSError:
                    if attempt == 2:
                        logger.exception("The startup page status could not be saved")
                else:
                    return True
            time.sleep(0.05)
        return False


if __name__ == "__main__":
    main()
