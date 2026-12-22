# Project Registry

A cross-project index for this machine. The roadmap goal is machine-wide project
awareness; today this file is maintained manually. Add a row per project the
agent system should know about.

Format:

```
## <project-name>
**Path:** <absolute path>
**Kind:** <research pipeline | library | app | ...>
**Stack:** <language / key frameworks>
**Test command:** <...>
**Notes:** <anything an agent should know before touching it>
```

---

## oracle_system
**Path:** `/home/decross1/projects/oracle_system`
**Kind:** portfolio stewardship, bitemporal event-v2 ledger, read-only Hourglass verification/paper handoff, Co-Scientist, legacy Oracle Portal (loopback preview), Memory Cockpit (`:8765`), and mirrored `design/` UI/QA pack
**Stack:** Python `>=3.11` (CI: 3.12; stdlib-first harness); vanilla JS/CSS (`SHARED TOKENS v1`, Tufte tabular density, zero external CDN).
**Test command:** `PYTHONDONTWRITEBYTECODE=1 python3 -m oracle_harness validate && TMPDIR=/tmp PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider && PYTHONDONTWRITEBYTECODE=1 python3 -m oracle_harness memory-eval`
**Notes:**
- Normative mission, scope (`SCOPE-v1.4`, amended 2026-12-22), and authority live in `state/charter.json` and `AGENTS.md`; `state/events.jsonl` is an append-only schema-v2 bitemporal hash-chained ledger (`state/plan_draft.json` was retired under `D2b`; the charter's ratified plan remains authoritative).
- **Never sends broker orders.** Since the 2026-12-06 `SCOPE-v1.2` split, `oracle_system` holds only read-only Hourglass receipt verification, consultation, and paper-handoff audit commands (`oracle_harness/hourglass_receipt.py`, `oracle_harness/watch_reviews.py`); execution, backtesting, and `hourglass/tests/` moved to standalone `hourglass`.
- Legacy Oracle Portal (`:8790` loopback preview) and Memory Cockpit (`:8765`) remain local/legacy surfaces; the persistent read-only cross-repo portal is **Oversight v1** in `a_bgt_rsi/ui/oversight/` (Spark `:8792`, Tailscale HTTPS `:8790` → `:8793`).
- Local `main` is watched for runtime sync; use isolated worktrees and PRs/reviewed commits rather than casually advancing local `main`.
- Owner literary & intellectual taste canon (`state/essence_map.json` & `state/events.jsonl`): *Snow Crash* (Neal Stephenson), *Mountains Beyond Mountains* (Tracy Kidder), *The Emperor of All Maladies* (Siddhartha Mukherjee), *Exhalation* (Ted Chiang), *Klara and the Sun* & *Never Let Me Go* (Kazuo Ishiguro), *Thinking, Fast and Slow* (Daniel Kahneman), *The Righteous Mind* (Jonathan Haidt), *The Selfish Gene* (Richard Dawkins), *Billions and Billions* (Carl Sagan), *Steve Jobs* & *Leonardo da Vinci* (Walter Isaacson), and Philip K. Dick.

---

## hourglass
**Path:** `/home/decross1/projects/hourglass` (GitHub: `decross1/hourglass`)
**Kind:** standalone Ring-0 bounded trading, blind multi-asset backtesting, and deterministic strategy lifecycle engine
**Stack:** Python (`.venv`); `hourglass/` (pure-stdlib Ring-0 kernel, policy, broker adapter, paper trader, watchdog), `backtest/` (blind firewall, DuckDB/Polars lake), `hourglass_loop/` (live transport & orchestrator).
**Test command:** `.venv/bin/python -m unittest hourglass/tests/test_hourglass_policy.py && .venv/bin/python -m hourglass.preflight_week1 && .venv/bin/python -m pytest -q`
**Notes:**
- Extracted from `oracle_system` on 2026-12-06 (`SCOPE-v1.2`), amended on 2026-12-14 (`SCOPE-v1.3`), and amended on 2026-12-22 (`SCOPE-v1.4`). Imports nothing from `oracle_system` or `a_bgt_rsi`.
- `hourglass/{engine,guard}.py` are SHA-256 pinned in `hourglass/preflight_week1.py`; `state/hourglass/capital_mandate.json` governs the designated Robinhood MCP research account (legal rails: IRS loss-only 31-day wash sale, PDT protection until `$25k` equity trade-frequency re-evaluation; ring-fenced `$100` Micro-Live Learning Lane, 8% drawdown breaker, cash floor with SGOV untouched, instant `state/hourglass/KILL_SWITCH` halt).
- `hourglass/reharness_lessons.py` lives here (not in `oracle_system`).
- Local `main` is watched for runtime sync (`hourglass_worktrees/runtime-main`); never modify pinned Ring-0 files, `capital_mandate.json`, or raw market caches casually.
- Zero order/broker/promotion controls are exposed in Oversight or Oracle Portal; `oracle_system` and Lab Oversight v1 are read-only consumers.

---

## a_bgt_rsi
**Path:** `/home/decross1/projects/a_bgt_rsi` (GitHub: `decross1/a_bgt_rsi`)
**Kind:** research apparatus — contract-governed game-theoretic & ML research lab (`:5173`/`:8700`) plus **Oversight v1** persistent read-only portal (`ui/oversight/`, Spark `:8792`, Tailscale HTTPS `:8790` → `:8793`)
**Stack:** Python 3.12 (`.venv-chroma` for apparatus/tests; `ui/.venv` for Oversight/UI backend); TypeScript / TSX (`:5173` Lab Dashboard).
Runtime: Guarded `mistralai/Mistral-5-Nano-95B-A7B-MXFP4` (`flash-resident.service` on `127.0.0.1:30080/v1`, `llamacpp-mistral5` via `sglang-flash` alias, `32768` ctx, `selected_at: "2026-12-21"`) + Oracle/Nara/Meta-Oracle loop on NVIDIA DGX Spark.
**Test command:** `MOCK_LLM=1 .venv-chroma/bin/pytest -q tests/test_evidence_ladder.py tests/test_conviction.py` and `tools/premerge_check.sh origin/main` (UI/Oversight: `PYTHONPATH=ui:. ui/.venv/bin/python -m pytest -q ui/backend/tests/test_oversight*.py`)
**Notes:**
- Has its own authoritative operating contracts — `AGENTS.md`, `CLAUDE.md`, `DECISIONS.md`, and `run_state/`. Those win; this framework's skills only complement them.
- **Oversight v1** (`ui/oversight/portal/README.md`) is the active persistent read-only cross-repo portal (pinned release bundle served on Spark `127.0.0.1:8792` and private Tailscale HTTPS `:8790` → `:8793`, separate from the `:5173`/`:8700` Lab observatory).
- **Oversight v2 preview** (`ui/oversight_v2/`, `oversight-v2-preview.service`) is live on Spark `127.0.0.1:8794` and private Tailscale HTTPS `:8794` (Mode B1 read-only, step-up passphrase unlock + in-browser WebAuthn Passkey registration, empty-root `bwrap` sandbox, `broker_execution: false`, all write lanes paused awaiting owner sign-off; **all 14/14 pages across all 5 workspaces live** via canonical read-only `/api/v2/feeds/*` pass-through: **Now** [Page 1, `S6-A` active scope `Needs you: 1` (`P-030`)], **Research** [Pages 4–6 + Page 13 **Track C Dual-Axis `Paper Pipeline`** `/research/paper` & `/research/paper/:campaignId` over `portal-paper-pipeline/v1` w/ dynamic `state/campaigns/<slug>/` discovery, `pure_theory`/formal-proof support, lazy artifacts, & materialized `optimal_delegation_oligopoly_v1` Milestone 2], **Hourglass** [**`Book & Activity`** `/#/hourglass` Tab 1 of 4 over canonical read-only `portal-hourglass-portfolio/v1` — live equity + defined-risk option spreads, active hunting strategies, distinct-order execution ledger, pure-SVG equity/drawdown & Learning-Lane tuition curves, strict Rule 27 live vs `SIMULATED PAPER` segregation, Option A remote `D2` step-up gating, plus Pages 2–3 `Watch & Paper`, `Monitor & Risk`, `Versions & Eval`, Rule 26 read-only], **Memory** [Page 7 `Ledger & Lineage`, Page 8 `Essence Atlas & Vault`, Page 12 `Full-System Architecture Atlas`], and **Systems** [Page 9 `Operations/Runtime/Traces`, Page 10 `Channel & Inbox`, Page 11 dark-first `Brain, Work Graph, Skills & Proposal Review`]; `D1` [`S6-B`, `29 → 4` skills], `D2b` [`plan_draft.json` & static `pages/*.md` retired], `D6`, `D2a` Phase 1, `Rule 8`, Track C Dual-Axis, Hourglass `Book & Activity`, and `optimal_delegation_oligopoly_v1` Milestone 2 are live while `D2a` Phases 2–3, `D3`, `D4`, and `2026-09-sessions/` remain held; ready for owner walkthrough & cutover review via `ui/oversight_v2/docs/OWNER_REVIEW_GUIDE.md`; Oversight v1 `:8790`/`:8792`/`:8793`, loopback backend APIs, and Rasu `:443`/`:8090` remain untouched).
- Canonical upstream data-pipe PRs merged on `main` (2026-12-21): `a_bgt_rsi` #332 (monitor counts + `loop_alert` skip diagnostics), #333 (optional query bounds on `/api/coordinator/cycles`, `/api/loop_v0/iterations`, `/api/lab_todo`), #334 (reconciled `hourglass_paper_marks` + 4-state `entry_version_witness`), and `gt_agent_skill_stack` #31 (optional `?inbox_limit=` on Brain `/api/summary`).
- Standalone `hourglass` is strictly separate (no live trading or order controls in the Lab or Oversight).
- Completed Campaign #1 (`contextual-adaptation-v1`, `19/19` agenda steps delivered at commit `8cca9b89` across `21` tracked steps, `67.9%` post-build accept rate): preregistered 128-game x 16-seed confirmatory run (`ca-10`), diagnostic & selector-repair arc (`ca-21..23`, `lambda*=0.5` shrinkage reducing `B3` wrong-switch regret from `+0.0329` to `-0.0156`), and final scoped closure (`ca-11: Successor decision - close with a scoped result, claim state NOT_TESTED`).
- Its **runtime** orchestrator is a separate system from this dev-time framework — see `BOUNDARY.md`.
- Read `START_HERE.md` → `LOOP.md` → `ARCHITECTURE.md` → `DECISIONS.md` to orient before touching it.

---

## agent_system
**Path:** `/home/decross1/projects/agent_system` (GitHub: `decross1/gt_agent_skill_stack`)
**Kind:** portable dev-time skill/agent framework (4 skills across 2 packs: `core` and `design`), canonical `design/` UI/QA pack, Framework Brain (`:5180`), and `harvest → propose` / ReHarness feedback pipeline
**Stack:** Markdown/YAML (`SKILL.md`), Python 3 stdlib scripts (`scripts/`, `design/scripts/`), static HTML/JS/CSS (`memory/brain/view/`).
**Test command:** `python3 scripts/verify_pack_boundary.py && python3 scripts/check_design_tokens.py && python3 -m pytest -q`
**Notes:**
- Single source of truth for `.agents/skills/`, `packs/design.txt` (Layer B dev-only, firewalled from Pi runtime via `BOUNDARY.md`), and `design/`.
- Brain UI (`scripts/serve_brain.sh`, default `127.0.0.1:5180`) serves `dashboard.html` (Today), `graph.html` (Work graph), and `activity.html` (Skills & healing), plus contextual `proposal_review.html`. June 2026 design studies are archived under `docs/archive/brain-ui-rubberband-2026-06/`.
- Strict one-way brain firewall: apparatus runtimes emit JSONL and never read from `memory/brain/`.
