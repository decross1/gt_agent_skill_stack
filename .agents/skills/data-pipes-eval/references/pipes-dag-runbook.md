# End-to-End Data-Pipes DAG Runbook (`data-pipes-eval`)

Reference map of every producer -> storage -> projection -> BFF feed pipe across `oracle_system`, `hourglass`, `a_bgt_rsi`, and `agent_system`.

## 1. End-to-End Pipe Lineage Matrix

| Pipe Family | Authoritative Producer / Ledger | Projection / Normalizer | Transport / Upstream Source | Oversight v2 (`:8794`) BFF Route | Core Invariants |
|---|---|---|---|---|---|
| **Oracle Ledger & Memory** | `oracle_system/state/events.jsonl` + `state/charter.json` | `oracle_harness.{integrity,memory,brief}` (`oracle_memory.sqlite3`, FTS v3) | `inproc` (`oracle_cockpit`, `oracle_portal`; former `:8765`/`:8790` retired) | `/api/v2/feeds/oracle_cockpit/view`, `/api/v2/feeds/oracle_portal/jarvis-brief` | Append-only v2 hash chain; FTS `events_sha256` == ledger SHA-256; `plan_draft` retired (`D2b`) |
| **Essence & Obsidian Vault** | `state/events.jsonl` + `state/essence_map.json` + `oracle_view/Inbox` | `oracle_harness.{essence,obsidian_view,portal_obsidian}` | `inproc` (`oracle_portal`) | `/api/v2/feeds/oracle_portal/{obsidian,insights}` | Registered in `state/pipe_registry.json`; AST read sites verified by `scripts/verify_pipe_continuity.py` |
| **Hourglass Book & Monitor** | `hourglass/state/hourglass/{live_book_state,paper_book_state,live_execution_receipts,paper_trades}.json*` + `state/derived/hourglass_monitor.json` | `oracle_harness.portal_hourglass` + `a_bgt_rsi/ui/oversight` | `inproc` (`oracle_portal`, `oversight_v1`; former `:8792` retired) | `/api/v2/feeds/oracle_portal/hourglass-portfolio`, `/api/v2/oversight/{monitor,market}` | Rule 26 `executable: false`; Rule 27 live vs `SIMULATED PAPER` split; F39 book/monitor clock skew alert; F41 `entry_version_witness`; PR #327 failed services vs daily failed runs |
| **Hourglass Blind Firewall** | `hourglass/state/hourglass/{backtest_queue,market_telemetry,oracle_lab_feedback}.jsonl` | `oracle_harness.tools.market_translator` | `inproc` (`oracle_portal`) | `/api/v2/hourglass/versions` | `hourglass-backtest-spec/v1` hash chain (zero `a_bgt_rsi`/theory leaks); 3-bucket telemetry separation |
| **Paper Pipeline (Track C)** | `oracle_system/state/campaigns/<slug>/` + `publication/` | `oracle_harness.portal_paper` (`portal-paper-pipeline/v1`) | `inproc` (`oracle_portal`) | `/api/v2/feeds/oracle_portal/{paper-pipeline,paper-artifact}` | Dynamic `<slug>` discovery; Dual-Axis `Integrity Floor` vs `nash-external-v1` `External Venue`; `human_review_eligible` legacy anti-conflation |
| **Lab Research & Operations** | `a_bgt_rsi/{run_state,memory,logs}/*.jsonl` | `a_bgt_rsi/ui/backend` + `oracle_harness.research_spine` | `inproc` (`nara_lab`; former `:8700`/`:5173` retired) | `/api/v2/now`, `/api/v2/feeds/nara_lab/*` | Query-bounded feeds (`/api/coordinator/cycles` excluded from v2); `apparatus-audit` claim-to-call binding |
| **Framework Brain** | `a_bgt_rsi` JSONL -> `agent_system/memory/brain/{narratives,edges,drift_signals,proposals}.jsonl` | `scripts/{ingest_apparatus,project_pages,project_summary,project_map}.py` | HTTP `:5180/api/{summary,proposals,operations,map}` (isolated process) | `/api/v2/feeds/framework_brain/*` | `summary.json == summary_data.js`; `verify_brain_view.py` 5 gates; strict one-way firewall (`apparatus ∩ brain = ∅`) |

## 2. Diagnostic Commands by Pipe Family

```bash
# 1. Oracle continuity registry + static AST read-site audit
PYTHONDONTWRITEBYTECODE=1 python3 -B /home/decross1/projects/oracle_system/scripts/verify_pipe_continuity.py

# 2. Lab claim-to-wrapper-argument binding audit
cd /home/decross1/projects/oracle_system && PYTHONDONTWRITEBYTECODE=1 python3 -B -m oracle_harness apparatus-audit

# 3. Brain 5-family determinism, schema v2, cross-derivation & parity check
cd /home/decross1/projects/agent_system && BRAIN_CONSUMER_ROOT=/home/decross1/projects/a_bgt_rsi PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/verify_brain_view.py

# 4. Oversight v2 unified source health & transport breakers
curl -fsS http://127.0.0.1:8794/api/v2/health/sources | python3 -m json.tool
```
