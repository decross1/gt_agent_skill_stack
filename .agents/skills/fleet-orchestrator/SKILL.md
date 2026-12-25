---
name: fleet-orchestrator
layer: B
runtime-safe: false
pack: core
description: Concurrent multi-agent orchestration for Oracle across T3 frontier fleets (t3_thread_launch, delegate_task, invoke_subagent) and local :30080 subagent pools using fleet-manifest/v1.
---

# fleet-orchestrator

Coordinate concurrent multi-agent work across isolated worktrees and local pools with zero edit collisions. Pair with `oracle-steward`, `gate-check`, `validate`, and `run-log`.

## 1. Require a `fleet-manifest/v1` Plan

- Declare `objective`, `tier` (`t3_frontier | local_readonly_pool | local_worktree_pool`; Tier 3 `local_worktree_pool` stays dark pending promotion gates and owner approval), `budget`, and per-worker `role`, `lane`, `repo`, `base_ref`, `model_tier`, `exclusive_write_paths`, `prompt_or_brief`, and `verification_cmd`.
- Fail closed on overlapping `exclusive_write_paths` or any write touching watched `main`, `state/events.jsonl`, or `state/charter.json`.

## 2. Right-Size Dispatch

- Call `orchestrator_capabilities` once before any `delegate_task`.
- `t3_thread_launch` / `create_threads`: ONLY for 1–3 interactive human-facing threads explicitly requested by the owner.
- `delegate_task` (`isolation: "worktree"`): autonomous isolated-worktree implementation or cross-provider review; follow `next`, never poll; stop superseded runs via `task_cancel`.
- Native `invoke_subagent` / `run_workflow`: fast read-only fan-out within the active workspace.
- Local `:30080` pool (`workers.local_subagent_pool`): headless read-only sweeps capped at `<= 3` concurrent slots (preserving slot 4 for Nara/Oracle).

## 3. Rule 7 & Rule 8 Resilience

- Enforce wall-clock, round, and stagnation budgets on every loop; record outcomes via `run-log`.
- Zero paid API keys. Route strictly via Google (`Gemini Neon` / `Carbon`) + ChatGPT (`Astra`) -> non-blocking local `Mistral-5-Nano` fallback (`provisional_local: true`; always logged and queued for source-bound frontier re-review; never grants merge, admission, or publication authority).

## 4. Independent Judge Gate & Settlement

- Before any merge, sync, or symlink rollout, independently verify every worktree commit via `validate`: repo checks/tests, clean diff against base ref, and zero privacy/secret leaks.
- Halt before RED human gates (`gate-check`), present exact worktree paths/SHAs/gate outputs, and settle finished threads cleanly with `t3_thread_organize`.
