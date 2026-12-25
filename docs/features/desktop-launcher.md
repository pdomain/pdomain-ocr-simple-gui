---
Status: active
Owner: CT
Created: 2026-12-25
Last verified: 2026-12-25
Kind: feature
Level: I1
---

# Desktop Launcher

## Agent Index

- **Kind:** feature
- **Status:** active
- **Level:** I1
- **Last verified:** 2026-12-25
- **Read when:** verifying the desktop entry point, instance lock, port discovery, browser lease, or quit lifecycle.
- **Search terms:** desktop, launcher, startup page, browser lease, quit, lifecycle

## Sub-features

- `feat.desktop-cli-help` (`human`, `cli`): `pdomain-ocr-simple-gui --help` prints CLI usage and exits 0.
- `feat.desktop-lifecycle` (`human`, `ui`): Desktop wrapper starts the server, opens the startup page, tracks browser leases, and exits cleanly on Quit.

## How to get to it

- CLI: `uv run pdomain-ocr-simple-gui` or `uv run pdomain-ocr-simple-gui-desktop`.
- UI: Desktop controls and Quit dialog in the top bar.

## Driving it

```sh verify feat.desktop-cli-help
cd "$REPO_ROOT"
uv run pdomain-ocr-simple-gui --help
```

```sh manual feat.desktop-lifecycle requires desktop browser session or gui-sandbox
cd "$REPO_ROOT"
uv run pytest tests/test_desktop_launch.py -q
```

## Gotchas

- Default port is `12080`; if occupied, the launcher picks the next free port.
- Never launch a test desktop browser window in the live desktop session; use `gui-sandbox` on Linux.
