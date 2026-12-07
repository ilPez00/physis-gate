#!/usr/bin/env bash
# Treacherous-rename demo wrapper: resolve a physis binary (env PHYSIS_BIN,
# ~/.local/bin/physis, or a pinned download identical to the Action's
# install step), then run the recorded loop.
set -euo pipefail
cd "$(dirname "$0")"

BIN="${PHYSIS_BIN:-}"
if [ -z "$BIN" ]; then
  if [ -x "$HOME/.local/bin/physis" ]; then
    BIN="$HOME/.local/bin/physis"
  else
    V="1.10.0"
    SHA="97a3181ed76be3832207d8ebbdc6e6ce61d27993385ce5b23e804147ff0f22d6"
    TMP="$(mktemp -d)"
    URL="https://github.com/ilPez00/physis-computer/releases/download/v${V}/physis-${V}-linux-x86_64.tar.gz"
    echo "downloading pinned physis $V (sha256-verified)…"
    curl -fsSL "$URL" -o "$TMP/physis.tar.gz"
    echo "$SHA  $TMP/physis.tar.gz" | sha256sum -c -
    tar xzf "$TMP/physis.tar.gz" -C "$TMP"
    BIN="$TMP/physis-${V}-linux-x86_64/physis"
    echo "binary: $BIN"
  fi
fi

exec python3 run_demo.py --physis "$BIN" --editor "${DEMO_EDITOR:-script}" "$@"
