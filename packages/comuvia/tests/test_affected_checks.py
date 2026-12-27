"""Tests for ``comuvia.affected_checks``: from a correction to the checks it touches (SDK-017)."""

from __future__ import annotations

import copy
import json
import time
import unittest

from comuvia import (
    RefusalError,
    affected_checks,
    descriptor_content,
    locate_quote,
    new_record,
    not_applicable_marker,
    reasons,
    record_digest,
    reference_to,
    revise,
    runtime_identity,
    snapshot_content,
    stale_pins,
    unretained_content,
    verify_bundle,
)
from comuvia import checks as ck
from comuvia.profiles import dependencies as dp

WHO = {"data_origin": "synthetic", "recorded_by": "fixture:desk"}
T1, T2, T3 = "2030-01-01T09:00:00Z", "2030-01-02T09:00:00Z", "2030-01-03T09:00:00Z"
NOT_KNOWN = {"unknown": "not_recorded"}
LEASE = "Rent is $900 per month. The term starts on 1 March 2030. The deposit is $500.\n"
LETTER = "I paid $900 a month. My lease started on 1 March 2030. I left a deposit of $500.\n"


def profile(origin="observed", edges=(), coverage="complete"):
    na = not_applicable_marker()
    return {dp.NAMESPACE_V3: {
        "value_origin": origin, "coverage": coverage, "depends_on": list(edges),
        "meaning": {"measure": "page text", "unit": na, "period": na, "geography": na},
    }}


def edge(pin, selection="source_snapshot"):
    return {"role": "data_input", "pin": pin, "selection": selection}


class World:
    """Records and bytes of one small review, built step by step."""

    def __init__(self):
        self.records: list[dict] = []
        self.contents: dict[tuple, bytes] = {}

    def add(self, body, data=None):
        self.records.append(body)
        if data is not None:
            self.contents[dp.key_of(body)] = data
        return body

    def page(self, name, text, *, extensions=None, retained=True):
        data = text.encode("utf-8") if isinstance(text, str) else text
        content = snapshot_content(data, "text/plain") if retained else unretained_content(
            "text/plain", byte_length=NOT_KNOWN, digest=NOT_KNOWN)
        extra = {"extensions": extensions} if extensions else {}
        return self.add(new_record(
            "resource_snapshot", name, resource_type="document_page", locator=f"urn:example:{name}", language="en",
            source_version=NOT_KNOWN, source_published_at=NOT_KNOWN, captured_at=T1, captured_assets=["text"],
            not_captured=[], content=content, recorded_at=T1, **WHO, **extra), data if retained else None)

    def quote(self, name, page, exact, *, context=0, selector=None, verbatim=True):
        text = self.contents.get(dp.key_of(page), b"").decode("utf-8", "replace")
        return self.add(new_record(
            "source_assertion", name, resource=reference_to(page), attributed_to={"name": "Writer", "basis": "document_text"},
            quote={"exact": exact, "verbatim": verbatim, "language": "en", "translation": None},
            selector=selector or locate_quote(exact, text, context_chars=context),
            assertion_kind="factual_claim", stated_probability=None, recorded_at=T1, **WHO))

    def check(self, name, statement, evidence, verdict="supported"):
        return self.add(new_record(
            "assessment", name, assertion=reference_to(statement), checker="person:reviewer",
            evidence=[reference_to(e) for e in evidence], rubric={"id": "statement-support", "version": "1"},
            verdict=verdict, checker_confidence={"unknown": "not_stated"}, assessed_at=T1, recorded_at=T1,
            coverage={"scope": "full", "items_checked": len(evidence), "items_total": len(evidence)}, **WHO))

    def revise(self, body, data=None, at=T2, **changes):
        if data is not None:
            data = data.encode("utf-8") if isinstance(data, str) else data
            changes["content"] = snapshot_content(data, "text/plain")
        return self.add(revise(body, recorded_at=at, **WHO, **changes), data)

    def report(self, changed, **kwargs):
        return affected_checks(self.records, changed, contents=kwargs.pop("contents", self.contents), **kwargs)


def lease_world(context=0):
    w = World()
    w.lease, w.letter = w.page("lease", LEASE), w.page("letter", LETTER)
    for name, said, shown in (
        ("deposit", "I left a deposit of $500.", "The deposit is $500."),
        ("rent", "I paid $900 a month.", "Rent is $900 per month."),
        ("start", "My lease started on 1 March 2030.", "The term starts on 1 March 2030."),
    ):
        statement = w.quote(f"said-{name}", w.letter, said, context=context)
        w.check(f"check-{name}", statement, [w.quote(f"shown-{name}", w.lease, shown, context=context)])
    return w


def results(report):
    return {c["record"]["id"]: c.get("result", c["status"]) for c in report["checks"]}


class LeaseExampleTest(unittest.TestCase):
    def test_one_changed_fact_names_one_check(self):
        w = lease_world()
        report = w.report(w.revise(w.lease, LEASE.replace("$900", "$950")))
        self.assertEqual(results(report), {"check-deposit": "unchanged", "check-rent": "changed", "check-start": "unchanged"})
        self.assertEqual(report["summary"], {
            "changed": 1, "ambiguous": 0, "unscoped": 0, "context_changed": 0, "unchanged": 2, "unaffected": 0, "unknown": 0})
        rent = report["checks"][1]
        self.assertEqual(rent["links"], [{
            "pointer": "/evidence/0", "side": "evidence", "result": "changed",
            "record": {"record_type": "source_assertion", "id": "shown-rent", "revision": 1}}])
        self.assertEqual(rent["digest"], record_digest(next(r for r in w.records if r["id"] == "check-rent")))
        self.assertEqual(rent["verdict"], "supported")
        self.assertEqual(report["superseded"], [{"record_type": "resource_snapshot", "id": "lease", "revision": 1}])

    def test_the_two_older_tools_do_not_answer_the_question(self):
        w = lease_world()
        changed = w.revise(w.lease, LEASE.replace("$900", "$950"))
        self.assertEqual({s.id for s in stale_pins(w.records)}, {"shown-deposit", "shown-rent", "shown-start"})
        self.assertNotIn("assessment", {r["record"]["record_type"] for r in dp.impact(w.records, changed)["records"]})
        # A check still cannot carry the dependencies profile; it does not need to.
        check = copy.deepcopy(next(r for r in w.records if r["id"] == "check-rent"))
        check["extensions"] = profile("none")
        self.assertEqual({i.code for i in dp.check_bundle([check])} & {reasons.INVALID_PROFILE}, {reasons.INVALID_PROFILE})

    def test_editing_the_letter_reaches_the_statement_side(self):
        w = lease_world()
        report = w.report(w.revise(w.letter, LETTER.replace("1 March 2030", "4 March 2030")))
        self.assertEqual(results(report), {"check-deposit": "unchanged", "check-rent": "unchanged", "check-start": "changed"})
        self.assertEqual(report["checks"][2]["links"][0]["side"], "statement")

    def test_neighbours_of_an_edit_are_context_changed_never_changed(self):
        w = lease_world(context=32)
        report = w.report(w.revise(w.lease, LEASE.replace("1 March 2030", "1 April 2030")))
        self.assertEqual(results(report),
                         {"check-deposit": "context_changed", "check-rent": "context_changed", "check-start": "changed"})

    def test_removed_page(self):
        w = lease_world()
        report = w.report(w.revise(w.lease, ""))
        self.assertEqual(set(results(report).values()), {"changed"})

    def test_repeated_words_are_ambiguous(self):
        w = lease_world()
        report = w.report(w.revise(w.lease, LEASE + "Summary: The deposit is $500.\n"))
        self.assertEqual(results(report)["check-deposit"], "ambiguous")

    def test_two_quotes_on_one_page_are_judged_separately(self):
        w = World()
        lease, letter = w.page("lease", LEASE), w.page("letter", LETTER)
        statement = w.quote("said", letter, LETTER.strip())
        w.check("check", statement, [w.quote("a", lease, "Rent is $900 per month."), w.quote("b", lease, "The deposit is $500.")])
        (entry,) = w.report(w.revise(lease, LEASE.replace("$500", "$550")))["checks"]
        self.assertEqual([(k["record"]["id"], k["result"]) for k in entry["links"]], [("a", "unchanged"), ("b", "changed")])
        self.assertEqual(entry["result"], "changed")


class PartOfAWordTest(unittest.TestCase):
    """Words cut out of a longer word or number are not there any more."""

    def result(self, exact, old, new, context=0):
        w = World()
        source = w.page("source", old)
        w.check("check", w.quote("said", w.page("letter", LETTER), "I paid $900 a month."), [w.quote("shown", source, exact, context=context)])
        return results(w.report(w.revise(source, new)))["check"]

    def test_a_longer_number_or_word_is_a_change(self):
        for exact, old, new in (
            ("Rent: $900", "Rent: $900\n", "Rent: $9000\n"), ("Rent: $900", "Rent: $900\n", "Rent: $900,000\n"),
            ("Rent: $900", "Rent: $900\n", "Rent: $900.50\n"), ("Rent: $900", "Rent: $900\n", "Rent: $900k\n"),
            ("Rent: $900.", "Rent: $900.\n", "Rent: $900.50\n"), ("900", "Rent 900\n", "Rent 1,900\n"),
            ("1 March 2030", "From 1 March 2030.\n", "From 21 March 2030.\n"), ("given", "Notice was given.\n", "Notice was forgiven.\n"),
            ("cafe", "The cafe is open.\n", "The cafe\u0301 is open.\n"), ("90", "Seat 90 is free.\n", "Seat 490 is free.\n"),
        ):
            with self.subTest(new=new):
                self.assertEqual(self.result(exact, old, new), "changed")
        self.assertEqual(self.result("The rent is $900", "The rent is $900", "The rent is $900.50 per month", context=32), "changed")

    def test_other_neighbours_are_not(self):
        for exact, old, new in (
            ("$900", "Rent $900\n", "Rent ($900), monthly\n"), ("$900", "Rent $900\n", "Rent $900. Deposit $500\n"),
            ("$900", "Rent $900\n", "Rent $900, 12 months\n"), ("2030", "In 2030\n", "In 2030\u5e74 3\n"), ("900", "900", "900\n"),
        ):
            with self.subTest(new=new):
                self.assertEqual(self.result(exact, old, new + "More.\n"), "unchanged")

    def test_the_cut_is_judged_only_where_no_context_is_stored(self):
        old = "The tenant's forgiven debt is $900 now.\n"
        self.assertEqual(self.result("debt is $900", old, "Note. " + old, context=3), "unchanged")  # the prefix starts inside "forgiven"
        self.assertEqual(self.result("debt is $900", old, old.replace("$900", "$9000"), context=3), "changed")

    def test_a_cut_match_does_not_make_the_quote_ambiguous(self):
        self.assertEqual(self.result("$900", "Rent $900\n", "Rent $900, formerly $9000\n"), "unchanged")
        self.assertEqual(self.result("$900", "Rent $900\n", "Rent was $9000, now $900\n"), "unchanged")  # the search goes on
        self.assertEqual(self.result("aa aa", "aa aa b\n", "aa aa aa\n"), "ambiguous")

    def test_accents_written_after_their_letter(self):
        old, new = "Le loyer est paye\u0301.\n", "Les loyers sont paye\u0301s.\n"
        self.assertEqual(self.result("paye\u0301", old, new), "changed")
        self.assertEqual(self.result("pay\u00e9", old.replace("e\u0301", "\u00e9"), new.replace("e\u0301", "\u00e9")), "changed")
        self.assertEqual(self.result("sume\u0301", "le re\u0301 sume\u0301\n", "le re\u0301sume\u0301\n"), "changed")
        self.assertEqual(self.result("paye\u0301", old, "Oui. " + old), "unchanged")
        self.assertEqual(self.result("\u0301a", "x \u0301a\n", "\u0301a b\n"), "unchanged")  # an accent with no letter before it

    def test_an_end_that_is_as_it_was_is_not_judged_again(self):
        # The rule reads these quotes as cut out of a number, but that is how they were taken.
        for exact, page in (
            ("900", "Old. rent,900,12 end\n"), ("12", "Old. rent,900,12\n"), ("Clauses 1", "Old. Clauses 1,2,3 apply\n"),
            ("900", "Old. Rent 900USD.\n"), ("It starts on 1 March 2030.", "Old. It starts on 1 March 2030.5 Next\n"),
            ("paye\u0301", "Old. Ils sont paye\u0301s.\n"),
        ):
            with self.subTest(page=page):
                self.assertEqual(self.result(exact, page, page.replace("Old", "New"), context=32), "context_changed")
                self.assertEqual(self.result(exact, page, page.replace("Old", "New")), "changed")  # nothing stored says how it was
        # What follows the quote is another number now, although its first character is the same.
        self.assertEqual(self.result("Rent is $900", "Rent is $900. Paid.\n", "Rent is $900.50. Paid.\n", context=32), "changed")
        self.assertEqual(self.result("Rent is $900", "Rent is $900.\n", "Rent is $900.5\n", context=32), "changed")
        self.assertEqual(self.result("is $900", "It is $900, he said.\n", "It is $900,000 he said.\n", context=32), "changed")
        self.assertEqual(self.result("given", "It was given.\n", "It was forgiven.\n", context=32), "changed")
        self.assertEqual(self.result("900", "A 900 b\n", "A 1,900 b\n", context=1), "changed")
        self.assertEqual(self.result("900", "A9 900 b\n", "A 9,900 b\n", context=2), "changed")
        self.assertEqual(self.result("50", "See p.50 here\n", "See 9.50 here\n", context=6), "changed")  # the figure before the point is new
        self.assertEqual(self.result("50", "Old. See p.50 here\n", "New. See p.50 here\n", context=32), "context_changed")

    def test_a_full_stop_and_a_figure(self):
        self.assertEqual(self.result("See the note.", "See the note.5 More\n", "Now. See the note.5 More\n"), "unchanged")
        self.assertEqual(self.result("See the note", "See the note.5 More\n", "Now. See the note.5 More\n"), "unchanged")
        self.assertEqual(self.result("5 More", "See the note.5 More\n", "Now. See the note.5 More\n"), "unchanged")
        self.assertEqual(self.result("50", "Rent 900.50\n", "Now. Rent 900.50\n"), "changed")


class UnscopedTest(unittest.TestCase):
    def one(self, report, name):
        (link,) = next(c for c in report["checks"] if c["record"]["id"] == name)["links"]
        return link["result"], link.get("reason")

    def test_bytes_must_be_supplied_and_must_match(self):
        w = lease_world()
        new = LEASE.replace("$900", "$950")
        changed = w.revise(w.lease, new)
        key = dp.key_of(changed)
        self.assertEqual(self.one(w.report(changed, contents=None), "check-rent"), ("unscoped", "no_bytes"))
        tampered = {**w.contents, key: new.replace("$950", "$900").encode()}
        self.assertEqual(self.one(w.report(changed, contents=tampered), "check-rent"), ("unscoped", "content_digest_mismatch"))
        for contents in ({dp.label(key): new.encode()}, lambda k: new.encode() if k == key else None):
            self.assertEqual(self.one(w.report(changed, contents=contents), "check-rent"), ("changed", None))
        with self.assertRaises(TypeError):
            w.report(changed, contents=7)

    def test_unretained_and_binary_pages(self):
        w = lease_world()
        gone = w.revise(w.lease, content=unretained_content("text/plain", byte_length=NOT_KNOWN, digest=NOT_KNOWN))
        self.assertEqual(self.one(w.report(gone), "check-rent"), ("unscoped", "no_bytes"))
        # A withdrawn page that keeps its digest is not "unchanged", with or without its old bytes.
        kept = {name: w.lease["content"][name] for name in ("byte_length", "digest")}
        w = lease_world()
        gone = w.revise(w.lease, content=unretained_content("text/plain", **kept))
        self.assertEqual(self.one(w.report(gone), "check-rent"), ("unscoped", "no_bytes"))
        self.assertEqual(self.one(w.report(gone, contents=lambda _key: LEASE.encode()), "check-rent"), ("unscoped", "no_bytes"))
        noted = w.revise(gone, source_version="a note on the withdrawn page", at=T3)
        self.assertEqual(self.one(w.report(noted), "check-rent"), ("unscoped", "no_bytes"))
        w = lease_world()
        scan = w.revise(w.lease, b"\xff\xd8\xff\xe0 image bytes")
        self.assertEqual(self.one(w.report(scan), "check-rent"), ("unscoped", "not_text"))

    def test_quote_read_from_an_image_has_no_text_quote(self):
        w = World()
        lease, letter = w.page("lease", "R e n t  9 0 0\n"), w.page("letter", LETTER)
        unread = {"unknown": "read_from_image"}
        seen = w.quote("seen", lease, "Rent is $900 per month.", verbatim=False,
                       selector={"text_quote": unread, "text_position": unread, "media_time": not_applicable_marker()})
        w.check("check", w.quote("said", letter, "I paid $900 a month."), [seen])
        self.assertEqual(self.one(w.report(w.revise(lease, "R e n t  9 5 0\n")), "check"), ("unscoped", "no_text_quote"))

    def test_whole_page_as_evidence(self):
        w = World()
        lease, letter = w.page("lease", LEASE), w.page("letter", LETTER)
        w.check("check", w.quote("said", letter, "I paid $900 a month."), [lease])
        self.assertEqual(self.one(w.report(w.revise(lease, LEASE + "Signed.\n")), "check"), ("unscoped", "whole_record"))
        w.records.pop()
        self.assertEqual(self.one(w.report(w.revise(lease, source_version="second scan")), "check"), ("unchanged", None))

    def test_a_note_that_does_not_touch_the_bytes_leaves_everything_unchanged(self):
        w = lease_world()
        report = w.report(w.revise(w.lease, source_version="second scan"), contents=None)
        self.assertEqual(set(results(report).values()), {"unchanged"})

    def test_a_page_that_was_never_retained(self):
        known = {"byte_length": len(LEASE.encode()), "digest": snapshot_content(LEASE.encode(), "text/plain")["digest"]}
        w = World()
        lease = w.add(new_record(
            "resource_snapshot", "lease", resource_type="document_page", locator="urn:example:lease", language="en",
            source_version=NOT_KNOWN, source_published_at=NOT_KNOWN, captured_at=T1, captured_assets=[], not_captured=["text"],
            content=unretained_content("text/plain", **known), recorded_at=T1, **WHO))
        shown = w.quote("shown", lease, "Rent is $900 per month.", selector=locate_quote("Rent is $900 per month.", LEASE))
        w.check("check", w.quote("said", w.page("letter", LETTER), "I paid $900 a month."), [shown])
        noted = w.revise(lease, source_version="a note")
        self.assertEqual(self.one(w.report(noted), "check"), ("unchanged", None))  # the same digest, and never retained
        other = w.revise(noted, content=unretained_content("text/plain", byte_length=NOT_KNOWN, digest=NOT_KNOWN), at=T3)
        self.assertEqual(self.one(w.report(other), "check"), ("unscoped", "no_bytes"))


class DerivedPageTest(unittest.TestCase):
    def build(self, **kwargs):
        w = World()
        w.source = w.page("ledger", "rent,900\n", extensions=profile())
        w.sheet = w.page("sheet", "Rent 900\n", extensions=profile("derived", [edge(reference_to(w.source))], **kwargs))
        w.page("loose", "Loose page 900\n")
        w.letter = w.page("letter", LETTER)
        w.check("check", w.quote("said", w.letter, "I paid $900 a month."), [w.quote("shown", w.sheet, "Rent 900")])
        return w

    def test_a_derived_page_is_indirect_and_shows_the_path(self):
        w = self.build()
        (entry,) = w.report(w.revise(w.source, "rent,950\n"))["checks"]
        self.assertEqual(entry["links"][0]["reason"], "indirect")
        self.assertEqual([p["id"] for p in entry["links"][0]["path"]], ["shown", "sheet", "ledger"])

    def test_incomplete_coverage_and_bad_profiles_are_unknown(self):
        w = self.build(coverage="partial")
        (entry,) = w.report(w.revise(next(r for r in w.records if r["id"] == "loose"), "Loose page 901\n"))["checks"]
        self.assertEqual((entry["status"], entry["reasons"]), ("unknown", ["incomplete_coverage"]))
        w = World()
        bad = w.page("bad", "Rent 900\n", extensions={dp.NAMESPACE_V3: {"value_origin": "observed"}})
        letter, other = w.page("letter", LETTER), w.page("other", "x\n")
        w.check("check", w.quote("said", letter, "I paid $900 a month."), [w.quote("shown", bad, "Rent 900")])
        (entry,) = w.report(w.revise(other, "y\n"))["checks"]
        self.assertEqual((entry["status"], entry["reasons"]), ("unknown", ["invalid_profile"]))

    def test_every_reason_not_to_follow_a_page_is_unknown(self):
        unresolved = {**edge({"unknown": "never_recorded"}), "role": "assumption"}
        for extensions, reason in (
            (profile("derived", coverage="unknown"), "invalid_profile"),
            (profile("observed", coverage="unknown"), "incomplete_coverage"),
            (profile("observed", [unresolved]), "missing_pin"),
            (profile("observed", [{**unresolved, "pin": {"withheld": "private_source"}}]), "missing_pin"),
            ({"org.comuvia.dependencies/v9": {}}, "invalid_profile"),
        ):
            with self.subTest(reason=reason, extensions=extensions):
                w = World()
                page, letter, other = w.page("page", "Rent 900\n", extensions=extensions), w.page("letter", LETTER), w.page("other", "x\n")
                w.check("check", w.quote("said", letter, "I paid $900 a month."), [w.quote("shown", page, "Rent 900")])
                (entry,) = w.report(w.revise(other, "y\n"))["checks"]
                self.assertEqual((entry["status"], entry["reasons"]), ("unknown", [reason]))

    def test_every_kind_of_edge_is_followed(self):
        for role in ("method", "assumption"):
            with self.subTest(role=role):
                w = World()
                source, letter = w.page("source", "a\n", extensions=profile()), w.page("letter", LETTER)
                page = w.page("page", "Rent 900\n", extensions=profile("observed", [{**edge(reference_to(source)), "role": role}]))
                w.check("check", w.quote("said", letter, "I paid $900 a month."), [w.quote("shown", page, "Rent 900")])
                self.assertEqual(results(w.report(w.revise(source, "b\n"))), {"check": "unscoped"})

    def test_affected_pages_are_the_ones_impact_names(self):
        w = World()
        pages = [w.page("p0", "0\n", extensions=profile())]
        for n in range(1, 8):  # p1..p4 chain from p0; p5..p7 rest on a source of their own
            pages.append(w.page(f"p{n}", f"{n}\n", extensions=profile(
                "observed" if n == 5 else "derived", [] if n == 5 else [edge(reference_to(pages[n - 1]))])))
        letter = w.page("letter", LETTER)
        statement = w.quote("said", letter, "I paid $900 a month.")
        for n, page in enumerate(pages):
            w.check(f"check-{n}", statement, [page])
        changed = w.revise(pages[0], "zero\n")
        by_impact = {r["record"]["id"] for r in dp.impact(w.records, changed)["records"] if r["status"] == "affected"}
        by_checks = {f"p{c['record']['id'][6:]}" for c in w.report(changed)["checks"] if c["status"] == "affected"}
        self.assertEqual(by_checks - {"p0"}, by_impact)
        self.assertEqual(by_impact, {"p1", "p2", "p3", "p4"})


class StatusTest(unittest.TestCase):
    def test_missing_and_mismatched_pins_are_unknown(self):
        w = lease_world()
        other = w.page("other", "unrelated\n")
        changed = w.revise(other, "still unrelated\n")
        self.assertEqual(set(results(w.report(changed)).values()), {"unaffected"})
        w.records = [r for r in w.records if r["id"] != "shown-rent"]
        entry = next(c for c in w.report(changed)["checks"] if c["record"]["id"] == "check-rent")
        self.assertEqual((entry["status"], entry["reasons"]), ("unknown", ["missing_pin"]))
        w = lease_world()
        changed = w.revise(w.page("other", "unrelated\n"), "still unrelated\n")
        swapped = next(r for r in w.records if r["id"] == "lease")
        swapped["source_version"] = "swapped after the quotes were taken"
        self.assertEqual({(c["status"], *c["reasons"]) for c in w.report(changed)["checks"]}, {("unknown", "pin_mismatch")})

    def test_a_pin_with_another_digest_is_not_followed(self):
        w = lease_world()
        for record in w.records:
            if record["id"] == "check-rent":
                record["evidence"][0]["digest"] = "sha256:" + "0" * 64
        entry = next(c for c in w.report(w.revise(w.lease, LEASE.replace("$900", "$950")))["checks"] if c["record"]["id"] == "check-rent")
        self.assertEqual((entry["status"], entry["reasons"]), ("unknown", ["pin_mismatch"]))

    def test_the_result_is_the_most_serious_link(self):
        lines = {"changed": "Alpha one.", "ambiguous": "Beta two.", "context_changed": "Gamma three.", "unchanged": "Delta four."}
        w = World()
        page, letter = w.page("page", "\n".join(lines.values()) + "\nZeta\n"), w.page("letter", LETTER)
        statement = w.quote("said", letter, "I paid $900 a month.")
        found = {name: w.quote(f"q-{name}", page, line, context=5 if name == "context_changed" else 0) for name, line in lines.items()}
        none = {"unknown": "read_from_image"}
        found["unscoped"] = w.quote("q-unscoped", page, "Zeta", verbatim=False, selector={
            "text_quote": none, "text_position": none, "media_time": not_applicable_marker()})
        order = ("changed", "ambiguous", "unscoped", "context_changed", "unchanged")  # fixed by the contract
        self.assertEqual(ck.RESULTS, order)
        for first in range(len(order)):
            for second in range(first + 1, len(order)):
                w.check(f"{first}-{second}", statement, [found[order[second]], found[order[first]]])
        changed = w.revise(page, "Alpha 1.\nBeta two. Beta two.\nGamma three.\n- Delta four.\nZeta\n")
        for name, result in results(w.report(changed)).items():
            self.assertEqual(result, order[int(name.split("-")[0])], name)

    def test_an_affected_check_also_names_a_link_it_could_not_follow(self):
        w = World()
        lease, letter, annex = w.page("lease", LEASE), w.page("letter", LETTER), w.page("annex", "Annex\n")
        w.check("check", w.quote("said", letter, "I paid $900 a month."), [w.quote("shown", lease, "Rent is $900 per month."), annex])
        changed = w.revise(lease, LEASE.replace("$900", "$950"))
        w.records = [r for r in w.records if r["id"] != "annex"]
        (entry,) = w.report(changed)["checks"]
        self.assertEqual((entry["status"], entry["result"], entry["reasons"]), ("affected", "changed", ["missing_pin"]))

    def test_a_check_done_again_leaves_the_list(self):
        w = lease_world()
        lease2 = w.revise(w.lease, LEASE.replace("$900", "$950"))
        old_quote = next(r for r in w.records if r["id"] == "shown-rent")
        check = next(r for r in w.records if r["id"] == "check-rent")
        new_quote = w.quote("shown-rent-2", lease2, "Rent is $950 per month.")
        w.add(revise(check, recorded_at=T3, verdict="contradicted", repin=(), evidence=[reference_to(new_quote)], **WHO))
        report = w.report(lease2)
        self.assertEqual(results(report)["check-rent"], "unaffected")
        self.assertEqual([c["record"]["revision"] for c in report["checks"]], [1, 2, 1])
        self.assertEqual(old_quote["revision"], 1)

    def test_a_corrected_statement_or_quote(self):
        w = lease_world()
        said = next(r for r in w.records if r["id"] == "said-rent")
        same = w.revise(said, attributed_to={"name": "Writer, corrected", "basis": "document_text"})
        self.assertEqual(results(w.report(same)), {"check-deposit": "unaffected", "check-rent": "unchanged", "check-start": "unaffected"})
        w = lease_world()
        said = next(r for r in w.records if r["id"] == "said-rent")
        words = "My lease started on 1 March 2030."
        changed = w.revise(said, quote={**said["quote"], "exact": words}, selector=locate_quote(words, LETTER))
        self.assertEqual(results(w.report(changed))["check-rent"], "changed")
        w = lease_world()
        shown = next(r for r in w.records if r["id"] == "shown-rent")
        second = w.revise(w.lease, LEASE + "Signed.\n")
        self.assertEqual(results(w.report(w.revise(shown, resource=reference_to(second))))["check-rent"], "unchanged")
        moved = World()
        lease, letter, copy_of = moved.page("lease", LEASE), moved.page("letter", LETTER), moved.page("copy", LEASE)
        shown = moved.quote("shown", lease, "Rent is $900 per month.")
        moved.check("check", moved.quote("said", letter, "I paid $900 a month."), [shown])
        self.assertEqual(results(moved.report(moved.revise(shown, resource=reference_to(copy_of)))), {"check": "changed"})

    def test_other_evidence_types_are_followed(self):
        w = World()
        lease, letter = w.page("lease", LEASE), w.page("letter", LETTER)
        shown = w.quote("shown", lease, "Rent is $900 per month.")
        first = w.check("first", w.quote("said", letter, "I paid $900 a month."), [shown])
        w.check("second", w.quote("said-2", letter, "I left a deposit of $500."), [first])
        second = w.report(w.revise(lease, LEASE.replace("$900", "$950")))["checks"][1]
        self.assertEqual([p["id"] for p in second["links"][0]["path"]], ["first", "shown", "lease"])

    def test_several_corrections_compare_the_old_quote_with_the_newest_page(self):
        w = lease_world()
        second = w.revise(w.lease, LEASE.replace("$900", "$950"))
        third = w.revise(second, LEASE, at=T3)
        self.assertEqual(results(w.report(second))["check-rent"], "changed")
        report = w.report(third)
        self.assertEqual(results(report)["check-rent"], "unchanged")
        self.assertEqual([r["revision"] for r in report["superseded"]], [1, 2])


class NothingFoundTest(unittest.TestCase):
    """The convention for "no evidence": pin the statement itself (the guide, section 6)."""

    def test_empty_list_is_still_refused_and_the_convention_holds(self):
        w = World()
        letter = w.page("letter", LETTER)
        statement = w.quote("said", letter, "I left a deposit of $500.")
        with self.assertRaises(RefusalError) as refused:
            w.check("none", statement, [], "insufficient_evidence")
        self.assertIn(reasons.INVALID_VALUE, refused.exception.codes)
        w.check("none", statement, [statement], "insufficient_evidence")
        self.assertTrue(verify_bundle(w.records, contents=w.contents).ok)
        self.assertEqual(results(w.report(w.revise(letter, LETTER.replace("$900", "$950")))), {"none": "unchanged"})


class RefusalTest(unittest.TestCase):
    def test_changed_must_be_a_correction_in_the_bundle(self):
        w = lease_world()
        with self.assertRaises(dp.ChangeNotSuccessor):
            w.report(w.lease)
        changed = w.revise(w.lease, LEASE + "x")
        with self.assertRaises(dp.ChangeNotSuccessor):
            affected_checks(w.records[:-1], changed)
        with self.assertRaises(dp.ChangeNotSuccessor):
            affected_checks([r for r in w.records if r is not w.lease], changed)

    def test_invalid_and_conflicting_records_are_refused(self):
        w = lease_world()
        changed = w.revise(w.lease, LEASE + "x")
        for bad in ({**w.letter, "language": 5}, "not a record"):
            with self.assertRaises(RefusalError):
                affected_checks([*w.records, bad], changed)
        with self.assertRaises(RefusalError) as refused:
            affected_checks([*w.records, {**w.letter, "source_version": "other"}], changed)
        self.assertIn(reasons.REVISION_CONFLICT, refused.exception.codes)


class ReportTest(unittest.TestCase):
    def test_deterministic_json_and_inputs_untouched(self):
        w = lease_world()
        changed = w.revise(w.lease, LEASE.replace("$900", "$950"))
        before = copy.deepcopy(w.records)
        first = w.report(changed)
        self.assertEqual(json.loads(json.dumps(first)), first)
        self.assertEqual(affected_checks(reversed(w.records), changed, contents=w.contents), first)
        self.assertEqual(w.records, before)
        self.assertEqual(set(first["summary"]), {*ck.RESULTS, "unaffected", "unknown"})
        self.assertEqual(set(first), {"report", "changed", "superseded", "summary", "checks", "limitations"})
        self.assertEqual(first["limitations"], list(ck.LIMITATIONS))
        self.assertEqual([line.split()[0] for line in first["limitations"]], ["'unchanged'", "A", "A", "A", "Pins"])

    def test_artifact_evidence(self):
        w = World()
        letter, na = w.page("letter", LETTER), not_applicable_marker()
        data = b'{"rent": 900}'
        art = w.add(new_record(
            "artifact_descriptor", "table", content=descriptor_content(data, "application/json"), content_schema="example/1",
            origin={"name": "Example", "locator": na}, published_at=na, retrieved_at=T1, units=na, rights_reference=na,
            access="private", locator=na, recorded_at=T1, **WHO), data)
        w.check("check", w.quote("said", letter, "I paid $900 a month."), [art])
        new = b'{"rent": 950}'
        changed = w.add(revise(art, recorded_at=T2, content=descriptor_content(new, "application/json"), **WHO), new)
        (entry,) = w.report(changed)["checks"]
        self.assertEqual((entry["result"], entry["links"][0]["reason"]), ("unscoped", "whole_record"))

    def test_ten_thousand_records_in_one_pass(self):
        w = World()
        words = [f"Line {n} says {n}." for n in range(3332)]
        text = " ".join(words) + "\n"
        page, letter = w.page("page", text), w.page("letter", text)
        statement = w.quote("said-x", letter, words[0])
        shown = w.quote("shown-x", page, words[0])
        check = w.check("check-x", statement, [shown])
        w.records = w.records[:2]
        for n, line in enumerate(words):
            at = {"exact": line, "prefix": "", "suffix": ""}
            s = {**statement, "id": f"said-{n}", "quote": {**statement["quote"], "exact": line},
                 "selector": {**statement["selector"], "text_quote": at}}
            e = {**shown, "id": f"shown-{n}", "quote": s["quote"], "selector": s["selector"]}
            w.records += [s, e, {**check, "id": f"check-{n}", "assertion": reference_to(s), "evidence": [reference_to(e)]}]
        changed = w.revise(page, text.replace("Line 7 says 7.", "Line 7 says 8."))
        self.assertEqual(len(w.records), 9999)
        started = time.perf_counter()
        report = w.report(changed)
        elapsed = time.perf_counter() - started
        self.assertEqual((report["summary"]["changed"], report["summary"]["unchanged"]), (1, 3331))
        self.assertLess(elapsed, 10.0)


class InstalledCopyTest(unittest.TestCase):
    def test_an_unpacked_copy_has_no_archive_digest(self):
        """A documented limit: pip checks the digest at install time (the guide, section 10)."""
        identity = runtime_identity()
        if identity["source"] == "directory":
            self.assertIsNone(identity["archive_sha256"])


if __name__ == "__main__":
    unittest.main()
