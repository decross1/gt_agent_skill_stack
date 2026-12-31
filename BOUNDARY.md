# Scope boundary

Separates the **dev-time harness** (this framework helping humans build projects) from a project's **runtime** (deployed autonomous agents).

## Skill classes

**Dev-only skills — Layers B and C** (`runtime-safe: false`). Currently `lab-ui` (`design` pack), plus `data-pipes-eval`, `design-grill`, `fleet-orchestrator`, `system-eval`, and `ui-eval` (dev-only `core` extensions). Dev-only skills must never be loaded into any project's runtime agent.

**Runtime-safe core — Layer A** (`runtime-safe: true`). The three
execution-discipline skills: `gate-check`, `validate`, `run-log`. A runtime
agent may include the runtime-safe core *by deliberate choice*, never by
accidental inheritance.

## The runtime-safe contract

A skill is `runtime-safe: true` only if it satisfies all five rules:
1. **No assumed human** — emits structured blocked status and stops instead of waiting at a prompt.
2. **No dev-harness dependency** — plain file I/O only (no PRs, git workflow, or IDE-specific tools).
3. **Minimal context cost** — terse and self-contained.
4. **No surprising side effects** — writes only to its declared log/state file; respects gates.
5. **Closed dependency set** — never procedurally invokes a non-runtime-safe skill at runtime.

## Brain firewall & leak vector

- **Pi leak vector:** `~/.pi/agent/skills/` must only contain deliberately selected runtime-safe skills (`filter=runtime-safe` in `install.sh`). Projects running on Pi should pin skill discovery.
- **Brain firewall:** `memory/brain/` and `scripts/brain_server.py` (loopback `127.0.0.1:5180` only) are **dev-time only**. Apparatus runtime emits JSONL logs read from the dev side; it **never** reads from the brain or calls `brain_server.py`.

## Verification

```sh
python3 scripts/verify_pack_boundary.py
./install.sh --verify-firewall          # default target: pi
ls -la ~/.claude/skills ~/.pi/agent/skills 2>/dev/null
```
