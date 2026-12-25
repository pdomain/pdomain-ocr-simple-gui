---
name: verify-app
description: Layer 3 runtime verification for pdomain-ocr-simple-gui (FastAPI + React OCR web app, desktop launcher, and native installers).
---

# Verify `pdomain-ocr-simple-gui`

## Launch

Build the frontend bundle and start the app against an isolated scratch data directory and ephemeral port:

```bash
SCRATCH_DIR="$(mktemp -d)"
export PD_SUITE_DATA_DIR="$SCRATCH_DIR/suite-data"
just frontend-build
uv run pdomain-ocr-simple-gui --port 0
```

For headless browser verification against a real CPU OCR run (DocTR + Tesseract):

```bash
AI=1 just real-ocr-acceptance
```

## Doctor

Check prerequisites before driving the app:

```bash
command -v uv just mise chromium
uv run python --version
agent-practice-docs --version
```

## Drive

Execute verification against sub-feature IDs in `docs/features/*.md`:

- `docs/features/ocr-job-workflow.md` (`feat.ocr-health`, `feat.ocr-upload-run`, `feat.ocr-real-acceptance`)
- `docs/features/desktop-launcher.md` (`feat.desktop-cli-help`, `feat.desktop-lifecycle`)
- `docs/features/native-installers.md` (`feat.installer-linux-wheel`, `feat.installer-win-mac-vm`)

Fast automated Playwright e2e (fake dispatcher): `AI=1 just e2e-fast`.
Real-OCR browser acceptance: `AI=1 just real-ocr-acceptance`.

## Evidence

Write proof logs and screenshots under `${EVIDENCE_DIR:-/tmp/pdomain-ocr-simple-gui-verify}/`:

- **Pass:** command exits 0 and expected HTTP status / DOM state / output files are observed.
- **Fail:** non-zero exit, missing artifact, or assertion mismatch.
- **Unrun (`<reason>`):** prerequisite unavailable (e.g. Windows/macOS VM guest image not present on host).

## Live install

- **Explicit install command:** `./install.sh -y` (Linux/macOS) or `install.ps1` (Windows), or `just build-appimage` for Linux AppImage.
- **Isolated-install verification:** `just packaging-test` (wheel + sdist install check) and GitHub Actions `just win-test` / `just mac-test` (or local QEMU VM once guest images are provisioned).
- **Receipt stages:** `sandbox-install`, `live-install`, `live-capture`. Run live install only after isolated install passes and is approved.

## Cleanup

Stop any background server started during verification and remove `${SCRATCH_DIR}` while keeping `${EVIDENCE_DIR}`:

```bash
rm -rf "$SCRATCH_DIR"
```

## Helpers

- `scripts/windows_acceptance.py` — headless Edge/Chromium acceptance driver
- `scripts/macos_native_acceptance.py` — macOS native bundle acceptance driver
- `scripts/install-test.sh` — GitHub Actions manual macOS/Windows install-test runner

## Feature-to-Source Map

| Feature doc | Source paths |
| --- | --- |
| `docs/features/ocr-job-workflow.md` | `src/pdomain_ocr_simple_gui/routes/**`, `src/pdomain_ocr_simple_gui/jobs/**`, `frontend/src/**` |
| `docs/features/desktop-launcher.md` | `src/pdomain_ocr_simple_gui/desktop.py`, `src/pdomain_ocr_simple_gui/desktop_shell/**` |
| `docs/features/native-installers.md` | `installer/**`, `install.sh`, `install.ps1`, `uninstall.sh`, `uninstall.ps1` |
