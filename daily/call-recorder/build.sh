#!/bin/sh
# Build the Call recorder Mac recorder (ScreenCaptureKit + Apple on-device speech) into ~/CallRecorder/bin/call-recorder.
# Writes nothing inside this folder.
#   --if-needed   build only when the binary is missing or older than this folder's VERSION
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="${CALL_RECORDER_BIN:-$HOME/CallRecorder/bin}"
WANT="$(cat "$HERE/VERSION")"
if [ "$1" = "--if-needed" ] && [ -x "$OUT/call-recorder" ] && [ "$(cat "$OUT/.call-recorder-version" 2>/dev/null)" = "$WANT" ]; then
  echo "Call recorder $WANT ready: $OUT/call-recorder"
  exit 0
fi
if ! command -v swiftc >/dev/null 2>&1; then
  echo "NEEDS APPLE DEVELOPER TOOLS: run  xcode-select --install  then try again."
  exit 2
fi
umask 077
mkdir -p "$OUT"
[ -n "$CALL_RECORDER_BIN" ] || chmod 700 "$HOME/CallRecorder" 2>/dev/null || true  # folder names carry meeting names
TMP="$OUT/.call-recorder-build.$$"
swiftc -O "$HERE/main.swift" -o "$TMP" \
  -Xlinker -sectcreate -Xlinker __TEXT -Xlinker __info_plist -Xlinker "$HERE/Info.plist" 2>&1 | grep -E "error" || true
if [ ! -x "$TMP" ]; then rm -f "$TMP"; echo "BUILD FAILED"; exit 1; fi
mv -f "$TMP" "$OUT/call-recorder"
printf '%s\n' "$WANT" > "$OUT/.call-recorder-version"
echo "Built Call recorder $WANT: $OUT/call-recorder"
