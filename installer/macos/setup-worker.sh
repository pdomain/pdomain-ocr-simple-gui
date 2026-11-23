#!/bin/sh
set -eu

PAYLOAD=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
UV_BIN_DIR="${UV_UNMANAGED_INSTALL:-${UV_INSTALL_DIR:-${XDG_BIN_HOME:-${XDG_DATA_HOME:+$XDG_DATA_HOME/../bin}}}}"
UV_BIN_DIR="${UV_BIN_DIR:-$HOME/.local/bin}"
export PATH="$UV_BIN_DIR:$PATH:/opt/homebrew/bin:/usr/local/bin${HOME:+:$HOME/.cargo/bin}"
# The system python3 can be an Apple developer tools installer stub.
export UV_MANAGED_PYTHON=1
export UV_PYTHON_SEARCH_PATH=/var/empty
PYTHON_VERSION="${PD_SIMPLE_GUI_INSTALL_PYTHON:-3.13}"

probe() {
    application_support="$HOME/Library/Application Support/pdomain-ocr-simple-gui"
    model_hub=${HF_HUB_CACHE:-${HUGGINGFACE_HUB_CACHE:-${HF_HOME:-${XDG_CACHE_HOME:-$HOME/.cache}/huggingface}/hub}}
    printf 'Applications: /Applications when available, otherwise %s/Applications\n' "$HOME"
    printf 'Projects, uploads, and outputs by default: %s\n' "${PD_OCR_SIMPLE_GUI_DATA_ROOT:-$application_support}"
    printf 'Settings by default: %s\n' "${PD_OCR_SIMPLE_GUI_CONFIG_ROOT:-$application_support}"
    printf 'App cache: %s\n' "${PD_OCR_SIMPLE_GUI_CACHE_ROOT:-$HOME/Library/Caches/pdomain-ocr-simple-gui}"
    printf 'OCR models by default: %s/models--pdomain--pdomain-ocr-models\n' "$model_hub"
    if ! command -v uv >/dev/null 2>&1; then
        printf '%s\n' 'uv: Required. Setup will install it.' 'Python: uv will find or download a compatible version.'
        return
    fi
    printf '%s\n' 'uv: Already installed.'
    if uv python find --no-project --no-python-downloads -- "$PYTHON_VERSION" >/dev/null 2>&1; then
        printf '%s\n' 'Python: A compatible version is already installed.'
    else
        printf '%s\n' 'Python: uv will find or download a compatible version.'
    fi
    root=$(uv tool dir 2>/dev/null) || return 0
    python="$root/pdomain-ocr-simple-gui/bin/python"
    if [ -x "$python" ]; then
        if installed_locations=$("$python" "$PAYLOAD/native.py" --remove-preview 2>/dev/null); then
            printf '\nCurrent installation:\n%s\n' "$installed_locations" | sed '/^OCR_SETUP_/d'
        fi
        "$python" -I -c '
from pdomain_ocr_simple_gui.app_preferences import AppPreferencesStore
from pdomain_ocr_simple_gui.cache_configuration import apply_saved_model_cache_location
from pdomain_ocr_simple_gui.locations import get_locations
from pdomain_ocr_simple_gui.routes.model_cache import get_model_cache_status

path = get_locations().preferences_path
if path.is_file() and AppPreferencesStore(path).read_app().get("auto_check_updates") is False:
    print("OCR_SETUP_UPDATES disabled", flush=True)
apply_saved_model_cache_location()
if get_model_cache_status(include_layout=True).cached:
    print("OCR_SETUP_MODELS cached", flush=True)
' 2>/dev/null || :
    fi
}

working_tesseract() {
    command -v tesseract >/dev/null 2>&1 || return 1
    tesseract --version >/dev/null 2>&1 || return 1
    languages=$(tesseract --list-langs 2>/dev/null) || return 1
    printf '%s\n' "$languages" | awk '
        /^[[:alnum:]_\/-]+$/ && $0 != "osd" && $0 != "equ" { found = 1 }
        END { exit !found }
    '
}

probe_tesseract() {
    if working_tesseract; then
        return 0
    fi
    if command -v brew >/dev/null 2>&1; then
        return 10
    fi
    return 11
}

install_tesseract() {
    if working_tesseract; then
        printf 'Using existing Tesseract at %s.\n' "$(command -v tesseract)"
        return 0
    fi
    if ! command -v brew >/dev/null 2>&1; then
        printf '%s\n' 'Homebrew is unavailable. Install it from brew.sh or skip Tesseract.' >&2
        return 1
    fi
    printf '%s\n' 'OCR_SETUP_STAGE Installing Tesseract with Homebrew' 'Running brew install tesseract.'
    if ! brew install tesseract </dev/null; then
        printf '%s\n' 'Homebrew could not install Tesseract. Review the log or skip Tesseract and retry.' >&2
        return 1
    fi
    if ! working_tesseract; then
        printf '%s\n' 'Tesseract or its language data could not be verified. Review the log or skip Tesseract and retry.' >&2
        return 1
    fi
    printf 'Tesseract is ready at %s.\n' "$(command -v tesseract)"
}

download_models() {
    printf '%s\n' 'OCR_SETUP_STAGE Downloading OCR models'
    "$python" -I -u -c '
from threading import Event
from pdomain_ocr_simple_gui.cache_configuration import apply_saved_model_cache_location
from pdomain_ocr_simple_gui.model_download import ensure_model_download, snapshot

apply_saved_model_cache_location()
finished = Event()
ensure_model_download(finished.set, source="installer", include_layout=True)
previous = None
while not finished.wait(0.25):
    status = snapshot()
    if status.progress_message and status.progress_message != previous:
        print(status.progress_message)
        previous = status.progress_message
    print(f"OCR_SETUP_PROGRESS {status.bytes_downloaded} {status.bytes_total or 0}")
result = snapshot()
if result.state != "succeeded":
    raise SystemExit(result.error or "OCR model download failed.")
print("OCR models are ready.")
'
}

install_app() {
    case "$1 $2" in
        'download enabled' | 'download disabled' | 'skip enabled' | 'skip disabled') ;;
        *)
            printf '%s\n' 'Invalid setup options.' >&2
            return 2
            ;;
    esac
    case "$3" in
        skip) ;;
        reuse)
            if ! working_tesseract; then
                printf '%s\n' 'The existing Tesseract is no longer usable. Select it again to recheck.' >&2
                return 1
            fi
            printf 'Using existing Tesseract at %s.\n' "$(command -v tesseract)"
            ;;
        brew) install_tesseract || return 1 ;;
        *)
            printf '%s\n' 'Invalid Tesseract option.' >&2
            return 2
            ;;
    esac
    ownership=$(mktemp -d)
    trap 'rm -rf "$ownership"' EXIT
    touch "$ownership/.nobackup"
    PD_OCR_NATIVE_OWNERSHIP_DIR="$ownership"
    export PD_OCR_NATIVE_OWNERSHIP_DIR
    if [ -f "$PAYLOAD/bundled-wheel.path" ]; then
        PD_SIMPLE_GUI_INSTALL_WHEEL="$PAYLOAD/$(cat "$PAYLOAD/bundled-wheel.path")"
        export PD_SIMPLE_GUI_INSTALL_WHEEL
    fi
    if [ -f "$PAYLOAD/local-ops-wheel.path" ]; then
        PD_SIMPLE_GUI_LOCAL_OPS_WHEEL="$PAYLOAD/$(cat "$PAYLOAD/local-ops-wheel.path")"
        export PD_SIMPLE_GUI_LOCAL_OPS_WHEEL
    fi
    printf '%s\n' 'OCR_SETUP_STAGE Installing OCR Simple GUI'
    /bin/sh "$PAYLOAD/install.sh" --no-appimage -y
    root=$(uv tool dir)
    python="$root/pdomain-ocr-simple-gui/bin/python"
    printf '%s\n' 'OCR_SETUP_STAGE Adding OCR Simple GUI to Applications'
    app_path=$("$python" "$PAYLOAD/native.py" --integrate-only --mac-applications \
        --mac-setup-executable "$PAYLOAD/../../MacOS/launch" \
        --mac-window-executable "$PAYLOAD/OCRWindow")
    "$python" -I -c '
import sys
from pdomain_ops.suite.prefs import LocalFilePrefs
from pdomain_ocr_simple_gui.app_preferences import AppPreferencesStore
from pdomain_ocr_simple_gui.constants import APP_ID
from pdomain_ocr_simple_gui.locations import get_locations

legacy = LocalFilePrefs().read().apps.get(APP_ID, {})
AppPreferencesStore(get_locations().preferences_path).patch_app(
    {"auto_check_updates": sys.argv[1] == "enabled"}, legacy_payload=legacy
)
' "$2"
    if [ "$1" = download ]; then
        download_models
    else
        "$python" -I -c '
from pdomain_ocr_simple_gui.cache_configuration import apply_saved_model_cache_location
from pdomain_ocr_simple_gui.model_download import claim_cached_models

apply_saved_model_cache_location()
claim_cached_models(source="installer", include_layout=True)
'
    fi
    installed_locations=$("$python" "$PAYLOAD/native.py" --remove-preview)
    printf '%s\n' "$installed_locations" | sed '/^OCR_SETUP_/d'
    printf 'OCR_SETUP_APP %s\n' "$app_path"
}

case "${1:-}" in
    probe) probe ;;
    probe-tesseract) probe_tesseract ;;
    install)
        if [ "$#" -eq 3 ] || [ "$#" -eq 4 ]; then
            install_app "$2" "$3" "${4:-skip}"
        else
            exit 2
        fi
        ;;
    *)
        printf '%s\n' 'Usage: setup-worker.sh probe | probe-tesseract | install {download|skip} {enabled|disabled} [skip|reuse|brew]' >&2
        exit 2
        ;;
esac
