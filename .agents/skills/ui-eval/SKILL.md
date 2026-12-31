---
name: ui-eval
layer: B
runtime-safe: false
pack: core
description: Read-only multi-surface UI evaluation across Oversight v2 (:8794), Oversight v1 (:8792/:8793), Lab (:5173/:8700), Brain (:5180), Cockpit (:8765), and Portal (:8790) for anti-slop, tokens, security gates, and release drift.
---

# ui-eval

Evaluate the quality, anti-slop compliance (`qa_gate.py`), `SHARED TOKENS v1` parity, read-only/Rule-26 security boundaries, and pinned-release vs workspace-HEAD drift across all six portfolio UI surfaces without mutating state. Complements `lab-ui` (build workflow) and pairs with `data-pipes-eval`, `system-eval`, `validate`, and `gate-check`.

## 1. Hard Read-Only, Privacy & Anti-Slop Floor

- **Zero side effects (`$0` risk):** Perform only `GET`/`HEAD` probes and explicitly non-mutating `403 write_disabled` / `403 origin_mismatch` boundary assertions on loopback (`127.0.0.1`). Never start servers, never read access-token files, and redact RFC1918/Tailscale IPs (`<REDACTED_PRIVATE_IP>`) and `*.ts.net` hostnames (`<REDACTED_TS_HOST>`).
- **Independent verdicts (`validate` + Rule 3):** Evaluate every UI surface and visual/security contract independently (`pass` | `warn` | `fail` | `inconclusive`). Never pass a UI that violates `qa_gate.py`, leaks external CDNs, exposes raw `<dl>` `UNKNOWN` dumps, or weakens Rule 26 (`broker_execution: false`).

## 2. Tier 1 — Fast Multi-Surface UI Evaluation (Default)

From any repository or harness:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B /home/decross1/projects/agent_system/.agents/skills/ui-eval/scripts/evaluate_ui.py --format markdown
```

From `oracle_system`:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B -m oracle_harness ui-eval --format markdown
```

- Use `--format json` for `https://oracle.local/schema/ui-eval/v1`, `--surface <design_tokens_and_qa_gate|oversight_v2|oversight_v1|lab_observatory|oracle_and_brain_surfaces>` to target one surface group, or `--offline` to run static bundle/token/release audits without loopback HTTP.

## 3. Tier 2 — Deep UI Contract & Security Suites (`--deep`)

Append `--deep` (and see [references/ui-surfaces-runbook.md](./references/ui-surfaces-runbook.md) for optional browser/viewport probes when interactive browser verification is requested):

- **Design Tokens & `qa_gate.py` Suites:** `agent_system` (`test_design_pack_and_qa_gate.py`, `test_audit_links.py`) and `oracle_system` (`test_design_pack_and_qa_gate.py`).
- **Oversight v2 BFF Rule 26, CSRF & PR #327 Suites:** `a_bgt_rsi/ui/oversight_v2/backend/tests/{test_ops_and_rule26,test_security_and_csrf,test_quarantine_and_pr327}.py`.

## 4. Mandatory UI Interpretation Rules

1. **Pinned Release Bundle vs Workspace `HEAD`:** Every persistent surface serves a pinned release (`oversight_v2_releases/current`, `oversight_releases/current`, `a_bgt_rsi_dashboard_releases/current.json`, `~/.local/share/oracle-memory-cockpit/releases/`, `~/.local/state/brain-server/active-release.json`). A newly merged repo commit is NOT live in the UI until a reviewed release bundle is cut over; report `parity == "drift"` explicitly as `warn`.
2. **Oversight v2 Zero-Slop & Mode B1 Security Contract (`:8794`):** Must preserve `0` external CDNs, `0` `recharts`, `0` `innerHTML`/`dangerouslySetInnerHTML`, `0` `<dl>` dumps, `capabilities.broker_execution == false`, `write_{oracle,lab,brain} == false`, `POST /api/* -> 403 write_disabled`, cross-origin `Origin -> 403 origin_mismatch`, and broker-route blocklist (`404`).
3. **Oversight v1 Audience Split (`:8792` vs `:8793`):** `:8792` serves local Spark detail under strict `default-src 'none'` CSP; `:8793` is the identity-checked Tailscale responder and MUST return `HTTP 404` to direct anonymous loopback requests.
4. **Private-Bind Token Surfaces (`:8765` Cockpit & `:8790` Portal):** Verify via `/proc/net/tcp` listener presence and static `qa_gate.py` bundle checks—never read or print private `--access-token-file` secrets or LAN bind IPs.
5. **Browser / `preview_*` Discipline:** Do not launch headless browsers or `preview_*` tabs unasked; run `preview_*` viewport checks (`390px` mobile & `1280px` desktop, `0px` horizontal overflow, `#freshness[data-state=ready]`) only when the user explicitly requests live browser inspection.

## 5. Required Evaluation Output

Present every UI evaluation as:
1. **6-Surface Executive Scorecard:** `Surface | Verdict | Pinned Release vs Repo HEAD | QA Gate / Tokens / CSP | Security & Read-Only Posture`
2. **Blocking UI / Security Failures (`fail`):** `qa_gate.py` violations, token mismatches, CDN leaks, or weakened read-only/Rule-26 boundaries.
3. **Release Drift & Packaging Warnings (`warn` / `inconclusive`):** pinned-bundle lag behind workspace `HEAD`s and any human-gated (`RED` / `gate-check`) cutover steps.
