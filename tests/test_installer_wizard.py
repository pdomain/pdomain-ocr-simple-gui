from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    ("display", "wayland", "arguments", "expected"),
    [
        (":0", "", ["--yes"], "native install"),
        ("", "", ["--yes"], "native install"),
        (":0", "", ["--yes", "--dry-run"], "dry run"),
        (":0", "", [], "gui"),
        ("", "", [], "cli False"),
        ("", "wayland-0", [], "cli False"),
        (":0", "", ["--cli", "--yes"], "cli True"),
    ],
)
def test_wizard_mode(tmp_path: Path, display: str, wayland: str, arguments: list[str], expected: str) -> None:
    # Stub only the entry points that would install software or create a real window.
    script = """
import sys
from installer import wizard
from installer.unix import native

sys.stdin.isatty = lambda: True
wizard._run_cli = lambda *, assume_yes, dry_run: print("cli", assume_yes)
native.linux_dialog = lambda payload, **kwargs: print("gui")

async def install(payload, output):
    print("native install")
    assert payload.name == "appimage-payload"

native.install = install
wizard.main(sys.argv[1:])
"""
    env = {
        **os.environ,
        "DISPLAY": display,
        "WAYLAND_DISPLAY": wayland,
        "PD_SIMPLE_GUI_INSTALL_ROOT": str(tmp_path / "appimage-payload"),
    }
    result = subprocess.run(
        [sys.executable, "-c", script, *arguments],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )
    if expected == "dry run":
        expected = f"/bin/sh {tmp_path / 'appimage-payload' / 'install.sh'} --no-appimage -y"
    assert result.stdout.strip() == expected


@pytest.mark.parametrize(
    ("display", "wayland", "arguments", "tk_probe"),
    [
        (":0", "", [], True),
        (":0", "", ["--yes"], False),
        (":0", "", ["--cli"], False),
        ("", "", [], False),
        ("", "wayland-0", [], False),
    ],
)
def test_apprun_checks_tk_only_for_the_wizard_window(
    tmp_path: Path, display: str, wayland: str, arguments: list[str], tk_probe: bool
) -> None:
    python = tmp_path / "python3"
    _ = python.write_text(
        """#!/bin/sh
case "$1" in
  -c) case "$2" in *tkinter*) touch "$APPDIR/tk-probed";; esac ;;
  -m) printf '%s\\n' "$*" ;;
  *) exit 1 ;;
esac
""",
        encoding="utf-8",
    )
    python.chmod(0o755)
    apprun = Path(__file__).resolve().parents[1] / "installer/appimage/AppRun"
    result = subprocess.run(
        ["bash", str(apprun), *arguments],
        env={
            **os.environ,
            "APPDIR": str(tmp_path),
            "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
            "DISPLAY": display,
            "WAYLAND_DISPLAY": wayland,
        },
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )
    assert (tmp_path / "tk-probed").exists() is tk_probe
    assert result.stdout.splitlines()[-1] == " ".join(["-m", "installer.wizard", *arguments])
