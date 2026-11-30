"""``org.comuvia.dependencies/v3``: ``table_cell`` and ``document_span`` selectors, builders and impact."""

from __future__ import annotations

import hashlib
import time
import unittest

from comuvia import (
    RefusalError,
    canonicalize,
    descriptor_content,
    document_span_selector,
    new_record,
    parse_a1_range,
    reference_to,
    revise,
    snapshot_content,
    table_cell_selector,
)
from comuvia.profiles import dependencies as dp

V3_POINTER = "/extensions/org.comuvia.dependencies~1v3"
V2_POINTER = "/extensions/org.comuvia.dependencies~1v2"
BOM = chr(0xFEFF)  # built with chr() so that no editor or tool can drop or decode it


def _meaning() -> dict:
    return {"measure": "operating_margin", "unit": "percent", "period": "FY2026", "geography": "Synthland"}


def _snapshot(rec_id: str, data: bytes, media_type: str, *, ns: str = dp.NAMESPACE_V3) -> dict:
    return new_record(
        "resource_snapshot",
        rec_id,
        data_origin="synthetic",
        recorded_by="recorder:test",
        recorded_at="2027-01-10T10:00:00Z",
        resource_type="dataset",
        locator=f"https://example.org/{rec_id}",
        captured_at="2027-01-10T10:00:00Z",
        source_published_at={"date": "2027-01-10", "precision": "day"},
        source_version="1",
        content=snapshot_content(data, media_type),
        language="en",
        captured_assets=["payload"],
        not_captured=[],
        extensions={ns: {"value_origin": "observed", "meaning": _meaning(), "coverage": "complete", "depends_on": []}},
    )


def _dependent(rec_id: str, pin_target: dict, selection, *, ns: str = dp.NAMESPACE_V3) -> tuple[dict, bytes]:
    data = canonicalize({"card": rec_id})
    body = new_record(
        "artifact_descriptor",
        rec_id,
        data_origin="synthetic",
        recorded_by="recorder:test",
        recorded_at="2027-01-10T11:00:00Z",
        content=descriptor_content(data, "application/json"),
        content_schema="example/1",
        origin={"name": "Synthetic test producer", "locator": "https://example.org/producer"},
        published_at={"date": "2027-01-10", "precision": "day"},
        retrieved_at="2027-01-10T11:00:00Z",
        units=["percent"],
        rights_reference={"unknown": "synthetic_fixture"},
        access="public",
        locator=f"https://example.org/artifacts/{rec_id}.json",
        extensions={ns: {
            "value_origin": "derived",
            "meaning": _meaning(),
            "coverage": "complete",
            "depends_on": [{"role": "data_input", "pin": reference_to(pin_target), "selection": selection}],
        }},
    )
    return body, data


def _statuses(old: bytes, new: bytes, selections: dict, media_type: str = "application/json") -> dict:
    """``selection_status`` per dependent id after the source changes from ``old`` to ``new``."""
    src1 = _snapshot("src-model", old, media_type)
    src2 = revise(src1, data_origin="synthetic", recorded_by="recorder:test", recorded_at="2027-01-12T10:00:00Z",
                  content=snapshot_content(new, media_type), source_version="2")
    bundle, contents = [src1, src2], {dp.key_of(src1): old, dp.key_of(src2): new}
    for rec_id, selection in selections.items():
        body, data = _dependent(rec_id, src1, selection)
        bundle.append(body)
        contents[dp.key_of(body)] = data
    assert dp.check_bundle(bundle, contents) == [], dp.check_bundle(bundle, contents)
    report = dp.impact(bundle, src2, contents=contents)
    assert report["profile"] == dp.NAMESPACE_V3
    return {r["record"]["id"]: r.get("selection_status") for r in report["records"]}


def _sha(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _codes(error: RefusalError) -> list[tuple[str, str]]:
    return [(issue.pointer, issue.code) for issue in error.issues]


class A1RangeAndBuildersTest(unittest.TestCase):
    def test_parse_a1_range_positive(self):
        self.assertEqual(parse_a1_range("C14"), ((3, 14), (3, 14)))
        self.assertEqual(parse_a1_range("C14:F18"), ((3, 14), (6, 18)))
        self.assertEqual(parse_a1_range("AA1:AB2"), ((27, 1), (28, 2)))
        self.assertEqual(parse_a1_range("ZZZ9999999"), ((18278, 9999999), (18278, 9999999)))

    def test_parse_a1_range_refusals(self):
        for bad in ("A0", "D10:B10", "C14:C10", "AAAA1", "c14", "A01", "A10000000", "", "C14:", "C14:F", None, 14):
            with self.subTest(bad=bad):
                with self.assertRaises(RefusalError) as caught:
                    parse_a1_range(bad)
                self.assertEqual(_codes(caught.exception), [("/range", "invalid_selector")])

    def test_table_cell_selector(self):
        self.assertEqual(table_cell_selector("P&L", "C14:F14"), {"kind": "table_cell", "sheet": "P&L", "range": "C14:F14"})
        pin = _sha("=SUM(C1:C13)")
        full = table_cell_selector("P&L", "C14", header="Operating margin (%)", formula_sha256=pin)
        self.assertEqual(full["header"], "Operating margin (%)")
        self.assertEqual(full["formula_sha256"], pin)
        self.assertTrue(dp._is_structured_selection(full))

    def test_table_cell_selector_refusals(self):
        cases = {
            "reversed columns": (("P&L", "D10:B10"), {}, "/range"),
            "reversed rows": (("P&L", "C14:C10"), {}, "/range"),
            "row zero": (("P&L", "A0"), {}, "/range"),
            "four letters": (("P&L", "AAAA1"), {}, "/range"),
            "empty sheet": (("", "C14"), {}, "/sheet"),
            "control character": (("P\x01L", "C14"), {}, "/sheet"),
            "long sheet": (("x" * 256, "C14"), {}, "/sheet"),
            "empty header": (("P&L", "C14"), {"header": ""}, "/header"),
            "unprefixed formula pin": (("P&L", "C14"), {"formula_sha256": "0" * 64}, "/formula_sha256"),
        }
        for name, (args, kwargs, pointer) in cases.items():
            with self.subTest(name):
                with self.assertRaises(RefusalError) as caught:
                    table_cell_selector(*args, **kwargs)
                self.assertIn((pointer, "invalid_selector"), _codes(caught.exception))

    def test_table_cell_shape_refusals(self):
        good = {"kind": "table_cell", "sheet": "P&L", "range": "C14"}
        for name, bad in {
            "extra key": {**good, "note": "x"},
            "header null": {**good, "header": None},
            "formula null": {**good, "formula_sha256": None},
            "missing range": {"kind": "table_cell", "sheet": "P&L"},
        }.items():
            with self.subTest(name):
                self.assertFalse(dp._is_structured_selection(bad))

    def test_document_span_selector(self):
        quote = {"exact": "Operating cash flow covered interest 3.2x in FY2025.", "prefix": "Table 2 shows that ",
                 "suffix": " Management expects"}
        span = document_span_selector("slide", "slide-4-shape-2", index=4, quote=quote)
        self.assertEqual(span, {"kind": "document_span", "locator_kind": "slide", "block_id": "slide-4-shape-2",
                                "index": 4, "quote": quote})
        self.assertEqual(document_span_selector("page", "p-12"), {"kind": "document_span", "locator_kind": "page", "block_id": "p-12"})
        self.assertTrue(dp._is_structured_selection(span))

    def test_document_span_selector_refusals(self):
        ok_quote = {"exact": "x", "prefix": "", "suffix": ""}
        cases = {
            "bool index": ({"index": True}, "/index"),
            "index zero": ({"index": 0}, "/index"),
            "negative index": ({"index": -2}, "/index"),
            "empty exact": ({"quote": {"exact": "", "prefix": "", "suffix": ""}}, "/quote/exact"),
            "missing suffix": ({"quote": {"exact": "x", "prefix": ""}}, "/quote"),
            "extra quote key": ({"quote": {**ok_quote, "kind": "text_quote"}}, "/quote"),
        }
        for name, (kwargs, pointer) in cases.items():
            with self.subTest(name):
                with self.assertRaises(RefusalError) as caught:
                    document_span_selector("slide", "slide-4-shape-2", **kwargs)
                self.assertIn((pointer, "invalid_selector"), _codes(caught.exception))
        for name, args in {"unknown locator kind": ("chapter", "c-1"), "empty block id": ("page", "")}.items():
            with self.subTest(name):
                with self.assertRaises(RefusalError):
                    document_span_selector(*args)
        good = {"kind": "document_span", "locator_kind": "page", "block_id": "p-1"}
        self.assertFalse(dp._is_structured_selection({**good, "note": "x"}))
        self.assertFalse(dp._is_structured_selection({**good, "index": None}))


class V2StabilityAndV3ShapeTest(unittest.TestCase):
    def setUp(self):
        self.src = _snapshot("src-model", canonicalize({"sheets": {}}), "application/json", ns=dp.NAMESPACE_V2)
        self.cell = {"kind": "table_cell", "sheet": "P&L", "range": "C14:F14"}
        self.span = {"kind": "document_span", "locator_kind": "slide", "block_id": "slide-4-shape-2"}

    def test_v2_refuses_the_new_kinds_with_invalid_profile(self):
        for selection in (self.cell, self.span):
            with self.subTest(kind=selection["kind"]):
                body, _ = _dependent("card", self.src, selection, ns=dp.NAMESPACE_V2)
                found = {(i.pointer, i.code) for i in dp.check_bundle([self.src, body])}
                self.assertIn((f"{V2_POINTER}/depends_on/0/selection", "invalid_profile"), found)

    def test_v3_accepts_the_new_kinds(self):
        src = _snapshot("src-model", canonicalize({"sheets": {}}), "application/json")
        for selection in (self.cell, self.span, {"kind": "json_pointer", "pointer": "/sheets"}, "C14:F14"):
            with self.subTest(selection=selection):
                body, _ = _dependent("card", src, selection)
                self.assertEqual(dp.check_bundle([src, body]), [])

    def test_v3_invalid_selection_is_invalid_profile_at_selection(self):
        src = _snapshot("src-model", canonicalize({"sheets": {}}), "application/json")
        for selection in ({**self.cell, "range": "D10:B10"}, {**self.span, "index": 0}, {"kind": "table_cell"}):
            with self.subTest(selection=selection):
                body, _ = _dependent("card", src, selection)
                found = [(i.pointer, i.code) for i in dp.check_bundle([src, body])]
                self.assertEqual(found, [(f"{V3_POINTER}/depends_on/0/selection", "invalid_profile")])

    def test_namespaces(self):
        self.assertEqual(dp.SUPPORTED_NAMESPACES, (dp.NAMESPACE, dp.NAMESPACE_V2, dp.NAMESPACE_V3))
        self.assertEqual(dp.SELECTION_KINDS, ("json_pointer", "text_quote", "byte_range", "line_range"))
        self.assertEqual(dp.SELECTION_KINDS_V3, dp.SELECTION_KINDS + ("table_cell", "document_span"))
        body = _snapshot("src-model", canonicalize({}), "application/json")
        body["extensions"] = {"org.comuvia.dependencies/v4": {}}
        found = [(i.pointer, i.code) for i in dp.check_bundle([body])]
        self.assertEqual(found, [("/extensions/org.comuvia.dependencies~1v4", "unsupported_profile_version")])


class TableCellImpactTest(unittest.TestCase):
    def _model(self, **cells) -> bytes:
        base = {"C14": {"value": 12.5}, "D14": {"value": 13.0}, "F14": {"value": 14.25}, "C20": {"value": 1}}
        base.update(cells)
        return canonicalize({"sheets": {"P&L": {"cells": {k: v for k, v in base.items() if v is not ...}}}})

    def test_cells_form_unchanged_and_changed(self):
        old, new = self._model(), self._model(C20={"value": 2})
        statuses = _statuses(old, new, {
            "card-margin": table_cell_selector("P&L", "C14:F14", header="Operating margin (%)"),
            "card-c20": table_cell_selector("P&L", "C20"),
        })
        self.assertEqual(statuses, {"card-margin": "unchanged", "card-c20": "changed"})

    def test_absent_cell_differs_from_present_null(self):
        statuses = _statuses(self._model(), self._model(E14=None), {"card-margin": table_cell_selector("P&L", "C14:F14")})
        self.assertEqual(statuses["card-margin"], "changed")

    def test_formula_pin(self):
        pin = _sha("=SUM(C1:C13)")
        old = self._model(C14={"value": 12.5, "formula": "=SUM(C1:C13)"})
        same = self._model(C14={"value": 12.5, "formula": "=SUM(C1:C13)"}, C20={"value": 9})
        edited = self._model(C14={"value": 12.5, "formula": "=SUM(C1:C12)"})
        selection = table_cell_selector("P&L", "C14", formula_sha256=pin)
        self.assertEqual(_statuses(old, same, {"card": selection})["card"], "unchanged")
        self.assertEqual(_statuses(old, edited, {"card": selection})["card"], "changed")
        # A pin that already fails on the old payload rules out "unchanged": only C20 differs here.
        edited_c20 = self._model(C14={"value": 12.5, "formula": "=SUM(C1:C12)"}, C20={"value": 3})
        self.assertEqual(_statuses(edited, edited_c20, {"card": selection})["card"], "unscoped")

    def test_grid_form(self):
        old = canonicalize({"sheets": {"Grid": [["h1", "h2", "h3"], [1, 2, 3], [4, 5, 6]]}})
        new = canonicalize({"sheets": {"Grid": [["h1", "h2", "h3"], [1, 2, 3], [4, 5, 7]]}})
        statuses = _statuses(old, new, {
            "card-row2": table_cell_selector("Grid", "A2:C2"),
            "card-c3": table_cell_selector("Grid", "C3"),
        })
        self.assertEqual(statuses, {"card-row2": "unchanged", "card-c3": "changed"})

    def test_missing_sheet_and_bad_keys(self):
        with_sheet, without = self._model(), canonicalize({"sheets": {}})
        self.assertEqual(_statuses(with_sheet, without, {"card": table_cell_selector("P&L", "C14")})["card"], "changed")
        self.assertEqual(_statuses(without, with_sheet, {"card": table_cell_selector("P&L", "C14")})["card"], "unscoped")
        bad = canonicalize({"sheets": {"P&L": {"cells": {"C14": 1, "Total": 2}}}})
        self.assertEqual(_statuses(bad, bad.replace(b'"Total":2', b'"Total":3'), {"card": table_cell_selector("P&L", "C14")})["card"], "unscoped")

    def test_csv(self):
        old = (BOM + "region,revenue,cost\nnorth,100,80\nsouth,90,70\n").encode("utf-8")
        new = "region,revenue,cost\nnorth,100,80\nsouth,90,75\n".encode("utf-8")
        statuses = _statuses(old, new, {
            "card-north": table_cell_selector("csv", "B2:C2"),
            "card-south-cost": table_cell_selector("csv", "C3"),
            "card-named-sheet": table_cell_selector("Sheet1", "B2"),
        }, media_type="text/csv; charset=utf-8")
        self.assertEqual(statuses, {"card-north": "unchanged", "card-south-cost": "changed", "card-named-sheet": "unscoped"})

    def test_zip_bytes_are_unscoped(self):
        # Real container bytes are not UTF-8 (0xff, 0xfe), so even sheet "csv" cannot read them.
        old, new = b"PK\x03\x04\x14\x00\xff\xfe synthetic", b"PK\x03\x04\x14\x00\xff\xfe synthetic 2"
        statuses = _statuses(old, new, {"card-named": table_cell_selector("P&L", "C14"),
                                        "card-csv": table_cell_selector("csv", "A1")}, media_type="application/zip")
        self.assertEqual(statuses, {"card-named": "unscoped", "card-csv": "unscoped"})

    def test_huge_range_is_bounded_by_the_payload(self):
        started = time.monotonic()
        statuses = _statuses(self._model(), self._model(C20={"value": 5}),
                             {"card": table_cell_selector("P&L", "A1:ZZZ9999999")})
        self.assertEqual(statuses["card"], "changed")
        self.assertLess(time.monotonic() - started, 5.0)


class DocumentSpanImpactTest(unittest.TestCase):
    QUOTE = {"exact": "Operating cash flow covered interest 3.2x in FY2025.", "prefix": "Table 2 shows that ",
             "suffix": " Management expects"}

    def _deck(self, slide4: str, slide5: str) -> bytes:
        return canonicalize({"blocks": {
            "slide-4-shape-2": {"text": slide4},
            "slide-5-shape-1": {"text": slide5},
        }})

    def test_block_map(self):
        text = "Table 2 shows that " + self.QUOTE["exact"] + " Management expects more."
        old, new = self._deck(text, "Outlook: stable."), self._deck(text, "Outlook: improving.")
        statuses = _statuses(old, new, {
            "card-slide4": document_span_selector("slide", "slide-4-shape-2", index=4),
            "card-slide4-quote": document_span_selector("slide", "slide-4-shape-2", index=4, quote=self.QUOTE),
            "card-slide5": document_span_selector("slide", "slide-5-shape-1", index=5),
        })
        self.assertEqual(statuses, {"card-slide4": "unchanged", "card-slide4-quote": "unchanged", "card-slide5": "changed"})

    def test_block_map_quote_edit_and_missing_block(self):
        text = "Table 2 shows that " + self.QUOTE["exact"] + " Management expects more."
        old = self._deck(text, "x")
        edited = self._deck(text.replace("3.2x", "2.9x"), "x")
        statuses = _statuses(old, edited, {"card": document_span_selector("slide", "slide-4-shape-2", quote=self.QUOTE)})
        self.assertEqual(statuses["card"], "changed")
        gone = canonicalize({"blocks": {}})
        self.assertEqual(_statuses(old, gone, {"card": document_span_selector("slide", "slide-4-shape-2")})["card"], "changed")

    def test_plain_text(self):
        old = ("Table 2 shows that " + self.QUOTE["exact"] + " Management expects more. Appendix v1.").encode("utf-8")
        new = old.replace(b"Appendix v1", b"Appendix v2")
        statuses = _statuses(old, new, {
            "card-quote": document_span_selector("paragraph", "p-3", quote=self.QUOTE),
            "card-noquote": document_span_selector("paragraph", "p-3"),
        }, media_type="text/plain; charset=utf-8")
        self.assertEqual(statuses, {"card-quote": "unchanged", "card-noquote": "unscoped"})

    def test_binary_is_unscoped(self):
        statuses = _statuses(b"PK\x03\x04\xff\xfedeck-1", b"PK\x03\x04\xff\xfedeck-2",
                             {"card": document_span_selector("slide", "slide-4-shape-2", quote=self.QUOTE)},
                             media_type="application/zip")
        self.assertEqual(statuses["card"], "unscoped")


if __name__ == "__main__":
    unittest.main()
