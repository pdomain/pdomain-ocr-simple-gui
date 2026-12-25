---
Status: active
Owner: CT
Created: 2026-12-25
Last verified: 2026-12-25
Kind: feature
Level: I1
---

# OCR Job Workflow

## Agent Index

- **Kind:** feature
- **Status:** active
- **Level:** I1
- **Last verified:** 2026-12-25
- **Read when:** verifying image upload, OCR execution, page editing, or ZIP export through the web UI or HTTP API.
- **Search terms:** ocr, job, upload, page view, edit, rerun, export, zip

## Sub-features

- `feat.ocr-health` (`llm`, `api`): Health and runtime config endpoints respond on an isolated server.
- `feat.ocr-upload-run` (`human`, `ui`): Upload images, run OCR with fake dispatcher, inspect results, and export in headless Chromium.
- `feat.ocr-real-acceptance` (`human`, `ui`): End-to-end real DocTR + Tesseract CPU OCR, edit, rerun, and ZIP export in headless Chromium.

## How to get to it

- Web UI: `/` (Home), `/jobs/:id` (Results), `/jobs/:id/pages/:page` (Page viewer).
- HTTP API: `/api/health`, `/api/config`, `/api/jobs`.

## Driving it

```sh verify feat.ocr-health
cd "$REPO_ROOT"
uv run pytest tests/test_health.py -q
```

```sh manual feat.ocr-upload-run requires headless chromium and built SPA
cd "$REPO_ROOT"
AI=1 just e2e-fast
```

```sh manual feat.ocr-real-acceptance requires DocTR weights and Tesseract installed
cd "$REPO_ROOT"
AI=1 just real-ocr-acceptance
```

## Gotchas

- Always set `PD_SUITE_DATA_DIR` to a scratch directory when running tests so the host suite registry is not touched.
- `just ci` runs `e2e-fast` (fake dispatcher); real OCR weights are exercised by `just real-ocr-acceptance` / `just ci-slow`.
