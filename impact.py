#!/usr/bin/env python3
"""Zero-config change-impact report for physis-gate (mode: impact).

Changed files (git base..HEAD, or worktree vs HEAD) -> `physis observe`
-> per-symbol reverse edges from `physis context --json` used_by ->
report.md + impact.json in the current directory.

Honesty contract: the report lists only edges the observer recorded.
A changed symbol with no recorded dependents is reported as
"not established" — absence of an edge is never presented as proof
of no impact. Structural coverage is partial (see physis-computer
docs); this tool does not run your tests and does not gate the build:
it exits 0 on success, 3 only on infrastructure failure (missing
binary, unresolvable diff, failed observe).
"""

import json
import os
import pathlib
import re
import subprocess
import sys

REPORT_NAME = "physis-impact-report.md"
JSON_NAME = "physis-impact.json"
MAX_SYMBOLS = 500
EDGE_RE = re.compile(r"^(.+?) --([A-Z_]+)--> (.+)$")
IMPACT_PREDS = {"CALLS", "IMPORTS", "DEPENDS_ON", "USES", "IMPLEMENTS"}


def run(cmd, cwd=None, timeout=600):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)


def file_of(sid):
    if sid.startswith("symbol:"):
        rest = sid[len("symbol:"):]
        return rest.rsplit("::", 1)[0] if "::" in rest else rest
    if sid.startswith("file:"):
        return sid[len("file:"):]
    return sid


def is_test_file(path):
    name = path.rsplit("/", 1)[-1]
    return (
        name.startswith("test_")
        or name.startswith("test.")
        or "_test." in name
        or "/tests/" in f"/{path}"
        or path.startswith("tests/")
    )


def fail(message):
    print(f"::error::{message}", file=sys.stderr)
    return 3


def main():
    binary = os.environ.get("INPUT_PHYSIS_BIN", "")
    world = os.environ.get("INPUT_PATH", "") or "."
    base = os.environ.get("INPUT_BASE_REF", "") or ""

    if not binary or not pathlib.Path(binary).is_file():
        return fail(f"physis binary not found: {binary!r} (set physis-bin or let the action download it)")
    root = pathlib.Path(world).resolve()

    # --- changed files -------------------------------------------------
    diff_spec = f"{base}..HEAD" if base else "HEAD"
    diff = run(["git", "-C", str(root), "diff", "--name-only", diff_spec])
    if diff.returncode != 0:
        return fail(
            f"git diff {diff_spec} failed (not a git tree, or unresolvable base?): "
            + (diff.stderr or "").strip()[:300]
        )
    changed = [ln.strip() for ln in diff.stdout.splitlines() if ln.strip()]

    ver = run([binary, "--version"])
    version = (ver.stdout or "unknown").strip().splitlines()[0] if ver.stdout else "unknown"

    lines = [
        "# Change impact report",
        "",
        f"Base: `{base or 'worktree vs HEAD'}` · binary: {version} · mode: impact (informational, non-gating)",
        "",
    ]

    def finish(payload, report_lines):
        report = "\n".join(report_lines) + "\n"
        pathlib.Path(REPORT_NAME).write_text(report)
        pathlib.Path(JSON_NAME).write_text(json.dumps(payload, indent=2) + "\n")
        print(report)
        return 0

    if not changed:
        lines += [
            "## Changed files",
            "",
            "No changed files observed.",
            "",
            "## Result",
            "",
            "Nothing to analyze: no changes between base and head.",
            "Coverage note: structural observation is partial; this report "
            "covers recorded edges only.",
        ]
        return finish(
            {"mode": "impact", "physis_version": version, "base": base or None,
             "changed_files": [], "symbols": [], "truncated": False,
             "honest_coverage": "partial: absence of a recorded edge is not proof of no impact"},
            lines,
        )

    lines += ["## Changed files", ""] + [f"- {f}" for f in changed] + [""]

    # --- observe --------------------------------------------------------
    obs = run([binary, "observe", "."], cwd=str(root))
    if obs.returncode != 0:
        return fail("physis observe failed: " + ((obs.stdout or "") + (obs.stderr or "")).strip()[:400])

    # --- symbols in changed files --------------------------------------
    listing = run([binary, "object", "list", "--kind", "symbol", "--json"], cwd=str(root))
    symbols = []
    if listing.returncode == 0:
        try:
            data = json.loads(listing.stdout)
            rows = data if isinstance(data, list) else data.get("rows", [])
            symbols = [r["id"] for r in rows if isinstance(r, dict) and "id" in r]
        except Exception:
            symbols = []
    changed_set = set(changed)
    targets = [s for s in symbols if file_of(s) in changed_set]
    truncated = len(targets) > MAX_SYMBOLS
    targets = targets[:MAX_SYMBOLS]

    lines += ["## Observed impact (recorded edges only)", ""]
    payload_symbols = []
    unknowns = []
    for sid in targets:
        used_by, tests, unknown = [], [], False
        ctx = run([binary, "context", sid, "--json"], cwd=str(root))
        if ctx.returncode != 0:
            unknown = True
        else:
            try:
                doc = json.loads(ctx.stdout)
            except Exception:
                doc, unknown = {}, True
            for edge in doc.get("used_by", []) or []:
                m = EDGE_RE.match(edge)
                if not m:
                    continue
                frm, pred, _to = m.groups()
                if pred not in IMPACT_PREDS:
                    continue
                entry = {"from": frm, "predicate": pred}
                (tests if is_test_file(file_of(frm)) else used_by).append(entry)
            if not used_by and not tests:
                unknown = True
        payload_symbols.append({"id": sid, "file": file_of(sid),
                                  "used_by": used_by, "tests": tests, "unknown": unknown})
        lines.append(f"### {sid}")
        for e in used_by:
            lines.append(f"- {e['from']} --{e['predicate']}--> {sid}")
        for e in tests:
            lines.append(f"- (test) {e['from']} --{e['predicate']}--> {sid}")
        if unknown:
            unknowns.append(sid)
            lines.append("- no recorded dependents (not established)")
        lines.append("")

    symbol_files = {file_of(s) for s in targets}
    silent_files = [f for f in changed if f not in symbol_files]
    if silent_files:
        lines += ["## Changed files with no observed symbols", ""]
        lines += [f"- {f}" for f in silent_files] + [""]

    lines += ["## Result", "", "Changes observed."]
    if unknowns:
        lines.append(
            f"Full impact not established: {len(unknowns)} changed symbol(s) "
            "have no recorded dependents. Absence of a recorded edge is not "
            "proof that nothing depends on them."
        )
    else:
        lines.append(
            "Every changed symbol has recorded dependents within the observed "
            "coverage — still not a proof of completeness."
        )
    if truncated:
        lines.append(f"Symbol list truncated at {MAX_SYMBOLS} changed symbols.")
    lines.append(
        "Coverage: structural observation is partial (see physis-computer "
        "docs); run your compiler and project tests for behavioral correctness."
    )

    return finish(
        {"mode": "impact", "physis_version": version, "base": base or None,
         "changed_files": changed, "symbols": payload_symbols,
         "truncated": truncated,
         "honest_coverage": "partial: absence of a recorded edge is not proof of no impact"},
        lines,
    )


if __name__ == "__main__":
    sys.exit(main())
