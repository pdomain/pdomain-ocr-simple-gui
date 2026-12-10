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
import stat
import subprocess
import sys
import tempfile
import threading
import webbrowser
from importlib import import_module
from pathlib import Path
from runpy import run_path
from typing import TYPE_CHECKING, Protocol, cast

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


def application_bundle(
    target: Path,
    command: list[str],
    *,
    binary: Path | None = None,
    identifier: str | None = None,
    command_key: str | None = None,
) -> Path:
    """Create an application bundle with a native executable or legacy launch script."""
    contents = target / "Contents"
    executable = contents / "MacOS" / "launch"
    executable.parent.mkdir(parents=True, exist_ok=True)
    if binary is not None and identifier is not None and command_key is not None:
        with tempfile.TemporaryDirectory(dir=executable.parent) as directory:
            staged = Path(directory) / "launch"
            _ = shutil.copy2(binary, staged)
            _ = staged.replace(executable)
        properties: dict[str, str | list[str]] = {
            "CFBundleName": target.stem,
            "CFBundleIdentifier": identifier,
            "CFBundleExecutable": "launch",
            "CFBundlePackageType": "APPL",
            "LSMinimumSystemVersion": "14.0",
            command_key: command,
        }
        with (contents / "Info.plist").open("wb") as stream:
            plistlib.dump(properties, stream)
        return target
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


def _packaged_icon(tool_dir: Path) -> Path | None:
    """Find the largest PNG icon shipped inside the installed tool environment."""
    root = tool_dir / APP
    for size in ("256.png", "128.png", "64.png", "48.png"):
        for candidate in sorted(root.glob(f"lib/python*/site-packages/pdomain_ocr_simple_gui/icons/{size}")):
            if candidate.is_file() and not candidate.is_symlink():
                return candidate
    return None


def install_entries(
    home: Path,
    command: Path,
    wrapper: Path,
    report: Callable[[str], None] | None = None,
    *,
    mac_directory: Path | None = None,
    mac_setup_executable: Path | None = None,
    mac_window_executable: Path | None = None,
    icon: Path | None = None,
) -> list[Path]:
    """Publish desktop controls only after verifying their launch target."""
    if not command.is_file() or not os.access(command, os.X_OK):
        raise FileNotFoundError(f"Installed desktop launcher is missing or not executable: {command}")
    removal_python = retained_base_python()
    if sys.platform == "darwin":
        applications = mac_directory if mac_directory is not None else home / "Applications"
        app = application_bundle(
            applications / "OCR Simple GUI.app",
            [str(command)],
            binary=mac_window_executable,
            identifier="org.pdomain.ocr-simple-gui",
            command_key="OCRDesktopCommand",
        )
        removal = [removal_python, str(wrapper)]
        if mac_setup_executable is None:
            removal.append("--uninstall")
        uninstaller = application_bundle(
            applications / "Uninstall OCR Simple GUI.app",
            removal,
            binary=mac_setup_executable,
            identifier="org.pdomain.ocr-simple-gui.uninstaller",
            command_key="OCRRemovalCommand",
        )
        return [app, uninstaller]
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
    icon_line = f"Icon={icon}\n" if icon is not None and icon.is_file() else ""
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
            + "\n"
            + icon_line
            + "Terminal=false\nCategories=Office;\n"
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
    command = [uv, "python", "list", "--only-installed", "--managed-python", "--output-format", "json"]
    if sys.platform == "darwin":
        # uv still probes PATH for python list, even with --managed-python.
        command = ["/usr/bin/env", "PATH=/var/empty", str(Path(uv).absolute()), *command[1:]]
    return _managed_pythons(await execute(command, None))


def _owned_before(previous: dict[str, JSONValue], name: str, record: dict[str, JSONValue]) -> bool:
    old = previous.get(name)
    return isinstance(old, dict) and old == {**record, "installed_by_app": True}


def _file_identity(path: Path) -> str:
    entry = path.stat()
    return f"{entry.st_dev}:{entry.st_ino}:{entry.st_mtime_ns}:{entry.st_size}"


async def _record_components(
    uv: str,
    tool_dir: Path,
    previous: dict[str, JSONValue],
    ownership: Path | None,
    *,
    created: set[str] | None = None,
) -> dict[str, JSONValue]:
    uv_path = Path(os.path.abspath(uv))
    uv_record: dict[str, JSONValue] = {"path": str(uv_path), "identity": _file_identity(uv_path)}
    uv_marker = ownership / "uv-created" if ownership else None
    created_uv = (
        uv_marker is not None
        and uv_marker.is_file()
        and Path(os.path.abspath(uv_marker.read_text().strip())) == uv_path
    )
    if created_uv and created is not None:
        created.add("uv")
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
        if added_uvx and created is not None:
            created.add("uvx")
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
            added = added and base.is_relative_to(root)
            if added and created is not None:
                created.add("python")
            record["installed_by_app"] = added or _owned_before(previous, "python", record)
            result["python"] = record
    except (OSError, ValueError, TypeError, RuntimeError):
        # Ownership is optional. A failed probe can only cause us to retain Python.
        pass
    return result


async def install(payload: Path, output: Callable[[str], None], *, download_models: bool = False) -> None:
    """Install the tool and record the exact desktop integration paths."""
    wheels = list(payload.glob("*.whl"))
    if len(wheels) == 1:
        os.environ["PD_SIMPLE_GUI_INSTALL_WHEEL"] = str(wheels[0].resolve())
    command = install_command(payload)
    if download_models:
        command.append("--download-models")
    with tempfile.TemporaryDirectory(prefix="pdomain-install-") as directory:
        _ = await execute(["env", f"PD_OCR_NATIVE_OWNERSHIP_DIR={directory}", *command], output)
        _ = await integrate(output, ownership=Path(directory))


class _RegisteredComponent(Protocol):
    @property
    def identity(self) -> str: ...


class _ComponentRegistry(Protocol):
    def list(self) -> tuple[_RegisteredComponent, ...]: ...
    def release(self, app: str, *, uninstall: Callable[[], object]) -> None: ...


class _RegistryModule(Protocol):
    ComponentRegistry: Callable[[], _ComponentRegistry]


class _PythonComponents(Protocol):
    claim_existing_tools: Callable[[_ComponentRegistry, str, Path, Path, Path], object]


class _SharedRegistry(Protocol):
    def release(
        self, app: str, *, uninstall: Callable[[], object], cleanup: Callable[[], object] | None
    ) -> None: ...


class _SharedCleanup(Protocol):
    registry: _SharedRegistry
    scope_safe: bool

    def preview(self) -> dict[str, tuple[str, tuple[str, ...]]]: ...
    def prepare(self, tokens: dict[str, str]) -> Callable[[], None]: ...


def _shared_cleanup_factory() -> Callable[[Path, Path, Path], _SharedCleanup] | None:
    helper = Path(__file__).with_name("shared_cleanup.py")
    if not helper.is_file():
        return None
    try:
        module = run_path(str(helper))
    except ModuleNotFoundError as exc:
        if not exc.name or not exc.name.startswith("pdomain_ops.suite."):
            raise
        return None
    return cast("Callable[[Path, Path, Path], _SharedCleanup]", module["SharedCleanup"])


def _shared_cleanup(uv: Path) -> _SharedCleanup | None:
    factory = _shared_cleanup_factory()
    if factory is None:
        return None
    return factory(uv, Path(os.environ["UV_TOOL_DIR"]), Path(os.environ["UV_TOOL_BIN_DIR"]))


def _component_registry() -> _ComponentRegistry | None:
    module = "pdomain_ops.suite.components"
    try:
        registry = cast("_RegistryModule", cast("object", import_module(module)))
    except ModuleNotFoundError as exc:
        if exc.name != module:
            raise
        return None
    return registry.ComponentRegistry()


def claim_shared_tools(uv: Path, managed_root: Path) -> None:
    """Reuse current registry entries without claiming untracked tools."""
    module = "pdomain_ops.suite.python_components"
    try:
        tools = cast("_PythonComponents", cast("object", import_module(module)))
    except ModuleNotFoundError as exc:
        if exc.name != module:
            raise
        return
    if (registry := _component_registry()) is not None:
        _ = tools.claim_existing_tools(registry, APP, uv, managed_root, Path(retained_base_python()))


def release_shared_tools(
    uv: Path, tokens: dict[str, str] | None = None, state_path: Path | None = None
) -> None:
    """Release claims under the registry lock after uv removes the GUI tool."""
    environment = Path(os.environ["UV_TOOL_DIR"]) / APP

    def remove() -> None:
        _ = sys.stdout.write(asyncio.run(execute([str(uv), "tool", "uninstall", APP], None)))
        if _entry_present(environment):
            raise RuntimeError("The GUI tool environment remains after uv removal.")

    shared = _shared_cleanup(uv) if state_path is not None else None
    if tokens and (shared is None or state_path is None or not shared.scope_safe):
        raise ValueError("Shared cleanup is unavailable. Reopen the uninstall preview.")
    if shared is not None and not shared.scope_safe:
        remove()
        _ = sys.stdout.write("Kept claims for possible GUI installs in other tool directories.\n")
        return
    if shared is not None and tokens and state_path is not None:
        clean = shared.prepare(tokens)
        prepared = decode_object(state_path.read_text())
        prepared["registry_consent"] = dict(tokens)
        save_removal_state(state_path, prepared)

        def uninstall_and_finalize() -> None:
            remove()
            asyncio.run(_finalize_removal(prepared, state_path, NO_COMPONENTS))

        shared.registry.release(APP, uninstall=uninstall_and_finalize, cleanup=clean)
        return
    registry = _component_registry()
    if registry is None:
        remove()
        return
    registry.release(APP, uninstall=remove)


def registered_component_paths() -> list[str]:
    """Keep registry-managed paths out of the legacy receipt cleanup."""
    registry = _component_registry()
    return [record.identity for record in registry.list()] if registry is not None else []


async def integrate(
    output: Callable[[str], None],
    *,
    ownership: Path | None = None,
    mac_applications: bool = False,
    mac_setup_executable: Path | None = None,
    mac_window_executable: Path | None = None,
) -> Path:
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
    created: set[str] = set()
    components = await _record_components(
        uv, tool_dir, _installation_components(previous), ownership, created=created
    )
    owned = manifest_path.parent / "native"
    owned.mkdir(parents=True, exist_ok=True)
    wrapper = owned / "native.py"
    _ = shutil.copyfile(__file__, wrapper)
    wrappers = [wrapper]
    shared_helper = Path(__file__).with_name("shared_cleanup.py")
    if sys.platform == "darwin" and shared_helper.is_file():
        wrappers.append(Path(shutil.copyfile(shared_helper, owned / shared_helper.name)))
    owned_assets: list[Path] = []
    icon_path: Path | None = None
    if sys.platform != "darwin":
        packaged_icon = _packaged_icon(tool_dir)
        if packaged_icon is not None:
            icon_path = owned / "icon.png"
            _ = shutil.copyfile(packaged_icon, icon_path)
            owned_assets.append(icon_path)
    mac_directory: Path | None = None
    previous_paths = previous.get("desktop_entries", [])
    previous_entries: set[str] = (
        {value for value in previous_paths if isinstance(value, str)}
        if isinstance(previous_paths, list)
        else set()
    )
    system_applications = Path("/Applications")
    if (
        sys.platform == "darwin"
        and mac_applications
        and os.environ.get("PD_OCR_NATIVE_USER_APPLICATIONS") != "1"
        and os.access(system_applications, os.W_OK | os.X_OK)
    ):
        targets = [
            system_applications / name for name in ("OCR Simple GUI.app", "Uninstall OCR Simple GUI.app")
        ]
        if all(
            not _entry_present(path) or (not path.is_symlink() and str(path) in previous_entries)
            for path in targets
        ):
            mac_directory = system_applications
    if sys.platform == "darwin" and mac_directory is None:
        for name in ("OCR Simple GUI.app", "Uninstall OCR Simple GUI.app"):
            target = Path.home() / "Applications" / name
            if _entry_present(target) and (target.is_symlink() or str(target) not in previous_entries):
                raise FileExistsError(f"An existing app is outside this installation's receipt: {target}")
    entries = install_entries(
        Path.home(),
        command,
        wrapper,
        output,
        mac_directory=mac_directory,
        mac_setup_executable=mac_setup_executable,
        mac_window_executable=mac_window_executable,
        icon=icon_path,
    )
    retained_entries = (
        [
            path
            for name in ("OCR Simple GUI.app", "Uninstall OCR Simple GUI.app")
            for directory in (Path.home() / "Applications", system_applications)
            if (path := directory / name) not in entries and str(path) in previous_entries
        ]
        if sys.platform == "darwin"
        else []
    )
    all_entries = [*entries, *retained_entries]
    manifest: dict[str, JSONValue] = {
        "schema_version": 1,
        "uv_tool_dir": str(tool_dir),
        "uv_tool_bin_dir": str(bin_dir),
        "owned_paths": [str(path) for path in [*wrappers, *owned_assets, *all_entries]],
        "desktop_entries": [str(path) for path in all_entries],
        "wrapper_paths": [str(path) for path in wrappers],
        "components": components,
    }
    save_removal_state(manifest_path, manifest)
    if sys.platform == "darwin" and mac_applications:
        try:
            managed_root = Path((await execute([uv, "python", "dir"], None)).strip())
            if managed_root.is_absolute():
                if created and shared_helper.is_file():
                    helper = run_path(str(shared_helper))
                    record = cast(
                        "Callable[[Path, Path, Path, set[str]], None]", helper["record_bootstrapped_tools"]
                    )
                    record(Path(uv), managed_root, Path(retained_base_python()), created)
                claim_shared_tools(Path(uv), managed_root)
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            output(f"Setup could not verify shared uv and Python ownership: {exc}\n")
    output("Installation complete. Open OCR Simple GUI from your applications menu.\n")
    return entries[0]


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
    if not root.is_dir():
        return False
    for child in root.iterdir():
        if child.name in {APP, ".gitignore", ".lock", ".nobackup", "CACHEDIR.TAG"}:
            continue
        if child.name == ".pdomain-ocr-cli.in-use.lock":
            try:
                entry = child.lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISREG(entry.st_mode) and entry.st_size == 0:
                continue
        return True
    return False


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


def _owned_dependency_path(records: dict[str, JSONValue], component: str) -> Path | None:
    entry = records.get(component)
    if not isinstance(entry, dict) or entry.get("installed_by_app") is not True:
        return None
    path = _record_path(records, component)
    return path if path is not None and path.is_relative_to(Path.home().resolve()) else None


def _installed_uv(manifest: dict[str, JSONValue]) -> str:
    path = _record_path(_installation_components(manifest), "uv")
    return str(path) if path is not None and os.access(path, os.X_OK) else uv_executable()


async def _owned_python_installation(uv: str, records: dict[str, JSONValue]) -> tuple[str, str] | None:
    entry = records.get("python")
    python = _owned_dependency_path(records, "python")
    if not isinstance(entry, dict) or python is None:
        return None
    key, root = entry.get("key"), entry.get("root")
    if (
        not isinstance(key, str)
        or not re.fullmatch(r"cpython-\d+\.\d+\.\d+[a-z0-9_.-]*", key)
        or not isinstance(root, str)
        or not Path(root).is_absolute()
        or not python.is_relative_to(Path(root))
    ):
        return None
    actual = await _python_inventory(uv)
    actual_root = Path((await execute([uv, "python", "dir"], None)).strip()).resolve()
    return (root, key) if Path(root) == actual_root and actual.get(key) == str(python) else None


async def _remove_dependencies(
    manifest: dict[str, JSONValue], tool_dir: Path, components: frozenset[str], output: Callable[[str], None]
) -> None:
    if not components & {"uv", "python", "uv_cache", "uv_prune"}:
        return
    if _other_uv_tools(tool_dir):
        output("Kept uv, Python, and the uv cache because another tool is installed.\n")
        return
    try:
        uv = _installed_uv(manifest)
    except FileNotFoundError:
        output("Kept shared dependencies because uv is unavailable.\n")
        return
    records = _installation_components(manifest)
    if "python" in components:
        installation = await _owned_python_installation(uv, records)
        if installation is None:
            output("Kept Python because this installer could not verify ownership.\n")
        else:
            root, key = installation
            _ = await execute([uv, "python", "uninstall", "--install-dir", root, "--", key], output)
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
        executable = _owned_dependency_path(records, "uv")
        if executable is not None and executable == Path(os.path.abspath(uv)):
            uvx = _owned_dependency_path(records, "uvx")
            if uvx is not None and uvx == executable.with_name("uvx"):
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


def _mac_window_data(manifest: dict[str, JSONValue]) -> tuple[list[Path], list[Path]]:
    """Find the installed window's known Library paths, keeping other copies safe."""
    entries = manifest.get("desktop_entries")
    if sys.platform != "darwin" or not isinstance(entries, list):
        return [], []
    bundles = [
        directory / "OCR Simple GUI.app"
        for directory in (Path("/Applications"), Path.home() / "Applications")
    ]
    if not any(str(bundle) in entries for bundle in bundles):
        return [], []
    library = Path.home() / "Library"
    app = "org.pdomain.ocr-simple-gui"
    candidates = [
        library / "WebKit" / app,
        library / "Caches" / app,
        library / "Preferences" / f"{app}.plist",
    ]
    paths = [path for path in candidates if _entry_present(path)]
    if any(_entry_present(bundle) and str(bundle) not in entries for bundle in bundles):
        return [], paths
    return paths, []


async def _finalize_removal(
    prepared: dict[str, JSONValue], state_path: Path, components: frozenset[str]
) -> None:
    if prepared.get("finalizer_completed") is True:
        return
    arguments = [prepared.get(key) for key in ("base_python", "finalize_script", "plan_path")]
    if not all(isinstance(value, str) and Path(value).is_absolute() for value in arguments):
        raise ValueError("Removal preparation returned invalid helper paths")
    base, helper, plan = (str(value) for value in arguments)
    finalize = [base, helper, "--execute-plan", plan, "--json"]
    suite = prepared.get("suite_cleanup")
    if not ("suite" in components and isinstance(suite, dict) and suite.get("safe_to_execute") is True):
        finalize.append("--keep-suite")
    _ = await execute(finalize, None)
    prepared["tool_removed"] = True
    prepared["finalizer_completed"] = True
    save_removal_state(state_path, prepared)


async def uninstall(
    output: Callable[[str], None],
    *,
    components: frozenset[str] = NO_COMPONENTS,
    registry_tokens: dict[str, str] | None = None,
) -> None:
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
    if sys.platform == "darwin" and _entry_present(environment) and "registered" not in prepared:
        registry = await execute([str(python), "-I", __file__, "--registry-paths"], None)
        inventory = decode_object(registry)
        prepared["registered"] = inventory["paths"]
        prepared["exact_cleanup"] = inventory.get("exact_cleanup") is True
        save_removal_state(state_path, prepared)
    if "models" in components:
        output("Kept OCR models. Removal requires confirmation of exact recorded files.\n")
        components = components - {"models"}
    if "data" in components and "retained_model_paths" not in prepared:
        output(
            "Kept app data because the previous removal plan could not verify all model cache locations.\n"
        )
        components = components - {"data"}
    if prepared.get("exact_cleanup") is True and components & {"python", "uv"}:
        output("Registry cleanup requires exact consent. Kept components selected by legacy options.\n")
        components = components - {"python", "uv"}
    registered = _prepared_paths(prepared, "registered")
    arguments = [prepared.get(key) for key in ("base_python", "finalize_script", "plan_path")]
    if not all(isinstance(value, str) and Path(value).is_absolute() for value in arguments):
        raise ValueError("Removal preparation returned invalid helper paths")
    if (
        (registry_tokens or prepared.get("registry_consent"))
        and not _entry_present(environment)
        and prepared.get("finalizer_completed") is not True
    ):
        output(
            "Shared component cleanup could not resume. Registry claims and files were kept. "
            + "Reinstall OCR Simple GUI before reviewing shared component removal again.\n"
        )
    if prepared.get("tool_removed") is not True or _entry_present(environment):
        if _entry_present(environment):
            uv = _installed_uv(manifest)
            command = [uv, "tool", "uninstall", APP]
            if sys.platform == "darwin":
                command = [
                    str(python),
                    "-I",
                    __file__,
                    "--release-and-uninstall",
                    uv,
                    "--registry-state",
                    str(state_path),
                ]
                for group, token in (registry_tokens or {}).items():
                    command.extend(("--registry-consent", f"{group}={token}"))
            _ = await execute(command, output)
            if registry_tokens:
                prepared = decode_object(state_path.read_text())
        if _entry_present(environment):
            raise RuntimeError(
                "The tool environment remains after uv removal. Installation controls were kept for Retry."
            )
        prepared["tool_removed"] = True
        save_removal_state(state_path, prepared)
    await _finalize_removal(prepared, state_path, components)
    if "data" in components:
        retained = (
            state_path.parent,
            manifest_path,
            *registered,
            *_prepared_paths(prepared, "model_paths"),
            *_prepared_paths(prepared, "retained_model_paths"),
        )
        _remove_prepared_paths(_prepared_paths(prepared, "data_paths"), output, retained=retained)
        window_data, retained_window_data = _mac_window_data(manifest)
        for path in window_data:
            if path.suffix == ".plist" and path.is_file() and path.resolve() == path:
                path.unlink()
                output(f"Removed {path}\n")
            else:
                _remove_prepared_paths([path], output)
        for path in retained_window_data:
            output(f"Kept {path} for the other OCR Simple GUI installation.\n")
    records = _installation_components(manifest)
    for name in ("uv", "python"):
        path = _record_path(records, name)
        if name in components and path is not None and any(path.is_relative_to(item) for item in registered):
            output(f"Kept {name} because it is managed by the shared component registry.\n")
            components = components - {name}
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
                Path("/Applications/OCR Simple GUI.app"),
                Path("/Applications/Uninstall OCR Simple GUI.app"),
            }:
                if target.parent == Path("/Applications"):
                    if sys.platform != "darwin" or not target.is_dir() or target.is_symlink():
                        continue
                    launcher = target / "Contents/MacOS/launch"
                    expected = (
                        str(Path(bin_dir) / "pdomain-ocr-simple-gui-desktop")
                        if target.name == "OCR Simple GUI.app"
                        else str(manifest_path.parent / "native/native.py")
                    )
                    try:
                        with launcher.open("rb") as stream:
                            mach_o = stream.read(4) == b"\xcf\xfa\xed\xfe"
                        if mach_o:
                            loader: Callable[..., JSONValue] = plistlib.load
                            with (target / "Contents/Info.plist").open("rb") as stream:
                                bundle = loader(stream)
                            desktop = target.name == "OCR Simple GUI.app"
                            command_key = "OCRDesktopCommand" if desktop else "OCRRemovalCommand"
                            argv = bundle.get(command_key) if isinstance(bundle, dict) else None
                            if (
                                not isinstance(argv, list)
                                or len(argv) != (1 if desktop else 2)
                                or argv[-1] != expected
                            ):
                                continue
                        else:
                            launch_line = launcher.read_text().splitlines()[-1]
                            if (
                                not launch_line.startswith("exec ")
                                or expected not in shlex.split(launch_line)[1:]
                            ):
                                continue
                    except (OSError, IndexError, ValueError, plistlib.InvalidFileException):
                        continue
                if target.is_dir() and not target.is_symlink():
                    shutil.rmtree(target)
            elif target in {
                manifest_path.parent / "native/native.py",
                manifest_path.parent / "native/shared_cleanup.py",
                manifest_path.parent / "native/icon.png",
            } or (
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
            text="DocTR is the included, default OCR engine. Its models find and read text and are tuned for older book scans. Separate machine-learning layout files identify page regions and reading order.",
            wraplength=600,
        ).pack(anchor="w", pady=(8, 0))
        choice = tk.BooleanVar(value=False)
        choices["download_models"] = choice
        control = ttk.Checkbutton(
            frame, text="Download DocTR OCR model files and page layout files during setup", variable=choice
        )
        control.pack(anchor="w")
        removal_controls.append(control)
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
                    else install(
                        payload,
                        lambda line: events.put(("output", line)),
                        download_models="download_models" in components,
                    )
                )
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            events.put(("error", str(exc)))
        else:
            events.put(("done", "Preview complete." if dry_run else "Complete."))

    def start() -> None:
        selected = frozenset(
            key for key, choice in choices.items() if (removing or key == "download_models") and choice.get()
        )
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


async def _show_dependency_removal_preview(
    manifest: dict[str, JSONValue],
    tool_dir: Path,
    output: Callable[[str], object],
    registered: tuple[Path, ...] = (),
) -> None:
    try:
        uv = _installed_uv(manifest)
    except FileNotFoundError:
        _ = output("uv and its managed Python will stay. No uv executable was found.\n")
        return
    records = _installation_components(manifest)
    shared = _other_uv_tools(tool_dir)
    uv_path = _owned_dependency_path(records, "uv")
    if (
        not shared
        and uv_path is not None
        and uv_path == Path(os.path.abspath(uv))
        and uv_path not in registered
    ):
        _ = output("OCR_SETUP_REMOVE_OPTION uv\n")
        _ = output(f"uv (optional): {uv_path}\n")
        uvx = _owned_dependency_path(records, "uvx")
        if uvx == uv_path.with_name("uvx"):
            _ = output(f"uvx (with uv): {uvx}\n")
    else:
        _ = output(f"Retained uv: {uv}\n")
    try:
        python_installation = None if shared else await _owned_python_installation(uv, records)
    except (OSError, RuntimeError, ValueError, TypeError):
        python_installation = None
    if python_installation is not None:
        root, key = python_installation
        path = Path(root) / key
        if path in registered:
            _ = output(f"Retained registry-managed Python: {path}\n")
        else:
            _ = output("OCR_SETUP_REMOVE_OPTION python\n")
            _ = output(f"Managed Python (optional): {path}\n")
    elif (python := _record_path(records, "python")) is not None:
        _ = output(f"Retained managed Python: {python}\n")
    try:
        cache = (await execute([uv, "cache", "dir"], None)).strip()
    except (OSError, RuntimeError):
        cache = ""
    if cache:
        _ = output(f"Retained shared uv cache: {cache}\n")
    if shared:
        _ = output("uv and managed Python stay because another uv tool is installed.\n")


async def show_removal_preview() -> None:
    """Read current removal targets without stopping the app or changing files."""
    manifest_path = installation_manifest()
    manifest = decode_object(manifest_path.read_text())
    tool_dir = manifest.get("uv_tool_dir")
    if not isinstance(tool_dir, str):
        raise TypeError("Installation manifest has no tool directory")
    root = Path(tool_dir)
    bin_dir = manifest.get("uv_tool_bin_dir")
    print_location = sys.stdout.write
    _ = print_location("OCR_SETUP_STAGE Review the paths below before removing OCR Simple GUI.\n")
    installed = manifest.get("desktop_entries")
    if isinstance(installed, list):
        for path in installed:
            if isinstance(path, str):
                _ = print_location(f"Application: {path}\n")
    _ = print_location(f"Tool environment: {root / APP}\n")
    if _other_uv_tools(root):
        _ = print_location("OCR_SETUP_MODELS shared\n")
    saved = manifest_path.parent / "native/removal-state.json"
    python = root / APP / "bin/python"
    if saved.is_file():
        paths = decode_object(saved.read_text())
    else:
        paths = decode_object(
            await execute(
                [
                    str(python),
                    "-I",
                    "-c",
                    "import json; from pdomain_ocr_simple_gui.locations import get_locations; "
                    + "from pdomain_ocr_simple_gui.uninstall_support import removal_locations; "
                    + "print(json.dumps(removal_locations(get_locations())))",
                ],
                None,
            )
        )
    for key, label in (
        ("data_paths", "App data"),
        ("retained_model_paths", "Model cache folder"),
        ("skipped_data_paths", "Retained"),
    ):
        group = paths.get(key)
        if isinstance(group, list):
            for value in group:
                if isinstance(value, str):
                    _ = print_location(f"{label}: {value}\n")
    window_data, retained_window_data = _mac_window_data(manifest)
    for path in window_data:
        _ = print_location(f"Mac window data: {path}\n")
    for path in retained_window_data:
        _ = print_location(f"Retained for the other installation: {path}\n")
    if sys.platform == "darwin" and python.is_file():
        registry = await execute([str(python), "-I", __file__, "--registry-paths"], None)
        paths["registered"] = decode_object(registry)["paths"]
    registered = tuple(_prepared_paths(paths, "registered"))
    if sys.platform == "darwin" and python.is_file() and isinstance(bin_dir, str):
        os.environ["UV_TOOL_DIR"] = tool_dir
        os.environ["UV_TOOL_BIN_DIR"] = bin_dir
        uv = _installed_uv(manifest)
        result = decode_object(await execute([str(python), "-I", __file__, "--registry-preview", uv], None))
        if result.get("enabled") is True:
            _ = print_location("OCR_SETUP_REGISTRY_EXACT\n")
            _ = print_location("Only the registry files listed as optional can be selected for cleanup.\n")
            options = result.get("options")
            if isinstance(options, dict):
                for group, option in options.items():
                    if isinstance(option, list) and len(option) == 2:
                        token, targets = option
                        if isinstance(token, str) and isinstance(targets, list):
                            _ = print_location(f"OCR_SETUP_REGISTRY_TOKEN {group} {token}\n")
                            for target in targets:
                                if isinstance(target, str):
                                    _ = print_location(f"Registry {group} (optional): {json.dumps(target)}\n")
            return
    if any(
        item.is_relative_to(model) for item in registered for model in _prepared_paths(paths, "model_paths")
    ):
        _ = print_location("OCR_SETUP_MODELS managed\n")
    await _show_dependency_removal_preview(manifest, root, print_location, registered)


def main() -> None:
    """Start a native installer or removal dialog."""
    parser = argparse.ArgumentParser()
    _ = parser.add_argument("--uninstall", action="store_true")
    _ = parser.add_argument("--remove-only", action="store_true")
    _ = parser.add_argument("--release-and-uninstall", type=Path)
    _ = parser.add_argument("--registry-paths", action="store_true")
    _ = parser.add_argument("--registry-preview", type=Path)
    _ = parser.add_argument("--registry-state", type=Path)
    _ = parser.add_argument("--registry-consent", action="append", default=[])
    _ = parser.add_argument("--remove-preview", action="store_true")
    _ = parser.add_argument("--remove-data", action="store_true")
    _ = parser.add_argument("--remove-models", action="store_true")
    _ = parser.add_argument("--remove-uv", action="store_true")
    _ = parser.add_argument("--remove-python", action="store_true")
    _ = parser.add_argument("--mac-setup-executable", type=Path)
    _ = parser.add_argument("--mac-window-executable", type=Path)
    _ = parser.add_argument(
        "--payload",
        type=Path,
        default=Path(os.environ.get("PD_SIMPLE_GUI_INSTALL_ROOT", Path(__file__).resolve().parents[2])),
    )
    _ = parser.add_argument("--integrate-only", action="store_true")
    _ = parser.add_argument("--mac-applications", action="store_true")

    class Arguments(argparse.Namespace):
        payload: Path = Path()
        uninstall: bool = False
        remove_only: bool = False
        release_and_uninstall: Path | None = None
        registry_paths: bool = False
        registry_preview: Path | None = None
        registry_state: Path | None = None
        registry_consent: list[str] | None = None
        remove_preview: bool = False
        remove_data: bool = False
        remove_models: bool = False
        remove_uv: bool = False
        remove_python: bool = False
        mac_setup_executable: Path | None = None
        mac_window_executable: Path | None = None
        integrate_only: bool = False
        mac_applications: bool = False

    args = parser.parse_args(namespace=Arguments())
    tokens: dict[str, str] = {}
    for choice in args.registry_consent or ():
        group, _, token = choice.partition("=")
        if (
            group not in {"models", "uv", "python"}
            or group in tokens
            or not re.fullmatch(r"[0-9a-f]{64}", token)
        ):
            parser.error("Invalid shared cleanup consent")
        tokens[group] = token
    if args.registry_preview is not None:
        shared = _shared_cleanup(args.registry_preview)
        _ = sys.stdout.write(
            json.dumps(
                {
                    "enabled": shared is not None,
                    "options": shared.preview() if shared is not None else {},
                }
            )
            + "\n"
        )
        return
    if args.registry_paths:
        exact = _shared_cleanup_factory() is not None
        _ = sys.stdout.write(
            json.dumps({"paths": registered_component_paths(), "exact_cleanup": exact}) + "\n"
        )
        return
    if args.release_and_uninstall is not None:
        release_shared_tools(args.release_and_uninstall, tokens, args.registry_state)
        return
    if args.remove_preview:
        asyncio.run(show_removal_preview())
        return
    if args.remove_only:

        def show_output(message: str) -> None:
            _ = sys.stdout.write(message)

        choices = {
            "data": args.remove_data,
            "models": args.remove_models,
            "uv": args.remove_uv,
            "python": args.remove_python,
        }
        selected = frozenset(name for name, enabled in choices.items() if enabled)
        if tokens and sys.platform != "darwin":
            parser.error("Shared cleanup is available only on macOS")
        asyncio.run(uninstall(show_output, components=selected, registry_tokens=tokens))
        return
    if args.integrate_only:
        path = asyncio.run(
            integrate(
                lambda _: None,
                mac_applications=args.mac_applications,
                mac_setup_executable=args.mac_setup_executable,
                mac_window_executable=args.mac_window_executable,
            )
        )
        if args.mac_applications:
            _ = sys.stdout.write(f"{path}\n")
        return
    if sys.platform == "darwin":
        asyncio.run(mac_dialog(args.payload, removing=args.uninstall))
    else:
        linux_dialog(args.payload, removing=args.uninstall, dry_run=False)


if __name__ == "__main__":
    main()
