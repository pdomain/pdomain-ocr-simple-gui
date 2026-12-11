from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable

from installer.install_engine import GPU_SETUP_GUIDE_URL as ENGINE_GUIDE_URL
from installer.unix.native import (
    GPU_SETUP_GUIDE_URL,
    install_command,
    install_entries,
    open_gpu_setup_guide,
)


def test_open_gpu_setup_guide_uses_the_published_page(monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []

    def _open(url: str) -> bool:
        opened.append(url)
        return True

    monkeypatch.setattr("installer.unix.native.webbrowser.open", _open)
    open_gpu_setup_guide()
    assert GPU_SETUP_GUIDE_URL == ENGINE_GUIDE_URL
    assert opened == [GPU_SETUP_GUIDE_URL]


def test_desktop_installers_name_the_gpu_guide() -> None:
    root = Path(__file__).resolve().parents[1]
    native = (root / "installer/unix/native.py").read_text(encoding="utf-8")
    windows = (root / "installer/windows/Bootstrapper.cs").read_text(encoding="utf-8")
    applescript = (root / "installer/macos/dialog.applescript").read_text(encoding="utf-8")
    mac_install = (root / "installer/macos/install-native.sh").read_text(encoding="utf-8")
    assert "GPU setup guide" in native
    assert "GPU guide" in native
    assert "from installer.install_engine import" not in native
    assert GPU_SETUP_GUIDE_URL in native
    assert "GPU setup guide" in windows
    assert GPU_SETUP_GUIDE_URL in windows
    assert '{"Cancel", "Continue"}' in applescript
    assert "buttons {}" not in native
    assert "buttons {}" not in applescript
    assert 'buttons {"Hide"}' in native
    assert 'buttons {"Hide"}' in applescript
    controls = (root / "scripts/macos_native_controls.applescript").read_text(encoding="utf-8")
    assert 'whose name is "osascript"' in controls
    assert "errNum is not -1719" in controls
    assert "unix id of every application process" not in controls
    assert GPU_SETUP_GUIDE_URL not in mac_install
    build = (root / "installer/macos/build.sh").read_text(encoding="utf-8")
    install_sh = (root / "install.sh").read_text(encoding="utf-8")
    for script in (mac_install, build, install_sh):
        assert "sysctl.proc_translated" in script
        assert "/usr/bin/arch -arm64 /bin/sh" in script


def test_payload_copy_runs_without_the_installer_package(tmp_path: Path) -> None:
    script = tmp_path / "native.py"
    source = Path(__file__).resolve().parents[1] / "installer/unix/native.py"
    _ = script.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-I", str(script), "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "integrate-only" in result.stdout


def test_install_command_uses_payload_script(tmp_path: Path) -> None:
    assert install_command(tmp_path) == ["/bin/sh", str(tmp_path / "install.sh"), "--no-appimage", "-y"]


def test_entries_reject_missing_desktop_command(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        _ = install_entries(tmp_path, tmp_path / "missing", tmp_path / "native.py")
    assert not (tmp_path / ".local/share/applications").exists()


def test_entries_use_verified_gui_command_and_native_uninstall(tmp_path: Path) -> None:
    command = tmp_path / "tool bin" / "pdomain-ocr-simple-gui-desktop"
    command.parent.mkdir()
    _ = command.write_text("#!/bin/sh\nexit 0\n")
    command.chmod(0o755)
    wrapper = tmp_path / "native.py"
    _ = wrapper.write_text('print("test")\n')
    entries = install_entries(tmp_path, command, wrapper)
    assert len(entries) == 2
    launch = entries[0].read_text()
    assert "Terminal=false" in launch
    assert str(command) in launch
    assert "Icon=" not in launch
    assert "--uninstall" in entries[1].read_text()


def test_entries_include_icon_line_when_icon_file_exists(tmp_path: Path) -> None:
    command = tmp_path / "bin" / "pdomain-ocr-simple-gui-desktop"
    command.parent.mkdir()
    _ = command.write_text("#!/bin/sh\nexit 0\n")
    command.chmod(0o755)
    wrapper = tmp_path / "native.py"
    _ = wrapper.write_text('print("test")\n')
    icon = tmp_path / "icon.png"
    _ = icon.write_bytes(b"\x89PNG\r\n\x1a\n")
    entries = install_entries(tmp_path, command, wrapper, icon=icon)
    assert f"Icon={icon}\n" in entries[0].read_text()
    assert f"Icon={icon}\n" in entries[1].read_text()


@pytest.mark.asyncio
async def test_integrate_copies_packaged_icon_and_uninstall_removes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from installer.unix import native

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    data = tmp_path / "data"
    monkeypatch.setenv("XDG_DATA_HOME", str(data))

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    command = bin_dir / "pdomain-ocr-simple-gui-desktop"
    _ = command.write_text("#!/bin/sh\nexit 0\n")
    command.chmod(0o755)
    uv = bin_dir / "uv"
    _ = uv.write_text("#!/bin/sh\nexit 0\n")
    uv.chmod(0o755)

    tool_dir = tmp_path / "tools"
    packaged_icon = (
        tool_dir / native.APP / "lib/python3.13/site-packages/pdomain_ocr_simple_gui/icons/256.png"
    )
    packaged_icon.parent.mkdir(parents=True)
    source_icon = Path(__file__).resolve().parents[1] / "src/pdomain_ocr_simple_gui/icons/256.png"
    _ = packaged_icon.write_bytes(source_icon.read_bytes())

    monkeypatch.setattr(native, "uv_executable", lambda: str(uv))

    async def fake_execute(cmd: list[str], output: Callable[[str], None] | None) -> str:
        del output
        if cmd[-1] == "--bin":
            return str(bin_dir)
        if cmd[1:3] == ["tool", "dir"]:
            return str(tool_dir)
        return ""

    monkeypatch.setattr(native, "execute", fake_execute)

    output: list[str] = []
    entry = await native.integrate(output.append)
    copied_icon = data / native.APP / "native/icon.png"
    assert copied_icon.is_file()
    assert copied_icon.read_bytes() == source_icon.read_bytes()
    assert f"Icon={copied_icon}\n" in entry.read_text()
    manifest = native.decode_object(native.installation_manifest().read_text())
    owned = manifest["owned_paths"]
    assert isinstance(owned, list)
    assert str(copied_icon) in owned

    state_path = data / native.APP / "native/removal-state.json"
    native.save_removal_state(
        state_path,
        {
            "prepared": True,
            "tool_removed": True,
            "finalizer_completed": True,
            "base_python": "/base/python",
            "finalize_script": "/private/finalize.py",
            "plan_path": "/private/plan.json",
            "data_paths": [],
            "model_paths": [],
            "retained_model_paths": [],
        },
    )
    shutil.rmtree(tool_dir / native.APP)
    await native.uninstall(output.append)
    assert not copied_icon.exists()
    assert not entry.exists()


def test_macos_builder_makes_native_bundle_without_host_python(tmp_path: Path) -> None:
    import plistlib
    import subprocess

    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        ["/bin/sh", str(root / "installer/macos/build.sh"), str(tmp_path)],
        check=True,
        capture_output=True,
        text=True,
    )
    bundle = Path(result.stdout.strip())
    read_plist: Callable[..., dict[str, object]] = plistlib.load
    with (bundle / "Contents/Info.plist").open("rb") as stream:
        info = read_plist(stream)
    assert info["CFBundleExecutable"] == "launch"
    payload = bundle / "Contents/Resources/payload"
    assert (payload / "install.sh").is_file()
    assert (payload / "native.py").is_file()
    assert "/usr/bin/osascript" in (payload / "install-native.sh").read_text()


@pytest.mark.parametrize("shell", ["dash", "bash"])
def test_local_wheel_skips_network_release_resolution(tmp_path: Path, shell: str) -> None:
    import os
    import shlex
    import shutil
    import subprocess

    interpreter = shutil.which(shell)
    if interpreter is None:
        pytest.skip(f"{shell} is unavailable")
    binaries = tmp_path / "bin"
    binaries.mkdir()
    wheel = tmp_path / "pdomain_ocr_simple_gui-1.0-py3-none-any.whl"
    _ = wheel.write_bytes(b"proof wheel")
    log = tmp_path / "uv.log"
    commands = {
        "uv": '#!/bin/sh\nif [ "$1" = --version ]; then echo "uv 0.11.16"; exit; fi\nprintf "%s\\n" "$@" > '
        + shlex.quote(str(log))
        + "\n",
        "curl": '#!/bin/sh\necho "network must not be used" >&2\nexit 97\n',
        "gh": '#!/bin/sh\necho "release lookup must not be used" >&2\nexit 97\n',
        "nvidia-smi": '#!/bin/sh\nprintf "CUDA Version: 13.1\\n"\n',
    }
    for name, source in commands.items():
        path = binaries / name
        _ = path.write_text(source)
        path.chmod(0o755)
    env = {
        **os.environ,
        "PATH": str(binaries) + os.pathsep + os.environ["PATH"],
        "PD_SIMPLE_GUI_INSTALL_WHEEL": str(wheel),
        "HOME": str(tmp_path),
    }
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [interpreter, str(root / "install.sh"), "--no-appimage", "-y"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    arguments = log.read_text()
    assert "pdomain-book-tools[gpu]" not in arguments
    assert "--with" not in arguments
    assert "--torch-backend\nauto" in arguments
    assert wheel.name in arguments


@pytest.mark.asyncio
async def test_install_missing_launcher_never_publishes_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from installer.unix import native

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setattr(native, "uv_executable", lambda: "/fake/uv")

    async def execute(command: list[str], output: Callable[[str], None]) -> str:
        del output
        if command[-1] == "--bin":
            return str(tmp_path / "bin")
        return str(tmp_path / "tools")

    monkeypatch.setattr(native, "execute", execute)
    output: list[str] = []
    with pytest.raises(FileNotFoundError, match="no desktop launcher"):
        await native.install(tmp_path, output.append)
    assert not (tmp_path / "data/applications").exists()
    assert not any("complete" in line for line in output)


@pytest.mark.asyncio
async def test_uninstall_retries_finalization_after_tool_was_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from installer.unix import native

    data = tmp_path / "data"
    owned = data / native.APP
    wrapper = owned / "native/native.py"
    wrapper.parent.mkdir(parents=True)
    _ = wrapper.write_text("wrapper")
    sentinel = owned / "jobs/document.txt"
    sentinel.parent.mkdir()
    _ = sentinel.write_text("retained OCR")
    manifest = owned / "installation-manifest.json"
    tool_root = tmp_path / "tools"
    environment = tool_root / native.APP
    environment.mkdir(parents=True)
    _ = manifest.write_text(
        json.dumps(
            {
                "uv_tool_dir": str(tool_root),
                "uv_tool_bin_dir": str(tmp_path / "bin"),
                "owned_paths": [str(wrapper)],
            }
        )
    )
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    monkeypatch.setenv("UV_TOOL_DIR", str(tool_root))
    monkeypatch.setenv("UV_TOOL_BIN_DIR", str(tmp_path / "bin"))
    monkeypatch.setattr(native, "uv_executable", lambda: "/fake/uv")
    commands: list[list[str]] = []
    fail_finalize = True

    async def execute(command: list[str], output: Callable[[str], None]) -> str:
        commands.append(command)
        if "--prepare" in command:
            return json.dumps(
                {
                    "prepared": True,
                    "base_python": "/base/python",
                    "finalize_script": "/private/finalize.py",
                    "plan_path": "/private/plan.json",
                }
            )
        if "uninstall" in command:
            shutil.rmtree(environment)
        if "--execute-plan" in command and fail_finalize:
            raise RuntimeError("finalize failed")
        if "--execute-plan" in command and output is not None:
            output('{"operation_token":"private-finalization-token"}')
        return "{}"

    monkeypatch.setattr(native, "execute", execute)
    with pytest.raises(RuntimeError, match="finalize failed"):
        await native.uninstall(lambda _: None)
    assert manifest.exists()
    assert wrapper.exists()
    state_path = wrapper.parent / "removal-state.json"
    state = native.decode_object(state_path.read_text())
    state["registry_consent"] = {"uv": "a" * 64}
    native.save_removal_state(state_path, state)
    fail_finalize = False
    messages: list[str] = []
    await native.uninstall(messages.append)
    assert not any("private-finalization-token" in message for message in messages)
    assert any("Registry claims and files were kept" in message for message in messages)
    assert sum("--prepare" in command for command in commands) == 1
    assert sum("uninstall" in command for command in commands) == 1
    assert all("--keep-suite" in command for command in commands if "--execute-plan" in command)
    assert not wrapper.exists()
    assert not manifest.exists()
    assert sentinel.read_text() == "retained OCR"


@pytest.mark.parametrize("custom", [False, True])
def test_only_verified_legacy_shortcut_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, custom: bool
) -> None:
    import shlex

    from installer.unix import native

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    command = tmp_path / "bin/pdomain-ocr-simple-gui-desktop"
    command.parent.mkdir()
    _ = command.write_text("#!/bin/sh\nexit 0\n")
    command.chmod(0o755)
    console = command.parent / native.APP
    _ = console.write_text("#!/bin/sh\nexit 0\n")
    directory = tmp_path / "data/applications"
    directory.mkdir(parents=True)
    legacy = directory / ("pdomain-" + native.APP + ".desktop")
    content = "\n".join(
        [
            "[Desktop Entry]",
            "Version=1.0",
            "Type=Application",
            "Name=Simple OCR",
            "Exec=" + shlex.quote(str(console.resolve())),
            "Icon=" + native.APP,
            "Terminal=false",
            "Categories=Utility;",
            "",
        ]
    )
    if custom:
        content += "X-Owner-Custom=true\n"
    _ = legacy.write_text(content)
    reports: list[str] = []
    entries = native.install_entries(tmp_path, command, tmp_path / "native.py", reports.append)
    assert legacy.exists() is custom
    assert (legacy in entries) is not custom
    assert bool(reports) is custom


@pytest.mark.asyncio
async def test_macos_cancel_returns_without_mutation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from installer.unix import native

    calls: list[list[str]] = []

    async def cancelled(command: list[str], output: Callable[[str], None]) -> str:
        del output
        calls.append(command)
        raise native.NativeCommandError(1, "execution error: User canceled. (-128)")

    monkeypatch.setattr(native, "execute", cancelled)
    await native.mac_dialog(tmp_path, removing=True)
    assert len(calls) == 1
    assert not list(tmp_path.iterdir())


@pytest.mark.asyncio
async def test_macos_install_retry_keeps_the_gpu_guide_button(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from installer.unix import native

    calls: list[list[str]] = []
    answers = iter(["button returned:Install", "button returned:Cancel"])

    async def fake_execute(command: list[str], output: Callable[[str], None]) -> str:
        del output
        calls.append(command)
        if command[0] == "/usr/bin/open":
            return ""
        return next(answers)

    class FakeProgress:
        returncode: int | None = None

        def terminate(self) -> None:
            self.returncode = -15

        async def wait(self) -> int:
            self.returncode = -15
            return -15

    async def fake_spawn(*_args: object, **_kwargs: object) -> FakeProgress:
        return FakeProgress()

    async def fail_install(payload: Path, output: Callable[[str], None]) -> None:
        del payload, output
        raise RuntimeError("disk full")

    monkeypatch.setattr(native, "execute", fake_execute)
    monkeypatch.setattr(native.asyncio, "create_subprocess_exec", fake_spawn)
    monkeypatch.setattr(native, "install", fail_install)
    await native.mac_dialog(tmp_path, removing=False)

    scripts = [command[2] for command in calls if command[0] == "/usr/bin/osascript"]
    assert len(scripts) == 2
    assert 'buttons {"Cancel", "GPU guide", "Install"}' in scripts[0]
    assert 'default button "Install"' in scripts[0]
    assert 'buttons {"Cancel", "GPU guide", "Retry"}' in scripts[1]
    assert 'default button "Retry"' in scripts[1]


@pytest.mark.asyncio
async def test_macos_gpu_guide_opens_the_page_and_asks_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from installer.unix import native

    calls: list[list[str]] = []
    answers = iter(["button returned:GPU guide", "button returned:Cancel"])

    async def fake_execute(command: list[str], output: Callable[[str], None]) -> str:
        del output
        calls.append(command)
        if command[0] == "/usr/bin/open":
            return ""
        return next(answers)

    monkeypatch.setattr(native, "execute", fake_execute)
    await native.mac_dialog(tmp_path, removing=False)
    assert calls[1] == ["/usr/bin/open", GPU_SETUP_GUIDE_URL]
    assert len([command for command in calls if command[0] == "/usr/bin/osascript"]) == 2


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_uninstall_entry_runs_after_tool_python_disappears(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, platform: str
) -> None:
    import shlex
    import shutil
    import subprocess
    import sys

    from installer.unix import native

    retained = str(Path(getattr(sys, "_base_executable", sys.executable)).resolve())
    tool = tmp_path / "tools/pdomain-ocr-simple-gui"
    command = tool / "bin/pdomain-ocr-simple-gui-desktop"
    command.parent.mkdir(parents=True)
    _ = command.write_text("#!/bin/sh\nexit 0\n")
    command.chmod(0o755)
    tool_python = tool / "bin/python"
    tool_python.symlink_to(retained)
    marker = tmp_path / "retried"
    wrapper = tmp_path / "native.py"
    _ = wrapper.write_text(
        "from pathlib import Path\nPath(" + repr(str(marker)) + ').write_text("retry works")\n'
    )
    with monkeypatch.context() as patch:
        patch.setattr(sys, "platform", platform)
        patch.setattr(sys, "executable", str(tool_python))
        patch.setattr(sys, "prefix", str(tool))
        patch.setattr(sys, "_base_executable", retained)
        patch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
        entries = native.install_entries(tmp_path, command, wrapper)
    removal = entries[1]
    if platform == "darwin":
        launcher = ["/bin/sh", str(removal / "Contents/MacOS/launch")]
        launch_script = (removal / "Contents/MacOS/launch").read_text()
        assert retained in launch_script
        assert "sysctl.proc_translated" in launch_script
        assert "/usr/bin/arch -arm64 /bin/sh" in launch_script
    else:
        launcher = shlex.split(
            next(line[5:] for line in removal.read_text().splitlines() if line.startswith("Exec="))
        )
        assert launcher[0] == retained
    shutil.rmtree(tool)
    _ = subprocess.run(launcher, check=True, capture_output=True)
    assert marker.read_text() == "retry works"


@pytest.mark.asyncio
async def test_macos_confirmation_errors_are_not_treated_as_cancel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from installer.unix import native

    async def failed(command: list[str], output: Callable[[str], None]) -> str:
        del command, output
        raise native.NativeCommandError(1, "Not authorized to send Apple events. (-1743)")

    monkeypatch.setattr(native, "execute", failed)
    with pytest.raises(native.NativeCommandError, match="-1743"):
        await native.mac_dialog(tmp_path, removing=True)


def test_uninstall_launcher_rejects_interpreter_inside_tool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys

    from installer.unix import native

    interpreter = tmp_path / "tool/bin/python"
    interpreter.parent.mkdir(parents=True)
    _ = interpreter.write_text("#!/bin/sh\nexit 0\n")
    interpreter.chmod(0o755)
    monkeypatch.setattr(sys, "_base_executable", str(interpreter))
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "tool"))
    with pytest.raises(ValueError, match="outside the removable tool environment"):
        _ = native.retained_base_python()


def test_apprun_rejects_unsupported_python_before_import(tmp_path: Path) -> None:
    import os
    import subprocess

    binaries = tmp_path / "bin"
    binaries.mkdir()
    python = binaries / "python3"
    _ = python.write_text("#!/bin/sh\nexit 1\n")
    python.chmod(0o755)
    notify = binaries / "notify-send"
    _ = notify.write_text("#!/bin/sh\nexit 0\n")
    notify.chmod(0o755)
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        ["bash", str(root / "installer/appimage/AppRun"), "--cli", "--dry-run"],
        env={**os.environ, "APPDIR": str(tmp_path), "PATH": str(binaries) + os.pathsep + os.environ["PATH"]},
        text=True,
        capture_output=True,
    )
    assert result.returncode == 1
    assert "Python 3.10+" in result.stderr


def _missing_uv(_command: str) -> None:
    return None


@pytest.mark.parametrize(
    "setting", ["UV_UNMANAGED_INSTALL", "UV_INSTALL_DIR", "XDG_BIN_HOME", "XDG_DATA_HOME"]
)
def test_uv_executable_finds_bootstrap_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, setting: str
) -> None:
    from installer.unix import native

    for key in ("UV_UNMANAGED_INSTALL", "UV_INSTALL_DIR", "XDG_BIN_HOME", "XDG_DATA_HOME"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(shutil, "which", _missing_uv)
    selected = tmp_path / "custom location"
    selected.mkdir()
    monkeypatch.setenv(setting, str(selected))
    executable = (selected / "../bin/uv") if setting == "XDG_DATA_HOME" else selected / "uv"
    executable.parent.mkdir(exist_ok=True)
    _ = executable.write_text("#!/bin/sh\nexit 0\n")
    executable.chmod(0o755)
    assert Path(native.uv_executable()).resolve() == executable.resolve()


def test_uv_executable_does_not_accept_nonexecutable_bootstrap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from installer.unix import native

    monkeypatch.setattr(shutil, "which", _missing_uv)
    monkeypatch.delenv("UV_UNMANAGED_INSTALL", raising=False)
    monkeypatch.setenv("UV_INSTALL_DIR", str(tmp_path))
    _ = (tmp_path / "uv").write_text("not executable")
    with pytest.raises(FileNotFoundError):
        _ = native.uv_executable()


@pytest.mark.asyncio
@pytest.mark.parametrize("dangling", [False, True])
async def test_uninstall_keeps_controls_when_uv_reports_success_but_tool_remains(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dangling: bool
) -> None:
    import json

    from installer.unix import native

    data = tmp_path / "data"
    owned = data / native.APP
    wrapper = owned / "native/native.py"
    wrapper.parent.mkdir(parents=True)
    _ = wrapper.write_text("owned wrapper")
    tools = tmp_path / "tools"
    environment = tools / native.APP
    tools.mkdir()
    if dangling:
        environment.symlink_to(tmp_path / "absent-target", target_is_directory=True)
    else:
        environment.mkdir()
    manifest = owned / "installation-manifest.json"
    _ = manifest.write_text(
        json.dumps(
            {
                "uv_tool_dir": str(tools),
                "uv_tool_bin_dir": str(tmp_path / "bin"),
                "owned_paths": [str(wrapper)],
            }
        )
    )
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    monkeypatch.setattr(native, "uv_executable", lambda: "/fake/uv")
    finalized = False

    async def execute(command: list[str], output: Callable[[str], None]) -> str:
        nonlocal finalized
        del output
        if "--prepare" in command:
            return json.dumps(
                {
                    "prepared": True,
                    "base_python": "/base/python",
                    "finalize_script": "/private/helper.py",
                    "plan_path": "/private/plan.json",
                }
            )
        if "--execute-plan" in command:
            finalized = True
        return "{}"

    monkeypatch.setattr(native, "execute", execute)
    with pytest.raises(RuntimeError, match="tool environment"):
        await native.uninstall(lambda _: None)
    assert environment.is_symlink() if dangling else environment.is_dir()
    assert manifest.is_file()
    assert wrapper.is_file()
    assert not finalized
    saved = native.decode_object((owned / "native/removal-state.json").read_text())
    assert saved.get("tool_removed") is not True


@pytest.mark.parametrize("fault", ["fsync", "replace"])
def test_removal_state_interruption_keeps_previous_recovery_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    from installer.unix import native

    path = tmp_path / "removal-state.json"
    previous = '{"prepared": true, "plan_path": "/retained/plan.json"}'
    _ = path.write_text(previous)

    def interrupt(*_arguments: object) -> None:
        raise OSError("interrupted state publication")

    monkeypatch.setattr(os, fault, interrupt)
    with pytest.raises(OSError, match="interrupted state publication"):
        native.save_removal_state(path, {"prepared": True, "tool_removed": True})
    assert path.read_text() == previous
    assert not tuple(tmp_path.glob(".removal-state.json.*"))


@pytest.mark.asyncio
async def test_machine_query_keeps_stderr_out_of_stdout_and_retains_errors() -> None:
    from installer.unix import native

    assert await native.execute(["/bin/sh", "-c", "echo /path; echo warning >&2"], None) == "/path\n"
    with pytest.raises(native.NativeCommandError, match="probe failed"):
        _ = await native.execute(["/bin/sh", "-c", "echo 'probe failed' >&2; exit 1"], None)


@pytest.mark.asyncio
async def test_dependency_receipt_preserves_ownership_for_the_same_files_on_reinstall(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from installer.unix import native

    uv = tmp_path / "uv"
    uv.touch()
    root = tmp_path / "managed"
    root.mkdir()
    python = root / "python3.13"
    python.touch()
    ownership = tmp_path / "ownership"
    ownership.mkdir()
    _ = (ownership / "uv-created").write_text(str(uv))
    _ = (ownership / "python-before.json").write_text("[]")
    monkeypatch.chdir(tmp_path)

    async def query(command: list[str], output: Callable[[str], None] | None) -> str:
        del output
        if "list" in command:
            return json.dumps(
                [{"key": "cpython-3.13.2-linux-x86_64-gnu", "path": str(python.relative_to(tmp_path))}]
            )
        if "dir" in command:
            return str(root)
        return str(python)

    monkeypatch.setattr(native, "execute", query)
    first = await native._record_components(str(uv), tmp_path, {}, ownership)
    assert isinstance(first["uv"], dict)
    assert isinstance(first["python"], dict)
    assert first["uv"]["installed_by_app"] is True
    assert first["python"]["installed_by_app"] is True
    assert await native._record_components(str(uv), tmp_path, first, None) == first
    _ = python.write_text("replacement")
    after = await native._record_components(str(uv), tmp_path, first, None)
    assert isinstance(after["python"], dict)
    assert after["python"]["installed_by_app"] is False


@pytest.mark.asyncio
async def test_shared_components_remain_when_other_uv_tool_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from installer.unix import native

    tools = tmp_path / "tools"
    (tools / "other-app").mkdir(parents=True)
    monkeypatch.setattr(native, "uv_executable", lambda: pytest.fail("Unexpected uv call"))
    messages: list[str] = []
    await native._remove_dependencies({}, tools, frozenset({"uv", "python", "uv_cache"}), messages.append)
    assert any("another tool is installed" in message for message in messages)


@pytest.mark.asyncio
async def test_preexisting_uv_and_python_remain_even_when_selected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from installer.unix import native

    uv = tmp_path / "uv"
    uv.touch(mode=0o755)
    python = tmp_path / "python"
    python.touch()
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(native, "uv_executable", lambda: str(uv))

    async def unexpected_command(command: list[str], output: Callable[[str], None] | None) -> str:
        del output
        pytest.fail(f"Unexpected preexisting runtime command: {command}")

    monkeypatch.setattr(native, "execute", unexpected_command)
    manifest: dict[str, native.JSONValue] = {
        "components": {
            key: {"path": str(path), "identity": native._file_identity(path), "installed_by_app": False}
            for key, path in (("uv", uv), ("python", python))
        }
    }
    messages: list[str] = []
    await native._remove_dependencies(
        manifest, tmp_path / "tools", frozenset({"uv", "python"}), messages.append
    )
    assert uv.is_file()
    assert python.is_file()
    assert len(messages) == 2
    assert all("could not verify ownership" in message for message in messages)


@pytest.mark.asyncio
@pytest.mark.parametrize("shared", [False, True])
async def test_native_preview_offers_only_owned_uv_and_python_when_tools_are_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shared: bool
) -> None:
    import json

    from installer.unix import native

    uv = tmp_path / "uv"
    uv.touch(mode=0o755)
    uvx = tmp_path / "uvx"
    uvx.touch()
    key = "cpython-3.13.14-macos-aarch64-none"
    root = tmp_path / "python"
    managed_python = root / key / "bin/python3"
    managed_python.parent.mkdir(parents=True)
    managed_python.touch()
    tools = tmp_path / "tools"
    tools.mkdir()
    if shared:
        (tools / "pdomain-ocr-cli").mkdir()
    cache = tmp_path / "cache"

    async def query(command: list[str], output: Callable[[str], None] | None) -> str:
        del output
        assert command[0] == str(uv)
        if command[1:3] == ["python", "list"]:
            return json.dumps([{"key": key, "path": str(managed_python)}])
        if command[1:3] == ["python", "dir"]:
            return str(root)
        if command[1:3] == ["cache", "dir"]:
            return str(cache)
        pytest.fail(f"Unexpected read command {command}")

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(native, "execute", query)
    monkeypatch.setattr(native, "uv_executable", lambda: pytest.fail("Expected the receipt's uv"))
    manifest: dict[str, native.JSONValue] = {
        "components": {
            "uv": {"path": str(uv), "identity": native._file_identity(uv), "installed_by_app": True},
            "uvx": {"path": str(uvx), "identity": native._file_identity(uvx), "installed_by_app": False},
            "python": {
                "path": str(managed_python),
                "identity": native._file_identity(managed_python),
                "key": key,
                "root": str(root),
                "installed_by_app": True,
            },
        }
    }
    messages: list[str] = []
    await native._show_dependency_removal_preview(manifest, tools, messages.append)
    preview = "".join(messages)
    assert f"Retained shared uv cache: {cache}" in preview
    assert ("OCR_SETUP_REMOVE_OPTION uv" in preview) is not shared
    assert ("OCR_SETUP_REMOVE_OPTION python" in preview) is not shared
    if not shared:
        assert f"Managed Python (optional): {root / key}" in preview
        assert f"uv (optional): {uv}" in preview
    assert "uvx (with uv)" not in preview

    await native._remove_dependencies(manifest, tools, frozenset({"uv"}), messages.append)
    assert uv.is_file() is shared
    assert uvx.is_file()
    assert managed_python.is_file()


@pytest.mark.parametrize("kind", ["empty-lock", "symlink", "directory", "nonempty", "unknown"])
def test_shared_tool_detection_ignores_only_the_empty_cli_lock(tmp_path: Path, kind: str) -> None:
    from installer.unix import native

    lock = tmp_path / ".pdomain-ocr-cli.in-use.lock"
    if kind == "empty-lock":
        lock.touch()
    elif kind == "symlink":
        lock.symlink_to(tmp_path / "missing")
    elif kind == "directory":
        lock.mkdir()
    elif kind == "nonempty":
        _ = lock.write_text("not the regular empty marker")
    else:
        (tmp_path / ".unknown.lock").touch()
    assert native._other_uv_tools(tmp_path) is (kind != "empty-lock")


def test_remove_data_preserves_unselected_model_cache_below_data_root(tmp_path: Path) -> None:
    from installer.unix import native

    data = tmp_path / "data"
    models = data / "cache" / "models"
    models.mkdir(parents=True)
    model = models / "snapshot"
    model.touch()
    (data / "project").touch()
    (data / "cache" / "other").mkdir()

    native._remove_prepared_paths([data], lambda _: None, retained=(models,))
    assert model.is_file()
    assert not (data / "project").exists()
    assert not (data / "cache" / "other").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", ["darwin", "linux"])
@pytest.mark.parametrize("prepared_inventory", [False, True])
async def test_legacy_model_consent_never_deletes_untracked_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, platform: str, prepared_inventory: bool
) -> None:
    from installer.unix import native

    manifest = tmp_path / "installation-manifest.json"
    state = tmp_path / "native/removal-state.json"
    state.parent.mkdir()
    data = tmp_path / "data"
    hub = data / "huggingface/hub"
    legacy = hub / "models--pdomain--pdomain-ocr-models"
    shared = hub / "models--other--shared-model"
    for model in (legacy, shared):
        model.mkdir(parents=True)
        _ = (model / "weights").write_text("keep")
    project = data / "project"
    project.touch()
    native.save_removal_state(
        manifest, {"uv_tool_dir": str(tmp_path / "tools"), "uv_tool_bin_dir": str(tmp_path / "bin")}
    )
    saved: dict[str, native.JSONValue] = {
        "prepared": True,
        "tool_removed": True,
        "finalizer_completed": True,
        "base_python": "/base/python",
        "finalize_script": "/private/finalize.py",
        "plan_path": "/private/plan.json",
        "data_paths": [str(data)],
        "model_paths": [str(legacy)],
    }
    if prepared_inventory:
        saved["retained_model_paths"] = [str(hub)]
    native.save_removal_state(state, saved)
    monkeypatch.setattr(native, "installation_manifest", lambda: manifest)
    monkeypatch.setattr(sys, "platform", platform)
    output: list[str] = []

    await native.uninstall(output.append, components=frozenset({"models", "data"}))

    assert (legacy / "weights").read_text() == "keep"
    assert (shared / "weights").read_text() == "keep"
    assert project.exists() is (not prepared_inventory)
    assert any("Kept OCR models" in line for line in output)


@pytest.mark.parametrize("source", ["installer", "runtime"])
def test_registry_model_cleanup_only_removes_exact_unshared_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    from pdomain_ops.suite.components import ComponentRegistry
    from pdomain_ops.suite.model_components import ModelCacheEntry

    from installer.unix.shared_cleanup import SharedCleanup
    from pdomain_ocr_simple_gui.constants import APP_ID

    home = tmp_path / "home"
    tools = home / ".local/share/uv/tools"
    tools.mkdir(parents=True)
    bin_dir = home / ".local/bin"
    hub = home / "model-cache"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local/share"))
    monkeypatch.setenv("PD_SUITE_DATA_DIR", str(home / "suite"))
    monkeypatch.setenv("HF_HUB_CACHE", str(hub))
    monkeypatch.setenv("PD_OCR_SIMPLE_GUI_CONFIG_ROOT", str(home / "settings"))
    exact, shared, changed, untracked = (
        ModelCacheEntry(hub, "owner/models", "d" * 40, f"{name}.pt")
        for name in ("exact", "shared", "changed", "untracked")
    )
    exact.path.parent.mkdir(parents=True)
    registry = ComponentRegistry()
    for entry in (exact, shared, changed):
        _ = registry.acquire(
            "model",
            entry.identity,
            APP_ID,
            source,
            probe=entry.fingerprint,
            install=lambda file=entry.path: file.write_bytes(b"managed"),
        )
    _ = registry.acquire("model", shared.identity, "pdomain-ocr-cli", "runtime", probe=shared.fingerprint)
    _ = changed.path.write_bytes(b"replaced model")
    _ = untracked.path.write_bytes(b"untracked model")
    cleanup = SharedCleanup(bin_dir / "uv", tools, bin_dir)

    assert cleanup._siblings_safe(departing_tool=APP_ID)
    consent, paths = cleanup.preview()["models"]
    assert paths == (str(exact.path),)
    cleanup.prepare({"models": consent})()

    assert not exact.path.exists()
    assert shared.path.read_bytes() == b"managed"
    assert changed.path.read_bytes() == b"replaced model"
    assert untracked.path.read_bytes() == b"untracked model"


@pytest.mark.asyncio
@pytest.mark.parametrize("clean_cache", [False, True])
async def test_selected_managed_python_uses_exact_inventory_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clean_cache: bool
) -> None:
    import json

    from installer.unix import native

    uv = tmp_path / "uv"
    uv.touch()
    python_root = tmp_path / "managed"
    python_root.mkdir()
    python = python_root / "python3.13"
    python.touch()
    key = "cpython-3.13.14-linux-x86_64-gnu"
    cache = tmp_path / ".cache/uv"
    commands: list[list[str]] = []

    async def query(command: list[str], output: Callable[[str], None] | None) -> str:
        del output
        commands.append(command)
        if "list" in command:
            return json.dumps([{"key": key, "path": str(python)}])
        if command[1:3] == ["cache", "dir"]:
            return str(cache)
        return str(python_root) if "dir" in command else ""

    monkeypatch.setattr(native, "uv_executable", lambda: str(uv))
    monkeypatch.setattr(native, "execute", query)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    manifest: dict[str, native.JSONValue] = {
        "components": {
            "python": {
                "path": str(python),
                "identity": native._file_identity(python),
                "key": key,
                "root": str(python_root),
                "installed_by_app": True,
            }
        }
    }
    components = frozenset({"python", "uv_cache"} if clean_cache else {"python"})
    await native._remove_dependencies(manifest, tmp_path / "tools", components, lambda _: None)
    expected = [[str(uv), "python", "uninstall", "--install-dir", str(python_root), "--", key]]
    if clean_cache:
        expected.extend([[str(uv), "cache", "dir"], [str(uv), "cache", "clean", "--cache-dir", str(cache)]])
    assert commands[-len(expected) :] == expected


def test_macos_appkit_bundle_records_launcher_and_retained_uninstaller(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import plistlib

    command = tmp_path / "pdomain-ocr-simple-gui-desktop"
    command.touch(mode=0o755)
    wrapper = tmp_path / "native.py"
    window = tmp_path / "OCRWindow"
    setup = tmp_path / "Setup"
    _ = window.write_bytes(b"native OCR window")
    _ = setup.write_bytes(b"native removal window")
    window.chmod(0o755)
    setup.chmod(0o755)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr("installer.unix.native.retained_base_python", lambda: "/owned/base/python")

    application, removal = install_entries(
        tmp_path, command, wrapper, mac_setup_executable=setup, mac_window_executable=window
    )
    read_plist: Callable[..., dict[str, object]] = plistlib.load
    with (application / "Contents/Info.plist").open("rb") as stream:
        assert read_plist(stream)["OCRDesktopCommand"] == [str(command)]
    with (removal / "Contents/Info.plist").open("rb") as stream:
        assert read_plist(stream)["OCRRemovalCommand"] == ["/owned/base/python", str(wrapper)]
    assert (application / "Contents/MacOS/launch").read_bytes() == window.read_bytes()
    assert (removal / "Contents/MacOS/launch").read_bytes() == setup.read_bytes()


def test_macos_window_cleanup_keeps_data_used_by_another_installation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from installer.unix.native import _mac_window_data

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    app_name = "OCR Simple GUI.app"
    user_app = tmp_path / "Applications" / app_name
    system_app = Path("/Applications") / app_name
    web_store = tmp_path / "Library/WebKit/org.pdomain.ocr-simple-gui"
    existing = {user_app, web_store}
    monkeypatch.setattr("installer.unix.native._entry_present", existing.__contains__)
    assert _mac_window_data({"desktop_entries": [str(user_app)]}) == ([web_store], [])
    existing.add(system_app)
    assert _mac_window_data({"desktop_entries": [str(user_app)]}) == ([], [web_store])
    assert _mac_window_data({"desktop_entries": [str(user_app), str(system_app)]}) == ([web_store], [])


def test_macos_claims_only_recorded_tools_and_releases_after_uv_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("pdomain_ops.suite.python_components")
    from pdomain_ops.suite.component_files import ComponentFile
    from pdomain_ops.suite.components import ComponentRegistry
    from pdomain_ops.suite.python_components import ManagedPython

    from installer.unix.native import APP, NativeCommandError, claim_shared_tools, release_shared_tools

    monkeypatch.setenv("PD_SUITE_DATA_DIR", str(tmp_path / "suite"))
    tool_dir = tmp_path / "tools"
    monkeypatch.setenv("UV_TOOL_DIR", str(tool_dir))
    registry = ComponentRegistry()
    uv = tmp_path / "uv"
    uv_file = ComponentFile(uv)
    root = tmp_path / "python"
    key = "cpython-3.13.18-macos-aarch64-none"
    base = root / key / "bin/python3.13"
    base.parent.mkdir(parents=True)
    base.touch()
    monkeypatch.setattr("installer.unix.native.retained_base_python", lambda: str(base))
    failure = tmp_path / "fail-uv"
    failure.touch()
    keep_environment = tmp_path / "keep-tool"
    environment = tool_dir / APP
    cli = "pdomain-ocr-cli"
    untracked_uv = tmp_path / "untracked-uv"
    untracked_uv.touch()
    claim_shared_tools(untracked_uv, root)
    assert registry.list() == ()

    def install_uv() -> None:
        _ = uv.write_text(
            f"#!/bin/sh\n"
            f"if [ -e '{failure}' ]; then exit 1; fi\n"
            f"if [ ! -e '{keep_environment}' ]; then rmdir '{environment}'; fi\n"
        )
        uv.chmod(0o755)

    assert registry.acquire(
        "uv", uv_file.identity, cli, "installer", probe=uv_file.fingerprint, install=install_uv
    )
    claim_shared_tools(uv, root)
    assert [(row.kind, set(row.claims)) for row in registry.list()] == [("uv", {cli, APP})]

    _ = (root / key).rename(tmp_path / "preexisting-python")
    python = ManagedPython(root, key, base)

    def install_python() -> None:
        base.parent.mkdir(parents=True)
        base.touch()

    assert registry.acquire(
        "python", python.identity, cli, "installer", probe=python.fingerprint, install=install_python
    )
    claim_shared_tools(uv, root)
    assert all(set(row.claims) == {cli, APP} for row in registry.list())

    with pytest.raises(NativeCommandError):
        release_shared_tools(uv)
    assert all(set(row.claims) == {cli, APP} for row in registry.list())

    failure.unlink()
    environment.mkdir(parents=True)
    keep_environment.touch()
    with pytest.raises(RuntimeError, match="remains after uv removal"):
        release_shared_tools(uv)
    assert all(set(row.claims) == {cli, APP} for row in registry.list())
    keep_environment.unlink()
    release_shared_tools(uv)
    assert not environment.exists()
    assert all(row.claims == (cli,) for row in registry.list())
    assert uv.exists() and base.exists()


def test_registry_cleanup_runs_after_tool_removal_and_finalizer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from installer.unix import native

    tool_dir = tmp_path / "tools"
    environment = tool_dir / native.APP
    environment.mkdir(parents=True)
    monkeypatch.setenv("UV_TOOL_DIR", str(tool_dir))
    state = tmp_path / "removal-state.json"
    native.save_removal_state(
        state,
        {
            "base_python": str(tmp_path / "python"),
            "finalize_script": str(tmp_path / "finalizer"),
            "plan_path": str(tmp_path / "plan"),
        },
    )
    events: list[str] = []

    async def execute(command: list[str], _output: Callable[[str], None] | None) -> str:
        if command[1:3] == ["tool", "uninstall"]:
            events.append("uv")
            environment.rmdir()
        else:
            assert not environment.exists()
            events.append("finalizer")
        return ""

    class Registry:
        def release(
            self, app: str, *, uninstall: Callable[[], object], cleanup: Callable[[], object]
        ) -> None:
            assert app == native.APP
            _ = uninstall()
            _ = cleanup()
            events.append("release")

    class Cleanup:
        registry = Registry()
        scope_safe = True

        def prepare(self, tokens: dict[str, str]) -> Callable[[], None]:
            assert tokens == {"python": "accepted-token"}
            events.append("validate")
            return self.remove

        def remove(self) -> None:
            assert native.decode_object(state.read_text())["finalizer_completed"] is True
            events.append("python")

    monkeypatch.setattr(native, "execute", execute)
    monkeypatch.setattr(native, "_shared_cleanup", lambda _uv: Cleanup())
    native.release_shared_tools(tmp_path / "uv", {"python": "accepted-token"}, state)
    assert events == ["validate", "uv", "finalizer", "python", "release"]


@pytest.mark.asyncio
async def test_shared_cleanup_preview_lists_exact_options_without_legacy_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from installer.unix import native

    tool_dir = tmp_path / "tools"
    bin_dir = tmp_path / "bin"
    python = tool_dir / native.APP / "bin/python"
    python.parent.mkdir(parents=True)
    python.touch()
    manifest = tmp_path / "installation-manifest.json"
    native.save_removal_state(manifest, {"uv_tool_dir": str(tool_dir), "uv_tool_bin_dir": str(bin_dir)})
    monkeypatch.setattr(native, "installation_manifest", lambda: manifest)
    monkeypatch.setattr(native, "_installed_uv", lambda _manifest: str(bin_dir / "uv"))
    monkeypatch.setattr(sys, "platform", "darwin")
    token = "a" * 64

    async def execute(command: list[str], _output: Callable[[str], None] | None) -> str:
        if "--registry-paths" in command:
            return '{"paths":[],"exact_cleanup":true}'
        if "--registry-preview" in command:
            assert os.environ["UV_TOOL_DIR"] == str(tool_dir)
            assert os.environ["UV_TOOL_BIN_DIR"] == str(bin_dir)
            return f'{{"enabled":true,"options":{{"uv":["{token}",["/user/bin/uv"]]}}}}'
        return '{"data_paths":[],"model_paths":[],"skipped_data_paths":[]}'

    monkeypatch.setattr(native, "execute", execute)
    monkeypatch.setenv("UV_TOOL_DIR", str(tmp_path))
    monkeypatch.setenv("UV_TOOL_BIN_DIR", str(tmp_path))
    await native.show_removal_preview()
    preview = capsys.readouterr().out
    assert f"OCR_SETUP_REGISTRY_TOKEN uv {token}" in preview
    assert "/user/bin/uv" in preview
    assert "OCR_SETUP_REMOVE_OPTION" not in preview


def test_failed_finalizer_keeps_registry_claims_and_consent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("pdomain_ops.suite.components")
    from pdomain_ops.suite.components import ComponentRegistry

    from installer.unix import native

    registry = ComponentRegistry(tmp_path / "registry.json")
    dependency = tmp_path / "uv"
    assert registry.acquire(
        "uv",
        str(dependency),
        native.APP,
        "installer",
        probe=lambda: "test-fingerprint" if dependency.exists() else None,
        install=dependency.touch,
    )
    tool_dir = tmp_path / "tools"
    environment = tool_dir / native.APP
    environment.mkdir(parents=True)
    monkeypatch.setenv("UV_TOOL_DIR", str(tool_dir))
    state = tmp_path / "removal-state.json"
    native.save_removal_state(
        state,
        {
            "base_python": str(tmp_path / "python"),
            "finalize_script": str(tmp_path / "finalizer"),
            "plan_path": str(tmp_path / "plan"),
        },
    )
    tokens = {"uv": "accepted-token"}

    async def execute(command: list[str], _output: Callable[[str], None] | None) -> str:
        if command[1:3] == ["tool", "uninstall"]:
            environment.rmdir()
            return ""
        raise RuntimeError("finalizer failed")

    class Cleanup:
        scope_safe = True

        def __init__(self) -> None:
            self.registry = registry

        def prepare(self, consent: dict[str, str]) -> Callable[[], None]:
            assert consent == tokens
            return self.remove

        def remove(self) -> None:
            pytest.fail("Dependency cleanup must wait for successful finalization")

    monkeypatch.setattr(native, "execute", execute)
    monkeypatch.setattr(native, "_shared_cleanup", lambda _uv: Cleanup())
    with pytest.raises(RuntimeError, match="finalizer failed"):
        native.release_shared_tools(dependency, tokens, state)
    assert registry.list()[0].claims == (native.APP,)
    assert native.decode_object(state.read_text())["registry_consent"] == tokens
    assert dependency.is_file()
