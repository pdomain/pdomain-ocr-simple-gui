"""Tests for scripts/release-common.sh and just build-appimage."""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import subprocess
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pathlib import Path

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
APPIMAGE_NAME = "pdomain-ocr-simple-gui-installer-x86_64.AppImage"
APPIMAGE_SHA256_NAME = f"{APPIMAGE_NAME}.sha256"
WHEEL_NAME = "pdomain_ocr_simple_gui-0.6.0-py3-none-any.whl"
SDIST_NAME = "pdomain_ocr_simple_gui-0.6.0.tar.gz"


def _write_executable(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


class ReleaseSandbox:
    """A throwaway checkout with a local bare remote and stub just, gh and AppImage builder."""

    def __init__(self, tmp_path: Path) -> None:
        self.origin = tmp_path / "origin.git"
        self.work = tmp_path / "work"
        self.bin = tmp_path / "bin"
        self.gh_log = tmp_path / "gh-args.log"
        self.appimage_log = tmp_path / "appimage-args.log"
        self.git("init", "--bare", str(self.origin), cwd=tmp_path)
        self.git("init", "-b", "master", str(self.work), cwd=tmp_path)
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("remote", "add", "origin", str(self.origin))

        scripts_dir = self.work / "scripts"
        scripts_dir.mkdir()
        _ = shutil.copy2(
            os.path.join(REPO_ROOT, "scripts/release-common.sh"), scripts_dir / "release-common.sh"
        )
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
        _write_executable(
            self.work / "installer/build_appimage.sh",
            f"""#!/usr/bin/env bash
set -euo pipefail
[[ -z "${{FAIL_APPIMAGE:-}}" ]] || exit 1
printf '%s\\n' "$@" > "{self.appimage_log}"
[[ "$1" = --out && "$3" = --wheel && -f "$4" ]]
printf 'fake-appimage-payload\\n' > "$2/{APPIMAGE_NAME}"
cp "$2/{APPIMAGE_NAME}" "$2/OCR-Simple-GUI-Installer.AppImage"
""",
        )
        # Like hatch-vcs, the stub names its files after the version it is told.
        _write_executable(
            self.bin / "just",
            """#!/usr/bin/env bash
set -euo pipefail
[[ "$1" = build && -z "${FAIL_BUILD:-}" ]]
version="${BUILD_VERSION:-${SETUPTOOLS_SCM_PRETEND_VERSION:-0.0.dev0}}"
mkdir -p dist
printf 'wheel' > "dist/pdomain_ocr_simple_gui-$version-py3-none-any.whl"
printf 'sdist' > "dist/pdomain_ocr_simple_gui-$version.tar.gz"
[[ -z "${DIRTY_BUILD:-}" ]] || echo changed >> tracked.txt
""",
        )
        _write_executable(
            self.bin / "gh",
            f"""#!/usr/bin/env bash
set -euo pipefail
[[ -z "${{FAIL_GH:-}}" ]] || exit 1
printf '%s\\n' "$@" > "{self.gh_log}"
""",
        )
        _ = (self.work / ".gitignore").write_text("dist/\n", encoding="utf-8")
        _ = (self.work / "tracked.txt").write_text("original\n", encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-m", "init")
        self.git("tag", "-a", "v0.5.7", "-m", "v0.5.7")
        self.git("push", "-u", "origin", "master", "--tags")
        self.git("commit", "--allow-empty", "-m", "unreleased work")

    def git(self, *args: str, cwd: Path | None = None) -> str:
        result = subprocess.run(
            ["git", *args], cwd=cwd or self.work, check=True, capture_output=True, text=True
        )
        return result.stdout.strip()

    def release(self, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["./scripts/do-release.sh"],
            cwd=self.work,
            env={
                **os.environ,
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                "BUMP": "minor",
                **env,
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def remote_state(self) -> tuple[str, str]:
        return self.git("tag", cwd=self.origin), self.git("rev-parse", "master", cwd=self.origin)


@pytest.fixture
def sandbox(tmp_path: Path) -> ReleaseSandbox:
    return ReleaseSandbox(tmp_path)


def test_release_attaches_wheel_sdist_appimage_and_checksum(sandbox: ReleaseSandbox) -> None:
    result = sandbox.release()
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"

    assert sandbox.appimage_log.read_text(encoding="utf-8").splitlines() == [
        "--out",
        "dist",
        "--wheel",
        f"dist/{WHEEL_NAME}",
    ]
    expected_digest = hashlib.sha256(b"fake-appimage-payload\n").hexdigest()
    sha_file = sandbox.work / "dist" / APPIMAGE_SHA256_NAME
    assert sha_file.read_text(encoding="utf-8").strip() == f"{expected_digest}  {APPIMAGE_NAME}"

    gh_args = sandbox.gh_log.read_text(encoding="utf-8").splitlines()
    assert gh_args[:3] == ["release", "create", "v0.6.0"]
    assert sorted(arg for arg in gh_args if arg.startswith("dist/")) == sorted(
        f"dist/{name}" for name in (WHEEL_NAME, SDIST_NAME, APPIMAGE_NAME, APPIMAGE_SHA256_NAME)
    )
    tags, remote_master = sandbox.remote_state()
    assert sorted(tags.splitlines()) == ["v0.5.7", "v0.6.0"]
    assert remote_master == sandbox.git("rev-parse", "v0.6.0^{commit}")


@pytest.mark.parametrize(
    "failure",
    [
        {"FAIL_BUILD": "1"},
        {"FAIL_APPIMAGE": "1"},
        {"BUILD_VERSION": "0.6.1.dev0"},
        {"DIRTY_BUILD": "1"},
    ],
    ids=["build", "appimage", "wrong-version", "build-changes-tracked-files"],
)
def test_failed_build_tags_and_pushes_nothing(sandbox: ReleaseSandbox, failure: dict[str, str]) -> None:
    before = sandbox.remote_state()

    result = sandbox.release(**failure)

    assert result.returncode != 0
    assert "Nothing was tagged or pushed" in result.stderr
    assert sandbox.remote_state() == before
    assert sandbox.git("tag") == "v0.5.7"
    assert not sandbox.gh_log.exists()


def test_release_keeps_other_files_in_dist(sandbox: ReleaseSandbox) -> None:
    dist = sandbox.work / "dist"
    kept = [
        dist / "windows-gui-vc-proof/result.png",
        dist / "pdomain_ocr_simple_gui-0.5.7-py3-none-any.whl",
        dist / "pdomain_ocr_simple_gui-0.5.8.dev93.tar.gz",
    ]
    for path in kept:
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_text("keep", encoding="utf-8")
    _ = (dist / WHEEL_NAME).write_text("stale", encoding="utf-8")

    result = sandbox.release()

    assert result.returncode == 0, result.stderr
    assert [path.read_text(encoding="utf-8") for path in kept] == ["keep"] * 3
    assert (dist / WHEEL_NAME).read_text(encoding="utf-8") == "wheel"
    gh_args = sandbox.gh_log.read_text(encoding="utf-8").splitlines()
    assert not [arg for arg in gh_args if "0.5." in arg]


def test_rejected_push_leaves_no_tag_behind(sandbox: ReleaseSandbox) -> None:
    before = sandbox.remote_state()
    _write_executable(
        sandbox.origin / "hooks/update",
        '#!/bin/sh\ncase "$1" in refs/tags/*) exit 1 ;; esac\n',
    )

    result = sandbox.release()

    assert result.returncode != 0
    assert sandbox.remote_state() == before
    assert sandbox.git("tag") == "v0.5.7"
    assert not sandbox.gh_log.exists()


def test_failed_github_release_prints_the_command_to_finish(sandbox: ReleaseSandbox) -> None:
    result = sandbox.release(FAIL_GH="1")

    assert result.returncode != 0
    assert f"gh release create v0.6.0 dist/{WHEEL_NAME}" in result.stderr


def test_skip_push_builds_and_tags_locally_only(sandbox: ReleaseSandbox) -> None:
    before = sandbox.remote_state()

    result = sandbox.release(SKIP_PUSH="1")

    assert result.returncode == 0, result.stderr
    assert sandbox.remote_state() == before
    assert "v0.6.0" in sandbox.git("tag").splitlines()
    assert (sandbox.work / "dist" / APPIMAGE_NAME).is_file()
    assert not sandbox.gh_log.exists()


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
