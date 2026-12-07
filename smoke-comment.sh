#!/usr/bin/env bash
# Stub-gh smoke for comment_pr.sh: no network, no real PR.
# Asserts: comment posted with report body; oversized reports truncated
# to the limit with a pointer note; missing PR number skips gracefully
# without touching gh.
set -uo pipefail
cd "$(dirname "$0")"
ROOT="$PWD"

fails=0
check() { # check <name> <condition:0/1>
  if [ "$2" -eq 0 ]; then echo "PASS $1"; else echo "FAIL $1"; fails=$((fails + 1)); fi
}

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/bin"
cat > "$WORK/bin/gh" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$@" > "$GH_CALL_LOG.args"
prev=""
for a in "$@"; do
  if [ "$prev" = "--body-file" ]; then cp "$a" "$GH_CALL_LOG.body"; fi
  prev="$a"
done
EOF
chmod +x "$WORK/bin/gh"
export GH_CALL_LOG="$WORK/gh-call"

# case 1: small report posts as comment
printf '# Change impact report\n\n- pricing.py\n' > "$WORK/small.md"
(cd "$WORK" && PATH="$WORK/bin:$PATH" PR_NUMBER=42 REPORT="$WORK/small.md" \
  bash "$ROOT/comment_pr.sh" >/dev/null 2>&1)
check "small report exit=0" "$?"
check "gh called with pr comment 42" "$(grep -qx '42' "$GH_CALL_LOG.args" && grep -qx 'comment' "$GH_CALL_LOG.args"; echo $?)"
check "body carries header + report" "$(grep -q 'physis-gate impact report' "$GH_CALL_LOG.body" && grep -q 'pricing.py' "$GH_CALL_LOG.body"; echo $?)"

# case 2: oversized report truncated to the limit with a pointer note
python3 -c "print('x' * 70000)" > "$WORK/big.md"
(cd "$WORK" && PATH="$WORK/bin:$PATH" PR_NUMBER=7 REPORT="$WORK/big.md" \
  bash "$ROOT/comment_pr.sh" >/dev/null 2>&1)
check "big report exit=0" "$?"
len=$(wc -c < "$GH_CALL_LOG.body")
check "body truncated to limit" "$([ "$len" -le 60200 ]; echo $?)"
check "truncation note present" "$(grep -q 'truncated by physis-gate' "$GH_CALL_LOG.body"; echo $?)"

# case 3: no PR number -> graceful skip, gh untouched
rm -f "$GH_CALL_LOG.args"
(cd "$WORK" && PATH="$WORK/bin:$PATH" REPORT="$WORK/small.md" \
  bash "$ROOT/comment_pr.sh" >/dev/null 2>&1)
check "no-PR exit=0" "$?"
check "no-PR gh untouched" "$([ ! -f "$GH_CALL_LOG.args" ]; echo $?)"

if [ "$fails" -ne 0 ]; then
  echo "SMOKE-COMMENT FAIL ($fails)"
  exit 1
fi
echo "SMOKE-COMMENT PASS"
