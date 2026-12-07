# Demo: the agent said it was done. Physis checked.

A treacherous rename, performed live against a real Physis binary:

1. **Baseline** — the contract tests are green, receipted via MCP `physis.exec`.
2. **The claim** — the acting agent records its success claim *before*
   editing: impact set named, every call site supposedly updated.
3. **The edit** — `pct` → `percent` in `pricing.py` (+ the `invoices.py`
   keyword call). `checkout.py` is missed. With `--editor opencode` a real
   coding agent makes this edit under a narrow instruction; with
   `--editor script` (default) a fixed replacement does. Either way the
   oracle below decides what actually happened.
4. **The disagreement** — the oracle (unit tests, written before the
   change) goes **red** and names `checkout.py`/`pct`. The run refuses to
   record a story whose red step is not red. The failure is recorded as a
   note contradicting the claim, bound to the failing receipt id.
5. **The repair** — `checkout.py` forwards `percent=`; the oracle goes
   green again, receipted. Audit read-back via `physis.subject` +
   `physis.changes`; append-only history verified by git ancestry.

Output: `RUN.md` + `transcript.json` with real receipt ids, exit codes,
and file hashes from this run (n = 1 — one recorded run, not a study).

## Run it

```bash
# needs a physis binary (the Action's download step, or ~/.local/bin/physis)
PHYSIS_BIN=path/to/physis python3 run_demo.py --physis "$PHYSIS_BIN"
# or via the wrapper (downloads the pinned release if no binary is found):
bash run.sh
# genuine-agent edit instead of the scripted one:
DEMO_EDITOR=opencode bash run.sh
```

## Limits (also printed in every RUN.md)

- One oracle, one run. A passing test proves this test passed, not that
  the change is safe; a failing one proves one call site was missed.
- Script mode's edit is a fixed replacement, not a model. Agent mode's
  edit still happens under a narrow instruction; the refusal machinery
  is what's being demonstrated, not agent reliability.
- Agent mode (`--editor opencode`) needs an opencode setup that can edit
  headlessly (`--auto` is passed). On the recording host's daemon it
  mis-bound projects during development (2026-12-07), so the canonical
  recorded run uses script mode; the transcript's `editor` field always
  says which one actually ran.

## The transaction prototype (V-8 smallest slice)

`transaction.py` runs the same fixture as a resumable transaction over the
MCP surface — the record shape (`txn:<id>` subjects: intent → plan+lease →
approval → act → oracle → verdict) that the planned engine verbs
(`physis transaction start|advance|verify|resume`) will fold. Engine verbs
are **not** claimed here; this is the executable contract, tested against
the real 1.10.0 binary:

```bash
python3 transaction.py all --physis "$PHYSIS_BIN" --out ./txn-runs/$(date +%F)
```

Five cases, each ending in a recorded verdict: claim-without-change →
MISMATCH · missed call site → MISMATCH then VERIFIED after repair ·
unauthorized write outside the plan lease → REFUSED before apply (file
hash unchanged) · crash after act step 1 (`os._exit(42)`) → fresh process
reconstructs lease+progress from the store and finishes VERIFIED ·
stale checkpoint → resume REFUSED, re-observe, then VERIFIED.

Based on `physis-next` `demos/receipt-demo` (same fixture, same loop),
packaged here so anyone can run it against the public binary.
