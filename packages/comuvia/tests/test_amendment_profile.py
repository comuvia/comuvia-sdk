"""Tests for ``comuvia.profiles.amendment`` (``org.comuvia.amendment/v1``)."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from comuvia import (
    canonicalize,
    descriptor_content,
    document_span_selector,
    locate_quote,
    new_record,
    reasons,
    reference_to,
    revise,
    snapshot_content,
    table_cell_selector,
    unretained_content,
    verify_bundle,
)
from comuvia.cli import main as cli_main
from comuvia.profiles import amendment as amnd
from comuvia.profiles import dependencies as dp
from comuvia.profiles import edition_review as er


def _make_artifact(rec_id: str, schema: str, payload: dict | bytes, recorded_at: str, *, revision: int = 1, predecessor=None):
    raw = canonicalize(payload) if isinstance(payload, dict) else bytes(payload)
    media = "application/json" if isinstance(payload, dict) else "text/plain; charset=utf-8"
    fields = dict(
        content=descriptor_content(raw, media),
        content_schema=schema,
        origin={"name": "Harbor Dispatch Desk", "locator": "https://harbor-dispatch.example.invalid/desk"},
        published_at={"date": "2027-02-01", "precision": "day"},
        retrieved_at=recorded_at,
        units=[],
        rights_reference={"unknown": "synthetic"},
        access="public",
        locator=f"https://harbor-dispatch.example.invalid/artifacts/{rec_id}.r{revision}.json",
    )
    if revision == 1:
        body = new_record(
            "artifact_descriptor",
            rec_id,
            data_origin="synthetic",
            recorded_by="fixture:harbor-recorder",
            recorded_at=recorded_at,
            **fields,
        )
    else:
        body = revise(
            predecessor,
            data_origin="synthetic",
            recorded_by="fixture:harbor-recorder",
            recorded_at=recorded_at,
            content=fields["content"],
            retrieved_at=recorded_at,
            locator=fields["locator"],
        )
    return body, raw


def _make_snapshot(
    rec_id: str,
    raw: bytes | None,
    recorded_at: str,
    *,
    locator: str | None = None,
    resource_type: str = "web_page",
    media_type: str = "text/plain; charset=utf-8",
):
    if raw is not None:
        content = snapshot_content(raw, media_type)
        captured = ["body"]
        not_captured = []
    else:
        content = unretained_content(
            media_type,
            byte_length={"unknown": "not_retained", "note": "platform terms restrict full page retention"},
            digest={"unknown": "not_retained", "note": "platform terms restrict full page retention"},
        )
        captured = []
        not_captured = ["body"]
    body = new_record(
        "resource_snapshot",
        rec_id,
        data_origin="synthetic",
        recorded_by="fixture:harbor-recorder",
        recorded_at=recorded_at,
        resource_type=resource_type,
        locator=locator or f"https://harbor-dispatch.example.invalid/captures/{rec_id}",
        captured_at=recorded_at,
        source_published_at={"date": "2027-02-01", "precision": "day"},
        source_version="1",
        content=content,
        language="en",
        captured_assets=captured,
        not_captured=not_captured,
    )
    return body, raw


def _make_review(
    rec_id: str,
    edition: str,
    members: list[tuple[str, dict]],
    destinations: list[str],
    *,
    status: str = "approved",
    decided_at: str = "2027-02-01T12:00:00Z",
    decided_by: str = "fixture:desk-editor",
    recorded_at: str = "2027-02-01T12:00:00Z",
    predecessor=None,
):
    summary_payload = {"edition": edition, "summary": f"Review summary for {edition}"}
    sum_id = f"sum-{rec_id}"
    sum_rec, sum_bytes = _make_artifact(sum_id, er.SUMMARY, summary_payload, recorded_at)
    review_payload = {
        "edition": edition,
        "members": [{"role": role, "pin": reference_to(rec)} for role, rec in sorted(members, key=lambda x: x[0])],
        "summary": reference_to(sum_rec),
        "status": status,
        "destinations": sorted(destinations),
        "decided_by": decided_by if status != "pending" else {"unknown": "not_decided"},
        "decided_at": decided_at if status != "pending" else {"unknown": "not_decided"},
        "authentication": "none",
        "fixture": True,
        "note": f"Synthetic review for {edition}",
    }
    rev_rec, rev_bytes = _make_artifact(
        rec_id,
        er.REVIEW,
        review_payload,
        recorded_at,
        revision=1 if predecessor is None else predecessor["revision"] + 1,
        predecessor=predecessor,
    )
    return rev_rec, rev_bytes, sum_rec, sum_bytes


def _build_base_edition():
    """Create a synthetic published edition with transcript captions, block-map deck, and tabular ledger."""
    captions_bytes = (
        b"Port Calder handled forty-two thousand container lifts in January, "
        b"while North Basin ferry ramps handled regional roll-on cargo."
    )
    cap_snap, _ = _make_snapshot(
        "snap-calder-captions-en",
        captions_bytes,
        "2027-02-01T10:00:00Z",
        resource_type="transcript",
    )
    quote = "Port Calder handled forty-two thousand container lifts in January"
    asr = new_record(
        "source_assertion",
        "asr-calder-lifts-spoken",
        data_origin="synthetic",
        recorded_by="fixture:harbor-recorder",
        recorded_at="2027-02-01T10:05:00Z",
        resource=reference_to(cap_snap),
        quote={"exact": quote, "verbatim": True, "language": "en", "translation": None},
        selector=locate_quote(quote, captions_bytes, media_time={"start_seconds": 12.0, "end_seconds": 28.5}),
        attributed_to={"name": "Harbor Dispatch Narrator", "basis": "broadcast_caption"},
        assertion_kind="factual_claim",
        stated_probability=None,
    )

    deck_payload = {
        "blocks": {
            "slide-3-note-1": {
                "text": "Container volume covers deep-water berths 1 through 4 (42,000 TEU)."
            }
        }
    }
    deck_rec, deck_bytes = _make_artifact("art-calder-brief-deck", "document-blocks/1", deck_payload, "2027-02-01T10:10:00Z")

    table_payload = {
        "sheets": {
            "Summary": {
                "cells": {
                    "B4": {"value": 42000, "unit": "TEU"},
                    "C4": {"value": 41500, "unit": "TEU"},
                }
            }
        }
    }
    table_rec, table_bytes = _make_artifact("art-calder-table", "tabular-data/1", table_payload, "2027-02-01T10:12:00Z")

    ed_rev, ed_rev_bytes, ed_sum, ed_sum_bytes = _make_review(
        "rev-calder-q1-ed1",
        "calder-q1-ed1",
        [("captions", cap_snap), ("deck", deck_rec), ("table", table_rec)],
        ["linkedin", "web-article", "youtube"],
        decided_at="2027-02-01T12:00:00Z",
        recorded_at="2027-02-01T12:00:00Z",
    )

    timed_segments = {
        amnd.label(amnd.key_of(cap_snap)): [
            {"start_seconds": 0.0, "end_seconds": 11.5, "text": "Opening harbor weather report."},
            {"start_seconds": 12.0, "end_seconds": 28.5, "text": quote + ","},
            {"start_seconds": 29.0, "end_seconds": 45.0, "text": "while North Basin ferry ramps handled regional roll-on cargo."},
        ]
    }
    media_durations = {amnd.label(amnd.key_of(cap_snap)): 120.0}

    records = [cap_snap, asr, deck_rec, table_rec, ed_sum, ed_rev]
    contents = {
        amnd.key_of(cap_snap): captions_bytes,
        amnd.key_of(deck_rec): deck_bytes,
        amnd.key_of(table_rec): table_bytes,
        amnd.key_of(ed_sum): ed_sum_bytes,
        amnd.key_of(ed_rev): ed_rev_bytes,
    }
    return {
        "records": records,
        "contents": contents,
        "cap_snap": cap_snap,
        "asr": asr,
        "deck_rec": deck_rec,
        "table_rec": table_rec,
        "ed_rev": ed_rev,
        "timed_segments": timed_segments,
        "media_durations": media_durations,
    }


def _run_cli(*args: str) -> tuple[int, dict | str]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = cli_main(list(args))
    text = buf.getvalue()
    if "--json" in args and text.strip():
        return code, json.loads(text)
    return code, text


class AmendmentProfileTest(unittest.TestCase):
    def test_clean_edition_and_full_d1_d2_d3_media_time_and_v3_flow(self):
        base = _build_base_edition()
        # Clean edition with no amendments.
        clean = amnd.amendment_status(base["ed_rev"], base["records"], base["contents"])
        self.assertEqual(clean["effective_edition_state"], "clean")
        self.assertEqual(clean["counts"], {"clarification": 0, "scope_note": 0, "erratum": 0, "retraction": 0})
        self.assertEqual(clean["withdrawn_count"], 0)
        self.assertEqual(clean["unremediated"], [])

        # Amendment 1 (scope_note over pinned source_assertion with media_time — D3 + D5).
        am1_payload = {
            "amendment_id": "amnd-calder-scope-001",
            "edition_review": reference_to(base["ed_rev"]),
            "target": {"assertion": reference_to(base["asr"])},
            "kind": "scope_note",
            "scope_boundary": "Includes deep-water container berths 1-4; excludes North Basin roll-on ferry traffic.",
            "disposition": "addendum_only",
            "status": "active",
            "summary": "Clarifies the container-lift scope boundary so ferry ramps are not conflated with TEU lifts.",
            "required_destinations": ["linkedin", "youtube"],
            "issued_by": "editor:harbor-desk",
            "issued_at": "2027-02-02T09:00:00Z",
        }
        am1_rec, am1_bytes = _make_artifact("amnd-calder-scope-001", amnd.AMENDMENT_SCHEMA, am1_payload, "2027-02-02T09:00:00Z")

        # D2: Approved edition-review/1 for the amendment itself, dated before receipts.
        am1_rev, am1_rev_bytes, am1_sum, am1_sum_bytes = _make_review(
            "rev-amnd-calder-001",
            "amnd-calder-scope-001-ed1",
            [("amendment", am1_rec)],
            ["linkedin", "youtube"],
            decided_at="2027-02-02T09:30:00Z",
            recorded_at="2027-02-02T09:30:00Z",
        )

        # D1: Observation snapshots (one retained bytes, one explicit unretained marker).
        yt_snap, yt_bytes = _make_snapshot(
            "snap-obs-yt-001",
            b"Pinned top-level scope note observed on synthetic video page.",
            "2027-02-02T10:00:00Z",
            locator="https://video.example.invalid/watch?v=calder01#comment-1",
        )
        li_snap, _ = _make_snapshot(
            "snap-obs-li-001",
            None,
            "2027-02-02T10:05:00Z",
            locator="https://social.example.invalid/posts/calder01#comment-2",
        )

        rem_yt_payload = {
            "amendment": reference_to(am1_rec),
            "destination": "youtube",
            "state": "recorded",
            "method": "pinned_top_level_comment",
            "external_locator": "https://video.example.invalid/watch?v=calder01#comment-1",
            "observation_snapshot": reference_to(yt_snap),
            "observed_by": "operator:harbor-desk",
            "observed_at": "2027-02-02T10:00:00Z",
            "note": "Observed top-level scope note pinned below transcript.",
        }
        rem_yt, rem_yt_bytes = _make_artifact("rem-calder-001-yt", amnd.REMEDIATION_SCHEMA, rem_yt_payload, "2027-02-02T10:00:00Z")

        rem_li_payload = {
            "amendment": reference_to(am1_rec),
            "destination": "linkedin",
            "state": "recorded",
            "method": "author_comment",
            "external_locator": "https://social.example.invalid/posts/calder01#comment-2",
            "observation_snapshot": reference_to(li_snap),
            "observed_by": "operator:harbor-desk",
            "observed_at": "2027-02-02T10:05:00Z",
            "note": "Observed author comment; full page unretained per platform terms.",
        }
        rem_li, rem_li_bytes = _make_artifact("rem-calder-001-li", amnd.REMEDIATION_SCHEMA, rem_li_payload, "2027-02-02T10:05:00Z")

        # Amendment 2 (erratum over dependencies/v3 document_span selector on deck).
        am2_payload = {
            "amendment_id": "amnd-calder-erratum-002",
            "edition_review": reference_to(base["ed_rev"]),
            "target": {
                "pin": reference_to(base["deck_rec"]),
                "selector": document_span_selector(
                    "slide",
                    "slide-3-note-1",
                    index=3,
                    quote={"exact": "42,000 TEU", "prefix": "berths 1 through 4 (", "suffix": ")."},
                ),
            },
            "kind": "erratum",
            "disposition": "addendum_only",
            "status": "active",
            "summary": "Corrects revised audited berth figure from 42,000 TEU to 41,500 TEU.",
            "required_destinations": ["web-article"],
            "issued_by": "editor:harbor-desk",
            "issued_at": "2027-02-02T11:00:00Z",
        }
        am2_rec, am2_bytes = _make_artifact("amnd-calder-erratum-002", amnd.AMENDMENT_SCHEMA, am2_payload, "2027-02-02T11:00:00Z")
        am2_rev, am2_rev_bytes, am2_sum, am2_sum_bytes = _make_review(
            "rev-amnd-calder-002",
            "amnd-calder-erratum-002-ed1",
            [("amendment", am2_rec)],
            ["web-article"],
            decided_at="2027-02-02T11:15:00Z",
            recorded_at="2027-02-02T11:15:00Z",
        )
        web_snap, web_bytes = _make_snapshot("snap-obs-web-002", b"Erratum banner: audited figure is 41,500 TEU.", "2027-02-02T11:30:00Z")
        rem_web_payload = {
            "amendment": reference_to(am2_rec),
            "destination": "web-article",
            "state": "recorded",
            "method": "errata_banner",
            "external_locator": "https://harbor-dispatch.example.invalid/calder-q1#erratum-2",
            "observation_snapshot": reference_to(web_snap),
            "observed_by": "operator:harbor-desk",
            "observed_at": "2027-02-02T11:30:00Z",
            "note": "Observed erratum banner on companion article.",
        }
        rem_web, rem_web_bytes = _make_artifact("rem-calder-002-web", amnd.REMEDIATION_SCHEMA, rem_web_payload, "2027-02-02T11:30:00Z")

        records = [
            *base["records"],
            am1_rec, am1_sum, am1_rev, yt_snap, li_snap, rem_yt, rem_li,
            am2_rec, am2_sum, am2_rev, web_snap, rem_web,
        ]
        contents = {
            **base["contents"],
            amnd.key_of(am1_rec): am1_bytes,
            amnd.key_of(am1_sum): am1_sum_bytes,
            amnd.key_of(am1_rev): am1_rev_bytes,
            amnd.key_of(yt_snap): yt_bytes,
            amnd.key_of(rem_yt): rem_yt_bytes,
            amnd.key_of(rem_li): rem_li_bytes,
            amnd.key_of(am2_rec): am2_bytes,
            amnd.key_of(am2_sum): am2_sum_bytes,
            amnd.key_of(am2_rev): am2_rev_bytes,
            amnd.key_of(web_snap): web_bytes,
            amnd.key_of(rem_web): rem_web_bytes,
        }

        issues = amnd.check_amendments(
            records,
            contents,
            media_durations=base["media_durations"],
            timed_segments=base["timed_segments"],
        )
        self.assertEqual(issues, [])

        st = amnd.amendment_status(
            base["ed_rev"],
            records,
            contents,
            media_durations=base["media_durations"],
            timed_segments=base["timed_segments"],
        )
        self.assertEqual(st["effective_edition_state"], "amended_complete")
        # Clarification/scope_note never lumped into erratum.
        self.assertEqual(st["counts"], {"clarification": 0, "scope_note": 1, "erratum": 1, "retraction": 0})
        self.assertEqual(st["unremediated"], [])
        self.assertTrue(all(item["target_selector_matched"] for item in st["items"]))
        # D1: never report "verified", always "receipt recorded".
        serialized = json.dumps(st)
        self.assertIn("receipt recorded", serialized)
        self.assertNotIn("verified_at", serialized)
        self.assertNotIn('"verified"', serialized)

        # verify_bundle passes with embedded pins checked too.
        rep = verify_bundle(
            records,
            contents=contents,
            check_embedded_pins=True,
            media_durations=base["media_durations"],
            timed_segments=base["timed_segments"],
        )
        self.assertTrue(rep.ok, rep.issues)

    def test_d1_receipt_observation_snapshot_and_regression(self):
        base = _build_base_edition()
        am_payload = {
            "amendment_id": "amnd-calder-clar-001",
            "edition_review": reference_to(base["ed_rev"]),
            "target": {"pin": reference_to(base["table_rec"]), "selector": table_cell_selector("Summary", "B4")},
            "kind": "clarification",
            "disposition": "addendum_only",
            "status": "active",
            "summary": "Clarifies rounding convention for B4.",
            "required_destinations": ["youtube"],
            "issued_by": "editor:harbor-desk",
            "issued_at": "2027-02-02T09:00:00Z",
        }
        am_rec, am_bytes = _make_artifact("amnd-calder-clar-001", amnd.AMENDMENT_SCHEMA, am_payload, "2027-02-02T09:00:00Z")
        am_rev, am_rev_bytes, am_sum, am_sum_bytes = _make_review(
            "rev-amnd-clar-001",
            "amnd-calder-clar-001-ed1",
            [("amendment", am_rec)],
            ["youtube"],
            decided_at="2027-02-02T09:10:00Z",
            recorded_at="2027-02-02T09:10:00Z",
        )

        # Legacy verified_at and state="remediated" are refused (D1).
        bad_rem_payload = {
            "amendment": reference_to(am_rec),
            "destination": "youtube",
            "state": "remediated",
            "method": "pinned_top_level_comment",
            "verified_at": "2027-02-02T09:20:00Z",
            "note": "Old draft shape.",
        }
        bad_rem, bad_rem_bytes = _make_artifact("rem-bad-001", amnd.REMEDIATION_SCHEMA, bad_rem_payload, "2027-02-02T09:20:00Z")
        recs = [*base["records"], am_rec, am_sum, am_rev, bad_rem]
        cnts = {
            **base["contents"],
            amnd.key_of(am_rec): am_bytes,
            amnd.key_of(am_sum): am_sum_bytes,
            amnd.key_of(am_rev): am_rev_bytes,
            amnd.key_of(bad_rem): bad_rem_bytes,
        }
        codes = {i.code for i in amnd.check_amendments(recs, cnts, require_complete=False)}
        self.assertIn(reasons.INVALID_AMENDMENT, codes)

        # Missing observation_snapshot on state="recorded" is refused (D1).
        no_snap_payload = {
            "amendment": reference_to(am_rec),
            "destination": "youtube",
            "state": "recorded",
            "method": "pinned_top_level_comment",
            "observed_by": "operator:harbor-desk",
            "observed_at": "2027-02-02T09:20:00Z",
            "note": "No observation snapshot.",
        }
        no_snap, no_snap_bytes = _make_artifact("rem-nosnap-001", amnd.REMEDIATION_SCHEMA, no_snap_payload, "2027-02-02T09:20:00Z")
        codes = {
            i.code
            for i in amnd.check_amendments(
                [*base["records"], am_rec, am_sum, am_rev, no_snap],
                {**cnts, amnd.key_of(no_snap): no_snap_bytes},
                require_complete=False,
            )
        }
        self.assertIn(reasons.INVALID_AMENDMENT, codes)

        # Retained observation_snapshot with tampered bytes -> target_mismatch (D1).
        obs1, obs1_bytes = _make_snapshot("snap-obs-1", b"Comment present.", "2027-02-02T09:20:00Z")
        rem1_payload = {
            "amendment": reference_to(am_rec),
            "destination": "youtube",
            "state": "recorded",
            "method": "pinned_top_level_comment",
            "observation_snapshot": reference_to(obs1),
            "observed_by": "operator:harbor-desk",
            "observed_at": "2027-02-02T09:20:00Z",
            "note": "Observed present.",
        }
        rem1, rem1_bytes = _make_artifact("rem-yt-001", amnd.REMEDIATION_SCHEMA, rem1_payload, "2027-02-02T09:20:00Z")
        tampered_codes = {
            i.code
            for i in amnd.check_amendments(
                [*base["records"], am_rec, am_sum, am_rev, obs1, rem1],
                {**cnts, amnd.key_of(obs1): b"TAMPERED BYTES", amnd.key_of(rem1): rem1_bytes},
                require_complete=False,
            )
        }
        self.assertIn(reasons.TARGET_MISMATCH, tampered_codes)

        # Regression: r2 with state="missing" re-opens remediation_pending (D1 + D4b).
        obs2, obs2_bytes = _make_snapshot("snap-obs-2", b"Comment no longer visible.", "2027-02-03T08:00:00Z")
        rem2_payload = {
            "amendment": reference_to(am_rec),
            "destination": "youtube",
            "state": "missing",
            "method": "pinned_top_level_comment",
            "observation_snapshot": reference_to(obs2),
            "observed_by": "operator:harbor-desk",
            "observed_at": "2027-02-03T08:00:00Z",
            "note": "Comment removed on re-check.",
        }
        rem2, rem2_bytes = _make_artifact("rem-yt-001", amnd.REMEDIATION_SCHEMA, rem2_payload, "2027-02-03T08:00:00Z", revision=2, predecessor=rem1)
        reg_recs = [*base["records"], am_rec, am_sum, am_rev, obs1, obs2, rem1, rem2]
        reg_cnts = {
            **cnts,
            amnd.key_of(obs1): obs1_bytes,
            amnd.key_of(obs2): obs2_bytes,
            amnd.key_of(rem1): rem1_bytes,
            amnd.key_of(rem2): rem2_bytes,
        }
        # Integrity passes, completeness reports unremediated_destination.
        self.assertEqual(amnd.check_amendments(reg_recs, reg_cnts, require_complete=False), [])
        self.assertEqual(
            {i.code for i in amnd.check_amendments(reg_recs, reg_cnts, require_complete=True)},
            {reasons.UNREMEDIATED_DESTINATION},
        )
        reg_st = amnd.amendment_status(base["ed_rev"], reg_recs, reg_cnts)
        self.assertEqual(reg_st["effective_edition_state"], "remediation_pending")
        self.assertEqual(reg_st["unremediated"], [{"amendment_id": "amnd-calder-clar-001", "destination": "youtube", "state": "missing"}])
        self.assertEqual(
            reg_st["items"][0]["destinations"]["youtube"]["receipt_status"],
            "regression recorded (missing)",
        )

    def test_d2_unreviewed_amendment_and_review_after_receipt(self):
        base = _build_base_edition()
        am_payload = {
            "amendment_id": "amnd-unrev-001",
            "edition_review": reference_to(base["ed_rev"]),
            "target": {"pin": reference_to(base["table_rec"]), "selector": table_cell_selector("Summary", "B4")},
            "kind": "clarification",
            "disposition": "addendum_only",
            "status": "active",
            "summary": "Clarifies rounding.",
            "required_destinations": ["youtube"],
            "issued_by": "editor:harbor-desk",
            "issued_at": "2027-02-02T09:00:00Z",
        }
        am_rec, am_bytes = _make_artifact("amnd-unrev-001", amnd.AMENDMENT_SCHEMA, am_payload, "2027-02-02T09:00:00Z")
        obs, obs_bytes = _make_snapshot("snap-obs-unrev", b"Observed comment.", "2027-02-02T10:00:00Z")
        rem_payload = {
            "amendment": reference_to(am_rec),
            "destination": "youtube",
            "state": "recorded",
            "method": "pinned_top_level_comment",
            "observation_snapshot": reference_to(obs),
            "observed_by": "operator:harbor-desk",
            "observed_at": "2027-02-02T10:00:00Z",
            "note": "Observed before review.",
        }
        rem_rec, rem_bytes = _make_artifact("rem-unrev-yt", amnd.REMEDIATION_SCHEMA, rem_payload, "2027-02-02T10:00:00Z")

        # 1. No review at all -> unreviewed_amendment.
        recs = [*base["records"], am_rec, obs, rem_rec]
        cnts = {
            **base["contents"],
            amnd.key_of(am_rec): am_bytes,
            amnd.key_of(obs): obs_bytes,
            amnd.key_of(rem_rec): rem_bytes,
        }
        issues = amnd.check_amendments(recs, cnts, require_complete=False)
        self.assertEqual({i.code for i in issues}, {reasons.UNREVIEWED_AMENDMENT})
        self.assertFalse(verify_bundle(recs, contents=cnts).ok)

        # 2. Review exists and is approved, but decided_at is AFTER receipt observed_at -> unreviewed_amendment.
        late_rev, late_rev_bytes, late_sum, late_sum_bytes = _make_review(
            "rev-amnd-late",
            "amnd-unrev-001-ed1",
            [("amendment", am_rec)],
            ["youtube"],
            decided_at="2027-02-02T11:00:00Z",
            recorded_at="2027-02-02T11:00:00Z",
        )
        late_issues = amnd.check_amendments(
            [*recs, late_sum, late_rev],
            {**cnts, amnd.key_of(late_sum): late_sum_bytes, amnd.key_of(late_rev): late_rev_bytes},
            require_complete=False,
        )
        self.assertEqual({i.code for i in late_issues}, {reasons.UNREVIEWED_AMENDMENT})

    def test_d3_dependencies_v3_stays_closed_and_media_time_mismatch_caught(self):
        base = _build_base_edition()
        # Verify dependencies/v3 still refuses media_time.
        self.assertNotIn("media_time", dp.SELECTION_KINDS_V3)
        self.assertFalse(dp._is_structured_selection({"kind": "media_time", "start_seconds": 1.0, "end_seconds": 2.0}))

        # Amendment using media_time inside target.selector (wrong shape) -> selector_invalid.
        bad_sel_payload = {
            "amendment_id": "amnd-badsel-001",
            "edition_review": reference_to(base["ed_rev"]),
            "target": {
                "pin": reference_to(base["cap_snap"]),
                "selector": {"kind": "media_time", "start_seconds": 12.0, "end_seconds": 28.5},
            },
            "kind": "clarification",
            "disposition": "addendum_only",
            "status": "active",
            "summary": "Invalid media_time inside deliverable selector.",
            "required_destinations": ["youtube"],
            "issued_by": "editor:harbor-desk",
            "issued_at": "2027-02-02T09:00:00Z",
        }
        bad_rec, bad_bytes = _make_artifact("amnd-badsel-001", amnd.AMENDMENT_SCHEMA, bad_sel_payload, "2027-02-02T09:00:00Z")
        bad_rev, bad_rev_bytes, bad_sum, bad_sum_bytes = _make_review(
            "rev-badsel", "badsel-ed1", [("amendment", bad_rec)], ["youtube"],
            decided_at="2027-02-02T09:05:00Z", recorded_at="2027-02-02T09:05:00Z",
        )
        issues = amnd.check_amendments(
            [*base["records"], bad_rec, bad_sum, bad_rev],
            {**base["contents"], amnd.key_of(bad_rec): bad_bytes, amnd.key_of(bad_sum): bad_sum_bytes, amnd.key_of(bad_rev): bad_rev_bytes},
            require_complete=False,
        )
        self.assertEqual({i.code for i in issues}, {reasons.SELECTOR_INVALID})

        # Valid source_assertion target checked against mismatched media_durations -> selector_mismatch.
        ok_payload = {
            "amendment_id": "amnd-mt-check-001",
            "edition_review": reference_to(base["ed_rev"]),
            "target": {"assertion": reference_to(base["asr"])},
            "kind": "clarification",
            "disposition": "addendum_only",
            "status": "active",
            "summary": "Checks media_time bounds.",
            "required_destinations": ["youtube"],
            "issued_by": "editor:harbor-desk",
            "issued_at": "2027-02-02T09:00:00Z",
        }
        ok_rec, ok_bytes = _make_artifact("amnd-mt-check-001", amnd.AMENDMENT_SCHEMA, ok_payload, "2027-02-02T09:00:00Z")
        ok_rev, ok_rev_bytes, ok_sum, ok_sum_bytes = _make_review(
            "rev-mt-check", "mt-check-ed1", [("amendment", ok_rec)], ["youtube"],
            decided_at="2027-02-02T09:05:00Z", recorded_at="2027-02-02T09:05:00Z",
        )
        short_issues = amnd.check_amendments(
            [*base["records"], ok_rec, ok_sum, ok_rev],
            {**base["contents"], amnd.key_of(ok_rec): ok_bytes, amnd.key_of(ok_sum): ok_sum_bytes, amnd.key_of(ok_rev): ok_rev_bytes},
            media_durations={amnd.label(amnd.key_of(base["cap_snap"])): 15.0},  # shorter than end_seconds 28.5
            require_complete=False,
        )
        self.assertEqual({i.code for i in short_issues}, {reasons.SELECTOR_MISMATCH})

    def test_d4_withdrawal_supersede_clearing_waiver_and_receipt_ordering(self):
        base = _build_base_edition()

        # (a) Withdrawal clears active state.
        w_payload = {
            "amendment_id": "amnd-withdraw-001",
            "edition_review": reference_to(base["ed_rev"]),
            "target": {"pin": reference_to(base["table_rec"]), "selector": table_cell_selector("Summary", "B4")},
            "kind": "erratum",
            "disposition": "supersede_required",
            "status": "withdrawn",
            "withdrawal_reason": "Superseded by revised audit confirming original figure was correct.",
            "withdrawn_by": "editor:harbor-desk",
            "withdrawn_at": "2027-02-02T12:00:00Z",
            "summary": "Withdrawn erratum draft.",
            "required_destinations": ["youtube"],
            "issued_by": "editor:harbor-desk",
            "issued_at": "2027-02-02T09:00:00Z",
        }
        w_rec, w_bytes = _make_artifact("amnd-withdraw-001", amnd.AMENDMENT_SCHEMA, w_payload, "2027-02-02T12:00:00Z")
        w_recs = [*base["records"], w_rec]
        w_cnts = {**base["contents"], amnd.key_of(w_rec): w_bytes}
        self.assertEqual(amnd.check_amendments(w_recs, w_cnts), [])
        w_st = amnd.amendment_status(base["ed_rev"], w_recs, w_cnts)
        self.assertEqual(w_st["effective_edition_state"], "clean")
        self.assertEqual(w_st["withdrawn_count"], 1)

        # (c) Retraction (supersede_required) cleared by successor edition-review/1 (both predecessor chain and superseded_by).
        ret_payload = {
            "amendment_id": "amnd-retract-001",
            "edition_review": reference_to(base["ed_rev"]),
            "target": {"pin": reference_to(base["table_rec"]), "selector": table_cell_selector("Summary", "B4")},
            "kind": "retraction",
            "disposition": "supersede_required",
            "status": "active",
            "summary": "Retracts preliminary TEU figure pending re-issued edition.",
            "required_destinations": ["linkedin", "youtube"],
            "issued_by": "editor:harbor-desk",
            "issued_at": "2027-02-02T09:00:00Z",
        }
        ret_rec, ret_bytes = _make_artifact("amnd-retract-001", amnd.AMENDMENT_SCHEMA, ret_payload, "2027-02-02T09:00:00Z")
        ret_rev, ret_rev_bytes, ret_sum, ret_sum_bytes = _make_review(
            "rev-amnd-retract", "amnd-retract-001-ed1", [("amendment", ret_rec)], ["linkedin", "youtube"],
            decided_at="2027-02-02T09:10:00Z", recorded_at="2027-02-02T09:10:00Z",
        )
        # (d) Waived receipt for linkedin (with waiver_reason + waived_by) and recorded receipt for youtube.
        obs_yt, obs_yt_bytes = _make_snapshot("snap-ret-yt", b"Retraction notice posted.", "2027-02-02T09:30:00Z")
        rem_yt1, rem_yt1_bytes = _make_artifact(
            "rem-ret-yt-1",
            amnd.REMEDIATION_SCHEMA,
            {
                "amendment": reference_to(ret_rec),
                "destination": "youtube",
                "state": "pending",
                "method": "pinned_top_level_comment",
                "observed_by": "operator:harbor-desk",
                "observed_at": "2027-02-02T09:15:00Z",
                "note": "Queued.",
            },
            "2027-02-02T09:15:00Z",
        )
        # (b) Explicit supersedes pin to chain distinct receipt IDs.
        rem_yt2, rem_yt2_bytes = _make_artifact(
            "rem-ret-yt-2",
            amnd.REMEDIATION_SCHEMA,
            {
                "amendment": reference_to(ret_rec),
                "destination": "youtube",
                "state": "recorded",
                "method": "pinned_top_level_comment",
                "observation_snapshot": reference_to(obs_yt),
                "observed_by": "operator:harbor-desk",
                "observed_at": "2027-02-02T09:30:00Z",
                "supersedes": reference_to(rem_yt1),
                "note": "Notice observed on video.",
            },
            "2027-02-02T09:30:00Z",
        )
        rem_li, rem_li_bytes = _make_artifact(
            "rem-ret-li",
            amnd.REMEDIATION_SCHEMA,
            {
                "amendment": reference_to(ret_rec),
                "destination": "linkedin",
                "state": "waived",
                "method": "post_removed",
                "waiver_reason": "Original post was deleted before retraction notice.",
                "waived_by": "editor:harbor-desk",
                "observed_by": "operator:harbor-desk",
                "observed_at": "2027-02-02T09:35:00Z",
                "note": "Waived after post deletion.",
            },
            "2027-02-02T09:35:00Z",
        )

        pending_recs = [*base["records"], ret_rec, ret_sum, ret_rev, obs_yt, rem_yt1, rem_yt2, rem_li]
        pending_cnts = {
            **base["contents"],
            amnd.key_of(ret_rec): ret_bytes,
            amnd.key_of(ret_sum): ret_sum_bytes,
            amnd.key_of(ret_rev): ret_rev_bytes,
            amnd.key_of(obs_yt): obs_yt_bytes,
            amnd.key_of(rem_yt1): rem_yt1_bytes,
            amnd.key_of(rem_yt2): rem_yt2_bytes,
            amnd.key_of(rem_li): rem_li_bytes,
        }
        # Before successor edition: supersede_required.
        self.assertEqual({i.code for i in amnd.check_amendments(pending_recs, pending_cnts)}, {reasons.SUPERSEDE_PENDING})
        st_pending = amnd.amendment_status(base["ed_rev"], pending_recs, pending_cnts)
        self.assertEqual(st_pending["effective_edition_state"], "supersede_required")
        self.assertEqual(st_pending["supersede_pending"], ["amnd-retract-001"])

        # Add approved current successor edition-review/1 chaining predecessor from ed_rev -> cleared ("superseded")!
        ed_rev2, ed_rev2_bytes, ed_sum2, ed_sum2_bytes = _make_review(
            "rev-calder-q1-ed1",
            "calder-q1-ed2",
            [("captions", base["cap_snap"]), ("deck", base["deck_rec"]), ("table", base["table_rec"])],
            ["linkedin", "web-article", "youtube"],
            decided_at="2027-02-03T12:00:00Z",
            recorded_at="2027-02-03T12:00:00Z",
            predecessor=base["ed_rev"],
        )
        cleared_recs = [*pending_recs, ed_sum2, ed_rev2]
        cleared_cnts = {
            **pending_cnts,
            amnd.key_of(ed_sum2): ed_sum2_bytes,
            amnd.key_of(ed_rev2): ed_rev2_bytes,
        }
        self.assertEqual(amnd.check_amendments(cleared_recs, cleared_cnts), [])
        st_cleared = amnd.amendment_status(base["ed_rev"], cleared_recs, cleared_cnts)
        self.assertEqual(st_cleared["effective_edition_state"], "superseded")
        self.assertEqual(st_cleared["successor_review"], reference_to(ed_rev2))

        # (b) Ambiguous unchained second receipt for youtube is refused as invalid_amendment.
        rem_yt_dup, rem_yt_dup_bytes = _make_artifact(
            "rem-ret-yt-unchained",
            amnd.REMEDIATION_SCHEMA,
            {
                "amendment": reference_to(ret_rec),
                "destination": "youtube",
                "state": "recorded",
                "method": "pinned_top_level_comment",
                "observation_snapshot": reference_to(obs_yt),
                "observed_by": "operator:harbor-desk",
                "observed_at": "2027-02-02T09:40:00Z",
                "note": "Unchained duplicate receipt.",
            },
            "2027-02-02T09:40:00Z",
        )
        dup_issues = amnd.check_amendments(
            [*cleared_recs, rem_yt_dup],
            {**cleared_cnts, amnd.key_of(rem_yt_dup): rem_yt_dup_bytes},
            require_complete=False,
        )
        self.assertEqual({i.code for i in dup_issues}, {reasons.INVALID_AMENDMENT})

    def test_d5_field_rules_null_refusal_destinations_and_validity_table(self):
        base = _build_base_edition()

        def _check_payload(payload: dict, rec_id: str) -> set[str]:
            rec, raw = _make_artifact(rec_id, amnd.AMENDMENT_SCHEMA, payload, "2027-02-02T09:00:00Z")
            rev, rev_b, sm, sm_b = _make_review(
                f"rev-{rec_id}", f"{rec_id}-ed", [("amendment", rec)], ["linkedin", "web-article", "youtube"],
                decided_at="2027-02-02T09:05:00Z", recorded_at="2027-02-02T09:05:00Z",
            )
            return {
                i.code
                for i in amnd.check_amendments(
                    [*base["records"], rec, sm, rev],
                    {**base["contents"], amnd.key_of(rec): raw, amnd.key_of(sm): sm_b, amnd.key_of(rev): rev_b},
                    require_complete=False,
                )
            }

        valid_base = {
            "amendment_id": "amnd-d5-test",
            "edition_review": reference_to(base["ed_rev"]),
            "target": {"pin": reference_to(base["table_rec"]), "selector": table_cell_selector("Summary", "B4")},
            "kind": "clarification",
            "disposition": "addendum_only",
            "status": "active",
            "summary": "Valid clarification.",
            "required_destinations": ["youtube"],
            "issued_by": "editor:harbor-desk",
            "issued_at": "2027-02-02T09:00:00Z",
        }
        self.assertEqual(_check_payload(valid_base, "amnd-d5-test"), set())

        # null for optional field refused (D5).
        self.assertIn(reasons.INVALID_AMENDMENT, _check_payload({**valid_base, "assessment": None}, "amnd-d5-test"))
        # retraction + addendum_only refused (D5).
        self.assertIn(
            reasons.INVALID_AMENDMENT,
            _check_payload({**valid_base, "kind": "retraction", "disposition": "addendum_only"}, "amnd-d5-test"),
        )
        # clarification + supersede_required refused (D5).
        self.assertIn(
            reasons.INVALID_AMENDMENT,
            _check_payload({**valid_base, "kind": "clarification", "disposition": "supersede_required"}, "amnd-d5-test"),
        )
        # scope_note without scope_boundary refused (D5).
        self.assertIn(
            reasons.INVALID_AMENDMENT,
            _check_payload({**valid_base, "kind": "scope_note"}, "amnd-d5-test"),
        )
        # clarification WITH scope_boundary refused (D5).
        self.assertIn(
            reasons.INVALID_AMENDMENT,
            _check_payload({**valid_base, "kind": "clarification", "scope_boundary": "not allowed"}, "amnd-d5-test"),
        )
        # required_destinations not a subset of edition_review destinations refused (D5).
        self.assertIn(
            reasons.INVALID_AMENDMENT,
            _check_payload({**valid_base, "required_destinations": ["podcast", "youtube"]}, "amnd-d5-test"),
        )
        # required_destinations unsorted refused (D5).
        self.assertIn(
            reasons.INVALID_AMENDMENT,
            _check_payload({**valid_base, "required_destinations": ["youtube", "linkedin"]}, "amnd-d5-test"),
        )

    def test_cli_bundle_amendments_and_require_remediated(self):
        base = _build_base_edition()
        am_payload = {
            "amendment_id": "amnd-cli-001",
            "edition_review": reference_to(base["ed_rev"]),
            "target": {"pin": reference_to(base["table_rec"]), "selector": table_cell_selector("Summary", "B4")},
            "kind": "clarification",
            "disposition": "addendum_only",
            "status": "active",
            "summary": "Clarifies rounding in B4.",
            "required_destinations": ["linkedin", "youtube"],
            "issued_by": "editor:harbor-desk",
            "issued_at": "2027-02-02T09:00:00Z",
        }
        am_rec, am_bytes = _make_artifact("amnd-cli-001", amnd.AMENDMENT_SCHEMA, am_payload, "2027-02-02T09:00:00Z")
        am_rev, am_rev_bytes, am_sum, am_sum_bytes = _make_review(
            "rev-amnd-cli-001", "amnd-cli-001-ed1", [("amendment", am_rec)], ["linkedin", "youtube"],
            decided_at="2027-02-02T09:10:00Z", recorded_at="2027-02-02T09:10:00Z",
        )
        yt_snap, yt_bytes = _make_snapshot("snap-cli-yt", b"Observed note on video.", "2027-02-02T09:30:00Z")
        rem_yt, rem_yt_bytes = _make_artifact(
            "rem-cli-yt",
            amnd.REMEDIATION_SCHEMA,
            {
                "amendment": reference_to(am_rec),
                "destination": "youtube",
                "state": "recorded",
                "method": "pinned_top_level_comment",
                "observation_snapshot": reference_to(yt_snap),
                "observed_by": "operator:harbor-desk",
                "observed_at": "2027-02-02T09:30:00Z",
                "note": "Observed on video; linkedin still pending.",
            },
            "2027-02-02T09:30:00Z",
        )

        records = [*base["records"], am_rec, am_sum, am_rev, yt_snap, rem_yt]
        contents = {
            **base["contents"],
            amnd.key_of(am_rec): am_bytes,
            amnd.key_of(am_sum): am_sum_bytes,
            amnd.key_of(am_rev): am_rev_bytes,
            amnd.key_of(yt_snap): yt_bytes,
            amnd.key_of(rem_yt): rem_yt_bytes,
        }

        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            bundle_path = work / "bundle.jsonl"
            bundle_path.write_bytes(b"".join(canonicalize(b) + b"\n" for b in records))
            cmap = {}
            for key, raw in contents.items():
                fname = f"{key[1]}.r{key[2]}.bin"
                (work / fname).write_bytes(raw)
                cmap[amnd.label(key)] = fname
            cmap_path = work / "content-map.json"
            cmap_path.write_text(json.dumps(cmap), encoding="utf-8")

            # Partial remediation: verify passes, amendments without --require-remediated exits 0,
            # amendments WITH --require-remediated exits 1.
            rc_v, out_v = _run_cli("--json", "bundle", "verify", str(bundle_path), "--content-map", str(cmap_path))
            self.assertEqual(rc_v, 0, out_v)
            self.assertTrue(out_v["ok"])

            rc_a, out_a = _run_cli("--json", "bundle", "amendments", str(bundle_path), "--content-map", str(cmap_path))
            self.assertEqual(rc_a, 0, out_a)
            self.assertEqual(out_a["editions"][0]["effective_edition_state"], "remediation_pending")
            self.assertEqual(
                out_a["editions"][0]["unremediated"],
                [{"amendment_id": "amnd-cli-001", "destination": "linkedin", "state": "unrecorded"}],
            )

            rc_req, out_req = _run_cli(
                "--json", "bundle", "amendments", str(bundle_path),
                "--content-map", str(cmap_path), "--require-remediated",
            )
            self.assertEqual(rc_req, 1)
            self.assertFalse(out_req["ok"])

            # Human-readable output reports observations, never "verified".
            rc_txt, txt = _run_cli("bundle", "amendments", str(bundle_path), "--content-map", str(cmap_path))
            self.assertEqual(rc_txt, 0)
            self.assertIn("remediation_pending", txt)
            self.assertNotIn("verified", txt.lower().replace("not offline verification", ""))

            # Unknown --review-id exits 2 (usage error).
            buf_err = io.StringIO()
            with redirect_stdout(io.StringIO()):
                import contextlib
                with contextlib.redirect_stderr(buf_err):
                    rc_bad = cli_main(["bundle", "amendments", str(bundle_path), "--review-id", "no-such-review"])
            self.assertEqual(rc_bad, 2)

    def test_edge_cases_waiver_assessment_superseded_by_and_selector_mismatch(self):
        base = _build_base_edition()

        # 1. Explicit superseded_by pin on an erratum (distinct successor review ID) clears supersede_required.
        ed_succ, ed_succ_bytes, ed_succ_sum, ed_succ_sum_bytes = _make_review(
            "rev-calder-q1-ed2",
            "calder-q1-ed2",
            [("captions", base["cap_snap"]), ("deck", base["deck_rec"]), ("table", base["table_rec"])],
            ["linkedin", "web-article", "youtube"],
            decided_at="2027-02-04T12:00:00Z",
            recorded_at="2027-02-04T12:00:00Z",
        )
        asmt = new_record(
            "assessment",
            "asmt-calder-001",
            data_origin="synthetic",
            recorded_by="fixture:harbor-recorder",
            recorded_at="2027-02-02T08:50:00Z",
            assertion=reference_to(base["asr"]),
            checker="checker:harbor-desk",
            evidence=[reference_to(base["cap_snap"])],
            rubric={"id": "harbor-audit-rubric", "version": "1"},
            verdict="mixed",
            checker_confidence=0.9,
            coverage={"scope": "full", "items_checked": 1, "items_total": 1},
            assessed_at="2027-02-02T08:50:00Z",
        )
        am_payload = {
            "amendment_id": "amnd-sup-pin-001",
            "edition_review": reference_to(base["ed_rev"]),
            "target": {"pin": reference_to(base["table_rec"]), "selector": table_cell_selector("Summary", "B4")},
            "assessment": reference_to(asmt),
            "superseded_by": reference_to(ed_succ),
            "kind": "erratum",
            "disposition": "supersede_required",
            "status": "active",
            "summary": "Replaced by edition 2.",
            "required_destinations": ["youtube"],
            "issued_by": "editor:harbor-desk",
            "issued_at": "2027-02-02T09:00:00Z",
        }
        am_rec, am_bytes = _make_artifact("amnd-sup-pin-001", amnd.AMENDMENT_SCHEMA, am_payload, "2027-02-02T09:00:00Z")
        am_rev, am_rev_bytes, am_sum, am_sum_bytes = _make_review(
            "rev-amnd-sup-001", "amnd-sup-pin-001-ed1", [("amendment", am_rec)], ["youtube"],
            decided_at="2027-02-02T09:05:00Z", recorded_at="2027-02-02T09:05:00Z",
        )
        obs, obs_bytes = _make_snapshot("snap-sup-yt", b"Superseded banner observed.", "2027-02-02T09:10:00Z")
        rem, rem_bytes = _make_artifact(
            "rem-sup-yt",
            amnd.REMEDIATION_SCHEMA,
            {
                "amendment": reference_to(am_rec),
                "destination": "youtube",
                "state": "recorded",
                "method": "pinned_top_level_comment",
                "observation_snapshot": reference_to(obs),
                "observed_by": "operator:harbor-desk",
                "observed_at": "2027-02-02T09:10:00Z",
                "note": "Observed link to edition 2.",
            },
            "2027-02-02T09:10:00Z",
        )
        recs = [*base["records"], ed_succ_sum, ed_succ, asmt, am_rec, am_sum, am_rev, obs, rem]
        cnts = {
            **base["contents"],
            amnd.key_of(ed_succ_sum): ed_succ_sum_bytes,
            amnd.key_of(ed_succ): ed_succ_bytes,
            amnd.key_of(am_rec): am_bytes,
            amnd.key_of(am_sum): am_sum_bytes,
            amnd.key_of(am_rev): am_rev_bytes,
            amnd.key_of(obs): obs_bytes,
            amnd.key_of(rem): rem_bytes,
        }
        self.assertEqual(amnd.check_amendments(recs, cnts), [])
        st = amnd.amendment_status(base["ed_rev"], recs, cnts)
        self.assertEqual(st["effective_edition_state"], "superseded")
        self.assertEqual(st["successor_review"], reference_to(ed_succ))

        # 2. Waived receipt missing waiver_reason/waived_by -> invalid_amendment (D4d).
        bad_waive, bad_waive_bytes = _make_artifact(
            "rem-bad-waive",
            amnd.REMEDIATION_SCHEMA,
            {
                "amendment": reference_to(am_rec),
                "destination": "youtube",
                "state": "waived",
                "method": "none",
                "observed_by": "operator:harbor-desk",
                "observed_at": "2027-02-02T09:20:00Z",
                "supersedes": reference_to(rem),
                "note": "Missing waiver justification.",
            },
            "2027-02-02T09:20:00Z",
        )
        self.assertIn(
            reasons.INVALID_AMENDMENT,
            {i.code for i in amnd.check_amendments([*recs, bad_waive], {**cnts, amnd.key_of(bad_waive): bad_waive_bytes}, require_complete=False)},
        )

        # 3. Deliverable selector mismatch (wrong quote in document_span) -> selector_mismatch.
        bad_span_payload = {
            "amendment_id": "amnd-bad-span-001",
            "edition_review": reference_to(base["ed_rev"]),
            "target": {
                "pin": reference_to(base["deck_rec"]),
                "selector": document_span_selector(
                    "slide", "slide-3-note-1", index=3,
                    quote={"exact": "99,999 TEU", "prefix": "berths 1 through 4 (", "suffix": ")."},
                ),
            },
            "kind": "erratum",
            "disposition": "addendum_only",
            "status": "active",
            "summary": "Quote does not match deck bytes.",
            "required_destinations": ["youtube"],
            "issued_by": "editor:harbor-desk",
            "issued_at": "2027-02-02T09:00:00Z",
        }
        bs_rec, bs_bytes = _make_artifact("amnd-bad-span-001", amnd.AMENDMENT_SCHEMA, bad_span_payload, "2027-02-02T09:00:00Z")
        bs_rev, bs_rev_b, bs_sum, bs_sum_b = _make_review(
            "rev-bs-001", "bs-001-ed1", [("amendment", bs_rec)], ["youtube"],
            decided_at="2027-02-02T09:05:00Z", recorded_at="2027-02-02T09:05:00Z",
        )
        self.assertEqual(
            {
                i.code
                for i in amnd.check_amendments(
                    [*base["records"], bs_rec, bs_sum, bs_rev],
                    {**base["contents"], amnd.key_of(bs_rec): bs_bytes, amnd.key_of(bs_sum): bs_sum_b, amnd.key_of(bs_rev): bs_rev_b},
                    require_complete=False,
                )
            },
            {reasons.SELECTOR_MISMATCH},
        )


if __name__ == "__main__":
    unittest.main()
