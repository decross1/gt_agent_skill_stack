---
name: validate
layer: A
runtime-safe: true
pack: core
description: Evaluate success criteria as independent pass/fail checks. Never coerce a near-miss into a pass; report mis-specified criteria separately and escalate.
---

# validate

Check work against declared success criteria honestly.

## Principles

- **Independent checks:** one criterion = one verdict (`pass` / `fail` / `inconclusive`). Never collapse weak checks behind strong ones.
- **No silent coercion:** a near-miss is a `fail`. Report mismatches; never edit expectations to fit observed output.
- **Mis-specified criterion:** if a criterion itself is unreachable or broken, do not coerce or silently substitute; verify underlying intent separately (labeled as substitute), attach the finding, leave verdict `fail` or `inconclusive`, and escalate.

## Procedure

1. Enumerate every required criterion.
2. Run each check; record **expected → observed → verdict**.
3. Overall verdict is `pass` only if every required check passes (`partial_pass` applies solely when the agent-controlled checks passed and the sole non-pass is an escalated mis-specified criterion).
4. Record the result via `run-log`.
