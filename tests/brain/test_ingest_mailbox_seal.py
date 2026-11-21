"""Verify Rule 10 / D-089 seal propagation across mailbox replies, receipts, close notes, and incremental runs."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import ingest_apparatus as ia  # noqa: E402


def test_mailbox_seal_redacts_replies_receipts_close_notes_and_survives_incremental_ingest(tmp_path: Path):
    mb = tmp_path / "oracle_nara_mailbox.jsonl"
    rows = [
        {"schema": "oracle-nara-mailbox/v1", "seq": 1, "msg_id": "oracle-focus", "ts": "2026-11-01T00:00:00Z",
         "actor": "oracle", "to": "all", "kind": "note",
         "body": {"focus": {"focus_id": "priv-camp-v1"}, "refs": ["campaign-doc://" + "a" * 64 + "/design"]}},
        {"schema": "oracle-nara-mailbox/v1", "seq": 2, "msg_id": "oracle-item-1", "ts": "2026-11-01T01:00:00Z",
         "actor": "oracle", "to": "nara", "kind": "plan_item",
         "body": {"private_campaign": True, "title": "SECRET_PLAN_TITLE"}},
        {"schema": "oracle-nara-mailbox/v1", "seq": 3, "msg_id": "claude-rev-1", "ts": "2026-11-01T02:00:00Z",
         "actor": "claude", "to": "oracle", "kind": "review", "in_reply_to": "oracle-item-1",
         "body": {"verdict": "accept", "summary": "SECRET_CLAUDE_REVIEW_QUOTE"}},
        {"schema": "oracle-nara-mailbox/v1", "seq": 4, "msg_id": "nara-rcpt-1", "ts": "2026-11-01T03:00:00Z",
         "actor": "nara", "to": "oracle", "kind": "receipt", "in_reply_to": "oracle-item-1",
         "body": {"state": "validated", "summary": "SECRET_RECEIPT_DETAILS"}},
        {"schema": "oracle-nara-mailbox/v1", "seq": 5, "msg_id": "oracle-close-1", "ts": "2026-11-01T23:00:00Z",
         "actor": "oracle", "to": "all", "kind": "note",
         "body": {"title": "DAY CLOSED", "summary": "priv-camp-v1 SECRET_CLOSE_SUMMARY"}},
        {"schema": "oracle-nara-mailbox/v1", "seq": 6, "msg_id": "public-note-1", "ts": "2026-11-02T00:00:00Z",
         "actor": "oracle", "to": "all", "kind": "note", "signal_class": "misuse",
         "body": {"title": "PUBLIC_INFRA_NOTE"}},
    ]
    mb.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    report: dict = {}
    pairs = ia.ingest_one(mb, set(), strict=True, signal_report=report)
    assert len(pairs) == 6
    text_blob = json.dumps([entry for entry, _ in pairs])
    for secret in ("SECRET_PLAN_TITLE", "SECRET_CLAUDE_REVIEW_QUOTE", "SECRET_RECEIPT_DETAILS", "SECRET_CLOSE_SUMMARY"):
        assert secret not in text_blob
    assert "PUBLIC_INFRA_NOTE" in text_blob
    assert report.get("counts") == {"non_signal:overlapping_non_signal": 1}

    with mb.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({
            "schema": "oracle-nara-mailbox/v1", "seq": 7, "msg_id": "claude-rev-2",
            "ts": "2026-11-02T01:00:00Z", "actor": "claude", "to": "oracle", "kind": "review",
            "in_reply_to": "oracle-item-1", "body": {"verdict": "amend", "summary": "SECRET_INCREMENTAL_REPLY"},
        }) + "\n")
    existing = {(mb.name, idx) for idx in range(1, 7)}
    inc_pairs = ia.ingest_one(mb, existing, strict=True)
    assert len(inc_pairs) == 1
    assert "SECRET_INCREMENTAL_REPLY" not in json.dumps(inc_pairs[0][0])
    assert "sealed=True" in inc_pairs[0][0]["observed"]
