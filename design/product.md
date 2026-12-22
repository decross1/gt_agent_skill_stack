# Product Context: Agentic Research Lab Interfaces

**Status:** Canonical product brief for UI/UX planning, implementation, and review across the portfolio (`agent_system`, `oracle_system`, `a_bgt_rsi`).
**Updated:** 2026-12-22

## 1. Mission & Users

The portfolio operates as an autonomous and human-stewarded research lab across three primary active web surfaces, plus two legacy local `oracle_system` interfaces (standalone `hourglass` execution stays strictly isolated with zero order or promotion UI controls):

1. **Oversight v1 (`127.0.0.1:8792` Spark loopback; private Tailscale HTTPS `:8790` → `:8793`, `a_bgt_rsi/ui/oversight/`)** — Current persistent production read-only cross-repo portal covering Now, Lab research/operations/runtime, Oracle memory/direction/skills, and Hourglass market/monitor/version evidence (`strategies.paper` + F41 `entry_version_witness`). Zero write, collector, broker, or promotion endpoints.
2. **Oversight v2 preview (`127.0.0.1:8794` Spark loopback; private Tailscale HTTPS `:8794`, `a_bgt_rsi/ui/oversight_v2/`)** — Live read-only single-entry preview (`oversight-v2-preview.service`, empty-root `bwrap` sandbox, Mode B1 w/ step-up passphrase unlock + in-browser WebAuthn Passkey registration, `AllowFunnel=false`, `broker_execution: false`, all write lanes paused awaiting owner sign-off) serving **all 14/14 pages across all 5 workspaces** over canonical read-only `/api/v2/feeds/*` pass-throughs (`0` `recharts`, `0` `innerHTML`, `0` inline `[style]`, `0` `<dl>`): **Gate 0** (auth/shell/Sources, F37 fixed, `⌘K`), **Now** (Page 1, `S6-A` active scope `Needs you: 1` [`P-030`], Lab loop stall alert), **Research** (Pages 4–6 + Page 13 **Track C Dual-Axis `Paper Pipeline`** `/research/paper` & `/research/paper/:campaignId` over `portal-paper-pipeline/v1` w/ dynamic `state/campaigns/<slug>/` discovery, `pure_theory`/formal-proof support, lazy artifacts, `Integrity Floor` vs Nash-anchored `External Venue`, `SubScoresBulletChart`, `DeskRejectCard`, `Stage0PitchCard`, legacy anti-conflation guard, live Campaign #1 `2.4/10` `DESK_REJECT_RISK`, and materialized `optimal_delegation_oligopoly_v1` Milestone 2 35-page pure-theory bundle), **Hourglass** (**`Book & Activity`** `/#/hourglass` Tab 1 of 4 over canonical read-only `portal-hourglass-portfolio/v1` — live equity + defined-risk option spreads, active hunting strategies, distinct-order execution ledger, pure-SVG equity/drawdown & Learning-Lane tuition curves, dynamic `SCOPE-v1.4` wash-sale/Learning-Lane rails, strict Rule 27 live vs `SIMULATED PAPER` segregation, Option A remote `D2` step-up gating, plus Pages 2–3 `Watch & Paper`, `Monitor & Risk`, `Versions & Eval`, F39/F41, strictly Rule 26 read-only), **Memory** (Page 7 `Ledger & Lineage`, Page 8 `Essence Atlas & Vault`, Page 12 `Full-System Architecture Atlas`), and **Systems** (Page 9 `Operations/Runtime/Traces`, Page 10 `Channel & Inbox`, Page 11 dark-first `Brain, Work Graph, Skills & Proposal Review`). `S1` (all 3 repos), `S2` (3-of-3 upstream services: `oversight_v1`, `nara_lab`, `framework_brain`), `D1` (`S6-B`, `29 → 4` skills), `D2b` (`plan_draft.json` & static `pages/*.md` retired), `D6`, `D2a` Phase 1, `Rule 8`, Track C Dual-Axis, Hourglass `Book & Activity`, and `optimal_delegation_oligopoly_v1` Milestone 2 are live; only `D2a` Phases 2–3, `D3`, `D4`, and `2026-09-sessions/` remain held awaiting owner rulings (`ui/oversight_v2/docs/OWNER_REVIEW_GUIDE.md`). Rasu (`:443`) and loopback backend APIs remain untouched.
3. **Nara Research Lab UI (`:5173` frontend / `:8700` backend, `a_bgt_rsi`)** — Empirical game-theoretic and recursive self-improvement (RSI) research dashboard: Now/Operations view, Evidence Ladder (`L0`→`L5`), experiment runs, and apparatus supervision.
4. **Framework Brain (`:5180`, `agent_system`)** — Dev-time observation, skill-conformance (`harvest`), anomaly/drift detection, and proposal-review graph (`dashboard.html`, `graph.html`, `activity.html`, plus contextual `proposal_review.html`).
5. **Legacy local `oracle_system` surfaces** — **Oracle Portal** (loopback preview; previously `:8790`, now superseded for persistent read-only monitoring by Oversight v1) and **Oracle Memory Cockpit (`:8765`)** (read-only append-only event ledger `state/events.jsonl` and charter inspection).

**Boundary:** Standalone `hourglass` (`decross1/hourglass`, `SCOPE-v1.2`–`SCOPE-v1.4`) owns Ring-0 execution, broker transport, blind backtesting, and `capital_mandate.json` (IRS loss-only 31-day wash sale, PDT protection until `$25k` equity trade-frequency re-evaluation, ring-fenced `$100` Micro-Live Learning Lane, 8% drawdown breaker, cash floor with SGOV untouched, instant `KILL_SWITCH`). Oversight v1 and `oracle_system` consume Hourglass evidence read-only and never expose order, broker, or live-promotion controls.

The primary user (the lab owner) requires **high-density visual interfaces paired with concise, proximate explanations**. Screens must make it effortless to see what agents are doing, how beliefs and memory evolve over time, what scientific experiments establish, and where human judgment or gate clearance is needed.

---

## 2. Central Questions by Domain

Every screen or panel must begin by stating which of these questions it answers:

| Area | Primary Questions the Interface Must Answer |
|---|---|
| **Agent runtime** | What is running, waiting, retrying, or complete? Where did execution diverge? Which agent or loop needs human attention right now, and why? |
| **Agent memory** | What does an agent currently believe? Which source episode established it? When was it valid (`valid_from` → `valid_to`), and what superseded it (`expired_at`)? |
| **Context and evidence** | Which entities, sources, hypotheses, decisions (`D-NNN`), and experiments are connected? What typed edge (`Semantic`, `Temporal`, `Causal`, `Entity`) connects them? |
| **Scientific experiments** | What controlled change occurred between runs? What evidence supports the result? Is the lift repeatable across seeds and comparable across evaluation versions? |
| **Analytics** | Which parameter combinations explain an outcome? What tradeoffs (cost, latency, Brier score, survival rate) remain after filtering? |
| **Game theory** | Which strategies outperform which opponents? Are there non-transitive cycles (`A > B > C > A`) or population dynamics hidden by a scalar ranking? |
| **Research insights** | How did we reach a conclusion? Can an auditor or human revisit the exact dataset, commit hash, filter state, and evidence chain? |

---

## 3. Core Product & Terminology Conventions

1. **Chat/CLI as Control Panel, Spatial/Analytical Surface as Workspace:**
   - Do not render primary system state as flat chat transcripts or raw `<dl>` key-value dumps.
   - Separate the **Control / Filter Strip** (compact top or side bar) from the **Analytical / Spatial Workspace** (timelines, bitemporal scrubbers, spatial canvases, structured comparison tables, payoff matrices).
2. **Epistemic Provenance is First-Class (`AGENTS.md` Rule 3):**
   - Every material claim, edge, or summary metric must distinguish its epistemic status:
     - `observed` — directly verified from an immutable ledger, process table, or git commit.
     - `inferred` — derived by deterministic rules over incomplete observations.
     - `synthesized` — aggregated across multiple records or domains.
     - `proposed` — candidate change awaiting human or steward review.
     - `speculative` — unverified hypothesis or exploratory branch.
     - `oracle_taste` — structural resonance or curiosity bridge from the owner's Essence profile.
     - `unknown` — genuinely absent from available sources (must state *why* it is unknown, e.g., `"No heartbeat recorded in spawn.jsonl"`).
3. **Honest Missingness vs. Raw `"UNKNOWN"` Spam:**
   - Never paint a dashboard with dozens of identical `"UNKNOWN"` badges.
   - Distinguish five distinct non-nominal states:
     - **`0` (Explicit Zero):** Measured and found to be zero (e.g., `0` survivors at Ladder rung `L3`). Render as `0`, never `—` or `UNKNOWN`.
     - **`unmeasured` / `not tracked`:** The schema or producer does not emit this field (e.g., passive quota burn when no active telemetry probe is configured). Render muted (`--text-faint`) with a concise tooltip or inline reason (`"Not instrumented"`).
     - **`stale`:** A prior observation exists, but its age exceeds the freshness window. Show the last known value + relative age (`"2h ago · stale"`).
     - **`failed` / `degraded`:** A check ran and failed. Show the specific failure code or reason (`--bad`).
     - **`unknown`:** Reserve strictly for unexpected missing state that requires investigation.
4. **Release & Provenance Visibility:**
   - Every live UI surface is governed by `oracle_ui_release.py` and exposes its running commit vs. repo `HEAD` via `/api/release` or `RELEASE.json`.
   - Derived views (`oracle_view`, Brain pages, Portal insights) are read-only projections; canonical authority always resides in `state/events.jsonl`, `state/charter.json`, and `DECISIONS.md`.
