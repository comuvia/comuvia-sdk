"""Tutorial N: comparing labelled facts, and saying what each evidence item is for.

Runs offline against an installed comuvia wheel (no tutorial helper modules) and the
repository fixtures:

    python tutorial_n_claim_support.py --fixtures <repo>/fixtures/synthetic --work <empty directory>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import comuvia
from comuvia.profiles import claim_support

WHO = {"data_origin": "synthetic", "recorded_by": "fixture:records-desk"}
LATER = "2031-05-08T09:00:00Z"


def check(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"TUTORIAL N CHECK FAILED: {message}")


def key_of(body: dict) -> tuple:
    return (body["record_type"], body["id"], body["revision"])


def load_fixture(fixture: Path) -> tuple[list[dict], dict[tuple, bytes]]:
    records = [comuvia.load_record(p.read_bytes()) for p in sorted((fixture / "records").glob("*.json"))]
    sources = {comuvia.content_digest(p.read_bytes()): p.read_bytes() for p in sorted((fixture / "source").iterdir())}
    return records, {key_of(b): sources[b["content"]["digest"]] for b in records if "content" in b}


def rows(records: list[dict], **options) -> list[tuple]:
    return [(i.record.split("/")[1], i.code, i.severity, i.label) for i in claim_support.check_claim_support(records, **options)]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fixtures", required=True, help="path to fixtures/synthetic")
    parser.add_argument("--work", required=True, help="an empty working directory")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    records, contents = load_fixture(Path(args.fixtures) / "claim-support")
    by_id = {b["id"]: b for b in records}

    # 1. Every quote matches its page, so the core checks have nothing to say.
    core = comuvia.verify_bundle(records, contents=contents, check_profiles=False)
    check(core.ok, "the quotes are word for word")

    # 2. The labelled facts show the wrong date.
    found = rows(records)
    check(found == [
        ("check-deposit", "fact_not_in_evidence", "warning", "deposit_paid_on"),
        ("check-start", "fact_differs", "error", "term_start"),
    ], f"findings {found}")
    check("4 March 2030" in contents[key_of(by_id["snap-lease-page-1"])].decode("utf-8"), "the wrong date is on the page")

    # 3. verify_bundle reports errors only.
    bundle = comuvia.verify_bundle(records, contents=contents)
    check([i.code for i in bundle.issues] == ["fact_differs"], "the bundle reports the error")

    # 4. Expiry is checked against the caller's date.
    expired = [row for row in rows(records, as_of="2032-03-01") if row not in found]
    check(expired == [("stmt-rent", "statement_expired", "warning", "")], f"expired {expired}")

    # 5. Correct the letter: a new page, a new quote and a new revision of the check.
    letter = by_id["snap-letter"]
    text = contents[key_of(letter)].decode("utf-8").replace("started on 4 March", "started on 1 March")
    new_letter = comuvia.revise(
        letter, recorded_at=LATER, content=comuvia.snapshot_content(text.encode("utf-8"), letter["content"]["media_type"]), **WHO)
    exact = "My lease started on 1 March 2030."
    fact = {"label": "term_start", "kind": "date", "value": "2030-03-01", "text": "1 March 2030"}
    new_statement = comuvia.revise(
        by_id["stmt-start"], recorded_at=LATER, resource=comuvia.reference_to(new_letter),
        quote={**by_id["stmt-start"]["quote"], "exact": exact}, selector=comuvia.locate_quote(exact, text, context_chars=0),
        extensions={claim_support.NAMESPACE: {"basis": "document", "facts": [fact]}}, **WHO)
    new_check = comuvia.revise(
        by_id["check-start"], recorded_at=LATER, assessed_at=LATER, assertion=comuvia.reference_to(new_statement), **WHO)
    corrected = [*records, new_letter, new_statement, new_check]
    check([row[0] for row in rows(corrected)] == ["check-deposit"], "the new revision clears the error")
    check(comuvia.verify_bundle(corrected, contents={**contents, key_of(new_letter): text.encode("utf-8")}).ok,
          "the corrected bundle verifies, with its history")

    # 6. Roles that do not fit the verdict.
    roles = by_id["check-rent"]["extensions"][claim_support.NAMESPACE]["evidence_roles"]
    odd = comuvia.revise(
        by_id["check-rent"], recorded_at=LATER,
        extensions={claim_support.NAMESPACE: {"evidence_roles": [{**roles[0], "role": "contradicts"}]}}, **WHO)
    conflicts = [row[1:3] for row in rows([*records, odd]) if row[0] == "check-rent"]
    check(conflicts == [("evidence_role_conflict", "warning")] * 2, f"conflicts {conflicts}")

    (work / "findings.json").write_text(json.dumps(found, indent=2) + "\n", encoding="utf-8", newline="")
    summary = {
        "tutorial": "N",
        "records": len(records),
        "findings": [list(row) for row in found],
        "bundle_issues": [i.code for i in bundle.issues],
        "expired": [row[0] for row in expired],
        "after_the_correction": [list(row) for row in rows(corrected)],
        "role_conflicts": len(conflicts),
    }
    print(json.dumps(summary) if args.json else json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
