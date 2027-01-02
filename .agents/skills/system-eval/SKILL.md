---
name: system-eval
layer: B
runtime-safe: false
pack: core
description: Read-only full-system health, integrity, and drift evaluation across the Lab (a_bgt_rsi), Hourglass, Oracle (oracle_system), and Agent Skills (agent_system).
---

# system-eval

Evaluate the live operational posture, integrity invariants, and 3-way revision drift across all four portfolio pillars (`a_bgt_rsi`, `hourglass`, `oracle_system`, `agent_system`) without mutating state. Pair with `oracle-steward`, `validate`, `gate-check`, and `run-log`.

## 1. Hard Read-Only, Privacy & Non-Coercion Floor

- **Zero side effects (`$0` risk):** Make zero writes to repositories, ledgers, queues, or `run_state/`. Never launch a manual Hourglass live tick (`market-tick`), never invoke `mcp__robinhood__*`, never make paid API calls, and probe `:30080` strictly via `GET /v1/models` (zero inference slot contention with Nara/Oracle).
- **Privacy & secret redaction:** Never open `.env*`, `*.secret*`, `robinhood.env`, OAuth tokens, or raw broker balances. Redact RFC1918/Tailscale IPs (`<REDACTED_PRIVATE_IP>`) and `*.ts.net` hostnames (`<REDACTED_TS_HOST>`) in every report.
- **Independent verdicts (`validate` + Rule 3):** Evaluate each criterion independently as `pass` | `warn` | `fail` | `inconclusive` with canonical epistemic labels (`observed`, `synthesized`, `unknown`). Never collapse an active safety block behind passing preflight or service counts.

## 2. Tier 1 — Fast Deterministic 4-Pillar Snapshot (Default)

Run the bundled stdlib evaluator first (zero external dependencies; `<5s`):

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B /home/decross1/projects/agent_system/.agents/skills/system-eval/scripts/evaluate_system.py --format markdown
```

- Use `--format json` for structured output (`https://oracle.local/schema/full-system-eval/v1`), `--pillar <oracle|hourglass|lab|agent_skills|cross_system>` to scope a single pillar, or `--offline` in sandboxes without systemd/loopback access.
- Inside `oracle_system`, `PYTHONDONTWRITEBYTECODE=1 python3 -B -m oracle_harness system-eval` exposes the same evaluator through `oracle_harness.tools.system_eval`.

## 3. Tier 2 — Deep Pillar Verification (`--deep` / Pre-Cutover)

Append `--deep` (or run pillar-native suites from [references/pillar-runbook.md](./references/pillar-runbook.md)) before cutovers, merges, or incident sign-off:

- **Oracle (`oracle_system`):** `python3 -B -m oracle_harness memory-eval` (`15/15` cases) and `python3 -B scripts/verify_pipe_continuity.py`.
- **Hourglass (`hourglass`):** `.venv/bin/python -B -m unittest hourglass/tests/test_hourglass_policy.py` and `.venv/bin/python -B -m hourglass.preflight_week1` (`8/8` Ring-0 gates).
- **Lab (`a_bgt_rsi`):** `python3 tools/arch_layers.py check`, `tools/arch_ratchet.py check --base origin/main`, and `tools/pinned_paths.py check --base origin/main`.
- **Agent Skills (`agent_system`):** `python3 -B scripts/verify_pack_boundary.py`, `python3 -B scripts/check_doc_skill_counts.py`, and `./install.sh --verify-firewall pi`.

## 4. Mandatory Domain Interpretation Rules

1. **3-Way Revision Topology (`checkout` vs `installed runtime` vs `origin/main`):** Report authoring checkout `HEAD`/dirty state separately from what is actually running (`oracle_system_worktrees/runtime-main`, `hourglass_worktrees/runtime-main`, `oversight_v2_releases/current`, `:8794/api/release` pinned revisions, `~/.local/state/brain-server/active-release.json`) and `origin/main`. Remember `oracle-main-sync.path`, `hourglass-main-sync.path`, and `brain-deploy.path` watch `refs/heads/main`.
2. **Oneshots vs Persistent Daemons & Retired Legacy Surfaces:** Under the unified 2-process UI topology (`:8794` Oversight v2 + `:5180` Brain), persistent daemons are `flash-resident`, `brain`, `brain-watch`, and `oversight-v2` (or `oversight-v2-preview`). Scheduled `oneshot` units (`lab-research-flywheel`, `oracle-dossier-transfer`, `oracle-oversight-episode`, `oracle-reharness-sync`, and `hourglass-{loop,paper,eod,monitor,market-recorder,broad-surface-recorder}`) are healthy when `ActiveState=inactive` with `Result=success` and an active `.timer` (or actively running `activating/start`). Retired legacy surfaces (`:8000`/`:8001` Gemma/Qwen, `:8765`, `:8790`, `:5173`, `:8700`, `:8792`/`:8793`) and retired legacy Pi/mailbox timers (`oracle-loop-cycle`, `oracle-loop-close`, `meta-oracle-cycle`, `nara-lane`) are intentionally inactive. Always check `systemctl --user --failed`.
3. **Hourglass Safety vs Normal Zero-Order Sessions (Rules 26–27, `SCOPE-v1.6`):** Verify `KILL_SWITCH` absence, canonical `capital_mandate.json` SHA-256 (`ceceab75635d1e0ef035f96454604dc8f0daad137e064fa97cb4e1d37388b7b3`), Ring-0 `engine.py`/`guard.py` pins, and `backtest_queue.jsonl` blind-firewall chain. Any `MISSING_S1_BROKER_STOP`, `*_ORDER_RECONCILIATION_REQUIRED`, `OPTION_CLOSE_UNFILLED`, or `LAUNCHER_FAILED` in `hourglass_monitor.json` is an immediate `fail` requiring operator reconciliation; `live_session_verified_zero_orders` during closed hours or regime holds is healthy. Keep live, shadow, backtest, and Rule 27 paper exercises separate.
4. **Lab Holds & Rule 8 Subscription Policy:** Report `run_state/pause_*` and `run_state/review_unavailable.json` as explicit operational holds (`warn`), never silent passes and never reasons for paid API fallback. Compare `:30080/v1/models` served model against `config/model_deployment.json`.
5. **Skill Pack & Runtime Firewall:** Verify Layer-A runtime core (`gate-check`, `validate`, `run-log`) never leaks Layer-B skills into `~/.pi/agent/skills`, and check symlink parity/dangling links across `~/.gemini/config/skills`, `~/.claude/skills`, `~/.codex/skills`, `a_bgt_rsi/.agents/skills`, and `oracle_system/.claude/skills`.

## 5. Required Evaluation Output

Present every evaluation as:
1. **Executive 4-Pillar Scorecard:** `Pillar | Verdict | Checkout vs Installed Runtime | Key Evidence | Required Action / Gate`
2. **Blocking Safety & Integrity Findings (`fail`):** exact check ID, `expected -> observed`, cited paths/digests, and escalation protocol.
3. **Operational Drift, Holds & Hygiene Warnings (`warn` / `inconclusive`):** ahead/behind counts, pauses/quota holds, failed transient units, or symlink drift.
4. **Gated Next Steps:** distinguish routine standing-maintenance fixes from human-gated `RED` actions (`gate-check`: broker reconciliation, service activation/restart outside `oracle_runtime_service.py`, mandate edits, or watched-`main` cutovers).
