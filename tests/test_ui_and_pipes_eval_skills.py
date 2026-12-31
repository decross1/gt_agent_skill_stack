"""Tests for data-pipes-eval and ui-eval skills and stdlib evaluators in agent_system."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import sys
import time

import pytest

REPO = Path(__file__).resolve().parents[1]
PIPES_SCRIPT = REPO / ".agents" / "skills" / "data-pipes-eval" / "scripts" / "evaluate_data_pipes.py"
UI_SCRIPT = REPO / ".agents" / "skills" / "ui-eval" / "scripts" / "evaluate_ui.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pipes_ev = _load("pipes_eval_script", PIPES_SCRIPT)
ui_ev = _load("ui_eval_script", UI_SCRIPT)


def test_skill_files_and_runbooks_present():
    for sk, runbook, script in (
        ("data-pipes-eval", "pipes-dag-runbook.md", PIPES_SCRIPT),
        ("ui-eval", "ui-surfaces-runbook.md", UI_SCRIPT),
    ):
        base = REPO / ".agents" / "skills" / sk
        assert (base / "SKILL.md").is_file()
        assert (base / "references" / runbook).is_file()
        assert script.is_file()


def test_data_pipes_evaluator_catches_telemetry_leak_brain_firewall_and_f39_skew(tmp_path: Path):
    projects = tmp_path / "projects"
    oracle = projects / "oracle_system"
    hg = projects / "hourglass"
    lab = projects / "a_bgt_rsi"
    agent = projects / "agent_system"

    # 1. Oracle stream registry fixture
    (oracle / "state").mkdir(parents=True)
    (oracle / "state" / "events.jsonl").write_text('{"event_id":"e1"}\n', encoding="utf-8")
    (oracle / "state" / "cycle_attempts.jsonl").write_text('{"attempt":1}\n', encoding="utf-8")
    streams = {
        sid: {
            "producer": "p",
            "live": {"kind": "jsonl", "path": "state/events.jsonl", "required": sid in ("oracle.ledger", "oracle.essence_notes")},
        }
        for sid in pipes_ev.EXPECTED_ORACLE_STREAMS
    }
    (oracle / "state" / "pipe_registry.json").write_text(
        json.dumps({"schema": pipes_ev.PIPE_REGISTRY_SCHEMA, "streams": streams}),
        encoding="utf-8",
    )

    # 2. Hourglass fixture: inject F39 clock skew (book newer than monitor) + mismatched telemetry label
    (hg / "state" / "hourglass").mkdir(parents=True)
    (hg / "state" / "derived").mkdir(parents=True)
    (hg / "state" / "derived" / "hourglass_monitor.json").write_text(
        json.dumps({"generated_at": "2026-12-27T10:00:00Z"}), encoding="utf-8"
    )
    live_book = hg / "state" / "hourglass" / "live_book_state.json"
    live_book.write_text('{"positions":[]}\n', encoding="utf-8")
    now_ts = time.time()
    os.utime(live_book, (now_ts, now_ts))
    (hg / "state" / "hourglass" / "market_telemetry.jsonl").write_text(
        json.dumps({"data_source": "historical_backtest_outcomes", "epistemic_label": "observed"}) + "\n",
        encoding="utf-8",
    )

    # 3. Lab + Brain fixture: inject one-way Brain firewall breach in Lab orchestrator
    (lab / "orchestrator").mkdir(parents=True)
    (lab / "run_state").mkdir(parents=True)
    (lab / "run_state" / "coordinator_cycles.jsonl").write_text('{"cycle":1}\n', encoding="utf-8")
    (lab / "orchestrator" / "bad_reader.py").write_text(
        'LEAK = "/home/decross1/projects/agent_system/memory/brain/summary.json"\n', encoding="utf-8"
    )
    (agent / "memory" / "brain" / "view").mkdir(parents=True)
    summary_v2 = {k: ({} if k != "schema_version" else 2) for k in pipes_ev.BRAIN_REQUIRED_V2_KEYS}
    (agent / "memory" / "brain" / "view" / "summary.json").write_text(json.dumps(summary_v2), encoding="utf-8")
    (agent / "memory" / "brain" / "view" / "summary_data.js").write_text(
        "window.BRAIN_SUMMARY = " + json.dumps(summary_v2) + ";\n", encoding="utf-8"
    )
    (agent / "memory" / "brain" / "view" / "map_data.js").write_text("window.BRAIN_MAP = {nodes:[], edges:[]};\n", encoding="utf-8")

    report = pipes_ev.evaluate_data_pipes(projects_root=projects, offline=True)
    by_id = {c["check_id"]: c for c in report["checks"]}
    assert by_id["pipes.oracle_registry_schema"]["verdict"] == "pass"
    assert by_id["pipes.hourglass_monitor_vs_book_clocks"]["verdict"] == "warn"
    assert "F39" in by_id["pipes.hourglass_monitor_vs_book_clocks"]["observed"]
    assert by_id["pipes.hourglass_telemetry_epistemic_buckets"]["verdict"] == "fail"
    assert by_id["pipes.brain_ledgers_and_projection_parity"]["verdict"] == "pass"
    assert by_id["pipes.brain_one_way_firewall"]["verdict"] == "fail"


def test_ui_evaluator_catches_antislop_cdn_and_redacts_private_ips(tmp_path: Path):
    projects = tmp_path / "projects"
    oracle = projects / "oracle_system"
    hg = projects / "hourglass"
    lab = projects / "a_bgt_rsi"
    agent = projects / "agent_system"
    home = tmp_path / "home"

    # Tokens fixture
    token_block = (
        "/* ====== BEGIN SHARED TOKENS v1 ====== */\n"
        + "\n".join(f"  {t}: #111;" for t in ui_ev.REQUIRED_CSS_TOKENS)
        + "\n/* ====== END SHARED TOKENS v1 ====== */\n"
    )
    (agent / "memory" / "brain" / "view").mkdir(parents=True)
    (lab / "ui" / "frontend" / "src").mkdir(parents=True)
    (oracle / "oracle_harness" / "shared_ui").mkdir(parents=True)
    (agent / "memory" / "brain" / "view" / "tokens.css").write_text(token_block, encoding="utf-8")
    (lab / "ui" / "frontend" / "src" / "tokens.css").write_text(token_block, encoding="utf-8")
    (oracle / "oracle_harness" / "shared_ui" / "tokens.css").write_text(token_block, encoding="utf-8")

    # Brain HTML views with an injected external CDN leak on graph.html
    for pg in ("dashboard.html", "graph.html", "activity.html", "proposal_review.html"):
        extra = '<script src="https://cdn.jsdelivr.net/npm/chart.js"></script>' if pg == "graph.html" else ""
        (agent / "memory" / "brain" / "view" / pg).write_text(
            f"<!doctype html><html><body><main>{pg}</main>{extra}</body></html>", encoding="utf-8"
        )

    # Oversight v2 TSX fixture with banned innerHTML and <dl>
    v2_src = lab / "ui" / "oversight_v2" / "frontend" / "src"
    v2_src.mkdir(parents=True)
    for name in ("now.tsx", "research.tsx", "paper.tsx", "hourglass.tsx", "memory.tsx", "systems.tsx"):
        body = "export const X = () => <dl><dt>bad</dt></dl>;" if name == "now.tsx" else "export const Ok = 1;"
        (v2_src / name).write_text(body, encoding="utf-8")

    report = ui_ev.evaluate_ui(projects_root=projects, home_dir=home, offline=True)
    by_id = {c["check_id"]: c for c in report["checks"]}
    assert by_id["ui.shared_tokens_parity"]["verdict"] == "pass"
    assert by_id["ui.brain_views_static_hygiene"]["verdict"] == "fail"
    assert "graph.html:external_cdn_leak" in by_id["ui.brain_views_static_hygiene"]["observed"]
    assert by_id["ui.oversight_v2_bundle_and_antislop"]["verdict"] == "fail"
    assert "now.tsx:raw_dl_tag" in by_id["ui.oversight_v2_bundle_and_antislop"]["observed"]

    lan_ip = ".".join(("10", "0", "0", "99"))
    ts_host = "node." + "tail000000." + "ts." + "net"
    cleaned = ui_ev.redact_sensitive_text(f"Server {lan_ip}:8790 on {ts_host} and 127.0.0.1:8794")
    assert lan_ip not in cleaned
    assert ts_host not in cleaned
    assert "127.0.0.1:8794" in cleaned


def test_data_pipes_evaluator_supports_unified_8794_and_distinguishes_active_vs_archived_lab_streams(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    def fake_probe(url: str, **_kwargs):
        assert ":8792" not in url, f"Retired :8792 must not be probed: {url}"
        if url.endswith("/api/v2/health/sources"):
            return {
                "reachable": True,
                "status_code": 200,
                "latency_ms": 4,
                "error": None,
                "json": {
                    "sources": [
                        {"id": "oversight_v1", "transport": "inproc", "status": "ok", "circuit_state": "closed", "consecutive_failures": 0},
                        {"id": "nara_lab", "transport": "inproc", "status": "ok", "circuit_state": "closed", "consecutive_failures": 0},
                        {"id": "oracle_portal", "transport": "inproc", "status": "ok", "circuit_state": "closed", "consecutive_failures": 0},
                        {"id": "oracle_cockpit", "transport": "inproc", "status": "ok", "circuit_state": "closed", "consecutive_failures": 0},
                        {"id": "framework_brain", "transport": "http", "status": "ok", "circuit_state": "closed", "consecutive_failures": 0, "latency_ms": 42},
                    ]
                },
            }
        if "hourglass-portfolio" in url:
            body = {"schema": "oversight-source/v1", "status": "ok", "data": {"executable": False, "authority_effect": "none_derived_portfolio_view_only", "live_book": {}, "paper_book": {}}}
        elif "paper-pipeline" in url:
            body = {"schema": "oversight-source/v1", "status": "ok", "data": {"authority_effect": "none_derived_publication_view_only"}}
        elif "jarvis-brief" in url:
            body = {"schema": "oversight-source/v1", "status": "ok", "data": {"authority_effect": "none_derived_view_only"}}
        elif "/api/v2/oversight/monitor" in url:
            body = {"schema": "oversight-source/v1", "status": "ok", "data": {"current_failed_services_count": 0, "daily_failed_runs": 0}}
        elif "/api/v2/oversight/market" in url:
            body = {"schema": "oversight-source/v1", "status": "partial", "error_code": None, "data": {"status": "closed", "executable": False, "entry_version_witness": "unverified"}}
        elif "/api/v2/now" in url:
            body = {"schema": "oversight-v2-now/v1", "status": "ok"}
        else:
            body = {"schema": "oversight-source/v1", "status": "ok", "data": {}}
        return {"reachable": True, "status_code": 200, "latency_ms": 10, "error": None, "json": body}

    monkeypatch.setattr(pipes_ev, "_probe_loopback_json", fake_probe)
    live_checks = {c["check_id"]: c for c in pipes_ev._eval_live_bff_feeds(offline=False)}
    assert live_checks["pipes.oversight_v2_upstream_circuit_breakers"]["verdict"] == "pass"
    assert live_checks["pipes.oversight_v2_upstream_circuit_breakers"]["details"]["mode"] == "unified_2_process_inproc"
    assert live_checks["pipes.canonical_feed_contracts"]["verdict"] == "pass"

    # Active stream fresh + archived loop_memory old -> pass; active stream old -> warn
    ora = tmp_path / "oracle_system"
    lab = tmp_path / "a_bgt_rsi"
    (ora / "state" / "campaigns").mkdir(parents=True)
    (lab / "run_state").mkdir(parents=True)
    (lab / "memory").mkdir(parents=True)
    fw = lab / "run_state" / "research_flywheel_cycles.jsonl"
    fw.write_text('{"cycle":1}\n', encoding="utf-8")
    arch = lab / "memory" / "loop_memory.jsonl"
    arch.write_text('{"iteration_id":"legacy"}\n', encoding="utf-8")
    old_ts = time.time() - (25 * 86400)
    os.utime(arch, (old_ts, old_ts))

    lab_checks = {c["check_id"]: c for c in pipes_ev._eval_lab_and_publication(ora, lab, deep=False)}
    assert lab_checks["pipes.lab_operational_streams"]["verdict"] == "pass"
    assert "loop_memory:25d" in lab_checks["pipes.lab_operational_streams"]["observed"]

    os.utime(fw, (old_ts, old_ts))
    lab_checks_stale = {c["check_id"]: c for c in pipes_ev._eval_lab_and_publication(ora, lab, deep=False)}
    assert lab_checks_stale["pipes.lab_operational_streams"]["verdict"] == "warn"
    assert "research_flywheel_cycles:25d" in lab_checks_stale["pipes.lab_operational_streams"]["observed"]
