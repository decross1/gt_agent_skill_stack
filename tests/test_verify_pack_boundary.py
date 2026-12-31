"""Composition and hostile-input controls for the two manifest profiles."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import verify_pack_boundary as verifier


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    shutil.copy2(REPO / "BOUNDARY.md", root / "BOUNDARY.md")
    shutil.copytree(REPO / ".agents/skills", root / ".agents/skills")
    shutil.copy2(REPO / ".agents/PACKS.md", root / ".agents/PACKS.md")
    shutil.copytree(REPO / "packs", root / "packs")
    return root


def test_real_checkout_and_fixture_have_exact_runtime_projection(repo):
    for root in [REPO, repo]:
        result = verifier.verify_pack_boundary(root)
        assert result["ok"] is True
        assert {k: len(v) for k, v in result["packs"].items()} == {
            "core": 3, "design": 1}
        assert result["packs"]["core"] == ["gate-check", "run-log", "validate"]
        assert result["packs"]["design"] == ["lab-ui"]
        assert result["total_skills"] == 9
        assert result["manifested_skills"] == 4
        assert result["excluded_dev_core"] == [
            "data-pipes-eval",
            "design-grill",
            "fleet-orchestrator",
            "system-eval",
            "ui-eval",
        ]
        assert result["runtime_conformance_verified"] is False


def test_read_only_deterministic_result_binds_consumed_bytes(repo):
    before = {str(p.relative_to(repo)): p.read_bytes() for p in repo.rglob("*") if p.is_file()}
    result = verifier.verify_pack_boundary(repo)
    assert result == verifier.verify_pack_boundary(repo)
    assert len(result["input_sha256"]) == 13
    for name, digest in result["input_sha256"].items():
        assert digest == hashlib.sha256(before[name]).hexdigest()
    assert before == {str(p.relative_to(repo)): p.read_bytes() for p in repo.rglob("*") if p.is_file()}


@pytest.mark.parametrize("pack", ["core", "design"])
def test_missing_empty_or_incomplete_manifest_fails_closed(repo, pack):
    path = repo / "packs" / (pack + ".txt")
    original = path.read_text()
    path.unlink()
    with pytest.raises(verifier.BoundaryError):
        verifier.verify_pack_boundary(repo)
    path.write_text("# comments only\n")
    with pytest.raises(verifier.BoundaryError):
        verifier.verify_pack_boundary(repo)
    if pack == "core":
        lines = original.splitlines()
        first = next(line for line in lines if line and not line.startswith("#"))
        path.write_text("\n".join(line for line in lines if line != first) + "\n")
        with pytest.raises(verifier.BoundaryError):
            verifier.verify_pack_boundary(repo)


@pytest.mark.parametrize("pack", ["core", "design"])
def test_duplicate_manifest_entries_fail_closed(repo, pack):
    path = repo / "packs" / (pack + ".txt")
    text = path.read_text()
    first = next(line for line in text.splitlines() if line and not line.startswith("#"))
    path.write_text(text + first + "\n")
    with pytest.raises(verifier.BoundaryError, match="duplicate"):
        verifier.verify_pack_boundary(repo)


@pytest.mark.parametrize("entry", ["../lab-ui", "/tmp/lab-ui", "design/lab-ui", "Lab-ui", "missing-skill"])
def test_invalid_or_unknown_manifest_entries_fail_closed(repo, entry):
    path = repo / "packs/design.txt"
    path.write_text(path.read_text() + entry + "\n")
    with pytest.raises(verifier.BoundaryError):
        verifier.verify_pack_boundary(repo)


@pytest.mark.parametrize("skill", ["lab-ui", "data-pipes-eval", "design-grill", "fleet-orchestrator", "system-eval", "ui-eval", "ship", "brain-recall"])
def test_dev_only_skill_cannot_enter_runtime_manifest(repo, skill):
    path = repo / "packs/core.txt"
    path.write_text(path.read_text() + skill + "\n")
    with pytest.raises(verifier.BoundaryError):
        verifier.verify_pack_boundary(repo)


def test_cross_pack_duplicate_or_extra_manifest_rejected(repo):
    path = repo / "packs/design.txt"
    path.write_text(path.read_text() + "validate\n")
    with pytest.raises(verifier.BoundaryError):
        verifier.verify_pack_boundary(repo)
    path.write_text((REPO / "packs/design.txt").read_text())
    (repo / "packs/extra.txt").write_text("lab-ui\n")
    with pytest.raises(verifier.BoundaryError):
        verifier.verify_pack_boundary(repo)


@pytest.mark.parametrize("before,after", [
    ("layer: A", "layer: B"), ("runtime-safe: true", "runtime-safe: false"),
    ("runtime-safe: true", "runtime-safe: True"), ("pack: core", "pack: design"),
    ("name: validate", "name: lab-ui"), ("layer: A", "layer: Z"),
    ("pack: core", "pack: unknown"), ("description:", "missing-description:"),
])
def test_tampered_required_frontmatter_fails_closed(repo, before, after):
    path = repo / ".agents/skills/validate/SKILL.md"
    text = path.read_text()
    assert before in text
    path.write_text(text.replace(before, after, 1))
    with pytest.raises(verifier.BoundaryError):
        verifier.verify_pack_boundary(repo)


@pytest.mark.parametrize("kind", ["absent", "unclosed", "duplicate", "empty", "structured", "empty-body"])
def test_malformed_frontmatter_or_body_is_rejected(repo, kind):
    path = repo / ".agents/skills/validate/SKILL.md"
    text = path.read_text()
    if kind == "absent":
        text = text[4:]
    elif kind == "unclosed":
        text = text.replace("\n---\n", "\n", 1)
    elif kind == "duplicate":
        text = text.replace("\n---\n", "\nruntime-safe: false\n---\n", 1)
    elif kind == "empty":
        text = "---\n---\n# empty\n"
    elif kind == "structured":
        text = text.replace("pack: core", "pack: {value: core}", 1)
    else:
        text = "---" + text.split("---", 2)[1] + "---\n"
    path.write_text(text)
    with pytest.raises(verifier.BoundaryError):
        verifier.verify_pack_boundary(repo)


@pytest.mark.parametrize("skill", ["validate", "lab-ui"])
def test_missing_skill_file_fails_closed(repo, skill):
    (repo / ".agents/skills" / skill / "SKILL.md").unlink()
    with pytest.raises(verifier.BoundaryError):
        verifier.verify_pack_boundary(repo)


def test_unmanifested_skill_and_unrecognized_inventory_entry_fail_closed(repo):
    directory = repo / ".agents/skills/new-skill"
    directory.mkdir()
    text = (repo / ".agents/skills/lab-ui/SKILL.md").read_text()
    (directory / "SKILL.md").write_text(text.replace("name: lab-ui", "name: new-skill", 1))
    with pytest.raises(verifier.BoundaryError):
        verifier.verify_pack_boundary(repo)


@pytest.mark.parametrize("kind", ["changed-name", "missing-heading", "duplicate-heading"])
def test_boundary_declaration_tampering_fails_closed(repo, kind):
    path = repo / "BOUNDARY.md"
    text = path.read_text()
    if kind == "changed-name":
        tick = chr(96)
        text = text.replace(tick + "validate" + tick, tick + "lab-ui" + tick)
    elif kind == "missing-heading":
        text = text.replace("**Runtime-safe core — Layer A**", "**Unknown core**")
    else:
        text += "\n" + text
    path.write_text(text)
    with pytest.raises(verifier.BoundaryError):
        verifier.verify_pack_boundary(repo)


@pytest.mark.parametrize("relative", [
    "BOUNDARY.md", "packs", "packs/core.txt", ".agents", ".agents/PACKS.md", ".agents/skills",
    ".agents/skills/validate", ".agents/skills/validate/SKILL.md",
])
def test_symlink_escape_is_refused_even_with_identical_target_bytes(repo, tmp_path, relative):
    source = repo / relative
    outside = tmp_path / "outside"
    source.rename(outside)
    source.symlink_to(outside, target_is_directory=outside.is_dir())
    with pytest.raises(verifier.BoundaryError):
        verifier.verify_pack_boundary(repo)


def test_symlinked_root_and_internal_symlink_are_also_refused(repo, tmp_path):
    link = tmp_path / "root-link"
    link.symlink_to(repo, target_is_directory=True)
    with pytest.raises(verifier.BoundaryError):
        verifier.verify_pack_boundary(link)
    path = repo / "packs/core.txt"
    target = repo / "core-copy"
    target.write_bytes(path.read_bytes())
    path.unlink()
    path.symlink_to(target)
    with pytest.raises(verifier.BoundaryError):
        verifier.verify_pack_boundary(repo)


def test_file_entry_and_encoding_limits_fail_closed(repo, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(verifier, "MAX_FILE_BYTES", 10)
        with pytest.raises(verifier.BoundaryError):
            verifier.verify_pack_boundary(repo)
    with monkeypatch.context() as m:
        m.setattr(verifier, "MAX_ENTRIES", 0)
        with pytest.raises(verifier.BoundaryError):
            verifier.verify_pack_boundary(repo)
    (repo / "packs/core.txt").write_bytes(b"\xff")
    with pytest.raises(verifier.BoundaryError):
        verifier.verify_pack_boundary(repo)


def test_cli_portability_valid_failure_and_fifo_refusal(repo, tmp_path):
    command = [sys.executable, str(REPO / "scripts/verify_pack_boundary.py")]
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    good = subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, text=True, timeout=5)
    assert good.returncode == 0 and json.loads(good.stdout)["ok"] is True
    assert good.stderr == ""
    path = repo / "packs/core.txt"
    path.unlink()
    os.mkfifo(path)
    bad = subprocess.run(command + ["--repo-root", str(repo)], cwd=tmp_path, env=env,
                         capture_output=True, text=True, timeout=5)
    assert bad.returncode != 0 and json.loads(bad.stdout)["ok"] is False
    assert bad.stderr == ""


def test_skill_and_matching_manifest_deletion_cannot_hide_missing_members(repo):
    shutil.rmtree(repo / ".agents/skills/lab-ui")
    path = repo / "packs/design.txt"
    path.write_text("# empty\n")
    with pytest.raises(verifier.BoundaryError, match="inventory"):
        verifier.verify_pack_boundary(repo)


@pytest.mark.parametrize("kind", ["missing", "duplicate", "member", "count", "total", "heading"])
def test_documented_inventory_must_agree_with_frontmatter_and_manifests(repo, kind):
    path = repo / ".agents/PACKS.md"
    text = path.read_text()
    tick = chr(96)
    if kind == "missing":
        path.unlink()
    else:
        if kind == "duplicate":
            text += "\n" + text
        elif kind == "member":
            text = text.replace("- " + tick + "lab-ui" + tick, "- " + tick + "missing-skill" + tick)
        elif kind == "count":
            text = text.replace("| 1 |", "| 2 |")
        elif kind == "total":
            text = text.replace("Total: 9", "Total: 8")
        else:
            text = text.replace("### " + tick + "design" + tick, "### Unknown")
        path.write_text(text)
    with pytest.raises(verifier.BoundaryError):
        verifier.verify_pack_boundary(repo)


def test_coordinated_frontmatter_and_manifest_relabeling_cannot_override_pack_document(repo):
    skill = repo / ".agents/skills/lab-ui/SKILL.md"
    skill.write_text(skill.read_text().replace("layer: B", "layer: A").replace("runtime-safe: false", "runtime-safe: true").replace("pack: design", "pack: core"))
    design = repo / "packs/design.txt"
    design.write_text("# empty\n")
    core = repo / "packs/core.txt"
    core.write_text(core.read_text() + "lab-ui\n")
    with pytest.raises(verifier.BoundaryError, match="documented pack"):
        verifier.verify_pack_boundary(repo)


@pytest.mark.parametrize("kind", ["skill-addition", "pack-addition", "inventory-replacement"])
def test_directory_changes_after_listing_fail_closed(repo, monkeypatch, kind):
    original = verifier._Snapshot.entries

    def change_after_listing(snapshot, parts):
        names = original(snapshot, parts)
        if kind == "skill-addition" and parts == (".agents", "skills"):
            (repo / ".agents/skills/extra").mkdir()
        elif kind == "pack-addition" and parts == ("packs",):
            (repo / "packs/extra.txt").write_text("lab-ui\n")
        elif kind == "inventory-replacement" and parts == (".agents", "skills"):
            directory = repo / ".agents/skills"
            old = directory.with_name("skills-old")
            directory.rename(old)
            shutil.copytree(old, directory)
        return names

    monkeypatch.setattr(verifier._Snapshot, "entries", change_after_listing)
    with pytest.raises(verifier.BoundaryError, match="changed during capture"):
        verifier.verify_pack_boundary(repo)


@pytest.mark.parametrize("kind", ["file-change", "file-replacement", "skill-replacement", "root-replacement"])
def test_late_input_or_path_replacement_fails_closed(repo, monkeypatch, kind):
    original = verifier._Snapshot.read

    def change_after_last_read(snapshot, parts):
        text = original(snapshot, parts)
        if parts == ("packs", "design.txt"):
            if kind == "file-change":
                path = repo / "BOUNDARY.md"
                path.write_text(path.read_text() + "\n")
            elif kind == "file-replacement":
                path = repo / "BOUNDARY.md"
                path.rename(repo / "old-boundary")
                shutil.copy2(repo / "old-boundary", path)
            elif kind == "skill-replacement":
                path = repo / ".agents/skills/lab-ui"
                old = path.with_name("lab-ui-old")
                path.rename(old)
                shutil.copytree(old, path)
            else:
                old = repo.with_name("old-root")
                repo.rename(old)
                shutil.copytree(old, repo)
        return text

    monkeypatch.setattr(verifier._Snapshot, "read", change_after_last_read)
    with pytest.raises(verifier.BoundaryError, match="changed during capture"):
        verifier.verify_pack_boundary(repo)
