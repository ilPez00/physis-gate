#!/usr/bin/env bash
# Impact-mode e2e smoke (real binary required).
#
# Builds a temp repo from the treacherous-rename fixture, applies the
# pct -> percent rename (checkout.py missed, exactly like the demo), runs
# impact.py, and asserts the report names the affected call sites with
# honest coverage language. Also covers the no-changes case.
# Binary resolution: $PHYSIS_BIN, ~/.local/bin/physis, else pinned download.
set -uo pipefail
cd "$(dirname "$0")"
ROOT="$PWD"

BIN="${PHYSIS_BIN:-$HOME/.local/bin/physis}"
if [ ! -x "$BIN" ]; then
  V="1.10.0"
  SHA="97a3181ed76be3832207d8ebbdc6e6ce61d27993385ce5b23e804147ff0f22d6"
  TMP="$(mktemp -d)"
  URL="https://github.com/ilPez00/physis-computer/releases/download/v${V}/physis-${V}-linux-x86_64.tar.gz"
  echo "downloading pinned physis $V (sha256-verified)…"
  curl -fsSL "$URL" -o "$TMP/physis.tar.gz" || { echo "FAIL: download"; exit 1; }
  echo "$SHA  $TMP/physis.tar.gz" | sha256sum -c - >/dev/null || { echo "FAIL: checksum"; exit 1; }
  tar xzf "$TMP/physis.tar.gz" -C "$TMP"
  BIN="$TMP/physis-${V}-linux-x86_64/physis"
fi
[ -x "$BIN" ] || { echo "FAIL: no executable physis binary at $BIN"; exit 1; }
echo "binary: $BIN ($("$BIN" --version 2>/dev/null | head -1))"

fails=0
check() { # check <name> <condition:0/1>
  if [ "$2" -eq 0 ]; then echo "PASS $1"; else echo "FAIL $1"; fails=$((fails + 1)); fi
}

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# --- case 1: rename applied, checkout.py missed -------------------------
mkdir -p "$WORK/repo1" "$WORK/out1"
cp "$ROOT/examples/treacherous-rename/fixture/"*.py "$WORK/repo1/"
(
  cd "$WORK/repo1"
  git init -q -b main && git config user.email smoke@local && git config user.name smoke
  git add -A && git commit -qm base
  sed -i 's/pct/percent/g' pricing.py
  sed -i 's/pct=10/percent=10/' invoices.py
)
(cd "$WORK/out1" && INPUT_PHYSIS_BIN="$BIN" INPUT_PATH="$WORK/repo1" INPUT_BASE_REF="" \
  python3 "$ROOT/impact.py" > stdout.log 2>&1)
code=$?
check "changed-tree exit=0" "$([ $code -eq 0 ]; echo $?)"
check "report.md written" "$([ -s "$WORK/out1/physis-impact-report.md" ]; echo $?)"
check "report names checkout.py caller" "$(grep -q 'checkout.py::checkout_total' "$WORK/out1/physis-impact-report.md"; echo $?)"
check "report names invoices.py caller" "$(grep -q 'invoices.py::invoice_total' "$WORK/out1/physis-impact-report.md"; echo $?)"
check "honest coverage language present" "$(grep -qi 'partial' "$WORK/out1/physis-impact-report.md"; echo $?)"
python3 - "$WORK/out1/physis-impact.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
ok = "pricing.py" in d["changed_files"]
sym = next((s for s in d["symbols"] if s["id"] == "symbol:pricing.py::apply_discount"), None)
ok = ok and sym is not None and any(
    e["from"] == "symbol:checkout.py::checkout_total" and e["predicate"] == "CALLS"
    for e in sym["used_by"])
sys.exit(0 if ok else 1)
PY
check "impact.json structure + CALLS edge" "$?"

# --- case 2: no changes ---------------------------------------------------
mkdir -p "$WORK/repo2" "$WORK/out2"
cp "$ROOT/examples/treacherous-rename/fixture/"*.py "$WORK/repo2/"
(
  cd "$WORK/repo2"
  git init -q -b main && git config user.email smoke@local && git config user.name smoke
  git add -A && git commit -qm base
)
(cd "$WORK/out2" && INPUT_PHYSIS_BIN="$BIN" INPUT_PATH="$WORK/repo2" INPUT_BASE_REF="" \
  python3 "$ROOT/impact.py" > stdout.log 2>&1)
code=$?
check "no-change exit=0" "$([ $code -eq 0 ]; echo $?)"
check "no-change report says so" "$(grep -q 'No changed files observed' "$WORK/out2/physis-impact-report.md"; echo $?)"

if [ "$fails" -ne 0 ]; then
  echo "SMOKE-IMPACT FAIL ($fails)"
  exit 1
fi
echo "SMOKE-IMPACT PASS"
