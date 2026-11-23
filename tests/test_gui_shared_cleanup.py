from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable

_APP = "pdomain-ocr-simple-gui"
_CLI = "pdomain-ocr-cli"


class Fixture(NamedTuple):
    preview: Callable[[], dict[str, tuple[str, tuple[str, ...]]]]
    prepare: Callable[[dict[str, str]], Callable[[], None]]
    release: Callable[..., None]
    claim_uv: Callable[[str], object]
    tool: Path
    uv: Path
    uvx: Path
    python: Path
    model: Path
    blob: Path
    unknown: Path
    invocation: Path


@pytest.fixture
def components(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fixture:
    pytest.importorskip("pdomain_ops.suite.component_siblings")
    from pdomain_ops.suite.component_files import ComponentFile
    from pdomain_ops.suite.components import ComponentProbe
    from pdomain_ops.suite.model_components import ModelCacheEntry
    from pdomain_ops.suite.python_components import ManagedPython

    from installer.unix.shared_cleanup import SharedCleanup

    monkeypatch.setenv("PD_SUITE_DATA_DIR", str(tmp_path / "suite"))
    monkeypatch.setenv("PD_OCR_SIMPLE_GUI_CONFIG_ROOT", str(tmp_path / "gui-config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", lambda: home)
    tool_dir = tmp_path / "tools"
    tool = tool_dir / _APP
    tool.mkdir(parents=True)
    bin_dir = home / "bin"
    bin_dir.mkdir(parents=True)
    uv = bin_dir / "uv"
    uvx = bin_dir / "uvx"
    managed_root = home / "python"
    build = "cpython-3.13.18-macos-aarch64-none"
    python = managed_root / build
    base = python / "bin/python3.13"
    base.parent.mkdir(parents=True)
    base.touch()
    monkeypatch.setattr(sys, "_base_executable", str(base))
    invocation = tmp_path / "invocation"
    uv.write_text(
        "#!/bin/sh\n"
        f"if [ \"$*\" = 'python dir' ]; then printf '%s\\n' '{managed_root}'; exit; fi\n"
        f"[ \"$*\" = '--offline python uninstall --install-dir {managed_root} {build}' ] || exit 3\n"
        f"printf '%s\\n' 'python before uv' > '{invocation}'\n"
        f"unlink '{base}' && rmdir '{base.parent}' '{python}'\n"
    )
    uv.chmod(0o755)
    uvx.touch()
    cache = tmp_path / "cache"
    monkeypatch.setenv("HF_HUB_CACHE", str(cache))
    entry = ModelCacheEntry(cache, "pdomain/pdomain-ocr-models", "a" * 40, "detection/model.pt")
    entry.path.parent.mkdir(parents=True)
    blob = cache / "models--pdomain--pdomain-ocr-models" / "blobs" / "content"
    blob.parent.mkdir()
    blob.write_text("model")
    entry.path.symlink_to(blob)

    unknown = entry.path.with_name("unknown.pt")
    unknown.touch()
    cleanup = SharedCleanup(uv, tool_dir, bin_dir)
    uv_entry = ComponentFile(uv)
    for kind, item in (
        ("uv", uv_entry),
        ("uv", ComponentFile(uvx)),
        ("python", ManagedPython(managed_root, build, base)),
        ("model", entry),
    ):
        fingerprint = item.fingerprint()
        assert fingerprint
        assert cleanup.registry.record_created(
            _APP, "installer", ComponentProbe(kind, item.identity, item.fingerprint), fingerprint
        )

    def claim_uv(app: str) -> object:
        return cleanup.registry.acquire("uv", uv_entry.identity, app, "installer", probe=uv_entry.fingerprint)

    return Fixture(
        cleanup.preview,
        cleanup.prepare,
        cleanup.registry.release,
        claim_uv,
        tool,
        uv,
        uvx,
        python,
        entry.path,
        blob,
        unknown,
        invocation,
    )


def test_previewed_last_gui_removes_exact_files_and_preserves_blobs(components: Fixture) -> None:
    preview = components.preview()
    assert {key: paths for key, (_, paths) in preview.items()} == {
        "models": (str(components.model),),
        "python": (str(components.python),),
        "uv": (str(components.uv), str(components.uvx)),
    }
    cleanup = components.prepare({key: token for key, (token, _) in preview.items()})
    components.release(_APP, uninstall=components.tool.rmdir, cleanup=cleanup)

    assert components.invocation.read_text() == "python before uv\n"
    assert not any(
        path.exists() for path in (components.uv, components.uvx, components.python, components.model)
    )
    assert not components.model.is_symlink()
    assert components.blob.exists()
    assert components.unknown.exists()


def test_model_fingerprint_change_invalidates_preview(components: Fixture) -> None:
    token = components.preview()["models"][0]
    components.blob.write_text("replacement")
    with pytest.raises(ValueError, match="ownership changed"):
        components.prepare({"models": token})
    assert components.model.is_symlink()
    assert components.tool.is_dir()


def test_new_sibling_blocks_cleanup_at_execution(components: Fixture) -> None:
    preview = components.preview()
    cleanup = components.prepare({key: token for key, (token, _) in preview.items()})

    def uninstall() -> None:
        components.tool.rmdir()
        (components.tool.parent / _CLI).mkdir()

    components.release(_APP, uninstall=uninstall, cleanup=cleanup)
    assert all(path.exists() for path in (components.uv, components.uvx, components.python, components.model))
    assert not components.invocation.exists()


def test_uv_claim_appearing_before_uninstall_requires_new_consent(components: Fixture) -> None:
    token = components.preview()["uv"][0]
    assert components.claim_uv(_CLI) is not None
    assert components.preview()["uv"][1] == (str(components.uvx),)
    with pytest.raises(ValueError, match="ownership changed"):
        components.prepare({"uv": token})
    assert components.uv.exists()
    assert components.uvx.exists()


def test_uv_stays_if_selected_python_could_not_be_removed(components: Fixture) -> None:
    preview = components.preview()
    cleanup = components.prepare({key: token for key, (token, _) in preview.items()})

    def uninstall() -> None:
        components.tool.rmdir()
        (components.python / "bin/python3.13").write_text("changed")

    components.release(_APP, uninstall=uninstall, cleanup=cleanup)
    assert components.python.exists()
    assert not components.invocation.exists()
    assert components.uv.exists()
    assert components.uvx.exists()


def test_registry_dependencies_outside_home_are_not_offered(
    components: Fixture, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from installer.unix.shared_cleanup import SharedCleanup

    monkeypatch.setattr(Path, "home", lambda: tmp_path / "different-home")
    cleanup = SharedCleanup(components.uv, components.tool.parent, components.uv.parent)
    assert set(cleanup.preview()) == {"models"}
    assert components.uv.exists()
    assert components.uvx.exists()
    assert components.python.exists()


def test_cli_in_default_uv_root_blocks_custom_gui_cleanup(components: Fixture) -> None:
    (Path.home() / ".local/share/uv/tools" / _CLI).mkdir(parents=True)
    assert components.preview() == {}


def test_bootstrap_records_only_proven_new_dependencies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pdomain_ops.suite.components import ComponentRegistry

    from installer.unix.shared_cleanup import record_bootstrapped_tools

    monkeypatch.setenv("PD_SUITE_DATA_DIR", str(tmp_path / "suite"))
    uv = tmp_path / "uv"
    uvx = uv.with_name("uvx")
    uv.touch()
    uvx.touch()
    root = tmp_path / "python"
    base = root / "cpython-3.13.18-macos-aarch64-none/bin/python3.13"
    base.parent.mkdir(parents=True)
    base.touch()
    record_bootstrapped_tools(uv, root, base, {"uv", "python"})
    rows = ComponentRegistry().list()
    assert {(row.kind, row.identity, row.claims) for row in rows} == {
        ("uv", str(uv), (_APP,)),
        ("python", str(base.parent.parent), (_APP,)),
    }


def test_gui_removes_downloaded_model_payload_and_preserves_existing_blob(components: Fixture) -> None:
    from pdomain_ops.suite import model_components

    cache = components.model.parents[4]
    entry = model_components.ModelCacheEntry(
        cache, "pdomain/pdomain-ocr-models", "a" * 40, "detection/weights.pt"
    )
    payload = components.blob.with_name("b" * 64)

    def download() -> None:
        _ = payload.write_bytes(b"downloaded model weights")
        entry.path.symlink_to(payload)

    publish = getattr(model_components, "publish_model_download", None)
    if publish is None:
        model_components.track_model_download(_APP, "installer", (entry,), download)
    else:

        def stage(staging: Path) -> Path:
            staged = model_components.ModelCacheEntry(
                staging, "pdomain/pdomain-ocr-models", "a" * 40, "detection/weights.pt"
            )
            staged.path.parent.mkdir(parents=True)
            _ = staged.path.write_bytes(b"downloaded model weights")
            return staged.path

        assert publish(_APP, "installer", entry, stage) == entry.path
    token, paths = components.preview()["models"]
    assert str(entry.path) in paths
    if publish is None:
        assert str(payload) in paths
    else:
        assert entry.path.is_file() and not entry.path.is_symlink()
    cleanup = components.prepare({"models": token})
    components.release(_APP, uninstall=components.tool.rmdir, cleanup=cleanup)

    assert not entry.path.is_symlink()
    assert not payload.exists()
    assert components.blob.exists()
