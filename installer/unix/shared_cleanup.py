"""Preview and remove exact registry components for the macOS GUI uninstaller."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sys
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast, final

from pdomain_ops.suite.component_files import ComponentFile
from pdomain_ops.suite.component_siblings import macos_ocr_sibling_absent, other_uv_tools_absent
from pdomain_ops.suite.components import ComponentProbe, ComponentRegistry
from pdomain_ops.suite.model_components import preview_cached_models
from pdomain_ops.suite.paths import installed_toml_path
from pdomain_ops.suite.python_components import ManagedPython, managed_python_from_executable

if TYPE_CHECKING:
    from collections.abc import Callable

_APP = "pdomain-ocr-simple-gui"
_OCR_INSTALLERS = {_APP, "pdomain-ocr-cli"}
_GROUPS = ("models", "python", "uv")


def record_bootstrapped_tools(uv: Path, managed_root: Path, base: Path, created: set[str]) -> None:
    """Record dependencies verified by the current install's bootstrap receipt."""
    registry = ComponentRegistry()
    entries: list[tuple[str, ComponentFile | ManagedPython]] = [
        ("uv", ComponentFile(path))
        for name, path in (("uv", uv), ("uvx", uv.with_name("uvx")))
        if name in created
    ]
    if "python" in created and (python := managed_python_from_executable(managed_root, base)):
        entries.append(("python", python))
    for kind, entry in entries:
        if (fingerprint := entry.fingerprint()) is not None:
            _ = registry.record_created(
                _APP, "installer", ComponentProbe(kind, entry.identity, entry.fingerprint), fingerprint
            )


async def _execute(arguments: list[str]) -> str:
    process = await asyncio.create_subprocess_exec(
        *arguments, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    try:
        output, errors = await asyncio.wait_for(process.communicate(), timeout=60)
    except TimeoutError:
        process.kill()
        _ = await process.wait()
        raise
    if process.returncode:
        raise RuntimeError(errors.decode(errors="replace"))
    return output.decode().strip()


def _run(arguments: list[str]) -> str:
    return asyncio.run(_execute(arguments))


class _CacheComponent(Protocol):
    @property
    def path(self) -> Path: ...

    @property
    def identity(self) -> str: ...

    def fingerprint(self) -> str | None: ...


@dataclass(frozen=True)
class _Selection:
    kind: str
    component: _CacheComponent
    fingerprint: str
    remove: Callable[[], object]


def _token(selections: tuple[_Selection, ...]) -> str:
    rows = sorted((item.kind, item.component.identity, item.fingerprint) for item in selections)
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


class _ModelCacheConfig(Protocol):
    def apply_saved_model_cache_location(self) -> None: ...
    def effective_model_paths(self) -> dict[str, str]: ...


@final
class SharedCleanup:
    """Bind exact consent to the current GUI installation and shared registry."""

    def __init__(self, uv: Path, tool_dir: Path, bin_dir: Path) -> None:
        self.uv = uv.absolute()
        self.tool_dir = tool_dir.resolve()
        self.bin_dir = bin_dir
        self.home = Path.home().resolve()
        self.default_root = self.home / ".local/share/uv/tools"
        self.scope_safe = self.tool_dir == self.default_root or bool(os.environ.get("PD_SUITE_DATA_DIR"))
        self.registry = ComponentRegistry()

    def _siblings_safe(self, *, departing_tool: str | None = None) -> bool:
        xdg_data = Path(os.environ.get("XDG_DATA_HOME") or self.home / ".local/share")
        return (
            self.scope_safe
            and macos_ocr_sibling_absent(
                _APP,
                home=self.home,
                tool_dir=self.tool_dir,
                bin_dir=self.bin_dir,
                installed_apps=installed_toml_path(),
            )
            and other_uv_tools_absent(
                (self.tool_dir, self.default_root, xdg_data / "uv/tools"), departing_tool=departing_tool
            )
        )

    def _models(self) -> tuple[_Selection, ...]:
        config = cast(
            "_ModelCacheConfig", cast("object", import_module("pdomain_ocr_simple_gui.cache_configuration"))
        )
        try:
            config.apply_saved_model_cache_location()
            cache = Path(config.effective_model_paths()["huggingface"]).absolute()
        except (OSError, RuntimeError, TypeError, ValueError):
            return ()
        known = {
            identity: (kind, fingerprint)
            for kind in ("model", "model-payload")
            for identity, fingerprint in self._known(kind).items()
        }
        selections: list[_Selection] = []
        # Ops orders the preview so snapshot links are removed before their payloads.
        for item in preview_cached_models(self.registry, _APP, cache):
            record = known.get(item.entry.identity)
            if record is not None and record[1] == item.fingerprint:
                selections.append(
                    _Selection(
                        record[0],
                        item.entry,
                        item.fingerprint,
                        lambda item=item: item.entry.remove(item.fingerprint),
                    )
                )
        return tuple(selections)

    def _known(self, kind: str) -> dict[str, str]:
        return {
            record.identity: record.fingerprint
            for record in self.registry.list()
            if record.kind == kind and record.claims == (_APP,) and record.installed_by in _OCR_INSTALLERS
        }

    def _dependencies(self, kind: str) -> tuple[_Selection, ...]:
        known = self._known(kind)
        try:
            uv_in_home = self.uv.resolve().is_relative_to(self.home)
        except (OSError, RuntimeError):
            return ()
        if not uv_in_home or not known:
            return ()
        if kind == "python":
            try:
                directory = _run([str(self.uv), "python", "dir"])
                if not directory or not Path(directory).is_absolute():
                    return ()
                root = Path(directory).resolve()
                if not root.is_relative_to(self.home):
                    return ()
                base_path: object = getattr(sys, "_base_executable", None)
                if not isinstance(base_path, str) or not Path(base_path).is_absolute():
                    return ()
                base = Path(base_path).resolve()
                relative = base.relative_to(root)
                if len(relative.parts) < 2:
                    return ()
                managed = ManagedPython(root, relative.parts[0], base)
                expected = known.get(managed.identity)
                if expected is not None and managed.fingerprint() == expected:
                    return (
                        _Selection(
                            kind, managed, expected, lambda: managed.remove(self.uv, expected, run=_run)
                        ),
                    )
            except (OSError, RuntimeError, ValueError):
                pass
            return ()

        selections: list[_Selection] = []
        for path in (self.uv, self.uv.with_name("uvx")):
            component = ComponentFile(path)
            if not component.path.is_relative_to(self.home):
                continue
            expected = known.get(component.identity)
            if expected is None:
                continue
            try:
                if component.fingerprint() == expected:
                    selections.append(
                        _Selection(
                            kind,
                            component,
                            expected,
                            lambda file=component, consent=expected: file.remove(consent),
                        )
                    )
            except (OSError, ValueError):
                continue
        return tuple(selections)

    def _selections(self, group: str) -> tuple[_Selection, ...]:
        return self._models() if group == "models" else self._dependencies(group)

    def preview(self) -> dict[str, tuple[str, tuple[str, ...]]]:
        """Return the removable paths and consent token for each available option."""
        if not self._siblings_safe(departing_tool=_APP):
            return {}
        result: dict[str, tuple[str, tuple[str, ...]]] = {}
        for group in _GROUPS:
            selected = self._selections(group)
            if selected:
                result[group] = (_token(selected), tuple(str(item.component.path) for item in selected))
        return result

    def prepare(self, tokens: dict[str, str]) -> Callable[[], None]:
        """Validate the preview before uninstall and recheck every file under the lock."""
        if tokens.keys() - set(_GROUPS):
            raise ValueError("Unknown shared cleanup option.")
        if tokens and not self._siblings_safe(departing_tool=_APP):
            raise ValueError("Another installation may use these files. Reopen the uninstall preview.")
        selections: list[_Selection] = []
        for group in _GROUPS:
            if group not in tokens:
                continue
            selected = self._selections(group)
            if not selected or tokens[group] != _token(selected):
                raise ValueError("Shared component ownership changed. Reopen the uninstall preview.")
            selections.extend(selected)

        def cleanup() -> None:
            python_kept = False
            for item in selections:
                if item.kind == "uv" and python_kept:
                    _ = sys.stdout.write(f"Kept {item.component.path} for the retained Python runtime.\n")
                    continue
                try:
                    removed = self.registry.remove(
                        item.kind,
                        item.component.identity,
                        _APP,
                        item.component.fingerprint,
                        item.remove,
                        expected_fingerprint=item.fingerprint,
                        siblings_safe=self._siblings_safe,
                    )
                except (OSError, RuntimeError, ValueError) as exc:
                    _ = sys.stdout.write(f"Could not remove {item.component.path}: {exc}\n")
                    python_kept |= item.kind == "python"
                    continue
                if removed:
                    _ = sys.stdout.write(f"Removed {item.component.path}\n")
                else:
                    python_kept |= item.kind == "python"
                    _ = sys.stdout.write(
                        f"Kept {item.component.path} because its ownership or use changed.\n"
                    )

        return cleanup
