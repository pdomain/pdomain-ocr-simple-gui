---
Status: active
Owner: CT
Created: 2026-12-25
Last verified: 2026-12-25
Kind: feature
Level: I1
install_kind: cli
source_paths:
  - "installer/**"
  - "install.sh"
  - "install.ps1"
  - "uninstall.sh"
  - "uninstall.ps1"
---

# Native Installers

## Agent Index

- **Kind:** feature
- **Status:** active
- **Level:** I1
- **Last verified:** 2026-12-25
- **Read when:** verifying Linux AppImage, `install.sh`, Windows `install.ps1`, or macOS native bundle installation and uninstallation.
- **Search terms:** installer, appimage, windows, macos, uninstall, packaging

## Sub-features

- `feat.installer-linux-wheel` (`human`, `cli`): Built wheel and sdist install cleanly and bundle the compiled SPA.
- `feat.installer-win-mac-vm` (`human`, `ui`): Windows (`install.ps1` + Edge) and macOS (`install.sh` + Chromium) native install and acceptance runs.

## How to get to it

- Linux/macOS: `./install.sh -y` and `./uninstall.sh`.
- Windows: `install.ps1` and `uninstall.ps1`.
- Linux AppImage: `just build-appimage`.

## Driving it

```sh verify feat.installer-linux-wheel
cd "$REPO_ROOT"
AI=1 just packaging-test
```

```sh manual feat.installer-win-mac-vm requires GitHub Actions runner or local Windows/macOS VM guest image
cd "$REPO_ROOT"
just win-test
just mac-test
```

## Gotchas

- `just win-test` and `just mac-test` trigger manual GitHub Actions workflows via `scripts/install-test.sh`.
- Local QEMU VM screenshot validation on `omarchy-main` requires provisioned Windows/macOS guest VM images (not present in this repo).
