"""Contract tests for the browser-facing update endpoints."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from pdomain_ocr_simple_gui.app import app
from pdomain_ocr_simple_gui.desktop_runtime import DesktopRuntime
from pdomain_ocr_simple_gui.desktop_update_worker import platform_key
from pdomain_ocr_simple_gui.instance import new_instance_record
from pdomain_ocr_simple_gui.lifecycle import LifecycleController
from pdomain_ocr_simple_gui.routes import updates


def _candidate(tmp_path: Path) -> Path:
    path = tmp_path / "manifest.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "version": "2.0",
                "platforms": {platform_key(): {"requirements": "requirements.txt", "sha256": "0" * 64}},
            }
        ),
        encoding="utf-8",
    )
    return path


def test_update_start_rejects_a_changed_offer(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("PDOMAIN_OCR_UPDATE_MANIFEST", str(_candidate(tmp_path)))
    monkeypatch.setattr(updates, "_version", lambda: "1.0")
    record = new_instance_record("http://127.0.0.1:8004")
    controller = LifecycleController(record.instance_id, request_exit=lambda: None)
    monkeypatch.setattr(app.state, "desktop_runtime", DesktopRuntime(record, controller), raising=False)
    client = TestClient(app, base_url=record.origin)

    assert client.get("/api/updates/check").json()["can_apply"]
    response = client.post("/api/updates/start", json={"version": "1.9"}, headers={"Origin": record.origin})
    assert response.status_code == 409
    assert "changed" in response.json()["detail"]


def test_update_start_rejects_a_cross_origin_request(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("PDOMAIN_OCR_UPDATE_MANIFEST", str(_candidate(tmp_path)))
    record = new_instance_record("http://127.0.0.1:8004")
    controller = LifecycleController(record.instance_id, request_exit=lambda: None)
    monkeypatch.setattr(app.state, "desktop_runtime", DesktopRuntime(record, controller), raising=False)
    client = TestClient(app, base_url=record.origin)

    response = client.post(
        "/api/updates/start", json={"version": "2.0"}, headers={"Origin": "https://example.org"}
    )
    assert response.status_code == 403


def test_desktop_rejects_legacy_in_place_update(monkeypatch) -> None:
    record = new_instance_record("http://127.0.0.1:8004")
    controller = LifecycleController(record.instance_id, request_exit=lambda: None)
    monkeypatch.setattr(app.state, "desktop_runtime", DesktopRuntime(record, controller), raising=False)
    client = TestClient(app, base_url=record.origin)

    response = client.post("/api/suite/update")
    assert response.status_code == 409
    assert "Settings" in response.json()["detail"]


def test_check_reads_hashed_index_links(monkeypatch) -> None:
    """The published index adds ``#sha256=`` to each link; the check must still find the release."""
    monkeypatch.delenv("PDOMAIN_OCR_UPDATE_MANIFEST", raising=False)
    monkeypatch.delenv("PDOMAIN_INDEX_URL", raising=False)
    monkeypatch.setattr(updates, "_version", lambda: "0.5.7")
    base = "https://github.com/pdomain/pdomain-ocr-simple-gui/releases/download"
    page = "".join(
        f'<a href="{base}/v{v}/pdomain_ocr_simple_gui-{v}-py3-none-any.whl#sha256={"0" * 64}">{v}</a>'
        for v in ("0.5.7", "99.0.0", "99.1.0.dev1")
    )
    requested: list[str] = []

    def fake_get(url: str, **_kwargs: object) -> httpx.Response:
        requested.append(url)
        return httpx.Response(200, text=page, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", fake_get)

    offer = TestClient(app).get("/api/updates/check").json()

    assert requested == ["https://pdomain.github.io/pdomain-index-pip/simple/pdomain-ocr-simple-gui/"]
    assert offer["latest"] == "99.0.0"
    assert offer["update_available"] is True
    assert offer["changelog_url"]
