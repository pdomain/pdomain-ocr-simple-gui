"""Native user installation controls for Linux and macOS."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import webbrowser
from pathlib import Path
from typing import TYPE_CHECKING

# The Mac payload copies this file alone and runs it with the installed app's
# Python. That interpreter cannot import the installer package.
GPU_SETUP_GUIDE_URL = (
    "https://github.com/pdomain/pdomain-ocr-simple-gui/blob/master/docs/usage/nvidia-gpu-setup.md"
)

if TYPE_CHECKING:
    from collections.abc import Callable

APP = "pdomain-ocr-simple-gui"
NO_COMPONENTS: frozenset[str] = frozenset()

JSONScalar = str | int | float | bool | None
JSONValue = JSONScalar | list["JSONValue"] | dict[str, "JSONValue"]


def decode_object(text: str) -> dict[str, JSONValue]:
    """Decode native helper output through a typed JSON boundary."""
    decoder: Callable[..., JSONValue] = json.loads
    value = decoder(text)
    if not isinstance(value, dict):
        raise TypeError("Expected a JSON object")
    return value


def open_gpu_setup_guide() -> None:
    """Open the NVIDIA driver steps in the default browser."""
    _ = webbrowser.open(GPU_SETUP_GUIDE_URL)


def install_command(payload: Path) -> list[str]:
    """Use the release installer for both bundled and published wheels."""
    return ["/bin/sh", str(payload / "install.sh"), "--no-appimage", "-y"]


def desktop_quote(value: str) -> str:
    """Quote one desktop Exec field argument."""
    return (
        '"'
        + value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("`", "\\`")
        .replace("$", "\\$")
        .replace("%", "%%")
        + '"'
    )


def application_bundle(target: Path, command: list[str]) -> Path:
    """Create an application bundle with an executable launch script."""
    contents = target / "Contents"
    executable = contents / "MacOS" / "launch"
    executable.parent.mkdir(parents=True, exist_ok=True)
    # Launch Services starts a script-only app under Rosetta. A translated
    # shell cannot exec the arm64 interpreter, so switch before the launch.
    script = """#!/bin/sh
set -eu
if [ "$(uname -s)" = "Darwin" ]; then
    _translated=$(/usr/sbin/sysctl -n sysctl.proc_translated 2>/dev/null || true)
    if [ "$_translated" = "1" ]; then
        if [ "${PD_OCR_NATIVE_ARM64:-}" = "1" ]; then
            echo "Could not switch this Apple Silicon Mac out of Rosetta." >&2
            exit 1
        fi
        PD_OCR_NATIVE_ARM64=1
        export PD_OCR_NATIVE_ARM64
        exec /usr/bin/arch -arm64 /bin/sh "$0" "$@"
    fi
    export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin${HOME:+:$HOME/.cargo/bin}"
fi
exec """
    _ = executable.write_text(script + shlex.join(command) + "\n")
    executable.chmod(0o755)
    with (contents / "Info.plist").open("wb") as stream:
        plistlib.dump(
            {
                "CFBundleName": target.stem,
                "CFBundleExecutable": "launch",
                "CFBundlePackageType": "APPL",
                "LSUIElement": True,
            },
            stream,
        )
    return target


def retained_base_python() -> str:
    """Keep removal launchers independent of the removable tool environment."""
    base: object = getattr(sys, "_base_executable", None)
    if not isinstance(base, str):
        raise TypeError("Python does not report a retained base interpreter")
    interpreter = Path(base).resolve()
    if not interpreter.is_file() or not os.access(interpreter, os.X_OK):
        raise FileNotFoundError(f"Retained base Python is not executable: {interpreter}")
    if sys.prefix != sys.base_prefix and interpreter.is_relative_to(Path(sys.prefix).resolve()):
        raise ValueError("Uninstall launcher requires Python outside the removable tool environment")
    return str(interpreter)


def install_entries(
    home: Path, command: Path, wrapper: Path, report: Callable[[str], None] | None = None
) -> list[Path]:
    """Publish desktop controls only after verifying their launch target."""
    if not command.is_file() or not os.access(command, os.X_OK):
        raise FileNotFoundError(f"Installed desktop launcher is missing or not executable: {command}")
    removal_python = retained_base_python()
    if sys.platform == "darwin":
        applications = home / "Applications"
        return [
            application_bundle(applications / "OCR Simple GUI.app", [str(command)]),
            application_bundle(
                applications / "Uninstall OCR Simple GUI.app", [removal_python, str(wrapper), "--uninstall"]
            ),
        ]
    directory = Path(os.environ.get("XDG_DATA_HOME", str(home / ".local/share"))) / "applications"
    directory.mkdir(parents=True, exist_ok=True)
    legacy = directory / ("pdomain-" + APP + ".desktop")
    verified_legacy = False
    if legacy.is_file():
        console = command.parent / APP
        expected = [
            "[Desktop Entry]",
            "Version=1.0",
            "Type=Application",
            "Name=Simple OCR",
            "Exec=" + shlex.quote(str(console.resolve())),
            "Icon=" + APP,
            "Terminal=false",
            "Categories=Utility;",
            "",
        ]
        verified_legacy = console.is_file() and legacy.read_text() == "\n".join(expected)
        if not verified_legacy and report is not None:
            report(f"Kept an unrecognized existing shortcut: {legacy}\n")
    entries: list[Path] = []
    for name, filename, argv in [
        ("OCR Simple GUI", APP, [str(command)]),
        ("Uninstall OCR Simple GUI", APP + "-uninstall", [removal_python, str(wrapper), "--uninstall"]),
    ]:
        entry = directory / (filename + ".desktop")
        _ = entry.write_text(
            "[Desktop Entry]\nType=Application\nName="
            + name
            + "\nExec="
            + " ".join(desktop_quote(arg) for arg in argv)
            + "\nTerminal=false\nCategories=Office;\n"
        )
        entry.chmod(0o755)
        entries.append(entry)
    if verified_legacy:
        legacy.unlink()
        entries.append(legacy)
    return entries


class NativeCommandError(RuntimeError):
    """Retain native exit details for cancellation handling."""

    def __init__(self, status: int, output: str) -> None:
        self.status: int = status
        self.output: str = output
        super().__init__(f"Operation failed (exit {status}).\n" + output[-6000:])


async def execute(command: list[str], output: Callable[[str], None] | None) -> str:
    """Capture child output while leaving the native event loop responsive."""
    process = await asyncio.create_subprocess_exec(
        *command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE if output is None else asyncio.subprocess.STDOUT,
    )
    if output is None:
        stdout, stderr = await process.communicate()
        if process.returncode:
            raise NativeCommandError(process.returncode, (stdout + stderr).decode(errors="replace"))
        return stdout.decode(errors="replace")
    if process.stdout is None:
        raise RuntimeError("Could not capture installer output")
    chunks: list[str] = []
    async for line in process.stdout:
        text = line.decode(errors="replace")
        chunks.append(text)
        output(text)
    status = await process.wait()
    if status:
        raise NativeCommandError(status, "".join(chunks))
    return "".join(chunks)


def uv_executable() -> str:
    """Locate uv even when Finder supplies a minimal PATH."""
    candidate = shutil.which("uv")
    if candidate:
        return candidate
    destination = next(
        (
            os.environ[key]
            for key in ("UV_UNMANAGED_INSTALL", "UV_INSTALL_DIR", "XDG_BIN_HOME")
            if os.environ.get(key)
        ),
        None,
    )
    if destination is None:
        data_home = os.environ.get("XDG_DATA_HOME")
        destination = str(Path(data_home) / "../bin") if data_home else str(Path.home() / ".local/bin")
    local = Path(destination) / "uv"
    if local.is_file() and os.access(local, os.X_OK):
        return str(local)
    raise FileNotFoundError("uv was not found. Retry the installer to repair the installation.")


def installation_manifest() -> Path:
    """Return the desktop installer's user-local receipt."""
    data_home = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share")))
    return data_home / APP / "installation-manifest.json"


async def dependency_status() -> dict[str, str]:
    """Probe installed components without downloading Python."""
    try:
        uv = uv_executable()
    except FileNotFoundError:
        return {"uv": "required", "python": "managed-by-uv"}
    request = os.environ.get("PD_SIMPLE_GUI_INSTALL_PYTHON", "3.13")
    try:
        result = await execute(
            [uv, "python", "find", "--no-project", "--system", "--no-python-downloads", "--", request],
            None,
        )
        python = "installed" if Path(result.strip()).is_file() else "required"
    except (OSError, NativeCommandError):
        python = "required"
    return {"uv": "installed", "python": python}


def _installation_components(manifest: dict[str, JSONValue]) -> dict[str, JSONValue]:
    records = manifest.get("components")
    return records if isinstance(records, dict) else {}


def removal_components() -> dict[str, str]:
    """Show optional cleanup and distinguish dependencies with a verified receipt."""
    try:
        manifest = decode_object(installation_manifest().read_text())
    except (OSError, ValueError, TypeError):
        return {}
    records = _installation_components(manifest)
    options = {
        "data": "Projects, uploads, and app settings",
        "models": "OCR model downloads",
        "uv_prune": "Unused packages in the shared uv cache",
        "uv_cache": "Shared uv cache (may be used by other projects)",
    }
    for key, label in (("uv", "uv"), ("python", "Python managed by uv")):
        path = _record_path(records, key)
        entry = records.get(key)
        if path is not None and path.is_relative_to(Path.home().resolve()) and isinstance(entry, dict):
            if entry.get("installed_by_app") is True:
                options[key] = f"{label} (installed by OCR Simple GUI)"
            else:
                options[key] = f"{label} (already installed before OCR Simple GUI, may be shared)"
    tool_dir = manifest.get("uv_tool_dir")
    if isinstance(tool_dir, str) and _is_last_suite_app(Path(tool_dir)):
        options["suite"] = "Shared pdomain suite registration (no other suite apps detected)"
    return options


def _is_last_suite_app(tool_dir: Path) -> bool:
    python = tool_dir / APP / "bin/python"
    if not tool_dir.is_absolute() or not python.is_file():
        return False
    try:
        result = subprocess.run(  # noqa: S603 - fixed helper module in the recorded tool interpreter
            [
                str(python),
                "-I",
                "-m",
                "pdomain_ocr_simple_gui.uninstall_support",
                "--suite-status",
                "--tool-dir",
                str(tool_dir),
                "--json",
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        )
        return decode_object(result.stdout).get("last_app") is True
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return False


def _managed_pythons(snapshot: str) -> dict[str, str]:
    decoder: Callable[..., JSONValue] = json.loads
    payload = decoder(snapshot)
    if not isinstance(payload, list):
        raise TypeError("Expected a list of installed Python versions")
    result: dict[str, str] = {}
    for entry in payload:
        if isinstance(entry, dict):
            key, path = entry.get("key"), entry.get("path")
            if isinstance(key, str) and isinstance(path, str) and path:
                result[key] = str(Path(path).expanduser().resolve())
    return result


async def _python_inventory(uv: str) -> dict[str, str]:
    return _managed_pythons(
        await execute(
            [uv, "python", "list", "--only-installed", "--managed-python", "--output-format", "json"], None
        )
    )


def _owned_before(previous: dict[str, JSONValue], name: str, record: dict[str, JSONValue]) -> bool:
    old = previous.get(name)
    return isinstance(old, dict) and old == {**record, "installed_by_app": True}


def _file_identity(path: Path) -> str:
    entry = path.stat()
    return f"{entry.st_dev}:{entry.st_ino}:{entry.st_mtime_ns}:{entry.st_size}"


async def _record_components(
    uv: str, tool_dir: Path, previous: dict[str, JSONValue], ownership: Path | None
) -> dict[str, JSONValue]:
    uv_path = Path(os.path.abspath(uv))
    uv_record: dict[str, JSONValue] = {"path": str(uv_path), "identity": _file_identity(uv_path)}
    created = ownership / "uv-created" if ownership else None
    created_uv = (
        created is not None
        and created.is_file()
        and Path(os.path.abspath(created.read_text().strip())) == uv_path
    )
    uv_record["installed_by_app"] = created_uv or _owned_before(previous, "uv", uv_record)
    result: dict[str, JSONValue] = {"uv": uv_record}
    uvx = uv_path.with_name("uvx")
    if uvx.is_file():
        uvx_record: dict[str, JSONValue] = {"path": str(uvx), "identity": _file_identity(uvx)}
        source = ownership / "uvx-created" if ownership else None
        added_uvx = (
            source is not None
            and source.is_file()
            and Path(os.path.abspath(source.read_text().strip())) == uvx
        )
        uvx_record["installed_by_app"] = added_uvx or _owned_before(previous, "uvx", uvx_record)
        result["uvx"] = uvx_record
    try:
        python = tool_dir / APP / "bin/python"
        base = Path(
            (
                await execute([str(python), "-I", "-c", "import sys; print(sys._base_executable)"], None)
            ).strip()
        ).resolve()
        installed = await _python_inventory(uv)
        key = next((key for key, path in installed.items() if str(base) == path), "")
        if key:
            root = Path((await execute([uv, "python", "dir"], None)).strip()).resolve()
            record: dict[str, JSONValue] = {
                "path": str(base),
                "key": key,
                "root": str(root),
                "identity": _file_identity(base),
            }
            before = ownership / "python-before.json" if ownership else None
            added = (
                before is not None and before.is_file() and key not in _managed_pythons(before.read_text())
            )
            record["installed_by_app"] = (added and base.is_relative_to(root)) or _owned_before(
                previous, "python", record
            )
            result["python"] = record
    except (OSError, ValueError, TypeError, RuntimeError):
        # Ownership is optional. A failed probe can only cause us to retain Python.
        pass
    return result


async def install(payload: Path, output: Callable[[str], None]) -> None:
    """Install the tool and record the exact desktop integration paths."""
    wheels = list(payload.glob("*.whl"))
    if len(wheels) == 1:
        os.environ["PD_SIMPLE_GUI_INSTALL_WHEEL"] = str(wheels[0].resolve())
    with tempfile.TemporaryDirectory(prefix="pdomain-install-") as directory:
        _ = await execute(
            ["env", f"PD_OCR_NATIVE_OWNERSHIP_DIR={directory}", *install_command(payload)], output
        )
        await integrate(output, ownership=Path(directory))


async def integrate(output: Callable[[str], None], *, ownership: Path | None = None) -> None:
    """Add desktop controls to the installed tool."""
    uv = uv_executable()
    bin_dir = Path((await execute([uv, "tool", "dir", "--bin"], None)).strip())
    tool_dir = Path((await execute([uv, "tool", "dir"], None)).strip())
    command = bin_dir / "pdomain-ocr-simple-gui-desktop"
    if not command.is_file() or not os.access(command, os.X_OK):
        raise FileNotFoundError(f"The installed wheel has no desktop launcher: {command}")
    manifest_path = installation_manifest()
    previous = decode_object(manifest_path.read_text()) if manifest_path.is_file() else {}
    receipt = os.environ.get("PD_OCR_NATIVE_OWNERSHIP_DIR")
    if ownership is None and receipt:
        ownership = Path(receipt)
    components = await _record_components(uv, tool_dir, _installation_components(previous), ownership)
    owned = manifest_path.parent / "native"
    owned.mkdir(parents=True, exist_ok=True)
    wrapper = owned / "native.py"
    _ = shutil.copyfile(__file__, wrapper)
    entries = install_entries(Path.home(), command, wrapper, output)
    manifest: dict[str, JSONValue] = {
        "schema_version": 1,
        "uv_tool_dir": str(tool_dir),
        "uv_tool_bin_dir": str(bin_dir),
        "owned_paths": [str(path) for path in [wrapper, *entries]],
        "desktop_entries": [str(path) for path in entries],
        "wrapper_paths": [str(wrapper)],
        "components": components,
    }
    save_removal_state(manifest_path, manifest)
    output("Installation complete. Open OCR Simple GUI from your applications menu.\n")


def save_removal_state(path: Path, state: dict[str, JSONValue]) -> None:
    """Publish durable recovery state without truncating its previous record."""
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    staged = Path(temporary)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            _ = stream.write(json.dumps(state))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def _entry_present(path: Path) -> bool:
    try:
        _ = path.lstat()
    except FileNotFoundError:
        return False
    return True


def _other_uv_tools(root: Path) -> bool:
    """Treat unknown tool entries as belonging to another installation."""
    return (
        any(
            child.name not in {APP, ".gitignore", ".lock", ".nobackup", "CACHEDIR.TAG"}
            for child in root.iterdir()
        )
        if root.is_dir()
        else False
    )


def _record_path(records: dict[str, JSONValue], component: str) -> Path | None:
    entry = records.get(component)
    if not isinstance(entry, dict) or not isinstance(entry.get("installed_by_app"), bool):
        return None
    value = entry.get("path")
    if not isinstance(value, str):
        return None
    path = Path(value)
    try:
        if path.is_absolute() and path.resolve() == path and _file_identity(path) == entry.get("identity"):
            return path
    except OSError:
        pass
    return None


async def _remove_dependencies(
    manifest: dict[str, JSONValue], tool_dir: Path, components: frozenset[str], output: Callable[[str], None]
) -> None:
    if not components & {"uv", "python", "uv_cache", "uv_prune"}:
        return
    if _other_uv_tools(tool_dir):
        output("Kept uv, Python, and the uv cache because another tool is installed.\n")
        return
    try:
        uv = uv_executable()
    except FileNotFoundError:
        output("Kept shared dependencies because uv is unavailable.\n")
        return
    records = _installation_components(manifest)
    if "python" in components:
        python_entry = records.get("python")
        python = _record_path(records, "python")
        if (
            python is not None
            and python.is_relative_to(Path.home().resolve())
            and isinstance(python_entry, dict)
        ):
            key, root = python_entry.get("key"), python_entry.get("root")
            actual = await _python_inventory(uv)
            actual_root = Path((await execute([uv, "python", "dir"], None)).strip()).resolve()
            if (
                isinstance(key, str)
                and re.fullmatch(r"cpython-\d+\.\d+\.\d+[a-z0-9_.-]*", key)
                and isinstance(root, str)
                and Path(root).is_absolute()
                and Path(root) == actual_root
                and python.is_relative_to(Path(root))
                and actual.get(key) == str(python)
            ):
                _ = await execute([uv, "python", "uninstall", "--install-dir", root, "--", key], output)
            else:
                output("Kept Python because the installed runtime differs from the installer receipt.\n")
        else:
            output("Kept Python because this installer could not verify ownership.\n")
    # Run cache cleanup after Python removal, which itself creates cache entries.
    if components & {"uv_cache", "uv_prune"}:
        cache = Path((await execute([uv, "cache", "dir"], None)).strip())
        home = Path.home().resolve()
        xdg_cache = Path(os.environ.get("XDG_CACHE_HOME", str(home / ".cache"))).resolve()
        if cache.resolve() == cache and cache in {xdg_cache / "uv", home / "Library/Caches/uv"}:
            action = "clean" if "uv_cache" in components else "prune"
            _ = await execute([uv, "cache", action, "--cache-dir", str(cache)], output)
        else:
            output("Kept the custom uv cache directory.\n")
    if "uv" in components:
        executable = _record_path(records, "uv")
        if (
            executable is not None
            and executable == Path(os.path.abspath(uv))
            and executable.is_relative_to(Path.home().resolve())
        ):
            uvx = _record_path(records, "uvx")
            uvx_entry = records.get("uvx")
            if (
                uvx is not None
                and uvx == executable.with_name("uvx")
                and isinstance(uvx_entry, dict)
                and uvx_entry.get("installed_by_app") is True
            ):
                uvx.unlink()
            executable.unlink()
            (installation_manifest().parent / "uv-installed-by-installer").unlink(missing_ok=True)
            output("Removed the selected uv installation.\n")
        else:
            output("Kept uv because this installer could not verify ownership.\n")


def _prepared_paths(prepared: dict[str, JSONValue], key: str) -> list[Path]:
    paths = prepared.get(key, [])
    if not isinstance(paths, list) or not all(isinstance(path, str) for path in paths):
        raise TypeError("Removal preparation returned invalid cleanup locations")
    return [Path(value) for value in paths if isinstance(value, str)]


def _remove_prepared_paths(
    paths: list[Path], output: Callable[[str], None], *, retained: tuple[Path, ...] = ()
) -> None:
    home = Path.home().resolve()
    for path in paths:
        if not path.is_absolute() or path.resolve() != path or home.is_relative_to(path):
            output(f"Kept an unsafe or linked cleanup location: {path}\n")
        elif any(path.is_relative_to(item) for item in retained):
            output(f"Kept {path}\n")
        elif path.is_dir() and any(item.is_relative_to(path) for item in retained):
            for child in path.iterdir():
                if child.is_dir():
                    _remove_prepared_paths([child], output, retained=retained)
                elif child not in retained and not child.is_symlink():
                    child.unlink()
        elif path.is_dir():
            shutil.rmtree(path)
            output(f"Removed {path}\n")


async def uninstall(output: Callable[[str], None], *, components: frozenset[str] = NO_COMPONENTS) -> None:
    """Stage removal before deleting the tool interpreter."""
    manifest_path = installation_manifest()
    manifest = decode_object(manifest_path.read_text())
    tool_dir = manifest.get("uv_tool_dir")
    bin_dir = manifest.get("uv_tool_bin_dir")
    if not isinstance(tool_dir, str) or not isinstance(bin_dir, str):
        raise TypeError("Installation manifest has no tool paths")
    os.environ["UV_TOOL_DIR"] = tool_dir
    os.environ["UV_TOOL_BIN_DIR"] = bin_dir
    environment = Path(tool_dir) / APP
    python = environment / "bin/python"
    state_path = manifest_path.parent / "native/removal-state.json"
    if state_path.is_file():
        prepared = decode_object(state_path.read_text())
    else:
        prepared = decode_object(
            await execute(
                [
                    str(python),
                    "-m",
                    "pdomain_ocr_simple_gui.uninstall_support",
                    "--prepare",
                    "--tool-dir",
                    tool_dir,
                    "--json",
                ],
                None,
            )
        )
        save_removal_state(state_path, prepared)
    if prepared.get("prepared") is not True:
        raise ValueError("Removal could not be prepared")
    arguments = [prepared.get(key) for key in ("base_python", "finalize_script", "plan_path")]
    if not all(isinstance(value, str) and Path(value).is_absolute() for value in arguments):
        raise ValueError("Removal preparation returned invalid helper paths")
    base, helper, plan = (str(value) for value in arguments)
    if prepared.get("tool_removed") is not True or _entry_present(environment):
        if _entry_present(environment):
            _ = await execute([uv_executable(), "tool", "uninstall", APP], output)
        if _entry_present(environment):
            raise RuntimeError(
                "The tool environment remains after uv removal. Installation controls were kept for Retry."
            )
        prepared["tool_removed"] = True
        save_removal_state(state_path, prepared)
    if prepared.get("finalizer_completed") is not True:
        finalize = [base, helper, "--execute-plan", plan, "--json"]
        suite = prepared.get("suite_cleanup")
        clean_suite = (
            "suite" in components and isinstance(suite, dict) and suite.get("safe_to_execute") is True
        )
        if not clean_suite:
            finalize.append("--keep-suite")
        _ = await execute(finalize, None)
        prepared["finalizer_completed"] = True
        save_removal_state(state_path, prepared)
    models = _prepared_paths(prepared, "model_paths") if components & {"data", "models"} else []
    if "models" in components:
        app_paths = _prepared_paths(prepared, "retained_paths")
        for model in models:
            if manifest_path.is_relative_to(model) or any(item.is_relative_to(model) for item in app_paths):
                output(f"Kept {model} because it also contains app data.\n")
            else:
                _remove_prepared_paths([model], output)
    if "data" in components:
        retained = (state_path.parent, manifest_path, *(() if "models" in components else models))
        _remove_prepared_paths(_prepared_paths(prepared, "data_paths"), output, retained=retained)
    await _remove_dependencies(manifest, Path(tool_dir), components, output)
    owned_paths = manifest.get("owned_paths", [])
    if not isinstance(owned_paths, list):
        raise TypeError("Invalid owned paths")
    for value in owned_paths:
        if isinstance(value, str):
            target = Path(value)
            if target in {
                Path.home() / "Applications/OCR Simple GUI.app",
                Path.home() / "Applications/Uninstall OCR Simple GUI.app",
            }:
                shutil.rmtree(target, ignore_errors=False) if target.exists() else None
            elif target == manifest_path.parent / "native/native.py" or (
                target.parent
                == Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share"))) / "applications"
                and target.name
                in {APP + ".desktop", APP + "-uninstall.desktop", "pdomain-" + APP + ".desktop"}
            ):
                target.unlink(missing_ok=True)
    state_path.unlink(missing_ok=True)
    manifest_path.unlink(missing_ok=True)
    if "data" in components:
        for directory in (state_path.parent, manifest_path.parent):
            if not any(directory.iterdir()):
                directory.rmdir()
    output(
        "OCR Simple GUI was removed.\n"
        if components
        else "OCR Simple GUI was removed. Your data and shared tools were retained.\n"
    )


def linux_dialog(payload: Path, *, removing: bool, dry_run: bool) -> None:
    """Show confirmation, live progress, errors and retry in a native window."""
    import queue
    import tkinter as tk
    from tkinter import messagebox, ttk

    root = tk.Tk()
    root.title("Uninstall OCR Simple GUI" if removing else "Install OCR Simple GUI")
    root.minsize(480, 280)
    frame = ttk.Frame(root, padding=20)
    frame.pack(fill="both", expand=True)
    ttk.Label(
        frame,
        text="Remove OCR Simple GUI and its shortcuts. Select any additional items to remove."
        if removing
        else "Install OCR Simple GUI and its required Python packages for your user account?",
        wraplength=600,
    ).pack()
    choices: dict[str, tk.BooleanVar] = {}
    removal_controls: list[ttk.Checkbutton] = []
    if removing:
        for key, label in removal_components().items():
            choice = tk.BooleanVar(value=False)
            choices[key] = choice
            control = ttk.Checkbutton(frame, text=label, variable=choice)
            control.pack(anchor="w")
            removal_controls.append(control)
    else:
        status = asyncio.run(dependency_status())
        for key, label in (("uv", "uv package installer"), ("python", "Python for OCR Simple GUI")):
            state = status.get(key, "required")
            detail = {
                "installed": "Already installed",
                "required": "Required",
                "managed-by-uv": "uv will install Python if needed",
            }.get(state, "Required")
            indicator = tk.BooleanVar(value=state != "installed")
            choices[key] = indicator
            _ = ttk.Checkbutton(frame, text=f"{label} ({detail})", variable=indicator, state="disabled").pack(
                anchor="w"
            )
    if not removing:
        ttk.Label(
            frame,
            text=(
                "This installer does not install an NVIDIA driver. OCR works on the CPU until "
                "you install driver 525 or newer and run the installer again."
            ),
            wraplength=600,
        ).pack(pady=(8, 0))
    buttons = ttk.Frame(frame)
    buttons.pack(side="bottom", fill="x")
    action = ttk.Button(buttons, text="Uninstall" if removing else "Install")
    action.pack(side="left")
    if not removing:
        ttk.Button(buttons, text="GPU setup guide", command=open_gpu_setup_guide).pack(
            side="left", padx=(8, 0)
        )
    close = ttk.Button(buttons, text="Cancel", command=root.destroy)
    close.pack(side="right")
    text = tk.Text(frame, width=85, height=20, state="disabled")
    text.pack(fill="both", expand=True, pady=10)
    events: queue.Queue[tuple[str, str]] = queue.Queue()

    def work(components: frozenset[str]) -> None:
        try:
            if dry_run:
                events.put(
                    ("output", "Preview: " + " ".join(install_command(payload)) + "\nNo changes made.\n")
                )
            else:
                asyncio.run(
                    uninstall(lambda line: events.put(("output", line)), components=components)
                    if removing
                    else install(payload, lambda line: events.put(("output", line)))
                )
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            events.put(("error", str(exc)))
        else:
            events.put(("done", "Preview complete." if dry_run else "Complete."))

    def start() -> None:
        selected = frozenset(key for key, choice in choices.items() if removing and choice.get())
        warning = _shared_removal_warning(selected)
        if (
            warning
            and not dry_run
            and not messagebox.askyesno(
                "Confirm shared component removal", warning, default=messagebox.NO, parent=root
            )
        ):
            return
        _ = action.configure(state="disabled")
        _ = close.configure(state="disabled")
        for control in removal_controls:
            _ = control.configure(state="disabled")
        root.protocol("WM_DELETE_WINDOW", lambda: None)
        threading.Thread(target=work, args=(selected,), daemon=True).start()

    def poll() -> None:
        while not events.empty():
            kind, message = events.get_nowait()
            _ = text.configure(state="normal")
            text.insert("end", message + ("\n" if kind != "output" else ""))
            text.see("end")
            _ = text.configure(state="disabled")
            if kind in {"done", "error"}:
                _ = close.configure(text="Close", state="normal")
                root.protocol("WM_DELETE_WINDOW", root.destroy)
                if kind == "error":
                    _ = action.configure(text="Retry", state="normal")
                    for control in removal_controls:
                        _ = control.configure(state="normal")
        _ = root.after(100, poll)

    _ = action.configure(command=start)
    poll()
    root.mainloop()


def _shared_removal_warning(selected: frozenset[str]) -> str:
    names = {"uv": "uv", "python": "uv-managed Python", "uv_cache": "uv package cache"}
    shared = [name for key, name in names.items() if key in selected]
    if not shared:
        return ""
    return "Remove " + ", ".join(shared) + "? These components can also be used by other projects."


async def _mac_removal_selection(selected: frozenset[str]) -> frozenset[str]:
    options = removal_components()
    if not options:
        return selected
    labels = {label: key for key, label in options.items()}
    items = ", ".join(json.dumps(label, ensure_ascii=False) for label in labels)
    defaults = ", ".join(
        json.dumps(label, ensure_ascii=False) for label, key in labels.items() if key in selected
    )
    response = await execute(
        [
            "/usr/bin/osascript",
            "-e",
            f'set choices to choose from list {{{items}}} with title "Uninstall OCR Simple GUI" '
            + 'with prompt "Select additional items to remove." '
            + f"default items {{{defaults}}} with multiple selections allowed and empty selection allowed",
            "-e",
            'if choices is false then return "cancelled"',
            "-e",
            "set AppleScript's text item delimiters to linefeed",
            "-e",
            "return choices as text",
        ],
        lambda _: None,
    )
    if response.strip() == "cancelled":
        return selected
    return frozenset(labels[label] for label in response.splitlines() if label in labels)


async def mac_dialog(payload: Path, *, removing: bool) -> None:
    """Use system dialogs without requiring Tk or a terminal on macOS."""
    action = "Uninstall" if removing else "Install"
    message = (
        "Remove OCR Simple GUI and its shortcuts? Use Options to select additional items."
        if removing
        else (
            "Install OCR Simple GUI and required Python packages in your user account? "
            "This installer does not install an NVIDIA driver. OCR works on the CPU until "
            "you install driver 525 or newer and run the installer again. GPU guide opens the steps."
        )
    )
    selected: frozenset[str] = frozenset()
    while True:
        # Rebuild from the current action. A failed install sets action to Retry,
        # and the default button must be one of the buttons AppleScript shows.
        extra_button = "Options" if removing else "GPU guide"
        buttons = '{"Cancel", "' + extra_button + '", "' + action + '"}'
        try:
            response = await execute(
                [
                    "/usr/bin/osascript",
                    "-e",
                    "display dialog "
                    + json.dumps(
                        message if not selected else f"{message}\nAdditional items selected: {len(selected)}"
                    )
                    + " buttons "
                    + buttons
                    + ' default button "'
                    + action
                    + '" cancel button "Cancel"',
                ],
                lambda _: None,
            )
        except NativeCommandError as exc:
            if exc.status == 1 and "(-128)" in exc.output:
                return
            raise
        if removing and response.strip() == "button returned:Options":
            selected = await _mac_removal_selection(selected)
            continue
        if not removing and "GPU guide" in response:
            _ = await execute(["/usr/bin/open", GPU_SETUP_GUIDE_URL], lambda _: None)
            continue
        if action not in response:
            return
        warning = _shared_removal_warning(selected)
        if warning:
            try:
                answer = await execute(
                    [
                        "/usr/bin/osascript",
                        "-e",
                        "display dialog "
                        + json.dumps(warning)
                        + ' buttons {"Cancel", "Remove"} default button "Cancel" cancel button "Cancel"',
                    ],
                    lambda _: None,
                )
            except NativeCommandError as exc:
                if exc.status == 1 and "(-128)" in exc.output:
                    continue
                raise
            if answer.strip() != "button returned:Remove":
                continue
        progress = await asyncio.create_subprocess_exec(
            "/usr/bin/osascript",
            "-e",
            'display dialog "Working. Installation or removal can take several minutes. Closing this window does not stop the work." buttons {"Hide"} default button "Hide" giving up after 86400',
        )
        try:
            await (
                uninstall(lambda _: None, components=selected)
                if removing
                else install(payload, lambda _: None)
            )
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            message = str(exc)[-5000:] + "\nRetry the operation?"
            action = "Retry"
        else:
            if progress.returncode is None:
                progress.terminate()
                _ = await progress.wait()
            _ = await execute(
                [
                    "/usr/bin/osascript",
                    "-e",
                    'display dialog "Operation complete." buttons {"OK"} default button "OK"',
                ],
                lambda _: None,
            )
            return
        finally:
            if progress.returncode is None:
                progress.terminate()
                _ = await progress.wait()


def main() -> None:
    """Start a native installer or removal dialog."""
    parser = argparse.ArgumentParser()
    _ = parser.add_argument("--uninstall", action="store_true")
    _ = parser.add_argument(
        "--payload",
        type=Path,
        default=Path(os.environ.get("PD_SIMPLE_GUI_INSTALL_ROOT", Path(__file__).resolve().parents[2])),
    )
    _ = parser.add_argument("--integrate-only", action="store_true")

    class Arguments(argparse.Namespace):
        payload: Path = Path()
        uninstall: bool = False
        integrate_only: bool = False

    args = parser.parse_args(namespace=Arguments())
    if args.integrate_only:
        asyncio.run(integrate(lambda _: None))
        return
    if sys.platform == "darwin":
        asyncio.run(mac_dialog(args.payload, removing=args.uninstall))
    else:
        linux_dialog(args.payload, removing=args.uninstall, dry_run=False)


if __name__ == "__main__":
    main()
