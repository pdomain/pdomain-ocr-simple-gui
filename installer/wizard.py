"""AppImage installer wizard for pdomain-ocr-simple-gui.

Entry point: ``python -m installer.wizard [--cli] [--yes] [--dry-run]``

The native installer uses a tkinter window when DISPLAY is available.
``--yes`` runs the same installer directly without a window.
``--cli`` requests the interactive install engine. It also runs by default
without DISPLAY when confirmation is required.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import shutil
from pathlib import Path
from typing import cast

from installer.install_engine import (
    Step,
    _query_cuda_version,  # pyright: ignore[reportPrivateUsage]
    detect_nvidia,
    detect_pkg_manager,
    plan_steps,
    run,
)
from installer.unix import native

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _build_steps() -> list[Step]:
    """Probe the environment and return the plan for this machine."""
    has_uv = shutil.which("uv") is not None
    mgr = detect_pkg_manager()

    gpu = detect_nvidia()
    # A detected CUDA version turns on `--torch-backend auto`.
    # cuda_version is None when CUDA is not detectable (CPU fallback).
    cuda_version = _query_cuda_version() if gpu == "nvidia" else None
    return plan_steps(
        has_uv=has_uv,
        gpu=gpu,
        mgr=mgr,
        cuda_version=cuda_version,
    )


# ---------------------------------------------------------------------------
# CLI path
# ---------------------------------------------------------------------------


def _run_cli(*, assume_yes: bool, dry_run: bool) -> None:
    """Run the installer in headless / interactive CLI mode."""
    steps = _build_steps()
    if not steps:
        print("Nothing to install — all prerequisites already satisfied.")  # noqa: T201
        return
    run(steps, assume_yes=assume_yes, dry_run=dry_run)


# ---------------------------------------------------------------------------
# GUI path (tkinter wizard)
# ---------------------------------------------------------------------------


def _run_native(*, assume_yes: bool, dry_run: bool) -> None:
    """Install through the bundled script, with a window if confirmation is needed."""
    payload = Path(os.environ.get("PD_SIMPLE_GUI_INSTALL_ROOT", Path(__file__).resolve().parent.parent))
    if not assume_yes:
        native.linux_dialog(payload, removing=False, dry_run=dry_run)
    elif dry_run:
        print(" ".join(native.install_command(payload)))  # noqa: T201
    else:
        asyncio.run(native.install(payload, lambda line: print(line, end="", flush=True)))  # noqa: T201


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> None:
    """Parse args and dispatch to GUI or CLI installer."""
    parser = argparse.ArgumentParser(
        prog="pdomain-ocr-simple-gui-installer",
        description="Install pdomain-ocr-simple-gui and its prerequisites.",
    )
    _ = parser.add_argument("--cli", action="store_true", help="Force CLI (no GUI) mode")
    _ = parser.add_argument("--yes", action="store_true", help="Assume yes to all prompts (non-interactive)")
    _ = parser.add_argument("--dry-run", action="store_true", help="Print the plan but do not execute")
    args = parser.parse_args(argv)

    # argparse.Namespace attrs are typed as Any; cast to concrete types
    cli: bool = cast("bool", args.cli)
    yes: bool = cast("bool", args.yes)
    dry_run_flag: bool = cast("bool", args.dry_run)

    # Linux Tk requires X11, including XWayland, and reads DISPLAY.
    use_cli = cli or (not yes and not os.environ.get("DISPLAY"))

    if use_cli:
        _run_cli(assume_yes=yes, dry_run=dry_run_flag)
    else:
        _run_native(assume_yes=yes, dry_run=dry_run_flag)


if __name__ == "__main__":
    main()
