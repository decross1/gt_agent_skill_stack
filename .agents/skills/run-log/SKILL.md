---
name: run-log
layer: A
runtime-safe: true
pack: core
description: Append one structured JSONL record per executed step (timestamp, task_id, agent, status, expected vs observed, duration_ms) to an append-only log.
---

# run-log

Make execution auditable. Every consequential step, validation, gate halt, or fallback selection gets its own append-only JSONL line.

## Entry shape

Use the project's schema if defined, otherwise:

```json
{
  "timestamp": "<ISO 8601>",
  "task_id": "<step id>",
  "agent": "<actor, e.g. nara, codex, human:id>",
  "skill_used": "<optional skill name>",
  "status": "started | passed | partial_pass | failed | aborted | halted | escalated | skipped",
  "observable_expected": "<declared criterion>",
  "observable_actual": "<observed result>",
  "duration_ms": 0
}
```

## Rules

- **Append-only:** never edit or delete prior lines; record corrections as new entries.
- **Log failures honestly:** non-passing statuses (`failed`, `aborted`, `halted`, `escalated`, `skipped`) get the same rigor as passes.
- **Observed, not intended:** record what actually happened and always name `agent`.
