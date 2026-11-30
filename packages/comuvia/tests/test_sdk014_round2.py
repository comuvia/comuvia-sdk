"""SDK-014 round 2: one regression test for each of D1-D6, one per surviving D7 mutant, and the cheap notes.

The review is ``documentation/agent/sdk-014-review.md`` section 3. Characters that an editor or
tool could drop or decode (U+FEFF, U+202E, U+200B, lone surrogates) are built with ``chr()``.
"""

from __future__ import annotations

import hashlib
import time
import unittest
from unittest import mock

from comuvia import (
    RefusalError,
    canonicalize,
    descriptor_content,
    document_span_selector,
    new_record,
    reference_to,
    revise,
    snapshot_content,
    table_cell_selector,
    verify_bundle,
)
from comuvia import selectors as sel
from comuvia.profiles import citation_hygiene as ch
from comuvia.profiles import dependencies as dp

NS = ch.NAMESPACE
PTR = "/extensions/org.comuvia.citation-hygiene~1v1"
V3_SELECTION = "/extensions/org.comuvia.dependencies~1v3/depends_on/0/selection"
BOM = chr(0xFEFF)
MEANING = {"measure": "operating_margin", "unit": "percent", "period": "FY2026", "geography": "Synthland"}
QUOTE = {"exact": "margin was 14.2% in FY2026.", "prefix": "Table 2 shows that ", "suffix": " Next."}


def _sha(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _pointer(entry: str) -> str:
    return "/domain_tiers/" + entry.replace("~", "~0").replace("/", "~1")


def snapshot(rec_id: str, data: bytes, *, locator: str = "https://example.org/source.txt",
             media_type: str = "text/plain; charset=utf-8", extensions: dict | None = None) -> dict:
    return new_record(
        "resource_snapshot", rec_id, data_origin="synthetic", recorded_by="recorder:test",
        recorded_at="2027-01-10T10:00:00Z", resource_type="dataset", locator=locator,
        captured_at="2027-01-10T10:00:00Z", source_published_at={"date": "2027-01-10", "precision": "day"},
        source_version="1", content=snapshot_content(data, media_type), language="en",
        captured_assets=["payload"], not_captured=[], extensions=extensions or {},
    )


def descriptor(rec_id: str, extensions: dict) -> tuple[dict, bytes]:
    data = canonicalize({"card": rec_id})
    body = new_record(
        "artifact_descriptor", rec_id, data_origin="synthetic", recorded_by="recorder:test",
        recorded_at="2027-01-10T11:00:00Z", content=descriptor_content(data, "application/json"),
        content_schema="example/1", origin={"name": "Synthetic test producer", "locator": "https://example.org/producer"},
        published_at={"date": "2027-01-10", "precision": "day"}, retrieved_at="2027-01-10T11:00:00Z",
        units=["percent"], rights_reference={"unknown": "synthetic_fixture"}, access="public",
        locator=f"https://example.org/artifacts/{rec_id}.json", extensions=extensions,
    )
    return body, data


def findings(records, **kwargs) -> set[tuple[str, str, str, str]]:
    return {(f.record, f.pointer, f.code, f.severity) for f in ch.check_citation_hygiene(records, **kwargs)}


def label(body: dict) -> str:
    return dp.label(dp.key_of(body))


def statuses(old: bytes, new: bytes, selections: dict, media_type: str = "application/json") -> dict:
    """``selection_status`` of each dependent after its v3 source changes from ``old`` to ``new``."""
    observed = {dp.NAMESPACE_V3: {"value_origin": "observed", "meaning": MEANING, "coverage": "complete", "depends_on": []}}
    src1 = snapshot("src-model", old, media_type=media_type, extensions=observed)
    src2 = revise(src1, data_origin="synthetic", recorded_by="recorder:test", recorded_at="2027-01-12T10:00:00Z",
                  content=snapshot_content(new, media_type), source_version="2")
    bundle, contents = [src1, src2], {dp.key_of(src1): old, dp.key_of(src2): new}
    for rec_id, selection in selections.items():
        body, data = descriptor(rec_id, {dp.NAMESPACE_V3: {
            "value_origin": "derived", "meaning": MEANING, "coverage": "complete",
            "depends_on": [{"role": "data_input", "pin": reference_to(src1), "selection": selection}]}})
        bundle.append(body)
        contents[dp.key_of(body)] = data
    assert dp.check_bundle(bundle, contents) == [], dp.check_bundle(bundle, contents)
    report = dp.impact(bundle, src2, contents=contents)
    return {r["record"]["id"]: r.get("selection_status") for r in report["records"] if r["record"]["id"] in selections}


def cells_model(**cells) -> bytes:
    return canonicalize({"sheets": {"P&L": {"cells": cells}}})


class D1CanonicalUrlTest(unittest.TestCase):
    def test_a_query_left_empty_loses_its_question_mark(self):
        for url in (
            "https://e.example/a?&utm_source=chatgpt.com",
            "https://e.example/a?utm_source=chatgpt.com&",
            "https://e.example/a?utm_source=chatgpt.com",
        ):
            with self.subTest(url=url):
                self.assertEqual(ch.inspect_url(url)["canonical_url"], "https://e.example/a")
        self.assertEqual(ch.inspect_url("https://e.example/a?&utm_source=claude#part-2")["canonical_url"],
                         "https://e.example/a#part-2")
        self.assertEqual(ch.inspect_url("https://e.example/a?id=4&utm_source=claude&")["canonical_url"],
                         "https://e.example/a?id=4&")


class D2UnreadableQuoteBytesTest(unittest.TestCase):
    ZIP = b"PK\x03\x04\x14\x00\x08\x00\xff\xfe synthetic container"
    PAGES = canonicalize({"pages": {"p-1": {"text": "Table 2 shows that margin was 14.2% in FY2026. Next."}}})
    IMAGE_BLOCK = canonicalize({"blocks": {"slide-4-shape-2": {"image": "chart-01"}}})
    BLOCKS = canonicalize({"blocks": {"slide-4-shape-2": {"text": "Table 2 shows that margin was 41.2% in FY2026. Next."}}})

    def cases(self):
        span = document_span_selector("slide", "slide-4-shape-2", quote=QUOTE)
        return (
            ("ZIP bytes, text_quote", self.ZIP, {"kind": "text_quote", **QUOTE}, False),
            ("ZIP bytes, document_span", self.ZIP, span, False),
            ("a JSON object that is not a block map", self.PAGES, document_span_selector("page", "p-1", quote=QUOTE), False),
            ("a block without text", self.IMAGE_BLOCK, span, False),
            ("control: a readable block with another figure", self.BLOCKS, span, True),
        )

    def test_citation_selector(self):
        for name, data, selector, mismatch in self.cases():
            with self.subTest(name):
                src = snapshot("src-x", data)
                card, card_data = descriptor("card", {NS: {"claim_criticality": "contextual",
                                                           "citations": [{"pin": reference_to(src), "selector": selector}]}})
                contents = {dp.key_of(src): data, dp.key_of(card): card_data}
                want = {(label(card), f"{PTR}/citations/0/selector", "verbatim_quote_mismatch", "error")} if mismatch else set()
                self.assertEqual(findings([src, card], contents=contents), want)
                self.assertIs(verify_bundle([src, card], contents=contents).ok, not mismatch)

    def test_dependencies_v3_edge(self):
        for name, data, selector, mismatch in self.cases():
            with self.subTest(name):
                src = snapshot("src-x", data)
                card, card_data = descriptor("card", {NS: {"claim_criticality": "contextual", "citations": []},
                                                      dp.NAMESPACE_V3: {"value_origin": "derived", "meaning": MEANING,
                                                                        "coverage": "complete", "depends_on": [
                                                                            {"role": "data_input", "pin": reference_to(src),
                                                                             "selection": selector}]}})
                contents = {dp.key_of(src): data, dp.key_of(card): card_data}
                want = {(label(card), V3_SELECTION, "verbatim_quote_mismatch", "error")} if mismatch else set()
                self.assertEqual(findings([src, card], contents=contents), want)


class D3NullProfileTest(unittest.TestCase):
    def test_null_is_invalid_and_triggers_the_profiled_run(self):
        data = b"Synthetic filing text."
        src = snapshot("src-null", data, locator="https://example.org/q4.txt?utm_source=chatgpt.com", extensions={NS: None})
        self.assertTrue(ch.carries_profile([src]))
        self.assertEqual(findings([src], scope="profiled"), {
            (label(src), PTR, "invalid_citation_profile", "error"),
            (label(src), "/locator", "llm_referral_leak", "error"),
        })
        report = verify_bundle([src], contents={dp.key_of(src): data})
        self.assertTrue(report.hygiene_checked)
        self.assertIn(("resource_snapshot/src-null/r1:" + PTR, "invalid_citation_profile"),
                      {(i.pointer, i.code) for i in report.issues})
        absent = snapshot("src-absent", data)
        self.assertFalse(ch.carries_profile([absent]))
        self.assertFalse(verify_bundle([absent], contents={dp.key_of(absent): data}).hygiene_checked)


class D4UnindexableRecordsTest(unittest.TestCase):
    def test_reported_by_position_without_raising(self):
        good = snapshot("src-good", b"Synthetic.")
        no_id = {k: v for k, v in good.items() if k != "id"}
        text_revision = dict(good, id="src-text-revision", revision="1")
        list_id = dict(good, id=["src", "list"])
        bool_revision = dict(good, id="src-bool-revision", revision=True)
        no_type = {k: v for k, v in good.items() if k != "record_type"}
        records = [good, no_id, text_revision, list_id, bool_revision, no_type, "not a record"]
        self.assertEqual(findings(records), {
            ("#1", "/id", "invalid_citation_profile", "error"),
            ("#2", "/revision", "invalid_citation_profile", "error"),
            ("#3", "/id", "invalid_citation_profile", "error"),
            ("#4", "/revision", "invalid_citation_profile", "error"),
            ("#5", "/record_type", "invalid_citation_profile", "error"),
            ("#6", "", "invalid_citation_profile", "error"),
        })
        self.assertEqual(findings([good]), set())

    def test_n8_duplicate_key_last_wins(self):
        leaky = snapshot("src-dup", b"Synthetic.", locator="https://example.org/x?utm_source=chatgpt.com")
        clean = snapshot("src-dup", b"Synthetic.", locator="https://example.org/x")
        self.assertEqual(findings([leaky, clean]), set())
        self.assertEqual({c for (_, _, c, _) in findings([clean, leaky])}, {"llm_referral_leak"})


class D5DomainTierEntriesTest(unittest.TestCase):
    def test_entries_that_could_never_match_are_refused(self):
        for entry in (
            "*.medium.com", "https://medium.com", "medium.com:443", "user@medium.com", "medium.com?x",
            "-medium.com", "medium-.com", "medium..com", "m" + chr(0xE9) + "dium.com", "a" * 64 + ".example",
            ".", "example.org/posts?page=2", "example.org/a b", "example.org/#top",
        ):
            with self.subTest(entry=entry):
                with self.assertRaises(RefusalError) as caught:
                    ch.inspect_url("https://example.org/", domain_tiers={entry: "general_web"})
                self.assertEqual([(i.pointer, i.code) for i in caught.exception.issues],
                                 [(_pointer(entry), "invalid_citation_profile")])

    def test_duplicates_after_normalisation_are_refused(self):
        for tiers, duplicate in (
            ({"Medium.com": "unverified_ugc", "medium.com": "general_web"}, "medium.com"),
            ({"example.org/posts": "unverified_ugc", "example.org/posts/": "general_web"}, "example.org/posts/"),
            ({".gov.example": "primary_official", "gov.example.": "general_web"}, "gov.example."),
        ):
            with self.subTest(tiers=tiers):
                with self.assertRaises(RefusalError) as caught:
                    ch.inspect_url("https://example.org/", domain_tiers=tiers)
                self.assertEqual([(i.pointer, i.code) for i in caught.exception.issues],
                                 [(_pointer(duplicate), "invalid_citation_profile")])

    def test_valid_forms_still_match(self):
        tiers = {".Journal.Example.ORG.": "peer_reviewed", "example.org/Posts": "unverified_ugc", "xn--bcher-kva.example": "general_web"}
        self.assertEqual(ch.inspect_url("https://a.journal.example.org/x", domain_tiers=tiers)["authority_tier"], "peer_reviewed")
        self.assertEqual(ch.inspect_url("https://example.org/Posts/1", domain_tiers=tiers)["authority_tier"], "unverified_ugc")
        self.assertEqual(ch.inspect_url("https://example.org/posts/1", domain_tiers=tiers)["tier_source"], "default",
                         "paths are compared as written (N6)")

    def test_n10_verify_bundle_refuses_a_bad_table_up_front(self):
        for check_hygiene in (False, True):
            with self.subTest(check_hygiene=check_hygiene):
                with self.assertRaises(RefusalError) as caught:
                    verify_bundle([], domain_tiers={"*.example": "general_web"}, check_hygiene=check_hygiene)
                self.assertEqual({i.code for i in caught.exception.issues}, {"invalid_citation_profile"})

    def test_n5_the_table_is_parsed_once_per_check(self):
        snapshots = [snapshot(f"src-{n}", b"x", locator=f"https://host{n}.example/a") for n in range(40)]
        tiers = {f"tier{n}.example": "general_web" for n in range(500)}
        with mock.patch.object(ch, "_parse_entry", wraps=ch._parse_entry) as parse:
            ch.check_citation_hygiene(snapshots, domain_tiers=tiers)
        self.assertEqual(parse.call_count, len(tiers))


class D6ByteOrderMarkTest(unittest.TestCase):
    def test_the_source_writes_the_bom_as_an_escape(self):
        import inspect
        source = inspect.getsource(dp._table_cell_slice)
        self.assertNotIn(BOM, source)
        self.assertIn('startswith("' + chr(92) + 'ufeff")', source)

    def test_a1_of_a_csv_with_and_without_a_bom(self):
        # Without a BOM the first character is kept: "region" -> "Region" changes A1. If the
        # strip test were startswith(""), both would lose their first character and look equal.
        self.assertEqual(statuses(b"region,revenue\nnorth,100\n", b"Region,revenue\nnorth,100\n",
                                  {"card": table_cell_selector("csv", "A1")}, "text/csv")["card"], "changed")
        self.assertEqual(statuses(b"region,revenue\nnorth,100\n", b"region,revenue\nnorth,100\nsouth,90\n",
                                  {"card": table_cell_selector("csv", "A1")}, "text/csv")["card"], "unchanged")


class D7SurvivingMutantsTest(unittest.TestCase):
    """One test per mutant of A1 item 3 that survived round 1."""

    def test_bom_strip_removed(self):
        with_bom = (BOM + "region,revenue\nnorth,100\n").encode("utf-8")
        without = "region,revenue\nnorth,100\n".encode("utf-8")
        self.assertEqual(statuses(with_bom, without, {"card": table_cell_selector("csv", "A1:B1")}, "text/csv")["card"],
                         "unchanged")
        twice = (BOM + BOM + "region,revenue\n").encode("utf-8")
        self.assertEqual(statuses(twice, with_bom, {"card": table_cell_selector("csv", "A1")}, "text/csv")["card"],
                         "changed", "only one leading U+FEFF is stripped")

    def test_newline_argument_removed(self):
        old = b"region,revenue\rnorth,100\rsouth,90\r"
        new = b"region,revenue\rnorth,100\rsouth,95\r"
        self.assertEqual(statuses(old, new, {"card-north": table_cell_selector("csv", "B2"),
                                             "card-south": table_cell_selector("csv", "B3")}, "text/csv"),
                         {"card-north": "unchanged", "card-south": "changed"})
        quoted_old = b'note,value\r\n"two\r\nlines",1\r\n'
        quoted_new = b'note,value\r\n"two\r\nlines",2\r\n'
        self.assertEqual(statuses(quoted_old, quoted_new, {"card-a2": table_cell_selector("csv", "A2"),
                                                           "card-b2": table_cell_selector("csv", "B2")}, "text/csv"),
                         {"card-a2": "unchanged", "card-b2": "changed"})

    def test_sheet_default_dropped(self):
        old, new = b"a,b\n1,2\n3,4\n", b"a,b\n1,2\n3,5\n"
        for sheet in ("csv", "default"):
            with self.subTest(sheet=sheet):
                self.assertEqual(statuses(old, new, {"card-row2": table_cell_selector(sheet, "A2:B2"),
                                                     "card-b3": table_cell_selector(sheet, "B3")}, "text/csv"),
                                 {"card-row2": "unchanged", "card-b3": "changed"})

    def test_formula_pin_checked_on_every_present_cell(self):
        pin = _sha("=A1")
        old = cells_model(C14={"value": 1, "formula": "=A1"}, D14={"value": 2, "formula": "=B1"}, C20={"value": 1})
        new = cells_model(C14={"value": 1, "formula": "=A1"}, D14={"value": 2, "formula": "=B1"}, C20={"value": 2})
        self.assertEqual(statuses(old, new, {"card": table_cell_selector("P&L", "C14:D14", formula_sha256=pin)})["card"],
                         "unscoped", "D14's formula does not match the pin")
        same = cells_model(C14={"value": 1, "formula": "=A1"}, D14={"value": 2, "formula": "=A1"}, C20={"value": 1})
        same2 = cells_model(C14={"value": 1, "formula": "=A1"}, D14={"value": 2, "formula": "=A1"}, C20={"value": 2})
        self.assertEqual(statuses(same, same2, {"card": table_cell_selector("P&L", "C14:D14", formula_sha256=pin)})["card"],
                         "unchanged", "Q4: identical formulas in the range pass")

    def test_quote_must_occur_exactly_once(self):
        twice = "Table 2 shows that margin was 14.2% in FY2026. Next. Table 2 shows that margin was 14.2% in FY2026. Next."
        old = canonicalize({"blocks": {"b-1": {"text": twice}, "b-2": {"text": "a"}}})
        new = canonicalize({"blocks": {"b-1": {"text": twice}, "b-2": {"text": "b"}}})
        self.assertEqual(statuses(old, new, {"card": document_span_selector("slide", "b-1", quote=QUOTE)})["card"], "unscoped")
        once = "Table 2 shows that margin was 14.2% in FY2026. Next."
        old1 = canonicalize({"blocks": {"b-1": {"text": once}, "b-2": {"text": "a"}}})
        new1 = canonicalize({"blocks": {"b-1": {"text": once}, "b-2": {"text": "b"}}})
        self.assertEqual(statuses(old1, new1, {"card": document_span_selector("slide", "b-1", quote=QUOTE)})["card"], "unchanged")

    def test_grid_absent_cell_is_not_null(self):
        # Row 2 is shorter than row 1, so C2 is absent in "old" and an explicit null in "new".
        old = canonicalize({"sheets": {"Grid": [[1, 2, 3], [4, 5]]}})
        new = canonicalize({"sheets": {"Grid": [[1, 2, 3], [4, 5, None]]}})
        self.assertEqual(statuses(old, new, {"card": table_cell_selector("Grid", "A2:C2")})["card"], "changed")
        self.assertEqual(statuses(new, old, {"card": table_cell_selector("Grid", "A2:C2")})["card"], "changed")
        self.assertEqual(statuses(old, new, {"card": table_cell_selector("Grid", "A1:C1")})["card"], "unchanged")

    def test_grid_and_csv_rectangles_are_not_expanded(self):
        huge = "A1:ZZZ9999999"
        for name, old, new, sheet, media_type in (
            ("grid", canonicalize({"sheets": {"Grid": [[1, 2], [3, 4]]}}),
             canonicalize({"sheets": {"Grid": [[1, 2], [3, 5]]}}), "Grid", "application/json"),
            ("csv", b"1,2\n3,4\n", b"1,2\n3,5\n", "csv", "text/csv"),
        ):
            with self.subTest(name):
                started = time.monotonic()
                self.assertEqual(statuses(old, new, {"card": table_cell_selector(sheet, huge)}, media_type)["card"], "changed")
                self.assertLess(time.monotonic() - started, 2.0, "the work is bounded by the payload, not the range")

    def test_block_map_quote_hashes_the_quote_not_the_block(self):
        old = canonicalize({"blocks": {"b-1": {"text": "Table 2 shows that margin was 14.2% in FY2026. Next. Old tail."}}})
        new = canonicalize({"blocks": {"b-1": {"text": "Table 2 shows that margin was 14.2% in FY2026. Next. New tail."}}})
        self.assertEqual(statuses(old, new, {"card-quote": document_span_selector("slide", "b-1", quote=QUOTE),
                                             "card-block": document_span_selector("slide", "b-1")}),
                         {"card-quote": "unchanged", "card-block": "changed"})

    def test_formula_null_is_not_tolerated(self):
        pin = _sha("=A1")
        old = cells_model(C14={"value": 1, "formula": None}, C20={"value": 1})
        new = cells_model(C14={"value": 1, "formula": None}, C20={"value": 2})
        self.assertEqual(statuses(old, new, {"card": table_cell_selector("P&L", "C14", formula_sha256=pin)})["card"], "unscoped")
        no_formula = cells_model(C14={"value": 1}, C20={"value": 1})
        no_formula2 = cells_model(C14={"value": 1}, C20={"value": 2})
        self.assertEqual(statuses(no_formula, no_formula2, {"card": table_cell_selector("P&L", "C14", formula_sha256=pin)})["card"],
                         "unchanged", "a cell without a formula member passes the pin")


class NotesTest(unittest.TestCase):
    def test_n2_grid_refuses_any_non_list_row(self):
        old = canonicalize({"sheets": {"Grid": [[1, 2], {"row": 2}]}})
        new = canonicalize({"sheets": {"Grid": [[1, 2], {"row": 3}]}})
        self.assertEqual(statuses(old, new, {"card": table_cell_selector("Grid", "A1:B1")})["card"], "unscoped")

    def test_n3_builders_refuse_what_the_digest_would_refuse(self):
        lone = chr(0xD800)
        cases = (
            (lambda: table_cell_selector("P&L", "C14", header="Margin " + lone), "/header"),
            (lambda: table_cell_selector("P&L" + chr(0x202E), "C14"), "/sheet"),
            (lambda: document_span_selector("slide", "b" + chr(0x200B) + "1"), "/block_id"),
            (lambda: document_span_selector("slide", "b-1", index=2 ** 53), "/index"),
            (lambda: document_span_selector("slide", "b-1", quote={"exact": "a" + lone, "prefix": "", "suffix": ""}), "/quote/exact"),
            (lambda: document_span_selector("slide", "b-1", quote={"exact": "a", "prefix": lone, "suffix": ""}), "/quote/prefix"),
            (lambda: document_span_selector("slide", "b-1", quote={"exact": "a", "prefix": "", "suffix": lone}), "/quote/suffix"),
        )
        for build, pointer in cases:
            with self.subTest(pointer=pointer):
                with self.assertRaises(RefusalError) as caught:
                    build()
                self.assertEqual([(i.pointer, i.code) for i in caught.exception.issues], [(pointer, "invalid_selector")])
        self.assertEqual(document_span_selector("slide", "b-1", index=2 ** 53 - 1)["index"], 2 ** 53 - 1)

    def test_n4_exports_and_docstring(self):
        self.assertIs(dp.DOCUMENT_LOCATOR_KINDS, sel.DOCUMENT_LOCATOR_KINDS)
        self.assertIn("v3", dp.profile_of.__doc__)


if __name__ == "__main__":
    unittest.main()
