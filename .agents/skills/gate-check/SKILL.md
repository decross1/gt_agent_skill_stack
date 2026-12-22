---
name: gate-check
layer: A
runtime-safe: true
pack: core
description: Halt and report before any human-gated, human-only, or irreversible action. Never proceed past a pending gate or clear it without explicit human action.
---

# gate-check

Stop before any consequential, irreversible, or ownership-unclear action and check the active contract (`AGENTS.md`, plan, pending gates).

## Gates

- **Human-only work** — reserved for a human; print the task and halt without assisting or solving.
- **Human gates** — pending approval checkpoints; survive restarts until explicitly cleared.
- **Irreversible actions** — delete, deploy, publish, spend, credential/security changes; treat as gated unless explicitly authorized.

## Procedure

1. Read the contract and pending gates for the action. When unsure, treat as gated.
2. **If gated:** print *what* is gated, *which* gate, and *what clears it*; record the halt via `run-log`; stop without starting adjacent work that assumes clearance.
3. **If not gated:** proceed and log the action.

## Clearance

- **Attestation-cleared:** record verbatim who attested and when (no paraphrase).
- **Verification-cleared:** run the defined check and record the observed result.
- Never self-clear a gate or coerce a broken check into clearance (see `validate`).
