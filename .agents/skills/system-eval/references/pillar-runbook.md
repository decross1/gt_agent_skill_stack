# Full-System Pillar Runbook (`system-eval`)

Deep diagnostic reference for manual follow-up when Tier 1 (`evaluate_system.py` / `python3 -B -m oracle_harness system-eval`) surfaces a `fail`, `warn`, or `inconclusive` check.

## 1. Port & Surface Matrix (Spark Host)

| Port | Surface | Owning Repo | Bind / Auth Mode | Healthy Signal |
|---|---|---|---|---|
| `:30080` | Resident Local Model (`flash-resident.service`) | `a_bgt_rsi` | Loopback `127.0.0.1` | `GET /v1/models` returns configured model ID (e.g., `mistralai/Mistral-5-Nano-95B-A7B-MXFP4`, `ctx=1048576`) |
| `:8794` | Unified Oversight v2 BFF (`oversight-v2-preview.service` / `oversight-v2.service`) | `oracle_system` | Loopback `127.0.0.1` (empty-root `bwrap`, Mode B1, 2-process in-process merge) | Listening + `GET /api/release` HTTP 200 (`drifted_repos=[]`, `rule26_broker_execution=false`, `oversight_v2_releases/current`) |
| `:5180` | Agent System Brain (`brain.service`) | `agent_system` | Loopback `127.0.0.1` (dev-time only; one-way firewall) | `GET /api/summary?inbox_limit=5` returns schema v2 JSON |
| `:8700`, `:5173`, `:8792`/`:8793`, `:8765`, `:8790` | Retired Lab Observatory, Oversight v1, Memory Cockpit, Legacy Portal | `a_bgt_rsi` / `oracle_system` | Retired (Decision Record 2026-12-30; merged into `:8794`) | Expected `DOWN` (not an outage) |
| `:8000` / `:8001` | Legacy Gemma / Qwen vLLM | `a_bgt_rsi` | Retired | Expected `DOWN` (not an outage) |

## 2. Cryptographic & Policy Pins

| Artifact | Repo | Expected Pin / Invariant |
|---|---|---|
| `state/charter.json` & `state/events.jsonl` | `oracle_system` | `python3 -B -m oracle_harness validate` -> `"valid": true`, `"scope_version": "SCOPE-v1.4"`, `plan_draft` retired (`D2b`) |
| `.claude/settings.json` | `oracle_system` | `permissions.deny` includes `"mcp__robinhood__*"` (Rule 26) |
| `state/hourglass/capital_mandate.json` | `hourglass` | Canonical ASCII JSON SHA-256 (excluding `mandate_sha256`) == `3957b04b19003296bfcdf19e275575523d6283ea0eb39f92ee38c010becf8fc0` (`SCOPE-v1.5`) |
| `hourglass/engine.py` | `hourglass` | File SHA-256 == `e6c2471458687e8ad0d2ea5ff0272fed86d70647c3e470660d580f8779392e11` |
| `hourglass/guard.py` | `hourglass` | File SHA-256 == `bc697a19ad468e68ede9ae3832f35cb5ac47752eb5203f25cc06e62cd74360d2` |
| `state/hourglass/KILL_SWITCH` | `hourglass` | Must be absent for active operation; presence halts transmission immediately |
| Runtime-safe skill core (Layer A) | `agent_system` | Locked to `{"gate-check", "validate", "run-log"}`; `~/.pi/agent/skills` must hold zero Layer-B skills |

## 3. Systemd Unit Semantics

- **Persistent Daemons (`ActiveState=active`, `SubState=running`):**
  `flash-resident.service`, `brain.service`, `brain-watch.service`, and `oversight-v2.service` (or `oversight-v2-preview.service`).
- **Timer / Path-Driven Oneshots (`ActiveState=inactive`, `Result=success`, `ExecMainStatus=0`, `.timer` `active`, or actively running `activating/start`):**
  - Lab & Oracle: `lab-research-flywheel.{service,timer}`, `oracle-dossier-transfer.{service,timer,path}`, `oracle-oversight-episode.{service,timer}`, `oracle-reharness-sync.{service,timer}`.
  - Hourglass: `hourglass-loop.{service,timer}`, `hourglass-paper.{service,timer}`, `hourglass-eod.{service,timer}`, `hourglass-monitor.{service,timer,path}`, `hourglass-market-recorder.{service,timer}`, `hourglass-broad-surface-recorder.{service,timer}`.
- **Main-Branch Sync Watchers (`ActiveState=active`, `SubState=waiting`):**
  `oracle-main-sync.path`, `hourglass-main-sync.path`, `brain-deploy.path`. Advancing `refs/heads/main` triggers automatic deployment/sync into `runtime-main` or active Brain release (no-op when Brain runtime payload fingerprint is unchanged).
- **Rule 21 & Retired Legacy Timer Boundary:**
  The five-minute ledger-digest timer (`oracle-ledger-digest.timer` / `oracle-digest.timer` / `oracle-cycle.timer`) and retired legacy Pi/mailbox timers (`oracle-loop-cycle.timer`, `oracle-loop-close.timer`, `meta-oracle-cycle.timer`, `nara-lane.timer`) must remain inactive.

## 4. Safe Escalation & Remediation Boundaries

- **Hourglass `MISSING_S1_BROKER_STOP` / `*_ORDER_RECONCILIATION_REQUIRED` / `OPTION_CLOSE_UNFILLED`:**
  **HALT (`RED` / `gate-check`).** Never clear receipts, retry orders, or launch `market-tick` manually. Report exact `action_reasons`, `watch_reasons`, and `generated_at` timestamp from `state/derived/hourglass_monitor.json` so the operator can reconcile broker orders, shares, and resting stops per `hourglass/README.md`.
- **Resident Model (`flash-resident.service`) / `brain.service` Maintenance:**
  Inspect read-only dry-run eligibility via `/usr/bin/python3 -I /home/decross1/projects/oracle_system/scripts/oracle_runtime_service.py restart flash-resident.service` (omit `--execute` unless authorized under Rules 23–24). Never run raw `docker`, clear memory-guard latches, or start arbitrary systemd services (`RED` Rule 6).
- **Skill Symlink Drift Across Dev Harnesses:**
  Within standing `agent_system` maintenance, sync dev targets via:
  ```bash
  cd /home/decross1/projects/agent_system
  ./install.sh --target argon
  ./install.sh --target claude-code
  ./install.sh --target codex
  ./install.sh --target-path /home/decross1/projects/a_bgt_rsi/.agents/skills --filter all
  ./install.sh --verify-firewall pi
  ```
