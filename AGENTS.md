# Agent System

Portable dev-time framework (skills + `design/` + Brain `:5180`) shared across `oracle_system`, `a_bgt_rsi`, `hourglass`, and `agent_system` (`decross1/gt_agent_skill_stack`). A target repo's `AGENTS.md` is authoritative when stricter.

## Hard Safety Floor

1. **Normative state & append-only history:** Target `state/charter.json` is normative and untouched; `state/events.jsonl` and `memory/DECISIONS.md` are append-only (never rewrite history).
2. **Epistemic labels:** Label material claims as `observed`, `inferred`, `synthesized`, `proposed`, `speculative`, `oracle_taste`, or `unknown`. Never coerce a near-miss into a pass.
3. **Authority split:** Standing Codex authorization (2026-09-05; `SCOPE-v1.2`–`SCOPE-v1.4`) covers ordinary Git/GitHub maintenance (branches, commits, pushes, PRs, merges) while preserving unrelated dirty worktree edits. Consequential RED actions remain human-gated (Rule 6): external/public releases, credential rotation or disclosure, host-security weakening, persistent service activation, and capital outside Rule 26.
4. **Subscription-only review (Rule 8):** Review chain uses existing frontier subscriptions — Google (`Gemini Neon` / `Carbon`) and ChatGPT (`Astra`) → non-blocking local `Mistral-5` provisional fallback (logged & queued for source-bound frontier re-review; never widens owner gates, publication, study registration, or conviction/kill authority). Zero paid API fallback on quota limits.
5. **Standalone HOURGLASS & paper boundary (Rules 26–27, `SCOPE-v1.6`):** Standalone `hourglass` owns Ring-0 `hourglass/{engine,guard}.py`, `KILL_SWITCH`, and ratified `capital_mandate.json` hash (`ceceab75635d1e0ef035f96454604dc8f0daad137e064fa97cb4e1d37388b7b3`, amending `SCOPE-v1.5` `3957b04b19003296bfcdf19e275575523d6283ea0eb39f92ee38c010becf8fc0`), with legal rails (IRS loss-only 31-day wash sale, PDT protection until `$25k` equity trade-frequency re-evaluation), autonomous empirical conviction sizing (up to 3 concurrent probes, tactical `SPYM`/`QQQM` Home Anchor and `SGOV` cash-park retired via Priority-0, `hold_unchanged=[]`), 8% drawdown breaker, and 5% cash floor. `oracle_system` and Oversight surfaces stay strictly read-only. Private paper handoffs (Rule 27) stay separate from broker evidence and live promotion.
6. **Privacy & UI gate:** Zero literal LAN IPs, `.ts.net` hostnames, credentials, or secrets in git docs. Reject UI changes failing `python3 design/scripts/qa_gate.py` or introducing raw `<dl>` `UNKNOWN` dumps.

## Skills (9 total, 2 packs)

Located in `.agents/skills/*/SKILL.md` with frontmatter `layer`, `runtime-safe`, and `pack` (see `.agents/PACKS.md` and `BOUNDARY.md`).

### Layer A — Core discipline (`runtime-safe: true`, `core` pack)

| Skill | Purpose |
|---|---|
| `gate-check` | Halt at human gates, human-only work, or irreversible actions before acting. |
| `validate` | Run independent pass/fail checks; report mismatches honestly; never coerce. |
| `run-log` | Append structured JSONL records (observed vs expected, actor, status). |

### Layer B — Dev-only UI, design & orchestration (`runtime-safe: false`)

| Skill | Purpose |
|---|---|
| `lab-ui` | Consolidated UI workflow (`design/`): Munzner brief, representation routing, `SHARED TOKENS v1`, blocking `qa_gate.py`, 4-pass critique, Agent Trace 5-tuple. |
| `design-grill` | Interactive 1:1 design/research grilling before code or compute plus optional Oracle adversarial-review mode (`core` pack, dev-only). |
| `fleet-orchestrator` | Concurrent multi-agent orchestration across T3 frontier fleets and local `:30080` pools using `fleet-manifest/v1` (`core` pack, dev-only). |
| `system-eval` | Read-only 4-pillar health, integrity, and revision-drift evaluation across Lab, Hourglass, Oracle, and Agent Skills (`core` pack, dev-only). |
| `data-pipes-eval` | Read-only end-to-end evaluation of continuity registries, JSONL/SQLite/Brain projections, epistemic firewalls, and live BFF feed envelopes (`core` pack, dev-only). |
| `ui-eval` | Read-only 6-surface UI evaluation (`:8794`, `:8792`/`:8793`, `:5173`/`:8700`, `:5180`, `:8765`, `:8790`) for anti-slop, tokens, security gates, and release drift (`core` pack, dev-only). |

## Portfolio & Boundaries

- `oracle_system`: stewardship + append-only event-v2 ledger (`SCOPE-v1.6`); start continuity turns with `python3 -m oracle_harness validate` and `scripts/oracle-brief`.
- `hourglass`: standalone Ring-0 execution & blind backtesting (CLI/systemd only).
- `a_bgt_rsi`: Nara RSI lab (`:5173`/`:8700`), Oversight v1 (`:8792`/`:8790`), Oversight v2 preview (`:8794`, 13/13 read-only pages).
- `agent_system`: `.agents/skills/` (9 skills, 2 packs), canonical `design/`, Brain (`:5180`, dev-time only — never read by apparatus runtime).
- Memory substrate: `memory/DECISIONS.md` (append-only), `memory/feedback.jsonl`, `memory/brain/` (JSONL ledgers; pre-Dec `rules.md` archived to `memory/brain/archive/rules_pre_2026-12.md`).

## Scope & Verification

Run `python3 scripts/verify_pack_boundary.py`, `python3 scripts/check_doc_skill_counts.py`, and `./install.sh --verify-firewall` before merging skill/boundary edits. Layer-B skills never enter a runtime agent (`BOUNDARY.md`).
