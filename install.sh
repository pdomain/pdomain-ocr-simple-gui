#!/bin/sh
set -eu

# A script-only Mac app can start under Rosetta. uname then says x86_64, and
# current PyTorch has no macOS Intel wheel. Switch to arm64 before any download.
if [ "$(uname -s)" = "Darwin" ]; then
    _translated=$(/usr/sbin/sysctl -n sysctl.proc_translated 2>/dev/null || true)
    if [ "$_translated" = "1" ]; then
        if [ "${PD_OCR_NATIVE_ARM64:-}" = "1" ]; then
            echo "Could not switch this Apple Silicon Mac out of Rosetta." >&2
            exit 1
        fi
        PD_OCR_NATIVE_ARM64=1
        export PD_OCR_NATIVE_ARM64
        if [ -f "$0" ]; then
            exec /usr/bin/arch -arm64 /bin/sh "$0" "$@"
        fi
        echo "This terminal is running under Rosetta. Open Terminal and run the installer again." >&2
        exit 1
    fi
fi

# Install pdomain-ocr-simple-gui as a standalone tool using uv.
#
# Pulls the wheel from the latest non-prerelease GitHub Release of
# pdomain/pdomain-ocr-simple-gui and installs it via `uv tool install`.
# Uses `gh` if available (and authenticated); otherwise falls back to the
# public GitHub Releases API via curl.
#
# AppImage installer (preferred on supported desktops):
#   On Linux x86_64 with DISPLAY and python3 available, the script downloads
#   and runs the AppImage wizard from the latest release. With -y, a
#   Wayland-only session can also use the AppImage without opening a window.
#   If the AppImage is unavailable or the download fails, use the uv-tool path.
#   Pass --no-appimage or set NO_APPIMAGE=1 to skip the AppImage path.
#
# Browser mode (default):
#   The app runs as a local web server and opens your default web browser
#   automatically when launched.  No native window or Qt library is required.
#
# GPU auto-enable:
#   When nvidia-smi reports a CUDA version, the install passes
#   `--torch-backend auto`, so uv picks the PyTorch CUDA build that matches
#   the driver. OCR runs on that PyTorch build. This app does not install
#   CuPy. pdomain-book-tools is published on the self-hosted pdomain-index-pip
#   PEP 503 index, so the wheel's Requires-Dist entry resolves when we pass
#   --extra-index-url to uv.
#
# Confirmation gates:
#   The script prompts before auto-installing uv and before `uv tool install`.
#   Gates read from /dev/tty (not stdin), so they work correctly under
#   `curl ... | sh`. In headless environments (CI, cron, docker without -t),
#   gates auto-proceed. Pass -y / --yes or set ASSUME_YES=1 to skip all
#   prompts unconditionally.
#
# Usage:
#   curl -sSL https://raw.githubusercontent.com/pdomain/pdomain-ocr-simple-gui/master/install.sh | sh
#
# Unattended (skip all confirmation prompts):
#   curl -sSL https://raw.githubusercontent.com/pdomain/pdomain-ocr-simple-gui/master/install.sh | sh -s -- -y
#   ASSUME_YES=1 curl -sSL https://raw.githubusercontent.com/pdomain/pdomain-ocr-simple-gui/master/install.sh | sh
#
# Skip AppImage wizard (force uv-tool script path):
#   curl -sSL .../install.sh | sh -s -- --no-appimage
#   NO_APPIMAGE=1 curl -sSL .../install.sh | sh

REPO="pdomain/pdomain-ocr-simple-gui"
PYTHON_VERSION="${PD_SIMPLE_GUI_INSTALL_PYTHON:-3.13}"
ASSUME_YES="${ASSUME_YES:-0}"
NO_APPIMAGE="${NO_APPIMAGE:-0}"
DOWNLOAD_MODELS=0
# Minimum uv version required by this project (matches pyproject.toml
# [tool.uv] required-version). Update here whenever pyproject.toml changes.
MIN_UV_VERSION="0.11.16"

# ---------------------------------------------------------------------------
# Parse flags: -y / --yes / --no-appimage
# ---------------------------------------------------------------------------
for _arg in "$@"; do
    case "$_arg" in
        -y | --yes) ASSUME_YES=1 ;;
        --no-appimage) NO_APPIMAGE=1 ;;
        --download-models) DOWNLOAD_MODELS=1; NO_APPIMAGE=1 ;;
    esac
done

# ---------------------------------------------------------------------------
# TTY detection -- MUST use /dev/tty, not [ -t 0 ].
# Under `curl ... | sh`, fd 0 is the piped script, so [ -t 0 ] is false even
# in a real terminal. The controlling terminal is still reachable via /dev/tty.
#
# Implementation note: `if { exec 3</dev/tty; } ...` exits the script in dash
# when the redirect fails, even inside an `if` condition. The safe
# cross-shell pattern is to probe in a subshell first, then exec in the
# main shell only when the probe succeeded.
# ---------------------------------------------------------------------------
HAS_TTY=0
if sh -c "exec 3</dev/tty" 2>/dev/null; then
    exec 3</dev/tty
    HAS_TTY=1
fi

# prompt_yn "Question?" "Y"   ($2 = default: Y or N) -> returns 0 for yes
prompt_yn() {
    # auto-yes flag
    [ "$ASSUME_YES" = "1" ] && return 0
    # headless -- take the default (which for install gates is "proceed")
    if [ "$HAS_TTY" != "1" ]; then return 0; fi
    _def="$2"
    _hint="[Y/n]"
    [ "$_def" = "N" ] && _hint="[y/N]"
    printf '%s %s ' "$1" "$_hint" >/dev/tty
    read -r _ans <&3 || _ans=""
    [ -z "$_ans" ] && _ans="$_def"
    case "$_ans" in y | Y | yes | YES) return 0 ;; *) return 1 ;; esac
}

# ---------------------------------------------------------------------------
# Marker file: records that WE bootstrapped uv, so uninstall.sh can offer to
# remove it with the correct default.
# ---------------------------------------------------------------------------
_MARKER_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/pdomain-ocr-simple-gui"
_MARKER="$_MARKER_DIR/uv-installed-by-installer"

# ---------------------------------------------------------------------------
# Install uv if not already present -- with a confirmation gate.
# ---------------------------------------------------------------------------
_UV_BIN_DIR="${UV_UNMANAGED_INSTALL:-${UV_INSTALL_DIR:-${XDG_BIN_HOME:-${XDG_DATA_HOME:+$XDG_DATA_HOME/../bin}}}}"
_UV_BIN_DIR="${_UV_BIN_DIR:-$HOME/.local/bin}"
if ! command -v uv >/dev/null 2>&1 && [ -x "$_UV_BIN_DIR/uv" ]; then
    export PATH="$_UV_BIN_DIR:$PATH"
fi

bootstrap_uv() (
    # Materialize the downloader output so a failed curl cannot be hidden by
    # a successful shell. Keep cleanup local to this bootstrap operation.
    _UV_BOOTSTRAP_DIR=$(mktemp -d "${TMPDIR:-/tmp}/pdomain-uv-bootstrap.XXXXXX") || return "$?"
    trap 'rm -rf "$_UV_BOOTSTRAP_DIR"' 0
    trap 'exit 129' HUP
    trap 'exit 130' INT
    trap 'exit 143' TERM
    curl -LsSf https://astral.sh/uv/install.sh -o "$_UV_BOOTSTRAP_DIR/install.sh" || return "$?"
    UV_INSTALL_DIR="$_UV_BIN_DIR" UV_NO_MODIFY_PATH=1 sh "$_UV_BOOTSTRAP_DIR/install.sh" || return "$?"
    if [ ! -x "$_UV_BIN_DIR/uv" ] || ! "$_UV_BIN_DIR/uv" --version >/dev/null 2>&1; then
        printf '%s\n' "The uv installer did not provide a working executable at $_UV_BIN_DIR/uv." >&2
        return 1
    fi
)

if ! command -v uv >/dev/null 2>&1; then
    if prompt_yn "uv is not installed. Install it now via astral.sh/uv/install.sh?" "Y"; then
        echo "Installing uv..."
        _UVX_EXISTED=0
        if [ -e "$_UV_BIN_DIR/uvx" ] || [ -L "$_UV_BIN_DIR/uvx" ]; then _UVX_EXISTED=1; fi
        if ! bootstrap_uv; then
            printf '%s\n' 'uv installation failed. Fix the error above and retry this installer.' >&2
            exit 1
        fi
        export PATH="$_UV_BIN_DIR:$PATH"
        # Record that this installer bootstrapped uv
        mkdir -p "$_MARKER_DIR"
        touch "$_MARKER"
        if [ -n "${PD_OCR_NATIVE_OWNERSHIP_DIR:-}" ]; then
            command -v uv >"$PD_OCR_NATIVE_OWNERSHIP_DIR/uv-created"
            if [ "$_UVX_EXISTED" = 0 ] && [ -x "$_UV_BIN_DIR/uvx" ]; then
                printf '%s\n' "$_UV_BIN_DIR/uvx" >"$PD_OCR_NATIVE_OWNERSHIP_DIR/uvx-created"
            fi
        fi
    else
        echo ""
        echo "uv is required to install pdomain-ocr-simple-gui."
        echo "Install it manually:"
        echo "  curl -LsSf https://astral.sh/uv/install.sh | sh"
        echo "Then re-run this installer."
        exit 1
    fi
fi

# ---------------------------------------------------------------------------
# Version guard: ensure the installed uv is >= MIN_UV_VERSION.
# Bootstrapped uv is always current; this check matters only when the user
# already had an old uv installed before running this script.
# Uses field-by-field numeric compare (POSIX sh -- no `sort -V` assumed).
# ---------------------------------------------------------------------------
_UV_VER_RAW=$(uv --version 2>/dev/null | head -1)
# Format: "uv X.Y.Z (...)" -- extract the X.Y.Z part
_UV_VER=$(printf '%s' "$_UV_VER_RAW" | sed 's/^uv \([0-9][0-9]*\.[0-9][0-9]*\.[0-9][0-9]*\).*/\1/')
if [ -n "$_UV_VER" ] && [ "$_UV_VER" != "$_UV_VER_RAW" ]; then
    # Split installed version
    _UV_MAJOR=${_UV_VER%%.*}
    _UV_REST=${_UV_VER#*.}
    _UV_MINOR=${_UV_REST%%.*}
    _UV_PATCH=${_UV_REST#*.}
    # Split minimum version
    _MIN_MAJOR=${MIN_UV_VERSION%%.*}
    _MIN_REST=${MIN_UV_VERSION#*.}
    _MIN_MINOR=${_MIN_REST%%.*}
    _MIN_PATCH=${_MIN_REST#*.}
    # Field-by-field numeric compare
    _UV_TOO_OLD=0
    if [ "$_UV_MAJOR" -lt "$_MIN_MAJOR" ]; then
        _UV_TOO_OLD=1
    elif [ "$_UV_MAJOR" -eq "$_MIN_MAJOR" ]; then
        if [ "$_UV_MINOR" -lt "$_MIN_MINOR" ]; then
            _UV_TOO_OLD=1
        elif [ "$_UV_MINOR" -eq "$_MIN_MINOR" ]; then
            if [ "$_UV_PATCH" -lt "$_MIN_PATCH" ]; then
                _UV_TOO_OLD=1
            fi
        fi
    fi
    if [ "$_UV_TOO_OLD" = "1" ]; then
        echo ""
        echo "Your installed uv (${_UV_VER}) is older than the required ${MIN_UV_VERSION}."
        echo ""
        echo "To upgrade uv (standalone installs):"
        echo "  uv self update"
        echo ""
        echo "Or reinstall uv from scratch:"
        echo "  curl -LsSf https://astral.sh/uv/install.sh | sh"
        echo ""
        if ! prompt_yn "Your uv (${_UV_VER}) is older than the required ${MIN_UV_VERSION}. Continue anyway?" "N"; then
            echo "Aborted. Please upgrade uv to >= ${MIN_UV_VERSION} and re-run this installer."
            exit 1
        fi
        echo "Continuing despite old uv -- the install may fail."
    fi
fi

# Set to "auto" when CUDA is detected. `uv tool install --torch-backend auto`
# sends only PyTorch packages to the matching PyTorch CUDA index and keeps
# every other package on the normal indexes. Do not add the PyTorch index as
# an extra index: it also hosts old copies of common packages (packaging 24.1
# at most), uv would take those from it, and pdomain-ops needs packaging>=26.
# uv respects --torch-backend in `uv tool` commands since 0.9.19, below
# MIN_UV_VERSION.
TORCH_BACKEND=""
PD_INDEX_URL="https://pdomain.github.io/pdomain-index-pip/simple/"

# Printed when this run will not download the CUDA build of PyTorch.
# The desktop window also has a button that opens the same guide.
print_gpu_setup_hint() {
    echo "This installer does not install the NVIDIA driver. OCR still works on CPU."
    echo "To use an NVIDIA GPU:"
    echo "  1. Install driver 525 or newer: https://www.nvidia.com/en-us/drivers/"
    echo "  2. Reboot if the driver installer asks you to."
    echo "  3. Run nvidia-smi and confirm it lists the GPU."
    echo "  4. Run this installer again. It downloads the CUDA build of PyTorch."
    echo "Step-by-step: https://github.com/pdomain/pdomain-ocr-simple-gui/blob/master/docs/usage/nvidia-gpu-setup.md"
}

# Auto-detect NVIDIA CUDA
if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi >/dev/null 2>&1; then
    CUDA_VER=$(nvidia-smi 2>/dev/null | sed -n 's/.*CUDA \(UMD \)\{0,1\}Version: \([0-9]*\.[0-9]*\).*/\2/p' | head -1)
    if [ -n "$CUDA_VER" ]; then
        TORCH_BACKEND="auto"
        echo "Detected CUDA ${CUDA_VER} -- uv will pick the matching CUDA build of PyTorch."
    else
        echo "nvidia-smi found but could not detect CUDA version -- falling back to CPU."
        print_gpu_setup_hint
    fi
# Detect Apple Silicon (MPS)
elif [ "$(uname)" = "Darwin" ] && [ "$(uname -m)" = "arm64" ]; then
    echo "Detected Apple Silicon -- MPS acceleration will be used automatically."
else
    echo "No GPU detected -- installing CPU-only PyTorch."
    print_gpu_setup_hint
fi

# ---------------------------------------------------------------------------
# Resolve the latest non-prerelease GitHub Release and find the wheel asset.
# ---------------------------------------------------------------------------
# We pin to the asset URL of the .whl on the "latest" Release. The Release
# workflow (.github/workflows/release.yml) attaches both .whl and .tar.gz --
# we install the .whl directly so end users don't need a build toolchain.

WHEEL_URL=""
RELEASE_TAG=""

RELEASE_JSON=""
if [ -n "${PD_SIMPLE_GUI_INSTALL_WHEEL:-}" ]; then
    case "$PD_SIMPLE_GUI_INSTALL_WHEEL" in
        /*.whl) ;;
        *)
            echo "Bundled wheel must be an absolute .whl path." >&2
            exit 1
            ;;
    esac
    if [ ! -f "$PD_SIMPLE_GUI_INSTALL_WHEEL" ]; then
        echo "Bundled wheel does not exist: $PD_SIMPLE_GUI_INSTALL_WHEEL" >&2
        exit 1
    fi
    WHEEL_URL="$PD_SIMPLE_GUI_INSTALL_WHEEL"
    RELEASE_TAG="bundled wheel"
    NO_APPIMAGE=1
else
    if command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; then
        echo "Resolving latest release (gh detected)..."
        # `gh release view --json` returns assets with their download URLs.
        RELEASE_JSON=$(gh release view --repo "$REPO" --json tagName,assets 2>/dev/null || true)
        if [ -n "$RELEASE_JSON" ]; then
            RELEASE_TAG=$(printf '%s' "$RELEASE_JSON" | grep -o '"tagName":"[^"]*"' | head -1 | sed 's/.*"tagName":"\([^"]*\)".*/\1/')
            # Pull the first .whl asset's URL.
            WHEEL_URL=$(printf '%s' "$RELEASE_JSON" |
                tr ',' '\n' |
                grep -o '"url":"[^"]*\.whl"' |
                head -1 |
                sed 's/.*"url":"\([^"]*\)".*/\1/')
        fi
    fi

    if [ -z "$WHEEL_URL" ]; then
        echo "Resolving latest release via GitHub API..."
        RELEASE_JSON=$(curl -sSfL "https://api.github.com/repos/${REPO}/releases/latest" 2>/dev/null || true)
        if [ -z "$RELEASE_JSON" ]; then
            echo "Could not query the GitHub Releases API for ${REPO}." >&2
            echo "   Check your network, or install manually with:" >&2
            echo "     uv tool install git+https://github.com/${REPO}" >&2
            exit 1
        fi
        RELEASE_TAG=$(printf '%s' "$RELEASE_JSON" |
            grep '"tag_name"' | head -1 |
            sed 's/.*"tag_name": *"\([^"]*\)".*/\1/')
        WHEEL_URL=$(printf '%s' "$RELEASE_JSON" |
            grep '"browser_download_url"' |
            grep '\.whl"' |
            head -1 |
            sed 's/.*"browser_download_url": *"\([^"]*\)".*/\1/')
    fi

fi

if [ -z "$WHEEL_URL" ]; then
    echo "Latest release ${RELEASE_TAG:-?} has no wheel asset attached." >&2
    echo "   Cannot install. Please check https://github.com/${REPO}/releases" >&2
    echo "   and report the missing wheel -- or install from source with:" >&2
    echo "     uv tool install git+https://github.com/${REPO}" >&2
    exit 1
fi

echo "Latest release: ${RELEASE_TAG:-(unknown tag)}"
echo "Wheel asset:    ${WHEEL_URL}"
echo "pdomain-index-pip:       ${PD_INDEX_URL}"

# ---------------------------------------------------------------------------
# AppImage installer — preferred on supported Linux desktops.
#
# Supported means: Linux x86_64, DISPLAY set (or WAYLAND_DISPLAY with -y),
# python3 available, an .AppImage asset exists on the release, and
# --no-appimage / NO_APPIMAGE=1 was not passed.
#
# When supported: download the AppImage wizard to ~/.local/bin/, chmod +x,
# and exec it. The wizard waits for confirmation unless -y was passed.
# On ANY failure (no asset, download fails, exec fails), fall through to the
# existing uv-tool path so the user is never left stuck.
# ---------------------------------------------------------------------------
_try_appimage() {
    # Check: AppImage path is not suppressed
    if [ "$NO_APPIMAGE" = "1" ]; then
        return 1
    fi
    # Check: Linux x86_64
    if [ "$(uname -s)" != "Linux" ] || [ "$(uname -m)" != "x86_64" ]; then
        return 1
    fi
    # The Tk wizard needs X11. An unattended desktop install needs no window.
    if [ -z "${DISPLAY:-}" ] && { [ "$ASSUME_YES" != "1" ] || [ -z "${WAYLAND_DISPLAY:-}" ]; }; then
        return 1
    fi
    # Check: python3 available (AppImage wizard requires it)
    if ! command -v python3 >/dev/null 2>&1; then
        return 1
    fi
    # Resolve the AppImage asset URL from the RELEASE_JSON already fetched.
    # The asset name pattern is: pdomain-ocr-simple-gui-installer-x86_64.AppImage
    _APPIMAGE_URL=""
    if [ -n "$RELEASE_JSON" ]; then
        # Try gh-style JSON first (assets array with url field)
        _APPIMAGE_URL=$(printf '%s' "$RELEASE_JSON" |
            tr ',' '\n' |
            grep -o '"url":"[^"]*\.AppImage"' |
            head -1 |
            sed 's/.*"url":"\([^"]*\)".*/\1/' || true)
        # Fall back to GitHub Releases API style (browser_download_url field)
        if [ -z "$_APPIMAGE_URL" ]; then
            _APPIMAGE_URL=$(printf '%s' "$RELEASE_JSON" |
                grep '"browser_download_url"' |
                grep '\.AppImage"' |
                head -1 |
                sed 's/.*"browser_download_url": *"\([^"]*\)".*/\1/' || true)
        fi
    fi
    if [ -z "$_APPIMAGE_URL" ]; then
        # No AppImage asset on this release — fall through to uv-tool path
        return 1
    fi
    # Download the AppImage to ~/.local/bin/
    _APPIMAGE_DEST="${HOME}/.local/bin/pdomain-ocr-simple-gui-installer.AppImage"
    mkdir -p "${HOME}/.local/bin"
    echo "Downloading AppImage installer to ${_APPIMAGE_DEST}..."
    if ! curl -sSfL \
        -H "Accept: application/octet-stream" \
        -o "$_APPIMAGE_DEST" "$_APPIMAGE_URL"; then
        echo "Warning: AppImage download failed; falling back to script install." >&2
        rm -f "$_APPIMAGE_DEST"
        return 1
    fi
    chmod +x "$_APPIMAGE_DEST"
    echo "Launching AppImage installer wizard..."
    echo "(The wizard performs the same gated install steps as this script.)"
    echo ""
    # Exec the AppImage wizard; pass --yes if ASSUME_YES was set.
    if [ "$ASSUME_YES" = "1" ]; then
        APPIMAGE_EXTRACT_AND_RUN=1 exec "$_APPIMAGE_DEST" --yes
    else
        APPIMAGE_EXTRACT_AND_RUN=1 exec "$_APPIMAGE_DEST"
    fi
    # exec replaces the process; this line is never reached on success.
    return 1
}

# Attempt AppImage path; on failure (non-zero return or exec not reached),
# fall through to the uv-tool script path below.
if _try_appimage; then
    # Should never reach here — exec replaces the process.
    exit 0
fi

# ---------------------------------------------------------------------------
# Download the wheel to a temp dir and install.
# ---------------------------------------------------------------------------
TMPDIR=$(mktemp -d)
# shellcheck disable=SC2064
trap "rm -rf '$TMPDIR'" EXIT

WHEEL_FILE="$TMPDIR/$(basename "$WHEEL_URL")"
echo "Downloading wheel..."
# `gh` asset URLs (api.github.com/repos/.../assets/<id>) require an Accept
# header to receive the binary; public browser_download_url variants do not.
# Sending the header for both forms is harmless.
if [ -n "${PD_SIMPLE_GUI_INSTALL_WHEEL:-}" ]; then
    cp "$PD_SIMPLE_GUI_INSTALL_WHEEL" "$WHEEL_FILE"
else
    if ! curl -sSfL \
        -H "Accept: application/octet-stream" \
        -o "$WHEEL_FILE" "$WHEEL_URL"; then
        echo "Failed to download wheel from ${WHEEL_URL}" >&2
        exit 1
    fi
fi

# ---------------------------------------------------------------------------
# Build the GPU label for the summary block.
# ---------------------------------------------------------------------------
if [ -n "$TORCH_BACKEND" ]; then
    _GPU_LABEL="CUDA ${CUDA_VER}"
elif [ "$(uname)" = "Darwin" ] && [ "$(uname -m)" = "arm64" ]; then
    _GPU_LABEL="Apple Silicon / MPS"
else
    _GPU_LABEL="CPU-only"
fi

# ---------------------------------------------------------------------------
# Summary gate -- one prompt immediately before uv tool install.
# ---------------------------------------------------------------------------
echo ""
echo "About to install:"
echo "  Package:  pdomain-ocr-simple-gui ${RELEASE_TAG:-}"
echo "  GPU:      ${_GPU_LABEL}"
echo "  Mode:     Browser (opens your default web browser automatically)"
echo "  Target:   uv tool  (~/.local/bin)"
echo "  Index:    ${PD_INDEX_URL}"
echo ""

if [ -n "$TORCH_BACKEND" ]; then
    echo "Heads up - disk space: the CUDA-flavored PyTorch wheels are a large"
    echo "  download, roughly 2-3 GB. The CPU-only build is far smaller."
    echo "  This can take a while on a slow connection."
    echo ""
fi

if ! prompt_yn "Proceed with install?" "Y"; then
    echo "Aborted."
    exit 0
fi

echo "Installing pdomain-ocr-simple-gui ${RELEASE_TAG:-} from $(basename "$WHEEL_FILE")..."
# Build the install command incrementally so we only emit flags when relevant.
# POSIX sh has no arrays -- use `set --` to manage args.
#
# pdomain-book-tools is published on the self-hosted pdomain-index-pip (GitHub
# Pages PEP 503 index); pass --extra-index-url so uv can resolve the
# Requires-Dist entry that the wheel's METADATA carries.
#
# Browser-only install: plain package, no extra needed. OCR uses PyTorch,
# not CuPy, so this command never passes --with pdomain-book-tools[gpu].
set -- --reinstall "$WHEEL_FILE" --extra-index-url "$PD_INDEX_URL"
if [ -n "${PD_SIMPLE_GUI_LOCAL_OPS_WHEEL:-}" ]; then
    if [ ! -f "$PD_SIMPLE_GUI_LOCAL_OPS_WHEEL" ]; then
        printf '%s\n' 'The local pdomain-ops wheel is missing.' >&2
        exit 1
    fi
    set -- "$@" --with "$PD_SIMPLE_GUI_LOCAL_OPS_WHEEL"
fi
if [ -n "$TORCH_BACKEND" ]; then
    set -- "$@" --torch-backend "$TORCH_BACKEND"
fi
# Copy uv's output to a log so a failure can be checked for an old uv that
# does not know --torch-backend. The exit status travels through a file
# because a pipeline reports only tee's status. `|| _rc=$?` keeps `set -e`
# from ending the group before the status is written.
_UV_LOG="$TMPDIR/uv-install.log"
_UV_STATUS="$TMPDIR/uv-install.status"
if [ -n "${PD_OCR_NATIVE_OWNERSHIP_DIR:-}" ] &&
    [ ! -f "$PD_OCR_NATIVE_OWNERSHIP_DIR/python-before.json" ]; then
    _inventory_uv=$(command -v uv)
    _inventory_path=$PATH
    # uv still probes PATH for python list, even with --managed-python.
    if [ "$(uname -s)" = Darwin ] && [ "${_inventory_uv#/}" != "$_inventory_uv" ]; then
        _inventory_path=/var/empty
    fi
    if PATH="$_inventory_path" "$_inventory_uv" python list --only-installed --managed-python --output-format json \
        >"$PD_OCR_NATIVE_OWNERSHIP_DIR/python-before.tmp" 2>/dev/null; then
        mv "$PD_OCR_NATIVE_OWNERSHIP_DIR/python-before.tmp" "$PD_OCR_NATIVE_OWNERSHIP_DIR/python-before.json"
    fi
fi
# Install Python before dependency resolution so uv cannot start the Apple
# install_name_tool placeholder on Macs without developer tools.
if [ -n "${PD_OCR_NATIVE_OWNERSHIP_DIR:-}" ] && [ "$(uname -s)" = Darwin ] &&
    ! /usr/bin/xcode-select -p >/dev/null 2>&1 &&
    ! uv python find --no-project --no-python-downloads -- "$PYTHON_VERSION" >/dev/null 2>&1; then
    _managed_uv=$(command -v uv)
    case "$_managed_uv" in
        /*) PATH=/var/empty "$_managed_uv" python install --no-bin "$PYTHON_VERSION" ;;
        *) printf '%s\n' 'Setup could not locate uv to install Python.' >&2; exit 1 ;;
    esac
fi
{
    _rc=0
    uv tool install --python "$PYTHON_VERSION" "$@" 2>&1 || _rc=$?
    echo "$_rc" >"$_UV_STATUS"
} | tee "$_UV_LOG"
_UV_RC=$(cat "$_UV_STATUS")
if [ "$_UV_RC" != "0" ]; then
    if [ -n "$TORCH_BACKEND" ] && grep -q -- "torch-backend" "$_UV_LOG"; then
        echo "" >&2
        echo "Your uv does not support --torch-backend. Update it, then re-run this installer:" >&2
        echo "  uv self update" >&2
    fi
    exit "$_UV_RC"
fi

if [ "$DOWNLOAD_MODELS" = 1 ]; then
    _ocr_python="$(uv tool dir)/pdomain-ocr-simple-gui/bin/python"
    "$_ocr_python" -I -u -c '
from pdomain_ocr_simple_gui.cache_configuration import apply_saved_model_cache_location
from pdomain_ocr_simple_gui.model_download import ensure_model_download, snapshot
from threading import Event

apply_saved_model_cache_location()
finished = Event()
ensure_model_download(finished.set, source="installer", include_layout=True)
previous = None
while not finished.wait(0.25):
    message = snapshot().progress_message
    if message and message != previous:
        print(message, flush=True)
        previous = message
result = snapshot()
if result.state != "succeeded":
    raise SystemExit(result.error or "OCR model download failed.")
print("DocTR OCR models and page layout files are ready.")
'
fi

echo ""
echo "Done! Launch pdomain-ocr-simple-gui:"
echo ""
echo "  pdomain-ocr-simple-gui"
echo "  (the app opens your default web browser automatically)"
echo ""
echo "  To suppress the browser auto-open (headless/CI/docker):"
echo "  pdomain-ocr-simple-gui --no-browser"
echo "  then open the URL printed by the app (usually http://localhost:12080)"
echo ""
echo "If 'pdomain-ocr-simple-gui' is not found, add uv's tool bin to your PATH:"
echo "  export PATH=\"\$HOME/.local/bin:\$PATH\""
