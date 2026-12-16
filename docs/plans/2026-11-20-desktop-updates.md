---
Status: active
Owner: CT
Created: 2026-11-20
Last verified: 2026-12-16
Kind: plan
---

# Desktop update implementation plan

## Agent Index

- **Kind:** plan
- **Status:** active
- **Read when:** implementing or testing browser-driven desktop updates.
- **Search terms:** updater, Windows, macOS, Linux, rollback, versioned environment.

## Goal

Settings → Updates owns the user experience on Windows, macOS, and Linux. Keep the saved automatic check preference. Applying an update requires an explicit click.

## Architecture

- [x] Read an operator-configured release manifest and show the candidate in Settings → Updates.
- [x] Wait for active OCR work. Stage the candidate in a separate environment and retain the running environment.
- [x] Use a detached process to restart on the same port. Verify the candidate's readiness and version. Restore the previous environment if the candidate fails.
- [x] Record progress outside the app process so the browser can reconnect and show the final result.
- [x] Cover idle handoff, browser progress, candidate verification, and rollback with focused tests.
The November desktop integration recorded a Linux installed-wheel upgrade and rollback. The browser reloaded on the same port, CPU OCR ran before and after the upgrade, and a saved project edit survived both runs. The run log was unavailable during the 2026-11-24 review.

- [ ] Repeat the Linux installed-wheel proof on the release candidate and retain the run log.
- [ ] Run an actual candidate upgrade and rollback on the Windows CPU runner and macOS before claiming platform parity.

## Tech Stack

FastAPI, React, TanStack Query, uv, and the existing native desktop entry points.

## Global Constraints

Keep updater progress out of the OCR Jobs list. Wait for active app work before restarting. Keep the current environment until the candidate starts successfully. Candidate releases must remain compatible with the previous app's stored project format for rollback to work.

## Try a local candidate

Set `PDOMAIN_OCR_UPDATE_MANIFEST` to an absolute manifest path in the desktop process's environment. The manifest declares `schema_version: 1`, a newer `version`, optional `notes`, and `platforms` keyed by operating system and architecture, such as `win32-amd64`, `darwin-arm64`, and `linux-x86_64`. Each platform entry supplies a `requirements` path relative to the manifest and its lowercase `sha256`. An optional `python` value requests an exact managed CPython patch for the candidate environment.

The requirements file lists the candidate app and its full dependency set with exact versions and wheel hashes. Use absolute file URLs for local wheels or a release index that serves the pinned artifacts. Prebuild any source-only dependency, such as `langdetect`, and put the resulting wheel's hash into the lock. The candidate must include the desktop update health endpoint. Open the installed desktop app and use **Settings → Updates → Check for updates → Update & Restart**.

## Delivery after the proof

The first implementation uses a local release manifest and a separate dependency lock for each platform. A published feed needs a signing and distribution process. Build and publish releases manually. The pdomain index remains available for discovering a newer app version when no applicable desktop package is configured.

## Complexity budget

| Item | Budget | Planned | Over by | Reason |
|---|---|---|---|---|
| New modules or packages | 6 | 0 | 0 | |
| New external services or daemons | 0 | 0 | 0 | |
| New protocols or wire formats (shared contracts only) | 0 | 0 | 0 | |
| New abstraction layers or wrappers around a framework | 0 | 0 | 0 | |
| New lines, estimated | unset | 0 | 0 | |

All updater implementation tasks are already shipped; only release-candidate upgrade and rollback runs remain open.

## Library search

not needed: updater implementation is already landed; remaining steps are native upgrade and rollback verification runs.
