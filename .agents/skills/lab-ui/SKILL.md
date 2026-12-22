---
name: lab-ui
layer: B
runtime-safe: false
pack: design
description: Consolidated UI/UX workflow for research-lab interfaces (Munzner brief, canonical visualization routing, SHARED TOKENS v1 build, blocking qa_gate.py review, and Agent Trace 5-tuple distillation).
---

# lab-ui

End-to-end dev-time workflow for HTML/CSS/SVG/JS/TS changes across Oracle (`:8790`, `:8765`), Nara (`:5173`), Brain (`:5180`), and Oversight v2 (`:8794`). Canonical specs live in `design/`.

## 1. Plan & Route

- Produce a concise **Munzner Nested Model** brief (Domain task → Data shape → Visual encoding → Interaction) and Component & State Topology before editing.
- Route data shapes via `design/references/` (`bitemporal state`, `spatial essence atlas`, `quantitative risk bands`, `Pareto/ablation tables`, `multi-agent fleet`).

## 2. Build

- Use `SHARED TOKENS v1` (`design/system.md`), Tufte tabular typography (`font-variant-numeric: tabular-nums`), keyboard navigation, and zero external CDN dependencies.
- Keep epistemic and missingness states distinct (`0` ≠ `unmeasured` ≠ `stale` ≠ `failed` ≠ `absent`). Never emit raw `<dl>` `UNKNOWN` dumps, `innerHTML`, or inline `[style]` under strict CSP.

## 3. Blocking Review & Critique

- Run `python3 design/scripts/qa_gate.py <entry.html>` (must pass with `violations: []`, `overflow_px: 0`, `external_cdn_count: 0`, `dl_term_count: 0`, `unknown_badge_ratio <= threshold`).
- Run a source-bound ready-state Chromium probe (`P-030`): verify `#freshness[data-state=ready]` at both `390px` and `1280px`, `0px` rendered overflow, and historical relation-edge correspondence.
- Complete a 4-pass critique: (1) Epistemic & missingness honesty, (2) Representation fit, (3) Tufte data-ink & mobile (`390px`), (4) Accessibility & security/privacy (`0` LAN IP / `.ts.net` leaks).

## 4. Trace & Distill

- Record Agent Trace 5-tuples (`what, when, who, why, where`) via `design/scripts/record_agent_trace.py` when closing a build/review cycle, and distill verified `qa_gate.py` findings into ReHarness qualifications / `skill_signals`.
