---
Status: active
Owner: CT
Created: 2026-07-14
Last verified: 2026-12-16
Kind: context
---

# Current state

## Agent Index

- **Kind:** context
- **Status:** active
- **Read when:** starting repository work or checking current operational risks.
- **Search terms:** current state, shipped architecture, CI, risks, Agent Practice Docs,
  issue migration.

## What matters now

The current product is a FastAPI and React OCR application. The desktop app
opens the interface in a browser or the native macOS WebKit window. Qt
launch mode was removed.
See the [architecture overview](../architecture/00-overview.md).

Local `master` includes the OCR and GUI refactors, subpackage reorganization
(`jobs/`, `desktop_shell/`, `uninstall/` with root compatibility aliases),
app-owned storage, native lifecycle controls, Linux desktop entry icons,
desktop updates, and local AppImage release packaging (`scripts/release-common.sh`).
It requires `pdomain-ops>=0.12.9` for the component registry and model revision APIs.

The repository runs both Agent Practice Docs (`just docs`) and Agent Practice Sprawl
(`just agent-practice-sprawl --strict`, currently in `observe` mode) inside `just ci`.
Retiring the 85 directory-split Sprawl `[[exception]]` entries is proposed in
[module boundary redesign](../plans/2026-12-02-module-boundary-redesign.md) and awaits
owner approval of module charters.

## Released version

[v0.5.7](https://github.com/pdomain/pdomain-ocr-simple-gui/releases/tag/v0.5.7)
at `a03e93a` is the latest public release as of 2026-12-16. Its wheel and
source archive are available from the
[pdomain pip index](https://pdomain.github.io/pdomain-index-pip/simple/pdomain-ocr-simple-gui/).
The desktop integration, subpackage reorganization, and AppImage release packaging
are development builds on `master`.

## Desktop acceptance

The [desktop installation plan](../plans/2026-11-15-one-click-desktop.md)
records native Windows and Linux installation, CPU OCR, and uninstall proofs.
On 2026-11-24, Chromium 155 on Linux installed the web app from its menu
and opened Home in a standalone window in an isolated profile. Home
also accepted source input in a private window without an install control.

Native macOS installer acceptance remains open. The
[desktop update plan](../plans/2026-11-20-desktop-updates.md) records a Linux
installed-wheel upgrade and rollback from the November integration. Repeat it
on the release candidate with a retained run log. Windows and macOS upgrade
and rollback still need native runs.

## Open product residue

The only remaining-work list is the [roadmap](../roadmap.md). It also names
work that belongs in another repo. Deferred and blocked bets, with the
reason they stay deferred, are in the [intent map](intent-map.md).

## Verification and risks

The browser and smoke suites let uvicorn choose a free port and read the
bound port from its log. Browser tests wait for the expected job or overlay
state. The November 11 browser stress test passed 20 of 20 parallel runs.

Since 0.5.4, per-page edits and reruns update the standard ZIP export. The
[roadmap](../roadmap.md) lists the remaining rerun and older-export decisions.

The release preflight needs Playwright chromium, the DocTR and layout model
weights, and the `tesseract` binary on the release machine. If any is missing,
the preflight fails. Plain `just ci` still skips the real-OCR test and prints
a note saying so. The smoke test still records a failed job as `xfail`.

The dispatcher timeout bounds the OCR wait. The executor thread can still
finish in the background. The pinned `pdomain-ops` 0.12.9 release includes
the fix that serializes predictor builds for the same cache key.
[Upstream fix](https://github.com/pdomain/pdomain-ops/commit/04fa5db).

Nothing runs on GitHub automatically since `0bb3a4a` (2026-09-13, owner
request). The only workflows, `.github/workflows/macos-install.yml` and
`windows-install.yml`, run when `just mac-test` or `just win-test` starts them. `AI=1 just ci` run locally is the gate, and releases run from
`scripts/release-common.sh`.

## Current gate and architecture verification

`just ci` (and `just check`) gates heavy recipes (`test`, `typecheck`,
`frontend-typecheck`, `check`, `ci`) with `_wait-cpu`, routes `pytest` through
`scripts/with-build-scratch` with `pytest-timeout` configured, and finishes with
Agent Practice Docs (`just docs`) and Agent Practice Sprawl
(`just agent-practice-sprawl --strict`). `just install-worktree-hook` propagates
`.env.just` into new git worktrees via `scripts/copy-build-scratch-env`.

On 2026-11-24, the desktop integration asset fix passed `just ci-slow`,
including 1,214 backend tests, 280 frontend tests, 134 browser tests, and one
real OCR acceptance test. The wheel loads frontend assets when installed
with uv copy or symlink mode. Static assets still have to resolve inside
the packaged frontend directory.

The [quality gates and distribution](../architecture/quality-gates.md) page
describes the locked frontend install, test isolation, build-scratch routing,
and SPA packaging. The [issue ledger](github-issue-migration-ledger.md) retains
dated evidence for the completed issues and distinguishes the remaining style cleanup.
