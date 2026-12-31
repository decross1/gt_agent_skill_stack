#!/usr/bin/env python3
"""Read-only end-to-end data-pipe, lineage, schema, and live BFF feed evaluator for Oracle Jarvis."""
from __future__ import annotations

import argparse
from datetime import UTC, datetime
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

EVAL_SCHEMA = "https://oracle.local/schema/data-pipes-eval/v1"
DEFAULT_PROJECTS_ROOT = Path(__file__).resolve().parents[5]
PIPE_REGISTRY_SCHEMA = "https://oracle.local/schema/pipe-registry/v1"
EXPECTED_ORACLE_STREAMS = frozenset({
    "oracle.ledger",
    "oracle.essence_notes",
    "oracle.cycle_attempts",
    "oracle.memory_fts",
    "oracle.obsidian_vault",
    "oracle.hourglass_dropbox",
})
EXPECTED_TELEMETRY_BUCKETS = {
    "observed_market_outcomes": "observed",
    "live_shadow_outcomes": "shadow_observed",
    "historical_backtest_outcomes": "historical_backtest",
}
ALLOWED_BLIND_SPEC_KEYS = frozenset({
    "schema", "spec_id", "version", "vehicle", "universe",
    "pricing_rule", "risk_envelope", "submitted_at", "spec_sha256", "prev_sha256",
})
FORBIDDEN_BLIND_FRAGMENTS = ("a_bgt_rsi", "oracle_nara_mailbox", "CANDIDATES.md", "private_campaign")
GENESIS_SHA256 = "0" * 64
ENTRY_VERSION_WITNESS_ENUM = frozenset({
    "cycle_and_registry_verified", "local_book_trade_only", "unverified", "missing",
})
BRAIN_REQUIRED_V2_KEYS = frozenset({
    "schema_version", "generated_at", "repo", "consumer", "window",
    "status_strip", "inbox", "attention", "agents", "skills", "matrix",
    "contracts", "loop", "timeline", "incidents", "rules", "attribution",
})
PIPE_GROUPS = (
    "oracle_streams",
    "hourglass_pipes",
    "lab_and_publication",
    "brain_pipes",
    "live_bff_feeds",
)

PRIVATE_NAME_TOKENS = (
    ".env", ".secret", ".key", ".token", "_token", "-token", "token.",
    "credential", "auth.json", "id_rsa", "id_ed25519", "robinhood.env",
)
_TS_HOST_RE = re.compile(r"\b[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*\.ts\.net\b", re.IGNORECASE)
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_SECRET_TOKEN_RE = re.compile(
    r"(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|Bearer\s+[A-Za-z0-9._~+/=-]{12,})"
)
_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")
_BRAIN_LEAK_RE = re.compile(r"(?:memory/brain|brain_server\.py|127\.0\.0\.1:5180|localhost:5180)")


def _utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _parse_iso_epoch(ts: Any) -> float | None:
    if not isinstance(ts, str) or not ts.strip():
        return None
    try:
        dt = datetime.fromisoformat(ts.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.timestamp()


def _external_subpath(base: Path, *parts: str) -> Path:
    """Join a non-Oracle external project path without aliasing Oracle's AST state tracker."""
    return Path(os.path.join(str(base), *parts))


def redact_sensitive_text(value: str) -> str:
    if not value:
        return value
    scrubbed = _TS_HOST_RE.sub("<REDACTED_TS_HOST>", value)
    scrubbed = _SECRET_TOKEN_RE.sub("<REDACTED_SECRET>", scrubbed)

    def _replace_ip(match: re.Match[str]) -> str:
        token = match.group(0)
        try:
            addr = ipaddress.ip_address(token)
        except ValueError:
            return token
        if addr.is_loopback or addr.is_unspecified:
            return token
        if addr.is_private or addr.is_link_local or (isinstance(addr, ipaddress.IPv4Address) and addr in _CGNAT_NET):
            return "<REDACTED_PRIVATE_IP>"
        return token

    return _IPV4_RE.sub(_replace_ip, scrubbed)


def redact_structure(obj: Any) -> Any:
    if isinstance(obj, str):
        return redact_sensitive_text(obj)
    if isinstance(obj, (list, tuple)):
        return [redact_structure(item) for item in obj]
    if isinstance(obj, dict):
        return {redact_sensitive_text(str(k)): redact_structure(v) for k, v in obj.items()}
    return obj


def _is_secret_filename(path: Path) -> bool:
    low = path.name.lower()
    return any(tok in low for tok in PRIVATE_NAME_TOKENS)


def _read_regular_bytes(path: Path, max_bytes: int = 2 * 1024 * 1024) -> bytes | None:
    if _is_secret_filename(path) or path.is_symlink():
        return None
    fd = None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0))
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > max_bytes:
            return None
        chunks: list[bytes] = []
        total = 0
        while total <= max_bytes:
            chunk = os.read(fd, min(65536, max_bytes + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        if total > max_bytes:
            return None
        return b"".join(chunks)
    except OSError:
        return None
    finally:
        if fd is not None:
            os.close(fd)


def _read_regular_text(path: Path, max_bytes: int = 2 * 1024 * 1024) -> str | None:
    raw = _read_regular_bytes(path, max_bytes=max_bytes)
    if raw is None:
        return None
    try:
        return raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return None


def _read_regular_json(path: Path, max_bytes: int = 2 * 1024 * 1024) -> Any | None:
    text = _read_regular_text(path, max_bytes=max_bytes)
    if text is None:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def _inspect_jsonl_tail(path: Path, *, tail_bytes: int = 65536) -> dict[str, Any]:
    if _is_secret_filename(path) or path.is_symlink():
        return {"present": False, "valid": False, "reason": "symlink_or_secret_refused"}
    if not path.exists():
        return {"present": False, "valid": False, "reason": "absent"}
    fd = None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0))
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return {"present": False, "valid": False, "reason": "not_regular_file"}
        size = st.st_size
        if size == 0:
            return {"present": True, "valid": True, "size_bytes": 0, "empty": True, "mtime_epoch": st.st_mtime}
        offset = max(0, size - tail_bytes)
        os.lseek(fd, offset, os.SEEK_SET)
        buf = os.read(fd, tail_bytes + 1)
        if not buf.endswith(b"\n"):
            return {"present": True, "valid": False, "size_bytes": size, "reason": "missing_trailing_newline"}
        text = buf.decode("utf-8", errors="replace")
        lines = [ln for ln in text.splitlines() if ln.strip()]
        if offset > 0 and len(lines) > 1:
            lines = lines[1:]
        last_obj = json.loads(lines[-1]) if lines else None
        return {
            "present": True,
            "valid": isinstance(last_obj, dict),
            "size_bytes": size,
            "empty": False,
            "mtime_epoch": st.st_mtime,
            "last_row_keys": sorted(last_obj.keys())[:12] if isinstance(last_obj, dict) else [],
        }
    except (OSError, json.JSONDecodeError) as exc:
        return {"present": True, "valid": False, "reason": redact_sensitive_text(str(exc))}
    finally:
        if fd is not None:
            os.close(fd)


def _run_readonly_cmd(
    argv: list[str],
    *,
    cwd: Path | None = None,
    timeout: int = 25,
    extra_env: dict[str, str] | None = None,
) -> dict[str, Any]:
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": os.environ.get("HOME", "/nonexistent"),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_TERMINAL_PROMPT": "0",
    }
    for key in ("TMPDIR", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"):
        if key in os.environ:
            env[key] = os.environ[key]
    if extra_env:
        env.update(extra_env)
    start = time.monotonic()
    try:
        proc = subprocess.run(
            argv,
            cwd=str(cwd) if cwd is not None else None,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env=env,
        )
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": redact_sensitive_text(proc.stdout or ""),
            "stderr": redact_sensitive_text(proc.stderr or ""),
            "duration_ms": int((time.monotonic() - start) * 1000),
        }
    except (subprocess.TimeoutExpired, OSError) as exc:
        return {
            "ok": False, "returncode": -1, "stdout": "",
            "stderr": redact_sensitive_text(str(exc)),
            "duration_ms": int((time.monotonic() - start) * 1000),
        }


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


def _probe_loopback_json(url: str, *, timeout: float = 4.0, max_bytes: int = 3 * 1024 * 1024) -> dict[str, Any]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost"):
        raise ValueError(f"Refusing non-loopback probe URL: {url}")
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
    start = time.monotonic()
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read(max_bytes)
            status = int(resp.status)
    except urllib.error.HTTPError as exc:
        raw = exc.read(max_bytes) if exc.fp is not None else b""
        status = int(exc.code)
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        return {
            "reachable": False, "status_code": None, "json": None,
            "latency_ms": int((time.monotonic() - start) * 1000),
            "error": redact_sensitive_text(str(exc)),
        }
    text = redact_sensitive_text(raw.decode("utf-8", errors="replace"))
    payload = None
    try:
        payload = redact_structure(json.loads(text))
    except json.JSONDecodeError:
        payload = None
    return {
        "reachable": True,
        "status_code": status,
        "json": payload,
        "latency_ms": int((time.monotonic() - start) * 1000),
        "error": None,
    }


def _check(
    check_id: str,
    group: str,
    title: str,
    *,
    expected: str,
    observed: str,
    verdict: str,
    epistemic_label: str = "observed",
    severity: str = "normal",
    evidence_paths: list[str] | None = None,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if verdict not in ("pass", "warn", "fail", "inconclusive"):
        raise ValueError(f"Invalid verdict: {verdict}")
    return {
        "check_id": check_id,
        "group": group,
        "title": title,
        "expected": expected,
        "observed": redact_sensitive_text(observed),
        "verdict": verdict,
        "epistemic_label": epistemic_label,
        "severity": severity,
        "evidence_paths": list(evidence_paths or []),
        "details": redact_structure(details or {}),
    }


def _eval_oracle_streams(o_root: Path, projects_root: Path) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    if o_root.is_symlink() or not o_root.is_dir():
        checks.append(_check(
            "pipes.oracle_root", "oracle_streams", "Oracle root available",
            expected=str(o_root), observed="absent or symlinked",
            verdict="inconclusive", epistemic_label="unknown",
        ))
        return checks

    reg_path = _external_subpath(o_root, "state", "pipe_registry.json")
    reg = _read_regular_json(reg_path)
    streams = (reg or {}).get("streams") if isinstance(reg, dict) else None
    stream_keys = set(streams.keys()) if isinstance(streams, dict) else set()
    missing_streams = sorted(EXPECTED_ORACLE_STREAMS - stream_keys)
    missing_required_files: list[str] = []
    if isinstance(streams, dict):
        for sid, sdef in streams.items():
            if not isinstance(sdef, dict):
                continue
            live = sdef.get("live") or {}
            if isinstance(live, dict) and live.get("required") is True:
                rel = str(live.get("path") or "")
                target = Path(rel) if rel.startswith("/") else _external_subpath(o_root, rel)
                if target.is_symlink() or not target.is_file():
                    missing_required_files.append(f"{sid}:{rel}")

    reg_ok = (
        isinstance(reg, dict)
        and reg.get("schema") == PIPE_REGISTRY_SCHEMA
        and not missing_streams
        and not missing_required_files
    )
    checks.append(_check(
        "pipes.oracle_registry_schema", "oracle_streams", "Oracle pipe_registry.json schema & required streams",
        expected="6 canonical streams in state/pipe_registry.json with all required live files present",
        observed=f"streams={len(stream_keys)}, missing_streams={missing_streams}, missing_required={missing_required_files}",
        verdict="pass" if reg_ok else "fail",
        severity="high" if not reg_ok else "normal",
        evidence_paths=[str(reg_path)],
    ))

    vpc_script = o_root / "scripts" / "verify_pipe_continuity.py"
    if vpc_script.is_file() and not vpc_script.is_symlink():
        vpc = _run_readonly_cmd([sys.executable, "-B", str(vpc_script)], cwd=o_root)
        vpc_json = None
        try:
            vpc_json = json.loads(vpc["stdout"]) if vpc["stdout"].strip() else None
        except json.JSONDecodeError:
            vpc_json = None
        vpc_ok = bool(vpc["ok"] and isinstance(vpc_json, dict) and vpc_json.get("valid") is True)
        errs = (vpc_json or {}).get("errors") if isinstance(vpc_json, dict) else [vpc["stderr"][:200]]
        checks.append(_check(
            "pipes.oracle_ast_continuity", "oracle_streams", "Static AST consumer read-site & continuity audit",
            expected="scripts/verify_pipe_continuity.py exits 0 with valid=true and errors=[]",
            observed=f"valid={vpc_ok}, errors={errs}",
            verdict="pass" if vpc_ok else "fail",
            severity="high" if not vpc_ok else "normal",
            evidence_paths=[str(vpc_script), str(reg_path)],
            details=vpc_json if isinstance(vpc_json, dict) else {},
        ))

    if (o_root / "oracle_harness" / "__main__.py").is_file():
        val = _run_readonly_cmd(
            [sys.executable, "-B", "-m", "oracle_harness", "validate"],
            cwd=o_root,
            extra_env={"PYTHONPATH": str(o_root)},
        )
        vjson = None
        try:
            vjson = json.loads(val["stdout"]) if val["stdout"].strip() else None
        except json.JSONDecodeError:
            vjson = None
        mem_idx = (vjson or {}).get("memory_index") or {}
        is_valid = isinstance(vjson, dict) and vjson.get("valid") is True
        idx_match = (
            is_valid
            and mem_idx.get("status") == "current"
            and mem_idx.get("events_sha256") == vjson.get("events_sha256")
        )
        idx_absent = is_valid and mem_idx.get("status") == "absent"
        vault_gen = projects_root / "oracle_view" / "_generated"
        vault_ok = vault_gen.is_dir() and not vault_gen.is_symlink()
        if idx_match and vault_ok:
            fts_verdict = "pass"
        elif idx_match or idx_absent:
            fts_verdict = "warn"
        else:
            fts_verdict = "fail"
        checks.append(_check(
            "pipes.oracle_fts_and_vault_sync", "oracle_streams", "SQLite FTS events_sha256 parity & Obsidian projection",
            expected="memory_index.status=current matching events_sha256, and oracle_view/_generated present",
            observed=(
                f"fts_status={mem_idx.get('status')}, sha_match={mem_idx.get('events_sha256') == (vjson or {}).get('events_sha256')}, "
                f"indexed_events={mem_idx.get('indexed_event_count')}, obsidian_generated={vault_ok}"
            ),
            verdict=fts_verdict,
            evidence_paths=[str(_external_subpath(o_root, "state", "derived", "oracle_memory.sqlite3")), str(vault_gen)],
        ))

    return checks


def _eval_hourglass_pipes(hg_root: Path) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    if hg_root.is_symlink() or not hg_root.is_dir():
        checks.append(_check(
            "pipes.hourglass_root", "hourglass_pipes", "Hourglass root available",
            expected=str(hg_root), observed="absent or symlinked",
            verdict="inconclusive", epistemic_label="unknown",
        ))
        return checks

    hg_store = _external_subpath(hg_root, "state", "hourglass")
    hg_derived = _external_subpath(hg_root, "state", "derived")

    mon_path = hg_derived / "hourglass_monitor.json"
    mon = _read_regular_json(mon_path)
    live_book_path = hg_store / "live_book_state.json"
    paper_book_path = hg_store / "paper_book_state.json"
    mon_epoch = _parse_iso_epoch((mon or {}).get("generated_at")) if isinstance(mon, dict) else None
    live_mtime = live_book_path.stat().st_mtime if (live_book_path.is_file() and not live_book_path.is_symlink()) else None
    paper_mtime = paper_book_path.stat().st_mtime if (paper_book_path.is_file() and not paper_book_path.is_symlink()) else None

    skew_notes: list[str] = []
    if mon_epoch is None:
        mon_verdict = "inconclusive"
    else:
        age_min = max(0.0, (time.time() - mon_epoch) / 60.0)
        if live_mtime is not None and live_mtime > mon_epoch + 5.0:
            skew_notes.append(f"F39: live_book_state newer than monitor by {int(live_mtime - mon_epoch)}s")
        if paper_mtime is not None and paper_mtime > mon_epoch + 5.0:
            skew_notes.append(f"paper_book_state newer than monitor by {int(paper_mtime - mon_epoch)}s")
        if age_min > 180:
            skew_notes.append(f"monitor age {int(age_min)}m > 180m")
        mon_verdict = "warn" if skew_notes else "pass"

    checks.append(_check(
        "pipes.hourglass_monitor_vs_book_clocks", "hourglass_pipes", "Monitor vs live/paper book F39 clock parity",
        expected="hourglass_monitor.json fresh and >= live_book_state.json / paper_book_state.json mtime",
        observed=(
            f"monitor_generated_at={(mon or {}).get('generated_at') if isinstance(mon, dict) else None}; "
            f"notes={'; '.join(skew_notes) or 'synchronized'}"
        ),
        verdict=mon_verdict,
        epistemic_label="unknown" if mon_verdict == "inconclusive" else "observed",
        evidence_paths=[str(mon_path), str(live_book_path), str(paper_book_path)],
    ))

    tel_path = hg_store / "market_telemetry.jsonl"
    tel_tail = _inspect_jsonl_tail(tel_path)
    bucket_errors: list[str] = []
    bucket_counts = {k: 0 for k in EXPECTED_TELEMETRY_BUCKETS}
    if tel_path.is_file() and not tel_path.is_symlink():
        raw_tel = _read_regular_text(tel_path, max_bytes=4 * 1024 * 1024)
        if raw_tel is not None:
            for idx, ln in enumerate(raw_tel.splitlines(), 1):
                if not ln.strip():
                    continue
                try:
                    row = json.loads(ln)
                except json.JSONDecodeError:
                    bucket_errors.append(f"malformed JSON at line {idx}")
                    break
                if not isinstance(row, dict):
                    bucket_errors.append(f"non-object row at line {idx}")
                    break
                src = str(row.get("data_source") or row.get("outcome_source") or row.get("bucket") or "")
                lbl = str(row.get("epistemic_label") or "")
                if src in EXPECTED_TELEMETRY_BUCKETS:
                    bucket_counts[src] += 1
                    if lbl and lbl != EXPECTED_TELEMETRY_BUCKETS[src]:
                        bucket_errors.append(f"line {idx}: {src} had mismatched label {lbl!r}")
                        break
                lower_keys = {str(k).lower() for k in row}
                if lower_keys & {"account_number", "access_token", "refresh_token", "robinhood_password"}:
                    bucket_errors.append(f"line {idx}: forbidden credential/account key")
                    break
    tel_ok = tel_tail.get("valid", False) and not bucket_errors if tel_tail.get("present") else True
    checks.append(_check(
        "pipes.hourglass_telemetry_epistemic_buckets", "hourglass_pipes", "Market telemetry 3-bucket epistemic separation & hygiene",
        expected="Valid JSONL, strict observed/shadow/backtest epistemic labels, zero credential/account keys",
        observed=(
            f"present={tel_tail.get('present')}, counts={bucket_counts}, errors={bucket_errors}"
            if tel_tail.get("present") else "market_telemetry.jsonl absent (0 rows)"
        ),
        verdict="pass" if tel_ok else "fail",
        severity="high" if not tel_ok else "normal",
        evidence_paths=[str(tel_path)],
        details={"bucket_counts": bucket_counts, "tail": tel_tail},
    ))

    q_path = hg_store / "backtest_queue.jsonl"
    q_errors: list[str] = []
    q_count = 0
    if q_path.exists() or q_path.is_symlink():
        q_txt = _read_regular_text(q_path, max_bytes=8 * 1024 * 1024)
        if q_txt is None or (q_txt and not q_txt.endswith("\n")):
            q_errors.append("unreadable, symlinked, or missing trailing newline")
        else:
            prev = GENESIS_SHA256
            for idx, ln in enumerate(q_txt.splitlines(), 1):
                if not ln.strip():
                    continue
                try:
                    row = json.loads(ln)
                except json.JSONDecodeError:
                    q_errors.append(f"malformed JSON line {idx}")
                    break
                if not isinstance(row, dict) or (set(row) - ALLOWED_BLIND_SPEC_KEYS):
                    q_errors.append(f"disallowed blind-spec keys line {idx}")
                    break
                if row.get("prev_sha256") != prev:
                    q_errors.append(f"broken prev_sha256 chain line {idx}")
                    break
                ser = json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
                if any(frag in ser for frag in FORBIDDEN_BLIND_FRAGMENTS):
                    q_errors.append(f"lab path leak line {idx}")
                    break
                body = {k: v for k, v in row.items() if k not in ("spec_sha256", "prev_sha256")}
                c_sha = hashlib.sha256(
                    json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
                ).hexdigest()
                if row.get("spec_sha256") != c_sha:
                    q_errors.append(f"spec_sha256 mismatch line {idx}")
                    break
                prev = hashlib.sha256(ser.encode("utf-8")).hexdigest()
                q_count += 1
    fb_tail = _inspect_jsonl_tail(hg_store / "oracle_lab_feedback.jsonl")
    fb_ok = (not fb_tail.get("present")) or bool(fb_tail.get("valid"))
    checks.append(_check(
        "pipes.hourglass_blind_queue_and_feedback", "hourglass_pipes", "Blind backtest_queue hash chain & feedback stream",
        expected="Valid backtest_queue.jsonl hash chain (zero theory/lab leaks) and valid oracle_lab_feedback.jsonl",
        observed=f"queued_specs={q_count}, queue_errors={q_errors}, feedback_valid={fb_ok}",
        verdict="pass" if (not q_errors and fb_ok) else "fail",
        severity="high" if (q_errors or not fb_ok) else "normal",
        evidence_paths=[str(q_path), str(hg_store / "oracle_lab_feedback.jsonl")],
    ))

    return checks


def _eval_lab_and_publication(o_root: Path, lab_root: Path, *, deep: bool) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    if not lab_root.is_symlink() and lab_root.is_dir():
        active_stream_names = frozenset({
            "research_flywheel_cycles",
            "research_dossiers",
            "coordinator_cycles",
        })
        streams = {
            "research_flywheel_cycles": _external_subpath(lab_root, "run_state", "research_flywheel_cycles.jsonl"),
            "research_dossiers": _external_subpath(lab_root, "run_state", "research_dossiers.jsonl"),
            "coordinator_cycles": _external_subpath(lab_root, "run_state", "coordinator_cycles.jsonl"),
            "loop_memory": _external_subpath(lab_root, "memory", "loop_memory.jsonl"),
            "calls": _external_subpath(lab_root, "logs", "calls.jsonl"),
            "frontier_calls": _external_subpath(lab_root, "run_state", "frontier_calls.jsonl"),
        }
        bad_streams: list[str] = []
        stale_active_streams: list[str] = []
        archived_over_14d: list[str] = []
        stream_report: dict[str, Any] = {}
        now_epoch = time.time()
        for name, spath in streams.items():
            info = _inspect_jsonl_tail(spath)
            mtime = info.get("mtime_epoch")
            if info.get("present") and isinstance(mtime, (int, float)):
                age_hours = max(0.0, (now_epoch - float(mtime)) / 3600.0)
                info["age_hours"] = round(age_hours, 1)
                info["tier"] = "active" if name in active_stream_names else "archived_or_intermittent"
                if age_hours > 24.0 * 14.0:
                    tag = f"{name}:{int(age_hours // 24)}d"
                    if name in active_stream_names:
                        stale_active_streams.append(tag)
                    else:
                        archived_over_14d.append(tag)
            stream_report[name] = info
            if info.get("present") and not info.get("valid"):
                bad_streams.append(f"{name}:{info.get('reason')}")
        present_count = sum(1 for v in stream_report.values() if v.get("present"))
        verdict = (
            "fail" if bad_streams
            else ("warn" if stale_active_streams else ("pass" if present_count > 0 else "inconclusive"))
        )
        checks.append(_check(
            "pipes.lab_operational_streams", "lab_and_publication", "Lab producer JSONL stream tail, newline & active freshness integrity",
            expected="Present Lab JSONL streams terminate cleanly with valid JSON object rows and fresh active producer mtimes (<=14d)",
            observed=(
                f"present={present_count}/{len(streams)}, corrupted={bad_streams}, "
                f"stale_active_over_14d={stale_active_streams}, archived_over_14d={archived_over_14d}"
            ),
            verdict=verdict,
            evidence_paths=[str(p) for p in streams.values()],
            details=stream_report,
        ))
    else:
        checks.append(_check(
            "pipes.lab_operational_streams", "lab_and_publication", "Lab producer JSONL stream tail & newline integrity",
            expected=str(lab_root), observed="Lab root absent",
            verdict="inconclusive", epistemic_label="unknown",
        ))

    campaigns_dir = _external_subpath(o_root, "state", "campaigns")
    slugs: list[str] = []
    if not campaigns_dir.is_symlink() and campaigns_dir.is_dir():
        slugs = sorted(p.name for p in campaigns_dir.iterdir() if p.is_dir() and not p.is_symlink())
    paper_pipe_ok = True
    dual_axis_summary = f"campaign_dirs={slugs}"
    if (o_root / "oracle_harness" / "portal_paper.py").is_file():
        probe = _run_readonly_cmd(
            [
                sys.executable, "-B", "-c",
                (
                    "import json, pathlib; from oracle_harness import portal_paper; "
                    "p = portal_paper.build_paper_pipeline_payload(pathlib.Path('.'), view='index'); "
                    "print(json.dumps({'schema': p.get('schema'), 'authority': p.get('authority_effect'), "
                    "'campaigns': [(c.get('campaign_id'), c.get('calibration_anchor_version'), c.get('area_chair_decision'), "
                    "bool(c.get('human_review_eligible') or c.get('human_review_gate_eligible'))) "
                    "for c in p.get('campaigns', [])]}))"
                ),
            ],
            cwd=o_root,
            extra_env={"PYTHONPATH": str(o_root)},
        )
        pjson = None
        try:
            pjson = json.loads(probe["stdout"]) if probe["ok"] and probe["stdout"].strip() else None
        except json.JSONDecodeError:
            pjson = None
        if isinstance(pjson, dict):
            camps = pjson.get("campaigns") or []
            conflations = [
                c[0] for c in camps
                if isinstance(c, list) and len(c) == 4
                and c[1] != "nash-external-v1"
                and (c[3] is True or str(c[2] or "").startswith("ACCEPT"))
            ]
            paper_pipe_ok = (
                pjson.get("authority") == "none_derived_publication_view_only"
                and not conflations
            )
            dual_axis_summary = f"campaigns={len(camps)} ({[c[0] for c in camps]}), anti_conflation_violations={conflations}"
        else:
            paper_pipe_ok = False
            dual_axis_summary = f"portal_paper builder failed: {probe['stderr'][:180]}"

    checks.append(_check(
        "pipes.publication_campaigns_and_dual_axis", "lab_and_publication", "Paper Pipeline dynamic discovery & Track C Dual-Axis anti-conflation",
        expected="Dynamic state/campaigns/<slug>/ discovery with strict nash-external-v1 vs legacy anti-conflation",
        observed=dual_axis_summary,
        verdict="pass" if paper_pipe_ok else "fail",
        evidence_paths=[str(campaigns_dir)],
    ))

    if deep and (o_root / "oracle_harness" / "__main__.py").is_file() and lab_root.is_dir():
        import tempfile
        venv_py = _external_subpath(o_root, ".venv", "bin", "python")
        py_bin = str(venv_py) if (venv_py.is_file() and os.access(venv_py, os.X_OK)) else sys.executable
        suite = _run_readonly_cmd(
            [py_bin, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_apparatus_audit.py"],
            cwd=o_root,
            timeout=40,
            extra_env={"PYTHONPATH": str(o_root)},
        )
        suite_ok = bool(suite["ok"])
        loop_mem_path = _external_subpath(lab_root, "memory", "loop_memory.jsonl")
        calls_path = _external_subpath(lab_root, "logs", "local_model", "calls.jsonl")
        raw_loop = _read_regular_text(loop_mem_path, max_bytes=32 * 1024 * 1024)
        total_rows = 0
        max_ts = ""
        post_lines: list[str] = []
        parse_err = False
        if raw_loop is not None:
            for ln in raw_loop.splitlines():
                if not ln.strip():
                    continue
                total_rows += 1
                try:
                    row = json.loads(ln)
                except json.JSONDecodeError:
                    parse_err = True
                    break
                ts = str((row.get("ended_at") or row.get("started_at") or row.get("timestamp") or "") if isinstance(row, dict) else "")
                if ts > max_ts:
                    max_ts = ts
                if ts >= "2026-09-28":
                    post_lines.append(ln)

        if parse_err or raw_loop is None:
            verdict = "fail" if parse_err else "inconclusive"
            obs = f"contract_suite_ok={suite_ok}, loop_memory_readable={raw_loop is not None}, parse_err={parse_err}"
        elif post_lines:
            tmp_loop: Path | None = None
            try:
                with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".jsonl", delete=False) as tf:
                    tf.write("\n".join(post_lines) + "\n")
                    tmp_loop = Path(tf.name)
                aa = _run_readonly_cmd(
                    [
                        py_bin, "-B", "-m", "oracle_harness", "apparatus-audit",
                        "--loop-memory", str(tmp_loop),
                        "--call-log", str(calls_path),
                    ],
                    cwd=o_root,
                    timeout=40,
                    extra_env={"PYTHONPATH": str(o_root)},
                )
            finally:
                if tmp_loop is not None:
                    tmp_loop.unlink(missing_ok=True)
            aa_json = None
            try:
                aa_json = json.loads(aa["stdout"]) if aa["stdout"].strip() else None
            except json.JSONDecodeError:
                aa_json = None
            passed_aa = (aa_json or {}).get("passed") if isinstance(aa_json, dict) else None
            agg = (aa_json or {}).get("aggregate") if isinstance(aa_json, dict) else {}
            verdict = "pass" if (suite_ok and aa["ok"] and passed_aa is True) else "fail"
            obs = f"contract_suite_ok={suite_ok}, post_2026_09_28_rows={len(post_lines)}, passed={passed_aa}, aggregate={agg}"
        else:
            verdict = "pass" if suite_ok else "fail"
            obs = (
                f"contract_suite_ok={suite_ok}, post_2026_09_28_rows=0 "
                f"(archived_pre_contract_loop_v0_rows={total_rows}, max_ended_at={max_ts or 'none'})"
            )
        checks.append(_check(
            "pipes.deep_apparatus_claim_binding", "lab_and_publication", "Exact claim-to-wrapper-argument binding audit (apparatus-audit)",
            expected="tests/test_apparatus_audit.py passes and all post-2026-09-28 loop_memory rows bind strictly to calls.jsonl",
            observed=obs,
            verdict=verdict,
            evidence_paths=[str(o_root / "oracle_harness" / "apparatus_audit.py"), str(loop_mem_path)],
        ))

    return checks


def _eval_brain_pipes(agent_root: Path, lab_root: Path, *, deep: bool) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    if agent_root.is_symlink() or not agent_root.is_dir():
        checks.append(_check(
            "pipes.brain_root", "brain_pipes", "Agent System Brain root available",
            expected=str(agent_root), observed="absent or symlinked",
            verdict="inconclusive", epistemic_label="unknown",
        ))
        return checks

    brain_dir = _external_subpath(agent_root, "memory", "brain")
    view_dir = _external_subpath(brain_dir, "view")
    ledgers = ("narratives.jsonl", "edges.jsonl", "drift_signals.jsonl", "proposals.jsonl")
    ledger_issues = [
        name for name in ledgers
        if (brain_dir / name).exists() and not _inspect_jsonl_tail(brain_dir / name).get("valid")
    ]

    sum_json_path = view_dir / "summary.json"
    sum_js_path = view_dir / "summary_data.js"
    map_js_path = view_dir / "map_data.js"
    sum_obj = _read_regular_json(sum_json_path, max_bytes=4 * 1024 * 1024)
    sum_js_txt = _read_regular_text(sum_js_path, max_bytes=4 * 1024 * 1024)
    js_obj = None
    if sum_js_txt and "=" in sum_js_txt:
        rhs = sum_js_txt.split("=", 1)[1].strip().rstrip(";").strip()
        try:
            js_obj = json.loads(rhs)
        except json.JSONDecodeError:
            js_obj = None

    has_v2_keys = isinstance(sum_obj, dict) and sum_obj.get("schema_version") == 2 and BRAIN_REQUIRED_V2_KEYS.issubset(sum_obj.keys())
    parity_ok = isinstance(sum_obj, dict) and sum_obj == js_obj
    map_ok = map_js_path.is_file() and not map_js_path.is_symlink() and map_js_path.stat().st_size > 32
    all_ok = (not ledger_issues) and has_v2_keys and parity_ok and map_ok
    checks.append(_check(
        "pipes.brain_ledgers_and_projection_parity", "brain_pipes", "Brain JSONL ledgers & summary.json == summary_data.js parity",
        expected="Valid Brain JSONL ledgers, schema v2 summary.json deep-equal to summary_data.js, and map_data.js present",
        observed=(
            f"ledger_issues={ledger_issues}, schema_v2={has_v2_keys}, "
            f"summary_parity={parity_ok}, map_data_present={map_ok}"
        ),
        verdict="pass" if all_ok else ("inconclusive" if not sum_json_path.exists() else "fail"),
        severity="high" if (sum_json_path.exists() and not all_ok) else "normal",
        evidence_paths=[str(sum_json_path), str(sum_js_path), str(map_js_path)],
    ))

    leaks: list[str] = []
    if not lab_root.is_symlink() and lab_root.is_dir():
        for runtime_pkg in ("kernel", "orchestrator", "workers", "agent_wrapper", "pipeline"):
            pkg_dir = _external_subpath(lab_root, runtime_pkg)
            if not pkg_dir.is_dir() or pkg_dir.is_symlink():
                continue
            for dirpath, dirnames, filenames in os.walk(pkg_dir, followlinks=False):
                dirnames[:] = [d for d in dirnames if d != "__pycache__" and not (Path(dirpath) / d).is_symlink()]
                for fname in filenames:
                    if not fname.endswith(".py"):
                        continue
                    fpath = Path(dirpath) / fname
                    txt = _read_regular_text(fpath, max_bytes=512 * 1024)
                    if txt and _BRAIN_LEAK_RE.search(txt):
                        leaks.append(fpath.relative_to(lab_root).as_posix())
    checks.append(_check(
        "pipes.brain_one_way_firewall", "brain_pipes", "Strict one-way Brain firewall (a_bgt_rsi runtime ∩ memory/brain = ∅)",
        expected="Zero references to memory/brain, brain_server.py, or :5180 in Lab runtime packages",
        observed=f"violations={leaks}" if leaks else "0 Brain imports/reads across Lab runtime packages",
        verdict="fail" if leaks else "pass",
        severity="critical" if leaks else "normal",
        evidence_paths=[str(agent_root / "BOUNDARY.md")],
    ))

    if deep and (agent_root / "scripts" / "verify_brain_view.py").is_file():
        vbv = _run_readonly_cmd(
            [sys.executable, "-B", "scripts/verify_brain_view.py"],
            cwd=agent_root,
            timeout=45,
            extra_env={"BRAIN_CONSUMER_ROOT": str(lab_root)},
        )
        checks.append(_check(
            "pipes.deep_verify_brain_view", "brain_pipes", "Brain 5-family determinism, cross-derivation & budget gate",
            expected="scripts/verify_brain_view.py exits 0",
            observed=f"rc={vbv['returncode']}, tail={vbv['stdout'].strip()[-180:]}",
            verdict="pass" if vbv["ok"] else "fail",
            evidence_paths=[str(agent_root / "scripts" / "verify_brain_view.py")],
        ))

    return checks


def _eval_live_bff_feeds(*, offline: bool) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    if offline:
        checks.append(_check(
            "pipes.live_bff_feeds", "live_bff_feeds", "Live unified Oversight v2 (:8794) sources & canonical pass-through feeds",
            expected="Live loopback feed probes (skipped in --offline mode)",
            observed="skipped (--offline)",
            verdict="inconclusive", epistemic_label="unknown",
        ))
        return checks

    hs = _probe_loopback_json("http://127.0.0.1:8794/api/v2/health/sources")
    hs_json = hs.get("json") if isinstance(hs.get("json"), dict) else {}
    sources = hs_json.get("sources") if isinstance(hs_json.get("sources"), list) else []
    bad_sources: list[str] = []
    slow_sources: list[str] = []
    inproc_ids: list[str] = []
    http_ids: list[str] = []
    for src in sources:
        if not isinstance(src, dict):
            continue
        sid = str(src.get("id"))
        transport = str(src.get("transport") or "http").lower()
        status = str(src.get("status") or "")
        circuit_state = src.get("circuit_state")
        failures_count = src.get("consecutive_failures") or 0
        if transport == "inproc":
            inproc_ids.append(sid)
            ok_circuit = circuit_state in ("closed", "inproc", "not_applicable", None)
            if status not in ("ok", "inproc") or not ok_circuit or failures_count > 0:
                bad_sources.append(f"{sid}:{status}/{circuit_state}(inproc)")
        else:
            http_ids.append(sid)
            if status == "retired":
                continue
            if status != "ok" or circuit_state != "closed" or failures_count > 0:
                bad_sources.append(f"{sid}:{status}/{circuit_state}")
            # Legacy HTTP :8790 latency warnings are retired once absorbed; warn only on slow active HTTP sources
            if sid != "oracle_portal" and isinstance(src.get("latency_ms"), (int, float)) and src["latency_ms"] > 2500:
                slow_sources.append(f"{sid}:{src['latency_ms']}ms")

    topology_mode = "unified_2_process_inproc" if inproc_ids else "legacy_http"
    min_sources = 2 if inproc_ids else 5
    hs_ok = bool(hs["reachable"] and hs["status_code"] == 200 and len(sources) >= min_sources and not bad_sources)
    checks.append(_check(
        "pipes.oversight_v2_upstream_circuit_breakers", "live_bff_feeds", "Oversight v2 source health & transport breakers (/api/v2/health/sources)",
        expected="Active in-process absorbed domains + framework_brain HTTP :5180 (or >=5 legacy HTTP upstreams) status=ok with 0 failures",
        observed=(
            f"http={hs['status_code']}, mode={topology_mode}, sources={len(sources)} "
            f"(inproc={len(inproc_ids)}, http={len(http_ids)}), bad={bad_sources}, slow={slow_sources}"
            if hs["reachable"] else f"unreachable: {hs['error']}"
        ),
        verdict="fail" if not hs_ok else ("warn" if slow_sources else "pass"),
        severity="high" if not hs_ok else "normal",
        details={"mode": topology_mode, "inproc_ids": inproc_ids, "http_ids": http_ids, "sources": sources},
    ))

    feed_targets = (
        ("v2_now", "http://127.0.0.1:8794/api/v2/now?hours=24&span_days=14", "now"),
        ("v2_hourglass_portfolio", "http://127.0.0.1:8794/api/v2/feeds/oracle_portal/hourglass-portfolio", "hourglass_book"),
        ("v2_paper_pipeline", "http://127.0.0.1:8794/api/v2/feeds/oracle_portal/paper-pipeline?view=index", "paper"),
        ("v2_research_room", "http://127.0.0.1:8794/api/v2/feeds/oracle_portal/research-room", "envelope"),
        ("v2_jarvis_brief", "http://127.0.0.1:8794/api/v2/feeds/oracle_portal/jarvis-brief", "jarvis_brief"),
        ("v2_cockpit_view", "http://127.0.0.1:8794/api/v2/feeds/oracle_cockpit/view", "envelope"),
        ("v2_lab_ladder", "http://127.0.0.1:8794/api/v2/feeds/nara_lab/ladder", "envelope"),
        ("v2_lab_ops", "http://127.0.0.1:8794/api/v2/feeds/nara_lab/operations-overview?limit=20", "envelope"),
        ("v2_brain_summary", "http://127.0.0.1:8794/api/v2/feeds/framework_brain/summary", "envelope"),
        ("v2_oversight_monitor", "http://127.0.0.1:8794/api/v2/oversight/monitor", "v2_monitor"),
        ("v2_oversight_market", "http://127.0.0.1:8794/api/v2/oversight/market", "v2_market"),
    )
    failures: list[str] = []
    warnings: list[str] = []
    feed_summary: dict[str, Any] = {}
    for label, url, kind in feed_targets:
        res = _probe_loopback_json(url, timeout=10.0 if kind == "now" else 5.0)
        body = res.get("json")
        if not res["reachable"] or res["status_code"] != 200 or not isinstance(body, dict):
            failures.append(f"{label}:http={res['status_code']}")
            continue
        if kind in ("envelope", "hourglass_book", "paper", "jarvis_brief", "v2_monitor", "v2_market"):
            data = body.get("data") if isinstance(body.get("data"), dict) else {}
            market_closed_partial = (
                kind == "v2_market"
                and body.get("status") == "partial"
                and body.get("error_code") is None
                and str(data.get("status") or "").strip().lower() == "closed"
            )
            if body.get("schema") != "oversight-source/v1" or (body.get("status") != "ok" and not market_closed_partial):
                failures.append(f"{label}:status={body.get('status')}/{body.get('error_code')}")
                continue
            if kind == "hourglass_book":
                if data.get("executable") is not False or data.get("authority_effect") != "none_derived_portfolio_view_only":
                    failures.append(f"{label}:rule26_executable_or_authority_violation")
                if "live_book" not in data or "paper_book" not in data:
                    warnings.append(f"{label}:missing_rule27_book_split_keys")
            elif kind == "paper":
                if data.get("authority_effect") != "none_derived_publication_view_only":
                    failures.append(f"{label}:paper_authority_violation")
            elif kind == "jarvis_brief":
                if data.get("authority_effect") != "none_derived_view_only":
                    failures.append(f"{label}:jarvis_brief_authority_violation")
            elif kind == "v2_monitor":
                mdata = data.get("data") if isinstance(data.get("data"), dict) else data
                if "current_failed_services_count" not in mdata or "daily_failed_runs" not in mdata:
                    failures.append(f"{label}:missing_pr327_split_counters")
            elif kind == "v2_market":
                mkdata = data.get("data") if isinstance(data.get("data"), dict) else data
                if mkdata.get("executable") is not False:
                    failures.append(f"{label}:executable_not_false")
                witness = mkdata.get("entry_version_witness")
                if witness is not None and witness not in ENTRY_VERSION_WITNESS_ENUM:
                    failures.append(f"{label}:invalid_f41_witness={witness}")
        feed_summary[label] = {"status_code": res["status_code"], "latency_ms": res["latency_ms"]}

    checks.append(_check(
        "pipes.canonical_feed_contracts", "live_bff_feeds", "Canonical unified Oversight v2 (:8794) feed envelopes & Rule 26/27/PR327/F41 invariants",
        expected="11/11 canonical /api/v2/* feeds on :8794 HTTP 200 with oversight-source/v1 ok, executable=false, PR #327 & F41 fields valid",
        observed=f"verified={len(feed_summary)}/{len(feed_targets)}, failures={failures}, warnings={warnings}",
        verdict="fail" if failures else ("warn" if warnings else "pass"),
        severity="high" if failures else "normal",
        details=feed_summary,
    ))
    return checks


def evaluate_data_pipes(
    *,
    projects_root: Path | str = DEFAULT_PROJECTS_ROOT,
    oracle_root: Path | str | None = None,
    hourglass_root: Path | str | None = None,
    lab_root: Path | str | None = None,
    agent_system_root: Path | str | None = None,
    groups: tuple[str, ...] = PIPE_GROUPS,
    offline: bool = False,
    deep: bool = False,
) -> dict[str, Any]:
    p_root = Path(projects_root)
    o_root = Path(oracle_root) if oracle_root is not None else (p_root / "oracle_system")
    h_root = Path(hourglass_root) if hourglass_root is not None else (p_root / "hourglass")
    l_root = Path(lab_root) if lab_root is not None else (p_root / "a_bgt_rsi")
    a_root = Path(agent_system_root) if agent_system_root is not None else (p_root / "agent_system")

    selected = tuple(g for g in PIPE_GROUPS if g in groups)
    if not selected:
        raise ValueError(f"No valid pipe groups selected from {PIPE_GROUPS}")

    checks: list[dict[str, Any]] = []
    if "oracle_streams" in selected:
        checks.extend(_eval_oracle_streams(o_root, p_root))
    if "hourglass_pipes" in selected:
        checks.extend(_eval_hourglass_pipes(h_root))
    if "lab_and_publication" in selected:
        checks.extend(_eval_lab_and_publication(o_root, l_root, deep=deep))
    if "brain_pipes" in selected:
        checks.extend(_eval_brain_pipes(a_root, l_root, deep=deep))
    if "live_bff_feeds" in selected:
        checks.extend(_eval_live_bff_feeds(offline=offline))

    def _rollup(items: list[dict[str, Any]]) -> str:
        verdicts = {c["verdict"] for c in items}
        if "fail" in verdicts:
            return "fail"
        if "warn" in verdicts:
            return "warn"
        if "inconclusive" in verdicts and "pass" not in verdicts:
            return "inconclusive"
        if "inconclusive" in verdicts and not offline:
            return "warn"
        return "pass"

    group_summaries: dict[str, Any] = {}
    for g in selected:
        g_checks = [c for c in checks if c["group"] == g]
        group_summaries[g] = {
            "verdict": _rollup(g_checks),
            "counts": {v: sum(1 for c in g_checks if c["verdict"] == v) for v in ("pass", "warn", "fail", "inconclusive")},
        }

    report = {
        "schema": EVAL_SCHEMA,
        "generated_at": _utc_now(),
        "authority_effect": "none_read_only_pipe_evaluation",
        "epistemic_label": "observed",
        "mode": {"offline": offline, "deep": deep, "groups": list(selected)},
        "overall_verdict": _rollup(checks),
        "counts": {v: sum(1 for c in checks if c["verdict"] == v) for v in ("pass", "warn", "fail", "inconclusive")},
        "groups": group_summaries,
        "checks": checks,
    }
    return redact_structure(report)


def render_markdown_report(report: dict[str, Any]) -> str:
    lines = [
        f"# Data-Pipes Evaluation (`{report['overall_verdict'].upper()}`)",
        "",
        f"- **Generated at:** `{report['generated_at']}` | **Mode:** `offline={report['mode']['offline']}`, `deep={report['mode']['deep']}`",
        f"- **Authority effect:** `{report['authority_effect']}` | **Counts:** "
        f"`pass={report['counts']['pass']}`, `warn={report['counts']['warn']}`, "
        f"`fail={report['counts']['fail']}`, `inconclusive={report['counts']['inconclusive']}`",
        "",
        "## Pipe-Group Scorecard",
        "",
        "| Pipe Group | Verdict | Pass | Warn | Fail | Inconclusive |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for grp, gdata in report["groups"].items():
        cnt = gdata["counts"]
        lines.append(
            f"| `{grp}` | **{gdata['verdict'].upper()}** | {cnt['pass']} | {cnt['warn']} | {cnt['fail']} | {cnt['inconclusive']} |"
        )
    lines.extend(["", "## Check Breakdown", ""])
    for chk in report["checks"]:
        lines.append(f"- **[{chk['verdict'].upper()}] `{chk['check_id']}`** ({chk['title']}) [`{chk['epistemic_label']}`]")
        lines.append(f"  - Expected: {chk['expected']}")
        lines.append(f"  - Observed: {chk['observed']}")
    return redact_sensitive_text("\n".join(lines) + "\n")


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Read-only end-to-end data-pipe evaluator.")
    p.add_argument("--projects-root", type=Path, default=DEFAULT_PROJECTS_ROOT)
    p.add_argument("--oracle-root", type=Path)
    p.add_argument("--hourglass-root", type=Path)
    p.add_argument("--lab-root", type=Path)
    p.add_argument("--agent-system-root", type=Path)
    p.add_argument("--group", action="append", choices=PIPE_GROUPS, help="Evaluate selected pipe group(s).")
    p.add_argument("--offline", action="store_true", help="Skip live loopback BFF HTTP probes.")
    p.add_argument("--deep", action="store_true", help="Run apparatus-audit and verify_brain_view.py.")
    p.add_argument("--format", choices=("json", "markdown"), default="json")
    p.add_argument("--fail-on-warn", action="store_true")
    return p


def main_from_namespace(args: argparse.Namespace) -> int:
    selected = tuple(args.group) if args.group else PIPE_GROUPS
    report = evaluate_data_pipes(
        projects_root=args.projects_root,
        oracle_root=args.oracle_root,
        hourglass_root=args.hourglass_root,
        lab_root=args.lab_root,
        agent_system_root=args.agent_system_root,
        groups=selected,
        offline=bool(args.offline),
        deep=bool(args.deep),
    )
    if args.format == "markdown":
        sys.stdout.write(render_markdown_report(report))
    else:
        print(json.dumps(report, indent=2, sort_keys=True))
    if report["overall_verdict"] == "fail":
        return 1
    if args.fail_on_warn and report["overall_verdict"] == "warn":
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    return main_from_namespace(build_arg_parser().parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
