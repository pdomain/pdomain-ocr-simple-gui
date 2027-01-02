---
Status: active
Owner: CT
Created: 2026-05-17
Last verified: 2027-01-01
Kind: process
---

# pdomain-ocr-simple-gui

Minimal drag-and-drop OCR web app: FastAPI + uvicorn backend (`src/pdomain_ocr_simple_gui/`,
Python 3.11+, default port `12080`) and React / Vite / TypeScript / `@pdomain/pdomain-ui`
frontend (`frontend/`, built into `src/pdomain_ocr_simple_gui/frontend/`). `CLAUDE.md` is a
symlink to this file.

## Where truth lives

- **Current state, decisions & roadmap:** `docs/context/current-state.md`, `docs/context/decisions.md`, [`docs/roadmap.md`](docs/roadmap.md).
- **Architecture & features:** `docs/architecture/00-overview.md`, `docs/features/README.md`, [`docs/README.md`](docs/README.md).
- **Issues:** repo issues in [`docs/issues/README.md`](docs/issues/README.md); cross-repo `pdomain-*` issues in `../pdomain-book-tools/docs/issues/` (GitHub Issues is unused).
- **Conventions & docs rules:** [CONVENTIONS.md](CONVENTIONS.md), [AGENT-PRACTICE-DOCS.md](AGENT-PRACTICE-DOCS.md), [CODEX.md](CODEX.md).
- **Live host/repo facts:** run `knowledge-remember index --project pdomain-ocr-simple-gui` (or `knowledge_index` MCP); do not hardcode versions, host paths, or milestone counts here.

## Repo-specific invariants

- OCR execution goes through `pdomain-ops` (`LocalStageDispatcher` + `register_default_stages()`) and `pdomain-book-tools` runners; shared OCR/layout logic belongs in `pdomain-book-tools`, not here.
- Suite integration runs `pdomain_ops.suite.bootstrap_spa()` from `__main__.py` (`register_self()` registers the app in `installed.toml`).
- Keep registry-resolved (`frontend-*`, `run`) and local-link (`local-frontend-*`, `local-run`) recipe families separate (see [`docs/process/local-dev.md`](docs/process/local-dev.md)).
- Native installers live in `installer/`, `install.sh`, and `install.ps1`; cross-platform release checks run via `just mac-test` and `just win-test`.
- `just real-ocr-acceptance` exercises real DocTR + Tesseract in headless Chromium and must fail (never skip) when prerequisites are absent.
- Feature work is TDD-first (route stubs and protocol definitions exempt); record any lint deviations in `docs/process/lint-deviations.md`.

## Verification gate

- Full gate: `AI=1 just ci` (`just check` runs the same gate; `AI=1 just ci-slow` adds real-OCR release preflight; run `just --list` for other recipes).
- `AI=1` logs full output to `.ci-ai.log`; never run `python -m pytest` (always `uv run pytest` or `just test`).
- Optional build scratch uses `BUILD_SCRATCH_ROOT` in ignored `.env.just`.
