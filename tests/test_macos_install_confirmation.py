"""The macOS installer distinguishes user cancellation from dialog failures."""

from __future__ import annotations

import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest


def test_macos_rebuild_archives_only_selected_wheel(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    out = tmp_path / "build directory"
    first = tmp_path / "first.whl"
    second = tmp_path / "second.whl"
    for wheel in (first, second):
        _ = wheel.write_bytes(wheel.name.encode())
        result = subprocess.run(
            ["/bin/sh", str(root / "installer/macos/build.sh"), str(out), str(wheel)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stderr
    with zipfile.ZipFile(out / "OCR-Simple-GUI-Installer.zip") as archive:
        assert archive.testzip() is None
        assert [name for name in archive.namelist() if name.endswith(".whl")] == [
            "Install OCR Simple GUI.app/Contents/Resources/payload/second.whl"
        ]
        launch = archive.getinfo("Install OCR Simple GUI.app/Contents/MacOS/launch")
        assert launch.external_attr >> 16 & 0o111


@pytest.mark.parametrize(
    ("status", "message", "expected"),
    [
        (1, "execution error: User canceled. (-128)", 0),
        (1, "Not authorized to send Apple events", 1),
        (2, "Dialog could not start", 2),
    ],
)
def test_initial_confirmation_preserves_real_errors(
    tmp_path: Path, status: int, message: str, expected: int
) -> None:
    root = Path(__file__).resolve().parents[1]
    fake = tmp_path / "osascript"
    _ = fake.write_text('#!/bin/sh\nprintf "%s\\n" "$FAKE_OSA_MESSAGE" >&2\nexit "$FAKE_OSA_STATUS"\n')
    fake.chmod(0o755)
    source = (root / "installer/macos/install-native.sh").read_text()
    script = tmp_path / "install-native.sh"
    _ = script.write_text(source.replace("/usr/bin/osascript", str(fake)))
    forbidden = tmp_path / "install-called"
    _ = (tmp_path / "install.sh").write_text(f'touch "{forbidden}"\nexit 93\n')
    result = subprocess.run(
        ["/bin/sh", str(script)],
        env={
            **os.environ,
            "TMPDIR": str(tmp_path),
            "FAKE_OSA_MESSAGE": message,
            "FAKE_OSA_STATUS": str(status),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == expected, result.stderr
    assert not forbidden.exists()
    if expected:
        assert message in result.stderr


@pytest.mark.parametrize("uv_location", ["missing", "configured", "homebrew"])
def test_confirmation_reports_dependencies_before_installing(tmp_path: Path, uv_location: str) -> None:
    root = Path(__file__).resolve().parents[1]
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for command in ("uname", "dirname", "mktemp", "touch", "grep", "rm"):
        executable = shutil.which(command)
        assert executable is not None
        (bin_dir / command).symlink_to(executable)
    homebrew_bin = tmp_path / "homebrew-bin"
    homebrew_bin.mkdir()
    if uv_location != "missing":
        uv = (bin_dir if uv_location == "configured" else homebrew_bin) / "uv"
        _ = uv.write_text("#!/bin/sh\nexit 0\n")
        uv.chmod(0o755)
    osascript = tmp_path / "osascript"
    _ = osascript.write_text('#!/bin/sh\nprintf "%s\\n" "$3" > "$CAPTURED_DIALOG"\necho "(-128)"\nexit 1\n')
    osascript.chmod(0o755)
    source = (root / "installer/macos/install-native.sh").read_text()
    script = tmp_path / "install-native.sh"
    _ = script.write_text(
        source.replace("/usr/bin/osascript", str(osascript))
        .replace("/opt/homebrew/bin", str(homebrew_bin))
        .replace("/usr/local/bin", str(tmp_path / "local-bin"))
    )
    dialog = tmp_path / "dialog"

    result = subprocess.run(
        ["/bin/sh", str(script)],
        env={
            "PATH": str(bin_dir),
            "TMPDIR": str(tmp_path),
            "HOME": str(tmp_path / "home"),
            "UV_INSTALL_DIR": str(bin_dir),
            "CAPTURED_DIALOG": str(dialog),
        },
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    message = dialog.read_text()
    assert "PyTorch and the other OCR libraries will go into the app's own environment." in message
    if uv_location != "missing":
        assert "uv: Already installed." in message
        assert "Python: A compatible version is already installed." in message
    else:
        assert "uv: Required." in message
        assert "Python: uv will find or download a compatible version." in message
