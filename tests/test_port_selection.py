"""Port selection: precedence of --port / env var / default, and holding the port."""

from __future__ import annotations

import socket
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

import pdomain_ocr_simple_gui.__main__ as main_mod
from pdomain_ocr_simple_gui.ports import (
    PORT_ENV_VAR,
    PREFERRED_PORT,
    bind_listening_socket,
    resolve_start_port,
)

if TYPE_CHECKING:
    from collections.abc import Iterator


@pytest.fixture
def occupied_port() -> Iterator[int]:
    """A port held by a live listener for the length of the test."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as holder:
        holder.bind(("127.0.0.1", 0))
        holder.listen()
        yield int(holder.getsockname()[1])


class TestPrecedence:
    def test_default_when_nothing_given(self) -> None:
        assert resolve_start_port(None, {}) == PREFERRED_PORT == 8004

    def test_env_beats_default(self) -> None:
        assert resolve_start_port(None, {PORT_ENV_VAR: "9100"}) == 9100

    def test_explicit_flag_beats_env(self) -> None:
        assert resolve_start_port(8010, {PORT_ENV_VAR: "9100"}) == 8010

    def test_explicit_flag_equal_to_default_still_beats_env(self) -> None:
        """The case the old code could not tell apart: --port 8004 with env set."""
        assert resolve_start_port(8004, {PORT_ENV_VAR: "9100"}) == 8004

    def test_invalid_env_falls_back_to_default(self, caplog: pytest.LogCaptureFixture) -> None:
        assert resolve_start_port(None, {PORT_ENV_VAR: "nope"}) == PREFERRED_PORT
        assert PORT_ENV_VAR in caplog.text

    def test_help_states_precedence(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit):
            main_mod._parse_args(["--help"])
        text = " ".join(capsys.readouterr().out.split())
        assert f"this flag, then the {PORT_ENV_VAR} env var, then 8004" in text

    @pytest.mark.parametrize(
        ("argv", "env", "expected"),
        [
            ([], {}, 8004),
            ([], {PORT_ENV_VAR: "9100"}, 9100),
            (["--port", "8010"], {PORT_ENV_VAR: "9100"}, 8010),
            (["--port", "8004"], {PORT_ENV_VAR: "9100"}, 8004),
        ],
    )
    def test_main_binds_from_resolved_start_port(
        self,
        monkeypatch: pytest.MonkeyPatch,
        argv: list[str],
        env: dict[str, str],
        expected: int,
    ) -> None:
        monkeypatch.delenv(PORT_ENV_VAR, raising=False)
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        fake_sock = MagicMock()
        fake_sock.getsockname.return_value = ("127.0.0.1", expected)
        bind = MagicMock(return_value=fake_sock)
        with (
            patch.object(main_mod, "bind_listening_socket", bind),
            patch.object(main_mod, "_serve"),
            patch.object(main_mod, "register_self"),
        ):
            main_mod.main([*argv, "--no-browser"])
        assert bind.call_args.args == ("127.0.0.1", expected)


class TestHoldingThePort:
    def test_walks_past_an_occupied_port(self, occupied_port: int) -> None:
        sock = bind_listening_socket("127.0.0.1", occupied_port)
        try:
            assert int(sock.getsockname()[1]) > occupied_port
        finally:
            sock.close()

    def test_raises_when_window_is_exhausted(self, occupied_port: int) -> None:
        with pytest.raises(RuntimeError, match="free port"):
            bind_listening_socket("127.0.0.1", occupied_port, max_attempts=1)

    def test_returned_socket_excludes_other_binders(self) -> None:
        """The race fix: once returned, nobody else can take the port."""
        sock = bind_listening_socket("127.0.0.1", 0)
        try:
            port = int(sock.getsockname()[1])
            for reuse in (0, 1):
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as rival:
                    rival.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, reuse)
                    with pytest.raises(OSError):  # errno differs by OS
                        rival.bind(("127.0.0.1", port))
        finally:
            sock.close()

    def test_main_hands_uvicorn_the_held_socket_and_real_port(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Registry, printed URL and browser all use the port of the socket given to uvicorn."""
        seen: dict[str, object] = {}

        def fake_serve(sock: socket.socket, *, host: str, port: int, reload: bool) -> None:
            seen["fileno_open"] = sock.fileno() != -1
            seen["sock_port"] = int(sock.getsockname()[1])
            seen["port"] = port
            seen["host"] = host
            seen["reload"] = reload
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as rival:
                try:
                    rival.bind(("127.0.0.1", port))
                except OSError:
                    seen["rival_blocked"] = True
                else:
                    seen["rival_blocked"] = False

        register = MagicMock()
        with (
            patch.object(main_mod, "_serve", fake_serve),
            patch.object(main_mod, "register_self", register),
            patch.object(main_mod, "_open_browser_when_ready"),
            patch("threading.Thread.start") as thread_start,
        ):
            main_mod.main(["--port", "0"])

        port = seen["port"]
        assert isinstance(port, int)
        assert port > 0
        assert seen["fileno_open"] is True
        assert seen["sock_port"] == port
        assert seen["rival_blocked"] is True
        assert register.call_args.kwargs["actual_port"] == port
        assert f"at http://127.0.0.1:{port}/" in capsys.readouterr().out
        thread_start.assert_called_once()
