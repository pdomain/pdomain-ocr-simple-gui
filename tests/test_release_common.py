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
# The AppImage name has no version, so each release keeps its own in a versioned folder.
STAGED = "dist/release-v0.6.0"


_RELEASE_CONTROL_ENV_KEYS = frozenset(
    {
        "BUMP",
        "DRY_RUN",
        "FORCE",
        "SKIP_PUSH",
        "VALIDATE_AGAINST_MASTER",
        "SETUPTOOLS_SCM_PRETEND_VERSION",
        "TEST_PREFLIGHT",
        "FAIL_APPIMAGE",
        "FAIL_BUILD",
        "BUILD_VERSION",
        "NO_SDIST",
        "COMMIT_DURING_BUILD",
        "DIRTY_BUILD",
        "FAIL_GH",
    }
)


def _sanitized_release_env(extra_bin: Path, overrides: dict[str, str]) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in _RELEASE_CONTROL_ENV_KEYS and not key.startswith("RELEASE_")
    }
    env["PATH"] = f"{extra_bin}{os.pathsep}{os.environ['PATH']}"
    env["BUMP"] = "minor"
    env.update(overrides)
    return env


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
RELEASE_PREFLIGHT="${TEST_PREFLIGHT:-true}"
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
[[ -n "${NO_SDIST:-}" ]] || printf 'sdist' > "dist/pdomain_ocr_simple_gui-$version.tar.gz"
[[ -z "${COMMIT_DURING_BUILD:-}" ]] || git commit -q --allow-empty -m "another agent"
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
            env=_sanitized_release_env(self.bin, env),
            capture_output=True,
            text=True,
            check=False,
        )

    def wrap_git(self, script: str) -> None:
        """Put a git wrapper first on PATH; ``$real`` runs the real git."""
        _write_executable(self.bin / "git", f'#!/usr/bin/env bash\nreal="{shutil.which("git")}"\n{script}\n')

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
        STAGED,
        "--wheel",
        f"dist/{WHEEL_NAME}",
    ]
    expected_digest = hashlib.sha256(b"fake-appimage-payload\n").hexdigest()
    sha_file = sandbox.work / STAGED / APPIMAGE_SHA256_NAME
    assert sha_file.read_text(encoding="utf-8").strip() == f"{expected_digest}  {APPIMAGE_NAME}"

    gh_args = sandbox.gh_log.read_text(encoding="utf-8").splitlines()
    assert gh_args[:3] == ["release", "create", "v0.6.0"]
    assert sorted(arg for arg in gh_args if arg.startswith("dist/")) == sorted(
        [
            f"dist/{WHEEL_NAME}",
            f"dist/{SDIST_NAME}",
            f"{STAGED}/{APPIMAGE_NAME}",
            f"{STAGED}/{APPIMAGE_SHA256_NAME}",
        ]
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
        {"NO_SDIST": "1"},
        {"COMMIT_DURING_BUILD": "1"},
        {"TEST_PREFLIGHT": "git commit -q --allow-empty -m 'another agent'"},
    ],
    ids=[
        "build",
        "appimage",
        "wrong-version",
        "build-changes-tracked-files",
        "no-source-archive",
        "commit-during-build",
        "commit-during-preflight",
    ],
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
        dist / "other_tool-0.6.0-py3-none-any.whl",
        dist / APPIMAGE_NAME,
        dist / "release-v0.5.9" / APPIMAGE_NAME,
    ]
    for path in kept:
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_text("keep", encoding="utf-8")
    _ = (dist / WHEEL_NAME).write_text("stale", encoding="utf-8")

    result = sandbox.release()

    assert result.returncode == 0, result.stderr
    assert [path.read_text(encoding="utf-8") for path in kept] == ["keep"] * len(kept)
    assert (dist / WHEEL_NAME).read_text(encoding="utf-8") == "wheel"
    gh_args = sandbox.gh_log.read_text(encoding="utf-8").splitlines()
    assert len([arg for arg in gh_args if arg.startswith("dist/")]) == 4
    assert not [arg for arg in gh_args if "0.5." in arg or "other_tool" in arg]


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


def test_push_that_lands_but_reports_failure_still_publishes(sandbox: ReleaseSandbox) -> None:
    sandbox.wrap_git('"$real" "$@" || exit; [[ "$1" != push ]] || exit 128')

    result = sandbox.release()

    assert result.returncode == 0, result.stderr
    assert "v0.6.0" in sandbox.remote_state()[0].splitlines()
    assert "v0.6.0" in sandbox.git("tag").splitlines()
    assert sandbox.gh_log.read_text(encoding="utf-8").startswith("release\ncreate\nv0.6.0\n")


def test_failed_push_with_unreachable_remote_keeps_the_tag(sandbox: ReleaseSandbox) -> None:
    sandbox.wrap_git('case "$1" in push | ls-remote) exit 128 ;; esac; exec "$real" "$@"')

    result = sandbox.release()

    assert result.returncode != 0
    assert "v0.6.0" in sandbox.git("tag").splitlines()
    assert "git ls-remote" in result.stderr
    assert not sandbox.gh_log.exists()


def test_tag_already_taken_on_the_remote_is_not_published(sandbox: ReleaseSandbox) -> None:
    sandbox.wrap_git(
        'if [[ "$1" = push ]]; then "$real" -C "$PWD" push -q origin HEAD~1:refs/tags/v0.6.0; exit 1; fi\n'
        'exec "$real" "$@"'
    )

    result = sandbox.release()

    assert result.returncode != 0
    assert "different v0.6.0" in result.stderr
    assert "v0.6.0" not in sandbox.git("tag").splitlines()
    assert not sandbox.gh_log.exists()


def test_interrupted_push_removes_the_local_tag(sandbox: ReleaseSandbox) -> None:
    before = sandbox.remote_state()
    sandbox.wrap_git('[[ "$1" != push ]] || { kill -INT "$PPID"; sleep 0.2; exit 130; }\nexec "$real" "$@"')

    result = sandbox.release()

    assert result.returncode != 0
    assert sandbox.remote_state() == before
    assert "v0.6.0" not in sandbox.git("tag").splitlines()


def test_force_refuses_a_commit_outside_the_release_branch(sandbox: ReleaseSandbox) -> None:
    before = sandbox.remote_state()
    sandbox.git("checkout", "-q", "-b", "feature")
    sandbox.git("commit", "--allow-empty", "-m", "feature work")

    result = sandbox.release(FORCE="1")

    assert result.returncode != 0
    assert "not on master" in result.stderr
    assert sandbox.remote_state() == before
    assert "v0.6.0" not in sandbox.git("tag").splitlines()


def test_force_releases_an_older_commit_on_the_release_branch(sandbox: ReleaseSandbox) -> None:
    sandbox.git("push", "origin", "master")
    sandbox.git("checkout", "-q", "--detach", "HEAD~1")

    result = sandbox.release(FORCE="1")

    assert result.returncode == 0, result.stderr
    assert sandbox.git("rev-parse", "v0.6.0^{commit}") == sandbox.git("rev-parse", "HEAD")
    assert sandbox.remote_state()[1] == sandbox.git("rev-parse", "master")


def test_failed_github_release_prints_the_command_to_finish(sandbox: ReleaseSandbox) -> None:
    result = sandbox.release(FAIL_GH="1")

    assert result.returncode != 0
    assert f"gh release create v0.6.0 dist/{WHEEL_NAME}" in result.stderr
    assert f"{STAGED}/{APPIMAGE_NAME}" in result.stderr
    assert "Do not run the release again" in result.stderr


def test_skip_push_builds_and_tags_locally_only(sandbox: ReleaseSandbox) -> None:
    before = sandbox.remote_state()

    result = sandbox.release(SKIP_PUSH="1")

    assert result.returncode == 0, result.stderr
    assert sandbox.remote_state() == before
    assert "v0.6.0" in sandbox.git("tag").splitlines()
    assert (sandbox.work / STAGED / APPIMAGE_NAME).is_file()
    assert not sandbox.gh_log.exists()


def test_release_ignores_inherited_release_control_env_vars(
    sandbox: ReleaseSandbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in (
        ("SKIP_PUSH", "1"),
        ("DRY_RUN", "1"),
        ("FORCE", "1"),
        ("BUMP", "major"),
        ("VALIDATE_AGAINST_MASTER", "1"),
        ("RELEASE_BRANCH", "not-master"),
        ("RELEASE_PREFLIGHT", "false"),
        ("SETUPTOOLS_SCM_PRETEND_VERSION", "9.9.9"),
    ):
        monkeypatch.setenv(name, value)

    result = sandbox.release()

    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    tags, remote_master = sandbox.remote_state()
    assert sorted(tags.splitlines()) == ["v0.5.7", "v0.6.0"]
    assert remote_master == sandbox.git("rev-parse", "v0.6.0^{commit}")
    assert sandbox.gh_log.read_text(encoding="utf-8").startswith("release\ncreate\nv0.6.0\n")


@pytest.fixture
def just_checkout(tmp_path: Path) -> Path:
    """A folder with the real justfile, stub build tools and files that must stay in dist/."""
    work = tmp_path / "checkout"
    for directory in ("installer", "scripts", "bin", "frontend", "dist/windows-gui-vc-proof"):
        (work / directory).mkdir(parents=True)
    _ = shutil.copy2(os.path.join(REPO_ROOT, "justfile"), work / "justfile")
    _write_executable(work / "scripts/clean-build-scratch", "#!/bin/sh\n")
    _write_executable(work / "bin/wait-for-cpu", "#!/bin/sh\n")
    _write_executable(
        work / "bin/uv",
        f"""#!/usr/bin/env bash
set -euo pipefail
[[ "$1 $2 $3" = "build --wheel --out-dir" ]]
echo wheel > "$4/{WHEEL_NAME}"
""",
    )
    _ = (work / "frontend/pnpm-workspace.yaml").write_text("", encoding="utf-8")
    _write_executable(work / "bin/pnpm", "#!/bin/sh\n")
    _write_executable(
        work / "installer/build_appimage.sh",
        f"""#!/usr/bin/env bash
set -euo pipefail
[[ "$1" = --out && "$3" = --wheel && -f "$4" ]]
echo appimage > "$2/{APPIMAGE_NAME}"
""",
    )
    for name in ("windows-gui-vc-proof/result.png", "other_tool-1.0.tar.gz"):
        _ = (work / "dist" / name).write_text("keep", encoding="utf-8")
    return work


def _just(checkout: Path, *args: str) -> None:
    environment = {key: value for key, value in os.environ.items() if key != "AI"}
    environment["PATH"] = f"{checkout / 'bin'}{os.pathsep}{environment['PATH']}"
    result = subprocess.run(
        ["just", *args], cwd=checkout, env=environment, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stdout + result.stderr


def _assert_proof_files_kept(checkout: Path) -> None:
    for name in ("windows-gui-vc-proof/result.png", "other_tool-1.0.tar.gz"):
        assert (checkout / "dist" / name).read_text(encoding="utf-8") == "keep"


def test_just_build_appimage_keeps_other_files_in_dist(just_checkout: Path) -> None:
    _just(just_checkout, "build-appimage")

    dist = just_checkout / "dist"
    digest = hashlib.sha256((dist / APPIMAGE_NAME).read_bytes()).hexdigest()
    assert (dist / APPIMAGE_SHA256_NAME).read_text(encoding="utf-8").strip() == f"{digest}  {APPIMAGE_NAME}"
    _assert_proof_files_kept(just_checkout)


def test_just_clean_removes_only_built_files_from_dist(just_checkout: Path) -> None:
    dist = just_checkout / "dist"
    built = [dist / name for name in (WHEEL_NAME, SDIST_NAME, APPIMAGE_NAME, APPIMAGE_SHA256_NAME)]
    built += [dist / "OCR-Simple-GUI-Installer.AppImage", dist / "release-v0.6.0" / APPIMAGE_NAME]
    for path in built:
        path.parent.mkdir(exist_ok=True)
        _ = path.write_text("built", encoding="utf-8")

    _just(just_checkout, "clean")

    assert [path for path in built if path.exists()] == []
    _assert_proof_files_kept(just_checkout)
