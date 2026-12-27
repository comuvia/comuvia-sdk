"""Tutorial O: scanned pages, page labels and sentences that cross a line.

Runs offline against an installed comuvia wheel (no tutorial helper modules) and the
repository fixtures:

    python tutorial_o_page_evidence.py --fixtures <repo>/fixtures/synthetic --work <empty directory>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import comuvia
from comuvia.profiles import page_evidence

WHO = {"data_origin": "synthetic", "recorded_by": "fixture:records-desk"}
LATER = "2031-06-12T09:00:00Z"
SENTENCE = "The tenant must return both keys by noon on that day."


def check(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"TUTORIAL O CHECK FAILED: {message}")


def key_of(body: dict) -> tuple:
    return (body["record_type"], body["id"], body["revision"])


def rows(records: list[dict], **supplied) -> list[tuple]:
    return [(i.record.split("/")[1], i.code, i.severity) for i in page_evidence.check_page_evidence(records, **supplied)]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fixtures", required=True, help="path to fixtures/synthetic")
    parser.add_argument("--work", required=True, help="an empty working directory")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    fixture = Path(args.fixtures) / "page-evidence"
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    records = [comuvia.load_record(p.read_bytes()) for p in sorted((fixture / "records").glob("*.json"))]
    by_id = {b["id"]: b for b in records}
    files = {name: (fixture / "artifacts" / name).read_bytes() for name in ("notice.pdf", "notice-page-1.png", "notice-page-1.raw.txt")}
    sources = {comuvia.content_digest(p.read_bytes()): p.read_bytes() for p in sorted((fixture / "source").iterdir())}
    contents = {key_of(b): sources[b["content"]["digest"]] for b in records if b["record_type"] == "resource_snapshot"}
    notice = by_id["snap-notice"]

    # 1. A sentence that crosses a line is not in the raw text. It is in the cleaned text.
    raw = files["notice-page-1.raw.txt"]
    try:
        comuvia.locate_quote(SENTENCE, raw)
        refused = set()
    except comuvia.RefusalError as refusal:
        refused = set(refusal.codes)
    check(refused == {"quote_mismatch"}, "the raw text breaks the sentence")
    cleaned = comuvia.clean_text(raw)
    check(cleaned.encode("utf-8") == contents[key_of(notice)], "the retained text is the cleaned text")
    selector = comuvia.locate_quote(SENTENCE, cleaned, context_chars=0)
    check(selector == by_id["quote-keys"]["selector"], "the quote is found after cleaning")

    # 2. Everything agrees with the bytes that were supplied.
    supplied = {"contents": contents, "images": {key_of(notice): files["notice-page-1.png"]},
                "files": {key_of(notice): files["notice.pdf"]}, "raw_texts": {key_of(notice): raw}}
    found = rows(records, **supplied)
    check(found == [("check-received", "evidence_not_filed", "warning")], f"findings {found}")
    check(comuvia.verify_bundle(records, contents=contents).ok, "the bundle verifies")

    # 3. The stamp: a page, a box and a reader.
    stamp = by_id["quote-stamp"]["extensions"][page_evidence.NAMESPACE]
    check(stamp["region"]["box"] == [5490, 303, 9608, 1213], "the box of the stamp")
    width, height = 306, 396  # the fixture image, in pixels
    left, top, right, bottom = stamp["region"]["box"]
    pixels = [round(left * width / 10_000), round(top * height / 10_000), round(right * width / 10_000), round(bottom * height / 10_000)]
    check(pixels == [168, 12, 294, 48], f"the box in pixels {pixels}")

    # 4. Another scan of the page is caught.
    other = {**supplied, "images": {key_of(notice): files["notice-page-1.png"] + b"\0"}}
    check(("snap-notice", "content_digest_mismatch", "error") in rows(records, **other), "a changed image is caught")

    # 5. The redacted copy leads back to its original.
    pin = by_id["snap-notice-redacted"]["extensions"][page_evidence.NAMESPACE]["redacted_copy_of"]
    check(pin == comuvia.reference_to(notice), "the redacted copy pins the original")

    # 6. Filing the original clears the warning; withdrawing the copy names the other check.
    def refile(page: dict, state: str) -> dict:
        support = {**page["extensions"][page_evidence.NAMESPACE], "filing_state": state}
        return comuvia.revise(page, recorded_at=LATER, extensions={page_evidence.NAMESPACE: support}, **WHO)

    check(rows([*records, refile(notice, "filed")]) == [], "a filed page gives no warning")
    withdrawn = rows([*records, refile(by_id["snap-notice-redacted"], "withdrawn")])
    check([row[0] for row in withdrawn] == ["check-keys", "check-received"], f"after the withdrawal {withdrawn}")

    (work / "findings.json").write_text(json.dumps(found, indent=2) + "\n", encoding="utf-8", newline="")
    summary = {
        "tutorial": "O",
        "records": len(records),
        "cleaning": comuvia.TEXT_CLEANING,
        "findings": [list(row) for row in found],
        "stamp_in_pixels": pixels,
        "after_the_withdrawal": [row[0] for row in withdrawn],
    }
    print(json.dumps(summary) if args.json else json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
