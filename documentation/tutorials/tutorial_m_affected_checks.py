"""Tutorial M: following a correction to the checks it touches.

Runs offline against an installed comuvia wheel (no tutorial helper modules) and the
repository fixtures:

    python tutorial_m_affected_checks.py --fixtures <repo>/fixtures/synthetic --work <empty directory>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import comuvia
from comuvia.profiles import dependencies

WHO = {"data_origin": "synthetic", "recorded_by": "fixture:records-desk"}
TEXT = "text/plain; charset=utf-8"


def check(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"TUTORIAL M CHECK FAILED: {message}")


def key_of(body: dict) -> tuple:
    return (body["record_type"], body["id"], body["revision"])


def load_fixture(fixture: Path) -> tuple[list[dict], dict[tuple, bytes]]:
    records = [comuvia.load_record(p.read_bytes()) for p in sorted((fixture / "records").glob("*.json"))]
    sources = {comuvia.content_digest(p.read_bytes()): p.read_bytes() for p in sorted((fixture / "source").iterdir())}
    contents = {key_of(b): sources[b["content"]["digest"]] for b in records if "content" in b}
    return records, contents


def results(report: dict) -> dict[str, str]:
    return {c["record"]["id"]: c.get("result", c["status"]) for c in report["checks"]}


def entry(report: dict, name: str) -> dict:
    return next(c for c in report["checks"] if c["record"]["id"] == name)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fixtures", required=True, help="path to fixtures/synthetic")
    parser.add_argument("--work", required=True, help="an empty working directory")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    fixture = Path(args.fixtures) / "statement-checks"
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    expected = json.loads((fixture / "expected.json").read_bytes())["affected_checks"]
    records, contents = load_fixture(fixture)
    by_key = {key_of(b): b for b in records}
    old_lease = by_key[("resource_snapshot", "snap-lease-page-1", 1)]
    new_lease = by_key[("resource_snapshot", "snap-lease-page-1", 2)]

    # 1. The bundle is clean: every quote matches the page it pins.
    check(comuvia.verify_bundle(records, contents=contents).ok, "the bundle verifies")

    # 2. The two older tools. stale_pins lists all three lease quotes; impact names no check.
    stale = sorted(pin.id for pin in comuvia.stale_pins(records))
    check(stale == ["lease-deposit", "lease-rent", "lease-start"], f"stale pins {stale}")
    reached = {r["record"]["record_type"] for r in dependencies.impact(records, new_lease, contents=contents)["records"]}
    check("assessment" not in reached, "impact does not name checks")

    # 3. affected_checks: one check changed.
    report = comuvia.affected_checks(records, new_lease, contents=contents)
    check(results(report) == expected["results"], f"results {results(report)}")
    check(report["summary"] == expected["summary"], f"summary {report['summary']}")
    rent = entry(report, "check-rent")
    check([(x["pointer"], x["side"], x["result"]) for x in rent["links"]] == [("/evidence/0", "evidence", "changed")],
          "the changed link is the lease quote")

    # 4. Without the corrected bytes nothing is guessed.
    blind = comuvia.affected_checks(records, new_lease)
    check({x["reason"] for c in blind["checks"] for x in c.get("links", ())} == {"no_bytes"}, "no bytes, so unscoped")
    tampered = comuvia.affected_checks(records, new_lease, contents={key_of(new_lease): contents[key_of(old_lease)]})
    check({x["reason"] for c in tampered["checks"] for x in c.get("links", ())} == {"content_digest_mismatch"},
          "other bytes are refused, so unscoped")

    # 5. Doing the check again: a new quote from the corrected page and a new revision of the check.
    later = "2031-04-10T09:00:00Z"
    new_quote = comuvia.revise(
        by_key[("source_assertion", "lease-rent", 1)], recorded_at=later, resource=comuvia.reference_to(new_lease),
        quote={"exact": "The rent is $950 per month, due on the first day.", "verbatim": True, "language": "en", "translation": None},
        selector=comuvia.locate_quote("The rent is $950 per month, due on the first day.", contents[key_of(new_lease)], context_chars=0),
        **WHO)
    redone = comuvia.revise(
        by_key[("assessment", "check-rent", 1)], recorded_at=later, assessed_at=later,
        evidence=[comuvia.reference_to(new_quote)], verdict="contradicted", **WHO)
    after = [*records, new_quote, redone]
    check(comuvia.verify_bundle(after, contents=contents).ok, "the bundle still verifies")
    second = comuvia.affected_checks(after, new_lease, contents=contents)
    check(results(second)["check-rent"] == "unaffected", "a check done again leaves the list")
    check(entry(second, "check-rent")["verdict"] == "contradicted", "the new verdict is reported")

    # 6. Editing the letter reaches the statement side, and only the edited sentence.
    letter = by_key[("resource_snapshot", "snap-letter", 1)]
    text = contents[key_of(letter)].decode("utf-8").replace("a deposit of $500", "a deposit of $450")
    new_letter = comuvia.revise(letter, recorded_at=later, content=comuvia.snapshot_content(text.encode("utf-8"), TEXT), **WHO)
    edited = comuvia.affected_checks([*records, new_letter], new_letter, contents={key_of(new_letter): text.encode("utf-8")})
    check(results(edited) == {"check-deposit": "changed", "check-no-notice": "unchanged",
                              "check-rent": "unchanged", "check-start": "unchanged"}, f"letter edit {results(edited)}")
    check(entry(edited, "check-deposit")["links"][0]["side"] == "statement", "the statement side changed")

    # 7. A page that can no longer be relied on: a revision without retained bytes.
    first_records = [b for b in records if b is not new_lease]
    unknown = {"byte_length": {"unknown": "page_withdrawn"}, "digest": {"unknown": "page_withdrawn"}}
    kept = {name: old_lease["content"][name] for name in unknown}
    for identity in (unknown, kept):
        gone = comuvia.revise(
            old_lease, recorded_at=later, captured_assets=[], not_captured=["text"],
            content=comuvia.unretained_content(TEXT, **identity), **WHO)
        withdrawn = comuvia.affected_checks([*first_records, gone], gone, contents=contents)
        check(withdrawn["summary"]["unscoped"] == 3 and withdrawn["summary"]["unaffected"] == 1, "three checks lose their page")

    report_bytes = comuvia.canonicalize(report)
    (work / "affected-checks.json").write_bytes(report_bytes)
    again = comuvia.canonicalize(comuvia.affected_checks(reversed(records), new_lease, contents=contents))
    check(again == report_bytes, "the report does not depend on the record order")

    summary = {
        "tutorial": "M",
        "records": len(records),
        "stale_pins": len(stale),
        "results": results(report),
        "without_bytes": blind["summary"]["unscoped"],
        "after_the_second_check": results(second)["check-rent"],
        "letter_edit": results(edited),
        "page_withdrawn": withdrawn["summary"]["unscoped"],
    }
    print(json.dumps(summary) if args.json else json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
