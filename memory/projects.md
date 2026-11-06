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
**Kind:** steward governance, bitemporal memory ledger, operator portal (`:8790`), memory cockpit (`:8765`), and HOURGLASS `$5,000` trading engine
**Stack:** Python 3.12 (pure-stdlib Ring-0 & harness); vanilla JS/CSS (`SHARED TOKENS v1`, Tufte tabular density, zero external CDN).
**Test command:** `PYTHONDONTWRITEBYTECODE=1 python3 -B -m pytest tests/test_*.py hourglass/tests/ -q` and `python3 scripts/verify_pipe_continuity.py` and `python3 -m oracle_harness validate`.
**Notes:**
- Normative mission and scope live in `state/charter.json`; `state/events.jsonl` is an append-only schema-v2 bitemporal hash-chained ledger.
- Enforces 5-pipe continuity (`Pipe 1` Obsidian/Mobile Note -> Essence Atlas, `Pipe 2` Flash/Nara -> Oracle Milestone Bridge, `Pipe 3` Lab Research + `$5,000` Portfolio + Applied Feedback <-> HOURGLASS, `Pipe 4` ReHarness Backward Qualifications with synthetic-fixture guard, `Pipe 5` Zero-Drift Live UI Release Parity across `:8765`, `:8790`, `:5173`, `:5180`).
- `hourglass/applied_feedback.py` (`Band 0D`) runs 4 deterministic checks on a 48-session `synthesized_benchmark_fixture` (`epistemic_label="synthesized"`) translating `a_bgt_rsi` counter-swapping findings (`home_spy`, `backup_8k_catalyst`, `backup_vol_shock` with `ca-21..23` selector repair: `+2180 bps` vs passive home, `+864 bps` repair lift, `0` false switches vs `6` naive) into strategy evaluation and emits next-campaign proposals back to `a_bgt_rsi/run_state/oracle_nara_mailbox.jsonl`.
- `hourglass/robinhood_live_adapter.py` (`Band 0C`) enforces a 3-mode execution boundary (`DRY_RUN_SANDBOX`, `LIVE_READ_ONLY_SHADOW`, and terminal-gated `LIVE_OWNER_CANARY` with `$50` notional cap and paired `S1` broker stop).
- Owner literary & intellectual taste canon (`state/essence_map.json` & `state/events.jsonl`): *Snow Crash* (Neal Stephenson), *Mountains Beyond Mountains* (Tracy Kidder), *The Emperor of All Maladies* (Siddhartha Mukherjee), *Exhalation* (Ted Chiang), *Klara and the Sun* & *Never Let Me Go* (Kazuo Ishiguro), *Thinking, Fast and Slow* (Daniel Kahneman), *The Righteous Mind* (Jonathan Haidt), *The Selfish Gene* (Richard Dawkins), *Billions and Billions* (Carl Sagan), *Steve Jobs* & *Leonardo da Vinci* (Walter Isaacson), and Philip K. Dick.

---

## a_bgt_rsi
**Path:** `/home/decross1/projects/a_bgt_rsi`
**Kind:** research apparatus — contract-governed, plan-driven game-theoretic & ML research lab (`:5173`)
**Stack:** Python 3.12 (apparatus core); TypeScript / TSX (`:5173` Lab Dashboard).
Runtime: Guarded `Qwen3.8-Flash-Next-NVFP4` (`flash-resident.service` on `127.0.0.1:30080/v1`, SGLang) + Oracle/Nara/Meta-Oracle loop on NVIDIA DGX Spark.
**Test command:** `.venv/bin/python -m pytest tests/test_*.py`
**Notes:**
- Has its own authoritative operating contract — `CLAUDE.md` + `plan.yaml` +
  `run_state/`. That contract wins; this framework's skills only complement it.
- Completed Campaign #1 (`contextual-adaptation-v1`, `19/19` agenda steps delivered at commit `8cca9b89` across `21` tracked steps, `67.9%` post-build accept rate): preregistered 128-game x 16-seed confirmatory run (`ca-10`), diagnostic & selector-repair arc (`ca-21..23`, `lambda*=0.5` shrinkage reducing `B3` wrong-switch regret from `+0.0329` to `-0.0156`), and final scoped closure (`ca-11: Successor decision - close with a scoped result, claim state NOT_TESTED`).
- Receives bidirectional applied strategy feedback packets (`Band 0D`) via `run_state/oracle_nara_mailbox.jsonl` to drive Campaign #2 under the 4-Benchmark Hill-Climb Suite.
- Its **runtime** orchestrator is a separate system from this dev-time framework — see `BOUNDARY.md`.
- Read `PROJECT_CONTEXT.md` → `ARCHITECTURE.md` → `DECISIONS.md` → `plan.yaml`
  to orient before touching it.
