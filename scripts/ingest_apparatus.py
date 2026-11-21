#!/usr/bin/env python3
"""ingest_apparatus.py — project a_bgt_rsi apparatus logs into narratives + edges.

Reads JSONL from `a_bgt_rsi/logs/` (vLLM wrapper calls, orchestrator events)
and `a_bgt_rsi/run_state/` (LOOP_V0 iteration records + per-iteration events),
and appends:
  - one `apparatus_event` narrative per source line to `memory/brain/narratives.jsonl`
  - typed lineage edges (iteration→event, iteration→call, call→event) to
    `memory/brain/edges.jsonl`

Deterministic (no LLM); idempotent via `(source_file, source_line)` keys for
narratives and `(src, type, dst)` tuples for edges.

Recognized shapes:
  - LOOP_V0 iteration record (`loop_memory.jsonl`):
      `{iteration_id, seed{topic,source}, nara_summary, tool_calls_made,
        wrapper_call_ids[], journal_entry_path, started_at, ended_at, ...}`
  - LOOP_V0 orchestrator event (`week1.run.jsonl`, event_type starting `loop_v0_`):
      `{timestamp, event_type, iteration_id, [tool], [parent_request_id], ...}`
  - Generic orchestrator stage event (legacy / unchanged):
      `{stage, task_id, task_type, status, detail, ...}`
  - vLLM call event (`logs/calls.jsonl` and friends):
      `{request_id, parent_request_id, model, caller_tag, prompt_messages,
        completion, usage, latency_ms, host_metadata, ...}`
  - Unknown shapes in logs/ are projected generically; unknown shapes in
    run_state/ are skipped (state-dir is allowlist + strict).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CONSUMER_LOGS = REPO.parent / "a_bgt_rsi" / "logs"
CONSUMER_STATE = REPO.parent / "a_bgt_rsi" / "run_state"
CONSUMER_MEMORY = REPO.parent / "a_bgt_rsi" / "memory"
NARRATIVES = REPO / "memory" / "brain" / "narratives.jsonl"
EDGES = REPO / "memory" / "brain" / "edges.jsonl"
DRIFT = REPO / "memory" / "brain" / "drift_signals.jsonl"

# Allowlist of state-like files. Each filename is searched for in any of the
# candidate dirs below — the apparatus split its ledgers between run_state/
# (execution traces) and memory/ (durable iteration records) over time.
# Dedup by (basename, line) keeps re-ingest safe across the move.
STATE_DIRS_CANDIDATE = (CONSUMER_STATE, CONSUMER_MEMORY)
STATE_FILES = ("loop_memory.jsonl", "week1.run.jsonl", "skill_signals.jsonl", "oracle_nara_mailbox.jsonl")

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(s: str) -> str:
    s = s.lower().strip()
    s = _SLUG_RE.sub("-", s)
    return s.strip("-") or "unnamed"


def _trim(s: str | None, n: int = 240) -> str:
    if not s:
        return ""
    s = str(s).strip()
    return s if len(s) <= n else s[:n] + "…"


def _last_user_msg(messages: list[dict] | None) -> str:
    if not messages:
        return ""
    for m in reversed(messages):
        if m.get("role") == "user":
            return _trim(m.get("content", ""))
    return _trim(messages[-1].get("content", ""))


def project_loop_v0_iteration(src: dict) -> dict:
    iid = src.get("iteration_id", "")
    seed = src.get("seed") or {}
    calls = src.get("wrapper_call_ids") or []
    tools = src.get("tool_calls_made") or []
    return {
        "agent_id": "nara",
        "task_id": iid,
        "intent": _trim(seed.get("topic", ""), 240),
        "did": _trim(src.get("nara_summary", ""), 400),
        "observed": (
            f"tools={len(tools)} calls={len(calls)} "
            f"journal={src.get('journal_entry_path', '')}"
        ),
        "_slug": _slugify(iid),
    }


def project_loop_v0_event(src: dict, lineno: int) -> dict:
    iid = src.get("iteration_id", "")
    ev = src.get("event_type", "")
    tool = src.get("tool") or "none"
    prid = src.get("parent_request_id")
    if tool != "none":
        did = f"tool={tool} status={src.get('status', 'n/a')}"
    elif ev.endswith("_start"):
        did = f"topic={_trim(src.get('topic', ''), 100)}"
    elif ev.endswith("_complete"):
        did = (
            f"duration_ms={src.get('duration_ms', 0)} "
            f"tool_calls_made={src.get('tool_calls_made', [])}"
        )
    else:
        did = ""
    return {
        "agent_id": f"nara:{ev}",
        "task_id": f"{iid}::{ev}::{tool}::L{lineno}",
        "intent": f"{ev} for {iid}",
        "did": did,
        "observed": f"parent_request_id={prid or 'n/a'}",
        "_slug": _slugify(f"event-{iid}-{ev}-{tool}-l{lineno}"),
    }


def project_orchestrator(src: dict) -> dict:
    stage = src.get("stage", "unknown")
    task_type = src.get("task_type", "")
    status = src.get("status", "")
    return {
        "agent_id": f"orchestrator:{stage}",
        "task_id": src.get("task_id", ""),
        "intent": f"{stage} for task_type={task_type}",
        "did": _trim(src.get("detail", "")),
        "observed": f"status={status}",
    }


def project_vllm_call(src: dict) -> dict:
    caller = src.get("caller_tag", "vllm_call")
    usage = src.get("usage", {}) or {}
    return {
        "agent_id": caller,
        "task_id": src.get("request_id", ""),
        "intent": _last_user_msg(src.get("prompt_messages")),
        "did": _trim(src.get("completion", ""), 300),
        "observed": (
            f"latency={src.get('latency_ms', 0):.0f}ms "
            f"tokens_in={usage.get('input_tokens', '?')} "
            f"tokens_out={usage.get('output_tokens', '?')} "
            f"model={src.get('model', '?')}"
        ),
    }


def project_generic(src: dict) -> dict:
    keys = [k for k in src.keys() if not k.startswith("_")]
    return {
        "agent_id": "unknown_apparatus",
        "task_id": src.get("task_id") or src.get("request_id", ""),
        "intent": "emit apparatus log entry",
        "did": _trim(f"fields: {', '.join(keys[:8])}"),
        "observed": _trim(json.dumps({k: src.get(k) for k in keys[:6]})),
    }


# Run-log task-record shape: task_id + status + observable_* — matches the
# canonical [[run-log]] entry schema. Distinct from loop_v0_* events that
# carry event_type. Used to project pre-LOOP_V0 day-task records from
# week1.run.jsonl (L1-L171) so harvest findings can edge into them.
def project_run_log_entry(src: dict, lineno: int) -> dict:
    task_id = src.get("task_id", "")
    status = src.get("status", "")
    day_id = src.get("day_id", "")
    task_slug = _slugify(task_id) if task_id else f"l{lineno}"
    # Slug carries day_id + task_id + lineno so a task run multiple times
    # (failed → passed) gets distinct slugs across its lifecycle entries.
    return {
        "agent_id": src.get("agent") or "nara",  # forward path: agent field
        "task_id": task_id or f"week1_L{lineno}",
        "intent": _trim(src.get("observable_expected") or "", 200),
        "did": _trim(src.get("observable_actual") or "", 240),
        "observed": (
            f"status={status} day={day_id} "
            f"duration_ms={src.get('duration_ms', 0)} "
            f"fallback={src.get('fallback_taken', None)}"
        ),
        "_slug": _slugify(f"runlog-{day_id}-{task_slug}-l{lineno}"),
    }


# Runtime skill-signal shape: an agent's first-class self-report of skill
# friction/gap/misuse, emitted by the apparatus into skill_signals.jsonl
# (see handoffs/…-skill-signals.md). Carries `signal_class` + `skill`.
# Mirrors project_run_log_entry: rides the same append-only narrative path,
# and additionally projects a source="runtime" row into drift_signals.jsonl
# (see project_skill_signal_drift) so the scanner/bubbler can read it.
_SIGNAL_CLASS_MAP = {
    "friction": "friction",
    "gap": "gap",
    "misuse": "diverged",
}
_SIGNAL_REPORT_LIMIT = 20


def framework_skills() -> set[str]:
    """Return skill names from the live framework registry in this checkout."""
    skills_dir = REPO / ".agents" / "skills"
    if not skills_dir.is_dir():
        return set()
    return {
        path.name for path in skills_dir.iterdir()
        if path.is_dir() and (path / "SKILL.md").is_file()
    }


def _has_non_signal_projection_shape(src: dict) -> bool:
    """Whether an earlier dispatch branch owns this payload as a non-signal."""
    return bool(
        ("iteration_id" in src and "seed" in src and "nara_summary" in src)
        or (
            isinstance(src.get("event_type"), str)
            and src["event_type"].startswith("loop_v0_")
        )
        or ("stage" in src and "detail" in src)
        or ("prompt_messages" in src and "completion" in src)
        or (src.get("schema") == "oracle-nara-mailbox/v1" and isinstance(src.get("msg_id"), str))
        or (
            src.get("task_id")
            and src.get("status")
            and ("observable_actual" in src or "observable_expected" in src)
        )
    )


def _signal_admission_error(src: dict) -> str | None:
    """Return the bounded receiver rejection reason, or None when admissible."""
    if _has_non_signal_projection_shape(src):
        return "overlapping_non_signal"
    signal_class = src.get("signal_class")
    if not isinstance(signal_class, str) or signal_class not in _SIGNAL_CLASS_MAP:
        return "invalid_signal_class"
    skill = src.get("skill")
    if not isinstance(skill, str) or not skill.strip():
        return "invalid_skill"
    return None


def _is_signal_candidate(src: dict) -> bool:
    # A filename does not turn an ordinary dictionary into a self-report.
    return "signal_class" in src


def _record_signal_disposition(
    report: dict | None,
    disposition: str,
    reason: str,
    ref: str,
) -> None:
    """Record counts plus at most _SIGNAL_REPORT_LIMIT deterministic examples."""
    if report is None:
        return
    seen = report.setdefault("_seen", set())
    key = (disposition, reason, ref)
    if key in seen:
        return
    seen.add(key)
    report["total"] = report.get("total", 0) + 1
    count_key = f"{disposition}:{reason}"
    counts = report.setdefault("counts", {})
    counts[count_key] = counts.get(count_key, 0) + 1
    examples = report.setdefault("examples", [])
    if len(examples) < _SIGNAL_REPORT_LIMIT:
        examples.append({"disposition": disposition, "reason": reason, "ref": ref})


def _print_signal_report(report: dict) -> None:
    total = report.get("total", 0)
    if not total:
        return
    counts = ", ".join(
        f"{name}={count}" for name, count in sorted(report.get("counts", {}).items())
    )
    print(f"signal admission: {total} row(s) did not enter runtime drift ({counts})")
    examples = report.get("examples", [])
    for item in examples:
        print(
            f"  signal {item['disposition']} reason={item['reason']} "
            f"ref={item['ref']}"
        )
    omitted = total - len(examples)
    if omitted:
        print(f"  signal report omitted {omitted} additional row(s); limit={_SIGNAL_REPORT_LIMIT}")


def project_skill_signal(src: dict, lineno: int) -> dict:
    error = _signal_admission_error(src)
    if error:
        raise ValueError(error)
    cls = src.get("signal_class", "")
    skill = src.get("skill", "")
    task_id = src.get("task_id") or f"signal_L{lineno}"
    return {
        "agent_id": src.get("agent") or "nara",
        "task_id": task_id,
        "intent": f"self-report {cls} on skill={skill}",
        "did": _trim(src.get("evidence") or "", 300),
        "observed": (
            f"signal_class={cls} severity={src.get('severity', 'low')} "
            f"invocation_ref={src.get('invocation_ref', 'n/a')}"
        ),
        "_slug": _slugify(f"signal-{skill}-{cls}-{task_id}-l{lineno}"),
    }


def project_skill_signal_drift(src: dict, lineno: int, task_id: str) -> dict:
    """Build a source="runtime" drift_signals.jsonl row from a skill signal.

    Mirrors the SHARED drift schema (scan + runtime share one ledger). The
    `signal_id` is allocated by the caller (sequential across the file).
    """
    error = _signal_admission_error(src)
    if error:
        raise ValueError(error)
    skill = src["skill"]
    if skill not in framework_skills():
        raise ValueError("unknown_skill")
    cls = src["signal_class"]
    status_observed = _SIGNAL_CLASS_MAP[cls]
    ref = f"skill_signals.jsonl:L{lineno} task={task_id}"
    evidence = _trim(src.get("evidence") or "", 200)
    expected = src.get("expected")
    actual = src.get("actual")
    if expected is not None or actual is not None:
        evidence = _trim(
            f"{evidence} (expected={_trim(str(expected) if expected is not None else '', 60)}"
            f" actual={_trim(str(actual) if actual is not None else '', 60)})",
            240,
        )
    # Preserve the original signal_class word when it was remapped (misuse).
    if status_observed != cls:
        evidence = _trim(f"[{cls}] {evidence}", 240)
    return {
        "source": "runtime",
        "detector": "runtime_selfreport",
        "skill": skill,
        "status_observed": status_observed,
        "ref": ref,
        "severity": src.get("severity", "low"),
        "evidence": evidence,
        "scope": "framework",
    }


_SEALED_SUBSTRINGS = ("campaign-doc://", "experiments/private/", "docs/private/", "private_campaign/")


def _mailbox_focus_ids(body: dict) -> list[str]:
    found: list[str] = []
    for candidate in (
        body.get("focus_id"),
        body.get("focus", {}).get("focus_id") if isinstance(body.get("focus"), dict) else None,
        body.get("private_delivery", {}).get("focus_id") if isinstance(body.get("private_delivery"), dict) else None,
    ):
        if isinstance(candidate, str) and candidate.strip():
            found.append(candidate.strip())
    return found


def _mailbox_ref_ids(src: dict, body: dict) -> list[str]:
    refs: list[str] = []
    for key in ("in_reply_to",):
        val = src.get(key)
        if isinstance(val, str) and val:
            refs.append(val)
    for key in ("review_target_id", "supersedes", "item_msg_id", "work_item"):
        val = body.get(key)
        if isinstance(val, str) and val:
            refs.append(val)
    pd = body.get("private_delivery")
    if isinstance(pd, dict):
        for key in ("item_msg_id", "accepted_review_msg_id", "receipt_msg_id"):
            val = pd.get(key)
            if isinstance(val, str) and val:
                refs.append(val)
    for list_key in ("depends_on",):
        items = body.get(list_key)
        if isinstance(items, list):
            refs.extend(x for x in items if isinstance(x, str) and x)
    if isinstance(body.get("items"), list):
        for item in body["items"]:
            if isinstance(item, dict) and isinstance(item.get("work_item"), str):
                refs.append(item["work_item"])
    return refs


def _track_and_check_mailbox_seal(
    src: dict,
    sealed_msg_ids: set[str],
    sealed_focus_ids: set[str],
) -> bool:
    """Enforce Rule 10 / D-089 seal across direct rows, reply chains, and sealed focus_ids."""
    body = src.get("body") if isinstance(src.get("body"), dict) else {}
    raw_body = json.dumps(body, ensure_ascii=False)
    fids = _mailbox_focus_ids(body)
    direct_seal = (
        bool(body.get("private_campaign"))
        or bool(body.get("branch_local_only"))
        or body.get("source_access") == "sealed_read"
        or "private_delivery" in body
        or "private_base" in body
        or any(tok in raw_body for tok in _SEALED_SUBSTRINGS)
    )
    inherited_seal = (
        any(fid in sealed_focus_ids for fid in fids)
        or any(ref in sealed_msg_ids for ref in _mailbox_ref_ids(src, body))
        or any(fid in raw_body for fid in sealed_focus_ids)
    )
    sealed = direct_seal or inherited_seal
    if sealed:
        msg_id = src.get("msg_id")
        if isinstance(msg_id, str) and msg_id:
            sealed_msg_ids.add(msg_id)
        work_item = body.get("work_item")
        if isinstance(work_item, str) and work_item:
            sealed_msg_ids.add(work_item)
        sealed_focus_ids.update(fids)
    return sealed


def project_mailbox_row(src: dict, lineno: int, *, sealed: bool = False) -> dict:
    msg_id = str(src.get("msg_id", f"mailbox-L{lineno}"))
    actor = str(src.get("actor", "unknown"))
    kind = str(src.get("kind", "event"))
    seq = src.get("seq", lineno)
    body = src.get("body") if isinstance(src.get("body"), dict) else {}
    state = str(body.get("verdict") or body.get("state") or body.get("status") or "recorded")
    title = (
        "[redacted private_campaign]"
        if sealed
        else _trim(str(body.get("title") or body.get("summary") or kind), 180)
    )
    return {
        "agent_id": f"mailbox:{actor}",
        "task_id": msg_id,
        "intent": f"{kind} -> {src.get('to', 'all')}: {title}",
        "did": f"seq={seq} kind={kind} state={state}",
        "observed": f"in_reply_to={src.get('in_reply_to') or 'none'} sealed={sealed}",
        "_slug": _slugify(f"mb-{seq}-{msg_id}"),
    }


def project(src: dict, lineno: int, strict: bool, *, mailbox_sealed: bool = False) -> dict | None:
    """Dispatch to the right projection. Returns None to skip (state-dir strict mode)."""
    if "iteration_id" in src and "seed" in src and "nara_summary" in src:
        return project_loop_v0_iteration(src)
    if isinstance(src.get("event_type"), str) and src["event_type"].startswith("loop_v0_"):
        return project_loop_v0_event(src, lineno)
    if "stage" in src and "detail" in src:
        return project_orchestrator(src)
    if "prompt_messages" in src and "completion" in src:
        return project_vllm_call(src)
    if src.get("schema") == "oracle-nara-mailbox/v1" and isinstance(src.get("msg_id"), str):
        return project_mailbox_row(src, lineno, sealed=mailbox_sealed)
    if (src.get("task_id") and src.get("status")
            and ("observable_actual" in src or "observable_expected" in src)):
        return project_run_log_entry(src, lineno)
    if _signal_admission_error(src) is None:
        return project_skill_signal(src, lineno)
    if strict:
        return None
    return project_generic(src)


def load_existing_keys(path: Path) -> set[tuple[str, int]]:
    keys: set[tuple[str, int]] = set()
    if not path.exists():
        return keys
    with path.open() as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if obj.get("type") != "apparatus_event":
                continue
            src = obj.get("_source", {})
            if "file" in src and "line" in src:
                keys.add((src["file"], int(src["line"])))
    return keys


_DRIFT_REF_RE = re.compile(r"^(?P<file>[^:]+):L(?P<line>\d+)")


def load_existing_drift_keys(path: Path) -> set[tuple[str, int]]:
    """Dedup keys for runtime drift rows, keyed on the ref's (source_file, line).

    Mirrors load_existing_keys, but the drift ledger has no `_source`; the
    source line is parsed out of the `ref` field
    (`skill_signals.jsonl:L<n> task=<id>`). Only runtime rows are considered —
    scan-detected rows use a different ref shape and dedup key and are owned by
    the scanner.
    """
    keys: set[tuple[str, int]] = set()
    if not path.exists():
        return keys
    with path.open() as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if obj.get("source") != "runtime":
                continue
            m = _DRIFT_REF_RE.match(obj.get("ref", ""))
            if m:
                keys.add((m.group("file"), int(m.group("line"))))
    return keys


def next_drift_signal_id(path: Path) -> int:
    """Highest existing DS-NNNN in the ledger + 1 (1 if none). Deterministic."""
    hi = 0
    if not path.exists():
        return hi + 1
    with path.open() as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            sid = obj.get("signal_id", "")
            if isinstance(sid, str) and sid.startswith("DS-"):
                try:
                    hi = max(hi, int(sid[3:]))
                except ValueError:
                    continue
    return hi + 1


def load_existing_edges(path: Path) -> set[tuple[str, str, str]]:
    seen: set[tuple[str, str, str]] = set()
    if not path.exists():
        return seen
    with path.open() as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            s, t, d = obj.get("src"), obj.get("type"), obj.get("dst")
            if s and t and d:
                seen.add((s, t, d))
    return seen


def build_calls_index(calls_path: Path) -> dict[str, str]:
    """request_id -> default slug `apparatus-calls-l<lineno>` for every call on disk."""
    idx: dict[str, str] = {}
    if not calls_path.exists():
        return idx
    with calls_path.open() as f:
        for lineno, raw in enumerate(f, 1):
            raw = raw.strip()
            if not raw:
                continue
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError:
                continue
            rid = obj.get("request_id")
            if rid:
                idx[rid] = _slugify(f"apparatus-{calls_path.stem}-l{lineno}")
    return idx


def ingest_one(
    log_path: Path,
    existing: set[tuple[str, int]],
    strict: bool,
    signal_report: dict | None = None,
) -> list[tuple[dict, dict]]:
    """Project one JSONL file. Returns list of (narrative_entry, source_dict) pairs."""
    new_pairs: list[tuple[dict, dict]] = []
    sealed_msg_ids: set[str] = set()
    sealed_focus_ids: set[str] = set()
    with log_path.open() as f:
        for lineno, raw in enumerate(f, 1):
            raw = raw.strip()
            if not raw:
                continue
            key = (log_path.name, lineno)
            try:
                src = json.loads(raw)
            except json.JSONDecodeError as e:
                if key not in existing:
                    print(f"warn: {log_path.name}:{lineno} malformed JSON: {e}", file=sys.stderr)
                continue
            if not isinstance(src, dict):
                if key not in existing and log_path.name == "skill_signals.jsonl":
                    _record_signal_disposition(
                        signal_report,
                        "rejected",
                        "invalid_signal_object",
                        f"{log_path.name}:L{lineno}",
                    )
                continue
            is_mailbox = src.get("schema") == "oracle-nara-mailbox/v1" and isinstance(src.get("msg_id"), str)
            mailbox_sealed = (
                _track_and_check_mailbox_seal(src, sealed_msg_ids, sealed_focus_ids)
                if is_mailbox else False
            )
            if key in existing:
                continue
            if _is_signal_candidate(src):
                error = _signal_admission_error(src)
                if error:
                    disposition = "non_signal" if error == "overlapping_non_signal" else "rejected"
                    _record_signal_disposition(
                        signal_report,
                        disposition,
                        error,
                        f"{log_path.name}:L{lineno}",
                    )
            proj = project(src, lineno, strict=strict, mailbox_sealed=mailbox_sealed)
            if proj is None:
                continue
            entry = {
                "timestamp": src.get("timestamp") or src.get("started_at") or src.get("ts", ""),
                "task_id": proj["task_id"] or f"{log_path.stem}_L{lineno}",
                "agent_id": proj["agent_id"],
                "type": "apparatus_event",
                "intent": proj["intent"],
                "did": proj["did"],
                "observed": proj["observed"],
                "would_do_differently": "n/a — projected, not authored",
                "corrections_honored": [],
                "references": [
                    r for r in [src.get("parent_request_id"), src.get("request_id")] if r
                ],
                "_source": {
                    "file": log_path.name,
                    "line": lineno,
                    "request_id": src.get("request_id"),
                    "parent_request_id": src.get("parent_request_id"),
                },
            }
            if "_slug" in proj:
                entry["_slug"] = proj["_slug"]
            new_pairs.append((entry, src))
    return new_pairs


def _edge(ts: str, src: str, t: str, dst: str, source_event: str) -> dict:
    return {
        "timestamp": ts,
        "src": src,
        "src_type": "apparatus_event",
        "type": t,
        "dst": dst,
        "dst_type": "apparatus_event",
        "source_event": source_event,
        "agent_id": "ingest_apparatus",
    }


def derive_edges(
    new_pairs: list[tuple[dict, dict]],
    calls_index: dict[str, str],
    existing_edges: set[tuple[str, str, str]],
) -> list[dict]:
    """
    Three edge types:
      1. iteration --produced--> each LOOP_V0 event sharing iteration_id
      2. iteration --produced--> each vLLM call in wrapper_call_ids[]
      3. vLLM call --produced--> each LOOP_V0 event whose parent_request_id == call.request_id

    Idempotent: dedupes by (src, type, dst) against `existing_edges` (which is also
    mutated to prevent duplicate emits within this run).
    """
    edges: list[dict] = []

    # Index newly-projected narratives by slug and by iteration_id
    iteration_pairs: list[tuple[dict, dict]] = []
    event_pairs: list[tuple[dict, dict]] = []
    for narrative, src in new_pairs:
        slug = narrative.get("_slug", "")
        if narrative.get("agent_id") == "nara":
            iteration_pairs.append((narrative, src))
        elif isinstance(narrative.get("agent_id"), str) and narrative["agent_id"].startswith("nara:"):
            event_pairs.append((narrative, src))

    events_by_iter: dict[str, list[tuple[dict, dict]]] = defaultdict(list)
    for narrative, src in event_pairs:
        events_by_iter[src.get("iteration_id", "")].append((narrative, src))

    def _add(ts: str, s: str, t: str, d: str, src_event: str) -> None:
        key = (s, t, d)
        if key in existing_edges:
            return
        if not s or not d:
            return
        existing_edges.add(key)
        edges.append(_edge(ts, s, t, d, src_event))

    # 1 & 2: iteration → produced → events + calls
    for narrative, src in iteration_pairs:
        iter_slug = narrative.get("_slug", "")
        iid = src.get("iteration_id", "")
        ts = src.get("started_at", "") or src.get("timestamp", "")
        for ev_narr, _ev_src in events_by_iter.get(iid, []):
            _add(ts, iter_slug, "produced", ev_narr.get("_slug", ""), iid)
        for rid in src.get("wrapper_call_ids") or []:
            dst = calls_index.get(rid)
            if dst:
                _add(ts, iter_slug, "produced", dst, iid)

    # 3: vLLM call → produced → events triggered by that call
    for ev_narr, ev_src in event_pairs:
        prid = ev_src.get("parent_request_id")
        if not prid:
            continue
        call_slug = calls_index.get(prid)
        if not call_slug:
            continue
        iid = ev_src.get("iteration_id", "")
        ts = ev_src.get("timestamp", "")
        _add(ts, call_slug, "produced", ev_narr.get("_slug", ""), iid)

    return edges


def _is_skill_signal(src: dict) -> bool:
    return _signal_admission_error(src) is None


def derive_drift_rows(
    new_pairs: list[tuple[dict, dict]],
    existing_drift_keys: set[tuple[str, int]],
    start_signal_id: int,
    signal_report: dict | None = None,
    known_skills: set[str] | None = None,
) -> list[dict]:
    """Project runtime skill signals into source="runtime" drift_signals rows.

    Rides alongside the narratives: for each newly-projected skill-signal pair
    it emits one drift row (SHARED schema). Idempotent — deduped on
    (source_file, source_line) against rows already on disk and within this run
    (mutates `existing_drift_keys`). signal_ids are allocated sequentially from
    `start_signal_id` so scan + runtime rows share one DS-NNNN sequence.
    """
    rows: list[dict] = []
    next_id = start_signal_id
    known = framework_skills() if known_skills is None else known_skills
    for narrative, src in new_pairs:
        if not _is_signal_candidate(src):
            continue
        source = narrative.get("_source", {}) or {}
        lineno = int(source.get("line", 0))
        ref = f"{source.get('file', '')}:L{lineno}"
        error = _signal_admission_error(src)
        if error:
            disposition = "non_signal" if error == "overlapping_non_signal" else "rejected"
            _record_signal_disposition(signal_report, disposition, error, ref)
            continue
        if src["skill"] not in known:
            _record_signal_disposition(
                signal_report, "narrative_only", "unknown_skill", ref
            )
            continue
        task_id = narrative.get("task_id", "")
        key = (source.get("file", ""), lineno)
        if key in existing_drift_keys:
            continue
        existing_drift_keys.add(key)
        row = project_skill_signal_drift(src, lineno, task_id)
        row = {
            "timestamp": narrative.get("timestamp", ""),
            "signal_id": f"DS-{next_id:04d}",
            **row,
        }
        next_id += 1
        rows.append(row)
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Project apparatus logs into narratives + edges.")
    parser.add_argument(
        "--logs-dir",
        default=str(CONSUMER_LOGS),
        help=f"Apparatus logs directory (default: {CONSUMER_LOGS})",
    )
    parser.add_argument(
        "--state-dir",
        action="append",
        default=None,
        help=f"Apparatus state-like directory (repeatable). "
             f"Default candidates: {[str(p) for p in STATE_DIRS_CANDIDATE]}; "
             f"strict allowlist within each: {STATE_FILES}",
    )
    parser.add_argument(
        "--narratives",
        default=str(NARRATIVES),
        help=f"Narratives ledger (default: {NARRATIVES})",
    )
    parser.add_argument(
        "--edges",
        default=str(EDGES),
        help=f"Edges ledger (default: {EDGES})",
    )
    parser.add_argument(
        "--drift",
        default=str(DRIFT),
        help=f"Drift-signals ledger — runtime self-reports (default: {DRIFT})",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Compute new entries but do not write.",
    )
    args = parser.parse_args()

    logs_dir = Path(args.logs_dir)
    state_dirs = (
        [Path(p) for p in args.state_dir] if args.state_dir
        else list(STATE_DIRS_CANDIDATE)
    )
    narratives = Path(args.narratives)
    edges_path = Path(args.edges)
    drift_path = Path(args.drift)
    if not logs_dir.is_dir():
        print(f"error: logs directory not found: {logs_dir}", file=sys.stderr)
        return 2
    if not args.dry_run:
        narratives.parent.mkdir(parents=True, exist_ok=True)
        narratives.touch(exist_ok=True)
        edges_path.parent.mkdir(parents=True, exist_ok=True)
        edges_path.touch(exist_ok=True)
        drift_path.parent.mkdir(parents=True, exist_ok=True)
        drift_path.touch(exist_ok=True)

    # Collect log files: main logs dir + sibling worktree logs dirs.
    consumer_root = logs_dir.parent
    worktree_log_dirs = sorted(consumer_root.glob(".claude/worktrees/*/logs"))
    log_paths: list[tuple[Path, bool]] = []  # (path, strict)
    for d in [logs_dir, *worktree_log_dirs]:
        for p in sorted(d.glob("*.jsonl")):
            log_paths.append((p, False))

    # State files: allowlist + strict (unknown shapes are skipped, not generic-projected).
    # Scan every candidate dir for each allowlisted filename. Duplicates across
    # dirs are safe — (basename, line) dedup makes re-ingest idempotent.
    for d in state_dirs:
        if not d.is_dir():
            continue
        for name in STATE_FILES:
            p = d / name
            if p.exists():
                log_paths.append((p, True))

    # Build calls_index from ALL calls.jsonl entries on disk (needed for edges)
    calls_index = build_calls_index(logs_dir / "calls.jsonl")

    existing_narrative_keys = load_existing_keys(narratives)
    existing_edge_keys = load_existing_edges(edges_path)
    existing_drift_keys = load_existing_drift_keys(drift_path)
    next_signal_id = next_drift_signal_id(drift_path)

    all_new_pairs: list[tuple[dict, dict]] = []
    per_file: dict[str, int] = {}
    signal_report: dict = {"total": 0, "counts": {}, "examples": [], "_seen": set()}
    for log_path, strict in log_paths:
        before = len(all_new_pairs)
        all_new_pairs.extend(
            ingest_one(
                log_path,
                existing_narrative_keys,
                strict=strict,
                signal_report=signal_report,
            )
        )
        report_key = log_path.name
        if ".claude/worktrees/" in str(log_path):
            wt = log_path.parts[log_path.parts.index("worktrees") + 1]
            report_key = f"{log_path.name} (wt:{wt})"
        elif strict:
            report_key = f"{log_path.name} ({log_path.parent.name})"
        per_file[report_key] = len(all_new_pairs) - before

    new_edges = derive_edges(all_new_pairs, calls_index, existing_edge_keys)
    new_drift = derive_drift_rows(
        all_new_pairs,
        existing_drift_keys,
        next_signal_id,
        signal_report=signal_report,
    )
    _print_signal_report(signal_report)

    if not all_new_pairs and not new_edges and not new_drift:
        print(
            f"no new apparatus events, edges, or drift signals to ingest "
            f"(existing apparatus_event keys: {len(existing_narrative_keys)}, "
            f"edges: {len(existing_edge_keys)}, "
            f"runtime drift signals: {len(existing_drift_keys)})"
        )
        return 0

    if args.dry_run:
        print(
            f"DRY RUN — would append {len(all_new_pairs)} narratives, "
            f"{len(new_edges)} edges, {len(new_drift)} drift signals"
        )
        for name, n in per_file.items():
            if n:
                print(f"  narratives {name}: +{n}")
        if new_edges:
            edge_summary: dict[str, int] = defaultdict(int)
            for e in new_edges:
                edge_summary[e["type"]] += 1
            for t, n in sorted(edge_summary.items()):
                print(f"  edges {t}: +{n}")
        for row in new_drift:
            print(
                f"  drift {row['signal_id']} skill={row['skill']} "
                f"status_observed={row['status_observed']} ref={row['ref']}"
            )
        return 0

    with narratives.open("a") as f:
        for entry, _src in all_new_pairs:
            f.write(json.dumps(entry, separators=(",", ":")) + "\n")
    with edges_path.open("a") as f:
        for e in new_edges:
            f.write(json.dumps(e, separators=(",", ":")) + "\n")
    with drift_path.open("a") as f:
        for row in new_drift:
            f.write(json.dumps(row, separators=(",", ":"), ensure_ascii=False) + "\n")

    print(
        f"appended {len(all_new_pairs)} apparatus events to {narratives}, "
        f"{len(new_edges)} edges to {edges_path}, "
        f"{len(new_drift)} drift signals to {drift_path}"
    )
    for name, n in per_file.items():
        if n:
            print(f"  narratives {name}: +{n}")
    if new_edges:
        edge_summary: dict[str, int] = defaultdict(int)
        for e in new_edges:
            edge_summary[e["type"]] += 1
        for t, n in sorted(edge_summary.items()):
            print(f"  edges {t}: +{n}")
    for row in new_drift:
        print(
            f"  drift {row['signal_id']} skill={row['skill']} "
            f"status_observed={row['status_observed']} ref={row['ref']}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
