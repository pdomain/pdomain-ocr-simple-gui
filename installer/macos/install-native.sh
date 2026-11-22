#!/bin/sh
set -eu

# Launch Services can start this script-only app under Rosetta. Switch before
# any temp files or downloads. install.sh repeats the check for a direct run.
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

PAYLOAD=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
DIALOG="$PAYLOAD/dialog.applescript"
UV_BIN_DIR="${UV_UNMANAGED_INSTALL:-${UV_INSTALL_DIR:-${XDG_BIN_HOME:-${XDG_DATA_HOME:+$XDG_DATA_HOME/../bin}}}}"
UV_BIN_DIR="${UV_BIN_DIR:-$HOME/.local/bin}"
# Finder starts apps without the package-manager paths from the user's shell.
export PATH="$UV_BIN_DIR:$PATH:/opt/homebrew/bin:/usr/local/bin${HOME:+:$HOME/.cargo/bin}"

INSTALL_LOG_DIR=$(mktemp -d)
touch "$INSTALL_LOG_DIR/.nobackup"
INSTALL_LOG="$INSTALL_LOG_DIR/install.log"
PROGRESS_PID=''
cleanup() {
    if [ -n "$PROGRESS_PID" ]; then
        kill "$PROGRESS_PID" 2>/dev/null || :
        wait "$PROGRESS_PID" 2>/dev/null || :
    fi
    rm -rf "$INSTALL_LOG_DIR"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

PYTHON_VERSION="${PD_SIMPLE_GUI_INSTALL_PYTHON:-3.13}"
if command -v uv >/dev/null 2>&1; then
    UV_STATUS='uv: Already installed.'
    if uv python find --system --no-project --no-python-downloads -- "$PYTHON_VERSION" >/dev/null 2>&1; then
        PYTHON_STATUS='Python: A compatible version is already installed.'
    else
        PYTHON_STATUS='Python: uv will find or download a compatible version.'
    fi
else
    UV_STATUS='uv: Required. The installer will add it for this account.'
    PYTHON_STATUS='Python: uv will find or download a compatible version.'
fi

CONFIRM_STATUS=0
/usr/bin/osascript "$DIALOG" confirm "Install OCR Simple GUI and required Python packages in your user account?

$UV_STATUS
$PYTHON_STATUS
PyTorch and the other OCR libraries will go into the app's own environment." >"$INSTALL_LOG" 2>&1 || CONFIRM_STATUS=$?
if [ "$CONFIRM_STATUS" -ne 0 ]; then
    if [ "$CONFIRM_STATUS" -eq 1 ] && grep -Fq '(-128)' "$INSTALL_LOG"; then
        exit 0
    fi
    cat "$INSTALL_LOG" >&2
    exit "$CONFIRM_STATUS"
fi

PD_OCR_NATIVE_OWNERSHIP_DIR="$INSTALL_LOG_DIR/ownership"
mkdir -p "$PD_OCR_NATIVE_OWNERSHIP_DIR"
export PD_OCR_NATIVE_OWNERSHIP_DIR

while :; do
    /usr/bin/osascript "$DIALOG" progress "Installing OCR Simple GUI. Downloads can take several minutes. Closing this window does not stop the install." >/dev/null 2>&1 &
    PROGRESS_PID=$!
    INSTALL_STATUS=0
    if [ -f "$PAYLOAD/bundled-wheel.path" ]; then
        PD_SIMPLE_GUI_INSTALL_WHEEL="$PAYLOAD/$(cat "$PAYLOAD/bundled-wheel.path")"
        export PD_SIMPLE_GUI_INSTALL_WHEEL
    fi
    /bin/sh "$PAYLOAD/install.sh" --no-appimage -y >"$INSTALL_LOG" 2>&1 || INSTALL_STATUS=$?
    if [ "$INSTALL_STATUS" = 0 ]; then
        TOOL_ROOT=$(uv tool dir) || INSTALL_STATUS=$?
        if [ "$INSTALL_STATUS" = 0 ]; then
            "$TOOL_ROOT/pdomain-ocr-simple-gui/bin/python" "$PAYLOAD/native.py" --integrate-only >>"$INSTALL_LOG" 2>&1 || INSTALL_STATUS=$?
        fi
    fi
    kill "$PROGRESS_PID" 2>/dev/null || :
    wait "$PROGRESS_PID" 2>/dev/null || :
    PROGRESS_PID=''
    if [ "$INSTALL_STATUS" = 0 ]; then
        /usr/bin/osascript "$DIALOG" "done" "Installation complete. Open OCR Simple GUI in your Applications folder."
        exit 0
    fi
    DETAILS=$(tail -c 5000 "$INSTALL_LOG")
    if ! /usr/bin/osascript "$DIALOG" confirm "Installation failed. Choose Continue to retry.

$DETAILS" >"$INSTALL_LOG" 2>&1; then
        exit 1
    fi
done
