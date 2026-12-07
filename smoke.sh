#!/usr/bin/env bash
# Smoke regression for the claims-gate runner contract (action/run.sh).
#
# Stubs `physis wallet seal` with controlled exit codes and asserts:
#   * run.sh propagates the gate exit code (0 verified, 1 refuted,
#     2 no_evidence, 3 invalid input)
#   * the sealed wallet file survives every verdict the real seal can
#     produce (0/1/2) — evidence of a refusal must not vanish with it
#   * invalid input (3; the real seal writes nothing) propagates as 3
#     with no wallet, so the upload step's if-no-files-found guard is
#     the thing that fires, loudly, instead of an empty artifact
#   * a missing binary exits 3 before any seal attempt
#
# The runner half of the bug (GitHub implying success() on a step with
# no status function, skipping the upload after a failed gate) cannot
# be exercised locally; action.yml carries !cancelled() for that half.
# This script covers the half that lives in run.sh.
set -u
cd "$(dirname "$0")"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
fail=0

check() { # check <label> <want> <got>
  if [ "$2" = "$3" ]; then
    echo "ok   - $1"
  else
    echo "FAIL - $1 (want=$2 got=$3)"
    fail=1
  fi
}

cat >"$TMP/physis-stub" <<'EOF'
#!/usr/bin/env bash
out=""
while [ $# -gt 0 ]; do
  case "$1" in
    --out) out="$2"; shift 2 ;;
    *) shift ;;
  esac
done
if [ "${STUB_NOWRITE:-0}" != "1" ] && [ -n "$out" ]; then
  printf '{"stub":true}\n' >"$out"
fi
exit "${STUB_CODE:-0}"
EOF
chmod +x "$TMP/physis-stub"

run_case() { # run_case <stub_code> <nowrite> <require> -> run.sh exit code
  rm -f "$TMP/w.wallet"
  INPUT_PHYSIS_BIN="$TMP/physis-stub" \
  INPUT_CLAIMS_FILE=claims.txt \
  INPUT_PATH=. \
  INPUT_WALLET_OUT="$TMP/w.wallet" \
  INPUT_REQUIRE="$3" \
  INPUT_OBSERVE=false \
  STUB_CODE="$1" STUB_NOWRITE="$2" \
    bash ./run.sh >"$TMP/out.log" 2>&1
  echo $?
}

have_wallet() { [ -s "$TMP/w.wallet" ] && echo yes || echo no; }

check "verified exits 0" 0 "$(run_case 0 0 all)"
check "wallet written on verified" yes "$(have_wallet)"
check "refuted exits 1" 1 "$(run_case 1 0 all)"
check "wallet survives refutation" yes "$(have_wallet)"
check "no_evidence exits 2 under require=all" 2 "$(run_case 2 0 all)"
check "wallet survives no_evidence" yes "$(have_wallet)"
check "no_evidence exits 0 under require=verified" 0 "$(run_case 2 0 verified)"
check "invalid input exits 3" 3 "$(run_case 3 1 all)"
check "no wallet on invalid input" no "$(have_wallet)"

INPUT_PHYSIS_BIN="$TMP/does-not-exist" \
INPUT_CLAIMS_FILE=claims.txt INPUT_PATH=. INPUT_WALLET_OUT="$TMP/w.wallet" \
INPUT_REQUIRE=all INPUT_OBSERVE=false \
  bash ./run.sh >"$TMP/out.log" 2>&1
check "missing binary exits 3" 3 "$?"

if [ "$fail" -eq 0 ]; then
  echo "smoke: PASS"
else
  echo "smoke: FAIL"
fi
exit "$fail"
