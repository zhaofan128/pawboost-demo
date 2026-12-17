#!/usr/bin/env bash
# One-command test run: JS syntax check + unit tests + E2E.
# Writes tests/last-run-report.txt; exits non-zero if any step fails.
# Env: PYTHON=/path/to/python (default python3), PAWBOOST_SKIP_CDN=1 for offline.
set -u
cd "$(dirname "$0")/.."
PYTHON="${PYTHON:-python3}"
REPORT="tests/last-run-report.txt"
: > "$REPORT"
fail=0
run() {
  echo "== $1 ==" | tee -a "$REPORT"
  shift
  "$@" 2>&1 | tee -a "$REPORT"
  local rc=${PIPESTATUS[0]}
  if [ "$rc" -eq 0 ]; then
    echo "-- OK" | tee -a "$REPORT"
  else
    echo "-- FAILED (exit $rc)" | tee -a "$REPORT"
    fail=1
  fi
}
# Extract the inline script and syntax-check it with Node.
TMPJS="$(mktemp -t pawboost-inline-XXXXXX.js)"
trap 'rm -f "$TMPJS"' EXIT
"$PYTHON" - "$TMPJS" <<'PY'
import re, sys
html = open('index.html').read()
open(sys.argv[1], 'w').write(re.search(r'<script>(.*?)</script>', html, re.S).group(1))
PY
run "generate image fixtures (if missing)" "$PYTHON" tests/gen_fixtures.py
run "JS syntax (node --check)" node --check "$TMPJS"
run "unit tests" node tests/unit.test.mjs
run "E2E (headless Chromium, CSP enforced)" "$PYTHON" tests/e2e_test.py
if [ "$fail" -ne 0 ]; then
  echo "RESULT: FAIL — see $REPORT" | tee -a "$REPORT"
  exit 1
fi
echo "RESULT: PASS" | tee -a "$REPORT"
