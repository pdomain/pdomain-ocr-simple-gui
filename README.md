---
Status: active
Owner: CT
Created: 2026-05-17
Last verified: 2026-12-29
Kind: usage
---

# pdomain-ocr-simple-gui

A minimal drag-and-drop OCR app — drop a folder of scanned images, run OCR,
get plain-text output. Built on FastAPI + React/Vite, using `pdomain-book-tools`
for OCR and `pdomain-ops` for suite plumbing. Serves as the Phase 3 reference
consumer that validates `pdomain-ops`' `LocalStageDispatcher`.

Contributors and coding agents must start with [AGENTS.md](AGENTS.md).

The app runs a local web server. The latest published release is
[v0.5.7](https://github.com/pdomain/pdomain-ocr-simple-gui/releases/tag/v0.5.7).
A release contains a Python wheel and a source archive. Releases after v0.5.7
also contain a Linux AppImage installer. No release contains a Windows Setup
program or a macOS installer ZIP. On Windows and macOS, install from a terminal.

## Install

### Tier 1 — curl one-liner (easiest, Linux and macOS)

Paste this into a terminal. On a Linux x86\_64 desktop, it downloads the
AppImage from the latest release and opens the installer window:

```sh
curl -sSL https://raw.githubusercontent.com/pdomain/pdomain-ocr-simple-gui/master/install.sh | sh
```

The wizard walks you through the gated install steps (uv, `uv tool install`,
desktop shortcut).

On macOS, on servers without a desktop, on other processors, or when the latest
release has no AppImage, the script installs the app with uv instead. v0.5.7 has
no AppImage. On macOS, this install adds a terminal command, not an app in
Applications.

To skip the AppImage wizard and use uv-tool directly:

```sh
curl -sSL https://raw.githubusercontent.com/pdomain/pdomain-ocr-simple-gui/master/install.sh | sh -s -- --no-appimage
# or: NO_APPIMAGE=1 curl -sSL .../install.sh | sh
```

### Tier 2 — AppImage download (Linux x86\_64)

Download the `.AppImage` from the [Releases](https://github.com/pdomain/pdomain-ocr-simple-gui/releases) page.
v0.5.7 does not have this file. Later releases do.

Browsers download files without the executable bit set — this is standard Linux
behavior, not specific to this app. You must mark the file executable once before
it can run.

**Without a terminal (file manager):** right-click the `.AppImage` → Properties →
Permissions tab → check "Allow executing file as program" (wording varies by file
manager; in Nemo on Linux Mint it is exactly that) → then double-click it.

**Terminal equivalent:**

```sh
chmod +x pdomain-ocr-simple-gui-installer-x86_64.AppImage
./pdomain-ocr-simple-gui-installer-x86_64.AppImage
```

### Tier 3 — manual install via uv

Linux and macOS:

```sh
uv tool install pdomain-ocr-simple-gui --python 3.13 \
  --index-strategy first-index \
  --index pdomain=https://pdomain.github.io/pdomain-index-pip/simple/
```

Windows: run this in PowerShell:

```powershell
irm https://raw.githubusercontent.com/pdomain/pdomain-ocr-simple-gui/master/install.ps1 | iex
```

This install adds a terminal command, not a Start menu icon.
The script installs uv if needed, verifies the latest release wheel and
reinstalls the app for your account. Only a missing or outdated Visual C++
runtime needs administrator approval. The script never restarts Windows.

To select a release, set `PD_SIMPLE_GUI_INSTALL_VERSION`, for example `0.5.7`.
Set `PD_SIMPLE_GUI_INSTALL_PYTHON` to choose another supported Python version.
CUDA detection selects the matching PyTorch build. The installer does not
install the NVIDIA driver or CuPy. Without a driver it installs CPU PyTorch
and prints the driver steps. The Linux install window has a
**GPU setup guide** button. On Apple silicon, the app uses Metal when available.
The steps are in [NVIDIA GPU setup](docs/usage/nvidia-gpu-setup.md).
In PowerShell, `$env:CUDA_VERSION` overrides CUDA detection in that same
window. `install.sh` and the desktop wizard only read `nvidia-smi`.

For a manual Windows install with uv already installed:

```powershell
uv tool install pdomain-ocr-simple-gui --python 3.13 --index-strategy first-index --index pdomain=https://pdomain.github.io/pdomain-index-pip/simple/
```

To upgrade a manual install, add `--reinstall`. Releases before 0.5.6 installed
two copies of OpenCV. Reinstallation replaces the whole tool environment,
so no stale files remain. The PowerShell script reinstalls automatically.

On a Linux server or in a container, OCR and startup fail with
`libxcb.so.1: cannot open shared object file` until OpenCV's X11 and OpenGL
libraries are installed. Desktop Linux already has them. Install them once,
as root:

| Distribution | Command |
|---|---|
| Ubuntu 24.04+, Debian 13+ | `apt install libgl1 libsm6 libice6 libx11-6 libxext6 libxcb1 libglib2.0-0t64` |
| Older Ubuntu and Debian | `apt install libgl1 libsm6 libice6 libx11-6 libxext6 libxcb1 libglib2.0-0` |
| Fedora, AlmaLinux, RHEL | `dnf install mesa-libGL libSM libICE libX11 libXext libxcb glib2` |
| Arch | `pacman -S libglvnd mesa libsm libice libx11 libxext libxcb glib2` |
| openSUSE | `zypper in Mesa-libGL1 libSM6 libICE6 libX11-6 libXext6 libxcb1 libglib-2_0-0 libgthread-2_0-0` |

These lists were tested on 2026-11-14 in Ubuntu 24.04 and 22.04, Debian 13,
Fedora 45, AlmaLinux 9.8, Arch and openSUSE Tumbleweed containers.

On Windows, OCR also needs the Microsoft Visual C++ Redistributable (x64).
If it is missing, the home page says "DocTR cannot run on this computer".
An administrator installs it from <https://aka.ms/vc14/vc_redist.x64.exe>;
then restart the app.

The named `--index` keeps the pdomain packages from resolving from any other
index, including one set in the `UV_INDEX` environment variable.

On a computer with an NVIDIA GPU, add `--torch-backend auto`. uv then installs
the CUDA build of PyTorch that matches the driver. Do not add the PyTorch index
itself. It also holds old copies of common packages, and the install fails.

## Launch

```sh
pdomain-ocr-simple-gui
```

The app starts a local server and opens the bound address in your default
browser. It tries the explicit `--port` value first if supplied, then
`PD_OCR_SIMPLE_GUI_PORT`, then 12080. If the selected port is busy, the app
binds the next free port and prints the URL. Drop a folder of images, pick an
OCR engine, and run. Output `.txt` files appear in the directory you choose.

To suppress the browser auto-open (headless servers, CI, docker):

```sh
pdomain-ocr-simple-gui --no-browser
# then open http://127.0.0.1:12080 (or the printed URL) in your browser
```

## Use

The [walkthrough](docs/usage/walkthrough.md) starts with one-click install and
one-click run, then submits all 386 prepared page
images from Belloc's *The Four Men* and reviews representative pages.
It explains whole-folder and whole-ZIP input, saved edits and downloads.
It separates Internet Archive download from page preparation. The version 0.5.7
run verified all 386 pages, a saved correction, both ZIPs and job persistence.

## Uninstall

Close the app first. Uninstalling keeps your projects, OCR text and models.

### Linux, installed with the AppImage

Open **Uninstall OCR Simple GUI** from your applications menu. The window removes
the app and its menu icons. It can also remove your projects and settings, the
uv cache, uv and Python. Those boxes start unticked.

The script below also removes the app and its menu icons, but it does not offer
to remove anything else. The downloaded installer file stays. If you used the one-line install, delete
`~/.local/bin/pdomain-ocr-simple-gui-installer.AppImage` yourself.

### Linux or macOS, installed from a terminal

```sh
curl -sSL https://raw.githubusercontent.com/pdomain/pdomain-ocr-simple-gui/master/uninstall.sh | sh
```

The script asks once before it removes anything. The default answer is no. It
then removes the app's menu icons on Linux, removes the app from the pdomain
suite list, and uninstalls the app with uv. It never removes uv, Python or other
uv tools. It needs `uv` on your PATH; without it, the script changes nothing.

To skip the question:

```sh
curl -sSL https://raw.githubusercontent.com/pdomain/pdomain-ocr-simple-gui/master/uninstall.sh | sh -s -- -y
```

Without a terminal to ask in, the script stops unless you pass `-y`.

### Windows

Run these in PowerShell:

```powershell
pdomain-ocr-simple-gui --unregister-suite
uv tool uninstall pdomain-ocr-simple-gui
```

### What stays on your computer

These are the default Linux folders:

| What | Folder |
|---|---|
| Projects, uploads, output and job details | `~/.local/share/pdomain-ocr-simple-gui/` |
| Projects from v0.5.7 and earlier | `~/.local/share/pdomain-suite/simple-gui/projects/` |
| Which copy of the app is running, update progress and logs | `~/.local/state/pdomain-ocr-simple-gui/` |
| App settings | `~/.config/pdomain-ocr-simple-gui/` |
| Settings shared with other pdomain apps | `~/.local/share/pdomain-suite/` |
| OCR models | `~/.cache/doctr/` and `~/.cache/huggingface/hub/` |

Other programs can use the same model folders. Check a folder before you delete it.
