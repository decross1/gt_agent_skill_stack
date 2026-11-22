"""Roundtrip verification: qa_gate + record_agent_trace -> verify_reharness_qualifications."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
DESIGN_DIR = ROOT / "design"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_qa_gate_and_record_agent_trace_rows_verify_end_to_end(tmp_path: Path):
    qa_gate = _load("qa_gate_rt", DESIGN_DIR / "scripts" / "qa_gate.py")
    trace_mod = _load("record_agent_trace_rt", DESIGN_DIR / "scripts" / "record_agent_trace.py")
    verify_mod = _load("verify_reharness_rt", ROOT / "scripts" / "verify_reharness_qualifications.py")

    slop_html = tmp_path / "slop.html"
    slop_html.write_text(
        "<!doctype html><html><body><main>"
        + "".join(f"<dl><dt>k{i}</dt><dd>UNKNOWN</dd></dl>" for i in range(30))
        + "</main></body></html>",
        encoding="utf-8",
    )
    slop_report = qa_gate.inspect_html_bundle(slop_html)
    assert slop_report["passed"] is False

    clean_css = (DESIGN_DIR / "system.md").read_text(encoding="utf-8")
    (tmp_path / "styles.css").write_text(
        clean_css + "\nbody { overflow-x: hidden; font-variant-numeric: tabular-nums; }\n",
        encoding="utf-8",
    )
    clean_html = tmp_path / "clean.html"
    clean_html.write_text(
        '<!doctype html><html><head><link rel="stylesheet" href="/styles.css"></head>'
        '<body><main><span class="status-pill">observed</span></main></body></html>',
        encoding="utf-8",
    )
    clean_report = qa_gate.inspect_html_bundle(clean_html)
    assert clean_report["passed"] is True

    row1 = qa_gate.format_reharness_qualification(
        slop_report, skill_name="lab-ui-build", prev_sha256=verify_mod.ZERO, repo_root=ROOT
    )
    row2 = qa_gate.format_reharness_qualification(
        clean_report, skill_name="lab-ui-review", prev_sha256=row1["row_sha256"], repo_root=ROOT
    )
    row3 = trace_mod.build_qualification_row(
        qualification_id="qual:ui:trace:001",
        prev_sha256=row2["row_sha256"],
        skill_path=".agents/skills/agent-viz/SKILL.md",
        trigger_run_ref="reharness_schema_roundtrip",
        applies_when=[{"feature": "ui_surface_static_bundle", "op": "==", "value": True}],
        falsified_when=[{"feature": "dl_term_count", "op": ">", "value": 24}],
        scope_narrowing="Prefer structured tables over repetitive dl dumps.",
        repo_root=ROOT,
    )

    for row in (row1, row2, row3):
        assert set(row) == verify_mod.FIELDS
        assert row["schema"] == "reharness-qualification/v1"

    ledger = tmp_path / "qualifications.jsonl"
    ledger.write_text("".join(json.dumps(r) + "\n" for r in (row1, row2, row3)), encoding="utf-8")
    result = verify_mod.verify_qualifications(ledger, ROOT)
    assert result["errors"] == []
    assert result["valid_count"] == 3
    assert result["chain_tip_sha256"] == row3["row_sha256"]
    assert {item["skill_path"] for item in result["qualified_skills"]} == {
        ".agents/skills/lab-ui-build/SKILL.md",
        ".agents/skills/lab-ui-review/SKILL.md",
        ".agents/skills/agent-viz/SKILL.md",
    }


@pytest.mark.parametrize("bad_pred", [
    [{"field": "unknown_badge_ratio", "op": ">", "value": 0.05}],
    [{"feature": "unknown_badge_ratio", "op": "in", "value": 1}],
    [{"feature": "surface_kind", "op": "==", "value": "portal_8790"}],
    [{"feature": "unknown_badge_ratio", "op": ">", "value": float("nan")}],
    [],
])
def test_build_qualification_row_rejects_nonconforming_predicates_and_paths(bad_pred):
    trace_mod = _load("record_agent_trace_neg", DESIGN_DIR / "scripts" / "record_agent_trace.py")
    with pytest.raises(ValueError):
        trace_mod.build_qualification_row(
            qualification_id="qual:bad",
            skill_path=".agents/skills/lab-ui-build/SKILL.md",
            trigger_run_ref="neg",
            applies_when=[{"feature": "ui_surface_static_bundle", "op": "==", "value": True}],
            falsified_when=bad_pred,
            scope_narrowing="narrow",
            repo_root=ROOT,
        )
    with pytest.raises(ValueError):
        trace_mod.build_qualification_row(
            qualification_id="qual:badpath",
            skill_path="./.agents/skills/lab-ui-build/SKILL.md",
            trigger_run_ref="neg",
            applies_when=[{"feature": "ui_surface_static_bundle", "op": "==", "value": True}],
            falsified_when=[{"feature": "dl_term_count", "op": ">", "value": 24}],
            scope_narrowing="narrow",
            repo_root=ROOT,
        )


def test_project_summary_inspect_reharness_qualifications_honest_states(tmp_path: Path, monkeypatch):
    if str(ROOT / "scripts") not in sys.path:
        sys.path.insert(0, str(ROOT / "scripts"))
    import project_summary as ps  # noqa: E402

    trace_mod = _load("record_agent_trace_ps", DESIGN_DIR / "scripts" / "record_agent_trace.py")
    verify_mod = _load("verify_reharness_ps", ROOT / "scripts" / "verify_reharness_qualifications.py")

    absent_path = tmp_path / "missing_qualifications.jsonl"
    res_absent = ps.inspect_reharness_qualifications(absent_path, ROOT)
    assert res_absent["present"] is False
    assert res_absent["status"] == "absent"
    assert res_absent["row_count"] == 0 and res_absent["valid"] is None

    ledger = tmp_path / "reharness_qualifications.jsonl"
    ledger.write_text("", encoding="utf-8")
    res_empty = ps.inspect_reharness_qualifications(ledger, ROOT)
    assert res_empty["present"] is True
    assert res_empty["status"] == "empty"
    assert res_empty["row_count"] == 0 and res_empty["valid"] is False

    row = trace_mod.build_qualification_row(
        qualification_id="qual:ui:summary:001",
        prev_sha256=verify_mod.ZERO,
        skill_path=".agents/skills/agent-viz/SKILL.md",
        trigger_run_ref="summary_telemetry_test",
        applies_when=[{"feature": "ui_surface_static_bundle", "op": "==", "value": True}],
        falsified_when=[{"feature": "dl_term_count", "op": ">", "value": 24}],
        scope_narrowing="Structured table preferred.",
        repo_root=ROOT,
    )
    ledger.write_text(json.dumps(row) + "\n", encoding="utf-8")
    res_ok = ps.inspect_reharness_qualifications(ledger, ROOT)
    assert res_ok["status"] == "verified"
    assert res_ok["valid"] is True and res_ok["row_count"] == 1 and res_ok["valid_count"] == 1
    assert res_ok["chain_tip_sha256"] == row["row_sha256"]

    bad = dict(row, scope_narrowing="tampered")
    ledger.write_text(json.dumps(bad) + "\n", encoding="utf-8")
    res_bad = ps.inspect_reharness_qualifications(ledger, ROOT)
    assert res_bad["status"] == "invalid"
    assert res_bad["valid"] is False and res_bad["valid_count"] == 0 and res_bad["errors"]

    monkeypatch.setattr(ps, "REHARNESS_QUALIFICATIONS", absent_path)
    summary = ps.build_summary()
    assert summary["reharness_qualifications"]["status"] == "absent"
