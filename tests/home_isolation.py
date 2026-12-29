"""Keep the test suite out of the real home folder, and check that it stayed out.

``tests/conftest.py`` calls :func:`isolate` before the app is imported, because
some modules read ``Path.home()`` at import. This module imports only the
standard library for the same reason.
"""

from __future__ import annotations

import atexit
import json
import os
import shutil
import tempfile
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

APP = "pdomain-ocr-simple-gui"
# Hands the original values to xdist workers, which inherit the isolated environment.
_ORIGINAL = "PD_TEST_ORIGINAL_ENVIRONMENT"
_MODEL_VARS = ("HF_HOME", "HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE", "DOCTR_CACHE_DIR", "TORCH_HOME")
# Each of these can point the code or an installer script at a real folder.
_CLEARED = (
    "XDG_DATA_HOME",
    "XDG_CONFIG_HOME",
    "XDG_CACHE_HOME",
    "XDG_STATE_HOME",
    "XDG_BIN_HOME",
    "UV_INSTALL_DIR",
    "UV_UNMANAGED_INSTALL",
    "UV_BIN_DIR",
    "UV_TOOL_DIR",
    "UV_TOOL_BIN_DIR",
    "APPDIR",
    "PD_SIMPLE_GUI_INSTALL_ROOT",
    "PD_OCR_NATIVE_OWNERSHIP_DIR",
    "PD_OCR_NATIVE_USER_APPLICATIONS",
    *_MODEL_VARS,
)


def _original_environment() -> dict[str, str]:
    saved = os.environ.get(_ORIGINAL)
    if saved is not None:
        return cast("dict[str, str]", json.loads(saved))
    names = ("HOME", "USERPROFILE", "UV_CACHE_DIR", "PLAYWRIGHT_BROWSERS_PATH", *_CLEARED)
    original = {name: os.environ[name] for name in names if name in os.environ}
    if "HOME" not in original:  # Windows
        original["HOME"] = str(Path.home())
    os.environ[_ORIGINAL] = json.dumps(original)
    return original


_REAL = _original_environment()
REAL_HOME = Path(_REAL["HOME"])
_REAL_CACHE = Path(_REAL.get("XDG_CACHE_HOME") or REAL_HOME / ".cache")


def real_model_cache_environment() -> dict[str, str]:
    """Return where the real OCR models are.

    Only the server processes of the browser and smoke tests get these. Without
    them each run would download the models again into its temporary home.
    """
    defaults = {
        "HF_HOME": _REAL_CACHE / "huggingface",
        "DOCTR_CACHE_DIR": REAL_HOME / ".cache" / "doctr",
        "TORCH_HOME": _REAL_CACHE / "torch",
    }
    found = {name: str(path) for name, path in defaults.items() if path.is_dir()}
    return found | {name: _REAL[name] for name in _MODEL_VARS if name in _REAL}


def _shared_tool_caches() -> dict[str, str]:
    """Return the two download caches that every test may use.

    The packaging tests run ``uv build``, which would otherwise fetch its build
    requirements from the package index on every run. The browser tests need
    the installed Playwright browsers. Neither folder holds user data.
    """
    caches = {
        "UV_CACHE_DIR": _REAL_CACHE / "uv",
        "PLAYWRIGHT_BROWSERS_PATH": _REAL_CACHE / "ms-playwright",
    }
    return {
        name: _REAL.get(name, str(path)) for name, path in caches.items() if name in _REAL or path.is_dir()
    }


def isolated_environment(home: Path) -> dict[str, str]:
    """Return the variables that point at *home*."""
    return {
        "HOME": str(home),
        "USERPROFILE": str(home),
        "LOCALAPPDATA": str(home / "AppData" / "Local"),
        "APPDATA": str(home / "AppData" / "Roaming"),
        # platformdirs asks Windows for these folders unless told otherwise.
        "WIN_PD_OVERRIDE_LOCAL_APPDATA": str(home / "AppData" / "Local"),
        "WIN_PD_OVERRIDE_APPDATA": str(home / "AppData" / "Roaming"),
        **_shared_tool_caches(),
    }


def cleared_variables() -> list[str]:
    """Name the variables to remove.

    An exported shell function replaces the fake commands that tests put on
    ``PATH``, and it can call a script in the real home.
    """
    shell = [name for name in os.environ if name == "BASH_ENV" or name.startswith("BASH_FUNC_")]
    return [*_CLEARED, *shell]


def isolate() -> None:
    """Move this process to a temporary home until it exits."""
    home = Path(tempfile.mkdtemp(prefix="pytest-home-"))
    _ = atexit.register(shutil.rmtree, home, ignore_errors=True)
    for name in cleared_variables():
        _ = os.environ.pop(name, None)
    os.environ.update(isolated_environment(home))


def _app_section(path: Path, parse: Callable[[str], object]) -> str | None:
    """Return this app's entry in a file that other programs also write."""
    try:
        document = parse(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except ValueError:
        return "unreadable"
    apps = cast("Mapping[str, object]", document).get("apps")
    entry = cast("Mapping[str, object]", apps).get(APP) if isinstance(apps, dict) else None
    return None if entry is None else repr(entry)


def app_files(data_homes: Sequence[Path], folders: Sequence[Path] = ()) -> dict[str, str]:
    """Record the state of the files that this app writes.

    A folder of the app's own is recorded too: its time changes when a file is
    made and removed again. Folders that other programs use are not.
    """
    paths: list[Path] = []
    records: dict[str, str] = {}
    trees = list(folders)
    for data in data_homes:
        paths.extend(data.glob(f"applications/*{APP}*.desktop"))
        paths.extend(data.glob(f"icons/**/*{APP}*"))
        suite = data / "pdomain-suite"
        trees.extend((suite / "simple-gui", data / APP))
        for name, parse in (("installed.toml", tomllib.loads), ("ui-prefs.json", json.loads)):
            entry = _app_section(suite / name, parse)
            if entry is not None:
                records[f"{suite / name}#{APP}"] = entry
    for tree in trees:
        if tree.is_dir():
            paths.extend((tree, *tree.rglob("*")))
    for path in paths:
        info = path.lstat()
        records[str(path)] = f"{info.st_size} {info.st_mtime_ns}"
    return records


def changed_files(before: Mapping[str, str], after: Mapping[str, str]) -> list[str]:
    """Return the names that were added, removed or changed."""
    return sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name))


def home_files(home: Path, variables: Mapping[str, str]) -> dict[str, str]:
    """Record the app's files in *home*, and where *variables* moved parts of it."""

    def places(name: str, default: Path) -> list[Path]:
        return sorted({default, Path(variables.get(name) or default)})

    data_homes = places("XDG_DATA_HOME", home / ".local" / "share")
    folders = [
        base / APP
        for name, default in (
            ("XDG_CONFIG_HOME", home / ".config"),
            ("XDG_STATE_HOME", home / ".local" / "state"),
            ("XDG_CACHE_HOME", home / ".cache"),
        )
        for base in places(name, default)
    ]
    records = app_files(data_homes, folders)
    # Shared folders: only this app's names.
    for folder, pattern in (
        *((path, f"*{APP}*") for path in places("XDG_BIN_HOME", home / ".local" / "bin")),
        (home / "Desktop", f"*{APP}*"),
        (home / "Desktop", "*OCR Simple GUI*"),
    ):
        for path in folder.glob(pattern):
            info = path.lstat()
            records[str(path)] = f"{info.st_size} {info.st_mtime_ns}"
    return records


def real_app_files() -> dict[str, str]:
    """Record the app's files in the real home."""
    return home_files(REAL_HOME, _REAL)
