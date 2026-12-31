# Skill packs

Skills group into **packs** declared in each `SKILL.md` frontmatter (`layer`, `runtime-safe`, `pack`). Authoritative source: frontmatter.

## Pack matrix

| Pack | Always installed? | Layer mix | Count | What it covers |
|---|---|---|---|---|
| `core`   | yes — every consumer | A + B (dev-only) | 8 | Runtime-safe execution discipline (Layer A) plus dev-only grilling, fleet orchestration, and system/pipes/UI evaluation (Layer B; excluded from runtime manifest). |
| `design` | opt-in               | B | 1 | Consolidated UI/UX planning, representation routing, build craft, blocking `qa_gate.py`, and trace distillation. |

Total: 9 skills today.

## Pack contents

### `core` (always installed)

- `data-pipes-eval` (B) — read-only end-to-end data-pipe, continuity-registry, projection, firewall, and live BFF feed evaluation (dev-only).
- `design-grill` (B) — interactive 1:1 design/research grilling and Oracle adversarial review (dev-only).
- `fleet-orchestrator` (B) — concurrent multi-agent orchestration across T3 fleets and local pools (dev-only).
- `gate-check` (A) — halt at human gates, human-only work, or irreversible actions.
- `run-log` (A) — append-only structured execution trace.
- `system-eval` (B) — read-only full-system health, integrity, and drift evaluation across Lab, Hourglass, Oracle, and Agent Skills (dev-only).
- `ui-eval` (B) — read-only multi-surface UI anti-slop, token, security-gate, and release-drift evaluation (dev-only).
- `validate` (A) — independent per-check pass/fail evaluation; never coerce.

### `design` (opt-in vertical)

- `lab-ui` (B) — consolidated Munzner screen brief, `design/references/` routing, `SHARED TOKENS v1`, blocking `design/scripts/qa_gate.py` + 4-pass critique, and Agent Trace 5-tuple distillation.

## Verification

Run `python3 scripts/verify_pack_boundary.py` and `install.sh --list-packs`.
