# Skill packs

Skills group into **packs** declared in each `SKILL.md` frontmatter (`layer`, `runtime-safe`, `pack`). Authoritative source: frontmatter.

## Pack matrix

| Pack | Always installed? | Layer mix | Count | What it covers |
|---|---|---|---|---|
| `core`   | yes — every consumer | A | 3 | Runtime-safe execution discipline: gate halts, independent validation, append-only run logging. |
| `design` | opt-in               | B | 1 | Consolidated UI/UX planning, representation routing, build craft, blocking `qa_gate.py`, and trace distillation. |

Total: 4 skills today.

## Pack contents

### `core` (always installed)

- `gate-check` (A) — halt at human gates, human-only work, or irreversible actions.
- `run-log` (A) — append-only structured execution trace.
- `validate` (A) — independent per-check pass/fail evaluation; never coerce.

### `design` (opt-in vertical)

- `lab-ui` (B) — consolidated Munzner screen brief, `design/references/` routing, `SHARED TOKENS v1`, blocking `design/scripts/qa_gate.py` + 4-pass critique, and Agent Trace 5-tuple distillation.

## Verification

Run `python3 scripts/verify_pack_boundary.py` and `install.sh --list-packs`.
