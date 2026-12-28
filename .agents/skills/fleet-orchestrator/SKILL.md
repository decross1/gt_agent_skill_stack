---
name: fleet-orchestrator
layer: B
runtime-safe: false
pack: core
description: Concurrent multi-agent orchestration for Oracle across T3 frontier fleets (t3_thread_launch, delegate_task, invoke_subagent) and dual-port local swarms (workers.local_swarm Tiers 0-3 on :30080 1M + :30082 Muse Glimmer 1.5, plus workers.local_subagent_pool).
---

# fleet-orchestrator

Coordinate concurrent multi-agent work across isolated worktrees and local pools with zero edit collisions. Pair with `oracle-steward`, `gate-check`, `validate`, and `run-log`.

## 1. Require a Manifest Plan (`fleet-manifest/v1` or `local-swarm-manifest/v1`)

- Declare `objective`, `tier` (`t3_frontier | local_readonly_pool | local_readonly_swarm | local_worktree_pool | local_worktree_swarm`), `budget`, and per-worker `role`, `role_class` / `lane`, `repo`, `base_ref`, `model_tier` / `preferred_endpoint`, `exclusive_write_paths`, `prompt_or_brief`, and `verification_cmd`.
- Fail closed on overlapping `exclusive_write_paths` (including parent/child prefix nesting), `"share"` multi-writer worktrees (permanently prohibited), or any write touching watched `main`, `state/events.jsonl`, `state/charter.json`, `hourglass/`, `oracle_system/`, `.git`, `.env*`, `.gitattributes`, `.gitmodules`, or self-fence paths (`workers/local_swarm*`, `config/local_swarm_tier3_gate.json`, `config/model_deployment.json`, `tools/*`).

## 2. Right-Size Dispatch

- Call `orchestrator_capabilities` once before any `delegate_task`.
- `t3_thread_launch` / `create_threads`: ONLY for 1–3 interactive human-facing threads explicitly requested by the owner.
- `delegate_task` (`isolation: "worktree"`): autonomous isolated-worktree implementation or cross-provider review; follow `next`, never poll; stop superseded runs via `task_cancel`.
- Native `invoke_subagent` / `run_workflow`: fast read-only fan-out within the active workspace.
- **Local Dual-Port Swarm (`workers.local_swarm`, Tiers 0–3):**
  - Primary `:30080` (`Mistral-5-Nano-95B-A7B-MXFP4`, Stage 3 Sparkles W21A `1,048,576` ctx / `4,194,304` VMM FP8 KV, 4 slots, Pixtral vision) + Stage 2 specialist `:30082` (`Muse-Glimmer-1.5-30B-INT4-Q4_K`, `65,536` ctx, DFlash-2, vision) coordinated via `DualPortGpuMux` (`<= 3` concurrent batch slots, reserving slot 4 for interactive Oracle/Nara).
  - Supports both `local-swarm-manifest/v1` (reactive hash-chained shared board, structured-only `mentions`, frozen `[system, user, assistant]` prefix caching, cross-model `independent_critic` verification) and lossless `fleet-manifest/v1` bridging (`workers.local_subagent_pool` stays supported for simple headless read-only sweeps).
  - **Tier 3 Isolated Worktrees (`local_worktree_swarm` / `local_worktree_pool`):** Requires verified `tier3-promotion-gate/v1` (`--tier3-gate config/local_swarm_tier3_gate.json`). Opens per-role detached git worktrees inside `0o700` `run_state/local_swarm/<run_id>/worktrees/<role>`, applies atomic scoped JSON `file_edits` only (zero shell/commit/push authority), exports `0o600` `<role>.patch` into `run_dir`, and deterministically removes all worktrees on exit.

## 3. Rule 7 & Rule 8 Resilience

- Enforce wall-clock, round/turn, message, token, and stagnation budgets on every loop; record outcomes via `run-log`.
- Zero paid API keys. Route strictly via Google (`Gemini Neon` / `Carbon`) + ChatGPT (`Astra`) -> non-blocking local `Mistral-5-Nano` / `Muse-Glimmer-1.5` fallback (`provisional_local: true`, `authority_effect: "none_advisory_evidence_only"`, `frontier_rereview_required_for_decisions: true`; always logged and queued for source-bound frontier re-review; never grants merge, admission, or publication authority).

## 4. Independent Judge Gate & Settlement

- Before any merge, sync, or symlink rollout, independently verify every worktree commit or Tier 3 `.patch` via `validate`: repo checks/tests, clean diff against base ref, and zero privacy/secret leaks.
- Halt before RED human gates (`gate-check`), present exact worktree paths/SHAs/patch digests/gate outputs, and settle finished threads cleanly with `t3_thread_organize`.
