"""The page that opens while the desktop app is still starting."""

from __future__ import annotations

import http.client
import json
import time

from pdomain_ocr_simple_gui.startup_page import StartupPageProcess, StartupStatus


def _read(origin: str, path: str) -> bytes:
    host_port = origin.removeprefix("http://").strip("/")
    host, separator, port_text = host_port.partition(":")
    if separator != ":" or not port_text.isdigit():
        raise AssertionError(origin)
    connection = http.client.HTTPConnection(host, int(port_text), timeout=2)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        return response.read()
    finally:
        connection.close()


def _status(origin: str) -> dict[str, object]:
    value = json.loads(_read(origin, "/status").decode("utf-8"))
    if not isinstance(value, dict):
        raise AssertionError(value)
    body: dict[str, object] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            raise AssertionError(value)
        body[key] = item
    return body


def test_startup_page_opens_before_the_app_and_then_names_it() -> None:
    status = StartupStatus()
    try:
        origin = status.start()
        page = _read(origin, "/").decode("utf-8")
        assert "Starting the Python app." in page
        assert _status(origin) == {"message": "Starting the Python app.", "url": None}

        status.set_message("Loading the OCR engines. The first start can take a minute.")
        status.set_ready("http://127.0.0.1:9/")
        status.set_message("This must not replace the ready page.")
        assert _status(origin) == {"message": "The app is ready.", "url": "http://127.0.0.1:9/"}
    finally:
        status.close()


def _wait_for_status(origin: str, message: str) -> dict[str, object]:
    deadline = time.monotonic() + 5
    last: dict[str, object] = {}
    while time.monotonic() < deadline:
        body = _status(origin)
        last = body
        if body.get("message") == message:
            return body
        time.sleep(0.1)
    message_text = last.get("message")
    raise AssertionError(f"startup status stayed {message_text!r}")


def test_startup_process_reports_progress_before_the_app_exists() -> None:
    page = StartupPageProcess()
    try:
        origin = page.start()
        html = _read(origin, "/").decode("utf-8")
        assert "Starting the Python app." in html
        page.set_message("Loading the OCR engines. The first start can take a minute.")
        loading = _wait_for_status(origin, "Loading the OCR engines. The first start can take a minute.")
        assert loading["url"] is None
        assert page.set_ready("http://127.0.0.1:9/") is True
        ready = _wait_for_status(origin, "The app is ready.")
        assert ready["url"] == "http://127.0.0.1:9/"
        page.set_message("This must not replace the ready page.")
        time.sleep(0.6)
        assert _status(origin) == {"message": "The app is ready.", "url": "http://127.0.0.1:9/"}
        assert page.set_ready("http://example.test/") is False
        time.sleep(0.6)
        assert _status(origin)["url"] == "http://127.0.0.1:9/"
    finally:
        page.close()
