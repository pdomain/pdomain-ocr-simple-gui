---
Status: active
Owner: CT
Created: 2026-07-14
Last verified: 2026-11-24
Kind: context
---

# Current state

## Agent Index

- **Kind:** context
- **Status:** active
- **Read when:** starting repository work or checking current operational risks.
- **Search terms:** current state, shipped architecture, CI, risks, docgraph,
  issue migration.

## What matters now

The current product is a FastAPI and React OCR application. The desktop
launcher opens the web interface in a browser. Qt launch mode was removed.
See the [architecture overview](../architecture/00-overview.md).

The local desktop integration includes the OCR and GUI refactors, app-owned
storage, native lifecycle controls, and desktop updates. It requires
pdomain-ops 0.12.8 for the component registry and model revision APIs.

## Released version

[v0.5.7](https://github.com/pdomain/pdomain-ocr-simple-gui/releases/tag/v0.5.7)
at `a03e93a` is the latest public release as of 2026-11-24. Its wheel and
source archive are available from the
[pdomain pip index](https://pdomain.github.io/pdomain-index-pip/simple/pdomain-ocr-simple-gui/).
The desktop integration and subsequent refactors are development builds.

## Desktop acceptance

The [desktop installation plan](../plans/2026-11-15-one-click-desktop.md)
records native Windows and Linux installation, CPU OCR, and uninstall proofs.
On 2026-11-24, Chromium 155 on Linux installed the web app from its menu
and opened Home in a standalone window in an isolated profile. Home
also accepted source input in a private window without an install control.

Native macOS installer acceptance remains open. The
[desktop update plan](../plans/2026-11-20-desktop-updates.md) records a Linux
installed-wheel upgrade and rollback. Windows and macOS upgrade and rollback
still need native runs.

## Open product residue

The only remaining-work list is the [roadmap](../roadmap.md). It also names
work that belongs in another repo. Deferred and blocked bets, with the
reason they stay deferred, are in the [intent map](intent-map.md).

## Verification and risks

`make ci AI=1`, the since-removed shim for `just ci`, passed on 2026-11-11 on `fix/e2e-flakes` before this merge,
with the GPU hidden. The word-overlay test waits until the count is at
least one. The upload flow polls until the job is terminal. The e2e
server starts uvicorn with `--port 0` and reads the bound port from its
log. That suite passed 20 of 20 runs under `-n auto`.
The smoke server starts with `--port 0` and reads the bound port from uvicorn's log.
Up to and including 0.5.3, the ZIP download can carry stale text after a
per-page edit or rerun. The branch above fixes that. Separate original and
edited downloads stay deferred in [the intent map](intent-map.md).
Two full-job rerun limits remain, both older than this fix. A full-job rerun
drops saved edits, while a single-page rerun keeps them. When a page fails
during a full-job rerun, its previous text stays in the download and the
combined text. Changing either is an owner decision.

The release preflight needs Playwright chromium, the DocTR and layout model
weights, and the `tesseract` binary on the release machine. If any is missing,
the preflight fails. Plain `just ci` still skips the real-OCR test and prints
a note saying so. The smoke test still records a failed job as `xfail`.

The dispatcher timeout bounds a hung OCR await but does not stop the underlying
executor thread, which can still race the shared predictor cache in pdomain-ops
([ocr-container-meta#397](https://github.com/ConcaveTrillion/ocr-container-meta/issues/397)).
Nothing runs on GitHub automatically since `0bb3a4a` (2026-09-13, owner
request). The only workflows, `.github/workflows/macos-install.yml` and
`windows-install.yml`, run when `just mac-test` or `just win-test` starts them. `AI=1 just ci` run locally is the gate, and releases run from
`scripts/release-common.sh`.

## Current gate and architecture verification

On 2026-11-24, the desktop integration asset fix passed `just ci-slow`,
including 1,214 backend tests, 280 frontend tests, 134 browser tests, and one
real OCR acceptance test. The wheel loads frontend assets when installed
with uv copy or symlink mode. Static assets still have to resolve inside
the packaged frontend directory.

The [quality gates and distribution](../architecture/quality-gates.md) page
describes the locked frontend install, test isolation, and SPA packaging.
The [issue ledger](github-issue-migration-ledger.md) retains dated evidence
for the completed issues and distinguishes the remaining style cleanup.
