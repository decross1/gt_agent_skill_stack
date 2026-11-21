#!/usr/bin/env python3
"""record_agent_trace.py — Agent Trace 5-tuple & MindSkillEvolve Distillation Helper.

Records code/UI mutations in the Agent Trace 5-tuple format (`what`, `when`,
`who`, `why`, `where`) and optionally formats a ReHarness backward qualification
row (`reharness-qualification/v1`) or `harvest` feedback entry (`memory/feedback.jsonl`).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
from typing import Any

TRACE_SCHEMA = "agent-trace/v1"
QUALIFICATION_SCHEMA = "reharness-qualification/v1"
QUALIFICATION_OPS = frozenset({"<", "<=", ">", ">=", "==", "!="})
ZERO_SHA = "0" * 64
DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[2]


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def build_trace_entry(
    *,
    what: str,
    who: str,
    why: str,
    where: str,
    when: str | None = None,
    skills_active: list[str] | None = None,
    qa_metrics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ts = when or utcnow_iso()
    payload = {
        "schema": TRACE_SCHEMA,
        "what": what.strip(),
        "when": ts,
        "who": who.strip(),
        "why": why.strip(),
        "where": where.strip(),
        "skills_active": skills_active or [],
        "qa_metrics": qa_metrics or {},
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    payload["trace_sha256"] = hashlib.sha256(raw).hexdigest()
    return payload


def _git(repo: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="")
    return subprocess.check_output(
        ["git", "--no-replace-objects", "-C", str(repo), *args],
        env=env,
        text=True,
        stderr=subprocess.PIPE,
        timeout=10,
    ).strip()


def canonical_skill_path(skill_name_or_path: str) -> str:
    raw = skill_name_or_path.strip() if isinstance(skill_name_or_path, str) else ""
    if not raw:
        raise ValueError("skill_path must be a non-empty string")
    if "/" not in raw:
        raw = f".agents/skills/{raw}/SKILL.md"
    if any(part in ("", ".", "..") for part in raw.split("/")):
        raise ValueError(f"canonical repository-relative skill path required: {raw!r}")
    return raw


def resolve_skill_git_ref(
    skill_name_or_path: str,
    *,
    repo_root: Path | None = None,
    commit: str = "HEAD",
) -> tuple[str, str, str]:
    repo = (repo_root or DEFAULT_REPO_ROOT).resolve()
    skill_path = canonical_skill_path(skill_name_or_path)
    full_commit = _git(repo, "rev-parse", "--verify", "--end-of-options", f"{commit}^{{commit}}")
    blob_sha = _git(repo, "rev-parse", "--verify", "--end-of-options", f"{full_commit}:{skill_path}")
    if _git(repo, "cat-file", "-t", blob_sha) != "blob":
        raise ValueError(f"resolved git object is not a blob: {skill_path}")
    return skill_path, full_commit, blob_sha


def _validate_predicates(items: list[dict[str, Any]], label: str) -> list[dict[str, Any]]:
    if type(items) is not list or not 1 <= len(items) <= 16:
        raise ValueError(f"{label}: predicates require 1..16 conditions")
    validated: list[dict[str, Any]] = []
    for item in items:
        if (
            type(item) is not dict
            or set(item) != {"feature", "op", "value"}
            or type(item["feature"]) is not str
            or not item["feature"].strip()
            or type(item["op"]) is not str
            or item["op"] not in QUALIFICATION_OPS
        ):
            raise ValueError(f"{label}: invalid predicate fields: {item!r}")
        value = item["value"]
        if type(value) not in (int, float, bool) or (type(value) is float and not math.isfinite(value)):
            raise ValueError(f"{label}: predicate value must be finite numeric or boolean: {value!r}")
        validated.append({"feature": item["feature"], "op": item["op"], "value": value})
    return validated


def build_qualification_row(
    *,
    qualification_id: str,
    prev_sha256: str = ZERO_SHA,
    skill_path: str,
    skill_commit: str | None = None,
    skill_blob_sha: str | None = None,
    trigger_run_ref: str,
    applies_when: list[dict[str, Any]],
    falsified_when: list[dict[str, Any]],
    scope_narrowing: str,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    canon_path = canonical_skill_path(skill_path)
    if skill_commit is None or skill_blob_sha is None:
        canon_path, skill_commit, skill_blob_sha = resolve_skill_git_ref(
            canon_path,
            repo_root=repo_root,
            commit=skill_commit or "HEAD",
        )
    core = {
        "schema": QUALIFICATION_SCHEMA,
        "qualification_id": qualification_id,
        "prev_sha256": prev_sha256,
        "skill_path": canon_path,
        "skill_commit": skill_commit,
        "skill_blob_sha": skill_blob_sha,
        "trigger_run_ref": trigger_run_ref,
        "applies_when": _validate_predicates(applies_when, "applies_when"),
        "falsified_when": _validate_predicates(falsified_when, "falsified_when"),
        "scope_narrowing": scope_narrowing,
    }
    for key in (
        "schema",
        "qualification_id",
        "prev_sha256",
        "skill_path",
        "skill_commit",
        "skill_blob_sha",
        "trigger_run_ref",
        "scope_narrowing",
    ):
        if type(core[key]) is not str or not core[key].strip():
            raise ValueError(f"{key}: nonempty string required")
    raw = json.dumps(core, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    core["row_sha256"] = hashlib.sha256(raw).hexdigest()
    return core


def build_feedback_entry(
    *,
    harvest_id: str,
    source: str,
    ref: str,
    skill: str,
    finding_class: str,
    evidence: str,
    plan_candidate: str | None = None,
    date: str | None = None,
) -> dict[str, Any]:
    if finding_class not in {"confirmed", "diverged", "gap", "friction"}:
        raise ValueError(f"invalid finding_class: {finding_class!r}")
    return {
        "harvest_id": harvest_id.strip(),
        "date": (date or utcnow_iso())[:10],
        "source": source.strip(),
        "ref": ref.strip(),
        "skill": skill.strip(),
        "class": finding_class,
        "evidence": evidence.strip(),
        "plan_candidate": plan_candidate,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--what", required=True, help="Entity path / AST or UI state diff")
    parser.add_argument("--who", required=True, help="Agent runtime / model / session ID")
    parser.add_argument("--why", required=True, help="Reasoning trace and active skill constraints")
    parser.add_argument("--where", required=True, help="Git commit or branch")
    parser.add_argument("--skills", default="", help="Comma-separated active skills")
    parser.add_argument("--out", type=Path, default=None, help="Optional JSONL file to append")
    args = parser.parse_args(argv)

    skills = [s.strip() for s in args.skills.split(",") if s.strip()]
    entry = build_trace_entry(
        what=args.what,
        who=args.who,
        why=args.why,
        where=args.where,
        skills_active=skills,
    )
    line = json.dumps(entry, sort_keys=True)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
