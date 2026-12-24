#!/bin/sh
# Runs every tool's tests. PYTHON=path picks another Python.
cd "$(dirname "$0")" || exit 1
PY=${PYTHON:-python3}
bad=0
for d in testing/sealed-test testing/design-facts making/design-to-print daily/camera-prompter; do
  echo "== $d"; (cd "$d" && "$PY" -B -m unittest) || bad=1
done
echo "== making/inside-view"
if [ -n "$INSIDEVIEW_CHROME" ]; then (cd making/inside-view && "$PY" -B run.py selftest --browser) || bad=1
else (cd making/inside-view && "$PY" -B run.py selftest) || bad=1; fi
echo "== daily/call-recorder"
if [ "$(uname)" = Darwin ] && command -v swiftc >/dev/null; then
  t=$(mktemp -d); (cd daily/call-recorder && CALL_RECORDER_BIN="$t" ./build.sh) || bad=1; rm -r "$t"
else echo "skipped: needs a Mac with Apple's command line tools"; fi
[ $bad = 0 ] && echo "ALL PASS" || echo "SOMETHING FAILED"
exit $bad
