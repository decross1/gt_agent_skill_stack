# Agent System

A portable agent framework — skills + memory — that runs unchanged in **Pi** and
**Claude Code**. Authored once against the [Agent Skills standard](https://agentskills.io);
each harness reads the same files via symlinks (see `README.md`).

This file is the stable context both harnesses load on start. Keep it **small and
stable** — detail belongs in skills (loaded on demand) and in `memory/` (loaded
when relevant), not here.

## Skills

Located in `.agents/skills/`, each a `SKILL.md`. Every skill carries three
frontmatter fields — `layer` (A/B/C), `runtime-safe` (true/false), and `pack`
(`core`/`research`/`meta`/`brain`/`design`, see `.agents/PACKS.md`) — 29 skills across
three layers.

### Layer A — Core discipline

Domain-agnostic execution discipline: the framework's reusable core. These six
are the **runtime-safe core** (`runtime-safe: true`) — designated safe to embed
in autonomously spawned / runtime agents, not only dev-time sessions. The
`runtime-safe` contract they must satisfy is defined in `BOUNDARY.md`; per-skill
conformance is verified in Phase 3.

| Skill | Purpose |
|---|---|
| `resume-state` | Resume a plan-driven project from its state file; find the next task, honor gates. |
| `gate-check` | Halt at human gates / human-only tasks / irreversible actions before acting. |
| `validate` | Run validations as independent pass/fail checks; never coerce a near-miss. |
| `fallback` | Switch to a declared alternative — explicit, time-capped, logged. |
| `run-log` | Append a structured JSONL entry per executed step — append-only, auditable. |
| `spawn-contract` | Spawn an autonomous child agent under an explicit, bounded contract: task, done-condition, skill subset, authority cap, budget, escalation. |

### Layer B — Research & build vertical

Vertical skills for research / ML-pipeline engineering — the `research` and
`brain` packs, plus `slip-ladder` from `core`. Dev-time only
(`runtime-safe: false`).

| Skill | Purpose |
|---|---|
| `plan-research` | Design a falsifiable plan: hypothesis, baseline, metric, smallest experiment. |
| `investigate` | Evidence-based debugging via a hypothesis tree — no guess-and-patch. |
| `code-review` | Pre-merge review of a diff, including research-specific risks. |
| `health` | Whole-project checkup with a prioritized status dashboard. |
| `ship` | Mechanical last mile: test, commit, PR, record the decision. |
| `experiment` | Log a single run to the ledger (config, seed, data, metrics). |
| `auto-experiment` | Run an unattended sequence of experiments under a fixed budget. |
| `repro-check` | Gate a result on reproducibility before it is trusted. |
| `brain-recall` | Bounded read-only query of the brain for top-N relevant prior corrections, anomalies, decisions. |
| `narrate` | Human-readable reflection after a task: intent, deltas, lessons, corrections honored. |
| `propose` | File a durable, reviewable proposal to improve a brain page, rule, or skill. |
| `review-proposal` | Route an open proposal to accept/reject/human-review against active rules. |
| `slip-ladder` | Bounded logged deadline extensions (same approach, stated cap) when fallback does not fit. |
| `lab-ui-plan` | Pre-flight Munzner Nested Model screen brief and Component & State Topology Graph (`design/`). |
| `agent-viz` | Route research-lab data shapes and user questions to canonical representations (`design/references/`). |
| `lab-ui-build` | Build high-density, token-compliant lab UIs with explicit epistemic and missingness semantics. |
| `lab-ui-review` | Run blocking `design/scripts/qa_gate.py` verification and structured 4-pass UI/UX critique. |
| `trace-and-distill` | Record Agent Trace 5-tuples and distill UI corrections into harvest findings and ReHarness qualifications. |

### Layer C — Orchestration & meta

Coordination and framework-internal skills. Dev-time only (`runtime-safe: false`).

| Skill | Purpose |
|---|---|
| `orchestrate` | Decompose a multi-role task, delegate to agent profiles, reconcile. |
| `harvest` | Score the framework's own skills against a consumer project's execution trace. |
| `decision-log` | Record a durable decision with its alternatives, rationale, and reversibility. |
| `context-save` | Persist a session handoff to durable memory. |
| `context-restore` | Rebuild context at the start of a session. |

Two working modes:
- **Plan execution** (a contract-governed program): `resume-state` →
  `gate-check` → execute task → `validate` → `run-log`, repeating.
- **Research & build**: `plan-research` → `experiment` → `repro-check` →
  `code-review` → `ship`; `investigate` and `health` as needed.

Use `context-restore`/`context-save` for projects without a formal plan;
`resume-state` for those that have one.

## Agents

Profiles in `.agents/agents/` — named **dev-time** agents, each a role scoped to
a subset of the skills. The `orchestrate` skill decomposes a multi-role task and
routes its parts to these agents.

| Agent | Role | Leans on |
|---|---|---|
| `planner` | Decompose, sequence, design falsifiable plans | `plan-research`, `lab-ui-plan`, `agent-viz`, `resume-state`, `gate-check` |
| `builder` | Write, debug, and land code | `investigate`, `lab-ui-build`, `agent-viz`, `code-review`, `ship` |
| `experimenter` | Run and log experiments | `experiment`, `repro-check`, `run-log` |
| `auditor` | Independently verify work and project health | `validate`, `lab-ui-review`, `trace-and-distill`, `repro-check`, `health`, `gate-check` |

These coordinate the agents that *help build* a project — they are not a
project's own runtime agents. See `BOUNDARY.md`.

## Memory

File-based and harness-agnostic — these files are the shared substrate so
nothing is lost moving between Pi and Claude Code. Pi's runtime `retain`/`recall`
and Claude Code's memory tool operate *on top* of these; the files are canonical.

| File | Role |
|---|---|
| `memory/DECISIONS.md` | **Append-only, date-stamped** log of decisions and corrections. |
| `memory/experiments.md` | Ledger of experiment runs, newest first. |
| `memory/feedback.jsonl` | Append-only ledger of `harvest` findings — consumer-trace evidence about the skills. |
| `memory/conformance.md` | Per-skill conformance dashboard, updated by `harvest`. |
| `memory/session-latest.md` | Transient handoff snapshot — overwritten each session. |
| `memory/projects.md` | Registry of projects on this machine (see Roadmap). |
| `memory/brain/` | Append-only brain substrate (JSONL + projected pages); viewed via `dashboard.html` + `graph.html` — status strip + needs-you inbox + agent↔skill cluster map (schema v2). |

The framework runs its own development as a plan-driven project — `plan.md` with
`run_state/framework.state.json` and `run_state/framework.run.jsonl`. It dogfoods
its own Layer-A skills.

## Conventions

- Start a session with `resume-state` (plan-driven projects) or
  `context-restore`; end it with `context-save`.
- A human gate is blocking — `gate-check` before any consequential or
  irreversible action; never clear a gate without explicit human action.
- Validations are independent checks; a near-miss is a fail. Never coerce.
- Log every executed step via `run-log` — append-only, observed not intended.
- Every research result passes `repro-check` before it is trusted or shipped.
- `DECISIONS.md` is append-only — never rewrite history; date-stamp new entries.
- Prefer the smallest experiment that could disprove a hypothesis.
- Never `ship` with failing or hidden tests.

When the framework is used inside a project that has its own `AGENTS.md` /
`CLAUDE.md` contract, that contract is authoritative — these skills complement
it; they do not override it.

## Repository maintenance & portfolio context

- Derrick's 2026-09-05 standing authorization (mirrored in
  `oracle_system/AGENTS.md` Rule 5) permits Codex sessions managing
  `agent_system` (`decross1/gt_agent_skill_stack`), `oracle_system`,
  `a_bgt_rsi`, and (since 2026-12-06 `SCOPE-v1.2`) standalone `hourglass` to
  modify project content and perform ordinary Git/GitHub repository maintenance
  (branches, commits, pushes, PRs, merges) while preserving each repository's
  data-integrity contract and unrelated worktree changes.
- **Portfolio topology (2026-12-21):** `oracle_system` owns stewardship and
  the append-only event-v2 ledger (`SCOPE-v1.3`); standalone `hourglass` owns
  Ring-0 execution, blind backtesting, and `capital_mandate.json`; `a_bgt_rsi`
  owns the Nara RSI lab (`:5173`/`:8700`) and the persistent read-only
  **Oversight v1** portal (`ui/oversight/`, Spark `127.0.0.1:8792`, private
  Tailscale HTTPS `:8790` → `:8793`) plus the live **Oversight v2 preview**
  (`oversight-v2-preview.service` on Spark `127.0.0.1:8794`, private Tailscale
  HTTPS `:8794`, Mode B1 read-only with passphrase unlock and in-browser
  WebAuthn Passkey registration; Gate 0 + Page 1 `Now` + complete Hourglass
  workspace [Pages 2–3] + complete Research workspace [Pages 4–6] + Memory
  workspace [Pages 7–8] live via canonical read-only `/api/v2/feeds/*`
  pass-through, Waves 4–5 [Pages 9–12: Systems, System Atlas] in progress);
  this
  repo owns the shared `.agents/skills/` (29 skills across 5 packs),
  canonical `design/` specs, Framework Brain (`:5180`), and `harvest → propose`
  pipeline. Consequential actions outside repository maintenance remain
  human-gated.

## Scope boundary

This framework is primarily a **dev-time harness** — it helps a human build
projects. The word "orchestrator" names two systems that must not be conflated:

- **Dev-time** (this framework) — Claude Code / Pi helping build code.
- **Runtime** (the project's own) — the project's own deployed agent system.

**Rule.** Skills fall in two classes. **Dev-only skills** (Layers B and C) must
never be loaded into any project's runtime agent. The **runtime-safe core** (the
6 Layer-A skills) may be *deliberately* embedded in a spawned / runtime agent —
never inherited by accident. The leak vector is the global `~/.pi/agent/skills/`
directory; a project whose runtime runs on Pi must pin its own skill discovery.
Full policy, the `runtime-safe` contract, and verification steps in `BOUNDARY.md`.

## Roadmap

The intended end state is a system that understands **all projects on this
machine** — installed globally (`install.sh --global`) so the skills are
available everywhere, with `memory/projects.md` as a cross-project index. Today
that file is a manually maintained registry; future work is to populate and
refresh it automatically.
