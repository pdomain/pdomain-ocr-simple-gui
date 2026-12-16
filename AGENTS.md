---
Status: active
Owner: CT
Created: 2026-05-17
Last verified: 2026-12-16
Kind: process
---

# AGENTS — pdomain-ocr-simple-gui

Minimal drag-and-drop OCR web app. User drops a folder of scanned images,
picks an engine, runs OCR, gets `.txt` files. Phase 3 reference consumer
that validates `pdomain-ops`' `LocalStageDispatcher` and the
`register_default_stages()` helper before `pdomain-prep-for-pgdp` migrates.

**Architecture:** `docs/architecture/00-overview.md` (primary).

## Quick orientation

Architecture doc: `docs/architecture/00-overview.md`.

- **Backend:** FastAPI + uvicorn, Python 3.11+. `src/pdomain_ocr_simple_gui/`.
- **Frontend:** React + Vite + TS + `@pdomain/pdomain-ui`. Source lives in
  `frontend/`; the packaged build lives in `src/pdomain_ocr_simple_gui/frontend/`.
- **OCR pipeline:** `pdomain-ops` `LocalStageDispatcher` +
  `register_default_stages()`. `pdomain-book-tools` supplies the runners.
- **Suite integration:** `pdomain_ops.suite.bootstrap_spa()`, called from
  `__main__.py`, runs `register_self()` to wire the app into the
  installed.toml launcher registry.
- **Port:** 12080 (default; the next free port if 12080 is taken).

## Commands

| Recipe | Does |
|--------|------|
| `AI=1 just setup` | `uv sync --locked` + pre-commit hooks + Playwright chromium |
| `AI=1 just test` | pytest — unit + integration, excludes `slow`/`e2e` |
| `AI=1 just smoke` | httpx end-to-end smoke (xfails without model weights) |
| `AI=1 just e2e-browser` | Playwright browser e2e (requires chromium) |
| `AI=1 just frontend-test` | vitest frontend component tests |
| `AI=1 just frontend-build` | Vite build → `src/pdomain_ocr_simple_gui/frontend/` |
| `AI=1 just lint` / `AI=1 just format` | ruff fixes / format |
| `AI=1 just typecheck` | basedpyright |
| `AI=1 just pre-commit-check` | all pre-commit hooks on every tracked file |
| `just update-hooks` | bump pre-commit hooks to their latest releases, frozen to commit SHAs (`pre-commit autoupdate --freeze`) |
| `AI=1 just ci` | full gate: setup + frozen frontend install + pre-commit + lint-check + typecheck + frontend typecheck/build + test + behavior-coverage + smoke + packaging-test + frontend format/lint checks + frontend test/knip + e2e-fast + sdist/wheel + Agent Practice Docs strict + Agent Practice Sprawl strict |
| `AI=1 just clean` | remove Python/pytest/ruff caches, `dist/`, and idle scratch runs under `BUILD_SCRATCH_ROOT` |
| `just install-worktree-hook` | configure the local git `post-checkout` hook so new worktrees copy `.env.just` via `scripts/copy-build-scratch-env` |
| `AI=1 just ci-slow` | release preflight: `just ci` + `real-ocr-acceptance` |
| `AI=1 just real-ocr-acceptance` | real DocTR + Tesseract on the CPU in headless chromium: upload, OCR, edit, rerun, ZIP export; fails, never skips, without its prerequisites |
| `AI=1 just ci-full` | `just ci` + `e2e-browser` (Playwright) |
| `just mac-test [runner]` / `just win-test [runner]` | start the manual macOS or Windows install test on GitHub Actions and follow it: install the latest release, then run `scripts/windows_acceptance.py` headless (chromium on macOS, Edge on Windows); `-watch` and `-logs` variants follow or show a run |
| `just run` | launch on :12080 |
| `just local-setup` | clone any missing sibling pd-* repos |
| `just local-dev` | switch to local-dev mode (Python + npm siblings editable + marker) |
| `just local-check` | print local-dev mode + per-sibling resolution |
| `just local-upgrade-deps` | upgrade deps then restore editables (local-mode only) |
| `just local-setup-py` | re-apply editable Python siblings (idempotent; defensive against `uv sync`) |
| `just local-frontend-install` | `pnpm install` + restore `pnpm link` overlays for npm siblings |
| `just local-frontend-build` | Vite build using locally-linked npm siblings |
| `just local-frontend-test` | vitest using locally-linked npm siblings |
| `just local-frontend-dev` | Vite dev server using locally-linked npm siblings |
| `just local-run` | run the SPA against local-dev workspace (local-mode only; uses `local-frontend-build` — local-link sticky) |
| `just update-pdomain-deps` | bump pd-* sibling deps to registry latest; leaves diff for review |

`frontend-*` and `run` are registry-resolved (canonical CI path).
`local-frontend-*` and `local-run` are local-link-resolved (developer
workflow); see [`docs/process/local-dev.md`](docs/process/local-dev.md)
for why the two families are kept separate.

`AI=1` captures verbose output to `.ci-ai.log`; stdout shows one `PASS: <recipe>` line on success
or the failure tail on error.

## Rules

- Always run `AI=1 just ci` before committing.
- Just recipes first; fall back to `uv run …` only when no recipe exists.
- Never `python -m pytest`. Always `uv run pytest` or `just test`.
- **TDD-first** for all feature work: test first, then implementation.
- Stub-shaped work (route stubs, protocol definitions) is exempt.

## Current status

All milestones shipped (M0–M8 + verification milestone). Remaining
repo-scoped work is listed in [`docs/roadmap.md`](docs/roadmap.md). Lint deviations are catalogued in
`docs/process/lint-deviations.md` with inline rationale at each
suppression point.

## Issues

Work is tracked as Markdown files in `docs/issues/`. The open list is
[`docs/issues/README.md`](docs/issues/README.md). Items that cut across
several `pdomain-*` repos are filed in
`/mnt/work/projects/pdomain/pdomain-book-tools/docs/issues/`. GitHub Issues is
still enabled on `pdomain/pdomain-ocr-simple-gui`, but work is not tracked
there. `ConcaveTrillion/ocr-container-meta` was the tracker for the old
`/workspaces/ocr-container` workspace. Its last push was 2026-06-06, and it is
no longer used.

## Sibling repos

In `/mnt/work/projects/pdomain/`:

- `pdomain-book-tools/` — OCR, layout, image primitives. Hard dependency.
- `pdomain-ops/` — suite plumbing, GPU dispatch, prefs. Hard dependency.
- `pdomain-prep-for-pgdp/` — sister FastAPI app; mirrors this repo's patterns.

## Out of scope

- Editing files outside `/mnt/work/projects/pdomain/pdomain-ocr-simple-gui/`.
- Touching shared OCR/layout logic (do that in `pdomain-book-tools`).
- Releases, force-push, or wheel publish without explicit approval.

## docs/ folder

This repo follows the workspace docs/ template — see [`docs/README.md`](docs/README.md). Active
folders: `architecture/`, `context/`, `decisions/`, `issues/`, `plans/`,
`process/`, `research/`, `runbooks/`, `specs/`, `templates/`, and `usage/`.
There is no `docs/archive/`. Retired docs are tombstoned in
`docs/context/decisions.md`, and the old files stay in git history.

**Superpowers redirect.** When a superpowers skill (e.g. `brainstorming`,
`writing-plans`) instructs you to save to `docs/superpowers/specs/<file>.md`
or `docs/superpowers/plans/<file>.md`, save to `docs/specs/<file>.md` or
`docs/plans/<file>.md` instead. There is no `docs/superpowers/` subdirectory
in this repo.

<!-- workspace-process:start -->

## Before coding

These steps are workspace defaults for any coding task. **User-level settings
override them** — a user's own `~/.claude/CLAUDE.md`, `settings.json`, or a
direct instruction in the conversation takes precedence and may waive or
change any step below.

### Working principles

- **Use skills.** Invoke the relevant superpowers skill before starting —
  process skills first (`brainstorming`, `systematic-debugging`,
  `writing-plans`, `test-driven-development`), then implementation skills.
  If a skill applies, using it is not optional.
- **Write clearly.** Follow `docs/process/writing-style.md` for direct user
  updates, handoffs, final summaries, docs, reports, issue text, PR text, and
  user-facing copy. Keep agent communication short, clear, and easy to scan.
- **Delegate by default.** Dispatch subagents for non-trivial work: per-repo
  agents for repo changes, `Explore` for code searches. This keeps large tool
  output out of the parent context.
- **Parallelize.** Run independent tasks as concurrent subagents — multiple
  agent calls in a single message. Set `model: sonnet` on implementers and
  reviewers.

### Steps

1. **Check the working tree.** `git status --short`. Surface or resolve stray
   uncommitted work before starting — don't build on it.
2. **Read repo guidance.** This repo's `CLAUDE.md` and `CONVENTIONS.md` for
   repo-specific rules.
3. **Consult `docs/` for authoritative context** (whichever folders exist):
   `plans/` (the work plan), `specs/` (design specs — follow any `Spec:`
   pointer from the issue), `research/` (prior investigations), `decisions/`
   (ADRs / constraints), `architecture/` (shipped design).
4. **Check the issue file.** Read the matching file in `docs/issues/` and
   confirm its Resolution is still Open.
5. **Check for in-flight work.** Open PRs and existing branches touching the
   same area, to avoid colliding with work-in-progress.
6. **Locate code with `Explore` first.** Use an `Explore` subagent to find
   relevant files before broad `Read`/grep.
7. **Isolate in a worktree.** Never work directly in the interactive checkout
   at `/mnt/work/projects/pdomain/<repo>/`. Use the `using-git-worktrees` skill
   to set up an isolated worktree. When delegating to a full-power
   implementation agent, pass `isolation: "worktree"` on the `Agent` call
   (skip for `-docs` agents and the `driver` agent). When an agent returns a
   worktree path + branch, use the `finishing-a-development-branch` skill to
   decide how to integrate.
8. **TDD.** Write the failing test first where the plan calls for it.
9. **Verify before committing.** Focused verification plus `just ci`.
10. **Commit locally; do not push** without explicit say-so.

<!-- workspace-process:end -->

## Agent guidance

Codex and other AI coding assistants: also read [CONVENTIONS.md](CONVENTIONS.md),
[AGENT-PRACTICE-DOCS.md](AGENT-PRACTICE-DOCS.md), and [CODEX.md](CODEX.md)
in this directory for workspace conventions and workflow. [CLAUDE.md](CLAUDE.md)
is a symlink to this file. Use [docs/README.md](docs/README.md) for the governed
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
