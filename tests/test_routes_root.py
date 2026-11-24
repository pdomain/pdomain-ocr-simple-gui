"""Contract tests: GET / and SPA paths serve the frontend index.html."""

from __future__ import annotations

import shutil
from importlib.util import module_from_spec, spec_from_file_location
from typing import TYPE_CHECKING

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

if TYPE_CHECKING:
    from pathlib import Path


def test_frontend_assets_from_a_symlinked_install(tmp_path: Path) -> None:
    from pdomain_ocr_simple_gui import app as app_module

    package = tmp_path / "cache" / "package"
    assets = package / "frontend" / "assets"
    assets.mkdir(parents=True)
    _ = (assets.parent / "index.html").write_text("<!doctype html>", encoding="utf-8")
    _ = (assets / "app.js").write_text("export {};", encoding="utf-8")
    external = tmp_path / "external.txt"
    _ = external.write_text("outside frontend", encoding="utf-8")
    _ = shutil.copyfile(app_module.__file__, package / "app.py")

    installed = tmp_path / "installed"
    installed_assets = installed / "frontend" / "assets"
    installed_assets.mkdir(parents=True)
    try:
        (installed / "app.py").symlink_to(package / "app.py")
        (installed_assets.parent / "index.html").symlink_to(assets.parent / "index.html")
        (installed_assets / "app.js").symlink_to(assets / "app.js")
        (assets / "external.txt").symlink_to(external)
    except OSError as exc:
        pytest.skip(f"File symlinks unavailable: {exc}")

    spec = spec_from_file_location("test_symlinked_ocr_app", installed / "app.py")
    assert spec is not None and spec.loader is not None
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    application: object = getattr(module, "app", None)
    assert isinstance(application, FastAPI)
    client = TestClient(application)
    assert client.get("/").status_code == 200
    assert client.get("/assets/app.js").text == "export {};"
    assert client.get("/assets/external.txt").status_code == 404


@pytest.fixture
def app_with_frontend(tmp_path, monkeypatch):
    # Create minimal fake frontend build
    frontend_dir = tmp_path / "frontend"
    (frontend_dir / "assets").mkdir(parents=True)
    (frontend_dir / "index.html").write_text("<!DOCTYPE html><html><body>SPA</body></html>")

    # Patch the _FRONTEND_DIR in app module
    import pdomain_ocr_simple_gui.app as app_module

    monkeypatch.setattr(app_module, "_FRONTEND_DIR", frontend_dir)

    from pdomain_ocr_simple_gui.app import app

    return TestClient(app)


def test_root_returns_html(app_with_frontend):
    resp = app_with_frontend.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    assert "<!DOCTYPE html>" in resp.text


def test_spa_react_router_paths_return_html(app_with_frontend):
    for path in ["/jobs", "/jobs/some-id", "/jobs/some-id/pages/0"]:
        resp = app_with_frontend.get(path)
        assert resp.status_code == 200
        assert "text/html" in resp.headers["content-type"]


def test_api_routes_not_shadowed_by_spa_fallback(app_with_frontend):
    # API routes must still work — not swallowed by catch-all
    resp = app_with_frontend.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_root_503_when_frontend_not_built(tmp_path, monkeypatch):
    # When frontend/index.html doesn't exist → 503, not 404
    import pdomain_ocr_simple_gui.app as app_module

    monkeypatch.setattr(app_module, "_FRONTEND_DIR", tmp_path / "nonexistent")
    from pdomain_ocr_simple_gui.app import app

    client = TestClient(app, raise_server_exceptions=False)
    resp = client.get("/")
    assert resp.status_code == 503


def test_unknown_api_path_is_404_json_not_the_spa(app_with_frontend):
    """An unmounted API route must fail visibly. On Windows the suite routes
    failed to mount, and the SPA's index.html answered /api/suite/* with 200,
    so the frontend waited on HTML it could not parse."""
    for path in ["/api/does-not-exist", "/api/suite/prefs-missing", "/api"]:
        resp = app_with_frontend.get(path)
        assert resp.status_code == 404, path
        assert "application/json" in resp.headers["content-type"], path
