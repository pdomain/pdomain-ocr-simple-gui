"""Tests for scripts/release-common.sh AppImage build-and-attach and just build-appimage."""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import subprocess
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
APPIMAGE_NAME = "pdomain-ocr-simple-gui-installer-x86_64.AppImage"
APPIMAGE_SHA256_NAME = f"{APPIMAGE_NAME}.sha256"


def _write_executable(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def test_release_common_builds_and_attaches_appimage_and_sha256(tmp_path: Path) -> None:
    """Release flow builds AppImage from the built wheel and attaches wheel, sdist, AppImage, and .sha256."""
    origin = tmp_path / "origin.git"
    work = tmp_path / "work"
    _ = subprocess.run(["git", "init", "--bare", str(origin)], check=True, capture_output=True)
    _ = subprocess.run(["git", "init", "-b", "master", str(work)], check=True, capture_output=True)
    _ = subprocess.run(["git", "-C", str(work), "config", "user.name", "Test"], check=True)
    _ = subprocess.run(["git", "-C", str(work), "config", "user.email", "test@example.invalid"], check=True)
    _ = subprocess.run(["git", "-C", str(work), "remote", "add", "origin", str(origin)], check=True)

    scripts_dir = work / "scripts"
    scripts_dir.mkdir()
    _ = shutil.copy2(os.path.join(REPO_ROOT, "scripts/release-common.sh"), scripts_dir / "release-common.sh")

    wheel_name = "pdomain_ocr_simple_gui-0.6.0-py3-none-any.whl"
    sdist_name = "pdomain_ocr_simple_gui-0.6.0.tar.gz"
    appimage_bytes = b"fake-appimage-payload\n"

    _write_executable(
        scripts_dir / "do-release.sh",
        """#!/usr/bin/env bash
set -eu
RELEASE_REPO="pdomain/pdomain-ocr-simple-gui"
RELEASE_PREFLIGHT="true"
. "$(dirname "$0")/release-common.sh"
pd_release_main "$@"
""",
    )

    build_log = tmp_path / "appimage-args.log"
    _write_executable(
        work / "installer/build_appimage.sh",
        f"""#!/usr/bin/env bash
set -euo pipefail
printf '%s\\n' "$@" > "{build_log}"
out=""
wheel=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --out) out="$2"; shift 2 ;;
        --wheel) wheel="$2"; shift 2 ;;
        *) exit 2 ;;
    esac
done
[[ -n "$out" && -f "$wheel" ]]
mkdir -p "$out"
printf 'fake-appimage-payload\\n' > "$out/{APPIMAGE_NAME}"
cp "$out/{APPIMAGE_NAME}" "$out/OCR-Simple-GUI-Installer.AppImage"
""",
    )

    fake_bin = tmp_path / "bin"
    gh_log = tmp_path / "gh-args.log"
    _write_executable(
        fake_bin / "just",
        f"""#!/usr/bin/env bash
set -euo pipefail
if [[ "${{1:-}}" = "build" ]]; then
    mkdir -p dist
    printf 'wheel' > "dist/{wheel_name}"
    printf 'sdist' > "dist/{sdist_name}"
    exit 0
fi
exit 0
""",
    )
    _write_executable(
        fake_bin / "gh",
        f"""#!/usr/bin/env bash
set -euo pipefail
printf '%s\\n' "$@" > "{gh_log}"
""",
    )

    _ = subprocess.run(["git", "-C", str(work), "add", "."], check=True)
    _ = subprocess.run(["git", "-C", str(work), "commit", "-m", "init"], check=True, capture_output=True)
    _ = subprocess.run(["git", "-C", str(work), "tag", "-a", "v0.5.7", "-m", "v0.5.7"], check=True)
    _ = subprocess.run(
        ["git", "-C", str(work), "push", "-u", "origin", "master", "--tags"], check=True, capture_output=True
    )

    env = {**os.environ, "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}", "BUMP": "minor"}
    result = subprocess.run(
        ["./scripts/do-release.sh"],
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"

    assert build_log.read_text(encoding="utf-8").splitlines() == [
        "--out",
        "dist",
        "--wheel",
        f"dist/{wheel_name}",
    ]

    sha_file = work / "dist" / APPIMAGE_SHA256_NAME
    assert sha_file.is_file()
    expected_digest = hashlib.sha256(appimage_bytes).hexdigest()
    assert sha_file.read_text(encoding="utf-8").strip() == f"{expected_digest}  {APPIMAGE_NAME}"

    gh_args = gh_log.read_text(encoding="utf-8").splitlines()
    assert gh_args[:3] == ["release", "create", "v0.6.0"]
    assert f"dist/{wheel_name}" in gh_args
    assert f"dist/{sdist_name}" in gh_args
    assert f"dist/{APPIMAGE_NAME}" in gh_args
    assert f"dist/{APPIMAGE_SHA256_NAME}" in gh_args
    assert "dist/OCR-Simple-GUI-Installer.AppImage" not in gh_args


def test_just_build_appimage_recipe_invokes_builder_with_wheel_and_sha256() -> None:
    """The build-appimage just recipe builds the wheel, runs build_appimage.sh, and writes a .sha256 file."""
    result = subprocess.run(
        ["just", "--show", "build-appimage"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "installer/build_appimage.sh" in result.stdout
    assert "--wheel" in result.stdout
    assert ".sha256" in result.stdout
