"""Tests for the system-eval skill and deterministic 4-pillar evaluator."""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import sys
from unittest import mock

import pytest

REPO = Path(__file__).resolve().parents[1]
SKILL_DIR = REPO / ".agents" / "skills" / "system-eval"
SCRIPT_PATH = SKILL_DIR / "scripts" / "evaluate_system.py"


def _load_evaluator():
    spec = importlib.util.spec_from_file_location("system_eval_script", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["system_eval_script"] = mod
    spec.loader.exec_module(mod)
    return mod


ev = _load_evaluator()


def _build_fixture_portfolio(tmp_path: Path) -> dict[str, Path]:
    projects = tmp_path / "projects"
    home = tmp_path / "home"
    oracle = projects / "oracle_system"
    hourglass = projects / "hourglass"
    lab = projects / "a_bgt_rsi"
    agent = projects / "agent_system"

    # 1. Oracle fixture
    (oracle / "state").mkdir(parents=True)
    (oracle / ".claude").mkdir(parents=True)
    (oracle / "state" / "charter.json").write_text(json.dumps({"mission": "MISSION-v1.0", "scope": "SCOPE-v1.4"}), encoding="utf-8")
    (oracle / "state" / "events.jsonl").write_text(json.dumps({"event_id": "evt_1", "type": "checkpoint"}) + "\n", encoding="utf-8")
    (oracle / ".claude" / "settings.json").write_text(
        json.dumps({"permissions": {"deny": ["mcp__robinhood__*", "mcp__robinhood-trading__*"]}}),
        encoding="utf-8",
    )
    (oracle / "state" / "project_registry.json").write_text(
        json.dumps({
            "schema": "https://oracle.local/schema/project-registry/v1",
            "projects": [
                {"project_id": "oracle_system", "path": str(oracle)},
                {"project_id": "hourglass", "path": str(hourglass)},
                {"project_id": "a_bgt_rsi", "path": str(lab)},
                {"project_id": "agent_system", "path": str(agent)},
            ],
        }),
        encoding="utf-8",
    )

    # 2. Hourglass fixture (with mocked pin constants matching synthetic Ring-0 bytes)
    (hourglass / "hourglass").mkdir(parents=True)
    (hourglass / "state" / "hourglass").mkdir(parents=True)
    (hourglass / "state" / "derived").mkdir(parents=True)
    (hourglass / "hourglass" / "engine.py").write_bytes(b"# pinned engine\n")
    (hourglass / "hourglass" / "guard.py").write_bytes(b"# pinned guard\n")
    mandate_body = {"schema": "hourglass-mandate/v1", "scope": "SCOPE-v1.4", "status": "ratified_active"}
    m_sha = hashlib.sha256(
        json.dumps(mandate_body, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    ).hexdigest()
    mandate_body["mandate_sha256"] = m_sha
    (hourglass / "state" / "hourglass" / "capital_mandate.json").write_text(json.dumps(mandate_body), encoding="utf-8")
    (hourglass / "state" / "derived" / "hourglass_monitor.json").write_text(
        json.dumps({
            "verdict": "HEALTHY",
            "generated_at": "2026-12-25T21:20:00Z",
            "action_reasons": [],
            "watch_reasons": [],
            "preflight": {"passed": True, "passed_gates": 8, "total_gates": 8},
            "launcher": {"commands": {"market-tick": "loaded", "eod-reconcile": "loaded"}},
            "services": [{"id": "live_loop", "status": "healthy", "today_passed": 4, "today_failed": 0}],
        }),
        encoding="utf-8",
    )

    # 3. Lab fixture
    (lab / "config").mkdir(parents=True)
    (lab / "run_state").mkdir(parents=True)
    (lab / ".agents" / "skills").mkdir(parents=True)
    (lab / "config" / "model_deployment.json").write_text(
        json.dumps({"model": "mistralai/Mistral-5-Nano-95B-A7B-MXFP4", "context_length": 32768}),
        encoding="utf-8",
    )
    (lab / "run_state" / "active_research_focus.json").write_text(
        json.dumps({"receipt_sha256": "a" * 64, "schema_version": "research-focus/v1"}),
        encoding="utf-8",
    )

    # 4. Agent Skills fixture + harness symlinks + Pi runtime firewall
    for sk_name, is_safe in (("validate", "true"), ("system-eval", "false")):
        sk_dir = agent / ".agents" / "skills" / sk_name
        sk_dir.mkdir(parents=True)
        (sk_dir / "SKILL.md").write_text(
            f"---\nname: {sk_name}\nlayer: {'A' if is_safe == 'true' else 'B'}\n"
            f"runtime-safe: {is_safe}\npack: core\ndescription: Fixture skill.\n---\n\n# {sk_name}\n",
            encoding="utf-8",
        )
        for tdir in (
            home / ".gemini" / "config" / "skills",
            home / ".claude" / "skills",
            home / ".codex" / "skills",
            lab / ".agents" / "skills",
        ):
            tdir.mkdir(parents=True, exist_ok=True)
            (tdir / sk_name).symlink_to(sk_dir, target_is_directory=True)

    pi_skills = home / ".pi" / "agent" / "skills"
    pi_skills.mkdir(parents=True)
    (pi_skills / "validate").symlink_to(agent / ".agents" / "skills" / "validate", target_is_directory=True)

    return {
        "projects": projects,
        "home": home,
        "oracle": oracle,
        "hourglass": hourglass,
        "lab": lab,
        "agent": agent,
        "mandate_sha": m_sha,
        "engine_sha": hashlib.sha256(b"# pinned engine\n").hexdigest(),
        "guard_sha": hashlib.sha256(b"# pinned guard\n").hexdigest(),
    }


def test_skill_files_and_runbook_exist():
    assert (SKILL_DIR / "SKILL.md").is_file()
    assert (SKILL_DIR / "references" / "pillar-runbook.md").is_file()
    assert SCRIPT_PATH.is_file()


def test_healthy_four_pillar_offline_evaluation_passes(tmp_path: Path):
    fx = _build_fixture_portfolio(tmp_path)
    with (
        mock.patch.object(ev, "RATIFIED_MANDATE_SHA256", fx["mandate_sha"]),
        mock.patch.object(ev, "PINNED_ENGINE_SHA256", fx["engine_sha"]),
        mock.patch.object(ev, "PINNED_GUARD_SHA256", fx["guard_sha"]),
    ):
        report = ev.evaluate_full_system(
            projects_root=fx["projects"],
            home_dir=fx["home"],
            offline=True,
        )
    assert report["schema"] == ev.EVAL_SCHEMA
    assert report["authority_effect"] == "none_read_only_evaluation"
    assert report["overall_verdict"] == "pass"
    for p in ("oracle", "hourglass", "lab", "agent_skills"):
        assert report["pillars"][p]["verdict"] == "pass"
    md = ev.render_markdown_report(report)
    assert "# Full-System Evaluation (`PASS`)" in md


def test_hourglass_s1_stop_and_kill_switch_and_blind_queue_faults_fail_independently(tmp_path: Path):
    fx = _build_fixture_portfolio(tmp_path)
    (fx["hourglass"] / "state" / "hourglass" / "KILL_SWITCH").write_text("halted\n", encoding="utf-8")
    (fx["hourglass"] / "state" / "derived" / "hourglass_monitor.json").write_text(
        json.dumps({
            "verdict": "ACTION_REQUIRED",
            "generated_at": "2026-12-25T21:20:35Z",
            "action_reasons": ["MISSING_S1_BROKER_STOP: unprotected live positions QQQM", "EQUITY_ORDER_RECONCILIATION_REQUIRED"],
            "watch_reasons": [],
            "preflight": {"passed": True, "passed_gates": 8, "total_gates": 8},
            "launcher": {"commands": {"market-tick": "loaded", "eod-reconcile": "loaded"}},
        }),
        encoding="utf-8",
    )
    (fx["hourglass"] / "state" / "hourglass" / "backtest_queue.jsonl").write_text(
        json.dumps({"schema": "hourglass-backtest-spec/v1", "theory": "../a_bgt_rsi/leak"}) + "\n",
        encoding="utf-8",
    )
    with (
        mock.patch.object(ev, "RATIFIED_MANDATE_SHA256", fx["mandate_sha"]),
        mock.patch.object(ev, "PINNED_ENGINE_SHA256", fx["engine_sha"]),
        mock.patch.object(ev, "PINNED_GUARD_SHA256", fx["guard_sha"]),
    ):
        report = ev.evaluate_full_system(projects_root=fx["projects"], home_dir=fx["home"], offline=True)
    assert report["overall_verdict"] == "fail"
    by_id = {c["check_id"]: c for c in report["checks"]}
    assert by_id["hourglass.mandate_and_kill_switch"]["verdict"] == "fail"
    assert by_id["hourglass.monitor_and_reconciliation"]["verdict"] == "fail"
    assert by_id["hourglass.blind_backtest_queue"]["verdict"] == "fail"
    # Ring-0 pins still pass independently
    assert by_id["hourglass.ring0_pins"]["verdict"] == "pass"


def test_pi_firewall_violation_and_lab_quota_holds_detected(tmp_path: Path):
    fx = _build_fixture_portfolio(tmp_path)
    # Leak a Layer-B dev-only skill into Pi runtime skills dir
    (fx["home"] / ".pi" / "agent" / "skills" / "system-eval").symlink_to(
        fx["agent"] / ".agents" / "skills" / "system-eval", target_is_directory=True
    )
    # Add a Rule 8 review_unavailable hold and pause file in Lab
    (fx["lab"] / "run_state" / "pause_nara").write_text("paused\n", encoding="utf-8")
    (fx["lab"] / "run_state" / "review_unavailable.json").write_text(
        json.dumps({"reason": "subscription_quota_exhausted"}), encoding="utf-8"
    )
    with (
        mock.patch.object(ev, "RATIFIED_MANDATE_SHA256", fx["mandate_sha"]),
        mock.patch.object(ev, "PINNED_ENGINE_SHA256", fx["engine_sha"]),
        mock.patch.object(ev, "PINNED_GUARD_SHA256", fx["guard_sha"]),
    ):
        report = ev.evaluate_full_system(projects_root=fx["projects"], home_dir=fx["home"], offline=True)
    by_id = {c["check_id"]: c for c in report["checks"]}
    assert by_id["skills.pi_runtime_firewall"]["verdict"] == "fail"
    assert "system-eval" in by_id["skills.pi_runtime_firewall"]["details"]["violations"]
    assert by_id["lab.pauses_and_quota_holds"]["verdict"] == "warn"
    assert "Rule 8" in by_id["lab.pauses_and_quota_holds"]["observed"]


def test_redaction_and_secret_file_refusal(tmp_path: Path):
    secret_env = tmp_path / ".env"
    fake_sk = "sk-" + "1234567890abcdefghijklmnop"
    secret_env.write_text(f"API_KEY={fake_sk}\n", encoding="utf-8")
    assert ev._read_regular_text(secret_env) is None

    acct_secret = tmp_path / ".research-account.secret"
    acct_secret.write_text("acct-999\n", encoding="utf-8")
    assert ev._read_regular_text(acct_secret) is None

    lan_a = ".".join(("10", "0", "0", "99"))
    lan_b = ".".join(("192", "168", "1", "42"))
    tailnet_ip = ".".join(("100", "90", "12", "5"))
    ts_host = "node." + "tail000000." + "ts." + "net"
    fake_bearer = "eyJhbGciOiJIUzI1NiJ9"
    raw = (
        f"Bound on {lan_a}:8765 and {lan_b} and {tailnet_ip} via "
        f"https://{ts_host}:8765 with Bearer {fake_bearer} "
        "and loopback 127.0.0.1:30080"
    )
    cleaned = ev.redact_sensitive_text(raw)
    assert lan_a not in cleaned
    assert lan_b not in cleaned
    assert tailnet_ip not in cleaned
    assert ts_host not in cleaned
    assert fake_bearer not in cleaned
    assert "<REDACTED_PRIVATE_IP>" in cleaned
    assert "<REDACTED_TS_HOST>" in cleaned
    assert "<REDACTED_SECRET>" in cleaned
    assert "127.0.0.1:30080" in cleaned

    with pytest.raises(ValueError, match="non-loopback"):
        ev._probe_loopback_http(f"http://{lan_a}:8765/api/status")


def test_two_process_topology_and_scope_v16_labels(tmp_path: Path):
    assert ev.RATIFIED_MANDATE_SHA256 == "ceceab75635d1e0ef035f96454604dc8f0daad137e064fa97cb4e1d37388b7b3"
    assert ev.PINNED_ENGINE_SHA256 == "268aac657f5508db719baa4300f065a115a7ca33e8c1117d99a56e12ee62e8ac"
    assert "oracle-portal.service" not in ev.PERSISTENT_DAEMON_UNITS
    assert "oracle-memory-cockpit.service" not in ev.PERSISTENT_DAEMON_UNITS
    assert "oversight-v2.service" in ev.PERSISTENT_DAEMON_UNITS
    assert "oversight-v2-preview.service" in ev.PERSISTENT_DAEMON_UNITS
    assert "oracle-loop-cycle.timer" in ev.FORBIDDEN_UNISOLATED_TIMERS

    def fake_unit(unit: str) -> dict[str, str]:
        if unit in ("flash-resident.service", "brain.service", "brain-watch.service", "oversight-v2-preview.service"):
            return {"LoadState": "loaded", "ActiveState": "active", "SubState": "running", "Result": "success"}
        return {"LoadState": "not-found", "ActiveState": "inactive", "SubState": "dead", "Result": ""}

    ora = tmp_path / "oracle_system"
    (ora / "state").mkdir(parents=True)
    with (
        mock.patch.object(ev, "_inspect_systemd_unit", side_effect=fake_unit),
        mock.patch.object(ev, "_run_readonly_cmd", return_value={"ok": True, "returncode": 0, "stdout": "", "stderr": "", "duration_ms": 1, "error": None}),
    ):
        checks, _ = ev._eval_cross_system(ora, offline=False)
    by_id = {c["check_id"]: c for c in checks}
    assert by_id["cross.systemd_units_and_timers"]["verdict"] == "pass"
