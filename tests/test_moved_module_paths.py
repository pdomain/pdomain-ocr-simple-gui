"""Old module paths stay importable, patchable and runnable after the subpackage moves.

Installers, older installed copies and other pdomain repos still use the old
dotted names, so each one must resolve to the very same module object.
"""

from __future__ import annotations

import importlib
import subprocess
import sys

import pytest

MOVED = {
    "pdomain_ocr_simple_gui.job_service": "pdomain_ocr_simple_gui.jobs.job_service",
    "pdomain_ocr_simple_gui.job_creation": "pdomain_ocr_simple_gui.jobs.job_creation",
    "pdomain_ocr_simple_gui.job_status": "pdomain_ocr_simple_gui.jobs.job_status",
    "pdomain_ocr_simple_gui.pipeline": "pdomain_ocr_simple_gui.jobs.pipeline",
    "pdomain_ocr_simple_gui.layout_pass": "pdomain_ocr_simple_gui.jobs.layout_pass",
    "pdomain_ocr_simple_gui.page_words": "pdomain_ocr_simple_gui.jobs.page_words",
    "pdomain_ocr_simple_gui.viewer_images": "pdomain_ocr_simple_gui.jobs.viewer_images",
    "pdomain_ocr_simple_gui.lifecycle": "pdomain_ocr_simple_gui.desktop_shell.lifecycle",
    "pdomain_ocr_simple_gui.desktop_runtime": "pdomain_ocr_simple_gui.desktop_shell.desktop_runtime",
    "pdomain_ocr_simple_gui.desktop_update_worker": (
        "pdomain_ocr_simple_gui.desktop_shell.desktop_update_worker"
    ),
    "pdomain_ocr_simple_gui.instance": "pdomain_ocr_simple_gui.desktop_shell.instance",
    "pdomain_ocr_simple_gui.startup_page": "pdomain_ocr_simple_gui.desktop_shell.startup_page",
    "pdomain_ocr_simple_gui.ports": "pdomain_ocr_simple_gui.desktop_shell.ports",
    "pdomain_ocr_simple_gui.uninstall_support": "pdomain_ocr_simple_gui.uninstall.support",
}


@pytest.mark.parametrize(("old", "new"), sorted(MOVED.items()))
def test_old_path_is_the_moved_module(old: str, new: str) -> None:
    assert importlib.import_module(old) is importlib.import_module(new)


@pytest.mark.parametrize(("old", "new"), sorted(MOVED.items()))
def test_package_attribute_is_the_moved_module(old: str, new: str) -> None:
    parent, _, leaf = old.rpartition(".")
    _ = importlib.import_module(old)
    assert getattr(importlib.import_module(parent), leaf) is importlib.import_module(new)


@pytest.mark.parametrize(("old", "new"), sorted(MOVED.items()))
def test_moved_module_keeps_its_log_name(old: str, new: str) -> None:
    module = importlib.import_module(new)
    logger = getattr(module, "logger", None)
    if logger is not None:
        assert logger.name == old


def _run_module(name: str, *args: str) -> tuple[int, str, str]:
    result = subprocess.run(
        [sys.executable, "-m", name, *args],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return result.returncode, result.stdout, result.stderr


@pytest.mark.parametrize(
    ("old", "args"),
    [
        ("pdomain_ocr_simple_gui.desktop_update_worker", ("--help",)),
        ("pdomain_ocr_simple_gui.startup_page", ()),
        ("pdomain_ocr_simple_gui.uninstall_support", ("--help",)),
    ],
)
def test_old_path_runs_like_the_new_path_with_dash_m(old: str, args: tuple[str, ...]) -> None:
    new = MOVED[old]
    old_code, old_out, old_err = _run_module(old, *args)
    new_code, new_out, new_err = _run_module(new, *args)
    assert old_code == new_code
    assert old_out.replace(old, new) == new_out
    assert old_err.replace(old, new) == new_err
