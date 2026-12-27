"""Tests for ``comuvia.clean_text`` and ``comuvia.profiles.page_evidence`` (SDK-019)."""

from __future__ import annotations

import copy
import hashlib
import time
import unittest

from comuvia import (
    RefusalError,
    clean_text,
    cleaning,
    content_digest,
    locate_quote,
    new_record,
    not_applicable_marker,
    reasons,
    reference_to,
    revise,
    snapshot_content,
    verify_bundle,
)
from comuvia.profiles import dependencies as dp
from comuvia.profiles import page_evidence as pe

WHO = {"data_origin": "synthetic", "recorded_by": "fixture:desk"}
T1, T2 = "2030-05-01T09:00:00Z", "2030-05-02T09:00:00Z"
NOT_KNOWN = {"unknown": "not_recorded"}
RAW = "NOTICE\nThe tenant must leave the flat by\n  30 June 2030.\n"
CLEAN = "NOTICE The tenant must leave the flat by 30 June 2030."
IMAGE, FILE = b"\x89PNG page image", b"%PDF original file"
SPACES = ("\t\n\x0b\x0c\r \x85\xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
          "\u2028\u2029\u202f\u205f\u3000")
PAGE = {
    "page": "2", "file": {"digest": content_digest(FILE), "page": 2}, "image_digest": content_digest(IMAGE),
    "text": {"method": "text_layer", "tool": {"name": "example-pdf", "version": "1.2"},
             "cleaning": cleaning.TEXT_CLEANING, "raw_digest": content_digest(RAW.encode())},
    "filing_state": "filed",
}
READING = {"read_by": "person:clerk", "method": "person", "second_reader": {"read_by": "person:second", "agreed": True}}
STAMP = {"page": "2", "region": {"image_digest": content_digest(IMAGE), "box": [6000, 800, 9400, 1500]}, "reading": READING}


def page(name, text, support=None, **changes):
    extra = {"extensions": {pe.NAMESPACE: support}} if support is not None else {}
    return new_record("resource_snapshot", name, **{**dict(
        resource_type="document_page", locator=f"urn:example:{name}", language="en", source_version=NOT_KNOWN,
        source_published_at=NOT_KNOWN, captured_at=T1, captured_assets=["text"], not_captured=[],
        content=snapshot_content(text.encode(), "text/plain"), recorded_at=T1), **WHO, **extra, **changes})


def quote(name, source, exact, support=None, text=CLEAN, verbatim=True):
    unread = {"unknown": "read_from_image"}
    selector = locate_quote(exact, text, context_chars=0) if verbatim else {
        "text_quote": unread, "text_position": unread, "media_time": not_applicable_marker()}
    extra = {"extensions": {pe.NAMESPACE: support}} if support is not None else {}
    return new_record(
        "source_assertion", name, resource=reference_to(source), attributed_to={"name": "Writer", "basis": "document_text"},
        quote={"exact": exact, "verbatim": verbatim, "language": "en", "translation": None}, selector=selector,
        assertion_kind="factual_claim", stated_probability=None, recorded_at=T1, **WHO, **extra)


def check(name, statement, evidence):
    return new_record(
        "assessment", name, assertion=reference_to(statement), checker="person:reviewer", evidence=[reference_to(e) for e in evidence],
        rubric={"id": "statement-support", "version": "1"}, verdict="supported", checker_confidence=NOT_KNOWN, assessed_at=T1,
        recorded_at=T1, coverage={"scope": "full", "items_checked": 1, "items_total": 1}, **WHO)


NOTICE = page("notice", CLEAN, PAGE)
WORDS = quote("words", NOTICE, "The tenant must leave the flat by 30 June 2030.", {"page": "2"})
STAMPED = quote("stamped", NOTICE, "RECEIVED 3 MAY 2030", STAMP, verbatim=False)


def rows(records, **kwargs):
    return [(i.record.split("/")[1], i.pointer.removeprefix(pe._POINTER), i.code, i.severity)
            for i in pe.check_page_evidence(records, **kwargs)]


class CleanTextTest(unittest.TestCase):
    def test_a_sentence_across_a_line_break_is_found(self):
        sentence = "The tenant must leave the flat by 30 June 2030."
        with self.assertRaises(RefusalError) as caught:
            locate_quote(sentence, RAW)
        self.assertEqual(caught.exception.codes, {reasons.QUOTE_MISMATCH})
        self.assertEqual(clean_text(RAW), CLEAN)
        self.assertEqual(locate_quote(sentence, clean_text(RAW))["text_position"], {"start": 7, "end": 54})

    def test_fixed_vectors(self):
        for text, expected in (
            ("", ""), (SPACES, ""), ("a", "a"), ("  a\r\n\tb  ", "a b"), ("a\u00a0\u2009b\u3000c", "a b c"), ("a\u2028b\u2029c\x85d", "a b c d"),
            ("co-\noperate", "co- operate"), ("e\u0301 A\u00df", "e\u0301 A\u00df"), ("\x1fa\x1c", "\x1fa\x1c"), ("a\u200bb\ufeff\u00ad\x1fc", "a\u200bb\ufeff\u00ad\x1fc"),
        ):
            with self.subTest(text=text):
                self.assertEqual(clean_text(text), expected)
                self.assertEqual(clean_text(text.encode()), expected)
                self.assertEqual(clean_text(expected), expected)
        vector = "".join(f"{n}{c}" for n, c in enumerate(SPACES * 2)) + RAW
        self.assertEqual(hashlib.sha256(clean_text(vector).encode()).hexdigest(), VECTOR_DIGEST)

    def test_only_the_listed_characters_count(self):
        every = [chr(c) for c in range(0x110000) if not 0xD800 <= c < 0xE000]
        changed = [c for c in every if cleaning._SPACES.match(c)]
        self.assertEqual("".join(changed), SPACES)
        others = "".join(c for c in every if c not in SPACES)
        self.assertEqual(clean_text(others), others)

    def test_refusals(self):
        for value, code in ((b"\xff", reasons.INVALID_UTF8), ("\ud800", reasons.LONE_SURROGATE), (None, reasons.INVALID_CONTENT_INPUT)):
            with self.subTest(code=code), self.assertRaises(RefusalError) as caught:
                clean_text(value)
            self.assertEqual(caught.exception.codes, {code})


class AgreementTest(unittest.TestCase):
    everything = {"contents": {dp.key_of(NOTICE): CLEAN.encode()}, "images": {dp.key_of(NOTICE): IMAGE},
                  "files": {dp.label(dp.key_of(NOTICE)): FILE}, "raw_texts": lambda _key: RAW.encode()}

    def test_a_described_page_and_its_quotes(self):
        records = [NOTICE, WORDS, STAMPED]
        self.assertEqual(rows(records), [])
        self.assertEqual(rows(records, **self.everything), [])
        self.assertTrue(verify_bundle(records, contents=self.everything["contents"]).ok)

    def test_changed_bytes_are_caught(self):
        for name, pointer in (("images", "/image_digest"), ("files", "/file/digest"), ("raw_texts", "/text/raw_digest")):
            with self.subTest(name=name):
                found = rows([NOTICE], **{**self.everything, name: {dp.key_of(NOTICE): b"other bytes"}})
                self.assertEqual(found, [("notice", pointer, "content_digest_mismatch", "error")])

    def test_the_text_must_be_what_the_cleaning_makes(self):
        wrong = [("notice", "/text/cleaning", "cleaned_text_mismatch", "error")]
        other_raw = RAW.replace("30 June", "31 June").encode()
        support = {**PAGE, "text": {**PAGE["text"], "raw_digest": content_digest(other_raw)}}
        body = page("notice", CLEAN, support)
        key = dp.key_of(body)
        self.assertEqual(rows([body], contents={key: CLEAN.encode()}, raw_texts={key: other_raw}), wrong)
        self.assertEqual(rows([body], raw_texts={key: other_raw}), wrong)  # the record's digest is enough
        self.assertEqual(rows([body], contents={key: CLEAN.encode()}), [])
        unread = {"media_type": "text/plain", "retained": False, "byte_length": NOT_KNOWN, "digest": NOT_KNOWN}
        self.assertEqual(rows([{**body, "content": unread}], contents={key: CLEAN.encode()}, raw_texts={key: other_raw}), [])
        body = page("notice", RAW, PAGE)
        self.assertEqual(rows([body], contents={key: RAW.encode()}), wrong)
        report = verify_bundle([body], contents={key: RAW.encode()})
        self.assertEqual([(i.pointer, i.code) for i in report.issues],
                         [(f"resource_snapshot/notice/r1:{pe._POINTER}/text/cleaning", "cleaned_text_mismatch")])
        dropped = {**body, "content": {**body["content"], "retained": False}}
        self.assertEqual(rows([dropped], contents={key: RAW.encode()}), wrong)
        body = page("notice", "", PAGE, content=snapshot_content(b"\xff\xfe", "text/plain"))
        self.assertEqual(rows([body], contents={key: b"\xff\xfe"}), wrong)

    def test_other_bytes_than_the_retained_text(self):
        key = dp.key_of(NOTICE)
        mismatch = [(i.record, i.pointer, i.code) for i in pe.check_page_evidence([NOTICE], contents={key: b"other text\n\n"})]
        self.assertEqual(mismatch, [("resource_snapshot/notice/r1", "/content/digest", "content_digest_mismatch")])
        plain = page("plain", CLEAN, {"page": "1"})  # also without 'cleaning'
        self.assertEqual(rows([plain], contents={dp.key_of(plain): b"other"}), [
            ("plain", "/content/digest", "content_digest_mismatch", "error")])
        report = verify_bundle([NOTICE], contents={key: b"other text\n\n"})
        self.assertEqual([i.code for i in report.issues], ["content_digest_mismatch"])  # named once

    def test_quotes_follow_the_revision_they_pin(self):
        second = revise(NOTICE, recorded_at=T2, extensions={pe.NAMESPACE: {"page": "3"}}, **WHO)
        onto_second = quote("later", second, "The tenant must leave", {"page": "3"})
        self.assertEqual(rows([NOTICE, second, WORDS, onto_second]), [])
        wrong = quote("later", second, "The tenant must leave", {"page": "2"})
        self.assertEqual(rows([NOTICE, second, WORDS, wrong]), [("later", "/page", "page_label_mismatch", "error")])

    def test_a_page_record_with_another_digest_confirms_nothing(self):
        edited = {**NOTICE, "locator": "urn:example:other"}
        found = pe.check_page_evidence([edited, WORDS, STAMPED])
        self.assertEqual({(i.code, i.severity) for i in found}, {("page_not_described", "warning")})
        self.assertEqual(len(found), 3)
        self.assertEqual({i.message for i in found}, {"the page record has another digest than the quote's pin"})

    def test_labels_and_images_must_agree(self):
        other = quote("words", NOTICE, "The tenant must leave", {"page": "3"})
        self.assertEqual(rows([NOTICE, other]), [("words", "/page", "page_label_mismatch", "error")])
        moved = copy.deepcopy(STAMP)
        moved["region"]["image_digest"] = content_digest(b"another scan")
        found = rows([NOTICE, quote("stamped", NOTICE, "RECEIVED", moved, verbatim=False)])
        self.assertEqual(found, [("stamped", "/region/image_digest", "page_image_mismatch", "error")])

    def test_an_undescribed_page_is_a_warning(self):
        plain = page("notice", CLEAN)
        stamped = quote("stamped", plain, "RECEIVED", STAMP, verbatim=False)
        self.assertEqual(rows([plain, stamped]), [
            ("stamped", "/page", "page_not_described", "warning"),
            ("stamped", "/region/image_digest", "page_not_described", "warning")])
        self.assertTrue(verify_bundle([plain, stamped], contents={dp.key_of(plain): CLEAN.encode()}).ok)
        no_image = page("notice", CLEAN, {"page": "2"})
        stamped = quote("stamped", no_image, "RECEIVED", STAMP, verbatim=False)
        self.assertEqual(rows([no_image, stamped]), [("stamped", "/region/image_digest", "page_not_described", "warning")])


class RedactionTest(unittest.TestCase):
    def test_a_redacted_copy_leads_to_its_original(self):
        copied = page("notice-redacted", "NOTICE [removed]", {"page": "2", "redacted_copy_of": reference_to(NOTICE)})
        self.assertEqual(rows([NOTICE, copied]), [])
        self.assertEqual(rows([copied]), [("notice-redacted", "/redacted_copy_of", "unresolved_reference", "error")])
        self.assertFalse(verify_bundle([copied]).ok)
        changed = {**NOTICE, "locator": "urn:example:elsewhere"}
        self.assertEqual(rows([changed, copied]), [("notice-redacted", "/redacted_copy_of", "reference_digest_mismatch", "error")])

    def test_the_original_of_a_current_copy_is_checked_too(self):
        copied = page("notice-redacted", "NOTICE [removed]", {"page": "2", "redacted_copy_of": reference_to(NOTICE)})
        again = page("notice-again", "[removed]", {"page": "2", "redacted_copy_of": reference_to(copied)})
        second = revise(NOTICE, recorded_at=T2, extensions={pe.NAMESPACE: {"page": "2"}}, **WHO)
        third = revise(second, recorded_at=T2, extensions={pe.NAMESPACE: {"page": "2"}}, **WHO)
        wrong = {"images": {dp.key_of(NOTICE): b"another scan"}}
        found = [("notice", "/image_digest", "content_digest_mismatch", "error")]
        self.assertEqual(rows([NOTICE, second, third], **wrong), [])  # history, and nothing current rests on it
        self.assertEqual(rows([NOTICE, second, third, copied], **wrong), found)
        self.assertEqual(rows([NOTICE, second, third, copied, again], **wrong), found)
        of_second = page("notice-redacted", "[removed]", {"page": "2", "redacted_copy_of": reference_to(second)})
        self.assertEqual(rows([NOTICE, second, third, of_second]), [])
        plain = revise(copied, recorded_at=T2, extensions={pe.NAMESPACE: {"page": "2"}}, **WHO)
        self.assertEqual(rows([NOTICE, second, copied, plain], **wrong), [])
        self.assertEqual(rows([NOTICE, second, copied, plain, again], **wrong), found)  # through two superseded pages

    def test_the_original_is_checked_whatever_the_pin_says_about_it(self):
        second = revise(NOTICE, recorded_at=T2, extensions={pe.NAMESPACE: {"page": "2"}}, **WHO)
        pin = {**reference_to(NOTICE), "digest": content_digest(b"another record")}
        copied = page("notice-redacted", "NOTICE [removed]", {"page": "2", "redacted_copy_of": pin})
        self.assertEqual(rows([NOTICE, second, copied], images={dp.key_of(NOTICE): b"another scan"}), [
            ("notice-redacted", "/redacted_copy_of", "reference_digest_mismatch", "error"),
            ("notice", "/image_digest", "content_digest_mismatch", "error")])

    def test_copies_that_name_each_other_end(self):
        first = page("a", "A [removed]", {"page": "1", "redacted_copy_of": {
            "record_type": "resource_snapshot", "id": "b", "revision": 1, "digest": content_digest(b"not b")}})
        second = page("b", "B [removed]", {"page": "1", "redacted_copy_of": reference_to(first)})
        self.assertEqual(rows([first, second]), [("a", "/redacted_copy_of", "reference_digest_mismatch", "error")])
        later = revise(second, recorded_at=T2, extensions={pe.NAMESPACE: {"page": "1"}}, **WHO)  # b/r1 is history now
        self.assertEqual(rows([first, second, later]), [("a", "/redacted_copy_of", "reference_digest_mismatch", "error")])

    def test_a_revision_given_as_a_whole_float(self):
        floated = {**NOTICE, "revision": 1.0}
        wrong = {"images": {"resource_snapshot/notice/r1": b"another scan"}}
        found = pe.check_page_evidence([floated], **wrong)
        self.assertEqual([(i.record, i.code) for i in found], [("resource_snapshot/notice/r1", "content_digest_mismatch")])
        pin = {**reference_to(NOTICE), "revision": 1.0}
        copied = page("notice-redacted", "NOTICE [removed]", {"page": "2", "redacted_copy_of": pin})
        self.assertEqual(rows([NOTICE, copied]), [])
        self.assertEqual(rows([copied]), [("notice-redacted", "/redacted_copy_of", "unresolved_reference", "error")])
        for revision in (1.5, True, "1", None):
            odd = page("copy", "x", {"page": "2", "redacted_copy_of": {**pin, "revision": revision}})
            self.assertEqual(rows([NOTICE, odd]), [("copy", "/redacted_copy_of", "invalid_page_evidence", "error")], revision)

    def test_what_a_redacted_copy_may_pin(self):
        second = revise(NOTICE, recorded_at=T2, extensions={pe.NAMESPACE: {"page": "2", "redacted_copy_of": reference_to(NOTICE)}}, **WHO)
        self.assertEqual(rows([NOTICE, second]), [("notice", "/redacted_copy_of", "invalid_page_evidence", "error")])
        quoted = page("copy", "x", {"page": "2", "redacted_copy_of": reference_to(WORDS)})
        self.assertEqual(rows([NOTICE, WORDS, quoted]), [("copy", "/redacted_copy_of", "invalid_page_evidence", "error")])


class FilingTest(unittest.TestCase):
    def test_a_check_that_rests_on_an_unfiled_page_is_named(self):
        letter = page("letter", "I must leave.")
        said = quote("said", letter, "I must leave.", text="I must leave.")
        checks = [check("by-quote", said, [WORDS]), check("by-page", said, [NOTICE]), check("other", said, [said])]
        records = [letter, said, NOTICE, WORDS, *checks]
        self.assertEqual(rows(records), [])
        for state in ("withdrawn", "not_filed"):
            later = revise(NOTICE, recorded_at=T2, extensions={pe.NAMESPACE: {**PAGE, "filing_state": state}}, **WHO)
            self.assertEqual(rows([*records, later]), [
                ("by-page", "/evidence/0", "evidence_not_filed", "warning"), ("by-quote", "/evidence/0", "evidence_not_filed", "warning")])
        redone = revise(checks[0], recorded_at=T2, evidence=[reference_to(said)], **WHO)
        self.assertEqual([r[0] for r in rows([*records, later, redone])], ["by-page"])
        self.assertTrue(verify_bundle([*records, later]).ok)
        self.assertEqual(rows([letter, said, checks[0]]), [])  # a missing pin is for verify_bundle to report

    def test_the_latest_revision_decides_whatever_the_order(self):
        def state(body, name):
            return revise(body, recorded_at=T2, extensions={pe.NAMESPACE: {**PAGE, "filing_state": name}}, **WHO)
        second = state(NOTICE, "withdrawn")
        third = state(second, "filed")
        rests = check("rests", WORDS, [WORDS])
        for records in ([NOTICE, second, third, WORDS, rests], [third, second, NOTICE, rests, WORDS]):
            self.assertEqual(rows(records), [])
        for records in ([NOTICE, second, WORDS, rests], [rests, second, WORDS, NOTICE]):
            self.assertEqual([r[0] for r in rows(records)], ["rests"])

    def test_evidence_that_rests_on_a_page_through_other_records(self):
        letter = page("letter", "I must leave.", {"page": "1", "filing_state": "not_filed"})
        said = quote("said", letter, "I must leave.", text="I must leave.")
        reading = new_record(
            "interpretation", "reading", assertion=reference_to(WORDS), author="person:clerk", status="reviewer_interpretation",
            frozen_at=T1, proposed_target="The flat is empty.", proposed_period=NOT_KNOWN, condition=None, assumptions=[],
            proposed_probability=None, extraction={"method": "manual_reading", "confidence": NOT_KNOWN}, recorded_at=T1, **WHO)
        inner = check("inner", said, [said, WORDS])
        checks = [check("by-reading", said, [reading]), check("by-check", said, [NOTICE, inner])]
        withdrawn = revise(NOTICE, recorded_at=T2, extensions={pe.NAMESPACE: {**PAGE, "filing_state": "withdrawn"}}, **WHO)
        records = [letter, said, NOTICE, WORDS, reading, inner, *checks]
        self.assertEqual([r[:2] for r in rows(records)], [("by-check", "/evidence/1"), ("inner", "/evidence/0")])
        found = [(i.record.split("/")[1], i.pointer, i.message) for i in pe.check_page_evidence([*records, withdrawn])]
        self.assertEqual(found, [
            ("by-check", "/evidence/0", "the page notice is withdrawn"),
            ("by-check", "/evidence/1", "the page letter is not_filed"), ("by-check", "/evidence/1", "the page notice is withdrawn"),
            ("by-reading", "/evidence/0", "the page notice is withdrawn"),
            ("inner", "/evidence/0", "the page letter is not_filed"), ("inner", "/evidence/1", "the page notice is withdrawn")])
        moved = revise(WORDS, recorded_at=T2, resource=reference_to(letter), **WHO)  # what it rested on before does not count
        self.assertEqual([i.message for i in pe.check_page_evidence(
            [letter, said, NOTICE, WORDS, withdrawn, moved, check("moved", said, [moved])]) if i.code == "evidence_not_filed"],
            ["the page letter is not_filed"])
        outer = check("outer", WORDS, [check("plain", said, [WORDS])])  # the inner check's statement is not its evidence
        self.assertEqual(rows([letter, said, NOTICE, WORDS, check("plain", said, [WORDS]), outer]), [])


    def test_checks_that_name_each_other_end(self):
        letter = page("letter", "I must leave.")
        said = quote("said", letter, "I must leave.", text="I must leave.")
        withdrawn = revise(NOTICE, recorded_at=T2, extensions={pe.NAMESPACE: {**PAGE, "filing_state": "withdrawn"}}, **WHO)
        first = check("x", said, [WORDS])
        first["evidence"].insert(0, {"record_type": "assessment", "id": "y", "revision": 1, "digest": content_digest(b"not y")})
        second = check("y", said, [first])
        records = [letter, said, NOTICE, withdrawn, WORDS, first, second]
        self.assertEqual([r[:2] for r in rows(records)], [("x", "/evidence/0"), ("x", "/evidence/1"), ("y", "/evidence/0")])
        self.assertEqual(rows([letter, said, NOTICE, WORDS, first, second]), [])

    def test_a_long_chain_of_checks_is_walked_once(self):
        withdrawn = revise(NOTICE, recorded_at=T2, extensions={pe.NAMESPACE: {**PAGE, "filing_state": "withdrawn"}}, **WHO)
        records, last = [NOTICE, withdrawn, WORDS], WORDS
        for n in range(1500):
            last = check(f"c{n}", WORDS, [last])
            records.append(last)
        started = time.perf_counter()
        found = pe.check_page_evidence(records)
        self.assertLess(time.perf_counter() - started, 10.0)
        self.assertEqual((len(found), {i.message for i in found}), (1500, {"the page notice is withdrawn"}))

    def test_a_page_reached_in_a_revision_that_is_not_among_the_records(self):
        withdrawn = revise(NOTICE, recorded_at=T2, extensions={pe.NAMESPACE: {**PAGE, "filing_state": "withdrawn"}}, **WHO)
        rests = check("rests", WORDS, [WORDS])
        self.assertEqual([r[0] for r in rows([withdrawn, WORDS, rests]) if r[2] == "evidence_not_filed"], ["rests"])
        self.assertEqual([r[0] for r in rows([WORDS, rests]) if r[2] == "evidence_not_filed"], [])

    def test_a_page_behind_any_kind_of_record(self):
        withdrawn = revise(NOTICE, recorded_at=T2, extensions={pe.NAMESPACE: {**PAGE, "filing_state": "withdrawn"}}, **WHO)
        outcome = new_record(
            "outcome", "seen", question={"record_type": "question", "id": "q", "revision": 1, "digest": content_digest(b"q")},
            evidence=reference_to(NOTICE), status="unresolved", resolved_value=None, observed=NOT_KNOWN, vintage=NOT_KNOWN,
            source_published_at=NOT_KNOWN, retrieved_at=NOT_KNOWN, recorded_at=T1, **WHO)
        records = [NOTICE, withdrawn, WORDS, outcome, check("by-outcome", WORDS, [outcome])]
        self.assertEqual(rows(records), [("by-outcome", "/evidence/0", "evidence_not_filed", "warning")])


class HistoryTest(unittest.TestCase):
    def test_a_corrected_mistake_is_history(self):
        wrong = page("notice", CLEAN, {**PAGE, "filing_state": "lost"})
        self.assertEqual(rows([wrong]), [("notice", "/filing_state", "invalid_page_evidence", "error")])
        self.assertEqual(pe.check_page_evidence([wrong])[0].message, "one of filed, not_filed, withdrawn")
        fixed = revise(wrong, recorded_at=T2, extensions=NOTICE["extensions"], **WHO)
        self.assertEqual(rows([wrong, fixed]), [])
        rests = quote("words", wrong, "The tenant must leave", {"page": "2"})  # still pins the first revision
        self.assertEqual({r[2] for r in rows([wrong, fixed, rests])}, {"invalid_page_evidence", "page_not_described"})


class ShapeTest(unittest.TestCase):
    def problems(self, support, record):
        body = copy.deepcopy(record)
        body["extensions"] = {pe.NAMESPACE: support}
        records = [body] if record is NOTICE else [NOTICE, body]
        return [r[1] for r in rows(records) if r[2] == "invalid_page_evidence"]

    def test_pages(self):
        self.assertEqual(self.problems({"page": "iv"}, NOTICE), [])
        digest = content_digest(b"x")
        tool = {"name": "reader", "version": "1"}
        for change, pointer in (
            ({"page": ""}, "/page"), ({"page": 2}, "/page"), ({"page": " 2"}, "/page"), ({"page": "x" * 256}, "/page"),
            ({"note": "x"}, "/note"), ({"file": digest}, "/file"), ({"file": {"digest": digest}}, "/file/page"),
            ({"file": {"digest": digest, "page": 0}}, "/file/page"), ({"file": {"digest": digest, "page": True}}, "/file/page"),
            ({"file": {"digest": "x", "page": 1}}, "/file/digest"), ({"image_digest": None}, "/image_digest"),
            ({"image_digest": digest.upper()}, "/image_digest"), ({"text": {"tool": tool}}, "/text/method"),
            ({"text": {"method": "ocr", "tool": tool}}, "/text/method"), ({"text": {"method": ["text_layer"], "tool": tool}}, "/text/method"),
            ({"text": {"method": "recognition", "tool": "reader 1"}}, "/text/tool"),
            ({"text": {"method": "recognition", "tool": {"name": "reader"}}}, "/text/tool/version"),
            ({"text": {"method": "recognition", "tool": tool, "cleaning": cleaning.TEXT_CLEANING}}, "/text/raw_digest"),
            ({"text": {"method": "recognition", "tool": tool, "raw_digest": digest}}, "/text/cleaning"),
            ({"text": {"method": "recognition", "tool": tool, "raw_digest": digest, "cleaning": "my-rule"}}, "/text/cleaning"),
            ({"filing_state": "lost"}, "/filing_state"), ({"redacted_copy_of": "notice"}, "/redacted_copy_of"),
            ({"text": {"method": "recognition", "tool": {"name": " reader", "version": "1"}}}, "/text/tool/name"),
            ({"text": {"method": "recognition", "tool": {"name": "reader", "version": 1}}}, "/text/tool/version"),
            ({"text": {"method": "recognition", "tool": tool, "raw_digest": "x", "cleaning": cleaning.TEXT_CLEANING}}, "/text/raw_digest"),
            ({"file": {"digest": digest, "page": 1.5}}, "/file/page"), ({"region": STAMP["region"]}, "/region"),
        ):
            with self.subTest(change=change):
                self.assertEqual(self.problems({"page": "2", **change}, NOTICE), [pointer])
        for support in ({}, {"file": PAGE["file"]}):
            self.assertEqual(self.problems(support, NOTICE), ["/page"])
        for label in ("x" * 255, "B 2", "A\x1f", "\u200b2"):  # the longest; and only the white space of clean_text counts
            self.assertEqual(self.problems({"page": label}, NOTICE), [], repr(label))
        for label in ("2\u2003", "\u00a02", "2\n", "\t2", "\u3000"):
            self.assertEqual(self.problems({"page": label}, NOTICE), ["/page"], repr(label))
        for method in ("text_layer", "recognition", "transcription"):
            support = {"page": "2", "file": {"digest": digest, "page": 1.0}, "text": {"method": method, "tool": tool}}
            self.assertEqual(self.problems(support, NOTICE), [])
        self.assertEqual(self.problems([], NOTICE), [""])

    def test_quotes(self):
        for change, pointer in (
            ({"reading": None}, "/reading"), ({"reading": {"read_by": "clerk", "method": "person"}}, "/reading/read_by"),
            ({"reading": {"read_by": "person:clerk", "method": "guess"}}, "/reading/method"),
            ({"reading": {**READING, "second_reader": {"read_by": "person:b", "agreed": "yes"}}}, "/reading/second_reader/agreed"),
            ({"reading": {**READING, "second_reader": {"read_by": "person:b", "agreed": 1.0}}}, "/reading/second_reader/agreed"),
            ({"reading": {**READING, "second_reader": "person:b"}}, "/reading/second_reader"),
            ({"reading": {**READING, "second_reader": {"read_by": "b", "agreed": True}}}, "/reading/second_reader/read_by"),
            ({"region": {**STAMP["region"], "image_digest": "x"}}, "/region/image_digest"),
            ({"region": None}, "/region"), ({"region": {"box": STAMP["region"]["box"]}}, "/region/image_digest"),
            ({"filing_state": "filed"}, "/filing_state"),
        ):
            with self.subTest(change=change):
                self.assertEqual(self.problems({**STAMP, **change}, STAMPED), [pointer])
        self.assertEqual(self.problems({k: v for k, v in STAMP.items() if k != "reading"}, STAMPED), ["/reading"])
        for method in ("person", "recognition", "model"):
            self.assertEqual(self.problems({"page": "2", "reading": {"read_by": "model:reader-1", "method": method}}, STAMPED), [])

    def test_messages_say_what_is_wrong(self):
        def message(support, record):
            body = {**record, "extensions": {pe.NAMESPACE: support}}
            return next(i.message for i in pe.check_page_evidence([body] if record is NOTICE else [NOTICE, WORDS, body])
                        if i.code == "invalid_page_evidence")
        self.assertEqual(message({"page": "2", "filing_state": "filed"}, STAMPED), "not a member that belongs here")
        self.assertEqual(message({"page": "2", "digest": content_digest(b"x")}, NOTICE), "not a member that belongs here")
        self.assertEqual(message({"page": " 2"}, NOTICE), "the page's label, a text of 1 to 255 characters, with no white space at either end")
        self.assertEqual(message({"page": "2", "file": {"digest": content_digest(b"x"), "page": 0}}, NOTICE), "a whole number from 1")
        self.assertEqual(message([], NOTICE), "an object that says which page this is")
        self.assertEqual(message({}, NOTICE), "missing: the page's label, a text of 1 to 255 characters, with no white space at either end")
        self.assertEqual(message({"page": "2", "file": {"page": 1}}, NOTICE), "missing: a sha256 digest")
        self.assertEqual(message({"page": "2", "text": {"method": "text_layer"}}, NOTICE), "missing: a name and a version")
        self.assertIn("only a page", message({"page": "2"}, check("c", WORDS, [WORDS])))
        invalid = page("notice", CLEAN, {"page": ""})
        for records, why in (
            ([WORDS], "the page record is not among the records"),
            ([invalid, quote("words", invalid, "The tenant", {"page": "2"})], "the page record's own extension is not valid"),
            ([page("notice", CLEAN), quote("words", page("notice", CLEAN), "The tenant", {"page": "2"})],
             "the page record does not say which page it is"),
        ):
            self.assertIn(why, [i.message for i in pe.check_page_evidence(records)])

    def test_boxes(self):
        region = STAMP["region"]
        for box in ([0, 0, 10_000, 10_000], [9_999, 0, 10_000, 1], [0.0, 0.0, 5.0, 5.0]):
            self.assertEqual(self.problems({**STAMP, "region": {**region, "box": box}}, STAMPED), [])
        for box in ([0, 0, 10_001, 5], [-1, 0, 5, 5], [5, 0, 5, 5], [6, 0, 5, 5], [0, 5, 5, 5], [0, 6, 5, 5], [0, 0, 5], [0, 0, 5, 5, 5],
                    [0, 0, 0.5, 5], [False, 0, 5, 5], ["0", 0, 5, 5], "0055", None):
            with self.subTest(box=box):
                self.assertEqual(self.problems({**STAMP, "region": {**region, "box": box}}, STAMPED), ["/region/box"])

    def test_other_record_types_and_versions(self):
        body = check("c", WORDS, [WORDS])
        body["extensions"] = {pe.NAMESPACE: {"page": "2"}}
        self.assertEqual(rows([NOTICE, WORDS, body]), [("c", "", "invalid_page_evidence", "error")])
        body["extensions"] = {"org.comuvia.page-evidence/v2": {}}
        self.assertEqual(rows([NOTICE, WORDS, body])[0][2:], ("unsupported_profile_version", "error"))
        plain = page("plain", CLEAN, extensions={"org.comuvia.page-evidence/v2": {}})
        self.assertEqual([i.code for i in verify_bundle([plain]).issues], ["unsupported_profile_version"])


class ScopeTest(unittest.TestCase):
    def test_records_without_the_profile_are_untouched(self):
        plain = page("plain", CLEAN)
        records = [plain, quote("words", plain, "The tenant must leave")]
        self.assertFalse(pe.carries_profile(records))
        self.assertTrue(pe.carries_profile([*records, NOTICE]))
        self.assertEqual(rows(records), [])

    def test_input_is_checked_and_order_does_not_matter(self):
        with self.assertRaises(RefusalError):
            pe.check_page_evidence([{**WORDS, "quote": None}])
        with self.assertRaises(TypeError):
            pe.check_page_evidence([NOTICE], images=7)
        bad = [page("notice", CLEAN, {**PAGE, "page": "3", "filing_state": "withdrawn"}), WORDS, STAMPED]
        self.assertEqual(pe.check_page_evidence(bad), pe.check_page_evidence(reversed(bad)))
        self.assertEqual({i.code for i in pe.check_page_evidence(bad)} - reasons.PAGE_EVIDENCE_CODES, set())


# SHA-256 of the cleaned vector in test_fixed_vectors: equal on every Python version and operating system.
VECTOR_DIGEST = "c9c3b681b48df36aafa32788b43ca2c5b78b7cf3a50da00ab6ac5ec88663e697"


if __name__ == "__main__":
    unittest.main()
