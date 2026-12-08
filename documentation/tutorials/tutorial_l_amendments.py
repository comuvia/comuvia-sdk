"""Tutorial L: post-release amendments and multi-destination remediation.

Runs offline against an installed comuvia wheel (no tutorial helper modules) and the
repository fixtures:

    python tutorial_l_amendments.py --fixtures <repo>/fixtures/synthetic --work <empty directory>
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

import comuvia
from comuvia.cli import main as cli_main
from comuvia.profiles import amendment as amnd
from comuvia.profiles import edition_review as er


def check(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"TUTORIAL L CHECK FAILED: {message}")


def load_fixture(fixture: Path) -> tuple[list[dict], dict[tuple, bytes]]:
    records = [comuvia.load_record(p.read_bytes()) for p in sorted((fixture / "records").glob("*.json"))]
    by_digest: dict[str, bytes] = {}
    for sub in ("source", "artifacts"):
        for path in sorted((fixture / sub).iterdir()):
            raw = path.read_bytes()
            by_digest[comuvia.content_digest(raw)] = raw
    contents = {
        amnd.key_of(b): by_digest[b["content"]["digest"]]
        for b in records
        if isinstance(b.get("content", {}).get("digest"), str) and b["content"]["digest"] in by_digest
    }
    return records, contents


def by_id(records: list[dict], rec_id: str, revision: int = 1) -> dict:
    return next(b for b in records if b["id"] == rec_id and b["revision"] == revision)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fixtures", required=True, help="path to fixtures/synthetic")
    parser.add_argument("--work", required=True, help="an empty working directory")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    fixture = Path(args.fixtures) / "post-release-amendment"
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    expected = json.loads((fixture / "expected.json").read_bytes())["amendments"]
    records, contents = load_fixture(fixture)
    ed_rev = by_id(records, "rev-calder-q1-ed1")
    md = expected["media_durations"]
    segs = expected["timed_segments"]

    # 1. Baseline fixture: amended_complete, zero issues, scope_note separated from erratum.
    issues = amnd.check_amendments(records, contents, media_durations=md, timed_segments=segs)
    check(issues == [], f"expected no baseline issues, got {issues}")
    status = amnd.amendment_status(ed_rev, records, contents, media_durations=md, timed_segments=segs)
    check(status["effective_edition_state"] == expected["effective_edition_state"], "baseline state")
    check(status["counts"] == expected["counts"], "scope_note and erratum counted separately")
    check(status["unremediated"] == [], "all required destinations have recorded receipts")
    check("receipt recorded" in json.dumps(status) and "verified_at" not in json.dumps(status),
          "receipts report observations, never verified")
    rep = comuvia.verify_bundle(records, contents=contents, check_embedded_pins=True,
                                media_durations=md, timed_segments=segs)
    check(rep.ok, f"verify_bundle failed: {rep.issues}")

    # 2. D1 regression: appending revision 2 of the YouTube receipt with state="missing" re-opens remediation_pending.
    rem_yt_r1 = by_id(records, "rem-calder-001-yt")
    am1 = by_id(records, "amnd-calder-scope-001")
    miss_bytes = b"Re-check capture: pinned comment no longer visible.\n"
    miss_snap = comuvia.new_record(
        "resource_snapshot", "snap-obs-yt-missing",
        data_origin="synthetic", recorded_by="fixture:harbor-recorder", recorded_at="2027-02-03T08:00:00Z",
        resource_type="web_page",
        locator="https://video.example.invalid/watch?v=calder01#comment-1",
        captured_at="2027-02-03T08:00:00Z",
        source_published_at={"date": "2027-02-03", "precision": "day"},
        source_version="2",
        content=comuvia.snapshot_content(miss_bytes, "text/plain; charset=utf-8"),
        language="en", captured_assets=["comment_check"], not_captured=[],
    )
    rem_yt_r2_bytes = comuvia.canonicalize({
        "amendment": comuvia.reference_to(am1),
        "destination": "youtube",
        "state": "missing",
        "method": "pinned_top_level_comment",
        "observation_snapshot": comuvia.reference_to(miss_snap),
        "observed_by": "operator:harbor-desk",
        "observed_at": "2027-02-03T08:00:00Z",
        "note": "Comment absent during follow-up observation.",
    })
    rem_yt_r2 = comuvia.revise(
        rem_yt_r1,
        data_origin="synthetic", recorded_by="fixture:harbor-recorder", recorded_at="2027-02-03T08:00:00Z",
        content=comuvia.descriptor_content(rem_yt_r2_bytes, "application/json"),
        retrieved_at="2027-02-03T08:00:00Z",
    )
    reg_records = [*records, miss_snap, rem_yt_r2]
    reg_contents = {**contents, amnd.key_of(miss_snap): miss_bytes, amnd.key_of(rem_yt_r2): rem_yt_r2_bytes}
    reg_status = amnd.amendment_status(ed_rev, reg_records, reg_contents, media_durations=md, timed_segments=segs)
    check(reg_status["effective_edition_state"] == "remediation_pending", "regression re-opens remediation_pending")
    check(reg_status["unremediated"] == [{"amendment_id": "amnd-calder-scope-001", "destination": "youtube", "state": "missing"}],
          "regression names destination and state")

    # 3. D2 pre-receipt review rule: dropping the amendment's edition-review/1 triggers unreviewed_amendment.
    no_review_records = [b for b in records if b["id"] != "rev-amnd-calder-001"]
    unrev_codes = {i.code for i in amnd.check_amendments(no_review_records, contents, require_complete=False)}
    check("unreviewed_amendment" in unrev_codes, "missing amendment review triggers unreviewed_amendment")

    # 4. D3 media_time mismatch caught via check_selector (without extending dependencies/v3).
    short_codes = {
        i.code
        for i in amnd.check_amendments(
            records, contents,
            media_durations={"resource_snapshot/snap-calder-captions-en/r1": 15.0},
            require_complete=False,
        )
    }
    check(short_codes == {"selector_mismatch"}, "media_time beyond media_duration triggers selector_mismatch")

    # 5. CLI: comuvia bundle verify and comuvia bundle amendments --require-remediated.
    bundle_ok = work / "bundle-ok.jsonl"
    bundle_ok.write_bytes(b"".join(comuvia.canonicalize(b) + b"\n" for b in records))
    bundle_reg = work / "bundle-reg.jsonl"
    bundle_reg.write_bytes(b"".join(comuvia.canonicalize(b) + b"\n" for b in reg_records))
    files = {}
    for key, data in reg_contents.items():
        name = f"{key[1]}.r{key[2]}.bin"
        (work / name).write_bytes(data)
        files[amnd.label(key)] = name
    cmap = work / "content-map.json"
    cmap.write_text(json.dumps(files), encoding="utf-8")

    def run_cli(*cli_args: str) -> tuple[int, dict]:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(list(cli_args))
        return rc, json.loads(buf.getvalue())

    rc_v, out_v = run_cli("--json", "bundle", "verify", str(bundle_ok), "--content-map", str(cmap), "--check-embedded")
    check(rc_v == 0 and out_v["ok"], "CLI bundle verify passes")
    rc_a, out_a = run_cli("--json", "bundle", "amendments", str(bundle_ok), "--content-map", str(cmap), "--require-remediated")
    check(rc_a == 0 and out_a["ok"], "CLI bundle amendments --require-remediated passes on complete bundle")
    rc_r, out_r = run_cli("--json", "bundle", "amendments", str(bundle_reg), "--content-map", str(cmap), "--require-remediated")
    check(rc_r == 1 and not out_r["ok"], "CLI bundle amendments --require-remediated fails on regression bundle")

    summary = {
        "tutorial": "L",
        "records": len(records),
        "effective_edition_state": status["effective_edition_state"],
        "counts": status["counts"],
        "regression_state": reg_status["effective_edition_state"],
        "cli": {
            "bundle_verify_ok": out_v["ok"],
            "require_remediated_complete_rc": rc_a,
            "require_remediated_regression_rc": rc_r,
        },
    }
    print(json.dumps(summary) if args.json else json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
