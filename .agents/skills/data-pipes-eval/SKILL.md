---
name: data-pipes-eval
layer: B
runtime-safe: false
pack: core
description: Read-only end-to-end evaluation of data pipes, continuity registries, JSONL/SQLite projections, epistemic firewalls, and live BFF feed envelopes across Oracle, Hourglass, Lab, and Brain.
---

# data-pipes-eval

Audit every upstream-to-UI data pipe—from authoritative append-only ledgers and SQLite/Brain projections through live unified Oversight v2 BFF feeds (`:8794/api/v2/feeds/*`, `:8794/api/v2/oversight/*`; standalone `:8792` retired/absorbed into `:8794`)—without mutating state. Pair with `ui-eval`, `system-eval`, `oracle-steward`, `validate`, and `gate-check`.

## 1. Hard Read-Only, Firewall & Privacy Floor

- **Zero side effects (`$0` risk):** Never write to ledgers, queues, SQLite indexes, or `memory/brain/view/`. Never trigger ingestion jobs, live Hourglass ticks, broker calls (`mcp__robinhood__*`), or paid API calls.
- **Privacy & secret redaction:** Refuse `.env*`, `*.secret*`, `robinhood.env`, and token files. Redact RFC1918/Tailscale IPs (`<REDACTED_PRIVATE_IP>`) and `*.ts.net` hostnames (`<REDACTED_TS_HOST>`).
- **Independent verdicts (`validate` + Rule 3):** Evaluate each pipe criterion independently as `pass` | `warn` | `fail` | `inconclusive` with canonical epistemic labels (`observed`, `synthesized`, `unknown`). Never treat an `HTTP 200` UI shell as proof that its underlying producer stream is fresh or uncorrupted.

## 2. Tier 1 — Fast Deterministic Data-Pipe Snapshot (Default)

From any repository or harness:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B /home/decross1/projects/agent_system/.agents/skills/data-pipes-eval/scripts/evaluate_data_pipes.py --format markdown
```

From `oracle_system`:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B -m oracle_harness data-pipes-eval --format markdown
```

- Use `--format json` for `https://oracle.local/schema/data-pipes-eval/v1`, `--group <oracle_streams|hourglass_pipes|lab_and_publication|brain_pipes|live_bff_feeds>` to scope one pipe family, or `--offline` to skip live loopback HTTP feed checks.

## 3. Tier 2 — Deep Cross-Derivation & Claim-Binding Audit (`--deep`)

Append `--deep` (or consult [references/pipes-dag-runbook.md](./references/pipes-dag-runbook.md)) to execute full cross-derivation suites:

- **Oracle AST & Continuity Audit:** `python3 -B scripts/verify_pipe_continuity.py` (verifies zero unregistered `state/*` read sites in `oracle_harness` and required stream consumer coverage).
- **Lab Claim-to-Wrapper Binding Audit:** `python3 -B -m oracle_harness apparatus-audit` (joins `a_bgt_rsi/memory/loop_memory.jsonl` against `logs/calls.jsonl` by exact `wrapper_call_ids`).
- **Brain 5-Family View Gate:** `BRAIN_CONSUMER_ROOT=/home/decross1/projects/a_bgt_rsi python3 -B scripts/verify_brain_view.py` (determinism, schema v2, raw-ledger cross-derivation, `map_data.js` byte budgets, and `summary.json == summary_data.js` parity).

## 4. Mandatory Pipe Interpretation Rules

1. **Producer Clock vs BFF Fetch Clock:** Distinguish `checked_at` (when `:8794` polled an upstream or inproc builder) from `observed_at` / `as_of` / `generated_at` (when the producer actually wrote evidence). Flag F39 skew whenever `live_book_state.json` or `paper_book_state.json` is newer than `hourglass_monitor.json`.
2. **Epistemic & Rule 26/27 Segregation Across Market Pipes:** Verify `market_telemetry.jsonl` keeps `observed_market_outcomes` (`observed`), `live_shadow_outcomes` (`shadow_observed`), and `historical_backtest_outcomes` (`historical_backtest`) strictly separate; verify `portal-hourglass-portfolio/v1` keeps `executable: false` and segregates `live_book`/`executions.live_fills` from Rule 27 `paper_book`/`executions.paper_fills`; check F41 `entry_version_witness` on `:8794/api/v2/oversight/market` and PR #327 `current_failed_services_count` vs `daily_failed_runs` on `:8794/api/v2/oversight/monitor`.
3. **Track C Dual-Axis Anti-Conflation (`portal-paper-pipeline/v1`):** Dynamic `state/campaigns/<slug>/` bundles without `calibration_anchor_version == "nash-external-v1"` must stay under `legacy_integrity_rubric` (`External Venue: unmeasured`, `human_review_eligible: false`) and never emit green `ACCEPT` badges.
4. **One-Way Brain Firewall (`BOUNDARY.md`):** `a_bgt_rsi` emits JSONL consumed by `agent_system/scripts/ingest_apparatus.py`; runtime apparatus modules (`kernel/`, `orchestrator/`, `workers/`, `agent_wrapper/`, `pipeline/`) must contain zero reads from `memory/brain/` or `:5180`.

## 5. Required Evaluation Output

Present every data-pipe evaluation as:
1. **Pipe-Group Scorecard:** `Pipe Group | Verdict | Producer -> Consumer Lineage | Freshness / Parity | Required Action`
2. **Broken Contracts, Leak Vectors or Chain Failures (`fail`):** exact check ID, `expected -> observed`, stream paths, and remediation boundary.
3. **Staleness, Clock Skew or Upstream Latency Warnings (`warn` / `inconclusive`):** F39 book-vs-monitor lag, stale streams, or circuit-breaker retries.
