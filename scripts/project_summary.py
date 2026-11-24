#!/usr/bin/env python3
"""project_summary.py — project the brain's governance/skills/memory layer into
the schema-v2 `summary.json` + `summary_data.js` consumed by dashboard.html.

This is the NARRATIVE BRIEFING projector, distinct from `project_pages.py`
(which emits the GRAPH's per-entity pages + index.json). It reads the same
canonical sources through the same side-effect-free loaders imported from
`project_pages` and emits ONE object — `window.BRAIN_SUMMARY` — whose shape is
the single source of truth between this generator and the page:

  schema_version=2, generated_at, repo, consumer, window,
  status_strip, inbox, agents, skills, matrix, contracts, loop,
  timeline, incidents, rules, attribution, days

Core ideas of v2 (vs the v1 three-act layout):
  - the ATTRIBUTION LADDER: one attribution per run-log row, strict
    precedence (explicit skill_used > status-semantics > task_id pattern),
    plus harvest findings (→ nara) and spawn-contract skill subsets — every
    matrix cell carries per-method counts so explicit never blurs into
    inferred.
  - the NEEDS-YOU INBOX: everything awaiting a human (pending gates, open
    proposals, drift, unverified contracts, stale runs), each with the exact
    resolve command (gate items use the gate_cli form from the consumer's
    ui/backend/human_todo.py).
  - WINDOWING: timeline + by_day buckets are trailing `max_days` anchored on
    the newest observed event date (data-anchored, so reruns on a quiet day
    are no-ops); inbox and governance are NOT windowed.

Stdlib-only. Deterministic + idempotent: compare-before-write excludes
`generated_at`, so a rerun with unchanged inputs touches nothing. Read-only
on the consumer (brain firewall). Consumer resolution: $BRAIN_CONSUMER_ROOT
if set, else a walk-up search for a sibling `a_bgt_rsi` that contains
memory/loop_memory.jsonl — never `REPO.parent` blindly (worktrees would
resolve to a void).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import date as date_cls, datetime, timedelta, timezone
from pathlib import Path

# Side-effect-free parsers + framework path constants from project_pages so the
# two projectors read the same sources through the same code (its main() is
# __main__-guarded; importing runs only constant/regex assignment). Consumer
# paths are NOT imported — project_pages derives them from REPO.parent, which
# is wrong inside a git worktree; resolve_consumer() below is authoritative.
_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from project_pages import (  # noqa: E402
    REPO,
    PROPOSALS,
    FEEDBACK,
    SPAWN_LEDGER,
    FW_DECISIONS,
    load_jsonl,
    load_proposals,
    load_skills,
    load_rules,
    load_decisions,
    slugify,
)
from validate_audit_links import parse_recorded_datetime  # noqa: E402
from blast_radius import blast_radius  # noqa: E402  (same conservative classifier as draft triage)
from verify_reharness_qualifications import (  # noqa: E402
    ZERO as REHARNESS_ZERO,
    verify_qualifications as verify_reharness_qualifications,
)

SCHEMA_VERSION = 2
VIEW_DIR = REPO / "memory" / "brain" / "view"
NARRATIVES = REPO / "memory" / "brain" / "narratives.jsonl"
REHARNESS_QUALIFICATIONS = REPO / "memory" / "brain" / "reharness_qualifications.jsonl"
CONFORMANCE = REPO / "memory" / "conformance.md"
FW_RUN = REPO / "run_state" / "framework.run.jsonl"
SKILLS_DIR = REPO / ".agents" / "skills"
PI_SKILLS_DIR = Path.home() / ".pi" / "agent" / "skills"
_PI_FM_RE = re.compile(r"^---\r?\n(.*?)\r?\n---", re.DOTALL)

WINDOW_DEFAULT_DAYS = 7
WINDOW_MIN_DAYS = 1
WINDOW_MAX_DAYS = 7

# D-042 (a_bgt_rsi/DECISIONS.md): these four are intentionally REFERENCED-ONLY
# in the consumer — harvest must not re-flag them as unused.
BY_DESIGN = {"orchestrate", "experiment", "repro-check", "plan-research"}

# Exact resolve-command form from a_bgt_rsi/ui/backend/human_todo.py
# (_GATE_RESOLVE_TEMPLATE) — the sanctioned write-back channel for gates.
GATE_CLI = (
    ".venv-chroma/bin/python -m orchestrator.gate_cli "
    "--iteration-id {iteration_id} --verdict <valid|invalid|needs_revision> "
    "--note '<why>'"
)
STALE_RUN_AFTER_MIN = 30

# Attribution ladder rung 2 — status semantics. A run-log row with one of
# these statuses (and no explicit skill_used) is governed by the named skill.
STATUS_TO_SKILL = {
    "failed": "validate",
    "partial_pass": "validate",
    "aborted": "validate",
    "recovered": "validate",
    "escalated": "fallback",
    "human_gate_blocked": "gate-check",
    "gate_armed": "gate-check",
    "declared": "slip-ladder",
}
# Statuses that also flag the row in the timeline lane (observed deviations).
FLAG_STATUSES = set(STATUS_TO_SKILL)

# Canonical run-log agents → page hue var + kind. Unknown agents get a
# slug-derived var so the page can still color them deterministically.
AGENT_HUES = {
    "claude-code-main": "--agent-claude",
    "nara": "--agent-nara",
    "coordinator": "--agent-coordinator",
    "workflow": "--agent-workflow",
    "primary-session/integrator": "--agent-integrator",
    "human:decross1": "--agent-human",
    # These are the two closed identities that can be asserted by the
    # proposal-review surface.  They deliberately have distinct presentation
    # identities: neither is a spelling of the legacy ``human:*`` namespace.
    "derrick": "--agent-derrick",
    "oracle": "--agent-oracle",
}
RUNTIME_AGENTS = {"nara", "coordinator"}  # the consumer's own deployed actors

# The proposal-review writer records one of these structured, asserted actors.
# This projector does not authenticate the assertion and must never manufacture
# an authentication claim when a legacy scalar is all that is available.
_CLOSED_ACTORS = {
    "derrick": {"type": "human", "kind": "human"},
    "oracle": {"type": "agent", "kind": "steward"},
}
_CLOSED_ACTOR_AUTHENTICATION = "ui-asserted"
_ACTOR_PRESENTATION_MAX = 64


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def resolve_consumer() -> Path | None:
    """$BRAIN_CONSUMER_ROOT, else walk up from REPO looking for a sibling
    a_bgt_rsi that actually contains memory/loop_memory.jsonl."""
    env = os.environ.get("BRAIN_CONSUMER_ROOT")
    if env:
        p = Path(env).expanduser()
        return p.resolve() if p.exists() else None
    cur = REPO
    for _ in range(8):
        cand = cur / "a_bgt_rsi"
        if (cand / "memory" / "loop_memory.jsonl").exists():
            return cand.resolve()
        if cur.parent == cur:
            break
        cur = cur.parent
    return None


def _date_of(iso: str | None) -> str:
    return (iso or "")[:10]


def _parse_date(d: str) -> date_cls | None:
    try:
        return date_cls.fromisoformat(d[:10])
    except (ValueError, TypeError):
        return None


def _days_between(older: str, newer: str) -> int | None:
    a, b = _parse_date(older), _parse_date(newer)
    if a is None or b is None:
        return None
    return (b - a).days


def _trim(s: str | dict | list | None, n: int = 100) -> str:
    if s is None:
        return ""
    if not isinstance(s, str):
        s = json.dumps(s, ensure_ascii=False, sort_keys=True) if isinstance(s, (dict, list)) else str(s)
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


def agent_hue(agent_id: str) -> str:
    return AGENT_HUES.get(agent_id, "--agent-" + slugify(agent_id))


def agent_kind(agent_id: str) -> str:
    closed = _CLOSED_ACTORS.get(agent_id)
    if closed is not None:
        return closed["kind"]
    if agent_id.startswith("human:"):
        return "human"
    if agent_id in RUNTIME_AGENTS or "nemoclaw" in agent_id:
        return "runtime"
    return "dev"


def _actor_projection(
    actor_id: str,
    actor_type: str,
    kind: str,
    hue: str,
    authentication: str | None,
    cryptographically_authenticated: bool | None,
    source: str,
) -> dict:
    """Return the one stable, non-authoritative actor presentation shape."""
    return {
        "id": actor_id, "type": actor_type, "kind": kind, "hue": hue,
        "authentication": authentication,
        "cryptographically_authenticated": cryptographically_authenticated,
        "source": source,
    }


def _bounded_unrecognized_actor_id(raw: object) -> str:
    """Bound an untrusted actor claim without collapsing long IDs together.

    The clipped slug is presentation-only; the small digest makes two long,
    otherwise-identical prefixes deterministic but distinct.  No raw claim or
    asserted authentication value enters the generated view.
    """
    text = raw if isinstance(raw, str) else ""
    stem = slugify(text)[:38] or "unnamed"
    digest = hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:12]
    return f"unrecognized:{stem}-{digest}"


def _malformed_actor() -> dict:
    return _actor_projection(
        "unknown:malformed-actor", "unknown", "unknown",
        agent_hue("unknown:malformed-actor"), None, None,
        "malformed_structured_actor",
    )


def project_actor(row: object) -> dict:
    """Project actor attribution without upgrading an assertion into proof.

    New verdict rows contain an exact structured writer assertion: ``id``, the
    matching identity ``type``, ``authentication='ui-asserted'``, and
    ``cryptographically_authenticated=false``. Only those two complete closed
    records are recognized. An arbitrary or malformed structured actor is
    visibly labelled as such; it never falls through to a potentially
    conflicting legacy ``agent_id``. Older scalar rows retain their historic
    behavior, with authentication explicitly unavailable.
    """
    if not isinstance(row, dict):
        return _malformed_actor()
    structured = row.get("actor")
    if structured is not None:
        if not isinstance(structured, dict):
            return _malformed_actor()
        actor_id = structured.get("id")
        actor_type = structured.get("type")
        authentication = structured.get("authentication")
        crypto = structured.get("cryptographically_authenticated")
        known = _CLOSED_ACTORS.get(actor_id) if isinstance(actor_id, str) else None
        if (known is not None and actor_type == known["type"]
                and authentication == _CLOSED_ACTOR_AUTHENTICATION
                and crypto is False):
            return _actor_projection(
                actor_id, actor_type, known["kind"], agent_hue(actor_id),
                _CLOSED_ACTOR_AUTHENTICATION, False, "structured_ui_assertion",
            )
        # A claimed closed identity with any wrong/missing writer field is
        # malformed, never an alternate third party or authentication proof.
        if known is not None:
            return _malformed_actor()
        if (isinstance(actor_id, str) and actor_id.strip()
                and isinstance(actor_type, str) and actor_type.strip()):
            # Preserve only a small deterministic label for an unrecognized
            # assertion.  Its supplied authentication/crypto claims are not
            # surfaced as evidence or proof.
            unrecognized_id = _bounded_unrecognized_actor_id(actor_id)
            return _actor_projection(
                unrecognized_id, "unknown", "unknown", agent_hue(unrecognized_id),
                None, None, "unrecognized_structured_actor",
            )
        return _malformed_actor()

    # Legacy values are evidence only of the scalar identity.  This preserves
    # historic human:* presence while making the lack of authentication plain.
    raw_agent_id = row.get("agent_id")
    agent_id = raw_agent_id.strip() if isinstance(raw_agent_id, str) else ""
    if not agent_id:
        return _actor_projection("unknown", "unknown", "unknown",
                                 agent_hue("unknown"), None, None, "missing_actor")
    closed = _CLOSED_ACTORS.get(agent_id)
    if closed is not None:
        # A scalar identifier does not carry the writer's complete assertion;
        # it must never make a legacy row look like a verified closed identity.
        legacy_id = f"legacy-unverified:{agent_id}"
        return _actor_projection(
            legacy_id, "unknown", "unknown", agent_hue(legacy_id),
            None, None, "legacy_closed_identity_unverified",
        )
    return _actor_projection(
        agent_id, "human" if agent_id.startswith("human:") else "agent",
        agent_kind(agent_id), agent_hue(agent_id), None, None, "legacy_agent_id",
    )


def canon_runlog_agent(raw: str | None, default: str) -> tuple[str, bool]:
    """(canonical agent, explicit?) for a run-log row. Workflow limb labels
    (workflow:wf_xxx/limb-a) collapse to 'workflow'; nara sub-labels to
    'nara'; empty falls to the per-file default (FR-003 canonicalization)."""
    r = (raw or "").strip()
    if not r:
        return default, False
    if r.startswith("workflow:") or r == "workflow":
        return "workflow", True
    if r == "nara" or r.startswith("nara:") or r.startswith("nara."):
        return "nara", True
    return r, True


def load_runlog(path: Path) -> list[tuple[int, dict]]:
    """Run-log rows with line numbers (for source refs). Absent-file tolerant."""
    out: list[tuple[int, dict]] = []
    if not path.exists():
        return out
    with path.open() as f:
        for ln, raw in enumerate(f, 1):
            raw = raw.strip()
            if not raw:
                continue
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                out.append((ln, obj))
    return out


def collapse_proposals(rows: list[dict]) -> dict[str, dict]:
    """Group lifecycle rows in physical append order, never timestamp order.

    Timestamps describe an observation; they cannot move an earlier claim past
    a later decision. The governing verdict is selected by final_verdict.
    """
    by_pid: dict[str, list[dict]] = {}
    for r in rows:
        pid = r.get("proposal_id")
        if pid:
            by_pid.setdefault(pid, []).append(r)
    return {pid: {"first": h[0], "latest": h[-1], "lifecycle": h}
            for pid, h in by_pid.items()}


def final_verdict(p: dict) -> str:
    # Enactment/verification evidence is appended after the verdict.  Preserve
    # the governing verdict instead of letting a later evidence row reopen a
    # closed proposal merely because it carries no verdict field itself.
    for row in reversed(p["lifecycle"]):
        if row.get("verdict"):
            return row["verdict"]
    return "open"


def lifecycle_state(p: dict) -> str:
    """draft | open | human-review | closed — the proposal's LANE (distinct from
    its raw verdict). A 'draft' is a bubbled candidate (status=='draft' on its
    latest row, no verdict yet) that is NOT in review; a promotion row (status
    'open', or a verdict) moves it out of the draft lane. Keys off the LATEST row
    so an append-only promotion flips draft→open without rewriting the draft.

    This is the authority for 'is this proposal in the open review queue?' —
    final_verdict alone can't tell a draft from an open proposal (both have no
    verdict), which is why a draft would otherwise leak into the inbox."""
    verdict = final_verdict(p)
    if verdict != "open":
        return "human-review" if verdict == "human-review" else "closed"
    latest = p["latest"]
    if (latest.get("status") or "").strip() == "draft":
        return "draft"
    return "open"


# An acceptance is a decision, not proof that an edit occurred.  The optional
# append-only evidence rows below deliberately require an exact commit/path
# link, and verification must bind to that same commit.  Free-form prose and
# commit-subject matches are discovery hints only; neither advances this state.
_FULL_GIT_SHA = re.compile(r"^[0-9a-f]{40}$")
_OUTPUT_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _proposal_verdict_row(p: dict) -> dict | None:
    """Latest lifecycle row that actually records the current verdict."""
    for row in reversed(p["lifecycle"]):
        if row.get("verdict"):
            return row
    return None


def _proposal_verdict_index(p: dict) -> int | None:
    """Index of the governing verdict in append order, if it exists."""
    for index in range(len(p["lifecycle"]) - 1, -1, -1):
        if p["lifecycle"][index].get("verdict"):
            return index
    return None


def _target_skill_contract(p: dict) -> str | None:
    """Exact contract path a skill proposal must prove it changed."""
    first = p["first"]
    if (first.get("target_type") or "").strip() != "skill":
        return None
    target = (first.get("target") or "").strip()
    if not re.fullmatch(r"[a-z0-9-]+", target):
        return None
    return f".agents/skills/{target}/SKILL.md"


def _valid_relative_paths(paths: object) -> list[str] | None:
    if not isinstance(paths, list) or not paths:
        return None
    cleaned = []
    for path in paths:
        if not isinstance(path, str) or not path or path.startswith("/"):
            return None
        pure = Path(path)
        if ".." in pure.parts:
            return None
        cleaned.append(path)
    return cleaned


def _commit_changed_paths(repo_root: Path, commit: str) -> set[str] | None:
    """Changed repository-relative paths for one exact commit, else None.

    This validates only a durable, locally inspectable Git fact.  It does not
    infer semantic enactment from a commit subject or a natural-language claim.
    """
    try:
        res = subprocess.run(
            ["git", "-C", str(repo_root), "diff-tree", "--no-commit-id",
             "--name-only", "-r", "--root", commit],
            capture_output=True, text=True, timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if res.returncode != 0:
        return None
    return {line for line in res.stdout.splitlines() if line}


def _recorded_date(value: object) -> str | None:
    """A valid source-local receipt date, else unknown; never event proof."""
    parsed = parse_recorded_datetime(value)
    return parsed.date().isoformat() if parsed is not None else None


def proposal_healing_state(p: dict, repo_root: Path = REPO) -> dict:
    """Return the evidence states for one collapsed proposal.

    An enactment row after acceptance names a commit and its changed paths.
    A later verification receipt may report that commit, command, result and
    output digest. This projector does not verify the output bytes or execution,
    so receipts remain reported/pending and cannot establish verified/healed.
    Missing or malformed structural evidence fails closed. 'Enacted' here is
    a checked Git/path fact, not authenticated execution. Temporal metadata is
    qualified independently: malformed/missing dates are None; valid dates are
    source-local recorded dates, not proof of event time or verdict authority.
    """
    verdict_index = _proposal_verdict_index(p)
    verdict_row = (p["lifecycle"][verdict_index]
                   if verdict_index is not None else None)
    accepted = bool(verdict_row and verdict_row.get("verdict")
                    in ("accepted", "auto-accept"))
    accepted_at = (_recorded_date(verdict_row.get("timestamp"))
                   if accepted and verdict_row else None)
    result = {
        "accepted": {"state": "accepted" if accepted else "unknown",
                     "at": accepted_at},
        "enacted": {"state": "pending" if accepted else "unknown"},
        "verified": {"state": "unknown"},
    }
    if not accepted:
        return result

    enactment = None
    enactment_at = None
    enactment_index = None
    is_skill_target = (p["first"].get("target_type") or "").strip() == "skill"
    required_contract = _target_skill_contract(p)
    # Evidence may be appended only after the governing acceptance.  Do not
    # allow a pre-accept claim to be retroactively promoted by a later verdict.
    for index in range(len(p["lifecycle"]) - 1, verdict_index, -1):
        row = p["lifecycle"][index]
        candidate = row.get("enactment")
        if not isinstance(candidate, dict):
            continue
        commit = candidate.get("commit")
        paths = _valid_relative_paths(candidate.get("paths"))
        if not isinstance(commit, str) or not _FULL_GIT_SHA.fullmatch(commit) or not paths:
            continue
        changed = _commit_changed_paths(repo_root, commit)
        if (changed is None or not set(paths).issubset(changed)
                or (is_skill_target
                    and (required_contract is None
                         or required_contract not in paths
                         or required_contract not in changed))):
            continue
        enactment = {"commit": commit, "paths": paths}
        enactment_at = _recorded_date(row.get("timestamp"))
        enactment_index = index
        break
    if enactment is None:
        return result

    result["enacted"] = {"state": "enacted", "at": enactment_at,
                          "evidence": enactment}
    result["verified"] = {"state": "pending"}
    for row in reversed(p["lifecycle"][enactment_index + 1:]):
        candidate = row.get("verification")
        if not isinstance(candidate, dict):
            continue
        if (candidate.get("commit") != enactment["commit"]
                or not isinstance(candidate.get("command"), str)
                or not candidate["command"].strip()
                or candidate.get("result") != "pass"
                or not isinstance(candidate.get("output_sha256"), str)
                or not _OUTPUT_SHA256.fullmatch(candidate["output_sha256"])):
            continue
        result["verified"] = {
            "state": "pending",
            "reason": "output bytes and execution not independently verified",
            "reported": {"at": _recorded_date(row.get("timestamp")),
                         "commit": candidate["commit"],
                         "command": candidate["command"].strip(),
                         "result": candidate["result"],
                         "output_sha256": candidate["output_sha256"]},
        }
        break
    return result


def proposal_scope(first: dict, consumer_name: str | None) -> str:
    """Classify a proposal as 'framework' (this agent_system — skills, brain
    tooling, framework rules/disciplines) or 'research' (the consumer
    apparatus — its code, tests, UI, runtime).

    An explicit `scope` field on the proposal wins. Otherwise infer from the
    change site: a proposal whose `target` names the consumer apparatus is
    research-scoped; everything else is framework-scoped.

    The brain UI surfaces and resolves only framework-scoped proposals;
    research-scoped ones belong to the consumer's own process and are filtered
    out of the needs-you inbox and the framework's proposal loop stats."""
    explicit = (first.get("scope") or "").strip().lower()
    if explicit in ("framework", "research"):
        return explicit
    target = (first.get("target") or "").strip().lower()
    if consumer_name and consumer_name.lower() in target:
        return "research"
    return "framework"


# ---------------------------------------------------------------------------
# conformance.md per-skill table (parse-failure tolerant)
# ---------------------------------------------------------------------------

_CONF_ROW = re.compile(
    r"^\|\s*([a-z][a-z0-9-]*)\s*\|\s*([ABC?])\s*\|\s*([0-9—-]+)\s*\|\s*([0-9—-]+)"
    r"\s*\|\s*([0-9—-]+)\s*\|\s*([0-9—-]+)\s*\|\s*([^|]+)\|?\s*$",
    re.MULTILINE,
)


def parse_conformance() -> dict[str, dict]:
    """Per-skill rows of the '## Per-skill conformance' table. Returns {} on
    any failure — callers fall back to feedback.jsonl classes only."""
    out: dict[str, dict] = {}
    try:
        text = CONFORMANCE.read_text()
    except OSError:
        return out

    def _n(cell: str) -> int:
        cell = cell.strip()
        return int(cell) if cell.isdigit() else 0

    try:
        for m in _CONF_ROW.finditer(text):
            name, _layer, conf, fric, gap, div, status = m.groups()
            out[name] = {
                "confirmed": _n(conf), "friction": _n(fric),
                "gap": _n(gap), "diverged": _n(div),
                "status": " ".join(status.split()),
            }
    except Exception:  # noqa: BLE001 — tolerance is the contract here
        return {}
    return out


_BORN_CACHE: dict[tuple[Path, str], str | None] = {}
_BORN_WARMED_REPOS: set[Path] = set()


def _warm_skill_born_dates(repo: Path) -> None:
    repo_key = repo.resolve()
    if repo_key in _BORN_WARMED_REPOS:
        return
    _BORN_WARMED_REPOS.add(repo_key)
    try:
        res = subprocess.run(
            ["git", "log", "--diff-filter=A", "--name-only", "--format=__BORN__%cs",
             "--", ".agents/skills"],
            cwd=repo_key, capture_output=True, text=True, timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return
    if res.returncode != 0:
        return
    cur_date: str | None = None
    for raw in res.stdout.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("__BORN__"):
            cur_date = line[8:].strip() or None
        elif cur_date and line.startswith(".agents/skills/") and line.endswith("/SKILL.md"):
            parts = line.split("/")
            if len(parts) == 4 and parts[2]:
                # git log outputs newest-to-oldest; overwriting leaves the earliest add date
                _BORN_CACHE[(repo_key, parts[2])] = cur_date


def skill_born_date(name: str) -> str | None:
    """First-commit date of the skill's SKILL.md (git --diff-filter=A,
    --follow; last line = the original add). None when git is unavailable."""
    repo_key = REPO.resolve()
    _warm_skill_born_dates(repo_key)
    key = (repo_key, name)
    if key in _BORN_CACHE:
        return _BORN_CACHE[key]
    born: str | None = None
    try:
        res = subprocess.run(
            ["git", "log", "--diff-filter=A", "--format=%cs", "--follow",
             "--", f".agents/skills/{name}/SKILL.md"],
            cwd=repo_key, capture_output=True, text=True, timeout=20,
        )
        lines = [l for l in res.stdout.strip().splitlines() if l.strip()]
        if res.returncode == 0 and lines:
            born = lines[-1].strip()
    except (OSError, subprocess.SubprocessError):
        born = None
    _BORN_CACHE[key] = born
    return born


# ---------------------------------------------------------------------------
# Attribution ladder (matrix + agents + skill usage all derive from this)
# ---------------------------------------------------------------------------

def _review_or_propose(task: str) -> str:
    return "review-proposal" if "review" in task else "propose"


def primary_skill_used(value) -> str:
    """Return one deterministic primary skill from a run-log value.

    The original schema used a string. Newer harnesses may record an ordered
    list when a step applies more than one skill. The v2 attribution matrix is
    intentionally one-skill-per-row, so preserve its counting contract by
    choosing the first non-empty string while tolerating malformed values.
    """
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        for item in value:
            if isinstance(item, str) and item.strip():
                return item.strip()
    return ""


def ladder_attribution(obj: dict) -> tuple[str | None, str | None]:
    """(skill, method) for one run-log row — rungs 1-3 of the ladder.
    method ∈ {skill_used, status, task}; (None, None) when no rung matches."""
    sk = primary_skill_used(obj.get("skill_used"))
    if sk:
        return sk, "skill_used"
    st = (obj.get("status") or "").strip()
    if st in STATUS_TO_SKILL:
        return STATUS_TO_SKILL[st], "status"
    task = (obj.get("task_id") or "").strip()
    if task:
        if task.startswith("gate."):
            return "gate-check", "task"
        if "harvest" in task:
            return "harvest", "task"
        if "validate" in task:
            return "validate", "task"
        if task.startswith("sp_") or "spawn" in task:
            return "spawn-contract", "task"
        if "proposal" in task:
            return _review_or_propose(task), "task"
    return None, None


def build_run_attributions(
    week1_rows: list[tuple[int, dict]],
    fw_rows: list[tuple[int, dict]],
) -> list[dict]:
    """One record per run-log row: {agent, explicit_agent, skill, method,
    date, ts, file, line, status, task}. skill/method None when no rung hit."""
    out: list[dict] = []
    for default, fname, rows in (
        ("nara", "week1.run.jsonl", week1_rows),
        ("claude-code-main", "framework.run.jsonl", fw_rows),
    ):
        for ln, o in rows:
            agent, explicit_agent = canon_runlog_agent(o.get("agent"), default)
            skill, method = ladder_attribution(o)
            ts = o.get("timestamp") or ""
            out.append({
                "agent": agent, "explicit_agent": explicit_agent,
                "skill": skill, "method": method,
                "date": _date_of(ts), "ts": ts, "file": fname, "line": ln,
                "status": o.get("status"), "task": o.get("task_id") or "",
                "fallback_taken": bool(o.get("fallback_taken")),
            })
    return out


# ---------------------------------------------------------------------------
# Contracts (both spawn ledgers, collapsed per spawn_id)
# ---------------------------------------------------------------------------

def _contract_agent(spawn_id: str, surface: str) -> str:
    # SP-wf* children are the named workflow limbs (their run-log rows carry
    # workflow:* agents); other children are anonymous one-shot subagents of
    # the dev session that spawned them.
    if spawn_id.startswith("SP-wf"):
        return "workflow"
    return "claude-code-main" if surface == "framework" else "nara"


def normalize_done_check(status: str, raw: object) -> str:
    if status == "spawned":
        return "pending"
    # Structured consumer receipts remain in done_check_raw; they do not
    # establish one of this view's scalar verification verdicts.
    if not isinstance(raw, str):
        return "unverified"
    text = raw.strip()
    if text in ("pass", "fail", "inconclusive"):
        return text
    if text:
        return "freeform"
    return "unverified"


_CONTRACT_FAILURE_STATUSES = frozenset({
    "aborted", "escalated", "budget_exceeded",
})


def contract_evaluation_state(status: object, done_check: str) -> str:
    """Conservatively reconcile terminal state with a reported check.

    ``done_check`` remains the backwards-compatible normalized report.  This
    separate state prevents a reported pass from overruling a terminal failure
    or an unknown status.  It is presentation evidence only: the projector does
    not authenticate the evaluator or re-run the child's done condition.
    """
    if not isinstance(status, str):
        return "unknown"
    if status in ("spawned", "running"):
        return "pending"
    if status == "completed":
        if done_check == "pass":
            return "pass"
        if done_check in ("fail", "inconclusive"):
            return done_check
        return "unknown"
    if status in _CONTRACT_FAILURE_STATUSES:
        return "contradiction" if done_check == "pass" else "fail"
    return "unknown"


def build_contracts(consumer: Path | None, today: str) -> list[dict]:
    ledgers: list[tuple[str, list[dict]]] = [
        ("framework", load_jsonl(SPAWN_LEDGER)),
    ]
    if consumer is not None:
        ap_ledger = consumer / "run_state" / "spawn.jsonl"
        ledgers.append(("apparatus", load_jsonl(ap_ledger)))

    # load_jsonl preserves physical source-line order. Reported timestamps are
    # retained below as source metadata, but they cannot establish lineage:
    # clocks may be reversed or malformed. A surface is part of the source
    # identity so the same reported spawn_id in two ledgers is never combined.
    first: dict[tuple[str, object], dict] = {}
    latest: dict[tuple[str, object], dict] = {}
    for surface, rows in ledgers:
        for r in rows:
            sid = r.get("spawn_id")
            if not sid:
                continue
            source_id = (surface, sid)
            first.setdefault(source_id, r)
            latest[source_id] = r

    out: list[dict] = []
    for (surface, sid), first_row in first.items():
        latest_row = latest[(surface, sid)]
        raw_contract = first_row.get("contract")
        contract = raw_contract if isinstance(raw_contract, dict) else {}
        raw_result = latest_row.get("result")
        result = raw_result if isinstance(raw_result, dict) else {}
        status = latest_row.get("status")
        raw_check = result.get("done_condition_check")
        done_check = normalize_done_check(status, raw_check)
        started_at = first_row.get("timestamp")
        status_at = latest_row.get("timestamp")
        # Only a usable calendar date may anchor the summary window. Keep the
        # original source metadata above even when its derived date is unknown.
        parsed_date = _parse_date(started_at) if isinstance(started_at, str) else None
        date = parsed_date.isoformat() if parsed_date is not None else ""
        out.append({
            "spawn_id": sid,
            "surface": surface,
            "date": date,
            "started_at": started_at,
            "status_at": status_at,
            "status": status,
            "agent": _contract_agent(sid, surface),
            "task": first_row.get("child_task_id")
                    or _trim(contract.get("task_statement"), 80),
            "done_check": done_check,
            "done_check_raw": raw_check,
            "evaluation_state": contract_evaluation_state(status, done_check),
            # These values are unmodified source reports.  They are useful
            # evaluator/context provenance, but none authenticates an actor or
            # proves that the reported command/output existed.
            "verified_by": result.get("verified_by"),
            "verified_at": result.get("verified_at"),
            "child_summary": result.get("child_summary"),
            "parent_observations": result.get("parent_observations"),
            "state_basis": contract.get("state_basis"),
            "skill_subset": list(contract.get("skill_subset") or []),
            "authority_cap": _trim(contract.get("authority_cap"), 200) or None,
            "budget": contract.get("budget") or {},
            # The spawn result schema has no actual resource-use receipt.  Do
            # not turn planned budget values or timestamp differences into one.
            "actual_usage": None,
            "age_days": _days_between(date, today),
        })
    out.sort(key=lambda c: (c["date"], c["spawn_id"]), reverse=True)
    return out


# ---------------------------------------------------------------------------
# Agents + matrix
# ---------------------------------------------------------------------------

def build_agents_and_matrix(
    run_attr: list[dict],
    feedback_rows: list[dict],
    contracts: list[dict],
    actor_actions: list[tuple[str, dict]],  # (ts, projected actor)
    skill_names: set[str],
    win_start: str,
    win_end: str,
) -> tuple[list[dict], dict, list[dict]]:
    """Returns (agents, matrix, all_attributions). all_attributions = run-log
    rung hits + harvest rows (→ nara) + contract skill subsets — the matrix's
    raw material; skills[].usage sums the same records per skill."""
    attributions: list[dict] = []
    for a in run_attr:
        if a["skill"] and a["skill"] in skill_names:
            attributions.append({
                "agent": a["agent"], "skill": a["skill"],
                "method": a["method"], "date": a["date"],
                "explicit": a["method"] == "skill_used",
            })
    # rung 4 — every harvest finding evidences nara exercising that skill
    for f in feedback_rows:
        sk = (f.get("skill") or "").strip()
        if sk in skill_names:
            attributions.append({
                "agent": "nara", "skill": sk, "method": "harvest",
                "date": f.get("date") or "", "explicit": False,
            })
    # rung 5 — a spawn contract's skill_subset is referenced-authority for the
    # child agent (weak evidence: authorization, not observed use)
    for c in contracts:
        for sk in c["skill_subset"]:
            if sk in skill_names:
                attributions.append({
                    "agent": c["agent"], "skill": sk, "method": "contract",
                    "date": c["date"], "explicit": False,
                })

    # --- agents -----------------------------------------------------------
    seen: dict[str, dict] = {}

    def _touch(agent: str, ts: str, explicit: bool, actor: dict | None = None):
        rec = seen.setdefault(agent, {
            "first": ts or "9999", "last": ts or "",
            "explicit": 0, "default": 0, "by_day": Counter(),
            "actor": actor or project_actor({"agent_id": agent}),
        })
        # A structured assertion is more specific than a legacy scalar and is
        # safe to retain as presentation provenance (not authentication proof).
        if actor is not None and actor.get("source") == "structured_ui_assertion":
            rec["actor"] = actor
        if ts:
            rec["first"] = min(rec["first"], ts)
            rec["last"] = max(rec["last"], ts)
        rec["explicit" if explicit else "default"] += 1
        d = _date_of(ts)
        if win_start <= d <= win_end:
            rec["by_day"][d] += 1

    for a in run_attr:
        _touch(a["agent"], a["ts"], a["explicit_agent"])
    for ts, actor in actor_actions:
        _touch(actor["id"], ts, True, actor)

    # Historical skill attributions need endpoints, without inventing run presence.
    for at in attributions:
        seen.setdefault(at["agent"], {
            "first": "9999", "last": "", "explicit": 0, "default": 0,
            "by_day": Counter(), "actor": project_actor({"agent_id": at["agent"]}),
        })

    agents: list[dict] = []
    for aid, rec in seen.items():
        if rec["explicit"] and rec["default"]:
            evidence = "mixed"
        elif rec["explicit"]:
            evidence = "explicit"
        else:
            evidence = "inferred"
        agents.append({
            "id": aid,
            "kind": rec["actor"]["kind"],
            "hue": rec["actor"]["hue"],
            "actor_type": rec["actor"]["type"],
            "authentication": rec["actor"]["authentication"],
            "cryptographically_authenticated": rec["actor"]["cryptographically_authenticated"],
            "actor_source": rec["actor"]["source"],
            "first_seen": _date_of(rec["first"]) if rec["first"] != "9999" else None,
            "last_seen": _date_of(rec["last"]) or None,
            "runs_by_day": {d: rec["by_day"][d] for d in sorted(rec["by_day"])},
            "evidence": evidence,
        })
    agents.sort(key=lambda a: (-(sum(a["runs_by_day"].values())), a["id"]))

    # --- matrix -----------------------------------------------------------
    cells: dict[tuple[str, str], dict] = {}
    for at in attributions:
        key = (at["agent"], at["skill"])
        cell = cells.setdefault(key, {
            "agent": at["agent"], "skill": at["skill"],
            "explicit": 0, "inferred": 0,
            "methods": {"skill_used": 0, "status": 0, "task": 0,
                        "harvest": 0, "contract": 0},
            "by_day": defaultdict(lambda: {"e": 0, "i": 0}),
            "last": "",
        })
        cell["explicit" if at["explicit"] else "inferred"] += 1
        cell["methods"][at["method"]] += 1
        cell["last"] = max(cell["last"], at["date"])
        if win_start <= at["date"] <= win_end:
            cell["by_day"][at["date"]]["e" if at["explicit"] else "i"] += 1

    cell_list = []
    for (_, _), c in sorted(cells.items()):
        c["by_day"] = {d: c["by_day"][d] for d in sorted(c["by_day"])}
        c["last"] = c["last"] or None
        cell_list.append(c)
    matrix = {
        "cells": cell_list,
        "method_note": (
            "one attribution per run-log row, strict ladder: explicit "
            "skill_used > status-semantics > task_id pattern; plus harvest "
            "findings (→ nara) and spawn-contract skill subsets — those two "
            "and the lower rungs are INFERRED. e=explicit, i=inferred; "
            "by_day buckets cover the trailing window only. Registry entries "
            "may be inferred references with no recorded runs or seen dates."
        ),
    }
    return agents, matrix, attributions


# ---------------------------------------------------------------------------
# Skills + governance
# ---------------------------------------------------------------------------

def build_skills(
    skills_meta: list[dict],
    feedback_rows: list[dict],
    conformance: dict[str, dict],
    proposals: dict[str, dict],
    rules: list[dict],
    attributions: list[dict],
    win_start: str,
    win_end: str,
) -> tuple[list[dict], list[dict]]:
    """Returns (skills, firewall_violations)."""
    drift_evidence: dict[str, Counter] = defaultdict(Counter)
    drift_latest: dict[str, str] = {}
    confirmed: Counter = Counter()
    for f in feedback_rows:
        sk, cls = (f.get("skill") or "").strip(), f.get("class") or ""
        if not sk:
            continue
        if cls in ("friction", "gap", "diverged"):
            drift_evidence[sk][cls] += 1
            drift_latest[sk] = max(drift_latest.get(sk, ""), f.get("date") or "")
        elif cls == "confirmed":
            confirmed[sk] += 1

    # A proposal decision is distinct from its eventual patch and verification.
    # Retain every accepted skill proposal as pending lifecycle information, but
    # mark a skill healed only after its exact patch and verification evidence.
    # "New skill" proposals are births, not healings.
    new_skill_re = re.compile(r"\bnew\b.{0,40}\bskill\b", re.IGNORECASE)
    healing_by: dict[str, dict] = {}
    born_via: dict[str, str] = {}
    for pid, p in sorted(proposals.items()):
        if final_verdict(p) not in ("accepted", "auto-accept"):
            continue
        first = p["first"]
        if (first.get("target_type") or "").strip() != "skill":
            continue
        target = (first.get("target") or "").strip()
        if new_skill_re.search(first.get("title") or ""):
            born_via[target] = pid
            continue
        lifecycle = proposal_healing_state(p)
        record = {"proposal_id": pid, "accepted_at": lifecycle["accepted"]["at"],
                  "rule_id": None, **lifecycle}
        # Prefer the most advanced evidence state, then the newest decision.
        rank = {"verified": 2, "enacted": 1, "pending": 0, "unknown": -1}
        previous = healing_by.get(target)
        if (previous is None
                or (rank[record["verified"]["state"]], rank[record["enacted"]["state"]],
                    record["accepted_at"] or "", pid)
                > (rank[previous["verified"]["state"]], rank[previous["enacted"]["state"]],
                   previous["accepted_at"] or "", previous["proposal_id"])):
            healing_by[target] = record

    usage: dict[str, dict] = defaultdict(lambda: {"explicit": 0, "inferred": 0,
                                                  "last_used": "",
                                                  "non_contract": 0})
    for at in attributions:
        u = usage[at["skill"]]
        u["explicit" if at["explicit"] else "inferred"] += 1
        u["last_used"] = max(u["last_used"], at["date"])
        if at["method"] != "contract":
            u["non_contract"] += 1

    out: list[dict] = []
    violations: list[dict] = []
    for s in skills_meta:
        name = s["name"]
        layer = s.get("layer", "?")
        rt = str(s.get("runtime_safe", "false")).lower() == "true"
        if rt and layer != "A":
            violations.append({"skill": name,
                               "why": f"runtime-safe but Layer {layer} (expected A)"})
        if layer == "A" and not rt:
            violations.append({"skill": name, "why": "Layer A but not runtime-safe"})
        fw_violation = any(v["skill"] == name for v in violations)

        conf_row = conformance.get(name)
        if conf_row is not None:
            # conformance.md per-skill row is primary; a parse failure (or a
            # skill missing from the table) falls back to feedback.jsonl
            # classes only.
            classes = {k: conf_row[k] for k in ("friction", "gap", "diverged")
                       if conf_row[k]}
        else:
            classes = dict(drift_evidence.get(name) or {})
        status_text = (conf_row or {}).get("status", "")
        misused = "🔴" in status_text
        drift_active = misused or classes.get("diverged", 0) > 0
        open_note = status_text if re.search(
            r"\bopen\b|\bbacklog\b|not used as designed", status_text) else None
        drift = None
        if classes or misused:
            drift = {"active": drift_active, "classes": classes,
                     "latest": drift_latest.get(name) or None,
                     "open_note": open_note}

        healing = healing_by.get(name)
        healed = None
        if healing and healing["verified"]["state"] == "verified":
            verified_at = healing["verified"].get("at")
            healed = {
                "proposal_id": healing["proposal_id"],
                "accepted_at": healing["accepted_at"],
                "enacted_at": healing["enacted"].get("at"),
                "verified_at": verified_at,
                "commit": healing["enacted"]["evidence"]["commit"],
                "rule_id": None,
                "in_window": bool(verified_at) and win_start <= verified_at <= win_end,
            }

        born = skill_born_date(name)
        new = None
        if born:
            new = {"born": born, "via": born_via.get(name, "git"),
                   "in_window": win_start <= born <= win_end}

        u = usage.get(name) or {"explicit": 0, "inferred": 0,
                                "last_used": "", "non_contract": 0}
        # 'ok' needs positive evidence beyond contract-subset authorization
        # (a skill_subset listing is permission, not observed use).
        tested = (confirmed.get(name, 0) > 0 or u["explicit"] > 0
                  or u["non_contract"] > 0)

        if fw_violation:
            state = "firewall_violation"
        elif drift_active:
            state = "drift"
        elif healed and healed["in_window"]:
            state = "healed"
        elif new and new["in_window"]:
            state = "new"
        elif name in BY_DESIGN:
            state = "by_design"
        elif not tested:
            state = "untested"
        else:
            state = "ok"

        out.append({
            "name": name,
            "layer": layer,
            "pack": s.get("pack", "?"),
            "runtime_safe": rt,
            "purpose": _trim(s.get("description", ""), 200),
            "governance": {
                "state": state,
                "conformance": conf_row,
                "drift": drift,
                "healing": healing,
                "healed": healed,
                "new": new,
                "referenced_only_by_design": name in BY_DESIGN,
                "firewall_violation": fw_violation,
            },
            "usage": {"explicit": u["explicit"], "inferred": u["inferred"],
                      "last_used": u["last_used"] or None},
        })
    out.sort(key=lambda it: (it["layer"], it["name"]))
    return out, violations


def inspect_pi_firewall(pi_skills_dir: Path | None = None) -> dict:
    """Inspect ~/.pi/agent/skills for non-runtime-safe skills.

    Returns {checked, status, dir, skill_count, violations}. Reports
    status='unmeasured' if the directory is absent or unreadable.
    """
    target_dir = PI_SKILLS_DIR if pi_skills_dir is None else pi_skills_dir
    if not target_dir.is_dir():
        return {
            "checked": False,
            "status": "unmeasured",
            "dir": str(target_dir),
            "skill_count": None,
            "violations": [],
        }
    try:
        entries = sorted(target_dir.iterdir(), key=lambda p: p.name)
    except OSError:
        return {
            "checked": False,
            "status": "unmeasured",
            "dir": str(target_dir),
            "skill_count": None,
            "violations": [],
        }
    pi_violations: list[dict] = []
    skill_count = 0
    for entry in entries:
        if entry.name.startswith("."):
            continue
        if not (entry.is_symlink() or entry.is_dir()):
            continue
        try:
            resolved = entry.resolve()
        except OSError:
            continue
        skill_md = resolved / "SKILL.md"
        if not skill_md.is_file():
            continue
        skill_count += 1
        try:
            text = skill_md.read_text(encoding="utf-8")
        except OSError:
            pi_violations.append({
                "skill": entry.name,
                "why": f"unreadable SKILL.md in {target_dir}",
            })
            continue
        m = _PI_FM_RE.match(text)
        fm: dict[str, str] = {}
        if m:
            for line in m.group(1).splitlines():
                if ":" in line and not line.startswith(" "):
                    k, _, v = line.partition(":")
                    fm[k.strip()] = v.strip()
        if fm.get("runtime-safe") != "true":
            pi_violations.append({
                "skill": entry.name,
                "why": f"linked in {target_dir} with runtime-safe={fm.get('runtime-safe', 'missing')!r}",
            })
    return {
        "checked": True,
        "status": "breached" if pi_violations else "intact",
        "dir": str(target_dir),
        "skill_count": skill_count,
        "violations": pi_violations,
    }


# ---------------------------------------------------------------------------
# Inbox
# ---------------------------------------------------------------------------

def pending_gates(consumer: Path | None) -> list[dict]:
    """loop_memory pending rows minus iteration_ids present in loop_feedback."""
    if consumer is None:
        return []
    fb_ids = {r.get("iteration_id")
              for r in load_jsonl(consumer / "memory" / "loop_feedback.jsonl")}
    out = []
    for row in load_jsonl(consumer / "memory" / "loop_memory.jsonl"):
        iid = row.get("iteration_id")
        if row.get("gate_status") == "pending" and iid and iid not in fb_ids:
            out.append(row)
    return out


def build_inbox(
    consumer: Path | None,
    gates: list[dict],
    proposals: dict[str, dict],
    skills: list[dict],
    contracts: list[dict],
    now: datetime,
    today: str,
) -> list[dict]:
    items: list[dict] = []

    def _item(kind, id_, severity, reversible, since, title, detail,
              action_cmd, source, surface, skill=None, url=None):
        items.append({
            "id": id_, "kind": kind, "severity": severity,
            "reversible": reversible,
            "age_days": _days_between(since, today) if since else None,
            "since": since or None,
            "title": _trim(title, 100), "detail": _trim(detail, 240),
            "action_cmd": action_cmd, "source": source, "surface": surface,
            # Only framework items are signed off from the brain UI; apparatus
            # (research) items are shown view-only and resolved in their own UI.
            "actionable": surface == "framework",
            "link": {"skill": skill, "url": url},
        })

    cname = consumer.name if consumer is not None else "consumer"
    for g in gates:  # gate_verdict — append-only feedback row = an attestation
        iid = g.get("iteration_id", "")
        topic = ((g.get("seed") or {}).get("topic") or "").strip()
        _item("gate_verdict", iid, "med", False, g.get("ended_at") or None,
              f"{iid} awaiting gate verdict — {topic or 'untitled topic'}",
              f"iteration {iid} finished and awaits a human gate verdict "
              "(Step-8; no loop_feedback row yet)",
              GATE_CLI.format(iteration_id=iid),
              f"{cname}/memory/loop_memory.jsonl", "apparatus",
              skill="gate-check")

    for pid, p in sorted(proposals.items()):
        state = lifecycle_state(p)
        if state not in ("open", "human-review", "draft"):
            continue
        first = p["first"]
        # research-scoped proposals belong to the consumer apparatus, not this
        # framework — they are neither shown nor resolvable from the brain UI.
        if proposal_scope(first, cname) == "research":
            continue
        target = (first.get("target") or "").strip()
        is_skill = (first.get("target_type") or "").strip() == "skill"
        if state == "draft":
            # bubbled drift candidate — its own lane, distinct from review. NOT a
            # copy-command and NOT a Review→ link (it isn't in review yet); a human
            # (or the graduated auto-path) promotes it to 'open' first.
            refs = [ref for ref in (first.get("references") or []) if isinstance(ref, str)]
            candidate = {
                "blast_radius": blast_radius(first),
                "evidence_reference": refs[0] if refs else None,
                "references": refs,
                "hold_reason": (
                    "automatic graduation is closed; no attributable automated "
                    "verdict writer is authorized"
                ),
                "authorized_next_route": (
                    "attributable steward review only — Derrick or Oracle may triage, "
                    "then route a deliberate promotion/review through the governed "
                    "proposal path"
                ),
            }
            _item("candidate_review", pid, "low", True,
                  first.get("timestamp") or None,
                  f"{pid} — {first.get('title', '')} (candidate)",
                  f"bubbled candidate ({first.get('agent_id', 'draft:auto')}); "
                  f"blast radius {candidate['blast_radius']}; automatic graduation is closed",
                  None,
                  "memory/brain/proposals.jsonl", "framework",
                  skill=target if is_skill else None,
                  url="memory/brain/proposals.jsonl")
            items[-1]["candidate"] = candidate
            continue
        _item("proposal_review", pid, "med", True,
              first.get("timestamp") or None,
              f"{pid} — {first.get('title', '')} ({state})",
              f"latest verdict '{state}'; route via the review-proposal skill "
              f"(target {first.get('target_type', '?')}:{target})",
              f"review memory/brain/proposals.jsonl {pid}  "
              "# run the review-proposal skill",
              "memory/brain/proposals.jsonl", "framework",
              skill=target if is_skill else None,
              url="memory/brain/proposals.jsonl")

    if consumer is not None:  # bubble_unacked + finding_review (absent → none)
        mem = consumer / "memory"
        acked = {a.get("bubble_run_id")
                 for a in load_jsonl(mem / "coordinator_acks.jsonl")}
        for b in load_jsonl(mem / "coordinator_bubbles.jsonl"):
            rid = b.get("run_id") or b.get("timestamp") or "bubble"
            if b.get("run_id") and b["run_id"] in acked:
                continue
            _item("bubble_unacked", str(rid), "med", True,
                  b.get("timestamp") or None,
                  b.get("note") or "(bubble with no note)",
                  "the loop raised this to the human; no acknowledgement recorded",
                  "ack channel pending main-session blessing (plan A5)",
                  f"{cname}/memory/coordinator_bubbles.jsonl", "apparatus")
        overrides = {r.get("finding_id"): r.get("status")
                     for r in load_jsonl(mem / "surfaced_findings.status.jsonl")
                     if r.get("finding_id")}
        for fnd in load_jsonl(mem / "surfaced_findings.jsonl"):
            fid = fnd.get("finding_id")
            if not fid:
                continue
            status = overrides.get(fid, fnd.get("status"))
            if status not in ("surfaced", "in_review"):
                continue
            _item("finding_review", fid, "med", True,
                  fnd.get("promoted_at") or None,
                  fnd.get("title") or fid,
                  f"promoted finding awaits human interrogation (status: {status})",
                  ".venv-chroma/bin/python -m orchestrator.finding_session"
                  f"  # then: start {fid}",
                  f"{cname}/memory/surfaced_findings.jsonl", "apparatus")

        active = consumer / "run_state" / "active_run.json"
        if active.exists():  # stale_run — mtime-based per the v2 contract
            try:
                age_min = (now.timestamp() - active.stat().st_mtime) / 60.0
            except OSError:
                age_min = 0.0
            if age_min > STALE_RUN_AFTER_MIN:
                since = datetime.fromtimestamp(
                    active.stat().st_mtime, tz=timezone.utc
                ).isoformat(timespec="seconds").replace("+00:00", "Z")
                _item("stale_run", "active_run", "high", False, since,
                      "active_run.json stale — confirm no live process, then remove",
                      f"run_state/active_run.json mtime is {int(age_min)} min old "
                      "(>30 min) — possible lock-leak",
                      "inspect run_state/active_run.json; if no apparatus "
                      "process is live, remove the file (lock-leak cleanup)",
                      f"{cname}/run_state/active_run.json", "apparatus")

    for sk in skills:  # drift — one per skill in governance.state == drift
        if sk["governance"]["state"] != "drift":
            continue
        drift = sk["governance"]["drift"] or {}
        classes = drift.get("classes") or {}
        summary = " · ".join(f"{k}×{v}" for k, v in sorted(classes.items())) or "misuse"
        _item("drift", f"drift-{sk['name']}", "low", True,
              drift.get("latest"),
              f"{sk['name']} drift — {summary}",
              drift.get("open_note") or "conformance evidence diverges from the skill",
              "see memory/conformance.md",
              "memory/conformance.md", "framework",
              skill=sk["name"], url="memory/conformance.md")

    for c in contracts:  # contract_unverified — fail or completed-unchecked
        if c["done_check"] not in ("fail", "unverified"):
            continue
        sev = "high" if c["done_check"] == "fail" else "med"
        ledger = ("run_state/spawn.jsonl" if c["surface"] == "framework"
                  else f"{cname}/run_state/spawn.jsonl")
        _item("contract_unverified", c["spawn_id"], sev, True, c["date"],
              f"{c['spawn_id']} done-check {c['done_check']} — {c['task']}",
              f"spawn completed with done_condition_check={c['done_check']!r}; "
              "verify the done condition against the child's output",
              f"inspect {ledger} spawn_id={c['spawn_id']}",
              ledger, c["surface"], skill="spawn-contract", url=ledger)

    rank = {"high": 0, "med": 1, "low": 2}
    items.sort(key=lambda i: (rank[i["severity"]], i["since"] or "", i["id"]))
    return items


def build_attention(items: list[dict]) -> dict:
    """Partition the old flat inbox without changing its total or authority.

    The framework view can route only framework actions.  Apparatus items remain
    an acknowledgement/history view because their governing write path belongs
    to a_bgt_rsi.  Draft candidates are retained as transparent backlog, not
    silently upgraded into a review or automatic-enactment lane.
    """
    framework_actions = []
    external_acknowledgements = []
    backlog_history = []
    for item in items:
        if item.get("kind") == "candidate_review":
            backlog_history.append(item)
        elif item.get("surface") == "framework":
            framework_actions.append(item)
        else:
            # Copy before clearing an action string that may be useful in the
            # legacy inbox projection.  This category is explicitly view-only.
            external = dict(item)
            external["actionable"] = False
            external["action_cmd"] = None
            external["authorized_route"] = (
                "external a_bgt_rsi acknowledgement/history — resolve only through "
                "the apparatus's governed human path"
            )
            external_acknowledgements.append(external)
    # The full external list remains in the projection for audit/detail views.
    # The dashboard receives a compact deterministic index so 100+ old apparatus
    # acknowledgements do not masquerade as a current framework action wall.
    grouped: dict[str, list[dict]] = defaultdict(list)
    for item in external_acknowledgements:
        grouped[item.get("kind") or "unknown"].append(item)
    external_groups = []
    for kind in sorted(grouped):
        representative = grouped[kind][0]
        external_groups.append({
            "kind": kind,
            "count": len(grouped[kind]),
            "representative": {
                "id": representative.get("id"),
                "title": representative.get("title"),
                "age_days": representative.get("age_days"),
                "since": representative.get("since"),
                "source": representative.get("source"),
            },
        })
    return {
        "framework_actions": framework_actions,
        "external_acknowledgements": external_acknowledgements,
        "external_groups": external_groups,
        "backlog_history": backlog_history,
        "totals": {
            "all": len(items), "framework_actions": len(framework_actions),
            "external_acknowledgements": len(external_acknowledgements),
            "backlog_history": len(backlog_history),
        },
        "authority_note": (
            "External a_bgt_rsi gates and acknowledgements remain view-only here; "
            "this dashboard has no authority to resolve them."
        ),
    }


# ---------------------------------------------------------------------------
# Loop, timeline, incidents
# ---------------------------------------------------------------------------

def build_loop(proposals: dict[str, dict], rules: list[dict],
               feedback_rows: list[dict], skills: list[dict],
               today: str, consumer_name: str | None = None) -> dict:
    # The framework's proposal loop tracks only framework-scoped proposals;
    # research-scoped ones belong to the consumer apparatus (see proposal_scope).
    proposals = {pid: p for pid, p in proposals.items()
                 if proposal_scope(p["first"], consumer_name) == "framework"}
    newest_harvest = max((f.get("date", "") for f in feedback_rows), default="")
    newest_proposal = max((p["first"].get("timestamp", "")[:10]
                           for p in proposals.values()), default="")
    dormant = _days_between(newest_harvest, today) if newest_harvest else None
    prop_age = _days_between(newest_proposal, today) if newest_proposal else None
    if dormant is None or dormant > WINDOW_MAX_DAYS:
        state = ("half-dormant"
                 if prop_age is not None and prop_age <= WINDOW_MAX_DAYS
                 else "dormant")
    else:
        state = "active"

    verdicts = Counter(final_verdict(p) for p in proposals.values())
    # lane tally (draft|open|human-review|closed) — keeps drafts OUT of 'open'.
    lane = Counter(lifecycle_state(p) for p in proposals.values())
    newest_draft = max((p["first"].get("timestamp", "")[:10]
                        for p in proposals.values()
                        if lifecycle_state(p) == "draft"), default="")
    skills_created = sum(1 for s in skills
                         if (s["governance"]["new"] or {}).get("via", "git") != "git")
    skills_enacted = sum(
        1 for s in skills
        if (s["governance"].get("healing") or {}).get("enacted", {}).get("state")
        in ("enacted", "verified")
    )
    skills_healed = sum(1 for s in skills if s["governance"]["healed"])
    skills_pending = sum(
        1 for s in skills
        if (s["governance"].get("healing") or {}).get("verified", {}).get("state")
        == "pending"
    )

    chains = []
    for pid, p in proposals.items():
        first = p["first"]
        healing = proposal_healing_state(p)
        verdict_row = _proposal_verdict_row(p)
        verdict_actor = (project_actor(verdict_row) if verdict_row is not None
                         else project_actor({}))
        verdict_index = _proposal_verdict_index(p)
        lifecycle = []
        for index, row in enumerate(p["lifecycle"]):
            # Evidence appended after a verdict does not acquire the verdict
            # actor.  Carry that actor separately so readers can still see who
            # governed the acceptance while remaining honest about who (if
            # anyone) asserted the later enactment/verification evidence.
            actor = project_actor(row)
            lifecycle.append({
                "ts": row.get("timestamp", ""),
                "verdict": row.get("verdict") or "open",
                "actor": actor["id"],
                "actor_detail": actor,
                "governing_verdict_actor": (
                    verdict_actor if verdict_index is not None
                    and index >= verdict_index else None
                ),
            })
        chains.append({
            "proposal_id": pid,
            "title": _trim(first.get("title", ""), 100),
            "target": (first.get("target") or "").strip(),
            "target_type": (first.get("target_type") or "").strip(),
            "origin_harvest": [ref.split(":", 1)[1]
                               for ref in (first.get("references") or [])
                               if isinstance(ref, str)
                               and ref.startswith("feedback.jsonl:")],
            "final_verdict": final_verdict(p),
            "lane": lifecycle_state(p),
            "rule_cited": (verdict_row or {}).get("rule_cited"),
            "filed_date": _date_of(first.get("timestamp")),
            "decided_at": healing["accepted"]["at"],
            "healing": healing,
            "governing_verdict_actor": (verdict_actor
                                         if verdict_index is not None else None),
            "lifecycle": lifecycle,
        })
    chains.sort(key=lambda c: c["filed_date"], reverse=True)

    return {
        "stages": {
            "harvest": {"all": len(feedback_rows),
                        "newest": newest_harvest or None,
                        "dormant_days": dormant},
            "candidates": {"total": lane.get("draft", 0),
                           "newest": newest_draft or None},
            "proposals": {"open": lane.get("open", 0) + lane.get("human-review", 0),
                          "newest": newest_proposal or None},
            "review": {"accepted": verdicts.get("accepted", 0),
                       "rejected": verdicts.get("rejected", 0),
                       "auto_accept": verdicts.get("auto-accept", 0),
                       "auto_reject": verdicts.get("auto-reject", 0),
                       "human_review": verdicts.get("human-review", 0)},
            # Keep the pre-existing observed-rule count for compatibility; the
            # skill counts below require proposal-bound evidence.
            "enacted": {"rules": len(rules),
                        "skills_created": skills_created,
                        "skills_enacted": skills_enacted,
                        "skills_healed": skills_healed},
            "verified": {"skills": skills_healed, "pending": skills_pending},
        },
        "state": state,
        "chains": chains,
    }


def load_narratives_split() -> dict[str, list[dict]]:
    buckets: dict[str, list[dict]] = defaultdict(list)
    for n in load_jsonl(NARRATIVES):
        if n.get("type") == "apparatus_event":
            continue
        buckets[n.get("_type_override") or "reflection"].append(n)
    return buckets


def build_timeline_and_incidents(
    proposals: dict[str, dict],
    fw_dec: list[dict],
    ap_dec: list[dict],
    narr: dict[str, list[dict]],
    feedback_rows: list[dict],
    contracts: list[dict],
    run_attr: list[dict],
    rules: list[dict],
    consumer: Path | None,
    win_start: str,
    win_end: str,
) -> tuple[list[dict], list[dict]]:
    timeline: list[dict] = []
    incidents: list[dict] = []

    def _row(date, ts, kind, id_, title, agent, verdict=None, is_flag=False,
             skill=None):
        timeline.append({"date": date, "ts": ts, "kind": kind, "id": id_,
                         "title": _trim(title, 100), "agent": agent,
                         "verdict": verdict, "is_flag": is_flag, "skill": skill})

    def _incident(id_, kind, date, severity, title, what, chain, source,
                  skill=None, rule=None):
        incidents.append({"id": id_, "kind": kind, "date": date,
                          "severity": severity, "title": _trim(title, 120),
                          "what_happened": _trim(what, 300), "chain": chain,
                          "source": source, "skill": skill, "rule": rule})

    rule_by_extends = {}
    extends_re = re.compile(r"extends\s+(?:the\s+)?\[\[([a-z0-9-]+)\]\]")
    for r in rules:
        m = extends_re.search(r.get("body", ""))
        if m:
            rule_by_extends[r["rule_id"]] = m.group(1)

    # Classify recorded appends, not inferred outcomes. Receipt presence is a
    # reported claim even when malformed or carrying a copied filing status;
    # actual healing/verification checks remain in proposal_healing_state.
    for pid, p in proposals.items():
        title = p["first"].get("title", "") or pid
        target = (p["first"].get("target") or "").strip()
        skill = target if (p["first"].get("target_type") or "") == "skill" else None
        for r in p["lifecycle"]:
            ts = r.get("timestamp", "")
            verdict = r.get("verdict")
            if verdict:
                kind = "proposal_reviewed"
            elif "enactment" in r or "verification" in r:
                kind = "proposal_evidence_reported"
            elif r.get("status") == "open":
                # Includes explicit promotion and re-filing rows, not just the
                # first physical row. Never discard a recorded revision.
                kind = "proposal_filed"
            elif r.get("status") == "draft":
                kind = "proposal_drafted"
            else:
                kind = "proposal_annotation_unknown"
            _row(_date_of(ts), ts, kind,
                 pid, r.get("title") or title, project_actor(r)["id"],
                 verdict=verdict, skill=skill)
        verdict_row = _proposal_verdict_row(p) or {}
        verdict = final_verdict(p)
        if verdict in ("auto-reject", "rejected"):
            label = "auto-rejected" if verdict == "auto-reject" else "rejected"
            _incident(pid, "proposal_rejected", _date_of(verdict_row.get("timestamp")),
                      "med", f"{pid} {label}: {title}",
                      verdict_row.get("verdict_reasoning") or "",
                      {"outcome": "proposed: " + title,
                       "expected": "proposal consistent with active rules",
                       "actual": _trim(verdict_row.get("verdict_reasoning"), 300),
                       "correction_or_rule": verdict_row.get("rule_cited")},
                      "memory/brain/proposals.jsonl",
                      skill=skill, rule=verdict_row.get("rule_cited"))

    # decisions / corrections (framework + apparatus)
    rule_by_src = {(r.get("date"), r["title"].strip().lower()): r["rule_id"]
                   for r in rules}
    for d in fw_dec + ap_dec:
        if not d.get("date"):
            continue
        is_corr = d["type"] == "correction"
        agent = "claude-code-main" if d["side"] == "framework" else "human:decross1"
        _row(d["date"], d["date"] + "T00:00:00Z",
             "correction_written" if is_corr else "decision_logged",
             d["slug"], f"{d['head']} — {d['title']}", agent, is_flag=is_corr)
        if is_corr:
            rid = rule_by_src.get((d.get("date"), d["title"].strip().lower()))
            _incident(d["slug"], "correction", d["date"], "high", d["title"],
                      f"correction enacted into rule {rid}" if rid
                      else "correction logged",
                      {"outcome": "a wrong default was identified and corrected",
                       "expected": None, "actual": _trim(d.get("body"), 300),
                       "correction_or_rule": rid or "logged correction"},
                      "memory/DECISIONS.md" if d["side"] == "framework"
                      else "a_bgt_rsi/DECISIONS.md",
                      skill=rule_by_extends.get(rid), rule=rid)

    # narratives — corrections / anomalies / reflections
    for kind, nkind, sev, flag in (("correction", "correction_written", "high", True),
                                   ("anomaly", "anomaly_noted", "high", True),
                                   ("reflection", "reflection_written", None, False)):
        for n in narr.get(kind, []):
            ts = n.get("timestamp", "")
            nid = n.get("_slug") or slugify(n.get("task_id", "") or "untitled")
            title = n.get("_title") or n.get("task_id", "")
            _row(_date_of(ts), ts, nkind, nid, title,
                 n.get("agent_id") or "unknown", is_flag=flag)
            if flag:
                _incident(nid, kind, _date_of(ts), sev, title,
                          n.get("observed") or "",
                          {"outcome": _trim(n.get("did"), 400),
                           "expected": _trim(n.get("intent"), 400),
                           "actual": _trim(n.get("observed"), 400),
                           "correction_or_rule":
                               _trim(n.get("would_do_differently"), 400) or None},
                          "memory/brain/narratives.jsonl")

    # harvest sessions — one per (harvest_id, date)
    for hid, d in sorted({(f.get("harvest_id"), f.get("date"))
                          for f in feedback_rows if f.get("harvest_id")}):
        _row(d or "", (d or "") + "T00:00:00Z", "harvest_run", hid,
             f"{hid} harvest session", "claude-code-main", skill="harvest")

    # spawns — one per contract
    for c in contracts:
        _row(c["date"], c["date"] + "T00:00:00Z", "spawn_launched",
             c["spawn_id"], f"{c['spawn_id']} — {c['task']}", c["agent"],
             verdict=c["done_check"], skill="spawn-contract")

    # human gate verdicts (consumer loop_feedback)
    if consumer is not None:
        for r in load_jsonl(consumer / "memory" / "loop_feedback.jsonl"):
            ts = r.get("gated_at", "")
            who = f"human:{r.get('gated_by', 'unknown')}"
            _row(_date_of(ts), ts, "gate_verdict",
                 f"gate-{r.get('iteration_id', '')}",
                 f"{r.get('iteration_id', '')} gated {r.get('verdict', '?')} — "
                 f"{r.get('note', '')}", who, verdict=r.get("verdict"),
                 skill="gate-check")

    # run-log discipline flags (windowed with everything else below)
    for a in run_attr:
        flagged = (a["status"] in FLAG_STATUSES) or a["fallback_taken"]
        if not flagged:
            continue
        rid = f"runflag-{Path(a['file']).stem}-L{a['line']}"
        skill = "fallback" if a["fallback_taken"] and a["method"] != "skill_used" \
            else a["skill"]
        label = "fallback taken" if a["fallback_taken"] else a["status"]
        _row(a["date"], a["ts"], "run_flag", rid,
             f"{label}: {a['task'] or '(untitled step)'}", a["agent"],
             verdict=a["status"], is_flag=True, skill=skill)
        if win_start <= a["date"] <= win_end:
            _incident(rid, "run_flag", a["date"],
                      "high" if a["status"] in ("human_gate_blocked",
                                                "gate_armed") else "med",
                      f"{label}: {a['task']}", f"status={a['status']}",
                      {"outcome": a["task"], "expected": None, "actual": a["status"],
                       "correction_or_rule": None},
                      f"{a['file']} L{a['line']}", skill=skill)

    timeline = [t for t in timeline if win_start <= t["date"] <= win_end]
    timeline.sort(key=lambda t: (t["ts"], t["id"]), reverse=True)
    incidents.sort(key=lambda i: (i["date"], i["id"]), reverse=True)
    return timeline, incidents


# ---------------------------------------------------------------------------
# Top-level assembly
# ---------------------------------------------------------------------------

def build_rules(rules: list[dict], proposals: dict[str, dict]) -> list[dict]:
    enforced: Counter = Counter()
    for pid, p in proposals.items():
        verdict_row = _proposal_verdict_row(p) or {}
        if final_verdict(p) in ("auto-reject", "rejected") and verdict_row.get("rule_cited"):
            enforced[verdict_row["rule_cited"]] += 1
    imp_re = re.compile(r"\*\*Imperative:\*\*\s*(.+?)(?:\n-\s\*\*|\Z)", re.DOTALL)
    ext_re = re.compile(r"extends\s+(?:the\s+)?\[\[([a-z0-9-]+)\]\]")
    out = []
    for r in rules:
        m = imp_re.search(r.get("body", ""))
        e = ext_re.search(r.get("body", ""))
        out.append({
            "id": r["rule_id"],
            "title": r["title"],
            "imperative": _trim(" ".join(m.group(1).split()) if m else "", 300),
            "enforced_count": enforced.get(r["rule_id"], 0),
            "extends_skill": e.group(1) if e else None,
            "date": r.get("date") or None,
        })
    return out


def build_days() -> list[dict]:
    out = []
    for p in sorted(VIEW_DIR.glob("????-??-??.md")):
        out.append({"date": p.stem, "file": p.name, "bytes": p.stat().st_size})
    return out


def build_summary(now: datetime | None = None) -> dict:
    # `now` is injectable so verify_brain_view.py can double-build against one
    # clock and deep-compare; the only intended delta is generated_at.
    if now is None:
        now = datetime.now(timezone.utc)
    generated_at = now.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    today = generated_at[:10]
    consumer = resolve_consumer()

    skills_meta = load_skills()
    skill_names = {s["name"] for s in skills_meta}
    rules_raw = load_rules()
    proposals = collapse_proposals(load_proposals(PROPOSALS))
    feedback_rows = [f for f in load_jsonl(FEEDBACK) if f.get("harvest_id")]
    fw_dec = load_decisions(FW_DECISIONS, "framework")
    ap_dec = (load_decisions(consumer / "DECISIONS.md", "apparatus")
              if consumer is not None else [])
    narr = load_narratives_split()
    week1_rows = (load_runlog(consumer / "run_state" / "week1.run.jsonl")
                  if consumer is not None else [])
    fw_rows = load_runlog(FW_RUN)
    run_attr = build_run_attributions(week1_rows, fw_rows)
    contracts = build_contracts(consumer, today)
    gates = pending_gates(consumer)
    loop_feedback = (load_jsonl(consumer / "memory" / "loop_feedback.jsonl")
                     if consumer is not None else [])

    # window anchor = newest observed event date across every source
    candidates = (
        [a["date"] for a in run_attr]
        + [_date_of(p["latest"].get("timestamp")) for p in proposals.values()]
        + [d.get("date", "") for d in fw_dec + ap_dec]
        + [_date_of(n.get("timestamp")) for ns in narr.values() for n in ns]
        + [f.get("date", "") for f in feedback_rows]
        + [c["date"] for c in contracts]
        + [_date_of(r.get("gated_at")) for r in loop_feedback]
    )
    win_end = max((d for d in candidates if d), default=today)
    win_start = (date_cls.fromisoformat(win_end)
                 - timedelta(days=WINDOW_MAX_DAYS - 1)).isoformat()

    # Verdict actions feed presence for every observed decision actor.  New
    # structured assertions get first-class Derrick/Oracle identity; old
    # human:* rows retain their historic scalar behavior.
    actor_actions: list[tuple[str, dict]] = []
    for p in proposals.values():
        for r in p["lifecycle"]:
            if r.get("verdict"):
                actor_actions.append((r.get("timestamp", ""), project_actor(r)))
    for r in loop_feedback:
        actor_actions.append((r.get("gated_at", ""), project_actor({
            "agent_id": f"human:{r.get('gated_by', 'unknown')}"
        })))

    agents, matrix, attributions = build_agents_and_matrix(
        run_attr, feedback_rows, contracts, actor_actions, skill_names,
        win_start, win_end)
    skills, violations = build_skills(
        skills_meta, feedback_rows, parse_conformance(), proposals, rules_raw,
        attributions, win_start, win_end)
    inbox = build_inbox(consumer, gates, proposals, skills, contracts, now, today)
    attention = build_attention(inbox)
    loop = build_loop(proposals, rules_raw, feedback_rows, skills, today,
                      consumer.name if consumer is not None else None)
    timeline, incidents = build_timeline_and_incidents(
        proposals, fw_dec, ap_dec, narr, feedback_rows, contracts, run_attr,
        rules_raw, consumer, win_start, win_end)
    rules = build_rules(rules_raw, proposals)

    # status strip ---------------------------------------------------------
    sev = Counter(i["severity"] for i in inbox)
    drift_skills = [s for s in skills if s["governance"]["state"] == "drift"]
    worst = max(drift_skills,
                key=lambda s: sum((s["governance"]["drift"] or {})
                                  .get("classes", {}).values()),
                default=None)
    # recall floor = the newest correction (its id names the floor; its date
    # drives the age) — same math as v1's newest_correction_date/_id pair.
    corr_refs = ([( _date_of(n.get("timestamp")),
                    n.get("_slug") or slugify(n.get("task_id", "") or "untitled"))
                  for n in narr.get("correction", [])]
                 + [(d["date"], d["slug"]) for d in fw_dec + ap_dec
                    if d["type"] == "correction" and d.get("date")])
    newest_corr = max(corr_refs, default=None)
    pi_fw = inspect_pi_firewall()
    all_fw_violations = list(violations) + list(pi_fw["violations"])
    if all_fw_violations:
        fw_status = "breached"
    elif not pi_fw["checked"]:
        fw_status = "unmeasured"
    else:
        fw_status = "intact"

    needs_total = len(inbox)
    if all_fw_violations:
        system = "critical"
    elif needs_total or drift_skills or loop["state"] != "active":
        system = "attention"
    else:
        system = "ok"

    agent_rows = sum(1 for a in run_attr if a["explicit_agent"])
    skill_used_rows = sum(1 for a in run_attr if a["method"] == "skill_used")
    total_rows = len(run_attr)

    # data span, not the trailing window — the page's stepper needs to know
    # how far back the observed record actually reaches
    oldest_event = min((d for d in candidates if d), default=win_end)

    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at,
        "repo": str(REPO),
        "consumer": str(consumer) if consumer is not None else None,
        "window": {
            "default_days": WINDOW_DEFAULT_DAYS,
            "min_days": WINDOW_MIN_DAYS,
            "max_days": WINDOW_MAX_DAYS,
            "oldest_event": oldest_event,
            "newest_event": win_end,
        },
        "status_strip": {
            "system": system,
            "needs_you": {"total": needs_total, "high": sev.get("high", 0),
                          "med": sev.get("med", 0), "low": sev.get("low", 0)},
            "drift": {"skills": len(drift_skills),
                      "worst": worst["name"] if worst else None},
            "candidates": {"total": loop["stages"]["candidates"]["total"]},
            "loop": {"state": loop["state"],
                     "dormant_days": loop["stages"]["harvest"]["dormant_days"]},
            "firewall": {
                "status": fw_status,
                "violations": len(all_fw_violations),
                "pi_skills_dir": pi_fw["dir"],
                "pi_checked": pi_fw["checked"],
                "pi_skill_count": pi_fw["skill_count"],
                "pi_violations": [v["skill"] for v in pi_fw["violations"]],
            },
            "freshness": {"newest_event": win_end,
                          "recall_floor_age_days":
                              _days_between(newest_corr[0], today)
                              if newest_corr else None,
                          "recall_floor": newest_corr[1] if newest_corr else None},
        },
        "inbox": inbox,
        "attention": attention,
        "agents": agents,
        "skills": skills,
        "matrix": matrix,
        "contracts": contracts,
        "loop": loop,
        "timeline": timeline,
        "incidents": incidents,
        "rules": rules,
        "attribution": {
            "agent_rows": agent_rows,
            "total_rows": total_rows,
            "skill_used_rows": skill_used_rows,
            "note": (f"raw run-log rows carry agent on {agent_rows}/{total_rows} "
                     f"and skill_used on {skill_used_rows}/{total_rows}; the "
                     "attribution ladder infers the rest and labels every "
                     "inference."),
        },
        "reharness_qualifications": inspect_reharness_qualifications(),
        "days": build_days(),
    }


MAX_REHARNESS_BYTES = 2 * 1024 * 1024


def inspect_reharness_qualifications(
    ledger_path: Path | None = None,
    repo_root: Path | None = None,
) -> dict:
    """Observe and verify the ReHarness qualification ledger honestly.

    Uses scripts/verify_reharness_qualifications.py read-only; never fabricates
    rows. Distinguishes absent, empty, verified, and invalid ledger states.
    """
    target = REHARNESS_QUALIFICATIONS if ledger_path is None else Path(ledger_path)
    repo = REPO if repo_root is None else Path(repo_root)
    try:
        rel_path = str(target.resolve().relative_to(repo.resolve()))
    except ValueError:
        rel_path = str(target)

    if target.is_symlink():
        return {
            "path": rel_path,
            "present": True,
            "status": "invalid",
            "row_count": 0,
            "valid_count": 0,
            "valid": False,
            "qualified_skills": [],
            "chain_tip_sha256": REHARNESS_ZERO,
            "errors": ["reharness qualification ledger must not be a symlink"],
        }

    if not target.exists():
        return {
            "path": rel_path,
            "present": False,
            "status": "absent",
            "row_count": 0,
            "valid_count": 0,
            "valid": None,
            "qualified_skills": [],
            "chain_tip_sha256": None,
            "errors": [],
        }

    try:
        st = target.stat()
        if st.st_size > MAX_REHARNESS_BYTES:
            return {
                "path": rel_path,
                "present": True,
                "status": "invalid",
                "row_count": 0,
                "valid_count": 0,
                "valid": False,
                "qualified_skills": [],
                "chain_tip_sha256": REHARNESS_ZERO,
                "errors": [f"reharness qualification ledger exceeds {MAX_REHARNESS_BYTES} byte cap"],
            }
        raw_lines = target.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        return {
            "path": rel_path,
            "present": True,
            "status": "invalid",
            "row_count": 0,
            "valid_count": 0,
            "valid": False,
            "qualified_skills": [],
            "chain_tip_sha256": REHARNESS_ZERO,
            "errors": [str(exc)],
        }

    row_count = sum(1 for line in raw_lines if line.strip())
    if row_count == 0:
        return {
            "path": rel_path,
            "present": True,
            "status": "empty",
            "row_count": 0,
            "valid_count": 0,
            "valid": False,
            "qualified_skills": [],
            "chain_tip_sha256": REHARNESS_ZERO,
            "errors": [],
        }

    report = verify_reharness_qualifications(target, repo)
    errors = list(report.get("errors") or [])
    valid_count = int(report.get("valid_count") or 0)
    is_valid = (not errors) and (valid_count == row_count) and (valid_count > 0)
    return {
        "path": rel_path,
        "present": True,
        "status": "verified" if is_valid else "invalid",
        "row_count": row_count,
        "valid_count": valid_count,
        "valid": is_valid,
        "qualified_skills": list(report.get("qualified_skills") or []),
        "chain_tip_sha256": report.get("chain_tip_sha256") or REHARNESS_ZERO,
        "errors": errors,
    }


# ---------------------------------------------------------------------------
# Emit (compare-before-write, generated_at excluded)
# ---------------------------------------------------------------------------

def _normalized(obj: dict) -> dict:
    d = dict(obj)
    d["generated_at"] = None
    return d


def parse_summary_js(text: str) -> dict | None:
    """Extract the object literal from `window.BRAIN_SUMMARY = {...};`."""
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end < start:
        return None
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None


def emit(summary: dict, out_dir: Path) -> bool:
    """Write summary.json + summary_data.js. Returns True when files changed.
    No-op (both files untouched) when content matches modulo generated_at."""
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "summary.json"
    js_path = out_dir / "summary_data.js"

    unchanged = False
    if json_path.exists() and js_path.exists():
        try:
            old_json = json.loads(json_path.read_text())
            old_js = parse_summary_js(js_path.read_text())
            unchanged = (old_js is not None
                         and _normalized(old_json) == _normalized(summary)
                         and _normalized(old_js) == _normalized(summary))
        except (OSError, json.JSONDecodeError, AttributeError):
            unchanged = False
    if unchanged:
        return False

    payload = json.dumps(summary, indent=2, ensure_ascii=False)
    # Atomic write (tmp + os.replace): brain_server schedules this regen on a
    # daemon thread that can run WHILE the HTTP server is serving these files, so
    # a plain truncate-then-write could be read torn. os.replace is atomic on the
    # same filesystem.
    _atomic_write(json_path, payload + "\n")
    _atomic_write(js_path, "window.BRAIN_SUMMARY = " + payload + ";\n")
    return True


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Project the brain to schema-v2 summary.json + summary_data.js.")
    parser.add_argument("--out-dir", type=Path, default=VIEW_DIR,
                        help="Output directory (default: memory/brain/view).")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print the rollup; write nothing.")
    args = parser.parse_args()

    summary = build_summary()
    s = summary["status_strip"]
    print("summary v2 — governance/skills/memory projection")
    print(f"  generated_at: {summary['generated_at']}  consumer: {summary['consumer']}")
    print(f"  window: {summary['window']['oldest_event']} → "
          f"{summary['window']['newest_event']} (max {WINDOW_MAX_DAYS}d)")
    print(f"  status: system={s['system']}  needs_you={s['needs_you']['total']} "
          f"(h{s['needs_you']['high']}/m{s['needs_you']['med']}/l{s['needs_you']['low']})  "
          f"drift={s['drift']['skills']} (worst {s['drift']['worst']})  "
          f"loop={s['loop']['state']}/{s['loop']['dormant_days']}d  "
          f"firewall={s['firewall']['status']}  "
          f"recall_floor={s['freshness']['recall_floor']} "
          f"({s['freshness']['recall_floor_age_days']}d)")
    print(f"  agents={len(summary['agents'])}  skills={len(summary['skills'])}  "
          f"matrix_cells={len(summary['matrix']['cells'])}  "
          f"contracts={len(summary['contracts'])}")
    print(f"  timeline={len(summary['timeline'])} rows (windowed)  "
          f"incidents={len(summary['incidents'])}  rules={len(summary['rules'])}  "
          f"days={len(summary['days'])}")
    a = summary["attribution"]
    print(f"  attribution: agent {a['agent_rows']}/{a['total_rows']}  "
          f"skill_used {a['skill_used_rows']}/{a['total_rows']}")
    rq = summary["reharness_qualifications"]
    print(f"  reharness_qualifications: status={rq['status']} present={rq['present']} "
          f"rows={rq['row_count']} valid={rq['valid_count']}")

    if args.dry_run:
        print("DRY RUN — nothing written.")
        return 0
    changed = emit(summary, args.out_dir)
    state = "wrote" if changed else "unchanged"
    print(f"  {state} {args.out_dir / 'summary.json'} + summary_data.js")
    return 0


if __name__ == "__main__":
    sys.exit(main())
