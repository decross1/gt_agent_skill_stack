# Portfolio UI Surfaces & QA Contract Runbook (`ui-eval`)

Reference guide for all six portfolio web interfaces, their release-packaging mechanisms, `qa_gate.py` thresholds, and defect-regression invariants.

## 1. Six-Surface Topology & Release Matrix

| Surface | Port(s) | Source Tree | Pinned Release Artifact | Auth & Sandbox Boundary |
|---|---|---|---|---|
| **Oversight v2 Preview** | `127.0.0.1:8794` (+ Tailscale HTTPS `:8794`) | `a_bgt_rsi/ui/oversight_v2/{frontend,backend}` | `/home/decross1/projects/oversight_v2_releases/current/RELEASE.json` | Empty-root `bwrap`, Mode B1 read-only + step-up passphrase & WebAuthn Passkey; `broker_execution: false`, all writes `403 write_disabled` |
| **Oversight v1 Production** | `127.0.0.1:8792` (Spark), `127.0.0.1:8793` (Tailscale `:8790` responder) | `a_bgt_rsi/ui/oversight/` | `/home/decross1/projects/oversight_releases/current/RELEASE.json` | Read-only; strict `default-src 'none'` CSP; `:8793` returns `404` without Tailscale identity headers |
| **Lab Observatory** | `127.0.0.1:5173` (UI), `127.0.0.1:8700` (API) | `a_bgt_rsi/ui/{frontend,backend,sampler}` | `/home/decross1/projects/a_bgt_rsi_dashboard_releases/current.json` | Frozen dashboard manifest (`tools/pinned_paths.py`); local Spark observatory |
| **Framework Brain** | `127.0.0.1:5180` | `agent_system/memory/brain/view/` | `~/.local/state/brain-server/active-release.json` | Dev-time only (`apparatus ∩ brain = ∅`); 3 primary views (`dashboard.html`, `graph.html`, `activity.html`) + `proposal_review.html` |
| **Oracle Memory Cockpit** | Private bind `:8765` | `oracle_system/oracle_harness/view/` | `~/.local/share/oracle-memory-cockpit/releases/<sha>/` | Commit-pinned `bwrap` `SHA256SUMS` verification + `--access-token-file`; read-only default |
| **Legacy Oracle Portal** | Private bind `:8790` | `oracle_system/oracle_harness/portal_view/` + `shared_ui/` | `oracle_system_worktrees/runtime-main` | Token-gated 8-workspace local workbench (superseded for persistent cross-repo monitoring by Oversight v1/v2) |

## 2. Visual & Anti-Slop Quality Gates (`qa_gate.py` & `SHARED TOKENS v1`)

- **`SHARED TOKENS v1` Parity (`agent_system/scripts/check_design_tokens.py`):**
  Marker-fenced `BEGIN SHARED TOKENS` .. `END SHARED TOKENS` CSS custom properties must match across `agent_system/memory/brain/view/tokens.css` and `a_bgt_rsi/ui/frontend/src/tokens.css`, with `--bg-canvas`, `--bg-surface-1`, `--bg-surface-2`, `--fg-primary`, `--fg-secondary`, `--accent-primary`, `--status-{success,warning,danger}`, `--font-sans`, `--font-mono`, and `tabular-nums` present in `oracle_system/oracle_harness/shared_ui/tokens.css`.
- **`qa_gate.py` Static Thresholds:**
  - `external_cdn_count == 0` (zero Google Fonts, unpkg, jsdelivr, cdnjs, or external scripts/stylesheets).
  - `unknown_badge_ratio <= 0.05` (`0` ≠ `unmeasured` ≠ `stale` ≠ `failed` ≠ `unknown`).
  - `dl_term_count <= 24` (`0` `<dl>` tags in Oversight v2!).
  - `fabricated_fallback_count == 0` (no `conviction ?? 0.5` style fabricated numeric defaults).
- **Oversight v2 Strict React/TSX Hygiene:**
  - `0` `recharts` dependencies (pure SVG charts only).
  - `0` `dangerouslySetInnerHTML` or `.innerHTML =` assignments (`SafeMarkdown` / DOM primitives only).
  - All 14 pages across 5 workspaces (`Now`, `Research` incl. Page 13 Dual-Axis `Paper Pipeline`, `Hourglass` incl. `Book & Activity`, `Memory` incl. `Architecture Atlas`, `Systems`).

## 3. Historical UI Defect Regression Checklist

- **F37 (Access-Denial Green Indicator):** Revoked/denied responses must clear data, stop polling, and never leave a stale green live status dot.
- **F39 (Fractional Deadline & Book-vs-Monitor Skew):** Server clock governs expiry; display explicit `Live book newer than monitor` warning when book mtime leads monitor `generated_at`.
- **F41 (4-State `entry_version_witness`):** Strategy-attributed proxy gap renders only under `cycle_and_registry_verified`; unwitnessed entries render explicit warning pills.
- **PR #327 (`current_failed_services_count` vs `daily_failed_runs`):** Distinct failed services KPI (`no` sparkline) stays strictly separate from cumulative daily failed-runs bar chart.
- **Rule 27 (`SIMULATED PAPER` vs Live Book):** Paper holdings, round-trip rehearsals, and simulated fills never mingle with live broker execution rows.
