"""Tests for ``comuvia.profiles.claim_support``: labelled facts, basis and evidence roles (SDK-018)."""

from __future__ import annotations

import copy
import unittest

from comuvia import (
    RefusalError,
    descriptor_content,
    locate_quote,
    new_record,
    not_applicable_marker,
    reasons,
    reference_to,
    revise,
    snapshot_content,
    verify_bundle,
)
from comuvia.profiles import claim_support as cs
from comuvia.profiles import dependencies as dp

WHO = {"data_origin": "synthetic", "recorded_by": "fixture:desk"}
T1, T2 = "2030-05-01T09:00:00Z", "2030-05-02T09:00:00Z"
NOT_KNOWN = {"unknown": "not_recorded"}
LEASE = "The term starts on 1 March 2030. The keys were handed over on 4 March 2030. The rent is $900.00 per month.\n"
LETTER = "The term started on 4 March 2030. I pay $900 a month. I have never received a notice.\n"
START = {"label": "term_start", "kind": "date", "value": "2030-03-01", "text": "1 March 2030"}
WRONG = {"label": "term_start", "kind": "date", "value": "2030-03-04", "text": "4 March 2030"}
KEYS = {"label": "keys_handed_over", "kind": "date", "value": "2030-03-04", "text": "4 March 2030"}


def page(name, text):
    return new_record(
        "resource_snapshot", name, resource_type="document_page", locator=f"urn:example:{name}", language="en",
        source_version=NOT_KNOWN, source_published_at=NOT_KNOWN, captured_at=T1, captured_assets=["text"], not_captured=[],
        content=snapshot_content(text.encode(), "text/plain"), recorded_at=T1, **WHO)


LETTER_PAGE, LEASE_PAGE = page("letter", LETTER), page("lease", LEASE)
TEXTS = {dp.key_of(LETTER_PAGE): LETTER.encode(), dp.key_of(LEASE_PAGE): LEASE.encode()}


def quote(name, source, exact, support=None):
    extra = {"extensions": {cs.NAMESPACE: support}} if support is not None else {}
    return new_record(
        "source_assertion", name, resource=reference_to(source), attributed_to={"name": "Writer", "basis": "document_text"},
        quote={"exact": exact, "verbatim": True, "language": "en", "translation": None},
        selector=locate_quote(exact, TEXTS[dp.key_of(source)], context_chars=0), assertion_kind="factual_claim",
        stated_probability=None, recorded_at=T1, **WHO, **extra)


def check(name, statement, evidence, verdict="supported", roles=None):
    extra = {}
    if roles is not None:
        extra["extensions"] = {cs.NAMESPACE: {"evidence_roles": [
            {"pin": reference_to(e), "role": r} for e, r in zip(evidence, roles, strict=True)]}}
    return new_record(
        "assessment", name, assertion=reference_to(statement), checker="person:reviewer",
        evidence=[reference_to(e) for e in evidence], rubric={"id": "statement-support", "version": "1"}, verdict=verdict,
        checker_confidence=NOT_KNOWN, assessed_at=T1, recorded_at=T1,
        coverage={"scope": "full", "items_checked": 1, "items_total": 1}, **WHO, **extra)


def rows(records, **kwargs):
    return [(i.record.split("/")[1], i.pointer, i.code, i.severity, i.label) for i in cs.check_claim_support(records, **kwargs)]


SAID = quote("said-start", LETTER_PAGE, "The term started on 4 March 2030.", {"basis": "document", "facts": [WRONG]})
SHOWN = quote("shown-start", LEASE_PAGE, "The term starts on 1 March 2030.", {"facts": [START]})
HANDED = quote("shown-keys", LEASE_PAGE, "The keys were handed over on 4 March 2030.", {"facts": [KEYS]})
PAGES = [LETTER_PAGE, LEASE_PAGE]


def pair(said, shown, verdict="supported", roles=None):
    """The findings for one statement fact against one evidence fact."""
    s = quote("said", LETTER_PAGE, LETTER[:-1], {"facts": [said]})
    e = quote("shown", LEASE_PAGE, LEASE[:-1], {"facts": [shown]} if shown else None)
    return [r[2:4] for r in rows([*PAGES, s, e, check("c", s, [e], verdict, roles)])]


class WrongDateTest(unittest.TestCase):
    def test_the_example_is_reported(self):
        records = [*PAGES, SAID, SHOWN, check("c", SAID, [SHOWN])]
        (found,) = cs.check_claim_support(records)
        self.assertEqual(
            (found.record, found.pointer, found.code, found.severity, found.label),
            ("assessment/c/r1", "/evidence/0", "fact_differs", "error", "term_start"))
        self.assertIn("2030-03-04", found.message)
        self.assertIn("2030-03-01", found.message)

    def test_the_same_date_under_another_label_does_not_hide_it(self):
        records = [*PAGES, SAID, SHOWN, HANDED, check("c", SAID, [SHOWN, HANDED])]
        self.assertEqual(rows(records), [("c", "/evidence/0", "fact_differs", "error", "term_start")])
        only_keys = [*PAGES, SAID, HANDED, check("c", SAID, [HANDED])]
        self.assertEqual(rows(only_keys), [("c", "/assertion", "fact_not_in_evidence", "warning", "term_start")])

    def test_the_bundle_fails_and_a_new_revision_of_the_check_clears_it(self):
        first = check("c", SAID, [SHOWN])
        records = [*PAGES, SAID, SHOWN, first]
        report = verify_bundle(records, contents=TEXTS)
        self.assertEqual([(i.pointer, i.code) for i in report.issues], [("assessment/c/r1:/evidence/0", "fact_differs")])
        self.assertIn("term_start", report.issues[0].message)
        self.assertTrue(verify_bundle(records, contents=TEXTS, check_profiles=False).ok)
        second = revise(first, verdict="contradicted", assessed_at=T2, recorded_at=T2, **WHO)
        self.assertTrue(verify_bundle([*records, second], contents=TEXTS).ok)
        self.assertEqual(rows([*records, second]), [("c", "/evidence/0", "fact_differs", "warning", "term_start")])


class CompareTest(unittest.TestCase):
    def test_dates(self):
        def dated(value):
            return {**START, "value": value, "text": "March 2030"}
        same, differs, unclear = [], [("fact_differs", "error")], [("fact_not_comparable", "warning")]
        for said, shown, expected in (
            ("2030-03-01", "2030-03-01", same), ("2030-03", "2030-03", same), ("2030", "2030", same),
            ("2030-03-01", "2030-03-02", differs), ("2030-04", "2030-03-01", differs), ("2030-03-01", "2031", differs),
            ("2030-03", "2030-03-01", unclear), ("2030", "2030-03", unclear), ("2030-03-01", "2030", unclear),
        ):
            with self.subTest(said=said, shown=shown):
                self.assertEqual(pair(dated(said), dated(shown)), expected)

    def test_amounts_and_numbers_are_decimals(self):
        def rent(value, unit="USD", kind="amount"):
            return {"label": "rent", "kind": kind, "value": value, "text": "month", **({"unit": unit} if unit else {})}
        self.assertEqual(pair(rent("900"), rent("900.00")), [])
        self.assertEqual(pair(rent("0.1"), rent("0.10")), [])
        self.assertEqual(pair(rent("900"), rent("900.01")), [("fact_differs", "error")])
        self.assertEqual(pair(rent("1" * 40), rent("1" * 39 + "2")), [("fact_differs", "error")])
        self.assertEqual(pair(rent("900"), rent("900", "EUR")), [("fact_not_comparable", "warning")])
        self.assertEqual(pair(rent("900"), rent("900", None, "number")), [("fact_not_comparable", "warning")])
        self.assertEqual(pair(rent("900", "USD", "number"), rent("900", "USD")), [("fact_not_comparable", "warning")])
        self.assertEqual(pair(rent("900", None, "number"), rent("900.0", None, "number")), [])

    def test_severity_follows_the_verdict_and_the_role(self):
        for verdict, roles, severity in (
            ("supported", None, "error"), ("supported", ["supports"], "error"),
            ("supported", ["contradicts"], "warning"), ("contradicted", None, "warning"),
            ("contradicted", ["contradicts"], "warning"), ("mixed", ["supports"], "warning"),
        ):
            with self.subTest(verdict=verdict, roles=roles):
                self.assertIn(("fact_differs", severity), pair(WRONG, {**START, "text": "1 March 2030"}, verdict, roles))

    def test_context_is_not_compared_and_never_silent(self):
        self.assertEqual(pair(WRONG, START, "insufficient_evidence", ["context"]), [("fact_not_in_evidence", "warning")])
        self.assertEqual(pair(WRONG, WRONG, "insufficient_evidence", ["context"]), [("fact_not_in_evidence", "warning")])

    def test_an_unlabelled_quote_is_reported(self):
        self.assertEqual(pair(WRONG, None), [("fact_not_in_evidence", "warning")])

    def test_every_evidence_item_counts(self):
        same = quote("same", LEASE_PAGE, "on 4 March 2030", {"facts": [WRONG]})
        records = [*PAGES, SAID, SHOWN, HANDED, same]
        for evidence, roles, expected in (
            ([same, SHOWN], None, [("/evidence/1", "fact_differs")]), ([SHOWN, same], None, [("/evidence/0", "fact_differs")]),
            ([HANDED, same], None, []), ([SAID, HANDED], None, [("/assertion", "fact_not_in_evidence")]),
            ([SAID], None, [("/assertion", "fact_not_in_evidence")]),
        ):
            with self.subTest(evidence=[e["id"] for e in evidence]):
                self.assertEqual([r[1:3] for r in rows([*records, check("c", SAID, evidence, "supported", roles)])], expected)

    def test_each_item_is_judged_by_its_own_role(self):
        same = quote("same", LEASE_PAGE, "on 4 March 2030", {"facts": [WRONG]})
        records = [*PAGES, SAID, SHOWN, HANDED, same]
        for evidence, roles, expected in (
            ([HANDED, SHOWN], ["context", "supports"], [("/evidence/1", "fact_differs", "error")]),
            ([SHOWN, same], ["context", "supports"], []),
            ([SHOWN, same], ["supports", "context"], [("/evidence/0", "fact_differs", "error")]),
            ([SHOWN, LEASE_PAGE], ["contradicts", "none_found"], [("/evidence/0", "fact_differs", "warning")]),
        ):
            with self.subTest(roles=roles):
                found = rows([*records, check("c", SAID, evidence, "mixed" if "contradicts" in roles else "supported", roles)])
                self.assertEqual([r[1:4] for r in found if r[2] != "evidence_role_conflict"], expected)

    def test_a_check_that_claims_to_have_found_something_reports_its_facts(self):
        for verdict, expected in (
            ("supported", ["fact_not_in_evidence"]), ("contradicted", ["fact_not_in_evidence"]), ("mixed", ["fact_not_in_evidence"]),
            ("insufficient_evidence", []), ("not_checkable", []),
        ):
            with self.subTest(verdict=verdict):
                self.assertEqual([r[2] for r in rows([*PAGES, SAID, check("c", SAID, [SAID], verdict)])], expected)

    def test_the_statement_itself_in_any_revision(self):
        later = revise(SAID, recorded_at=T2, extensions={cs.NAMESPACE: {"basis": "testimony", "facts": [WRONG]}}, **WHO)
        records = [*PAGES, SAID, later, SHOWN]
        self.assertEqual([r[1:3] for r in rows([*records, check("c", later, [SAID])])], [("/assertion", "fact_not_in_evidence")])
        found = rows([*records, check("c", later, [SAID, SHOWN], "insufficient_evidence", ["supports", "context"])])
        self.assertIn(("c", f"{cs._POINTER}/evidence_roles/0/role", "invalid_claim_support", "error", ""), found)
        self.assertEqual(rows([*records, check("c", later, [SAID], "insufficient_evidence", ["none_found"])]), [])


class RoleTest(unittest.TestCase):
    def conflicts(self, verdict, roles, evidence=(SHOWN, HANDED)):
        records = [*PAGES, SAID, SHOWN, HANDED, check("c", SAID, evidence, verdict, roles)]
        return [r[1].rpartition("evidence_roles")[2] for r in rows(records) if r[2] == "evidence_role_conflict"]

    def test_roles_that_do_not_fit_the_verdict(self):
        self.assertEqual(self.conflicts("supported", ["supports", "contradicts"]), ["/1/role"])
        self.assertEqual(self.conflicts("supported", ["context", "context"]), [""])
        self.assertEqual(self.conflicts("contradicted", ["context", "supports"]), [""])
        self.assertEqual(self.conflicts("insufficient_evidence", ["none_found", "supports"], (SAID, SHOWN)), ["/0/role"])
        self.assertEqual(self.conflicts("contradicted", ["none_found", "contradicts"], (SAID, SHOWN)), ["/0/role"])
        self.assertEqual(self.conflicts("not_checkable", ["none_found", "context"], (SAID, SHOWN)), [])
        self.assertEqual(self.conflicts("mixed", ["supports", "none_found"], (SHOWN, LEASE_PAGE)), [])  # a page searched as well
        for verdict, roles in (
            ("supported", ["supports", "context"]), ("contradicted", ["contradicts", "supports"]),
            ("mixed", ["supports", "contradicts"]), ("not_checkable", ["context", "context"]),
        ):
            with self.subTest(verdict=verdict):
                self.assertEqual(self.conflicts(verdict, roles), [])

    def test_nothing_found(self):
        alone = check("c", SAID, [SAID], "insufficient_evidence", ["none_found"])
        searched = check("c", SAID, [SAID, LEASE_PAGE], "insufficient_evidence", ["none_found", "none_found"])
        for record in (alone, searched):
            self.assertEqual(rows([*PAGES, SAID, record]), [])

    def test_where_none_found_is_allowed(self):
        for evidence, roles, bad in (
            ([SAID], ["supports"], 0), ([SAID, SHOWN], ["none_found", "none_found"], 1), ([SAID], ["context"], 0)):
            with self.subTest(roles=roles):
                found = rows([*PAGES, SAID, SHOWN, check("c", SAID, evidence, "insufficient_evidence", roles)])
                self.assertIn(("c", f"{cs._POINTER}/evidence_roles/{bad}/role", "invalid_claim_support", "error", ""), found)
        first = check("first", SAID, [SHOWN], "contradicted")
        found = rows([*PAGES, SAID, SHOWN, first, check("c", SAID, [first], "not_checkable", ["none_found"])])
        self.assertIn("invalid_claim_support", {r[2] for r in found})
        na = not_applicable_marker()
        table = new_record(
            "artifact_descriptor", "table", content=descriptor_content(b'{"start": "2030-03-01"}', "application/json"),
            content_schema="example/1", origin={"name": "Example", "locator": na}, published_at=na, retrieved_at=T1, units=na,
            rights_reference=na, access="private", locator=na, recorded_at=T1, **WHO)
        searched = check("c", SAID, [table, LEASE_PAGE], "insufficient_evidence", ["none_found", "none_found"])
        self.assertEqual(rows([*PAGES, SAID, table, searched]), [])  # a whole file or a whole page that was searched


class ShapeTest(unittest.TestCase):
    def problems(self, support, record=SHOWN):
        body = copy.deepcopy(record)
        body["extensions"] = {cs.NAMESPACE: support}
        return [(r[1].removeprefix(cs._POINTER), r[2]) for r in rows([*PAGES, body])]

    def test_assertion_members(self):
        bad = "invalid_claim_support"
        for support, pointer in (
            ({}, ""), ([], ""), ({"note": "x"}, "/note"), ({"basis": "rumour"}, "/basis"), ({"basis": None}, "/basis"),
            ({"true_as_of": "2030-03"}, "/true_as_of"), ({"valid_until": "2030-02-30"}, "/valid_until"),
            ({"true_as_of": "2030-03-02", "valid_until": "2030-03-01"}, "/valid_until"),
            ({"facts": []}, "/facts"), ({"facts": {}}, "/facts"), ({"facts": [START] * 65}, "/facts"),
            ({"facts": ["x"]}, "/facts/0"), ({"facts": [START, {**START}]}, "/facts/1/label"),
            ({"evidence_roles": []}, "/evidence_roles"),
        ):
            with self.subTest(support=support):
                self.assertEqual(self.problems(support), [(pointer, bad)])
        for basis in cs.BASES:
            self.assertEqual(self.problems({"basis": basis}), [])
        self.assertEqual(self.problems({"true_as_of": "2030-03-01", "valid_until": "2030-03-01"}), [])

    def test_fact_members(self):
        amount = {"label": "day", "kind": "amount", "value": "1", "unit": "USD", "text": "1 March"}
        self.assertEqual(self.problems({"facts": [amount]}), [])
        for base, change, member in (
            (START, {"label": "Term start"}, "label"), (START, {"label": ""}, "label"), (START, {"kind": "time"}, "kind"),
            (START, {"value": "1 March 2030"}, "value"), (START, {"value": "2030-13"}, "value"), (START, {"value": "0000"}, "value"),
            (START, {"unit": "day"}, "unit"), (START, {"text": ""}, "text"), (START, {"note": "x"}, "note"),
            (amount, {"value": 1}, "value"), (amount, {"value": 1.5}, "value"), (amount, {"value": "1,000"}, "value"),
            (amount, {"value": "01"}, "value"), (amount, {"value": "1e3"}, "value"), (amount, {"value": "NaN"}, "value"),
            (amount, {"value": "١"}, "value"), (amount, {"value": "1١"}, "value"), (amount, {"value": "1\n"}, "value"), (amount, {"unit": ""}, "unit"),
            (amount, {"unit": " USD"}, "unit"), (amount, {"unit": None}, "unit"), (amount, {"unit": "U" * 65}, "unit"),
            (START, {"label": "a" * 65}, "label"), (amount, {"value": "1" * 41}, "value"), (amount, {"value": "1." + "1" * 41}, "value"),
        ):
            with self.subTest(change=change):
                found = self.problems({"facts": [{**base, **change}]})
                self.assertIn((f"/facts/0/{member}", "invalid_claim_support"), found)
        for member in ("label", "kind", "value", "unit", "text"):
            self.assertIn((f"/facts/0/{member}", "invalid_claim_support"),
                          self.problems({"facts": [{k: v for k, v in amount.items() if k != member}]}))
        for change in ({"unit": "U" * 64}, {"label": "a" * 64}, {"value": "1" * 40 + "." + "1" * 40}):  # the largest that fit
            self.assertEqual(self.problems({"facts": [{**amount, **change}]}), [], change)

    def test_the_words_must_be_in_the_quote(self):
        mismatch = [("/facts/0/text", "fact_text_mismatch")]
        for text in ("2 March 2030", "March 203", "arch 2030", "1 march 2030"):
            self.assertEqual(self.problems({"facts": [{**START, "text": text}]}), mismatch, text)
        rent = quote("shown", LEASE_PAGE, "The rent is $900.00 per month.")
        for text, expected in (("$900.00", []), ("$900", mismatch), ("$90", mismatch), ("00", mismatch)):
            fact = {"label": "rent", "kind": "amount", "value": "900", "unit": "USD", "text": text}
            self.assertEqual(self.problems({"facts": [fact]}, rent), expected, text)

    def test_other_record_types_and_versions(self):
        self.assertEqual(self.problems({"basis": "document"}, page("notice", "A notice.\n")), [("", "invalid_claim_support")])
        body = copy.deepcopy(SHOWN)
        body["extensions"] = {"org.comuvia.claim-support/v2": {}}
        self.assertEqual(rows([*PAGES, body])[0][2:4], ("unsupported_profile_version", "error"))
        self.assertFalse(verify_bundle([*PAGES, body], contents=TEXTS).ok)

    def test_evidence_roles_follow_the_evidence(self):
        good = check("c", SAID, [SHOWN, HANDED], "mixed", ["supports", "context"])
        roles = good["extensions"][cs.NAMESPACE]["evidence_roles"]
        self.assertEqual([r for r in rows([*PAGES, SAID, SHOWN, HANDED, good]) if r[2] == "invalid_claim_support"], [])
        for changed, pointer in (
            (roles[::-1], "/0/pin"), (roles[:1], ""), ("supports", ""), ([roles[0], {"role": "context"}], "/1"),
            ([roles[0], {**roles[1], "role": "neutral"}], "/1/role"), ([roles[0], {**roles[1], "pin": None}], "/1/pin"),
            ([{"role": "supports", "pin": {**roles[0]["pin"], "revision": True}}, roles[1]], "/0/pin"),
        ):
            with self.subTest(pointer=pointer, changed=changed):
                body = copy.deepcopy(good)
                body["extensions"][cs.NAMESPACE]["evidence_roles"] = changed
                found = [r[1] for r in rows([*PAGES, SAID, SHOWN, HANDED, body]) if r[2] == "invalid_claim_support"]
                self.assertIn(f"{cs._POINTER}/evidence_roles{pointer}", found)


class MessageTest(unittest.TestCase):
    def message(self, record, support):
        body = {**record, "extensions": {cs.NAMESPACE: support}}
        return next(i.message for i in cs.check_claim_support([*PAGES, SAID, SHOWN, body]) if i.code == "invalid_claim_support")

    def test_messages_fit_the_place(self):
        said, checked = quote("a", LETTER_PAGE, LETTER[:-1]), check("c", SAID, [SHOWN])
        elsewhere = "not a member that belongs here"
        for record, support, expected in (
            (checked, {"facts": [START]}, elsewhere), (said, {"evidence_roles": []}, elsewhere), (said, {"a/b~c": 1}, elsewhere),
            (said, {"facts": [{**START, "basis": "law"}]}, elsewhere), (said, {"facts": [7]}, "a label, a kind, a value and a text"),
            (said, {"facts": []}, "a list of 1 to 64 facts"), (said, {"basis": "rumour"}, cs._RULES["basis"]),
            (said, {"facts": [{**START, "kind": "day"}]}, "one of date, amount, number"),
            (checked, {"evidence_roles": ["supports"]}, "exactly a pin and a role"),
            (checked, {"evidence_roles": [{"pin": reference_to(SHOWN), "role": "proves"}]}, cs._ROLE_RULES[3]),
            (checked, {"evidence_roles": [{"pin": reference_to(SHOWN), "role": "none_found"}]}, cs._ROLE_RULES[3]),
            (check("c", SAID, [SAID]), {"evidence_roles": [{"pin": reference_to(SAID), "role": "supports"}]},
             "none_found: the statement itself can have no other role"),
            (check("c", SAID, [LEASE_PAGE]), {"evidence_roles": [{"pin": reference_to(LEASE_PAGE), "role": "proves"}]},
             "one of supports, contradicts, context, none_found"),
            (said, {"facts": [{**START, "unit": "day"}]}, cs._RULES["unit"]),
        ):
            with self.subTest(support=support):
                self.assertEqual(self.message(record, support), expected)
        self.assertIn("1 to 64 characters", cs._RULES["unit"])
        self.assertIn("up to 64 characters", cs._RULES["label"])
        self.assertIn("up to 40 digits", cs._RULES["value"])
        for record, support in ((said, {}), (LEASE_PAGE, {"basis": "law"})):
            self.assertIn("only a source_assertion or an assessment", self.message({**record, "id": "other"}, support))


class HistoryTest(unittest.TestCase):
    def test_a_corrected_mistake_is_history(self):
        typo = quote("shown-start", LEASE_PAGE, "The term starts on 1 March 2030.", {"facts": [{**START, "text": "2 March 2030"}]})
        first = check("c", SAID, [typo], "contradicted", ["contradicts"])
        first["extensions"][cs.NAMESPACE]["evidence_roles"][0]["role"] = "against"
        records = [*PAGES, SAID, typo, first]
        self.assertEqual({r[2] for r in rows(records)}, {"fact_text_mismatch", "invalid_claim_support", "fact_not_in_evidence"})
        fixed = revise(typo, recorded_at=T2, extensions=SHOWN["extensions"], **WHO)
        records.append(fixed)
        self.assertIn("fact_text_mismatch", {r[2] for r in rows(records)})  # the check still rests on the first revision
        pin = reference_to(fixed)
        second = revise(first, recorded_at=T2, evidence=[pin], extensions={
            cs.NAMESPACE: {"evidence_roles": [{"pin": pin, "role": "contradicts"}]}}, **WHO)
        self.assertEqual([r[2:4] for r in rows([*records, second])], [("fact_differs", "warning")])
        self.assertTrue(verify_bundle([*records, second], contents=TEXTS).ok)

    def test_what_a_current_check_rests_on_counts_through_other_checks(self):
        typo = quote("shown-start", LEASE_PAGE, "The term starts on 1 March 2030.", {"facts": [{**START, "text": "2 March 2030"}]})
        fixed = revise(typo, recorded_at=T2, extensions=SHOWN["extensions"], **WHO)
        inner = check("inner", SAID, [typo], "contradicted")
        redone = revise(inner, recorded_at=T2, evidence=[reference_to(fixed)], **WHO)
        records = [*PAGES, SAID, typo, fixed, inner, redone]
        self.assertNotIn("fact_text_mismatch", {r[2] for r in rows(records)})  # history
        outer = check("outer", SAID, [inner], "contradicted")  # a current check still rests on the first check
        self.assertIn(("shown-start", f"{cs._POINTER}/facts/0/text", "fact_text_mismatch", "error", "term_start"), rows([*records, outer]))

    def test_a_revision_given_as_a_whole_float(self):
        typo = quote("shown-start", LEASE_PAGE, "The term starts on 1 March 2030.", {"facts": [{**START, "text": "2 March 2030"}]})
        found = cs.check_claim_support([*PAGES, {**typo, "revision": 1.0}])
        self.assertEqual([(i.record, i.code) for i in found], [("source_assertion/shown-start/r1", "fact_text_mismatch")])


class ScopeTest(unittest.TestCase):
    def test_records_without_the_profile_are_untouched(self):
        s = quote("said", LETTER_PAGE, "I pay $900 a month.")
        e = quote("shown", LEASE_PAGE, "The rent is $900.00 per month.")
        records = [*PAGES, s, e, check("c", s, [e])]
        self.assertFalse(cs.carries_profile(records))
        self.assertTrue(cs.carries_profile([*records, SAID]))
        self.assertEqual(cs.check_claim_support(records), [])
        self.assertTrue(verify_bundle(records, contents=TEXTS).ok)

    def test_unresolved_pins_are_named_and_not_reported_twice(self):
        record = check("c", SAID, [SHOWN])
        missing = [*PAGES, SAID, record]
        self.assertEqual(rows(missing), [
            ("c", "/assertion", "fact_not_in_evidence", "warning", "term_start"),
            ("c", "/evidence/0", "unresolved_reference", "error", "")])
        self.assertEqual([(i.pointer, i.code) for i in verify_bundle(missing, contents=TEXTS).issues],
                         [("assessment/c/r1:/evidence/0", "unresolved_reference")])
        other = copy.deepcopy(SAID)
        other["attributed_to"]["name"] = "Someone else"
        self.assertIn(("c", "/assertion", "reference_digest_mismatch", "error", ""), rows([*PAGES, other, SHOWN, record]))

    def test_expiry_needs_the_callers_date(self):
        until = quote("said", LETTER_PAGE, "I pay $900 a month.", {"true_as_of": "2030-03-01", "valid_until": "2030-06-30"})
        records = [*PAGES, until]
        self.assertEqual(rows(records), [])
        self.assertEqual(rows(records, as_of="2030-06-30"), [])
        expired = [("said", f"{cs._POINTER}/valid_until", "statement_expired", "warning", "")]
        self.assertEqual(rows(records, as_of="2030-07-01"), expired)
        renewed = revise(until, recorded_at=T2, extensions={cs.NAMESPACE: {"valid_until": "2031-06-30"}}, **WHO)
        self.assertEqual(rows([*records, renewed], as_of="2030-07-01"), [])
        for bad in ("2030-07", "1 July 2030", 20300701):
            with self.assertRaises(RefusalError) as caught:
                cs.check_claim_support(records, as_of=bad)
            self.assertEqual(caught.exception.codes, {"invalid_date"})

    def test_invalid_records_are_refused(self):
        with self.assertRaises(RefusalError):
            cs.check_claim_support([{**SAID, "quote": None}])
        with self.assertRaises(RefusalError) as caught:
            cs.check_claim_support([SAID, {**SAID, "recorded_at": T2}])
        self.assertEqual(caught.exception.codes, {"revision_conflict"})

    def test_findings_do_not_depend_on_the_order(self):
        records = [*PAGES, SAID, SHOWN, HANDED, check("c", SAID, [HANDED, SHOWN], "supported", ["contradicts", "context"])]
        self.assertEqual(cs.check_claim_support(records), cs.check_claim_support(reversed(records)))
        self.assertEqual({i.code for i in cs.check_claim_support(records)} - reasons.CLAIM_SUPPORT_CODES, set())


if __name__ == "__main__":
    unittest.main()
