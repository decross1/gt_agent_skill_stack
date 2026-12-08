# TODO — 2026-12-08: Still-Relevant Items From Stale Worktree & Branch Audit

- **Recorded:** 2026-12-08 (1-month cutoff: `2026-11-08T07:46:37Z`)
- **Base local `main` inspected:** `75750cb9` (note: 5 unpublished local commits ahead of `origin/main` `5a5ef40b`, `observed`)
- **Status:** `proposed` backlog (non-authoritative; preserves `plan.md` as the dogfood-loop authority)
- **Local preservation:** All pruned unmerged local branches and unique dirty worktree files are pinned locally under `refs/archive/branches/2026-12-08/*` and `refs/archive/worktrees/2026-12-08/*` (non-`refs/heads` GC-safe refs; never pushed to `origin`).

---

## 1. Still-Relevant Unmerged Code & Test Candidates

- [ ] **P1 — Strict canonical skill metadata & static resource-reference verifier (`codex/skill-integrity-20261021`)** (`proposed`; absence on `main` `observed`)
  - **Source:** `677af6d42` (2026-10-21, 3 commits, `+1,039` LOC: `scripts/verify_skill_integrity.py` [572 LOC], `tests/test_verify_skill_integrity.py` [467 LOC]).
  - **Why relevant (`observed`):** Complements merged `scripts/verify_pack_boundary.py` and `scripts/verify_skill_lift.py`; enforces explicit skill naming, binds catalog provenance, and fails closed on malformed static resource references.
  - **Restore:** `git show refs/archive/branches/2026-12-08/codex/skill-integrity-20261021:scripts/verify_skill_integrity.py`

- [ ] **P1 — Meta-finding verification & tracking bundle (`oracle/2026-09-25-{findtrack,postrun-verify,trackstate}` + `findshape`)** (`proposed`; absence on `main` `observed`)
  - **Sources (evaluate in order, carried forward from 2026-10-27 audit):**
    1. `oracle/2026-09-25-findtrack` @ `365c23273` (`+850` LOC): `scripts/find_track.py` (317 LOC read-only tracker that refuses to report empty as green), `tests/test_find_track.py`, `tests/test_postrun_verification_rule.py`, and `.agents/skills/{narrate,run-log}/SKILL.md` updates.
    2. `oracle/2026-09-25-trackstate` @ `4bb42ed4d` (`+825` LOC, strict superset of `oracle/2026-09-25-postrun-verify` @ `84b1037f7`): `scripts/check_meta_findings.py` (277 LOC) with `--track-state` enforcing fix-shape before `adopted`, plus `tests/test_check_meta_findings*.py`.
    3. Untracked `tests/test_finding_adoption_shape.py` (373 LOC, from `agent_system_worktrees/oracle-2026-09-25-findshape`): adoption-shape regression test. **Portability note (`observed`):** reads cross-repo absolute paths; rewrite hermetically if adopted.
  - **Restore:** `refs/archive/branches/2026-12-08/oracle/2026-09-25-{findtrack,postrun-verify,trackstate}` and `refs/archive/worktrees/2026-12-08/oracle-2026-09-25-findshape`.

- [ ] **P2 — Consolidated verification runner (`agent_system_master_suite.py`)** (`proposed`; absence on `main` `observed`)
  - **Source:** Untracked files in dirty worktree `framework-wave11-master-held-20261020` (2026-10-20): `scripts/agent_system_master_suite.py` (286 LOC) and `tests/test_agent_system_master_suite.py`.
  - **Restore:** `refs/archive/worktrees/2026-12-08/framework-wave11-master-held-20261020`

- [ ] **P2 — Standing Codex maintenance authority block in `AGENTS.md`** (`proposed`; gap `observed`)
  - **Evidence (`observed`):** Four stale worktrees (`framework-wave11-master-held-20261020`, `agent_system_oracle_{healing,visibility,visibility_delivery}`) carried an identical uncommitted 18–21 line header documenting Derrick's 2026-09-05 standing maintenance authorization (`decross1/gt_agent_skill_stack`), which is present in `oracle_system/AGENTS.md` Rule 5 but absent from `agent_system/AGENTS.md`.
  - **Restore diff:** `git show refs/archive/worktrees/2026-12-08/framework-wave11-master-held-20261020:AGENTS.md`

- [ ] **P3 — Minor UI copy clarity (`oracle/recorded-signal-clarity-20260908`)** (`proposed`; absence `observed`)
  - **Source:** `f6e09606b` (2026-09-08, `+48/-19` LOC: `memory/brain/view/dashboard.html`, `tests/test_dashboard_{attention,usability}.py`). Renames `"What blocks / Recorded blockers"` to `"Evidence to inspect"` to separate recorded signal history from live defect counts.
  - **Restore:** `refs/archive/branches/2026-12-08/oracle/recorded-signal-clarity-20260908`

- [ ] **P3 — Optional audit of Sep-5 healing/activity branches vs current `main`** (`proposed`; core files already on `main` `observed`)
  - **Sources:** `oracle/honest-healing-lifecycle` (`7893f676c`), `oracle/skills-activity-visibility` (`35739e7e4`), `oracle/skills-activity-delivery` (`246c7c139`). All cited implementation files exist on `main` via `4865565`, `9af9255`, `a1cedc1`, and PRs #10–#26; archived under `refs/archive/branches/2026-12-08/` only in case a specific timestamp-qualification edge case needs spot-checking.

---

## 2. Confirmed Superseded / Closed Items

- **PR [#4](https://github.com/decross1/gt_agent_skill_stack/pull/4) (`oracle/brain-usability-20260906` @ `546679e74`, draft, 2026-09-06):** `observed` — superseded by PR #10 (`053fe18`), PR #11 (`f742f63`, `a052f32`, `f5aab2c`), PRs #12–#26, and `16799ea` (`scripts/brain_deploy.py` on `main` grew `+1,300` lines beyond the Sep-6 draft).
- **Superseded Sep 5–7 local branches (`observed`, archived before pruning):** `oracle/as007-plan-{A,B}`, `oracle/as008-plan`, `oracle/as009-plan`, `oracle/self-healing-receipts-20260907` (`test_dashboard_contract_receipts.py` identical on `main`), `oracle/harvest-reference-identity-20260907`, `oracle/work-trace-{projector,foundation,provenance}-20260907` (`work_graph.py` and `test_work_graph.py` byte-identical on `main`).
- **Root `main` reminder (`observed`):** On 2026-12-08, local `main` held 5 unpushed commits (`16799ea..75750cb`) plus uncommitted `memory/brain/*.jsonl` and untracked `handoffs/`; left intact during branch/worktree pruning.
