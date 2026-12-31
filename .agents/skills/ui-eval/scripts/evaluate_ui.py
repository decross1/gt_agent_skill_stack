#!/usr/bin/env python3
"""Read-only multi-surface UI anti-slop, design-token, security-gate, and release-drift evaluator for Oracle Jarvis."""
from __future__ import annotations

import argparse
from datetime import UTC, datetime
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

EVAL_SCHEMA = "https://oracle.local/schema/ui-eval/v1"
DEFAULT_PROJECTS_ROOT = Path(__file__).resolve().parents[5]
ACTIVE_SURFACE_GROUPS = (
    "design_tokens_and_qa_gate",
    "oversight_v2",
    "oracle_and_brain_surfaces",
)
SURFACE_GROUPS = (
    "design_tokens_and_qa_gate",
    "oversight_v2",
    "oversight_v1",
    "lab_observatory",
    "oracle_and_brain_surfaces",
)
REQUIRED_CSS_TOKENS = (
    "--bg-canvas",
    "--bg-surface-1",
    "--bg-surface-2",
    "--fg-primary",
    "--fg-secondary",
    "--accent-primary",
    "--status-success",
    "--status-warning",
    "--status-danger",
    "--font-sans",
    "--font-mono",
)
EXTERNAL_CDN_RE = re.compile(
    r"""<(?:script|link)\b[^>]*(?:src|href)=["'](?:https?:)?//(?!(?:127\.0\.0\.1|localhost)\b)[^"']+["']""",
    re.IGNORECASE,
)
PRIVATE_NAME_TOKENS = (
    ".env", ".secret", ".key", ".token", "_token", "-token", "token.",
    "credential", "auth.json", "id_rsa", "id_ed25519", "robinhood.env", "access-token",
)
_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_LINE_COMMENT_RE = re.compile(r"^\s*//.*$", re.MULTILINE)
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


def _resolve_release_dir(releases_parent: Path, link_name: str = "current") -> Path | None:
    if releases_parent.is_symlink() or not releases_parent.is_dir():
        return None
    cand = releases_parent / link_name
    if not cand.exists():
        return None
    try:
        parent_real = releases_parent.resolve(strict=True)
        target_real = cand.resolve(strict=True)
    except OSError:
        return None
    if not target_real.is_dir() or not target_real.is_relative_to(parent_real):
        return None
    return target_real


def _git_head(repo: Path) -> str | None:
    if repo.is_symlink() or not (repo / ".git").exists():
        return None
    res = _run_readonly_cmd(["/usr/bin/git", "-C", str(repo), "rev-parse", "HEAD"], timeout=5)
    val = res["stdout"].strip() if res["ok"] else ""
    return val if re.fullmatch(r"[0-9a-f]{40}", val) else None


def _run_readonly_cmd(
    argv: list[str],
    *,
    cwd: Path | None = None,
    timeout: int = 30,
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


def _probe_loopback_http(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
    timeout: float = 3.5,
    max_bytes: int = 1024 * 1024,
) -> dict[str, Any]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost"):
        raise ValueError(f"Refusing non-loopback probe URL: {url}")
    opener = urllib.request.build_opener(_NoRedirect)
    req_headers = {"Accept": "application/json, text/html;q=0.9"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=body, method=method, headers=req_headers)
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read(max_bytes)
            status = int(resp.status)
            resp_headers = {k.lower(): redact_sensitive_text(v) for k, v in resp.headers.items()}
    except urllib.error.HTTPError as exc:
        raw = exc.read(max_bytes) if exc.fp is not None else b""
        status = int(exc.code)
        resp_headers = {k.lower(): redact_sensitive_text(v) for k, v in exc.headers.items()} if exc.headers else {}
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        return {
            "reachable": False, "status_code": None, "headers": {},
            "text": "", "json": None, "error": redact_sensitive_text(str(exc)),
        }
    text = redact_sensitive_text(raw.decode("utf-8", errors="replace"))
    parsed_json = None
    try:
        parsed_json = redact_structure(json.loads(text))
    except json.JSONDecodeError:
        parsed_json = None
    return {
        "reachable": True,
        "status_code": status,
        "headers": resp_headers,
        "text": text,
        "json": parsed_json,
        "error": None,
    }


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


def _check(
    check_id: str,
    surface: str,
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
        "surface": surface,
        "title": title,
        "expected": expected,
        "observed": redact_sensitive_text(observed),
        "verdict": verdict,
        "epistemic_label": epistemic_label,
        "severity": severity,
        "evidence_paths": list(evidence_paths or []),
        "details": redact_structure(details or {}),
    }


def _resolve_oversight_v2_root(o_root: Path, lab_root: Path) -> Path:
    """Prefer relocated oracle_system/oversight_v2 with fallback to legacy a_bgt_rsi/ui/oversight_v2."""
    oracle_v2 = _external_subpath(o_root, "oversight_v2")
    if not oracle_v2.is_symlink() and oracle_v2.is_dir():
        return oracle_v2
    return _external_subpath(lab_root, "ui", "oversight_v2")


def _eval_tokens_and_qa_gate(o_root: Path, agent_root: Path, lab_root: Path) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    cdt_script = agent_root / "scripts" / "check_design_tokens.py"
    fw_tokens = _external_subpath(agent_root, "memory", "brain", "view", "tokens.css")
    v2_root = _resolve_oversight_v2_root(o_root, lab_root)
    v2_tokens = _external_subpath(v2_root, "frontend", "src", "tokens.css")
    lab_tokens = _external_subpath(lab_root, "ui", "frontend", "src", "tokens.css")
    peer_tokens = v2_tokens if v2_tokens.is_file() else lab_tokens
    oracle_tokens = _external_subpath(o_root, "oracle_harness", "shared_ui", "tokens.css")

    token_issues: list[str] = []
    checked_targets: list[str] = []
    if cdt_script.is_file() and fw_tokens.is_file() and peer_tokens.is_file():
        cdt = _run_readonly_cmd(
            [sys.executable, "-B", str(cdt_script), str(fw_tokens), str(peer_tokens)],
            cwd=agent_root,
        )
        checked_targets.append("brain_vs_peer_parity")
        if not cdt["ok"]:
            token_issues.append("Brain vs peer SHARED TOKENS block mismatch")
    elif fw_tokens.is_file():
        fw_txt = _read_regular_text(fw_tokens) or ""
        missing_fw = [t for t in REQUIRED_CSS_TOKENS if t not in fw_txt]
        checked_targets.append("brain_tokens")
        if missing_fw:
            token_issues.append(f"Brain tokens.css missing {missing_fw}")

    o_tok_txt = _read_regular_text(oracle_tokens)
    if o_tok_txt is None:
        token_issues.append("Oracle shared_ui/tokens.css missing")
    else:
        checked_targets.append("oracle_shared_ui")
        missing_toks = [t for t in REQUIRED_CSS_TOKENS if t not in o_tok_txt]
        if missing_toks:
            token_issues.append(f"Oracle tokens.css missing {missing_toks}")

    checks.append(_check(
        "ui.shared_tokens_parity", "design_tokens_and_qa_gate", "SHARED TOKENS v1 cross-repo CSS parity",
        expected="All 11 required SHARED TOKENS v1 properties present in Oracle shared_ui and Brain/Oversight v2 token sheets",
        observed=(f"verified={checked_targets} (11/11 tokens)" if not token_issues else "; ".join(token_issues)),
        verdict="pass" if not token_issues else "fail",
        evidence_paths=[str(p) for p in (oracle_tokens, fw_tokens, peer_tokens) if p.is_file()],
    ))

    qa_script = (
        (agent_root / "design" / "scripts" / "qa_gate.py")
        if (agent_root / "design" / "scripts" / "qa_gate.py").is_file()
        else (o_root / "design" / "scripts" / "qa_gate.py")
    )
    active_bundles: list[tuple[str, Path]] = []
    brain_dashboard = _external_subpath(agent_root, "memory", "brain", "view", "dashboard.html")
    if brain_dashboard.is_file():
        active_bundles.append(("brain_dashboard", brain_dashboard))

    qa_failures: list[str] = []
    qa_details: dict[str, Any] = {
        "retired_legacy_bundles_removed": {
            "portal_view_absent": not _external_subpath(o_root, "oracle_harness", "portal_view", "index.html").exists(),
            "cockpit_view_absent": not _external_subpath(o_root, "oracle_harness", "view", "index.html").exists(),
        }
    }
    if qa_script.is_file():
        for label, html_path in active_bundles:
            res = _run_readonly_cmd([sys.executable, "-B", str(qa_script), str(html_path)])
            qjson = None
            try:
                qjson = json.loads(res["stdout"]) if res["stdout"].strip() else None
            except json.JSONDecodeError:
                qjson = None
            passed = bool(res["ok"] and isinstance(qjson, dict) and qjson.get("passed") is True)
            qa_details[label] = (qjson or {}).get("metrics") if isinstance(qjson, dict) else {"rc": res["returncode"]}
            if not passed:
                qa_failures.append(f"{label}:violations={(qjson or {}).get('violations')}")
        checks.append(_check(
            "ui.qa_gate_audit", "design_tokens_and_qa_gate", "Blocking qa_gate.py anti-slop audit on active HTML surfaces",
            expected="design/scripts/qa_gate.py present and passes with 0 violations on active HTML bundles (legacy portal_view/view retired)",
            observed=f"qa_gate_present=True, checked={len(active_bundles)} ({[b[0] for b in active_bundles]}), failures={qa_failures}",
            verdict="pass" if not qa_failures else "fail",
            severity="high" if qa_failures else "normal",
            evidence_paths=[str(qa_script), *(str(p) for _, p in active_bundles)],
            details=qa_details,
        ))
    else:
        checks.append(_check(
            "ui.qa_gate_audit", "design_tokens_and_qa_gate", "Blocking qa_gate.py anti-slop audit",
            expected="design/scripts/qa_gate.py present",
            observed="qa_gate.py absent",
            verdict="inconclusive", epistemic_label="unknown",
        ))

    brain_view = _external_subpath(agent_root, "memory", "brain", "view")
    brain_pages = ("dashboard.html", "graph.html", "activity.html", "proposal_review.html")
    brain_issues: list[str] = []
    present_pages = 0
    for page in brain_pages:
        p = brain_view / page
        txt = _read_regular_text(p)
        if txt is None:
            brain_issues.append(f"{page}:missing")
            continue
        present_pages += 1
        if EXTERNAL_CDN_RE.search(txt):
            brain_issues.append(f"{page}:external_cdn_leak")
        if "<main" not in txt.lower() and 'role="main"' not in txt.lower():
            brain_issues.append(f"{page}:missing_main_landmark")
    checks.append(_check(
        "ui.brain_views_static_hygiene", "design_tokens_and_qa_gate", "Framework Brain view pages CDN & landmark hygiene",
        expected="4 Brain HTML views present with <main> landmarks and 0 external CDN links",
        observed=f"present={present_pages}/4, issues={brain_issues}",
        verdict="pass" if (present_pages == 4 and not brain_issues) else ("inconclusive" if not brain_view.exists() else "fail"),
        evidence_paths=[str(brain_view)],
    ))

    return checks


def _eval_oversight_v2(
    projects_root: Path,
    o_root: Path,
    hg_root: Path,
    lab_root: Path,
    agent_root: Path,
    *,
    offline: bool,
) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    v2_root = _resolve_oversight_v2_root(o_root, lab_root)
    v2_src = _external_subpath(v2_root, "frontend", "src")
    v2_rel_dir = _resolve_release_dir(projects_root / "oversight_v2_releases")
    rel_json = _read_regular_json(v2_rel_dir / "RELEASE.json") if v2_rel_dir else None

    antislop_issues: list[str] = []
    tsx_count = 0
    if not v2_src.is_symlink() and v2_src.is_dir():
        all_src_names: set[str] = set()
        for dirpath, dirnames, filenames in os.walk(v2_src, followlinks=False):
            dirnames[:] = [d for d in dirnames if not (Path(dirpath) / d).is_symlink()]
            for fname in filenames:
                if not fname.endswith((".ts", ".tsx", ".js", ".html")):
                    continue
                fpath = Path(dirpath) / fname
                rel = fpath.relative_to(v2_src).as_posix()
                all_src_names.add(rel.lower())
                tsx_count += 1
                txt = _read_regular_text(fpath)
                if txt is None:
                    continue
                code_only = _LINE_COMMENT_RE.sub("", _BLOCK_COMMENT_RE.sub("", txt))
                if "from 'recharts'" in code_only or 'from "recharts"' in code_only:
                    antislop_issues.append(f"{rel}:recharts_import")
                if "dangerouslySetInnerHTML" in code_only or ".innerHTML" in code_only:
                    antislop_issues.append(f"{rel}:innerHTML_usage")
                if "<dl>" in code_only or "<dl " in code_only:
                    antislop_issues.append(f"{rel}:raw_dl_tag")
                if EXTERNAL_CDN_RE.search(code_only):
                    antislop_issues.append(f"{rel}:external_cdn")
        joined_names = " ".join(sorted(all_src_names))
        for kw in ("now", "research", "paper", "hourglass", "memory", "systems"):
            if kw not in joined_names:
                antislop_issues.append(f"missing_workspace_module:{kw}")

    if isinstance(rel_json, dict):
        if rel_json.get("schema") != "oversight-v2-release/v1":
            antislop_issues.append(f"bad_release_schema:{rel_json.get('schema')}")
        if rel_json.get("rule26_broker_execution") is not False:
            antislop_issues.append("rule26_broker_execution_not_false_in_release")

    has_evidence = (tsx_count > 0) or isinstance(rel_json, dict)
    checks.append(_check(
        "ui.oversight_v2_bundle_and_antislop", "oversight_v2", "Oversight v2 14-page anti-slop, pure-SVG & Rule 26 release invariants",
        expected="oversight-v2-release/v1 with rule26_broker_execution=false, 0 recharts, 0 innerHTML, 0 <dl>, 0 CDN",
        observed=(
            f"scanned_files={tsx_count}, release_present={isinstance(rel_json, dict)}, issues={antislop_issues}"
            if has_evidence else "Oversight v2 source and release bundle absent"
        ),
        verdict="inconclusive" if not has_evidence else ("fail" if antislop_issues else "pass"),
        severity="high" if antislop_issues else "normal",
        evidence_paths=[str(v2_src), str(v2_rel_dir or (projects_root / "oversight_v2_releases"))],
    ))

    if not offline:
        sess = _probe_loopback_http("http://127.0.0.1:8794/api/auth/session")
        post_write = _probe_loopback_http(
            "http://127.0.0.1:8794/api/portal/paper-signoff",
            method="POST",
            headers={"Content-Type": "application/json"},
            body=b"{}",
        )
        bad_origin = _probe_loopback_http(
            "http://127.0.0.1:8794/api/release",
            headers={"Origin": "https://untrusted.example"},
        )
        broker_route = _probe_loopback_http("http://127.0.0.1:8794/api/v2/feeds/oracle_portal/place_order")

        sec_failures: list[str] = []
        sjson = sess.get("json") if isinstance(sess.get("json"), dict) else {}
        caps = sjson.get("capabilities") if isinstance(sjson.get("capabilities"), dict) else {}
        if sess["status_code"] != 200 or sjson.get("auth_mode") != "B1":
            sec_failures.append(f"session_http={sess['status_code']}/mode={sjson.get('auth_mode')}")
        if caps.get("broker_execution") is not False:
            sec_failures.append("broker_execution_not_false")
        if any(caps.get(k) is not False for k in ("write_oracle", "write_lab", "write_brain")):
            sec_failures.append(f"write_lane_enabled:{caps}")
        if post_write["status_code"] != 403 or (post_write.get("json") or {}).get("error") != "write_disabled":
            sec_failures.append(f"post_write_status={post_write['status_code']}")
        if bad_origin["status_code"] != 403 or (bad_origin.get("json") or {}).get("error") != "origin_mismatch":
            sec_failures.append(f"cross_origin_status={bad_origin['status_code']}")
        if broker_route["status_code"] != 404:
            sec_failures.append(f"forbidden_broker_route_status={broker_route['status_code']}")

        checks.append(_check(
            "ui.oversight_v2_security_and_readonly_gates", "oversight_v2", "Oversight v2 Mode B1, write_disabled (403), Origin (403) & Rule 26 (404) gates",
            expected="Mode B1, broker_execution=false, all write lanes false, POST->403 write_disabled, cross-origin->403, broker feed->404",
            observed=f"session={sess['status_code']}, post={post_write['status_code']}, bad_origin={bad_origin['status_code']}, broker={broker_route['status_code']}; failures={sec_failures}",
            verdict="pass" if not sec_failures else "fail",
            severity="critical" if sec_failures else "normal",
        ))

        live_rel = _probe_loopback_http("http://127.0.0.1:8794/api/release")
        rjson = live_rel.get("json") if isinstance(live_rel.get("json"), dict) else {}
        revs = rjson.get("revisions") if isinstance(rjson.get("revisions"), dict) else {}
        drifted = [
            f"{repo}:{str((info or {}).get('pinned_commit', ''))[:8]}!={str((info or {}).get('workspace_head', ''))[:8]}"
            for repo, info in sorted(revs.items())
            if isinstance(info, dict) and info.get("parity") != "aligned"
            and info.get("pinned_commit") != info.get("workspace_head")
        ]
        bundle_match = (
            not isinstance(rel_json, dict)
            or rjson.get("frontend_bundle_sha256") == rel_json.get("frontend_bundle_sha256")
        )
        checks.append(_check(
            "ui.oversight_v2_release_drift", "oversight_v2", "Oversight v2 live bundle SHA-256 & 4-repo pinned-commit parity",
            expected="Live frontend_bundle_sha256 matches RELEASE.json and 4-repo pinned commits match workspace HEADs",
            observed=f"bundle_sha_match={bundle_match}, drifted_repos={drifted}",
            verdict="fail" if not bundle_match else ("warn" if drifted else "pass"),
            details={"revisions": revs, "revision": rjson.get("revision")},
        ))
    elif isinstance(rel_json, dict):
        revs = rel_json.get("revisions") if isinstance(rel_json.get("revisions"), dict) else {}
        heads = {
            "agent_system": _git_head(agent_root),
            "hourglass": _git_head(hg_root),
            "lab": _git_head(lab_root),
            "oracle": _git_head(o_root),
        }
        drifted = [
            f"{k}:{str(revs.get(k))[:8]}!={str(heads.get(k))[:8]}"
            for k in sorted(revs)
            if heads.get(k) and revs.get(k) != heads.get(k)
        ]
        checks.append(_check(
            "ui.oversight_v2_release_drift", "oversight_v2", "Oversight v2 RELEASE.json 4-repo pinned-commit parity (offline)",
            expected="RELEASE.json pinned commits match current workspace HEADs",
            observed=f"drifted_repos={drifted}",
            verdict="warn" if drifted else "pass",
        ))

    return checks


def _eval_oversight_v1(
    projects_root: Path,
    o_root: Path,
    hg_root: Path,
    lab_root: Path,
    *,
    offline: bool,
) -> list[dict[str, Any]]:
    del projects_root, o_root, hg_root, lab_root, offline
    return [
        _check(
            "ui.oversight_v1_retired",
            "oversight_v1",
            "Oversight v1 (:8792/:8793) retired under 2-process topology",
            expected="Retired standalone Oversight v1 (:8792/:8793) absorbed into unified Oversight v2 (:8794)",
            observed="retired_under_2_process_topology (not required)",
            verdict="pass",
        )
    ]


def _eval_lab_observatory(projects_root: Path, lab_root: Path, *, offline: bool) -> list[dict[str, Any]]:
    del projects_root, lab_root, offline
    return [
        _check(
            "ui.lab_observatory_retired",
            "lab_observatory",
            "Lab Observatory (:5173/:8700) retired under 2-process topology",
            expected="Retired standalone Lab Vite (:5173) / HTTP (:8700) absorbed into unified Oversight v2 (:8794)",
            observed="retired_under_2_process_topology (not required)",
            verdict="pass",
        )
    ]


def _brain_runtime_aligned(agent_root: Path, release_commit: str | None, head_commit: str | None) -> tuple[bool, str]:
    if not release_commit or not head_commit:
        return True, "unpinned"
    if release_commit == head_commit:
        return True, f"aligned({release_commit[:8]})"
    if not agent_root.is_symlink() and _external_subpath(agent_root, ".git").exists():
        diff_res = _run_readonly_cmd(
            [
                "git", "-C", str(agent_root), "diff", "--quiet",
                f"{release_commit}..{head_commit}", "--",
                ".gitignore", ".gitattributes", "scripts", "memory/brain/view", "systemd",
            ],
            timeout=5,
        )
        if diff_res["ok"]:
            return True, f"qualified_noop(runtime_tree={release_commit[:8]},head={head_commit[:8]})"
    return False, f"brain_release({release_commit[:8]}) != agent_head({head_commit[:8]})"


def _eval_oracle_and_brain_surfaces(
    o_root: Path,
    agent_root: Path,
    lab_root: Path,
    home_dir: Path,
    *,
    offline: bool,
    deep: bool,
    listening_ports: set[int],
) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    brain_ptr = _read_regular_json(_external_subpath(home_dir, ".local", "state", "brain-server", "active-release.json"))
    brain_manifest_commit = None
    if isinstance(brain_ptr, dict) and isinstance(brain_ptr.get("active"), dict):
        mpath = Path(str(brain_ptr["active"].get("manifest_path") or ""))
        if mpath.is_file() and not mpath.is_symlink():
            mjson = _read_regular_json(mpath)
            if isinstance(mjson, dict):
                brain_manifest_commit = mjson.get("commit")
    agent_head = _git_head(agent_root)
    brain_aligned, brain_note = _brain_runtime_aligned(
        agent_root,
        str(brain_manifest_commit) if brain_manifest_commit else None,
        agent_head,
    )

    if offline:
        checks.append(_check(
            "ui.cockpit_portal_and_brain_live", "oracle_and_brain_surfaces", "Brain active-release manifest parity (offline)",
            expected="Active Brain release commit or runtime tree matches agent_system HEAD (live port checks skipped in --offline)",
            observed=f"brain_release={str(brain_manifest_commit)[:8]}, agent_head={str(agent_head)[:8]}, parity={brain_note}",
            verdict="pass" if brain_aligned else "warn",
        ))
    else:
        p8794 = 8794 in listening_ports
        pages_5180 = {}
        page_failures: list[str] = []
        for page in ("dashboard.html", "graph.html", "activity.html", "proposal_review.html"):
            pr = _probe_loopback_http(f"http://127.0.0.1:5180/{page}")
            pages_5180[page] = pr["status_code"]
            if pr["status_code"] != 200:
                page_failures.append(f"{page}:{pr['status_code']}")
        notes: list[str] = []
        if not brain_aligned:
            notes.append(brain_note)
        if not p8794:
            notes.append("unified Oversight v2 :8794 not listening")
        checks.append(_check(
            "ui.cockpit_portal_and_brain_live", "oracle_and_brain_surfaces", "Unified Oversight v2 (:8794) & isolated Brain (:5180) live views",
            expected=":8794 listening, 4/4 Brain HTML routes HTTP 200 on :5180, active Brain release aligned (retired :8765/:8790 not required)",
            observed=f":8794={p8794}, :5180_pages={pages_5180}, brain={brain_note}; notes={'; '.join(notes) or 'aligned'}",
            verdict="fail" if page_failures else ("warn" if notes else "pass"),
            details={"port_8794_listening": p8794, "brain_pages": pages_5180, "brain_release_commit": brain_manifest_commit, "agent_head": agent_head, "brain_parity": brain_note},
        ))

    if deep:
        suite_failures: list[str] = []
        ran: list[str] = []
        if (agent_root / "tests" / "test_design_pack_and_qa_gate.py").is_file():
            r1 = _run_readonly_cmd(
                [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_design_pack_and_qa_gate.py", "tests/test_audit_links.py"],
                cwd=agent_root, timeout=40,
            )
            ran.append(f"agent_system(rc={r1['returncode']})")
            if not r1["ok"]:
                suite_failures.append("agent_system_ui_tests")
        if (o_root / "tests" / "test_design_pack_and_qa_gate.py").is_file():
            o_py = str(o_root / ".venv" / "bin" / "python") if (o_root / ".venv" / "bin" / "python").is_file() else sys.executable
            r2 = _run_readonly_cmd(
                [o_py, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_design_pack_and_qa_gate.py"],
                cwd=o_root, timeout=40,
            )
            ran.append(f"oracle_system(rc={r2['returncode']})")
            if not r2["ok"]:
                suite_failures.append("oracle_system_ui_tests")
        v2_root = _resolve_oversight_v2_root(o_root, lab_root)
        v2_tests = _external_subpath(v2_root, "backend", "tests")
        sys_py = "/usr/bin/python3" if Path("/usr/bin/python3").is_file() else sys.executable
        if v2_tests.is_dir():
            v2_cwd = o_root if v2_root.parent == o_root else lab_root
            v2_pypath = f"{o_root}:{lab_root}" if v2_root.parent == o_root else f"{lab_root / 'ui'}:{lab_root}"
            rel_tests = v2_tests.relative_to(v2_cwd).as_posix()
            r3 = _run_readonly_cmd(
                [
                    sys_py, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "addopts=",
                    f"{rel_tests}/test_ops_and_rule26.py",
                    f"{rel_tests}/test_security_and_csrf.py",
                    f"{rel_tests}/test_quarantine_and_pr327.py",
                ],
                cwd=v2_cwd,
                timeout=45,
                extra_env={"PYTHONPATH": v2_pypath},
            )
            ran.append(f"oversight_v2(rc={r3['returncode']})")
            if not r3["ok"]:
                suite_failures.append("oversight_v2_security_tests")
        checks.append(_check(
            "ui.deep_contract_suites", "oracle_and_brain_surfaces", "Deep UI QA gate, audit-link, Rule 26 & CSRF contract test suites",
            expected="All configured offline UI & security pytest suites exit 0",
            observed=f"ran={ran}, failures={suite_failures}",
            verdict="fail" if suite_failures else ("pass" if ran else "inconclusive"),
            severity="high" if suite_failures else "normal",
        ))

    return checks


def evaluate_ui(
    *,
    projects_root: Path | str = DEFAULT_PROJECTS_ROOT,
    oracle_root: Path | str | None = None,
    hourglass_root: Path | str | None = None,
    lab_root: Path | str | None = None,
    agent_system_root: Path | str | None = None,
    home_dir: Path | str | None = None,
    surfaces: tuple[str, ...] = ACTIVE_SURFACE_GROUPS,
    offline: bool = False,
    deep: bool = False,
) -> dict[str, Any]:
    p_root = Path(projects_root)
    o_root = Path(oracle_root) if oracle_root is not None else (p_root / "oracle_system")
    h_root = Path(hourglass_root) if hourglass_root is not None else (p_root / "hourglass")
    l_root = Path(lab_root) if lab_root is not None else (p_root / "a_bgt_rsi")
    a_root = Path(agent_system_root) if agent_system_root is not None else (p_root / "agent_system")
    resolved_home = Path(home_dir) if home_dir is not None else Path.home()

    selected = tuple(s for s in SURFACE_GROUPS if s in surfaces)
    if not selected:
        raise ValueError(f"No valid surface groups selected from {SURFACE_GROUPS}")

    listening_ports = set() if offline else _listening_tcp_ports()
    checks: list[dict[str, Any]] = []
    if "design_tokens_and_qa_gate" in selected:
        checks.extend(_eval_tokens_and_qa_gate(o_root, a_root, l_root))
    if "oversight_v2" in selected:
        checks.extend(_eval_oversight_v2(p_root, o_root, h_root, l_root, a_root, offline=offline))
    if "oversight_v1" in selected:
        checks.extend(_eval_oversight_v1(p_root, o_root, h_root, l_root, offline=offline))
    if "lab_observatory" in selected:
        checks.extend(_eval_lab_observatory(p_root, l_root, offline=offline))
    if "oracle_and_brain_surfaces" in selected:
        checks.extend(_eval_oracle_and_brain_surfaces(
            o_root, a_root, l_root, resolved_home, offline=offline, deep=deep, listening_ports=listening_ports
        ))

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

    surf_summaries: dict[str, Any] = {}
    for s in selected:
        s_checks = [c for c in checks if c["surface"] == s]
        surf_summaries[s] = {
            "verdict": _rollup(s_checks),
            "counts": {v: sum(1 for c in s_checks if c["verdict"] == v) for v in ("pass", "warn", "fail", "inconclusive")},
        }

    report = {
        "schema": EVAL_SCHEMA,
        "generated_at": _utc_now(),
        "authority_effect": "none_read_only_ui_evaluation",
        "epistemic_label": "observed",
        "mode": {"offline": offline, "deep": deep, "surfaces": list(selected)},
        "overall_verdict": _rollup(checks),
        "counts": {v: sum(1 for c in checks if c["verdict"] == v) for v in ("pass", "warn", "fail", "inconclusive")},
        "surfaces": surf_summaries,
        "checks": checks,
    }
    return redact_structure(report)


def render_markdown_report(report: dict[str, Any]) -> str:
    lines = [
        f"# UI Surfaces Evaluation (`{report['overall_verdict'].upper()}`)",
        "",
        f"- **Generated at:** `{report['generated_at']}` | **Mode:** `offline={report['mode']['offline']}`, `deep={report['mode']['deep']}`",
        f"- **Authority effect:** `{report['authority_effect']}` | **Counts:** "
        f"`pass={report['counts']['pass']}`, `warn={report['counts']['warn']}`, "
        f"`fail={report['counts']['fail']}`, `inconclusive={report['counts']['inconclusive']}`",
        "",
        "## Surface Scorecard",
        "",
        "| Surface Group | Verdict | Pass | Warn | Fail | Inconclusive |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for surf, sdata in report["surfaces"].items():
        cnt = sdata["counts"]
        lines.append(
            f"| `{surf}` | **{sdata['verdict'].upper()}** | {cnt['pass']} | {cnt['warn']} | {cnt['fail']} | {cnt['inconclusive']} |"
        )
    lines.extend(["", "## Check Breakdown", ""])
    for chk in report["checks"]:
        lines.append(f"- **[{chk['verdict'].upper()}] `{chk['check_id']}`** ({chk['title']}) [`{chk['epistemic_label']}`]")
        lines.append(f"  - Expected: {chk['expected']}")
        lines.append(f"  - Observed: {chk['observed']}")
    return redact_sensitive_text("\n".join(lines) + "\n")


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Read-only multi-surface UI evaluator.")
    p.add_argument("--projects-root", type=Path, default=DEFAULT_PROJECTS_ROOT)
    p.add_argument("--oracle-root", type=Path)
    p.add_argument("--hourglass-root", type=Path)
    p.add_argument("--lab-root", type=Path)
    p.add_argument("--agent-system-root", type=Path)
    p.add_argument("--home-dir", type=Path)
    p.add_argument("--surface", action="append", choices=SURFACE_GROUPS, help="Evaluate selected surface group(s).")
    p.add_argument("--offline", action="store_true", help="Skip live loopback HTTP checks.")
    p.add_argument("--deep", action="store_true", help="Run deterministic offline UI & security pytest suites.")
    p.add_argument("--format", choices=("json", "markdown"), default="json")
    p.add_argument("--fail-on-warn", action="store_true")
    return p


def main_from_namespace(args: argparse.Namespace) -> int:
    selected = tuple(args.surface) if args.surface else ACTIVE_SURFACE_GROUPS
    report = evaluate_ui(
        projects_root=args.projects_root,
        oracle_root=args.oracle_root,
        hourglass_root=args.hourglass_root,
        lab_root=args.lab_root,
        agent_system_root=args.agent_system_root,
        home_dir=args.home_dir,
        surfaces=selected,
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
