"""Tests for project_pages safe coercion, Pi firewall inspection, systemd units, and live read-only ingest."""
from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import ingest_apparatus as ia  # noqa: E402
import project_pages as pp  # noqa: E402
import project_summary as ps  # noqa: E402


def test_synthesize_spawn_entities_coerces_dict_and_list_child_summary(tmp_path: Path, monkeypatch):
    ledger = tmp_path / "spawn.jsonl"
    long_dict = {"status": "ok", "count": 3, "detail": "x" * 500}
    rows = [
        {
            "timestamp": None,
            "spawn_id": "SP-DICT",
            "parent_task_id": "parent-1",
            "child_task_id": "child-dict",
            "status": "spawned",
            "contract": {
                "task_statement": "Check structured spawn fields",
                "done_condition": "No KeyError",
                "skill_subset": ["validate"],
                "authority_cap": {"mode": "read-only"},
                "budget": {"wall_time_seconds": 30},
            },
        },
        {
            "timestamp": "2026-11-21T00:00:00Z",
            "spawn_id": "SP-DICT",
            "status": "completed",
            "result": {
                "done_condition_check": {"verdict": "pass"},
                "child_summary": long_dict,
            },
        },
        {
            "timestamp": "2026-11-21T01:00:00Z",
            "spawn_id": "SP-LIST",
            "status": "completed",
            "contract": {},
            "result": {"child_summary": ["a", "b"]},
        },
    ]
    ledger.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    monkeypatch.setattr(pp, "SPAWN_LEDGER", ledger)

    entities, edges = pp.synthesize_spawn_entities({"validate": "skill-validate"}, {})
    by_slug = {e["slug"]: e for e in entities}
    assert "spawn-sp-dict" in by_slug and "spawn-sp-list" in by_slug
    dict_body = by_slug["spawn-sp-dict"]["body"]
    expected_prefix = json.dumps(long_dict, ensure_ascii=False, sort_keys=True)[:400]
    assert f"**Child summary:** {expected_prefix}" in dict_body
    assert '**Child summary:** ["a", "b"]' in by_slug["spawn-sp-list"]["body"]
    assert any(e["src"] == "spawn-sp-dict" and e["dst"] == "skill-validate" for e in edges)


def test_project_summary_pi_firewall_and_attribution_note(tmp_path: Path, monkeypatch):
    absent = tmp_path / "missing-pi-skills"
    res_absent = ps.inspect_pi_firewall(absent)
    assert res_absent["status"] == "unmeasured"
    assert res_absent["checked"] is False
    assert res_absent["violations"] == []

    clean_dir = tmp_path / "pi-clean"
    clean_dir.mkdir()
    for skill in ("validate", "run-log"):
        (clean_dir / skill).symlink_to(REPO / ".agents" / "skills" / skill)
    res_clean = ps.inspect_pi_firewall(clean_dir)
    assert res_clean["status"] == "intact"
    assert res_clean["checked"] is True
    assert res_clean["skill_count"] == 2
    assert res_clean["violations"] == []

    breached_dir = tmp_path / "pi-breached"
    breached_dir.mkdir()
    (breached_dir / "validate").symlink_to(REPO / ".agents" / "skills" / "validate")
    (breached_dir / "lab-ui").symlink_to(REPO / ".agents" / "skills" / "lab-ui")
    res_breached = ps.inspect_pi_firewall(breached_dir)
    assert res_breached["status"] == "breached"
    assert len(res_breached["violations"]) == 1
    assert res_breached["violations"][0]["skill"] == "lab-ui"

    monkeypatch.setattr(ps, "PI_SKILLS_DIR", breached_dir)
    summary_breached = ps.build_summary()
    fw_b = summary_breached["status_strip"]["firewall"]
    assert fw_b["status"] == "breached"
    assert fw_b["violations"] >= 1
    assert "lab-ui" in fw_b["pi_violations"]
    assert summary_breached["status_strip"]["system"] == "critical"
    assert "P-008" not in summary_breached["attribution"]["note"]

    monkeypatch.setattr(ps, "PI_SKILLS_DIR", absent)
    summary_unmeasured = ps.build_summary()
    assert summary_unmeasured["status_strip"]["firewall"]["status"] == "unmeasured"
    assert "P-008" not in summary_unmeasured["attribution"]["note"]


def test_systemd_units_harden_loopback_and_supervise_watcher():
    brain = (REPO / "systemd/user/brain.service").read_text(encoding="utf-8")
    assert "--host 127.0.0.1" in brain
    assert "--host 0.0.0.0" not in brain

    watch = (REPO / "systemd/user/brain-watch.service").read_text(encoding="utf-8")
    for token in (
        "Type=simple",
        "scripts/watch_brain.py",
        "Restart=on-failure",
        "RestartSec=30s",
        "MemoryMax=1G",
        "run_state/brain-watch-systemd.log",
    ):
        assert token in watch


def test_live_mailbox_and_skill_signals_ingest_and_project_read_only():
    lab_state = REPO.parent / "a_bgt_rsi" / "run_state"
    mb = lab_state / "oracle_nara_mailbox.jsonl"
    sig = lab_state / "skill_signals.jsonl"
    if not (mb.is_file() and sig.is_file()):
        pytest.skip("live a_bgt_rsi run_state ledgers not present")

    mb_pairs = ia.ingest_one(mb, set(), strict=True)
    sig_pairs = ia.ingest_one(sig, set(), strict=True)
    assert len(mb_pairs) > 0
    assert len(sig_pairs) > 0

    for entry, _src in mb_pairs + sig_pairs:
        entity = pp.entity_from_narrative(entry)
        page = pp.render_page(entity, [], [])
        assert entity["slug"] and page.startswith("---")

    for entry, _src in mb_pairs:
        if "sealed=True" in entry["observed"]:
            assert "[redacted private_campaign]" in entry["intent"]
            for tok in ia._SEALED_SUBSTRINGS:
                assert tok not in entry["intent"]


def test_project_pages_cli_retired_writes_zero_files(tmp_path: Path, monkeypatch, capsys):
    """D2b: running project_pages.py is a clean no-op that writes 0 files."""
    pages_dir = tmp_path / "memory" / "brain" / "pages"
    index_path = tmp_path / "memory" / "brain" / "view" / "index.json"
    monkeypatch.setattr(pp, "PAGES", pages_dir)
    monkeypatch.setattr(pp, "INDEX", index_path)

    assert pp.PAGES_GENERATION_RETIRED is True
    assert pp.main([]) == 0
    assert pp.main(["--dry-run", "--apparatus-pages-cap", "50"]) == 0
    out = capsys.readouterr().out
    assert "retired (D2b)" in out
    assert not pages_dir.exists()
    assert not index_path.exists()


def test_watch_brain_pipeline_excludes_project_pages(monkeypatch):
    """D2b: watch_brain.run_pipeline runs ingest -> project_map -> project_summary -> render_brain."""
    import watch_brain as wb  # noqa: E402

    executed: list[str] = []

    def fake_run_step(cmd, label):
        executed.append(label)
        return True, f"{label}: ok"

    monkeypatch.setenv("BRAIN_AUTODRIFT", "0")
    monkeypatch.setattr(wb, "run_step", fake_run_step)
    assert wb.run_pipeline() is True
    assert executed == ["ingest", "project_map", "project_summary", "render_brain"]
    assert "project_pages" not in executed
