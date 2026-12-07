#!/usr/bin/env bash
# physis claims gate — composite-action runner.
#
# Contract: fail the job when the world does not verify the claims, and always
# leave a sealed wallet artifact behind (even on failure) so the refusal is
# auditable. Exit codes mirror `physis gate`: 0 verified, 1 refuted,
# 2 no_evidence, 3 invalid input. `require=verified` downgrades no_evidence to
# a pass (use when absence is acceptable); `require=all` (default) is strict.
set -euo pipefail

BIN="${INPUT_PHYSIS_BIN:-physis}"
CLAIMS="${INPUT_CLAIMS_FILE:?claims-file input is required}"
WORLD="${INPUT_PATH:-.}"
WALLET="${INPUT_WALLET_OUT:-physis.wallet.json}"
REQUIRE="${INPUT_REQUIRE:-all}"

if ! command -v "$BIN" >/dev/null 2>&1 && [ ! -x "$BIN" ]; then
  echo "::error::physis binary '$BIN' not found (set physis-bin or put it on PATH)"
  exit 3
fi

echo "gate: $CLAIMS"
echo "world: $WORLD"

set +e
if [ "${INPUT_OBSERVE:-true}" = "true" ]; then
  "$BIN" wallet seal "$CLAIMS" --out "$WALLET" --path "$WORLD" --observe
else
  "$BIN" wallet seal "$CLAIMS" --out "$WALLET" --path "$WORLD"
fi
code=$?
set -e

echo "wallet: $WALLET (exit $code)"
if [ -n "${GITHUB_OUTPUT:-}" ]; then
  echo "exit-code=$code" >>"$GITHUB_OUTPUT"
fi

case "$code" in
  0) exit 0 ;;
  3) echo "::error::invalid claims input"; exit 3 ;;
  1) echo "::error::physis refuted at least one claim (see wallet)"; exit 1 ;;
  2)
    if [ "$REQUIRE" = "verified" ]; then
      echo "::warning::no_evidence claims present; require=verified tolerates them"
      exit 0
    fi
    echo "::error::no_evidence claims present (absence is not refutation)"; exit 2
    ;;
  *)
    echo "::error::unexpected gate exit $code"
    exit "$code"
    ;;
esac
