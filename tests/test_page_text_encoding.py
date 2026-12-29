"""Page text is written as UTF-8, and text saved by older versions still opens."""

from __future__ import annotations

import locale
import os
import subprocess
import sys
import textwrap
from typing import TYPE_CHECKING

from pdomain_ocr_simple_gui.storage import read_text_file

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

# Runs with an ASCII default encoding, as a stand-in for cp1252: both lack these letters.
_SCRIPT = """
import io, sys
from datetime import UTC, datetime
from pathlib import Path

from pdomain_ocr_simple_gui import storage
from pdomain_ocr_simple_gui.models import PageResult, ProjectSpec, ProjectStatus

assert io.TextIOWrapper(io.BytesIO()).encoding.lower() != "utf-8"
text = "Congre\\u017fs \\u03bb\\u03cc\\u03b3\\u03bf\\u03c2 caf\\u00e9"
spec = ProjectSpec(
    project_id="p", name="Book", source_path=sys.argv[1], output_dir=sys.argv[1], engine="doctr",
    language="en", created_at=datetime(2026, 1, 1, tzinfo=UTC), last_opened_at=datetime(2026, 1, 1, tzinfo=UTC),
)
page = PageResult(page_idx=0, page_name="p.png", state="succeeded")
status = ProjectStatus(project_id="p", state="succeeded", page_count=1, pages_done=1, pages=[page])
storage.write_project(spec, status)
storage.write_txt(spec, 0, text)
storage.write_page_artifacts(spec, 0, {"text": text}, text)
storage.write_combined_txt(spec, status)
storage.refresh_page_outputs(spec, 0)
storage.restore_page_outputs(spec, status)
project = storage.get_project_dir("p")
for path in (project / "pages" / "p.png.txt", project / "combined.txt", Path(sys.argv[1]) / "p.txt"):
    assert path.read_bytes() == text.encode("utf-8"), path
"""


def test_page_text_is_written_as_utf8_whatever_the_default_is(tmp_path: Path) -> None:
    env = {
        **os.environ,
        "LC_ALL": "C",
        "PYTHONUTF8": "0",
        "PYTHONCOERCECLOCALE": "0",
        "PD_OCR_SIMPLE_GUI_PROJECTS_ROOT": str(tmp_path / "projects"),
    }

    result = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(_SCRIPT), str(tmp_path / "out")],
        env=env,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )

    assert result.returncode == 0, result.stderr


def test_text_saved_in_the_system_encoding_still_opens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(locale, "getencoding", lambda: "cp1252")
    old, new = tmp_path / "old.txt", tmp_path / "new.txt"
    _ = old.write_bytes("café\r\nnaïve".encode("cp1252"))
    _ = new.write_bytes("Congre\u017fs λόγος".encode())

    assert read_text_file(old) == "café\nnaïve"
    assert read_text_file(new) == "Congre\u017fs λόγος"
