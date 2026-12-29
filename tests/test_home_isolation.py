"""The suite cannot write to the real home, and notices when something does."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

from tests.home_isolation import REAL_HOME, app_files, changed_files, home_files

if TYPE_CHECKING:
    import pytest


def test_every_test_has_a_temporary_home() -> None:
    home = Path.home()

    assert home != REAL_HOME
    assert os.environ["USERPROFILE"] == str(home)
    for name in ("WIN_PD_OVERRIDE_LOCAL_APPDATA", "WIN_PD_OVERRIDE_APPDATA"):
        assert Path(os.environ[name]).is_relative_to(home)
    for name in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME", "XDG_BIN_HOME"):
        assert name not in os.environ
    for name in ("UV_INSTALL_DIR", "UV_UNMANAGED_INSTALL", "DOCTR_CACHE_DIR", "HF_HOME", "TORCH_HOME"):
        assert name not in os.environ
    assert not [name for name in os.environ if name.startswith("BASH_FUNC_")]


def test_the_guard_reports_only_changes_to_this_apps_files(tmp_path: Path) -> None:
    data = tmp_path / ".local" / "share"
    applications, suite = data / "applications", data / "pdomain-suite"
    applications.mkdir(parents=True)
    suite.mkdir()
    before = app_files([data])

    _ = (applications / "firefox.desktop").write_text("another program", encoding="utf-8")
    _ = (suite / "installed.toml").write_text("[apps.pdomain-ocr-labeler-spa]\nport = 1\n", encoding="utf-8")
    _ = (suite / "ui-prefs.json").write_text('{"apps": {"other": {}}}', encoding="utf-8")
    assert changed_files(before, app_files([data])) == []

    _ = (applications / "pdomain-ocr-simple-gui.desktop").write_text("ours", encoding="utf-8")
    (suite / "simple-gui" / "projects").mkdir(parents=True)
    _ = (suite / "simple-gui" / "projects" / "a.json").write_text("{}", encoding="utf-8")
    _ = (suite / "installed.toml").write_text("[apps.pdomain-ocr-simple-gui]\nport = 2\n", encoding="utf-8")
    _ = (suite / "ui-prefs.json").write_text(
        '{"apps": {"pdomain-ocr-simple-gui": {"jobs_location": "x"}}}', encoding="utf-8"
    )

    changed = [name for name in changed_files(before, app_files([data])) if not Path(name).is_dir()]
    assert [Path(name.partition("#")[0]).name for name in changed] == [
        "pdomain-ocr-simple-gui.desktop",
        "installed.toml",
        "a.json",
        "ui-prefs.json",
    ]


def test_the_guard_watches_every_place_the_app_writes_in_a_home(tmp_path: Path) -> None:
    written = [
        tmp_path / ".local" / "state" / "pdomain-ocr-simple-gui" / "desktop" / "instance.json",
        tmp_path / ".cache" / "pdomain-ocr-simple-gui" / "images" / "a.png",
        tmp_path / ".local" / "bin" / "pdomain-ocr-simple-gui-desktop",
        tmp_path / ".local" / "share" / "icons" / "hicolor" / "pdomain-ocr-simple-gui.png",
        tmp_path / "Desktop" / "pdomain-ocr-simple-gui.desktop",
        tmp_path / "Desktop" / "OCR Simple GUI.lnk",
    ]
    before = home_files(tmp_path, {})

    for path in [*written, tmp_path / ".local" / "bin" / "uv", tmp_path / "Desktop" / "notes.txt"]:
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_text("x", encoding="utf-8")

    changed = changed_files(before, home_files(tmp_path, {}))
    assert {name for name in changed if Path(name).is_file()} == {str(path) for path in written}


def test_the_guard_notices_a_file_made_and_removed_in_the_apps_own_folder(tmp_path: Path) -> None:
    folder = tmp_path / ".config" / "pdomain-ocr-simple-gui"
    folder.mkdir(parents=True)
    os.utime(folder, ns=(1_000_000_000, 1_000_000_000))
    before = home_files(tmp_path, {})

    (folder / "brief").touch()
    (folder / "brief").unlink()

    assert changed_files(before, home_files(tmp_path, {})) == [str(folder)]


def test_a_test_may_set_its_own_data_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))

    assert os.environ["XDG_DATA_HOME"] == str(tmp_path)
