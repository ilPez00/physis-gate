# physis-gate

[![Version](https://img.shields.io/github/v/tag/ilPez00/physis-gate?label=version)](https://github.com/ilPez00/physis-gate/tags)
![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)

A public GitHub Action that runs the [Physis](https://github.com/ilPez00/physis-computer)
claims gate in your CI: it downloads a **pinned, checksum-verified** Physis
Computer binary, observes your repository, checks your claims against the
observed world, and uploads a sealed **wallet** artifact — including when
the gate *fails*, so a refusal stays auditable instead of vanishing.

```yaml
# .github/workflows/physis-gate.yml
name: physis-gate
on: [pull_request]
jobs:
  gate:
    runs-on: ubuntu-22.04   # Physis Computer binaries need glibc ≤ 2.35
    steps:
      - uses: actions/checkout@v4
      - uses: ilPez00/physis-gate@<full-commit-sha>   # pin by SHA
        with:
          claims-file: .physis/claims.txt
```

## Demo — “the agent said it was done. Physis checked.”

▶ **[Watch: treacherous rename (72 s)](examples/treacherous-rename/demo.mp4)** —
a recorded run against the real binary: an editor renames `pct` → `percent`,
records its success claim *before* editing, misses `checkout.py`, and the
pre-written tests go red. Every step is receipted; the refusal is recorded
and bound to the failing receipt; the repair goes green again. Every line
of output in the video comes from that run's `RUN.md`.

Run it yourself:

```bash
bash examples/treacherous-rename/run.sh        # scripted editor (canonical)
DEMO_EDITOR=opencode bash examples/treacherous-rename/run.sh   # real agent edit
```

Details and limits: [`examples/treacherous-rename/README.md`](examples/treacherous-rename/README.md).

## How it works

1. **Install** — downloads `physis-<version>-linux-x86_64.tar.gz` from the
   public [physis-computer releases](https://github.com/ilPez00/physis-computer/releases)
   into `$RUNNER_TEMP` and verifies it against the pinned SHA-256
   (`physis-sha256` input; a mismatch aborts before anything runs).
   Set `physis-bin` to skip the download on self-hosted runners.
2. **Gate** — observes the checkout and seals your claims into a wallet
   (`physis wallet seal`). The job fails on refuted claims, and by default
   also on `no_evidence` — absence is not refutation, but it is not a pass
   either. `require: verified` tolerates `no_evidence`.
3. **Upload** — the wallet uploads under `physis-claims-wallet` on *every*
   verdict (pass or fail). Download it from the run summary and re-check
   it offline; the wallet is the evidence record of what was claimed,
   observed, and decided.

## Claims file

One claim per line: `<source-id> <PREDICATE> <target-id>` (`#` comments
allowed). Run `physis observe .` locally to learn your symbol ids, e.g.
`symbol:src/lib.rs::caller CALLS symbol:src/lib.rs::helper` — see
[`examples/claims.txt`](examples/claims.txt).

## Verdicts (job exit codes)

| Exit | Meaning |
|---|---|
| 0 | every claim **verified** against the observed world |
| 1 | at least one claim **refuted** by observed evidence |
| 2 | `no_evidence` present (and `require: all`) — absence ≠ refutation |
| 3 | invalid input (bad claims file, missing binary) |

## Inputs

| Input | Default | Notes |
|---|---|---|
| `mode` | `claims` | `claims` gates a claims file; `impact` = zero-config report |
| `claims-file` | *(claims mode)* | path to your claims file |
| `base-ref` | *(worktree vs HEAD)* | git base for impact mode (`base..HEAD`) |
| `path` | `.` | world root to observe |
| `physis-version` | `1.10.0` | release version to download |
| `physis-sha256` | pinned for 1.10.0 | tarball SHA-256; mismatch aborts |
| `physis-bin` | *(download)* | local binary path; skips download |
| `wallet-out` | `physis.wallet.json` | sealed wallet path |
| `observe` | `'true'` | incremental-observe before sealing |
| `artifact-name` | `physis-claims-wallet` | empty disables upload |
| `require` | `all` | `verified` tolerates `no_evidence` |

## Modes

- **`claims` (default)** — gates a hand-written claims file; verdicts
  fail the job (`require: all|verified`); wallet artifact uploaded on
  every verdict.
- **`impact`** — zero-config: no claims file. Reports, for the changed
  files between `base-ref..HEAD` (empty base = worktree vs HEAD), the
  recorded dependents (callers/imports/tests) of every changed symbol,
  as `physis-impact-report.md` + `physis-impact.json` artifacts.
  Informational: exits 0 unless the infrastructure itself fails.
  Honesty rule: a symbol with no recorded dependents is reported as
  *not established* — never as "no impact". Structural coverage is
  partial; run your tests for behavior. With `comment-on-pr: true` on
  pull-request events (your workflow needs `permissions:
  pull-requests: write`) the report is also posted as a PR comment,
  truncated to GitHub's comment limits with a pointer to the full
  report in the workflow artifact.

## Requirements

- **Linux x86_64 runner with glibc ≤ 2.35** — `ubuntu-22.04` today.
  (Newer runners ship newer glibc than the binary was built for.)
- `curl`, `tar`, `sha256sum` on the runner (standard on GitHub images).

## Security notes

- The binary is fetched from this project's public releases and verified
  against a SHA-256 pinned in `action.yml` — bump both together.
- Pin this Action by full commit SHA in your workflow.
- The wallet artifact records your claims and the verdicts (file/symbol
  identifiers from your repo). It contains no source code payloads, but
  treat it as repo-derived evidence and handle it accordingly.

## Local smoke test

`./smoke.sh` stubs the `physis` binary and locks the runner contract:
exit-code propagation and wallet survival across verdicts 0/1/2/3.

## Scope

This is the claims-gate mode. A zero-config structural-impact report
(no hand-written claims file) is the sequenced next slice.

License: Apache-2.0 (see `LICENSE`). The Physis engine source is private;
the binary you run here is the public physis-computer distribution.
