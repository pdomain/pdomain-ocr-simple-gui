#!/bin/sh
set -eu

SOURCE=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
ROOT=$(CDPATH='' cd -- "$SOURCE/../.." && pwd)
OUT=${1:-"$ROOT/dist"}
WHEEL=${2:-}
OPS_WHEEL=${3:-}
if [ -n "$WHEEL" ]; then
    case "$WHEEL" in
        *.whl) ;;
        *)
            echo 'Expected a .whl file' >&2
            exit 1
            ;;
    esac
    if [ ! -f "$WHEEL" ]; then
        printf 'Wheel does not exist: %s\n' "$WHEEL" >&2
        exit 1
    fi
fi
if [ -n "$OPS_WHEEL" ]; then
    case "${OPS_WHEEL##*/}" in
        pdomain_ops-*.whl) ;;
        *) printf '%s\n' 'Expected a pdomain_ops wheel for the local dependency override.' >&2; exit 1 ;;
    esac
    if [ -z "$WHEEL" ] || [ ! -f "$OPS_WHEEL" ]; then
        printf '%s\n' 'The local dependency override requires both wheels.' >&2
        exit 1
    fi
fi
mkdir -p "$OUT"
OUT=$(CDPATH='' cd -- "$OUT" && pwd)
BUNDLE="$OUT/Install OCR Simple GUI.app"
CONTENTS="$BUNDLE/Contents"
mkdir -p "$CONTENTS/MacOS" "$CONTENTS/Resources/payload"
touch "$OUT/.nobackup"
PAYLOAD="$CONTENTS/Resources/payload"
cp "$ROOT/install.sh" "$ROOT/uninstall.sh" "$SOURCE/install-native.sh" "$SOURCE/dialog.applescript" "$PAYLOAD/"
cp "$SOURCE/../unix/native.py" "$PAYLOAD/native.py"
cp "$SOURCE/../unix/shared_cleanup.py" "$PAYLOAD/shared_cleanup.py"
cp "$SOURCE/setup-worker.sh" "$PAYLOAD/"
rm -f "$PAYLOAD/bundled-wheel.path" "$PAYLOAD/local-ops-wheel.path" "$PAYLOAD"/*.whl
if [ -n "$WHEEL" ]; then
    cp "$WHEEL" "$PAYLOAD/"
    basename "$WHEEL" >"$PAYLOAD/bundled-wheel.path"
fi
if [ -n "$OPS_WHEEL" ]; then
    cp "$OPS_WHEEL" "$PAYLOAD/"
    basename "$OPS_WHEEL" >"$PAYLOAD/local-ops-wheel.path"
fi
cat >"$CONTENTS/MacOS/launch" <<'SCRIPT'
#!/bin/sh
set -eu
# Launch Services can start a script-only app under Rosetta. uname then says
# x86_64 and the PyTorch install looks for an Intel wheel that does not exist.
if [ "$(uname -s)" = "Darwin" ]; then
    _translated=$(/usr/sbin/sysctl -n sysctl.proc_translated 2>/dev/null || true)
    if [ "$_translated" = "1" ]; then
        if [ "${PD_OCR_NATIVE_ARM64:-}" = "1" ]; then
            echo "Could not switch this Apple Silicon Mac out of Rosetta." >&2
            exit 1
        fi
        PD_OCR_NATIVE_ARM64=1
        export PD_OCR_NATIVE_ARM64
        exec /usr/bin/arch -arm64 /bin/sh "$0" "$@"
    fi
fi
CONTENTS=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
exec /bin/sh "$CONTENTS/Resources/payload/install-native.sh"
SCRIPT
chmod +x "$CONTENTS/MacOS/launch"
if [ "$(uname -s)" = Darwin ]; then
    /usr/bin/xcrun --sdk macosx swiftc -swift-version 5 -target arm64-apple-macos14.0 \
        "$SOURCE/Setup.swift" -o "$CONTENTS/MacOS/launch"
    /usr/bin/xcrun --sdk macosx swiftc -swift-version 5 -target arm64-apple-macos14.0 \
        "$SOURCE/OCRWindow.swift" -o "$PAYLOAD/OCRWindow"
fi
cat >"$CONTENTS/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>Install OCR Simple GUI</string>
<key>CFBundleIdentifier</key><string>org.pdomain.ocr-simple-gui.installer</string>
<key>CFBundleExecutable</key><string>launch</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>LSUIElement</key><true/>
</dict></plist>
PLIST

if [ -n "$WHEEL" ]; then
    # Build from a clean archive every time: zip updates would keep old members.
    ZIP_DIR=$(mktemp -d "$OUT/.installer-zip.XXXXXX")
    trap 'rm -rf "$ZIP_DIR"' EXIT
    trap 'exit 1' HUP INT TERM
    ARCHIVE="$ZIP_DIR/OCR-Simple-GUI-Installer.zip"
    if [ "$(uname -s)" = Darwin ]; then
        /usr/bin/ditto -c -k --keepParent "$BUNDLE" "$ARCHIVE"
    else
        (cd "$OUT" && zip -qry "$ARCHIVE" "Install OCR Simple GUI.app")
    fi
    mv "$ARCHIVE" "$OUT/OCR-Simple-GUI-Installer.zip"
fi
printf '%s\n' "$BUNDLE"
