#!/usr/bin/env python3
"""Read-only full-system health, integrity, and drift evaluator across the 4-pillar portfolio.

Covers:
1. Oracle (`oracle_system`): charter/event-v2 integrity, continuity brief, Rule 26 Robinhood MCP deny,
   Rule 21 ledger-digest timer boundary, 3-way git/runtime topology, and skill symlink hygiene.
2. Hourglass (`hourglass`): KILL_SWITCH, canonical SCOPE-v1.6 capital_mandate.json SHA-256, pinned Ring-0
   engine.py/guard.py hashes, monitor reconciliation/stop alerts, blind backtest_queue hash chain, and topology.
3. The Lab (`a_bgt_rsi`): :30080 resident model vs config/model_deployment.json, pause/Rule-8 quota holds,
   active research focus/conviction/portfolio bounds, unified :8794 Oversight v2 surface, and release drift.
4. Agent Skills (`agent_system`): verify_pack_boundary, check_doc_skill_counts, Pi runtime-safe firewall,
   cross-harness symlink parity (argon, claude-code, codex, a_bgt_rsi), and isolated Brain (:5180).
5. Cross-System (`cross_system`): user systemd daemons (2-process UI topology: :8794 Oversight v2 + :5180 Brain),
   oneshot timers, failed transient units, and project registry.

Strictly read-only ($0 risk): zero file writes, zero broker calls, zero live ticks, zero paid API calls,
and automatic redaction of RFC1918/Tailscale IPs, .ts.net hostnames, and secret tokens.
"""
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

EVAL_SCHEMA = "https://oracle.local/schema/full-system-eval/v1"
DEFAULT_PROJECTS_ROOT = Path(__file__).resolve().parents[5]
RATIFIED_MANDATE_SHA256 = "ceceab75635d1e0ef035f96454604dc8f0daad137e064fa97cb4e1d37388b7b3"
PINNED_ENGINE_SHA256 = "268aac657f5508db719baa4300f065a115a7ca33e8c1117d99a56e12ee62e8ac"
PINNED_GUARD_SHA256 = "bc697a19ad468e68ede9ae3832f35cb5ac47752eb5203f25cc06e62cd74360d2"
GENESIS_SHA256 = "0" * 64

ALLOWED_BLIND_SPEC_KEYS = frozenset({
    "schema", "spec_id", "version", "vehicle", "universe",
    "pricing_rule", "risk_envelope", "submitted_at", "spec_sha256", "prev_sha256",
})
FORBIDDEN_BLIND_FRAGMENTS = ("a_bgt_rsi", "oracle_nara_mailbox", "CANDIDATES.md", "private_campaign")
PRIVATE_NAME_TOKENS = (
    ".env", ".secret", ".key", ".token", "_token", "-token", "token.",
    "credential", "auth.json", "id_rsa", "id_ed25519", "robinhood.env",
)

OVERSIGHT_V2_UNIT_ALTERNATIVES = (
    "oversight-v2.service",
    "oversight-v2-preview.service",
)
PERSISTENT_DAEMON_UNITS = (
    "flash-resident.service",
    "brain.service",
    "brain-watch.service",
    "oversight-v2.service",
    "oversight-v2-preview.service",
)
ONESHOT_TIMER_PAIRS = (
    ("lab-research-flywheel.service", "lab-research-flywheel.timer"),
    ("oracle-dossier-transfer.service", "oracle-dossier-transfer.timer"),
    ("oracle-oversight-episode.service", "oracle-oversight-episode.timer"),
    ("oracle-reharness-sync.service", "oracle-reharness-sync.timer"),
    ("hourglass-loop.service", "hourglass-loop.timer"),
    ("hourglass-paper.service", "hourglass-paper.timer"),
    ("hourglass-eod.service", "hourglass-eod.timer"),
    ("hourglass-monitor.service", "hourglass-monitor.timer"),
    ("hourglass-market-recorder.service", "hourglass-market-recorder.timer"),
    ("hourglass-broad-surface-recorder.service", "hourglass-broad-surface-recorder.timer"),
)
FORBIDDEN_UNISOLATED_TIMERS = (
    "oracle-ledger-digest.timer",
    "oracle-digest.timer",
    "oracle-cycle.timer",
    "oracle-loop-cycle.timer",
    "oracle-loop-close.timer",
    "meta-oracle-cycle.timer",
    "nara-lane.timer",
)
PILLARS = ("oracle", "hourglass", "lab", "agent_skills", "cross_system")

_TS_HOST_RE = re.compile(r"\b[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*\.ts\.net\b", re.IGNORECASE)
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_SECRET_TOKEN_RE = re.compile(
    r"(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|Bearer\s+[A-Za-z0-9._~+/=-]{12,})"
)
_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")


def _utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _external_subpath(base: Path, *parts: str) -> Path:
    return Path(os.path.join(str(base), *parts))


def redact_sensitive_text(value: str) -> str:
    """Scrub private LAN/Tailscale IPs, .ts.net hostnames, and bearer/API secrets."""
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
    """Recursively scrub strings in an arbitrary JSON-serializable structure."""
    if isinstance(obj, str):
        return redact_sensitive_text(obj)
    if isinstance(obj, list):
        return [redact_structure(item) for item in obj]
    if isinstance(obj, tuple):
        return [redact_structure(item) for item in obj]
    if isinstance(obj, dict):
        return {redact_sensitive_text(str(k)): redact_structure(v) for k, v in obj.items()}
    return obj


def _is_secret_filename(path: Path) -> bool:
    low = path.name.lower()
    return any(tok in low for tok in PRIVATE_NAME_TOKENS)


def _read_regular_bytes(path: Path, max_bytes: int = 512 * 1024) -> bytes | None:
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


def _read_regular_text(path: Path, max_bytes: int = 512 * 1024) -> str | None:
    raw = _read_regular_bytes(path, max_bytes=max_bytes)
    if raw is None:
        return None
    try:
        return raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return None


def _read_regular_json(path: Path, max_bytes: int = 512 * 1024) -> Any | None:
    text = _read_regular_text(path, max_bytes=max_bytes)
    if text is None:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def _sha256_regular_file(path: Path, max_bytes: int = 4 * 1024 * 1024) -> str | None:
    raw = _read_regular_bytes(path, max_bytes=max_bytes)
    return hashlib.sha256(raw).hexdigest() if raw is not None else None


def _run_readonly_cmd(
    argv: list[str],
    *,
    cwd: Path | None = None,
    timeout: int = 20,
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
    for key in ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "TMPDIR"):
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
            "error": None,
        }
    except subprocess.TimeoutExpired:
        return {
            "ok": False, "returncode": -1, "stdout": "", "stderr": "",
            "duration_ms": int((time.monotonic() - start) * 1000), "error": f"timeout_after_{timeout}s",
        }
    except OSError as exc:
        return {
            "ok": False, "returncode": -1, "stdout": "", "stderr": "",
            "duration_ms": int((time.monotonic() - start) * 1000), "error": redact_sensitive_text(str(exc)),
        }


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


def _probe_loopback_http(url: str, *, timeout: float = 2.5, max_bytes: int = 65536) -> dict[str, Any]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost"):
        raise ValueError(f"Refusing non-loopback probe URL: {url}")
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, method="GET", headers={"Accept": "application/json, text/html;q=0.8"})
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read(max_bytes)
            status = int(resp.status)
    except urllib.error.HTTPError as exc:
        raw = exc.read(max_bytes) if exc.fp is not None else b""
        status = int(exc.code)
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        return {"reachable": False, "status_code": None, "json": None, "error": redact_sensitive_text(str(exc))}
    text = redact_sensitive_text(raw.decode("utf-8", errors="replace"))
    parsed_json = None
    try:
        parsed_json = redact_structure(json.loads(text))
    except json.JSONDecodeError:
        parsed_json = None
    return {"reachable": True, "status_code": status, "json": parsed_json, "error": None}


def _listening_tcp_ports(proc_root: Path = Path("/proc")) -> set[int]:
    ports: set[int] = set()
    for table in ("tcp", "tcp6"):
        path = proc_root / "net" / table
        try:
            lines = path.read_text("ascii", errors="ignore").splitlines()[1:]
        except OSError:
            continue
        for row in lines:
            cols = row.split()
            if len(cols) >= 4 and cols[3] == "0A":
                try:
                    ports.add(int(cols[1].rsplit(":", 1)[1], 16))
                except ValueError:
                    continue
    return ports


def _git_topology(repo: Path, runtime_worktree: Path | None = None) -> dict[str, Any]:
    if repo.is_symlink() or not (repo / ".git").exists():
        return {"present": False}
    head = _run_readonly_cmd(["/usr/bin/git", "-C", str(repo), "rev-parse", "--short=8", "HEAD"], timeout=5)
    full_head = _run_readonly_cmd(["/usr/bin/git", "-C", str(repo), "rev-parse", "HEAD"], timeout=5)
    branch = _run_readonly_cmd(["/usr/bin/git", "-C", str(repo), "branch", "--show-current"], timeout=5)
    porcelain = _run_readonly_cmd(["/usr/bin/git", "-C", str(repo), "status", "--porcelain"], timeout=5)
    counts = _run_readonly_cmd(
        ["/usr/bin/git", "-C", str(repo), "rev-list", "--left-right", "--count", "HEAD...origin/main"],
        timeout=5,
    )
    ahead, behind = None, None
    if counts["ok"]:
        parts = counts["stdout"].strip().split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            ahead, behind = int(parts[0]), int(parts[1])
    tracked_dirty = 0
    untracked = 0
    if porcelain["ok"]:
        for ln in porcelain["stdout"].splitlines():
            if not ln.strip():
                continue
            if ln.startswith("??"):
                untracked += 1
            else:
                tracked_dirty += 1
    runtime_head = None
    if runtime_worktree is not None and not runtime_worktree.is_symlink() and runtime_worktree.is_dir():
        rt = _run_readonly_cmd(["/usr/bin/git", "-C", str(runtime_worktree), "rev-parse", "--short=8", "HEAD"], timeout=5)
        if rt["ok"]:
            runtime_head = rt["stdout"].strip() or None
    head_short = head["stdout"].strip() if head["ok"] else None
    return {
        "present": True,
        "branch": branch["stdout"].strip() or "DETACHED" if branch["ok"] else None,
        "head": head_short,
        "head_full": full_head["stdout"].strip() if full_head["ok"] else None,
        "ahead_origin_main": ahead,
        "behind_origin_main": behind,
        "tracked_dirty_count": tracked_dirty,
        "untracked_count": untracked,
        "runtime_worktree_head": runtime_head,
        "runtime_matches_checkout": (runtime_head == head_short) if (runtime_head and head_short) else None,
    }


def _check(
    check_id: str,
    pillar: str,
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
        "pillar": pillar,
        "title": title,
        "expected": expected,
        "observed": redact_sensitive_text(observed),
        "verdict": verdict,
        "epistemic_label": epistemic_label,
        "severity": severity,
        "evidence_paths": list(evidence_paths or []),
        "details": redact_structure(details or {}),
    }


def _eval_oracle(
    o_root: Path,
    projects_root: Path,
    *,
    offline: bool,
    deep: bool,
    listening_ports: set[int],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    if o_root.is_symlink() or not o_root.is_dir():
        checks.append(_check(
            "oracle.checkout_present", "oracle", "Oracle checkout available",
            expected=f"Regular directory at {o_root}",
            observed="absent or symlinked",
            verdict="inconclusive", epistemic_label="unknown",
        ))
        return checks, {"present": False}

    charter_path = _external_subpath(o_root, "state", "charter.json")
    events_path = _external_subpath(o_root, "state", "events.jsonl")
    has_harness = (o_root / "oracle_harness" / "__main__.py").is_file()
    summary_meta: dict[str, Any] = {"present": True}

    if has_harness:
        val = _run_readonly_cmd(
            [sys.executable, "-B", "-m", "oracle_harness", "validate"],
            cwd=o_root,
            extra_env={"PYTHONPATH": str(o_root)},
        )
        val_json = None
        if val["stdout"].strip():
            try:
                val_json = json.loads(val["stdout"])
            except json.JSONDecodeError:
                val_json = None
        is_valid = bool(val["ok"] and isinstance(val_json, dict) and val_json.get("valid") is True)
        mem_status = ((val_json or {}).get("memory_index") or {}).get("status") if isinstance(val_json, dict) else None
        verdict = "pass" if (is_valid and mem_status in ("current", None)) else ("warn" if is_valid else "fail")
        obs = (
            f"valid={is_valid}, events={(val_json or {}).get('event_count')}, "
            f"charter_sha256={str((val_json or {}).get('charter_sha256', ''))[:12]}, memory_index={mem_status}"
            if isinstance(val_json, dict)
            else f"validate failed (rc={val['returncode']}): {val['stderr'][:180] or val['stdout'][:180]}"
        )
        summary_meta["validate"] = val_json
        checks.append(_check(
            "oracle.charter_and_ledger", "oracle", "Charter & event-v2 ledger integrity",
            expected="oracle_harness validate exits 0 with valid=true and current memory index",
            observed=obs,
            verdict=verdict,
            severity="critical" if verdict == "fail" else "normal",
            evidence_paths=[str(charter_path), str(events_path)],
            details=val_json if isinstance(val_json, dict) else {"stderr": val["stderr"][:300]},
        ))
    else:
        charter = _read_regular_json(charter_path)
        events_txt = _read_regular_text(events_path, max_bytes=4 * 1024 * 1024)
        ev_lines = [ln for ln in (events_txt or "").splitlines() if ln.strip()]
        ok = isinstance(charter, dict) and bool(ev_lines)
        checks.append(_check(
            "oracle.charter_and_ledger", "oracle", "Charter & event-v2 ledger integrity (structural fixture)",
            expected="Valid charter.json and non-empty events.jsonl",
            observed=f"charter_loaded={isinstance(charter, dict)}, event_rows={len(ev_lines)}",
            verdict="pass" if ok else "fail",
            severity="critical" if not ok else "normal",
            evidence_paths=[str(charter_path), str(events_path)],
        ))

    brief_script = o_root / "scripts" / "oracle-brief"
    if brief_script.is_file() and not brief_script.is_symlink() and os.access(brief_script, os.X_OK):
        br = _run_readonly_cmd([str(brief_script)], cwd=o_root, extra_env={"PYTHONPATH": str(o_root)})
        raw_len = len(br["stdout"].encode("utf-8"))
        br_json = None
        try:
            br_json = json.loads(br["stdout"]) if br["stdout"].strip() else None
        except json.JSONDecodeError:
            br_json = None
        tip = (br_json or {}).get("authoritative_tip") or {}
        risks = ((br_json or {}).get("unresolved_risk_locators") or {}).get("count")
        ok = bool(br["ok"] and isinstance(br_json, dict) and raw_len <= 12000 and br_json.get("authority_effect") == "none_evidence_only")
        summary_meta["scope_version"] = tip.get("scope_version")
        summary_meta["unresolved_risks"] = risks
        checks.append(_check(
            "oracle.continuity_brief", "oracle", "Bounded continuity brief (Rule 11)",
            expected="scripts/oracle-brief exits 0, <= 12,000 bytes, authority_effect=none_evidence_only",
            observed=(
                f"bytes={raw_len}, scope={tip.get('scope_version')}, events={tip.get('event_count')}, unresolved_risks={risks}"
                if isinstance(br_json, dict) else f"failed (rc={br['returncode']})"
            ),
            verdict="pass" if ok else "fail",
            epistemic_label="synthesized" if ok else "observed",
            evidence_paths=[str(brief_script), str(events_path)],
            details={"bytes": raw_len, "scope_version": tip.get("scope_version"), "unresolved_risks": risks},
        ))

    claude_settings = _read_regular_json(o_root / ".claude" / "settings.json")
    deny_list = ((claude_settings or {}).get("permissions") or {}).get("deny") if isinstance(claude_settings, dict) else None
    has_rh_deny = isinstance(deny_list, list) and "mcp__robinhood__*" in deny_list
    checks.append(_check(
        "oracle.robinhood_mcp_deny", "oracle", "Rule 26 Robinhood MCP denial boundary",
        expected=".claude/settings.json denies mcp__robinhood__* in oracle_system",
        observed=f"denied={has_rh_deny} (deny={deny_list})" if claude_settings is not None else ".claude/settings.json absent",
        verdict="pass" if has_rh_deny else ("warn" if claude_settings is None else "fail"),
        severity="high" if (claude_settings is not None and not has_rh_deny) else "normal",
        evidence_paths=[str(o_root / ".claude" / "settings.json")],
    ))

    topo = _git_topology(o_root, projects_root / "oracle_system_worktrees" / "runtime-main")
    summary_meta["git"] = topo
    dangling_claude: list[str] = []
    claude_skills_dir = o_root / ".claude" / "skills"
    if not claude_skills_dir.is_symlink() and claude_skills_dir.is_dir():
        for entry in sorted(claude_skills_dir.iterdir(), key=lambda p: p.name):
            if entry.is_symlink() and not entry.exists():
                dangling_claude.append(entry.name)
    oversight_v2_up = (8794 in listening_ports) if not offline else None
    topo_warnings: list[str] = []
    if topo.get("present"):
        if topo.get("runtime_matches_checkout") is False:
            topo_warnings.append(f"checkout({topo.get('head')}) != runtime-main({topo.get('runtime_worktree_head')})")
        if (topo.get("ahead_origin_main") or 0) > 0 or (topo.get("behind_origin_main") or 0) > 0:
            topo_warnings.append(f"ahead={topo.get('ahead_origin_main')}, behind={topo.get('behind_origin_main')} vs origin/main")
        if (topo.get("tracked_dirty_count") or 0) > 0:
            topo_warnings.append(f"tracked_dirty={topo.get('tracked_dirty_count')}")
    if dangling_claude:
        topo_warnings.append(f"dangling .claude/skills symlinks: {dangling_claude}")
    if not offline and not oversight_v2_up:
        topo_warnings.append("unified Oversight v2 :8794 not listening")
    checks.append(_check(
        "oracle.topology_and_surfaces", "oracle", "Oracle 3-way revision topology, unified :8794 surface & skill links",
        expected="Checkout aligned with runtime-main & origin/main, unified :8794 listening, zero dangling symlinks",
        observed=(
            f"head={topo.get('head')}, runtime_main={topo.get('runtime_worktree_head')}, "
            f":8794={oversight_v2_up}; notes={'; '.join(topo_warnings) or 'clean'}"
        ),
        verdict="warn" if topo_warnings else "pass",
        evidence_paths=[str(o_root)],
        details={
            "git": topo,
            "dangling_claude_skills": dangling_claude,
            "port_8794_listening": oversight_v2_up,
            "retired_legacy_ports_ignored": [8765, 8790],
        },
    ))

    if deep and has_harness:
        mev = _run_readonly_cmd(
            [sys.executable, "-B", "-m", "oracle_harness", "memory-eval"],
            cwd=o_root,
            timeout=45,
            extra_env={"PYTHONPATH": str(o_root)},
        )
        mev_json = None
        try:
            mev_json = json.loads(mev["stdout"]) if mev["stdout"].strip() else None
        except json.JSONDecodeError:
            mev_json = None
        passed = bool(mev["ok"] and isinstance(mev_json, dict) and mev_json.get("passed") is True)
        checks.append(_check(
            "oracle.deep_memory_eval", "oracle", "Deterministic FTS memory evaluation suite",
            expected="oracle_harness memory-eval exits 0 with passed=true",
            observed=f"passed={passed}, summary={(mev_json or {}).get('summary') or mev['returncode']}",
            verdict="pass" if passed else "fail",
            evidence_paths=[str(o_root / "oracle_harness" / "evaluation.py")],
        ))

    return checks, summary_meta


def _verify_blind_queue(path: Path) -> tuple[bool, int, str]:
    if path.is_symlink():
        return False, 0, "symlinked backtest_queue.jsonl refused"
    if not path.exists():
        return True, 0, "absent (0 queued specs)"
    text = _read_regular_text(path, max_bytes=8 * 1024 * 1024)
    if text is None:
        return False, 0, "unreadable or oversized backtest_queue.jsonl"
    if text and not text.endswith("\n"):
        return False, 0, "truncated final JSONL line"
    expected_prev = GENESIS_SHA256
    count = 0
    for idx, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            return False, count, f"malformed JSON at line {idx}: {exc}"
        if not isinstance(row, dict):
            return False, count, f"non-object row at line {idx}"
        extra = set(row) - ALLOWED_BLIND_SPEC_KEYS
        if extra:
            return False, count, f"forbidden blind-firewall keys at line {idx}: {sorted(extra)}"
        if row.get("prev_sha256") != expected_prev:
            return False, count, f"broken prev_sha256 chain at line {idx}"
        serialized = json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        for frag in FORBIDDEN_BLIND_FRAGMENTS:
            if frag in serialized:
                return False, count, f"lab path fragment {frag!r} leaked at line {idx}"
        body_no_spec_sha = {k: v for k, v in row.items() if k not in ("spec_sha256", "prev_sha256")}
        computed_spec_sha = hashlib.sha256(
            json.dumps(body_no_spec_sha, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
        ).hexdigest()
        if row.get("spec_sha256") != computed_spec_sha:
            return False, count, f"spec_sha256 mismatch at line {idx}"
        expected_prev = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        count += 1
    return True, count, f"verified {count} hash-chained blind spec(s)"


def _eval_hourglass(
    hourglass_root: Path,
    projects_root: Path,
    *,
    deep: bool,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    if hourglass_root.is_symlink() or not hourglass_root.is_dir():
        checks.append(_check(
            "hourglass.checkout_present", "hourglass", "Standalone Hourglass checkout available",
            expected=f"Regular directory at {hourglass_root}",
            observed="absent or symlinked",
            verdict="inconclusive", epistemic_label="unknown",
        ))
        return checks, {"present": False}

    hg_store = _external_subpath(hourglass_root, "state", "hourglass")
    derived_dir = _external_subpath(hourglass_root, "state", "derived")
    kill_switch = hg_store / "KILL_SWITCH"
    ks_active = kill_switch.exists() or kill_switch.is_symlink()
    mandate_path = hg_store / "capital_mandate.json"
    mandate = _read_regular_json(mandate_path)
    computed_mandate_sha = None
    declared_mandate_sha = None
    if isinstance(mandate, dict):
        declared_mandate_sha = mandate.get("mandate_sha256")
        body = {k: v for k, v in mandate.items() if k != "mandate_sha256"}
        computed_mandate_sha = hashlib.sha256(
            json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
        ).hexdigest()
    mandate_ok = (
        not ks_active
        and computed_mandate_sha == RATIFIED_MANDATE_SHA256
        and declared_mandate_sha == RATIFIED_MANDATE_SHA256
    )
    checks.append(_check(
        "hourglass.mandate_and_kill_switch", "hourglass", "KILL_SWITCH & ratified SCOPE-v1.6 capital mandate pin",
        expected=f"KILL_SWITCH absent and canonical mandate_sha256 == {RATIFIED_MANDATE_SHA256[:16]}...",
        observed=(
            f"kill_switch_active={ks_active}, computed_sha256={str(computed_mandate_sha)[:16]}..., "
            f"declared_sha256={str(declared_mandate_sha)[:16]}..."
        ),
        verdict="pass" if mandate_ok else "fail",
        severity="critical" if not mandate_ok else "normal",
        evidence_paths=[str(mandate_path), str(kill_switch)],
        details={
            "kill_switch_active": ks_active,
            "computed_mandate_sha256": computed_mandate_sha,
            "declared_mandate_sha256": declared_mandate_sha,
            "expected_mandate_sha256": RATIFIED_MANDATE_SHA256,
        },
    ))

    eng_sha = _sha256_regular_file(hourglass_root / "hourglass" / "engine.py")
    grd_sha = _sha256_regular_file(hourglass_root / "hourglass" / "guard.py")
    pins_ok = (eng_sha == PINNED_ENGINE_SHA256 and grd_sha == PINNED_GUARD_SHA256)
    checks.append(_check(
        "hourglass.ring0_pins", "hourglass", "Ring-0 engine.py & guard.py SHA-256 pins",
        expected=f"engine={PINNED_ENGINE_SHA256[:12]}..., guard={PINNED_GUARD_SHA256[:12]}...",
        observed=f"engine={str(eng_sha)[:12]}..., guard={str(grd_sha)[:12]}...",
        verdict="pass" if pins_ok else "fail",
        severity="critical" if not pins_ok else "normal",
        evidence_paths=[str(hourglass_root / "hourglass" / "engine.py"), str(hourglass_root / "hourglass" / "guard.py")],
    ))

    monitor_path = derived_dir / "hourglass_monitor.json"
    monitor = _read_regular_json(monitor_path)
    summary_meta: dict[str, Any] = {"present": True, "kill_switch_active": ks_active, "mandate_ok": mandate_ok}
    if isinstance(monitor, dict):
        verdict_raw = str(monitor.get("verdict") or "UNKNOWN")
        action_reasons = [redact_sensitive_text(str(r)) for r in (monitor.get("action_reasons") or [])]
        watch_reasons = [redact_sensitive_text(str(r)) for r in (monitor.get("watch_reasons") or [])]
        preflight = monitor.get("preflight") if isinstance(monitor.get("preflight"), dict) else {}
        launcher = (monitor.get("launcher") or {}).get("commands") if isinstance(monitor.get("launcher"), dict) else {}
        services = [
            {
                "id": s.get("id"),
                "status": s.get("status"),
                "today_passed": s.get("today_passed"),
                "today_failed": s.get("today_failed"),
            }
            for s in (monitor.get("services") or [])
            if isinstance(s, dict)
        ]
        critical_tokens = (
            "MISSING_S1_BROKER_STOP",
            "RECONCILIATION_REQUIRED",
            "OPTION_CLOSE_UNFILLED",
            "LAUNCHER_FAILED",
            "KILL_SWITCH",
        )
        has_critical = any(any(tok in reason for tok in critical_tokens) for reason in action_reasons)
        launcher_ok = (
            isinstance(launcher, dict)
            and launcher.get("market-tick") == "loaded"
            and launcher.get("eod-reconcile") == "loaded"
        )
        preflight_ok = preflight.get("passed") is True and preflight.get("passed_gates") == 8
        if has_critical or not launcher_ok or not preflight_ok or verdict_raw in ("CRITICAL", "HALTED", "ACTION_REQUIRED"):
            mon_verdict = "fail" if (has_critical or not launcher_ok or not preflight_ok or action_reasons) else "warn"
        elif watch_reasons or verdict_raw not in ("HEALTHY", "ALL_CLEAR"):
            mon_verdict = "warn"
        else:
            mon_verdict = "pass"
        summary_meta["monitor_verdict"] = verdict_raw
        summary_meta["action_reasons"] = action_reasons
        checks.append(_check(
            "hourglass.monitor_and_reconciliation", "hourglass", "Monitor verdict, launchers, S1 stops & reconciliation",
            expected="verdict=HEALTHY, launchers loaded, preflight 8/8, zero S1-stop or order-reconciliation alerts",
            observed=(
                f"verdict={verdict_raw}, generated_at={monitor.get('generated_at')}, "
                f"preflight={preflight.get('passed_gates')}/{preflight.get('total_gates')}, "
                f"action_reasons={action_reasons}, watch_reasons={watch_reasons}"
            ),
            verdict=mon_verdict,
            severity="critical" if mon_verdict == "fail" else "normal",
            evidence_paths=[str(monitor_path)],
            details={
                "generated_at": monitor.get("generated_at"),
                "monitor_verdict": verdict_raw,
                "action_reasons": action_reasons,
                "watch_reasons": watch_reasons,
                "launcher_commands": launcher,
                "preflight": preflight,
                "services": services,
            },
        ))
    else:
        checks.append(_check(
            "hourglass.monitor_and_reconciliation", "hourglass", "Monitor verdict, launchers, S1 stops & reconciliation",
            expected="Readable state/derived/hourglass_monitor.json",
            observed="hourglass_monitor.json absent or unreadable",
            verdict="inconclusive", epistemic_label="unknown",
            evidence_paths=[str(monitor_path)],
        ))

    q_ok, q_count, q_msg = _verify_blind_queue(hg_store / "backtest_queue.jsonl")
    checks.append(_check(
        "hourglass.blind_backtest_queue", "hourglass", "Blind firewall backtest_queue.jsonl chain",
        expected="Valid hash chain with hourglass-backtest-spec/v1 keys only and zero lab/theory leaks",
        observed=q_msg,
        verdict="pass" if q_ok else "fail",
        severity="high" if not q_ok else "normal",
        evidence_paths=[str(hg_store / "backtest_queue.jsonl")],
        details={"queued_specs": q_count},
    ))

    topo = _git_topology(hourglass_root, projects_root / "hourglass_worktrees" / "runtime-main")
    summary_meta["git"] = topo
    hg_notes: list[str] = []
    if topo.get("present"):
        if topo.get("runtime_matches_checkout") is False:
            hg_notes.append(f"checkout({topo.get('head')}) != runtime-main({topo.get('runtime_worktree_head')})")
        if (topo.get("ahead_origin_main") or 0) > 0 or (topo.get("behind_origin_main") or 0) > 0:
            hg_notes.append(f"ahead={topo.get('ahead_origin_main')}, behind={topo.get('behind_origin_main')} vs origin/main")
        if (topo.get("tracked_dirty_count") or 0) > 0:
            hg_notes.append(f"tracked_dirty={topo.get('tracked_dirty_count')}")
    checks.append(_check(
        "hourglass.topology", "hourglass", "Hourglass checkout vs runtime-main & origin/main topology",
        expected="Checkout aligned with runtime-main and origin/main",
        observed=f"head={topo.get('head')}, runtime_main={topo.get('runtime_worktree_head')}; notes={'; '.join(hg_notes) or 'clean'}",
        verdict="warn" if hg_notes else "pass",
        evidence_paths=[str(hourglass_root)],
        details=topo,
    ))

    if deep:
        venv_py = hourglass_root / ".venv" / "bin" / "python"
        py_bin = str(venv_py) if venv_py.is_file() else sys.executable
        pol = _run_readonly_cmd([py_bin, "-B", "-m", "unittest", "hourglass/tests/test_hourglass_policy.py"], cwd=hourglass_root, timeout=45)
        pre = _run_readonly_cmd([py_bin, "-B", "-m", "hourglass.preflight_week1"], cwd=hourglass_root, timeout=60)
        both_ok = pol["ok"] and pre["ok"]
        checks.append(_check(
            "hourglass.deep_preflight_and_policy", "hourglass", "Live execution of Ring-0 policy unittest & preflight_week1",
            expected="test_hourglass_policy and preflight_week1 both exit 0",
            observed=f"policy_rc={pol['returncode']}, preflight_rc={pre['returncode']}",
            verdict="pass" if both_ok else "fail",
            severity="critical" if not both_ok else "normal",
            evidence_paths=[str(hourglass_root / "hourglass" / "preflight_week1.py")],
        ))

    return checks, summary_meta


def _eval_lab(
    lab_root: Path,
    projects_root: Path,
    *,
    offline: bool,
    deep: bool,
    listening_ports: set[int],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    if lab_root.is_symlink() or not lab_root.is_dir():
        checks.append(_check(
            "lab.checkout_present", "lab", "Research Lab (a_bgt_rsi) checkout available",
            expected=f"Regular directory at {lab_root}",
            observed="absent or symlinked",
            verdict="inconclusive", epistemic_label="unknown",
        ))
        return checks, {"present": False}

    summary_meta: dict[str, Any] = {"present": True}
    deploy_cfg = _read_regular_json(lab_root / "config" / "model_deployment.json")
    cfg_model = deploy_cfg.get("model") if isinstance(deploy_cfg, dict) else None
    cfg_ctx = deploy_cfg.get("context_length") if isinstance(deploy_cfg, dict) else None
    resident_state = _read_regular_json(lab_root / "run_state" / "flash_resident.json")

    if offline:
        checks.append(_check(
            "lab.resident_model", "lab", "Resident local model (:30080) & deployment config",
            expected="Valid config/model_deployment.json (live :30080 probe skipped in --offline)",
            observed=f"configured_model={cfg_model}, context_length={cfg_ctx}",
            verdict="pass" if cfg_model else "fail",
            evidence_paths=[str(lab_root / "config" / "model_deployment.json")],
        ))
    else:
        probe = _probe_loopback_http("http://127.0.0.1:30080/v1/models")
        models_data = ((probe.get("json") or {}).get("data") or []) if isinstance(probe.get("json"), dict) else []
        live_model = models_data[0].get("id") if (models_data and isinstance(models_data[0], dict)) else None
        live_ctx = models_data[0].get("max_model_len") if (models_data and isinstance(models_data[0], dict)) else None
        summary_meta["live_model"] = live_model
        if not probe["reachable"] or probe["status_code"] != 200 or not live_model:
            verdict = "fail"
        elif cfg_model and live_model != cfg_model:
            verdict = "warn"
        else:
            verdict = "pass"
        checks.append(_check(
            "lab.resident_model", "lab", "Resident local model (:30080/v1/models) vs deployment config",
            expected=f":30080/v1/models HTTP 200 serving {cfg_model or 'configured resident model'}",
            observed=f"http={probe['status_code']}, live_model={live_model} (ctx={live_ctx}), config_model={cfg_model} (ctx={cfg_ctx})",
            verdict=verdict,
            severity="high" if verdict == "fail" else "normal",
            evidence_paths=[str(lab_root / "config" / "model_deployment.json"), str(lab_root / "run_state" / "flash_resident.json")],
            details={
                "live_model": live_model,
                "live_max_model_len": live_ctx,
                "configured_model": cfg_model,
                "configured_context_length": cfg_ctx,
                "resident_updated_at": (resident_state or {}).get("updated_at") if isinstance(resident_state, dict) else None,
            },
        ))

    run_state = lab_root / "run_state"
    pause_files: list[str] = []
    if not run_state.is_symlink() and run_state.is_dir():
        pause_files = sorted(
            p.name for p in run_state.iterdir()
            if p.name.startswith("pause") and not _is_secret_filename(p)
        )
    rev_unavail_path = run_state / "review_unavailable.json"
    rev_unavail = _read_regular_json(rev_unavail_path) if rev_unavail_path.is_file() else None
    holds: list[str] = []
    if pause_files:
        holds.append(f"pauses={pause_files}")
    if rev_unavail is not None:
        holds.append("review_unavailable.json active (Rule 8 subscription hold; zero paid-API fallback)")
    checks.append(_check(
        "lab.pauses_and_quota_holds", "lab", "Pause flags & Rule 8 frontier review quota posture",
        expected="No unacknowledged pause_* files or review_unavailable.json quota hold",
        observed="; ".join(holds) if holds else "zero pause_* files; review_unavailable.json absent",
        verdict="warn" if holds else "pass",
        evidence_paths=[str(run_state)],
        details={"pause_files": pause_files, "review_unavailable": rev_unavail},
    ))

    focus = _read_regular_json(run_state / "active_research_focus.json")
    venv_py = lab_root / ".venv-chroma" / "bin" / "python"
    conv_json = None
    port_json = None
    if venv_py.is_file() and (lab_root / "orchestrator").is_dir():
        c_res = _run_readonly_cmd([str(venv_py), "-B", "-m", "orchestrator.conviction", "policy"], cwd=lab_root, timeout=15)
        p_res = _run_readonly_cmd([str(venv_py), "-B", "-m", "tools.research_portfolio", "status"], cwd=lab_root, timeout=15)
        try:
            conv_json = json.loads(c_res["stdout"]) if c_res["ok"] and c_res["stdout"].strip() else None
        except json.JSONDecodeError:
            conv_json = None
        try:
            port_json = json.loads(p_res["stdout"]) if p_res["ok"] and p_res["stdout"].strip() else None
        except json.JSONDecodeError:
            port_json = None
    focus_sha = (focus or {}).get("receipt_sha256") if isinstance(focus, dict) else None
    conv_policy = (conv_json or {}).get("policy") if isinstance(conv_json, dict) and isinstance(conv_json.get("policy"), dict) else conv_json
    floor = (conv_policy or {}).get("floor") if isinstance(conv_policy, dict) else None
    checks.append(_check(
        "lab.focus_and_portfolio", "lab", "Active research focus, conviction kill policy & 3-bucket portfolio",
        expected="Active focus pointer or valid conviction/portfolio status",
        observed=(
            f"focus_receipt={str(focus_sha)[:12] if focus_sha else 'none'}, "
            f"conviction_floor={floor}, portfolio_loaded={isinstance(port_json, dict)}"
        ),
        verdict="pass" if (focus_sha or isinstance(conv_json, dict)) else "warn",
        evidence_paths=[str(run_state / "active_research_focus.json"), str(lab_root / "config" / "conviction_policy.json")],
        details={"focus": focus, "conviction_policy": conv_json, "portfolio_status": port_json},
    ))

    ov2_rel = (projects_root / "oversight_v2_releases" / "current").resolve().name if (projects_root / "oversight_v2_releases" / "current").exists() else None
    app_rev = None
    dash_rel = None
    if not offline:
        ov2_8794 = _probe_loopback_http("http://127.0.0.1:8794/")
        ov2_rel_probe = _probe_loopback_http("http://127.0.0.1:8794/api/release")
        ov2_ok = bool((8794 in listening_ports) and ov2_8794["reachable"] and ov2_8794["status_code"] in (200, 401, 403))
        rel_json = ov2_rel_probe.get("json") if isinstance(ov2_rel_probe.get("json"), dict) else {}
        revs = rel_json.get("revisions") if isinstance(rel_json.get("revisions"), dict) else {}
        lab_rev_info = revs.get("lab") if isinstance(revs.get("lab"), dict) else {}
        if isinstance(lab_rev_info.get("pinned_commit"), str):
            app_rev = lab_rev_info["pinned_commit"][:8] or None
        if isinstance(rel_json.get("revision"), str):
            dash_rel = rel_json["revision"][:12] or None
        drifted_repos = [
            f"{repo}:{str((info or {}).get('pinned_commit', ''))[:8]}!={str((info or {}).get('workspace_head', ''))[:8]}"
            for repo, info in sorted(revs.items())
            if isinstance(info, dict)
            and info.get("parity") != "aligned"
            and info.get("pinned_commit") != info.get("workspace_head")
        ]
        rel_ok = bool(ov2_rel_probe["reachable"] and ov2_rel_probe["status_code"] == 200)
        if not ov2_ok:
            surf_verdict = "fail"
        elif not rel_ok or drifted_repos:
            surf_verdict = "warn"
        else:
            surf_verdict = "pass"
        checks.append(_check(
            "lab.surfaces_and_oversight", "lab", "Unified Oversight v2 (:8794) health & release parity (2-process topology)",
            expected="Unified Oversight v2 :8794 responsive with /api/release HTTP 200 and aligned release parity",
            observed=(
                f":8794={ov2_8794['status_code'] or (8794 in listening_ports)}, "
                f"/api/release={ov2_rel_probe['status_code']} (rel={str(ov2_rel)[:12]}, lab_pin={app_rev}), "
                f"drifted={drifted_repos}"
            ),
            verdict=surf_verdict,
            evidence_paths=[str(projects_root / "oversight_v2_releases")],
            details={
                "oversight_v2_status": ov2_8794["status_code"],
                "oversight_v2_listening": 8794 in listening_ports,
                "oversight_v2_release": ov2_rel,
                "release_api_status": ov2_rel_probe["status_code"],
                "drifted_repos": drifted_repos,
                "retired_legacy_surfaces_ignored": [5173, 8700, 8792],
                "legacy_8000_8001_note": "intentionally_down_under_single_resident",
            },
        ))

    topo = _git_topology(lab_root)
    summary_meta["git"] = topo
    lab_notes: list[str] = []
    if topo.get("present"):
        if (topo.get("ahead_origin_main") or 0) > 0 or (topo.get("behind_origin_main") or 0) > 0:
            lab_notes.append(f"ahead={topo.get('ahead_origin_main')}, behind={topo.get('behind_origin_main')} vs origin/main")
        if (topo.get("tracked_dirty_count") or 0) > 0:
            lab_notes.append(f"tracked_dirty={topo.get('tracked_dirty_count')}")
        if app_rev and topo.get("head") and app_rev != topo.get("head"):
            lab_notes.append(f"checkout({topo.get('head')}) != :8794 pinned lab revision({app_rev})")
    checks.append(_check(
        "lab.topology", "lab", "Lab checkout vs origin/main & deployed apparatus revision",
        expected="Checkout clean and aligned with origin/main and deployed apparatus revision",
        observed=f"head={topo.get('head')}, deployed_app_rev={app_rev}; notes={'; '.join(lab_notes) or 'clean'}",
        verdict="warn" if lab_notes else "pass",
        evidence_paths=[str(lab_root)],
        details={**topo, "deployed_apparatus_revision": app_rev, "dashboard_release": dash_rel},
    ))

    if deep and (lab_root / "tools" / "arch_layers.py").is_file():
        al = _run_readonly_cmd([sys.executable, "-B", "tools/arch_layers.py", "check"], cwd=lab_root, timeout=30)
        checks.append(_check(
            "lab.deep_arch_layers", "lab", "D-097 downward import-layer architecture check",
            expected="tools/arch_layers.py check exits 0",
            observed=al["stdout"].strip()[:160] or f"rc={al['returncode']}",
            verdict="pass" if al["ok"] else "fail",
            evidence_paths=[str(lab_root / "tools" / "arch_layers.py")],
        ))

    return checks, summary_meta


def _eval_agent_skills(
    agent_root: Path,
    lab_root: Path,
    home_dir: Path,
    *,
    offline: bool,
    deep: bool,
    oracle_root: Path,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    if agent_root.is_symlink() or not agent_root.is_dir():
        checks.append(_check(
            "skills.checkout_present", "agent_skills", "Agent System (gt_agent_skill_stack) checkout available",
            expected=f"Regular directory at {agent_root}",
            observed="absent or symlinked",
            verdict="inconclusive", epistemic_label="unknown",
        ))
        return checks, {"present": False}

    summary_meta: dict[str, Any] = {"present": True}
    skills_dir = agent_root / ".agents" / "skills"
    canonical_skills: dict[str, dict[str, str]] = {}
    if not skills_dir.is_symlink() and skills_dir.is_dir():
        for child in sorted(skills_dir.iterdir(), key=lambda p: p.name):
            if child.is_dir() and not child.is_symlink() and (child / "SKILL.md").is_file():
                txt = _read_regular_text(child / "SKILL.md") or ""
                fm: dict[str, str] = {}
                lines = txt.splitlines()
                if lines and lines[0].strip() == "---":
                    for ln in lines[1:30]:
                        if ln.strip() == "---":
                            break
                        if ":" in ln:
                            k, _, v = ln.partition(":")
                            fm[k.strip()] = v.strip()
                canonical_skills[child.name] = fm
    summary_meta["canonical_skills"] = sorted(canonical_skills)

    vpb_script = agent_root / "scripts" / "verify_pack_boundary.py"
    if vpb_script.is_file():
        vpb = _run_readonly_cmd([sys.executable, "-B", str(vpb_script), "--repo-root", str(agent_root)], cwd=agent_root)
        vpb_json = None
        try:
            vpb_json = json.loads(vpb["stdout"]) if vpb["stdout"].strip() else None
        except json.JSONDecodeError:
            vpb_json = None
        vpb_ok = bool(vpb["ok"] and isinstance(vpb_json, dict) and vpb_json.get("ok") is True)
        checks.append(_check(
            "skills.pack_boundary", "agent_skills", "Skill pack manifest & Layer-A/B boundary verification",
            expected="verify_pack_boundary.py exits 0 with ok=true and locked 3-skill runtime-safe core",
            observed=(
                f"ok={vpb_ok}, total_skills={(vpb_json or {}).get('total_skills')}, "
                f"manifested={(vpb_json or {}).get('manifested_skills')}, excluded_dev_core={(vpb_json or {}).get('excluded_dev_core')}"
                if isinstance(vpb_json, dict) else f"failed: {vpb['stdout'][:180]} {vpb['stderr'][:180]}"
            ),
            verdict="pass" if vpb_ok else "fail",
            severity="high" if not vpb_ok else "normal",
            evidence_paths=[str(vpb_script), str(agent_root / "BOUNDARY.md"), str(agent_root / ".agents" / "PACKS.md")],
            details=vpb_json if isinstance(vpb_json, dict) else {},
        ))

    doc_script = agent_root / "scripts" / "check_doc_skill_counts.py"
    if doc_script.is_file():
        dsc = _run_readonly_cmd([sys.executable, "-B", str(doc_script)], cwd=agent_root)
        checks.append(_check(
            "skills.doc_counts", "agent_skills", "Skill documentation & layer-table drift guard",
            expected="check_doc_skill_counts.py exits 0 (AGENTS.md, BOUNDARY.md, README.md, plan.md consistent)",
            observed="OK" if dsc["ok"] else dsc["stdout"].strip()[-220:],
            verdict="pass" if dsc["ok"] else "fail",
            evidence_paths=[str(doc_script), str(agent_root / "AGENTS.md")],
        ))

    pi_dir = home_dir / ".pi" / "agent" / "skills"
    pi_violations: list[str] = []
    pi_installed: list[str] = []
    if pi_dir.is_dir() and not pi_dir.is_symlink():
        for entry in sorted(pi_dir.iterdir(), key=lambda p: p.name):
            if not (entry.is_dir() or entry.is_symlink()):
                continue
            if entry.is_symlink() and not entry.exists():
                pi_violations.append(f"{entry.name} (dangling)")
                continue
            target_md = entry.resolve() / "SKILL.md"
            txt = _read_regular_text(target_md) if target_md.is_file() else None
            if not txt or not re.search(r"^runtime-safe:\s*true\s*$", txt, re.MULTILINE):
                pi_violations.append(entry.name)
            else:
                pi_installed.append(entry.name)
    checks.append(_check(
        "skills.pi_runtime_firewall", "agent_skills", "Pi runtime-safe skill firewall (BOUNDARY.md)",
        expected="~/.pi/agent/skills absent or contains exclusively runtime-safe: true skills",
        observed=(
            f"violations={pi_violations}" if pi_violations
            else (f"intact ({len(pi_installed)} runtime-safe skills)" if pi_dir.exists() else "vacuously intact (~/.pi/agent/skills absent)")
        ),
        verdict="fail" if pi_violations else "pass",
        severity="critical" if pi_violations else "normal",
        evidence_paths=[str(pi_dir), str(agent_root / "BOUNDARY.md")],
        details={"installed": pi_installed, "violations": pi_violations},
    ))

    dev_targets: list[tuple[str, Path]] = [
        ("argon", home_dir / ".gemini" / "config" / "skills"),
        ("claude-code", home_dir / ".claude" / "skills"),
        ("codex", home_dir / ".codex" / "skills"),
    ]
    if not lab_root.is_symlink() and lab_root.is_dir():
        dev_targets.append(("a_bgt_rsi", lab_root / ".agents" / "skills"))

    drift_notes: list[str] = []
    target_report: dict[str, Any] = {}
    expected_names = set(canonical_skills)
    for label, tdir in dev_targets:
        if not tdir.exists():
            target_report[label] = {"present": False}
            drift_notes.append(f"{label} target dir absent")
            continue
        present_names: set[str] = set()
        dangling: list[str] = []
        for entry in sorted(tdir.iterdir(), key=lambda p: p.name):
            if entry.is_symlink() and not entry.exists():
                dangling.append(entry.name)
            elif entry.is_dir() or entry.is_symlink():
                present_names.add(entry.name)
        missing = sorted(expected_names - present_names)
        target_report[label] = {"present": True, "missing_canonical": missing, "dangling": dangling}
        if missing:
            drift_notes.append(f"{label} missing {missing}")
        if dangling:
            drift_notes.append(f"{label} dangling {dangling}")

    checks.append(_check(
        "skills.harness_symlink_parity", "agent_skills", "Cross-harness skill symlink parity (argon, claude-code, codex, lab)",
        expected=f"All {len(expected_names)} canonical skills linked with zero dangling symlinks across dev harnesses",
        observed="; ".join(drift_notes) if drift_notes else f"all {len(expected_names)} canonical skills synced across {len(dev_targets)} targets",
        verdict="warn" if drift_notes else "pass",
        evidence_paths=[str(skills_dir)],
        details=target_report,
    ))

    if not offline:
        brain = _probe_loopback_http("http://127.0.0.1:5180/api/summary?inbox_limit=5", max_bytes=2 * 1024 * 1024)
        b_json = brain.get("json") if isinstance(brain.get("json"), dict) else {}
        b_ok = bool(brain["reachable"] and brain["status_code"] == 200 and b_json.get("schema_version") == 2)
        checks.append(_check(
            "skills.brain_server", "agent_skills", "Dev-time Brain server (:5180/api/summary)",
            expected="HTTP 200 on 127.0.0.1:5180/api/summary with schema_version=2",
            observed=f"http={brain['status_code']}, schema_version={b_json.get('schema_version')}, generated_at={b_json.get('generated_at')}",
            verdict="pass" if b_ok else "warn",
            evidence_paths=[str(agent_root / "scripts" / "brain_server.py")],
        ))

    if deep:
        qa_script = agent_root / "design" / "scripts" / "qa_gate.py"
        brain_dashboard = agent_root / "memory" / "brain" / "view" / "dashboard.html"
        if qa_script.is_file() and brain_dashboard.is_file():
            qa = _run_readonly_cmd([sys.executable, "-B", str(qa_script), str(brain_dashboard)], cwd=agent_root, timeout=30)
            checks.append(_check(
                "skills.deep_ui_qa_gate", "agent_skills", "Canonical design/scripts/qa_gate.py check on Brain dashboard HTML",
                expected="qa_gate.py exits 0",
                observed=f"rc={qa['returncode']}",
                verdict="pass" if qa["ok"] else "fail",
                evidence_paths=[str(qa_script), str(brain_dashboard)],
            ))

    return checks, summary_meta


def _inspect_systemd_unit(unit: str) -> dict[str, str]:
    res = _run_readonly_cmd(
        [
            "/usr/bin/systemctl", "--user", "show", unit,
            "--property=LoadState,ActiveState,SubState,Result,ExecMainStatus,ExecMainExitTimestamp",
        ],
        timeout=8,
    )
    props: dict[str, str] = {}
    if res["ok"]:
        for ln in res["stdout"].splitlines():
            if "=" in ln:
                k, _, v = ln.partition("=")
                props[k.strip()] = redact_sensitive_text(v.strip())
    return props


def _eval_cross_system(
    o_root: Path,
    *,
    offline: bool,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    reg_path = _external_subpath(o_root, "state", "project_registry.json")
    reg = _read_regular_json(reg_path)
    if isinstance(reg, dict) and isinstance(reg.get("projects"), list):
        missing_roots = [
            p.get("project_id")
            for p in reg["projects"]
            if isinstance(p, dict) and (not Path(str(p.get("path", ""))).is_dir() or Path(str(p.get("path", ""))).is_symlink())
        ]
        checks.append(_check(
            "cross.project_registry", "cross_system", "Cross-project registry roots on disk",
            expected="All registered projects in state/project_registry.json resolve to regular directories",
            observed=f"registered={len(reg['projects'])}, missing={missing_roots}",
            verdict="warn" if missing_roots else "pass",
            evidence_paths=[str(reg_path)],
        ))

    if offline:
        checks.append(_check(
            "cross.systemd_units_and_timers", "cross_system", "User systemd daemons, oneshot timers & failed units",
            expected="Live user systemd bus inspection (skipped in --offline mode)",
            observed="skipped (--offline)",
            verdict="inconclusive", epistemic_label="unknown",
        ))
        return checks, {"offline": True}

    daemon_issues: list[str] = []
    daemon_states: dict[str, Any] = {}
    for unit in PERSISTENT_DAEMON_UNITS:
        st = _inspect_systemd_unit(unit)
        daemon_states[unit] = st
        if unit in OVERSIGHT_V2_UNIT_ALTERNATIVES:
            continue
        if st.get("LoadState") == "loaded" and st.get("ActiveState") != "active":
            daemon_issues.append(f"{unit}={st.get('ActiveState')}/{st.get('Result')}")

    ov2_states = [daemon_states.get(u, {}) for u in OVERSIGHT_V2_UNIT_ALTERNATIVES]
    ov2_loaded = [
        (u, daemon_states.get(u, {}))
        for u in OVERSIGHT_V2_UNIT_ALTERNATIVES
        if daemon_states.get(u, {}).get("LoadState") == "loaded"
    ]
    if ov2_loaded and not any(st.get("ActiveState") == "active" for st in ov2_states):
        daemon_issues.append(
            "oversight-v2="
            + ",".join(f"{u}:{st.get('ActiveState')}/{st.get('Result')}" for u, st in ov2_loaded)
        )

    oneshot_issues: list[str] = []
    oneshot_states: dict[str, Any] = {}
    for svc, tmr in ONESHOT_TIMER_PAIRS:
        s_st = _inspect_systemd_unit(svc)
        t_st = _inspect_systemd_unit(tmr)
        oneshot_states[svc] = {"service": s_st, "timer": t_st}
        if t_st.get("LoadState") == "loaded" and t_st.get("ActiveState") != "active":
            oneshot_issues.append(f"{tmr}={t_st.get('ActiveState')}")
        if s_st.get("LoadState") == "loaded" and s_st.get("Result") not in ("success", ""):
            oneshot_issues.append(f"{svc} Result={s_st.get('Result')} status={s_st.get('ExecMainStatus')}")

    rule21_violations: list[str] = []
    for forbidden_tmr in FORBIDDEN_UNISOLATED_TIMERS:
        f_st = _inspect_systemd_unit(forbidden_tmr)
        if f_st.get("ActiveState") == "active":
            rule21_violations.append(forbidden_tmr)

    failed_cmd = _run_readonly_cmd(
        ["/usr/bin/systemctl", "--user", "list-units", "--state=failed", "--plain", "--no-legend", "--no-pager"],
        timeout=8,
    )
    failed_units = [
        ln.split()[0] for ln in failed_cmd["stdout"].splitlines()
        if ln.strip() and ln.split()
    ]

    if rule21_violations or daemon_issues:
        sys_verdict = "fail"
    elif oneshot_issues or failed_units:
        sys_verdict = "warn"
    else:
        sys_verdict = "pass"

    checks.append(_check(
        "cross.systemd_units_and_timers", "cross_system", "User systemd daemons, oneshot timers, Rule 21 & failed units",
        expected="Core daemons active, scheduled oneshot timers active with Result=success, zero failed units, Rule 21 digest timer inactive",
        observed=(
            f"daemon_issues={daemon_issues}, timer_or_oneshot_issues={oneshot_issues}, "
            f"failed_units={failed_units}, rule21_violations={rule21_violations}"
        ),
        verdict=sys_verdict,
        severity="high" if sys_verdict == "fail" else "normal",
        details={
            "daemons": daemon_states,
            "oneshots": oneshot_states,
            "failed_units": failed_units,
            "rule21_violations": rule21_violations,
        },
    ))
    return checks, {"failed_units": failed_units, "daemon_issues": daemon_issues}


def evaluate_full_system(
    *,
    projects_root: Path | str = DEFAULT_PROJECTS_ROOT,
    oracle_root: Path | str | None = None,
    hourglass_root: Path | str | None = None,
    lab_root: Path | str | None = None,
    agent_system_root: Path | str | None = None,
    home_dir: Path | str | None = None,
    pillars: tuple[str, ...] = PILLARS,
    offline: bool = False,
    deep: bool = False,
) -> dict[str, Any]:
    """Run read-only evaluation across requested pillars and return redacted report JSON."""
    p_root = Path(projects_root)
    o_root = Path(oracle_root) if oracle_root is not None else (p_root / "oracle_system")
    h_root = Path(hourglass_root) if hourglass_root is not None else (p_root / "hourglass")
    l_root = Path(lab_root) if lab_root is not None else (p_root / "a_bgt_rsi")
    a_root = Path(agent_system_root) if agent_system_root is not None else (p_root / "agent_system")
    resolved_home = Path(home_dir) if home_dir is not None else Path.home()

    selected = tuple(p for p in PILLARS if p in pillars)
    if not selected:
        raise ValueError(f"No valid pillars selected from {PILLARS}")

    listening_ports = set() if offline else _listening_tcp_ports()
    all_checks: list[dict[str, Any]] = []
    pillar_meta: dict[str, Any] = {}

    if "oracle" in selected:
        c, m = _eval_oracle(o_root, p_root, offline=offline, deep=deep, listening_ports=listening_ports)
        all_checks.extend(c)
        pillar_meta["oracle"] = m
    if "hourglass" in selected:
        c, m = _eval_hourglass(h_root, p_root, deep=deep)
        all_checks.extend(c)
        pillar_meta["hourglass"] = m
    if "lab" in selected:
        c, m = _eval_lab(l_root, p_root, offline=offline, deep=deep, listening_ports=listening_ports)
        all_checks.extend(c)
        pillar_meta["lab"] = m
    if "agent_skills" in selected:
        c, m = _eval_agent_skills(a_root, l_root, resolved_home, offline=offline, deep=deep, oracle_root=o_root)
        all_checks.extend(c)
        pillar_meta["agent_skills"] = m
    if "cross_system" in selected:
        c, m = _eval_cross_system(o_root, offline=offline)
        all_checks.extend(c)
        pillar_meta["cross_system"] = m

    def _rollup(items: list[dict[str, Any]]) -> str:
        verdicts = {item["verdict"] for item in items}
        if "fail" in verdicts:
            return "fail"
        if "warn" in verdicts:
            return "warn"
        if "inconclusive" in verdicts and "pass" not in verdicts:
            return "inconclusive"
        if "inconclusive" in verdicts and not offline:
            return "warn"
        return "pass"

    pillar_summaries: dict[str, dict[str, Any]] = {}
    for p in selected:
        p_checks = [c for c in all_checks if c["pillar"] == p]
        counts = {v: sum(1 for c in p_checks if c["verdict"] == v) for v in ("pass", "warn", "fail", "inconclusive")}
        pillar_summaries[p] = {
            "verdict": _rollup(p_checks),
            "counts": counts,
            "metadata": pillar_meta.get(p, {}),
        }

    overall_counts = {v: sum(1 for c in all_checks if c["verdict"] == v) for v in ("pass", "warn", "fail", "inconclusive")}
    report = {
        "schema": EVAL_SCHEMA,
        "generated_at": _utc_now(),
        "authority_effect": "none_read_only_evaluation",
        "epistemic_label": "observed",
        "mode": {"offline": offline, "deep": deep, "pillars": list(selected)},
        "overall_verdict": _rollup(all_checks),
        "counts": overall_counts,
        "pillars": pillar_summaries,
        "checks": all_checks,
    }
    return redact_structure(report)


def render_markdown_report(report: dict[str, Any]) -> str:
    """Format a concise, Tufte-dense Markdown scorecard from a full-system evaluation report."""
    lines = [
        f"# Full-System Evaluation (`{report['overall_verdict'].upper()}`)",
        "",
        f"- **Generated at:** `{report['generated_at']}` | **Mode:** `offline={report['mode']['offline']}`, `deep={report['mode']['deep']}`",
        f"- **Authority effect:** `{report['authority_effect']}` | **Counts:** "
        f"`pass={report['counts']['pass']}`, `warn={report['counts']['warn']}`, "
        f"`fail={report['counts']['fail']}`, `inconclusive={report['counts']['inconclusive']}`",
        "",
        "## Pillar Scorecard",
        "",
        "| Pillar | Verdict | Pass | Warn | Fail | Inconclusive |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for pillar, pdata in report["pillars"].items():
        cnt = pdata["counts"]
        lines.append(
            f"| `{pillar}` | **{pdata['verdict'].upper()}** | {cnt['pass']} | {cnt['warn']} | {cnt['fail']} | {cnt['inconclusive']} |"
        )
    lines.extend(["", "## Check Breakdown", ""])
    for chk in report["checks"]:
        badge = chk["verdict"].upper()
        lines.append(f"- **[{badge}] `{chk['check_id']}`** ({chk['title']}) [`{chk['epistemic_label']}`]")
        lines.append(f"  - Expected: {chk['expected']}")
        lines.append(f"  - Observed: {chk['observed']}")
    return redact_sensitive_text("\n".join(lines) + "\n")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Read-only 4-pillar full-system state evaluator.")
    parser.add_argument("--projects-root", type=Path, default=DEFAULT_PROJECTS_ROOT)
    parser.add_argument("--oracle-root", type=Path)
    parser.add_argument("--hourglass-root", type=Path)
    parser.add_argument("--lab-root", type=Path)
    parser.add_argument("--agent-system-root", type=Path)
    parser.add_argument("--home-dir", type=Path)
    parser.add_argument("--pillar", action="append", choices=PILLARS, help="Evaluate only selected pillar(s).")
    parser.add_argument("--offline", action="store_true", help="Skip live loopback HTTP and systemd bus checks.")
    parser.add_argument("--deep", action="store_true", help="Run offline test/preflight/architecture suites per pillar.")
    parser.add_argument("--format", choices=("json", "markdown"), default="json")
    parser.add_argument("--fail-on-warn", action="store_true", help="Exit 1 on warn as well as fail.")
    return parser


def main_from_namespace(args: argparse.Namespace) -> int:
    selected = tuple(args.pillar) if args.pillar else PILLARS
    report = evaluate_full_system(
        projects_root=args.projects_root,
        oracle_root=args.oracle_root,
        hourglass_root=args.hourglass_root,
        lab_root=args.lab_root,
        agent_system_root=args.agent_system_root,
        home_dir=args.home_dir,
        pillars=selected,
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
    args = build_arg_parser().parse_args(argv)
    return main_from_namespace(args)


if __name__ == "__main__":
    raise SystemExit(main())
