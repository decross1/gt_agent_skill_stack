# Agent System

A portable agent framework — **skills + memory** — built to run unchanged in the
[Pi](https://github.com/badlogic/pi-mono) coding agent and in Claude Code. It
adopts a curated, research-tuned subset of [gstack](https://github.com/garrytan/gstack),
shaped for rigorous ML / research-pipeline work rather than product/SaaS development.

## Why it is portable

There is **one source of truth** and no duplication:

- Skills are authored to the [Agent Skills standard](https://agentskills.io)
  (`SKILL.md`) in `.agents/skills/`.
- The context file is `AGENTS.md`.

Pi reads `.agents/skills/` and `AGENTS.md` natively. Claude Code reads
`.claude/skills/` and `CLAUDE.md`. `install.sh` creates symlinks so both names
point at the same files — edit the originals, both harnesses follow.

## Layout

```
agent_system/
├── AGENTS.md            canonical context file  (CLAUDE.md → symlink)
├── BOUNDARY.md          dev-time vs project-runtime scope boundary
├── install.sh           wires the system into Pi and/or Claude Code
├── .agents/PACKS.md     skill-pack matrix (core / design)
├── design/              canonical UI/UX & visualization specs, qa_gate.py, evals
├── .agents/skills/      canonical skills  (.claude/skills → symlink)
│   ├── gate-check/      halt at human gates / irreversible actions
│   ├── validate/        independent pass/fail checks, never coerced
│   ├── run-log/         append-only JSONL execution log
│   ├── design-grill/    1:1 design/research grill and adversarial review (dev-only)
│   ├── fleet-orchestrator/ concurrent T3 fleet and local :30080 pool orchestration (dev-only)
│   ├── system-eval/     read-only 4-pillar full-system health & drift evaluator (dev-only)
│   ├── data-pipes-eval/ read-only end-to-end data-pipe, firewall & BFF feed evaluator (dev-only)
│   ├── ui-eval/         read-only 6-surface UI anti-slop, token, security & release evaluator (dev-only)
│   └── lab-ui/          consolidated UI/UX plan, build, review & trace workflow
├── .agents/agents/      dev agent profiles (.claude/agents → symlink)
│   ├── planner.md       decompose, sequence, plan
│   ├── builder.md       write, debug, land code
│   ├── experimenter.md  run and log experiments
│   └── auditor.md       independently verify work
└── memory/
    ├── DECISIONS.md     append-only decisions log
    ├── experiments.md   experiment ledger
    ├── feedback.jsonl   harvest findings ledger (append-only)
    ├── conformance.md   per-skill conformance dashboard
    ├── session-latest.md transient session handoff
    ├── projects.md      machine-wide project registry
    └── brain/           brain substrate + view pages (see Brain section)
```

## Install

```bash
./install.sh             # project-local: usable inside this repo
./install.sh --global    # also installs skills for every Claude Code project
./install.sh --global-pi # --global plus Pi global skills (opt-in; see BOUNDARY.md)
./install.sh --uninstall
```

The script never overwrites a real file — only absent paths or existing symlinks.

## Usage

- **Pi:** open this directory; it picks up `AGENTS.md` and `.agents/skills/`.
  Skills are invoked as `/skill:plan-research`, etc.
- **Claude Code:** after `install.sh`, skills load from `.claude/skills/` (or
  globally) and `CLAUDE.md` is read automatically.

Two working modes:
- **Execution discipline** (`core` pack, runtime-safe):
  `gate-check` → execute task → `validate` → `run-log`.
- **UI & visualization** (`design` pack, dev-time): `lab-ui` (with canonical
  references and `qa_gate.py` in `design/`).

## Memory

File-based and harness-agnostic, so nothing is lost moving between Pi and Claude
Code. Pi's runtime `retain`/`recall` and Claude Code's memory tool work on top
of these files; the files are canonical. `DECISIONS.md` is append-only.

## Brain (Phase 3.5)

Append-only JSONL substrate under `memory/brain/` (narratives, edges, proposals)
plus deterministic projections to markdown pages and three primary view pages
in `memory/brain/view/`. These are Today (`dashboard.html`), Work graph
(`graph.html`), and Skills & healing (`activity.html`). Contextual proposal inspection remains
in `proposal_review.html`. The views cover the status strip, needs-you inbox,
agent↔skill cluster map, recorded activity, and healing evidence (schema v2).
Apparatus runtimes such as `a_bgt_rsi` emit JSONL. `scripts/ingest_apparatus.py` projects it into
narratives + lineage edges; `scripts/project_pages.py` renders pages + the
graph `index.json`; `scripts/project_summary.py` emits the dashboard data
(`summary.json` + `summary_data.js`) and `scripts/project_map.py` emits the
cluster-map data (`map_data.js`); `scripts/render_brain.py` emits the per-day
join. The brain
firewall is strict — apparatus never reads from the brain (see `BOUNDARY.md`).

Two operational scripts wrap the above with pidfile + log + lifecycle:

- `scripts/serve_brain.sh` — HTTP server (default `127.0.0.1:5180`) serving
  the view pages + per-day markdown. `BRAIN_BIND=0.0.0.0` for LAN.
- `scripts/watch_brain.sh` — pure-stdlib polling daemon that fires the
  ingest → project → render pipeline on apparatus JSONL changes
  (debounced ~1.5s). Run `scripts/watch_brain.sh start` once and the brain
  stays in sync.

## Scope boundary

The framework is primarily a **dev-time harness** — it helps build projects.
Skills fall in two classes: **dev-only** skills (Layers B and C) that must never
enter a project's runtime agent, and a **runtime-safe core** (the 3 Layer-A
skills) that may be deliberately embedded in a spawned or runtime agent. Full
policy in `BOUNDARY.md`.

## Portfolio repositories

This repo (`decross1/gt_agent_skill_stack`, local checkout `agent_system`) is
the shared skill/design/Brain layer for three companion repositories (details in
[`memory/projects.md`](memory/projects.md)):

| Repository | Role | Primary interfaces |
| --- | --- | --- |
| [`oracle_system`](https://github.com/decross1/oracle_system) | Portfolio stewardship, append-only event-v2 ledger (`SCOPE-v1.4`), read-only Hourglass verification/paper handoff | Legacy Oracle Portal (loopback), Memory Cockpit (`:8765`), Co-Scientist |
| [`hourglass`](https://github.com/decross1/hourglass) | Standalone Ring-0 trading, blind multi-asset backtesting, and lifecycle engine (`SCOPE-v1.2`–`SCOPE-v1.4`) | CLI/systemd only; zero order or promotion controls in Oversight/Portal |
| [`a_bgt_rsi`](https://github.com/decross1/a_bgt_rsi) | Game-theory & RSI research lab + **Oversight v1** production read-only portal + **Oversight v2 preview** | Lab UI (`:5173` / `:8700`), Oversight v1 (Spark `127.0.0.1:8792`, private Tailscale HTTPS `:8790` → `:8793`, `strategies.paper` + F41 `entry_version_witness`), Oversight v2 preview (Spark `127.0.0.1:8794`, private Tailscale HTTPS `:8794`, Mode B1 read-only w/ passphrase + WebAuthn Passkey; **all 14/14 pages across 5 workspaces live**, incl. Hourglass `Book & Activity` `/#/hourglass` over `portal-hourglass-portfolio/v1`, Page 13 Track C Dual-Axis `Paper Pipeline` `/research/paper` w/ dynamic `state/campaigns/<slug>/` discovery & `optimal_delegation_oligopoly_v1` Milestone 2, & `Needs you: 1` [`P-030`]; `D1`, `D2b`, `D6`, `D2a` Phase 1, `Rule 8` live) |
| `agent_system` (`gt_agent_skill_stack`) | Shared `.agents/skills/` (9 skills, 2 packs), canonical `design/` pack, Brain (`:5180`; pre-Dec `rules.md` archived) | Brain UI (`127.0.0.1:5180`) |

## Roadmap

End state: machine-wide project awareness — skills installed globally with
`memory/projects.md` as a cross-project index, eventually refreshed
automatically. See `AGENTS.md` for current conventions.
