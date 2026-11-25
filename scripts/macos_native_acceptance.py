"""Exercise the actual macOS installer, application and removal bundles."""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, final
from urllib.parse import urlsplit

from pdomain_ocr_simple_gui.instance import InstanceRecord, request_instance

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

JSONScalar = str | int | float | bool | None
JSONValue = JSONScalar | list["JSONValue"] | dict[str, "JSONValue"]


class AcceptanceError(RuntimeError):
    """A required native observation failed or was unavailable."""


def read_object(path: Path) -> dict[str, JSONValue]:
    decoder: Callable[..., JSONValue] = json.loads
    value = decoder(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise AcceptanceError(f"Expected an object in {path}")
    return value


def load_record(path: Path) -> InstanceRecord:
    return InstanceRecord.model_validate_json(path.read_text(encoding="utf-8"))


def command(argv: list[str], *, timeout: float = 30, env: dict[str, str] | None = None) -> str:
    completed = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False, env=env)
    output = completed.stdout + completed.stderr
    if completed.returncode:
        raise AcceptanceError(f"Command failed (exit {completed.returncode}): {output[-4000:]}")
    return output


def verify_open_environment_support() -> None:
    # open -h uses a nonzero exit status on some macOS versions.
    result = subprocess.run(["/usr/bin/open", "-h"], capture_output=True, text=True, check=False, timeout=10)
    if "--env" not in result.stdout + result.stderr:
        raise AcceptanceError("LaunchServices open lacks --env; cannot enforce isolated CPU acceptance")


def snapshot_files(roots: list[Path]) -> dict[str, str]:
    saved: dict[str, str] = {}
    for root in roots:
        for path in root.rglob("*"):
            if path.is_symlink():
                raise AcceptanceError(f"Unexpected symlink in test data: {path}")
            if path.is_file():
                saved[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
    return saved


def verify_retained(saved: Mapping[str, str]) -> None:
    for name, digest in saved.items():
        path = Path(name)
        if path.is_symlink() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise AcceptanceError(f"Retained file missing or changed: {path}")


def compute_message(config: Mapping[str, JSONValue], torch: Mapping[str, JSONValue]) -> str:
    if config.get("platform") != "darwin" or torch.get("mach") != "arm64":
        raise AcceptanceError("Expected an Apple Silicon macOS application and interpreter")
    available = torch.get("mps_available")
    built = torch.get("mps_built")
    if not isinstance(available, bool) or not isinstance(built, bool) or (available and not built):
        raise AcceptanceError("Installed PyTorch did not report usable compute flags")
    device = "mps" if available else "cpu"
    if config.get("detected_device") != device:
        raise AcceptanceError(f"Expected the application's compute device to be {device}")
    return "Metal (MPS) is available" if available else "OCR Simple GUI detected CPU only"


def run_ocr(repo: Path, output: Path, origin: str) -> dict[str, JSONValue]:
    target = output / "ocr"
    log = command(
        [
            sys.executable,
            str(repo / "scripts/windows_acceptance.py"),
            "--url",
            origin,
            "--headless",
            "--browser-channel",
            "chromium",
            "--fixtures",
            str(repo / "tests/e2e/fixtures/known_good_page.png"),
            "--out-dir",
            str(target),
        ],
        timeout=2400,
    )
    output.mkdir(parents=True, exist_ok=True)
    _ = (output / "ocr-driver.log").write_text(log, encoding="utf-8")
    result = target / "results.json"
    if not result.is_file():
        raise AcceptanceError("OCR acceptance result is missing; exit status alone is insufficient")
    data = read_object(result)
    if data.get("passed") is not True:
        raise AcceptanceError("OCR acceptance did not report PASS")
    return data


@dataclass(frozen=True)
class Configuration:
    repo: Path
    installer: Path
    work: Path
    output: Path
    home: Path = field(default_factory=Path.home)
    window_smoke: bool = False

    @property
    def application(self) -> Path:
        return self.home / "Applications/OCR Simple GUI.app"

    @property
    def uninstaller(self) -> Path:
        return self.home / "Applications/Uninstall OCR Simple GUI.app"

    @property
    def tool(self) -> Path:
        return self.work / "tools/pdomain-ocr-simple-gui"

    @property
    def manifest(self) -> Path:
        return self.work / "xdg/data/pdomain-ocr-simple-gui/installation-manifest.json"

    @property
    def record(self) -> Path:
        return self.work / "state/instance.json"

    def check_fresh_installation(self) -> None:
        for path in (self.application, self.uninstaller, self.tool, self.manifest):
            if path.exists():
                raise AcceptanceError(f"Refusing native test: installation already exists at {path}")


@final
class NativeAcceptance:
    def __init__(self, config: Configuration) -> None:
        self.config = config
        self.checks: dict[str, JSONValue] = {}
        self.environment: dict[str, str] = {}
        self.record: InstanceRecord | None = None
        self.screenshot_number = 0
        self.screenshot_dir: Path

    def screenshot(self, name: str, *, checkpoint: str | None = None) -> None:
        self.screenshot_number += 1
        path = self.screenshot_dir / f"{self.screenshot_number:03d}-{name}.png"
        try:
            _ = command(["/usr/sbin/screencapture", "-x", str(path)])
            if not path.is_file() or path.stat().st_size == 0:
                raise AcceptanceError("screencapture produced no image")
        except (OSError, subprocess.SubprocessError, AcceptanceError) as error:
            self.checks[path.stem] = f"unavailable: {error}"
            if self.config.window_smoke and name in {
                "install-options",
                "install-complete",
                "uninstall-options",
                "uninstall-complete",
            }:
                raise
        else:
            self.checks[path.stem] = str(path.relative_to(self.config.output))

        if checkpoint is not None:
            log_key = f"{path.stem}-log"
            prefix, _, log_text = checkpoint.partition("\n")
            if prefix != "Checkpoint log":
                self.checks[log_key] = "unavailable: no readable text area"
                return
            log_path = path.with_suffix(".txt")
            try:
                _ = log_path.write_text(log_text.removesuffix("\n"), encoding="utf-8")
            except OSError as error:
                self.checks[log_key] = f"unavailable: {error}"
            else:
                self.checks[log_key] = str(log_path.relative_to(self.config.output))

    def required_screenshot(self, name: str) -> None:
        path = self.screenshot_dir / f"{name}.png"
        _ = command(["/usr/sbin/screencapture", "-x", str(path)])
        with path.open("rb") as image:
            header = image.read(24)
        if (
            len(header) != 24
            or header[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
            or 0 in struct.unpack(">II", header[16:24])
        ):
            raise AcceptanceError(f"Screen capture did not produce a valid PNG: {path}")
        _ = command(
            ["/usr/bin/sips", "-s", "format", "jpeg", str(path), "--out", str(path.with_suffix(".jpeg"))]
        )
        path.with_suffix(".jpeg").unlink()
        if name == "screen-capture-preflight":
            path.unlink()
            self.checks[name] = True
        else:
            self.checks[name] = str(path.relative_to(self.config.output))

    def native_control(self, operation: str, *arguments: str, timeout: float = 45) -> str:
        helper = str(self.config.repo / "scripts/macos_native_controls.applescript")
        return command(["/usr/bin/osascript", helper, operation, *arguments], timeout=timeout)

    def control(self, button: str, marker: str, *, name: str, timeout: int = 30) -> None:
        helper = str(self.config.repo / "scripts/macos_native_controls.applescript")
        checkpoint = command(
            ["/usr/bin/osascript", helper, "wait", button, marker, str(timeout)], timeout=timeout + 10
        )
        self.screenshot(name, checkpoint=checkpoint)
        _ = command(["/usr/bin/osascript", helper, "click", button, marker, "5"], timeout=15)

    def capture_progress(self, marker: str, *, name: str, timeout: int) -> None:
        helper = str(self.config.repo / "scripts/macos_native_controls.applescript")
        observation = command(
            ["/usr/bin/osascript", helper, "observe", "", marker, str(timeout)], timeout=timeout + 10
        )
        if observation.startswith("Checkpoint log"):
            self.screenshot(name, checkpoint=observation)
        else:
            self.checks[f"screenshot_{name}"] = observation.strip()

    def open_bundle(self, bundle: Path) -> None:
        argv = ["/usr/bin/open", "-n"]
        for name, value in self.environment.items():
            argv.extend(["--env", f"{name}={value}"])
        _ = command([*argv, str(bundle)], timeout=30)

    def prepare(self) -> None:
        if sys.platform != "darwin":
            raise AcceptanceError("Native macOS acceptance must run on macOS")
        self.config.check_fresh_installation()
        if not self.config.installer.is_dir():
            raise AcceptanceError("The installer bundle must exist")
        if self.config.work.exists() and any(self.config.work.iterdir()):
            raise AcceptanceError("Native test work directory must be empty")
        verify_open_environment_support()
        _ = self.native_control("preflight", timeout=15)
        self.checks["native_gui_preflight"] = True
        if self.config.window_smoke:
            self.required_screenshot("screen-capture-preflight")
        self.config.work.mkdir(parents=True, exist_ok=True)
        self.environment = {
            "UV_TOOL_DIR": str(self.config.work / "tools"),
            "UV_TOOL_BIN_DIR": str(self.config.work / "bin"),
            "UV_PYTHON_INSTALL_DIR": str(self.config.work / "shared-python"),
            "UV_MANAGED_PYTHON": "1",
            "XDG_DATA_HOME": str(self.config.work / "xdg/data"),
            "XDG_CONFIG_HOME": str(self.config.work / "xdg/config"),
            "XDG_CACHE_HOME": str(self.config.work / "xdg/cache"),
            "PD_OCR_SIMPLE_GUI_CONFIG_ROOT": str(self.config.work / "config"),
            "PD_OCR_SIMPLE_GUI_DATA_ROOT": str(self.config.work / "data"),
            "PD_OCR_SIMPLE_GUI_STATE_ROOT": str(self.config.work / "state"),
            "PD_OCR_SIMPLE_GUI_CACHE_ROOT": str(self.config.work / "cache"),
            "PD_SUITE_DATA_DIR": str(self.config.work / "suite"),
            "PDOMAIN_GPU_BACKEND": "" if self.config.window_smoke else "cpu",
            "PGDP_GPU_BACKEND": "",
            "PDOMAIN_OCR_FAKE_DISPATCHER": "",
            "PDOMAIN_API_TOKEN": "",
            "OMP_NUM_THREADS": "2",
            "OPENBLAS_NUM_THREADS": "2",
            "MKL_NUM_THREADS": "2",
            "DOCTR_CACHE_DIR": str(self.config.work / "models/doctr"),
            "HF_HOME": str(self.config.work / "models/huggingface"),
            "TORCH_HOME": str(self.config.work / "models/torch"),
            "UV_CACHE_DIR": str(self.config.work / "uv-cache"),
            "PATH": os.environ["PATH"],
            "UV_NO_MODIFY_PATH": "1",
            "PD_OCR_NATIVE_USER_APPLICATIONS": "1",
        }
        uv = shutil.which("uv")
        if uv is None:
            raise AcceptanceError("The existing-uv acceptance requires uv on PATH")
        _ = command(
            [uv, "python", "install", "3.13"],
            env={**os.environ, **self.environment},
            timeout=600,
        )

    def install(self) -> None:
        self.open_bundle(self.config.installer)
        self.control("Cancel", "Install OCR Simple GUI", name="install-cancel")
        time.sleep(1)
        self.config.check_fresh_installation()
        self.checks["native_install_cancel"] = True
        self.open_bundle(self.config.installer)
        if self.config.window_smoke:
            _ = self.native_control("wait", "Install", "Install OCR Simple GUI", "30")
            _ = self.native_control("disable-setup-option", "Download DocTR", "20")
            _ = self.native_control("disable-setup-option", "Automatically check for updates", "20")
        self.control("Install", "Install OCR Simple GUI", name="install-options")
        self.capture_progress("Installing OCR Simple GUI", name="install-progress", timeout=120)
        if not self.config.window_smoke:
            self.capture_progress("Downloading OCR models", name="model-download-progress", timeout=1800)
        self.control("Close", "Installation complete.", name="install-complete", timeout=1800)
        manifest = read_object(self.config.manifest)
        if manifest.get("uv_tool_dir") != str(self.config.work / "tools"):
            raise AcceptanceError("Installer used an unexpected tool directory")
        components = manifest.get("components")
        if not isinstance(components, dict):
            raise AcceptanceError("Installer did not record its dependency ownership")
        for name in ("uv", "python"):
            component = components.get(name)
            if not isinstance(component, dict) or component.get("installed_by_app") is not False:
                raise AcceptanceError(f"Installer claimed ownership of preinstalled {name}")
        self.checks["preexisting_uv_and_python_recorded"] = True
        for path in (self.config.application, self.config.uninstaller, self.config.tool / "bin/python"):
            if not path.exists():
                raise AcceptanceError(f"Installed native control is missing: {path}")
        self.checks["native_gui_install"] = True
        if self.config.window_smoke:
            preferences = read_object(self.config.work / "config/preferences.json").get("app")
            if not isinstance(preferences, dict) or preferences.get("auto_check_updates") is not False:
                raise AcceptanceError("Installer did not save the selected update preference in scratch")
            self.checks["update_preference_saved"] = True

    def wait_for_backend(self) -> InstanceRecord:
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            try:
                record = load_record(self.config.record)
                _ = request_instance(record, "status")
            except (OSError, ValueError):
                time.sleep(0.2)
            else:
                self.record = record
                return record
        raise AcceptanceError("Installed application did not publish a verified ready backend")

    def read_config(self, record: InstanceRecord) -> dict[str, JSONValue]:
        parsed = urlsplit(record.origin)
        if parsed.hostname is None:
            raise AcceptanceError("Missing instance host")
        connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=30)
        try:
            connection.request("GET", "/api/config")
            response = connection.getresponse()
            decoder: Callable[..., JSONValue] = json.loads
            value = decoder(response.read())
            if response.status != 200 or not isinstance(value, dict):
                raise AcceptanceError("Native app did not report a valid /api/config response")
            return value
        finally:
            connection.close()

    def verify_cpu(self, record: InstanceRecord) -> None:
        if self.read_config(record).get("detected_device") != "cpu":
            raise AcceptanceError("Native app did not select CPU; OCR will not run")
        self.checks["native_cpu_selected"] = True

    def verify_native_locations(self) -> None:
        home = self.config.work / "location-probe-home"
        home.mkdir()
        output = self.config.output / "macos-locations.json"
        environment = {
            name: value
            for name, value in os.environ.items()
            if not name.startswith(("PD_OCR_SIMPLE_GUI_", "XDG_"))
        }
        environment["HOME"] = str(home)
        _ = command(
            [
                str(self.config.tool / "bin/python"),
                "-I",
                "-c",
                """
import json
import sys
from pathlib import Path
from pdomain_ocr_simple_gui.locations import get_locations

locations = get_locations()
keys = ("config_root", "data_root", "state_root", "cache_root", "preferences_path")
Path(sys.argv[1]).write_text(json.dumps({key: str(getattr(locations, key)) for key in keys}, indent=2))
""",
                str(output),
            ],
            env=environment,
        )
        support = home / "Library/Application Support/pdomain-ocr-simple-gui"
        expected = {
            "config_root": str(support),
            "data_root": str(support),
            "state_root": str(support),
            "cache_root": str(home / "Library/Caches/pdomain-ocr-simple-gui"),
            "preferences_path": str(support / "preferences.json"),
        }
        if read_object(output) != expected:
            raise AcceptanceError("Installed app did not use the expected macOS Library layout")
        self.checks["default_macos_locations"] = output.name

    def native_window_smoke(self, record: InstanceRecord) -> None:
        report = self.config.output / "macos-compute.json"
        _ = command(
            [
                str(self.config.tool / "bin/python"),
                "-I",
                "-c",
                """
import json
import platform
import sys
from pathlib import Path
import torch

report = {
    "mach": platform.machine(),
    "mps_built": torch.backends.mps.is_built(),
    "mps_available": torch.backends.mps.is_available(),
}
Path(sys.argv[1]).write_text(json.dumps(report, indent=2))
""",
                str(report),
            ],
            timeout=120,
        )
        config = self.read_config(record)
        torch = read_object(report)
        message = compute_message(config, torch)
        _ = report.write_text(
            json.dumps(
                {**torch, "platform": config["platform"], "detected_device": config["detected_device"]},
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        self.checks["native_compute_report"] = report.name
        self.verify_native_locations()

        fixtures = self.config.work / "native-picker-fixtures"
        fixtures.mkdir()
        file_name = "window-fixture.png"
        folder_name = "native-folder"
        _ = shutil.copyfile(self.config.repo / "tests/e2e/fixtures/known_good_page.png", fixtures / file_name)
        (fixtures / folder_name).mkdir()
        _ = self.native_control("assert-app-window", timeout=50)
        self.required_screenshot("01-app-window")
        _ = self.native_control("open-picker", "file", str(fixtures), file_name, folder_name, timeout=75)
        self.required_screenshot("02-file-picker")
        _ = self.native_control("cancel-picker")
        _ = self.native_control("open-picker", "folder", str(fixtures), file_name, folder_name, timeout=75)
        self.required_screenshot("03-folder-picker")
        _ = self.native_control("cancel-picker")
        _ = self.native_control("compute-settings", message, timeout=60)
        self.required_screenshot("04-compute-settings")
        captures = [
            self.screenshot_dir / f"0{index}-{name}.png"
            for index, name in enumerate(
                ("app-window", "file-picker", "folder-picker", "compute-settings"),
                start=1,
            )
        ]
        if len({hashlib.sha256(path.read_bytes()).digest() for path in captures}) != len(captures):
            raise AcceptanceError("Native window screenshots did not show distinct states")

        _ = self.native_control("close-app-window")
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            if not self.config.record.exists():
                try:
                    _ = request_instance(record, "status", timeout=1)
                except OSError:
                    break
            time.sleep(0.2)
        else:
            raise AcceptanceError("Native backend did not exit after the application window closed")
        self.checks["native_window_close_stopped_backend"] = True
        self.record = None

    def lifecycle(self, record: InstanceRecord) -> None:
        def tabs(expected: int) -> None:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                if request_instance(record, "status").live_tabs == expected:
                    return
                time.sleep(0.1)
            raise AcceptanceError(f"Expected {expected} native window leases")

        helper = str(self.config.repo / "scripts/macos_native_controls.applescript")
        tabs(1)
        self.open_bundle(self.config.application)
        tabs(2)
        current = load_record(self.config.record)
        if current.pid != record.pid or current.instance_id != record.instance_id:
            raise AcceptanceError("Second native launch created another backend")
        self.checks["native_relaunch_same_backend"] = True
        _ = command(["/usr/bin/osascript", helper, "close-app-window"])
        tabs(1)
        self.checks["native_two_windows_and_close_one"] = True
        fixture = (self.config.repo / "tests/e2e/fixtures/known_good_page.png").read_bytes()
        boundary = "native-macos-owned-upload"
        body = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="retained-page.png"\r\nContent-Type: image/png\r\n\r\n'.encode()
            + fixture
            + f"\r\n--{boundary}--\r\n".encode()
        )
        parsed = urlsplit(record.origin)
        if parsed.hostname is None:
            raise AcceptanceError("Missing instance host")
        connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=20)
        try:
            connection.putrequest("POST", "/api/uploads")
            connection.putheader("Content-Type", f"multipart/form-data; boundary={boundary}")
            connection.putheader("Content-Length", str(len(body)))
            connection.endheaders()
            split = len(body) // 2
            connection.send(body[:split])
            deadline = time.monotonic() + 10
            while request_instance(record, "status").active_operations < 1:
                if time.monotonic() > deadline:
                    raise AcceptanceError("Upload activity was not reserved")
                time.sleep(0.1)
            _ = command(["/usr/bin/osascript", helper, "close-app-window"])
            tabs(0)
            start = time.monotonic()
            while time.monotonic() - start < 65:
                state = request_instance(record, "status")
                if state.live_tabs or not state.active_operations:
                    raise AcceptanceError("Last-tab shutdown did not preserve the active upload")
                time.sleep(1)
            connection.send(body[split:])
            response = connection.getresponse()
            if response.status != 200:
                raise AcceptanceError("Protected upload failed to complete")
            _ = response.read()
        finally:
            connection.close()
        deadline = time.monotonic() + 40
        while self.config.record.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        if self.config.record.exists():
            raise AcceptanceError("Native backend did not exit after the protected upload finished")
        self.checks["last_tab_upload_deferral_seconds"] = round(time.monotonic() - start, 2)
        self.record = None

    def wait_until_idle(self) -> None:
        """Wait until the open app has no API work. Uninstall refuses while any is active."""
        if self.record is None:
            raise AcceptanceError("No running app to check before uninstall")
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            try:
                status = request_instance(self.record, "status", timeout=5)
            except (OSError, ValueError):
                time.sleep(0.5)
                continue
            if status.accepted and status.active_operations == 0:
                return
            time.sleep(0.5)
        raise AcceptanceError("App still had an active operation when uninstall started")

    def uninstall(self) -> None:
        if self.config.window_smoke:
            data = self.config.work / "data"
            data.mkdir(exist_ok=True)
            _ = (data / "retained-ocr-output.txt").write_text("Test OCR output\n", encoding="utf-8")
        saved = snapshot_files([self.config.work / "data", self.config.work / "config"])
        model_sizes = {
            str(path): path.stat().st_size
            for path in (self.config.work / "models").rglob("*")
            if path.is_file()
        }
        interpreter = (self.config.tool / "bin/python").resolve()
        uv = shutil.which("uv")
        if uv is None:
            raise AcceptanceError("Shared uv was not found before removal")
        self.open_bundle(self.config.application)
        self.record = self.wait_for_backend()
        self.open_bundle(self.config.uninstaller)
        self.control("Cancel", "Remove OCR Simple GUI", name="uninstall-cancel")
        if not self.config.tool.is_dir() or not self.config.manifest.is_file():
            raise AcceptanceError("Cancelled native removal changed the installation")
        self.checks["native_uninstall_cancel"] = True
        self.wait_until_idle()
        self.open_bundle(self.config.uninstaller)
        self.control("Uninstall", "Remove OCR Simple GUI", name="uninstall-options")
        self.capture_progress("Removing OCR Simple GUI", name="uninstall-progress", timeout=15)
        self.control("Close", "Removal complete.", name="uninstall-complete", timeout=180)
        verify_retained(saved)
        for path in (
            self.config.tool,
            self.config.manifest,
            self.config.application,
            self.config.uninstaller,
        ):
            if path.exists():
                raise AcceptanceError(f"Native removal left an owned control: {path}")
        if self.config.record.exists() or not interpreter.is_file() or not Path(uv).is_file():
            raise AcceptanceError("Removal did not stop the backend or retain shared runtimes")
        self.checks["native_gui_uninstall"] = True
        self.checks["retained_files_identical"] = len(saved)
        self.checks["shared_uv_and_python_retained"] = True
        for name, size in model_sizes.items():
            model = Path(name)
            if not model.is_file() or model.stat().st_size != size:
                raise AcceptanceError(f"Retained model cache is missing or changed size: {model}")
        self.checks["retained_model_files_same_size"] = len(model_sizes)
        self.checks["default_removal_preserves_shared_suite"] = (
            self.config.work / "suite/installed.toml"
        ).is_file()
        self.record = None

    def cleanup(self) -> None:
        # Never terminate an installer or kill an arbitrary PID on failure.
        if self.record is not None:
            try:
                result = request_instance(self.record, "quit", confirm_other_tabs=True)
                self.checks["failure_cleanup_graceful_quit"] = result.accepted
            except (OSError, ValueError) as error:
                self.checks["failure_cleanup_graceful_quit"] = str(error)
        launcher_log = self.config.work / "state/launcher.log"
        if launcher_log.is_file():
            _ = shutil.copyfile(launcher_log, self.config.output / "launcher.log")

    def run(self) -> None:
        self.config.output.mkdir(parents=True, exist_ok=True)
        self.screenshot_dir = Path(tempfile.mkdtemp(prefix="screenshots-", dir=self.config.output))
        passed = False
        error_message: str | None = None
        try:
            self.prepare()
            self.install()
            self.open_bundle(self.config.application)
            record = self.wait_for_backend()
            self.checks["native_bundle_launch"] = True
            if self.config.window_smoke:
                self.native_window_smoke(record)
            else:
                self.verify_cpu(record)
                self.checks["real_cpu_ocr"] = run_ocr(self.config.repo, self.config.output, record.origin)
                self.lifecycle(record)
            self.uninstall()
            passed = True
        except Exception as error:
            error_message = str(error)
            self.screenshot("failure")
            raise
        finally:
            self.cleanup()
            _ = (self.config.output / "results.json").write_text(
                json.dumps({"passed": passed, "error": error_message, "checks": self.checks}, indent=2)
                + "\n",
                encoding="utf-8",
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--installer", type=Path, required=True)
    _ = parser.add_argument("--work-dir", type=Path, required=True)
    _ = parser.add_argument("--out-dir", type=Path, default=Path("acceptance-out/native"))
    _ = parser.add_argument(
        "--window-smoke", action="store_true", help="Drive the installed native window without OCR"
    )

    class Arguments(argparse.Namespace):
        installer: Path = Path()
        work_dir: Path = Path()
        out_dir: Path = Path()
        window_smoke: bool = False

    args = parser.parse_args(namespace=Arguments())
    config = Configuration(
        repo=Path(__file__).resolve().parents[1],
        installer=Path(args.installer).resolve(),
        work=Path(args.work_dir).resolve(),
        output=Path(args.out_dir).resolve(),
        window_smoke=args.window_smoke,
    )
    NativeAcceptance(config).run()


if __name__ == "__main__":
    main()
