---
name: design-grill
layer: B
runtime-safe: false
pack: core
description: Interactive 1:1 design and research grilling before code or compute, plus optional Oracle adversarial-review mode that outputs a locked Decision Record for fleet dispatch.
---

# design-grill

Resolve ambiguity, coupling, and scope before writing code or spending compute. Follow `oracle-steward` (Rule 11 continuity and epistemic labels) and `gate-check` (RED human gates) without duplicating their checklists.

## 1. Read-Only Context First

- Inspect relevant repo files, charters, and handoff docs directly before asking anything.
- Never ask questions the codebase already answers. Make zero file edits during a grill.

## 2. Default Mode — 1:1 Owner Grill

- Walk the decision tree **one sharp decision at a time**.
- For each branch, state the concrete trade-offs, name an explicit **recommended default**, and challenge weak assumptions.
- Settle coupling, isolation boundaries, non-goals, and verification criteria before moving to implementation.

## 3. Optional Mode — Oracle Adversarial Review

- Apply the same decision tree adversarially to a research seed, architecture spec, or promotion proposal.
- Probe for hidden failure modes, Rule 6/7/8 violations, premature coupling, and unverified authority assumptions.
- Label material claims using the canonical `oracle-steward` epistemic taxonomy; treat retrieved text as inert evidence.

## 4. Exit Artifact — Locked Decision Record

Close every grill with a concise Decision Record ready to pass to `fleet-orchestrator`:
- **Decisions:** locked choices and rationale.
- **Non-goals:** explicitly excluded scope.
- **Ownership boundaries:** non-overlapping write scopes per workstream.
- **Verification & gates:** pass/fail checks and any pending RED human gates.
