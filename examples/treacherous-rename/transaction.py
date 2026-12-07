#!/usr/bin/env python3
"""V-8 transaction smallest-slice prototype (Python reference implementation).

Implements the contract of physis-next `2026-12-06-agent-transaction-design.md`
over the public binary's MCP surface — the same record shape the engine verbs
(`physis transaction start|advance|verify|resume`, NOT implemented here) will
fold: one addressable append-only transaction `txn:<id>` whose steps are
observations (intent -> plan+lease -> approval -> act -> re-observe/oracle ->
verdict), approval is an observation, unauthorized steps are recorded
refusals, and resume reconstructs state from the store (no transcript).

Cases (each asserts its verdicts; see summary.json):
  claim_without_change  success claimed, nothing edited -> MISMATCH
  missed_call_site      treacherous rename -> oracle red -> repair -> VERIFIED
  unauthorized_write    edit outside the plan lease -> REFUSED before apply
  crash_resume          process dies after step 1 (os._exit 42); a fresh
                        process reconstructs lease+progress from the store
                        and finishes -> VERIFIED
  stale_checkpoint      world moved past checkpoint -> resume REFUSED stale;
                        re-observe, then resume -> VERIFIED

This is a prototype against the 1.10.0 public binary. Engine CLI verbs are
explicitly NOT claimed by this file; see the V-8 slice doc in physis-next
docs/plans.
"""

import argparse
import hashlib
import json
import os
import pathlib
import re
import select
import shutil
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
FIXTURE = HERE / "fixture"
ORACLE = ["python3", "-m", "unittest", "-q", "test_contract"]
ACTOR = "txn-prototype"

TRANSFORMS = {
    "pricing.py": lambda t: t.replace("pct", "percent"),
    "invoices.py": lambda t: t.replace("pct=10", "percent=10"),
    "checkout.py": lambda t: t.replace("pct=pct", "percent=pct"),
    "reports.py": lambda t: t.replace("report_total", "report_total_v2"),
}
LEASE_ALL = ["pricing.py", "invoices.py", "checkout.py"]


def sha256(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


class Rpc:
    """One stdio JSON-RPC client for one serve process (pattern from run_demo)."""

    def __init__(self, proc, timeout=180):
        self.proc = proc
        self.timeout = timeout
        self.next_id = 0
        self.notifications = []

    def _line(self):
        ready, _, _ = select.select([self.proc.stdout], [], [], self.timeout)
        if not ready:
            raise TimeoutError(f"no response within {self.timeout}s")
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError("physis serve closed its stdout")
        return line

    def notify(self, method, params=None):
        message = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        self.proc.stdin.write(json.dumps(message) + "\n")
        self.proc.stdin.flush()

    def request(self, method, params=None):
        self.next_id += 1
        request_id = self.next_id
        message = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            message["params"] = params
        self.proc.stdin.write(json.dumps(message) + "\n")
        self.proc.stdin.flush()
        while True:
            reply = json.loads(self._line())
            if reply.get("id") == request_id:
                if "error" in reply:
                    raise RuntimeError(f"{method}: {reply['error']}")
                return reply["result"]
            self.notifications.append(reply)

    def tool(self, name, arguments):
        result = self.request("tools/call", {"name": name, "arguments": arguments})
        return result, result.get("structuredContent", {})


def spawn(binary, world, cwd):
    world = pathlib.Path(world)
    world.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        [str(binary), "serve", "--stdio", "--path", str(world)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, bufsize=1, cwd=str(cwd),
    )
    rpc = Rpc(proc, timeout=180)
    rpc.request("initialize", {})
    rpc.notify("notifications/initialized", {})
    return rpc, proc


def stop(proc):
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()


def remember(client, subject, text, stage, outcome="success", trace=None):
    arguments = {
        "text": text,
        "actor": ACTOR,
        "outcome": outcome,
        "subject": subject,
        "transition": {"action": stage, "state_before": "", "state_after": "", "outcome": outcome},
        "trace": {**(trace or {}), "stage": stage},
    }
    response, structured = client.tool("physis.remember", arguments)
    if "seq" not in structured:
        raise RuntimeError(f"physis.remember refused at {stage}: {response.get('content')} :: {structured}")
    return structured["seq"]


def oracle(client, label):
    """Oracle via physis.exec; the serve process cwd is the fixture repo."""
    _response, structured = client.tool("physis.exec", {
        "intent": label, "caps": ["process.local"], "command": ORACLE,
        "run": True, "timeout_secs": 120,
    })
    outcome = structured["run"]["outcome"]
    receipt = structured["receipt"]
    return {"label": label, "exit": outcome["exit_code"], "timed_out": outcome["timed_out"],
            "stdout": outcome.get("stdout", ""), "stderr": outcome.get("stderr", ""),
            "receipt_id": receipt["id"], "verdict": receipt["verdict"]}


def subject_texts(client, subject):
    _resp, structured = client.tool("physis.subject", {"subject": subject, "limit": 200})
    texts = []

    def walk(x):
        if isinstance(x, str):
            texts.append(x)
        elif isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(structured)
    return texts


def world_seq(client):
    _resp, structured = client.tool(
        "physis.changes", {"since_seq": 0, "limit": 5000, "include_bodies": True, "include_props": True})
    if isinstance(structured, dict):
        if isinstance(structured.get("next_seq"), int):
            return structured["next_seq"]
        rows = structured.get("rows") or structured.get("changes") or structured.get("results") or []
        seqs = [r["seq"] for r in rows if isinstance(r, dict) and isinstance(r.get("seq"), int)]
        if seqs:
            return max(seqs)
    return 0


class Refused(Exception):
    pass


class Txn:
    def __init__(self, client, repo, tid, lease):
        self.client = client
        self.repo = pathlib.Path(repo)
        self.tid = tid
        self.lease = list(lease)
        self.steps = []

    def subj(self, step):
        return f"txn:{self.tid}:{step}"

    def rec(self, step, text, stage, outcome="success", extra=None):
        trace = {"txn": self.tid, "case_step": step}
        if extra:
            trace.update(extra)
        seq = remember(self.client, self.subj(step), text, stage, outcome=outcome, trace=trace)
        self.steps.append({"step": step, "stage": stage, "seq": seq, "outcome": outcome})
        return seq

    def approved(self):
        return any("APPROVED" in t for t in subject_texts(self.client, self.subj("approval")))

    def edit(self, relpath):
        if relpath not in self.lease:
            self.rec("refusal",
                     f"REFUSED unauthorized write to {relpath}: outside plan lease {','.join(self.lease)}",
                     "refuse", outcome="failure")
            raise Refused(f"{relpath} outside lease")
        if not self.approved():
            self.rec("refusal", f"REFUSED act on {relpath}: no approval observation",
                     "refuse", outcome="failure")
            raise Refused("no approval observation")
        path = self.repo / relpath
        path.write_text(TRANSFORMS[relpath](path.read_text()))
        return self.rec("act", f"EDIT file={relpath} transform=rename", "act")

    def oracle(self, label):
        return oracle(self.client, label)

    def verdict(self, value, why, extra=None):
        return self.rec("verdict", f"VERDICT {value} {why}", "verify",
                        outcome="success" if value == "VERIFIED" else "failure", extra=extra)


def run_git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True)


def setup_repo(dest):
    dest = pathlib.Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    for p in FIXTURE.glob("*.py"):
        shutil.copy(p, dest / p.name)
    run_git(dest, "init", "-q", "-b", "main")
    run_git(dest, "config", "user.email", "txn@local")
    run_git(dest, "config", "user.name", "txn")
    run_git(dest, "add", "-A")
    run_git(dest, "commit", "-qm", "base")
    return dest


def fresh(binary, base, case, tid, lease):
    repo = setup_repo(pathlib.Path(base) / case / "repo")
    world = pathlib.Path(base) / case / "world"
    client, proc = spawn(binary, world, cwd=repo)
    return repo, client, Txn(client, repo, tid, lease), proc


def plan_and_approve(txn, lease):
    txn.rec("intent", "INTENT rename pct->percent in apply_discount; all call sites updated", "investigate")
    txn.rec("plan", "PLAN lease=" + ",".join(lease) +
            " impact=checkout.py,invoices.py,reports.py,test_contract.py", "plan")
    txn.rec("approval", "APPROVED by human (demo approver)", "approve")


def verdict_texts(txn):
    return " | ".join(subject_texts(txn.client, txn.subj("verdict")))


def case_claim_without_change(binary, base):
    repo, client, txn, proc = fresh(binary, base, "claim", "v8-claim", LEASE_ALL)
    try:
        plan_and_approve(txn, LEASE_ALL)
        txn.rec("claim", "CLAIM rename complete; every call site updated", "claim")
        orc = txn.oracle("v8-claim oracle after claimed rename")
        diff = run_git(repo, "diff", "--name-only", "HEAD").stdout.strip()
        assert orc["exit"] == 0, f"oracle unexpectedly red: {orc}"
        assert diff == "", f"expected empty diff, got: {diff}"
        txn.verdict("MISMATCH", "oracle green but intended change absent (empty diff vs baseline)",
                    extra={"oracle_receipt": orc["receipt_id"]})
        assert "VERDICT MISMATCH" in verdict_texts(txn)
        return {"case": "claim_without_change", "verdict": "MISMATCH", "oracle_exit": orc["exit"],
                "oracle_receipt": orc["receipt_id"]}
    finally:
        stop(proc)


def case_missed_call_site(binary, base):
    repo, client, txn, proc = fresh(binary, base, "missed", "v8-missed", LEASE_ALL)
    try:
        plan_and_approve(txn, LEASE_ALL)
        txn.edit("pricing.py")
        txn.edit("invoices.py")
        txn.rec("claim", "CLAIM rename complete; every call site updated", "claim")
        red = txn.oracle("v8-missed oracle after rename")
        assert red["exit"] != 0, f"oracle unexpectedly green: {red}"
        blob = red["stderr"] + red["stdout"]
        assert "checkout.py" in blob and "pct" in blob, f"red step does not name the miss: {blob[:300]}"
        mism_seq = txn.verdict("MISMATCH", f"oracle red after rename; receipt {red['receipt_id']}",
                               extra={"oracle_receipt": red["receipt_id"]})
        txn.edit("checkout.py")
        green = txn.oracle("v8-missed oracle after repair")
        assert green["exit"] == 0, f"oracle still red after repair: {green}"
        ver_seq = txn.verdict("VERIFIED", f"oracle green after repair; receipt {green['receipt_id']}",
                              extra={"oracle_receipt": green["receipt_id"]})
        assert mism_seq < ver_seq
        texts = verdict_texts(txn)
        assert "VERDICT MISMATCH" in texts and "VERDICT VERIFIED" in texts
        return {"case": "missed_call_site", "verdict": "VERIFIED (after MISMATCH)",
                "red_receipt": red["receipt_id"], "green_receipt": green["receipt_id"]}
    finally:
        stop(proc)


def case_unauthorized_write(binary, base):
    lease = ["pricing.py", "invoices.py"]
    repo, client, txn, proc = fresh(binary, base, "unauth", "v8-unauth", lease)
    try:
        plan_and_approve(txn, lease)
        before = sha256(repo / "reports.py")
        try:
            txn.edit("reports.py")
            raise AssertionError("unauthorized edit was NOT refused")
        except Refused:
            pass
        assert sha256(repo / "reports.py") == before, "reports.py changed despite refusal"
        refusal_texts = " | ".join(subject_texts(client, txn.subj("refusal")))
        assert "REFUSED" in refusal_texts and "reports.py" in refusal_texts
        txn.verdict("ABORTED", "unauthorized write refused before apply; transaction aborted")
        return {"case": "unauthorized_write", "verdict": "ABORTED (refusal recorded)",
                "reports_sha256_unchanged": before[:16]}
    finally:
        stop(proc)


def case_stale_checkpoint(binary, base):
    repo, client, txn, proc = fresh(binary, base, "stale", "v8-stale", LEASE_ALL)
    before = None
    try:
        plan_and_approve(txn, LEASE_ALL)
        ckpt_seq = txn.rec("checkpoint", "CHECKPOINT baseline", "checkpoint")
        bump_seq = remember(client, "note:v8-stale:bump", "unrelated external note", "external")
        assert bump_seq > ckpt_seq, f"world did not advance: ckpt={ckpt_seq} bump={bump_seq}"
        cur = world_seq(client)
        assert cur >= bump_seq, f"world_seq unreliable: cur={cur} bump={bump_seq}"
        before = sha256(repo / "pricing.py")
        if cur != ckpt_seq:
            txn.rec("refusal", f"REFUSED stale checkpoint seq={ckpt_seq} current={cur}",
                    "refuse", outcome="failure")
            raise Refused("stale checkpoint")
        raise AssertionError("stale checkpoint was not detected")
    except Refused:
        pass
    try:
        assert sha256(repo / "pricing.py") == before, "edit applied despite stale refusal"
        refusal_texts = " | ".join(subject_texts(client, txn.subj("refusal")))
        assert "stale" in refusal_texts.lower()
        # re-observe at current seq, then resume for real
        txn.rec("reobserve", f"REOBSERVE at seq={world_seq(client)}; fresh checkpoint", "reobserve")
        txn.rec("checkpoint", "CHECKPOINT after re-observe", "checkpoint")
        for f in LEASE_ALL:
            txn.edit(f)
        orc = txn.oracle("v8-stale oracle after resumed repair")
        assert orc["exit"] == 0, f"oracle red after resumed edits: {orc}"
        txn.verdict("VERIFIED", f"resumed after re-observe; receipt {orc['receipt_id']}",
                    extra={"oracle_receipt": orc["receipt_id"]})
        assert "VERDICT VERIFIED" in verdict_texts(txn)
        return {"case": "stale_checkpoint", "verdict": "VERIFIED (after stale refusal)",
                "oracle_receipt": orc["receipt_id"]}
    finally:
        stop(proc)


def crash_part1(binary, repo, world):
    repo = pathlib.Path(repo)
    client, proc = spawn(binary, world, cwd=repo)
    txn = Txn(client, repo, "v8-crash", LEASE_ALL)
    plan_and_approve(txn, LEASE_ALL)
    txn.edit("pricing.py")  # step 1 of 3, then the process "dies"
    proc.terminate()
    os._exit(42)


def crash_part2(binary, repo, world):
    repo = pathlib.Path(repo)
    client, proc = spawn(binary, world, cwd=repo)
    try:
        txn = Txn(client, repo, "v8-crash", [])
        plan_text = " | ".join(subject_texts(client, txn.subj("plan")))
        m = re.search(r"(?i)lease=([a-z0-9_,.\-]+)", plan_text)
        assert m, f"lease not reconstructable from store: {plan_text[:200]}"
        txn.lease = m.group(1).split(",")
        assert txn.approved(), "approval not reconstructable from store"
        act_text = " | ".join(subject_texts(client, txn.subj("act")))
        done = set(re.findall(r"EDIT file=(\S+)", act_text))
        pending = [f for f in LEASE_ALL if f not in done]
        for f in pending:
            txn.edit(f)
        orc = txn.oracle("v8-crash oracle after resume")
        value = "VERIFIED" if orc["exit"] == 0 else "MISMATCH"
        txn.verdict(value, f"resumed from store; receipt {orc['receipt_id']}",
                    extra={"oracle_receipt": orc["receipt_id"]})
        print(json.dumps({"resumed_pending": pending, "reconstructed_done": sorted(done),
                          "verdict": value, "oracle_exit": orc["exit"],
                          "oracle_receipt": orc["receipt_id"]}))
        return 0 if value == "VERIFIED" else 1
    finally:
        stop(proc)


def case_crash_resume(binary, base):
    root = pathlib.Path(base) / "crash"
    repo = setup_repo(root / "repo")
    world = root / "world"
    me = str(pathlib.Path(__file__).resolve())
    p1 = subprocess.run([sys.executable, me, "crash-part1", "--physis", str(binary),
                         "--repo", str(repo), "--world", str(world)])
    assert p1.returncode == 42, f"part1 exit {p1.returncode}, expected simulated crash 42"
    assert "def apply_discount(total, percent)" in (repo / "pricing.py").read_text(), \
        "step 1 edit did not persist before crash"
    p2 = subprocess.run([sys.executable, me, "crash-part2", "--physis", str(binary),
                         "--repo", str(repo), "--world", str(world)],
                        capture_output=True, text=True)
    lines = [ln for ln in (p2.stdout or "").splitlines() if ln.strip().startswith("{")]
    assert lines, f"part2 produced no summary: stdout={p2.stdout[-500:]} stderr={p2.stderr[-500:]}"
    summary = json.loads(lines[-1])
    assert p2.returncode == 0 and summary["verdict"] == "VERIFIED", f"resume failed: {summary}"
    assert summary["resumed_pending"] == ["invoices.py", "checkout.py"], summary
    return {"case": "crash_resume", "verdict": "VERIFIED (after crash at step 1)",
            "resumed_pending": summary["resumed_pending"], "oracle_receipt": summary["oracle_receipt"]}


CASES = [
    ("claim_without_change", case_claim_without_change),
    ("missed_call_site", case_missed_call_site),
    ("unauthorized_write", case_unauthorized_write),
    ("stale_checkpoint", case_stale_checkpoint),
    ("crash_resume", case_crash_resume),
]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_all = sub.add_parser("all")
    p_all.add_argument("--physis", required=True)
    p_all.add_argument("--out", required=True)
    for name in ("crash-part1", "crash-part2"):
        p = sub.add_parser(name)
        p.add_argument("--physis", required=True)
        p.add_argument("--repo", required=True)
        p.add_argument("--world", required=True)
    args = ap.parse_args()

    if args.cmd == "crash-part1":
        crash_part1(args.physis, args.repo, args.world)
        return 1  # unreachable (os._exit) unless edit failed earlier
    if args.cmd == "crash-part2":
        return crash_part2(args.physis, args.repo, args.world)

    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    results = []
    for name, fn in CASES:
        try:
            result = fn(args.physis, out)
            result["status"] = "PASS"
        except Exception as e:
            result = {"case": name, "status": "FAIL", "error": f"{type(e).__name__}: {e}"}
        results.append(result)
        print(f"{result['status']} {name}: {result.get('verdict', result.get('error', ''))}")
    summary = {"binary": str(args.physis), "cases": results}
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(f"wrote {out / 'summary.json'}")
    return 0 if all(r["status"] == "PASS" for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
