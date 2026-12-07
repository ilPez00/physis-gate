#!/usr/bin/env bash
# Post the impact report as a PR comment (physis-gate impact mode, GA).
#
# Env: PR_NUMBER (empty -> graceful skip, e.g. non-PR events), REPORT
# (default physis-impact-report.md), MAX_CHARS (default 60000; GitHub
# caps comments at 65536 chars), GH_TOKEN (standard gh auth; the Action
# wires github.token). Requires `gh` on PATH (preinstalled on GitHub
# runners). The full report always remains in the workflow artifact;
# the comment is truncated to fit with a pointer to it.
set -euo pipefail

REPORT="${REPORT:-physis-impact-report.md}"
MAX_CHARS="${MAX_CHARS:-60000}"

if [ -z "${PR_NUMBER:-}" ]; then
  echo "::notice::comment-on-pr requested but no PR number in context; skipping comment"
  exit 0
fi
if [ ! -f "$REPORT" ]; then
  echo "::error::impact report not found at $REPORT (the impact step must run first)"
  exit 1
fi
if ! command -v gh >/dev/null 2>&1; then
  echo "::error::gh CLI not found on runner; cannot post PR comment"
  exit 1
fi

BODY_FILE="$(mktemp)"
trap 'rm -f "$BODY_FILE"' EXIT
python3 - "$REPORT" "$BODY_FILE" "$MAX_CHARS" <<'PY'
import pathlib, sys

src = pathlib.Path(sys.argv[1])
dst = pathlib.Path(sys.argv[2])
maxc = int(sys.argv[3])
text = src.read_text()
header = "<!-- physis-gate impact report (auto-generated) -->\n\n"
suffix = "\n\n…_truncated by physis-gate — full report in the workflow artifact._"
if len(header) + len(text) > maxc:
    text = text[: max(0, maxc - len(header) - len(suffix))] + suffix
dst.write_text(header + text)
PY

gh pr comment "$PR_NUMBER" --body-file "$BODY_FILE"
echo "posted impact report comment on PR #$PR_NUMBER"
