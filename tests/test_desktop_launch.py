"""Reuse authenticated desktop servers without starting duplicate backends."""

from __future__ import annotations

import json
import os
import subprocess
import threading
from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest

from pdomain_ocr_simple_gui import desktop
from pdomain_ocr_simple_gui.desktop_shell import startup_page
from pdomain_ocr_simple_gui.instance import InstanceReply, InstanceStore, new_instance_record

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


def test_launch_pointer_only_uses_an_app_owned_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PD_OCR_UPDATE_BOOT", raising=False)
    updates = tmp_path / "updates"
    candidate = updates / "version-directory" / "environment"
    candidate /= "Scripts/python.exe" if os.name == "nt" else "bin/python"
    candidate.parent.mkdir(parents=True)
    candidate.touch()
    pointer = updates / "current.json"
    pointer.write_text(json.dumps({"python": str(candidate), "version": "1.0"}))
    assert desktop._activated_python(tmp_path) == candidate

    outside = tmp_path / candidate.name
    outside.touch()
    pointer.write_text(json.dumps({"python": str(outside), "version": "1.0"}))
    assert desktop._activated_python(tmp_path) is None


def test_second_launch_reuses_visible_client_without_new_tab(monkeypatch: pytest.MonkeyPatch) -> None:
    record = new_instance_record("http://127.0.0.1:8004")
    request = Mock(
        return_value=InstanceReply(
            app_id=record.app_id, instance_id=record.instance_id, challenge="ok", accepted=True
        )
    )
    browser = Mock()
    monkeypatch.setattr(desktop, "request_instance", request)
    monkeypatch.setattr(desktop.webbrowser, "open", browser)
    desktop.show_existing(record)
    request.assert_called_once_with(record, "show")
    browser.assert_not_called()


def test_unfocusable_tab_gets_one_browser_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    record = new_instance_record("http://127.0.0.1:8004")
    request = Mock(
        return_value=InstanceReply(
            app_id=record.app_id, instance_id=record.instance_id, challenge="ok", accepted=False
        )
    )
    browser = Mock(return_value=True)
    monkeypatch.setattr(desktop, "request_instance", request)
    monkeypatch.setattr(desktop.webbrowser, "open", browser)
    desktop.show_existing(record)
    browser.assert_called_once_with(record.origin)


def test_failed_browser_open_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    record = new_instance_record("http://127.0.0.1:8004")
    monkeypatch.setattr(
        desktop,
        "request_instance",
        Mock(
            return_value=InstanceReply(
                app_id=record.app_id, instance_id=record.instance_id, challenge="ok", accepted=False
            )
        ),
    )
    monkeypatch.setattr(desktop.webbrowser, "open", Mock(return_value=False))
    with pytest.raises(RuntimeError, match="browser"):
        desktop.show_existing(record)


def test_active_owner_with_unreadable_record_cannot_be_replaced(tmp_path: Path) -> None:
    owner = InstanceStore(tmp_path / "state")
    contender = InstanceStore(tmp_path / "state")
    with owner.lifetime_lock, pytest.raises(RuntimeError, match="unresponsive"):
        _ = desktop.wait_for_instance(contender, timeout=0)
    assert not owner.record_path.exists()


def test_existing_instance_requires_authenticated_discovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = InstanceStore(tmp_path / "state")
    record = new_instance_record("http://127.0.0.1:8004")
    with store.startup_lock, store.lifetime_lock:
        store.publish(record)
        request = Mock(
            return_value=InstanceReply(
                app_id=record.app_id, instance_id=record.instance_id, challenge="ok", accepted=True
            )
        )
        monkeypatch.setattr(desktop, "request_instance", request)
        assert desktop.wait_for_instance(store, timeout=1) == record
        assert request.call_count == 1
        assert request.call_args.args == (record, "status")
        assert 0 < request.call_args.kwargs["timeout"] <= 1


def test_first_launcher_holds_both_locks_before_starting_backend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    observed: list[bool] = []

    def serve(store: InstanceStore) -> None:
        observed.extend([store.startup_lock.is_locked, store.lifetime_lock.is_locked])

    monkeypatch.setattr(desktop, "serve_new_instance", serve)
    desktop.run_desktop(tmp_path / "state")
    assert observed == [True, True]
    assert not InstanceStore(tmp_path / "state").lifetime_lock.is_locked


def test_failed_startup_releases_locks_for_retry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(_store: InstanceStore) -> None:
        raise RuntimeError("startup failed")

    monkeypatch.setattr(desktop, "serve_new_instance", fail)
    with pytest.raises(RuntimeError, match="startup failed"):
        desktop.run_desktop(tmp_path / "state")
    contender = InstanceStore(tmp_path / "state")
    with contender.startup_lock.acquire(timeout=0), contender.lifetime_lock.acquire(timeout=0):
        assert contender.lifetime_lock.is_locked


def test_graphical_error_keeps_message_as_data(monkeypatch: pytest.MonkeyPatch) -> None:
    message = 'bad path; $(touch /unwanted) "quoted"'
    runner = Mock()
    monkeypatch.setattr(desktop.sys, "platform", "linux")
    monkeypatch.setattr(desktop.shutil, "which", lambda name: "/usr/bin/zenity" if name == "zenity" else None)
    monkeypatch.setattr(desktop.subprocess, "run", runner)
    desktop.show_launch_error(message)
    assert runner.call_args.args[0] == [
        "/usr/bin/zenity",
        "--error",
        "--title=OCR Simple GUI",
        f"--text={message}",
    ]
    assert "shell" not in runner.call_args.kwargs
    assert runner.call_args.kwargs["timeout"] == 120


def test_missing_graphical_dialog_never_runs_an_arbitrary_command(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = Mock()
    monkeypatch.setattr(desktop.sys, "platform", "linux")
    monkeypatch.setattr(desktop.shutil, "which", lambda _name: None)
    monkeypatch.setattr(desktop.subprocess, "run", runner)
    desktop.show_launch_error("Cannot start")
    runner.assert_not_called()


def test_uninstall_marker_blocks_new_launch_until_finalization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = tmp_path / "state"
    state.mkdir()
    _ = (state / "uninstall-in-progress.json").write_text("incomplete", encoding="utf-8")
    server = Mock()
    monkeypatch.setattr(desktop, "serve_new_instance", server)
    with pytest.raises(RuntimeError, match="uninstall is incomplete"):
        desktop.run_desktop(state)
    server.assert_not_called()


def test_native_window_reuses_authenticated_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record = new_instance_record("http://127.0.0.1:8004")
    wait = Mock(return_value=record)
    spawn = Mock()
    monkeypatch.setattr(desktop, "wait_for_instance", wait)
    monkeypatch.setattr(subprocess, "Popen", spawn)
    with InstanceStore(tmp_path).lifetime_lock:
        assert desktop.native_window_origin(tmp_path) == record.origin
    wait.assert_called_once()
    spawn.assert_not_called()


def test_native_window_starts_desktop_server_without_browser(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record = new_instance_record("http://127.0.0.1:8004")
    wait = Mock(return_value=record)
    spawn = Mock()
    monkeypatch.setattr(desktop, "wait_for_instance", wait)
    monkeypatch.setattr(subprocess, "Popen", spawn)
    assert desktop.native_window_origin(tmp_path) == record.origin
    wait.assert_called_once()
    spawn.assert_called_once()
    assert spawn.call_args.kwargs["env"]["PD_OCR_NATIVE_WINDOW_SERVER"] == "1"
    assert spawn.call_args.kwargs["start_new_session"] is True


class _FakeServer:
    def __init__(self, on_run: Callable[[_FakeServer, object], None]) -> None:
        self._on_run = on_run
        self.started = False
        self.should_exit = False

    def run(self, sockets: object = None) -> None:
        self._on_run(self, sockets)


def _stub_serve_new_instance_deps(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fake_startup_cls: type,
    on_server_run: Callable[[_FakeServer, object], None],
) -> None:
    import pdomain_ops.suite as suite_mod
    import pdomain_ops.suite.prefs as prefs_mod
    import uvicorn

    from pdomain_ocr_simple_gui import cache_configuration, locations
    from pdomain_ocr_simple_gui.app import app

    monkeypatch.delenv("PD_OCR_UPDATE_BOOT", raising=False)
    monkeypatch.delenv("PD_OCR_NATIVE_WINDOW_SERVER", raising=False)
    monkeypatch.setattr(cache_configuration, "apply_saved_model_cache_location", lambda: None)
    monkeypatch.setattr(startup_page, "StartupPageProcess", fake_startup_cls)
    monkeypatch.setattr(desktop, "resolve_start_port", lambda _port, _env: 0)
    monkeypatch.setattr(suite_mod, "register_self", lambda **_kwargs: None)
    monkeypatch.setattr(
        prefs_mod,
        "LocalFilePrefs",
        lambda: SimpleNamespace(read=lambda: SimpleNamespace(apps={})),
    )
    monkeypatch.setattr(
        locations,
        "get_locations",
        lambda: SimpleNamespace(preferences_path=tmp_path / "preferences.json"),
    )
    previous_runtime = getattr(app.state, "desktop_runtime", None)
    monkeypatch.setattr(app.state, "desktop_runtime", previous_runtime, raising=False)

    class FakeConfig:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        def load(self) -> None:
            pass

    def make_server(_config: object) -> _FakeServer:
        return _FakeServer(on_server_run)

    monkeypatch.setattr(uvicorn, "Config", FakeConfig)
    monkeypatch.setattr(uvicorn, "Server", make_server)


def test_foreground_browser_open_does_not_block_server_startup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state_root = tmp_path / "state"
    store = InstanceStore(state_root)

    browser_started = threading.Event()
    release_browser = threading.Event()
    browser_returned = threading.Event()
    server_started = threading.Event()
    ready_set = threading.Event()
    opened_urls: list[str] = []
    ready_urls: list[str] = []
    lock_free_in_server_run = False
    browser_still_blocked_in_server_run = False

    class FakeStartupPage:
        def start(self) -> str:
            return "http://127.0.0.1:43210/"

        def set_message(self, _message: str) -> None:
            pass

        def set_ready(self, url: str) -> bool:
            ready_urls.append(url)
            ready_set.set()
            return True

        def close(self) -> None:
            pass

    def blocking_open(url: str) -> bool:
        opened_urls.append(url)
        browser_started.set()
        release_browser.wait(timeout=5)
        browser_returned.set()
        return True

    def fake_request(record: desktop.InstanceRecord, _action: str, **_kwargs: object) -> InstanceReply:
        return InstanceReply(
            app_id=record.app_id, instance_id=record.instance_id, challenge="ok", accepted=True
        )

    def on_server_run(server: _FakeServer, _sockets: object) -> None:
        nonlocal lock_free_in_server_run, browser_still_blocked_in_server_run
        assert browser_started.wait(timeout=2)
        browser_still_blocked_in_server_run = not browser_returned.is_set()
        contender = InstanceStore(state_root)
        with contender.startup_lock.acquire(timeout=0):
            lock_free_in_server_run = True
        assert ready_set.wait(timeout=2)
        assert not browser_returned.is_set()
        server.started = True
        server_started.set()

    _stub_serve_new_instance_deps(tmp_path, monkeypatch, FakeStartupPage, on_server_run)
    monkeypatch.setattr(desktop.webbrowser, "open", blocking_open)
    monkeypatch.setattr(desktop, "request_instance", fake_request)

    errors: list[BaseException] = []

    def run_serve() -> None:
        try:
            with store.startup_lock.acquire(timeout=5), store.lifetime_lock.acquire(timeout=5):
                desktop.serve_new_instance(store)
        except BaseException as exc:  # pragma: no cover - surfaced below
            errors.append(exc)

    worker = threading.Thread(target=run_serve, daemon=True)
    worker.start()
    try:
        assert server_started.wait(timeout=2), "server.run() was blocked by webbrowser.open()"
        worker.join(timeout=2)
        assert not worker.is_alive()
        assert not errors
        assert lock_free_in_server_run is True
        assert browser_still_blocked_in_server_run is True
        assert opened_urls == ["http://127.0.0.1:43210/"]
        assert len(ready_urls) == 1
        assert ready_urls[0].startswith("http://127.0.0.1:")
    finally:
        release_browser.set()
        worker.join(timeout=2)


def test_redirect_startup_falls_back_when_startup_browser_open_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = new_instance_record("http://127.0.0.1:8004")
    startup = Mock()
    startup.set_ready.return_value = True
    failed = threading.Event()
    failed.set()
    browser = Mock(return_value=True)
    monkeypatch.setattr(
        desktop,
        "request_instance",
        Mock(
            return_value=InstanceReply(
                app_id=record.app_id, instance_id=record.instance_id, challenge="ok", accepted=True
            )
        ),
    )
    monkeypatch.setattr(desktop.webbrowser, "open", browser)

    desktop._redirect_startup_when_ready(startup, record, failed)

    startup.set_ready.assert_not_called()
    browser.assert_called_once_with(record.origin)


def test_serve_new_instance_falls_back_when_startup_browser_open_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state_root = tmp_path / "state"
    store = InstanceStore(state_root)

    startup_closed = threading.Event()
    fallback_opened = threading.Event()
    opened_urls: list[str] = []

    class FakeStartupPage:
        def start(self) -> str:
            return "http://127.0.0.1:43211/"

        def set_message(self, _message: str) -> None:
            pass

        def set_ready(self, _url: str) -> bool:
            raise AssertionError("set_ready should not be used after startup browser launch failed")

        def close(self) -> None:
            startup_closed.set()

    def fake_open(url: str) -> bool:
        opened_urls.append(url)
        if url == "http://127.0.0.1:43211/":
            return False
        fallback_opened.set()
        return True

    def fake_request(record: desktop.InstanceRecord, _action: str, **_kwargs: object) -> InstanceReply:
        assert startup_closed.wait(timeout=2)
        return InstanceReply(
            app_id=record.app_id, instance_id=record.instance_id, challenge="ok", accepted=True
        )

    def on_server_run(server: _FakeServer, _sockets: object) -> None:
        assert startup_closed.wait(timeout=2)
        assert fallback_opened.wait(timeout=2)
        server.started = True

    _stub_serve_new_instance_deps(tmp_path, monkeypatch, FakeStartupPage, on_server_run)
    monkeypatch.setattr(desktop.webbrowser, "open", fake_open)
    monkeypatch.setattr(desktop, "request_instance", fake_request)

    with store.startup_lock.acquire(timeout=5), store.lifetime_lock.acquire(timeout=5):
        desktop.serve_new_instance(store)

    assert startup_closed.is_set()
    assert len(opened_urls) == 2
    assert opened_urls[0] == "http://127.0.0.1:43211/"
    assert opened_urls[1].startswith("http://127.0.0.1:")


def test_open_startup_page_records_failure_and_closes_on_oserror(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    startup = Mock()
    failed = threading.Event()
    monkeypatch.setattr(desktop.webbrowser, "open", Mock(side_effect=OSError("no browser")))

    desktop._open_startup_page(startup, "http://127.0.0.1:43212/", failed)

    assert failed.is_set()
    startup.close.assert_called_once()


def test_second_launch_releases_startup_lock_before_blocking_browser_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state_root = tmp_path / "state"
    owner = InstanceStore(state_root)
    record = new_instance_record("http://127.0.0.1:8004")

    browser_started = threading.Event()
    release_browser = threading.Event()
    lock_free_during_open = False

    def fake_request(target: desktop.InstanceRecord, action: str, **_kwargs: object) -> InstanceReply:
        return InstanceReply(
            app_id=target.app_id,
            instance_id=target.instance_id,
            challenge="ok",
            accepted=(action == "status"),
        )

    def blocking_open(url: str) -> bool:
        nonlocal lock_free_during_open
        assert url == record.origin
        contender = InstanceStore(state_root)
        try:
            with contender.startup_lock.acquire(timeout=0):
                lock_free_during_open = True
        except desktop.Timeout:
            lock_free_during_open = False
        browser_started.set()
        release_browser.wait(timeout=5)
        return True

    monkeypatch.delenv("PD_OCR_NATIVE_WINDOW_SERVER", raising=False)
    monkeypatch.setattr(desktop, "request_instance", fake_request)
    monkeypatch.setattr(desktop.webbrowser, "open", blocking_open)

    with owner.lifetime_lock:
        with owner.startup_lock:
            owner.publish(record)
        errors: list[BaseException] = []

        def run_second() -> None:
            try:
                desktop.run_desktop(state_root)
            except BaseException as exc:  # pragma: no cover - surfaced below
                errors.append(exc)

        worker = threading.Thread(target=run_second, daemon=True)
        worker.start()
        try:
            assert browser_started.wait(timeout=2)
            assert lock_free_during_open is True
        finally:
            release_browser.set()
            worker.join(timeout=2)
        assert not errors
