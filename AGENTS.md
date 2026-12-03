---
Status: active
Owner: CT
Created: 2026-05-21
Last verified: 2026-12-02
Kind: process
---

# Agent guidance

Codex and other AI coding assistants: read [CLAUDE.md](CLAUDE.md),
[CONVENTIONS.md](CONVENTIONS.md), [AGENT-PRACTICE-DOCS.md](AGENT-PRACTICE-DOCS.md), and
[CODEX.md](CODEX.md)
in this directory for all agent guidance, workspace conventions, and
workflow. This file is a static pointer; the authoritative content lives
in those files. Use [docs/README.md](docs/README.md) for the governed
documentation index and [CHANGELOG.md](CHANGELOG.md) for release history.

The full gate is `just ci`; `just check` runs the same gate. Run it before reporting work done.

<!-- >>> repo-setup:repo-facts sha256:9e1f710d4990c7a6438e51a3fdccfd0dffa825c0dbd7226ae7880a2ec2810f9c -->
## Repo facts

- Python 3.11+ FastAPI package `pdomain_ocr_simple_gui` in `src/` (src layout), tests in `tests/`.
- React, Vite and TypeScript frontend in `frontend/` (pnpm through mise); the build lands in
  `src/pdomain_ocr_simple_gui/frontend/`.
- Installers in `installer/`, `install.sh` and `install.ps1`.
- uv with a tracked `uv.lock`; hatch builds the wheel and sdist into `dist/`.
- Docs governed by Agent Practice Docs (`agent-practice-docs.toml`, base `master`).
- Growth limits in `agent-practice-sprawl.toml`, baseline in `.agent-practice-sprawl/`, observe mode.
- Optional build scratch: `BUILD_SCRATCH_ROOT` in the ignored `.env.just`, used by
  `scripts/with-build-scratch` and `scripts/clean-build-scratch`.

<!-- <<< repo-setup:repo-facts -->

<!-- >>> repo-setup:commands-and-gates sha256:c0aa323112ae9e0b914877a2a99d87d5a94fe1f41a79be1b336528bc66f861fe -->
## Commands and gates

- `just test` (forwards pytest options, for example `just test -k 'one or two'`)
- `just lint`
- `uv run pytest`, `uv run ruff check`, `uv run ruff format`, `uv run basedpyright`
- Scripts: `scripts/with-build-scratch`, `scripts/clean-build-scratch`, `scripts/do-release.sh`

<!-- <<< repo-setup:commands-and-gates -->

<!-- >>> repo-setup:writing-and-review sha256:6b9ba6be93048dc62b47464012ae5bef8367f0267de96546f8fb267f4c56c047 -->
## Writing and review

- New durable reader-facing docs: the `write-readably` skill.
- Edits of existing prose: the `edit-for-readability` skill.
- Adversarial review follows the consuming plugin's review policy.
- Python changes follow the writing-python mandatory gate.

<!-- <<< repo-setup:writing-and-review -->
