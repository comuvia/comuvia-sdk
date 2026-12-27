"""Tests for ``comuvia.plan_rebuild`` and ``comuvia.apply_rebuild`` (SDK-020)."""

from __future__ import annotations

import copy
import itertools
import json
import tempfile
import unittest
from pathlib import Path

from comuvia import (
    RecordStore,
    RefusalError,
    apply_rebuild,
    canonicalize,
    locate_quote,
    new_record,
    plan_rebuild,
    reasons,
    record_digest,
    reference_to,
    revise,
    snapshot_content,
    stale_pins,
    unretained_content,
    verify_bundle,
)
from comuvia.identity import _references

T1, T2, T3 = "2030-05-01T09:00:00Z", "2030-05-02T09:00:00Z", "2030-05-03T09:00:00Z"
NOT_KNOWN = {"unknown": "not_recorded"}
NOTE = "org.example.note/v1"
LETTER = "The rent is $900. The term is one year."
LEASE = "The rent is $900 per month. The term is one year."
RULES = "Keep the stairs clear."


def build(letter=LETTER, lease=LEASE, rules=RULES, at=T1, by="fixture:first", note="a"):
    """A fresh build: three pages, a quote of each sentence, two checks and one unrelated page."""
    who = {"data_origin": "synthetic", "recorded_by": by, "recorded_at": at}

    def page(name, text):
        return new_record(
            "resource_snapshot", name, resource_type="document_page", locator=f"urn:example:{name}", language="en",
            source_version=NOT_KNOWN, source_published_at=NOT_KNOWN, captured_at=T1, captured_assets=["text"],
            not_captured=[], content=snapshot_content(text.encode(), "text/plain"), **who)

    def quote(name, source, text, number):
        exact = text.split(". ")[number].removesuffix(".") + "."
        return new_record(
            "source_assertion", name, resource=reference_to(source), quote={
                "exact": exact, "verbatim": True, "language": "en", "translation": None},
            attributed_to={"name": "Writer", "basis": "document_text"}, selector=locate_quote(exact, text, context_chars=0),
            assertion_kind="factual_claim", stated_probability=None, **who)

    def check(name, statement, evidence, **extra):
        return new_record(
            "assessment", name, assertion=reference_to(statement), checker="person:reviewer",
            evidence=[reference_to(evidence)], rubric={"id": "statement-support", "version": "1"}, verdict="supported",
            checker_confidence=NOT_KNOWN, assessed_at=T1, coverage={"scope": "full", "items_checked": 1, "items_total": 1},
            **who, **extra)

    pages = [page("letter", letter), page("lease", lease), page("rules", rules)]
    said = [quote(f"said-{n}", pages[0], letter, n) for n in (0, 1)]
    shown = [quote(f"shown-{n}", pages[1], lease, n) for n in (0, 1)]
    checks = [check("check-0", said[0], shown[0], extensions={NOTE: {"text": note, "seen": [reference_to(pages[1])]}}),
              check("check-1", said[1], shown[1])]
    return [*pages, *said, *shown, *checks]


def actions(plan):
    return {s.reference["id"]: s.action for s in plan.steps}


def codes(error):
    return [(i.pointer, i.code) for i in error.exception.issues]


def grown(stored, built, **kwargs):
    """The stored records after a plan, without a store."""
    return [*stored, *plan_rebuild(stored, built, **kwargs).records]


FIRST = build()
# A quote of a page that is not there, with an extension that makes it depend on the rules page.
WITH_RULES = {**FIRST[5], "extensions": {NOTE: {"seen": [reference_to(FIRST[2])]}}}


class Plan(unittest.TestCase):
    def test_first_build_is_stored_as_it_is(self):
        plan = plan_rebuild([], FIRST)
        self.assertEqual({(s.action, s.changed, s.pins_only) for s in plan.steps}, {("new", (), False)})
        self.assertEqual(sorted(map(record_digest, plan.records)), sorted(map(record_digest, FIRST)))
        self.assertEqual(plan.absent, ())

    def test_unchanged_build_appends_nothing(self):
        plan = plan_rebuild(FIRST, build(at=T2, by="fixture:second"))
        self.assertEqual((set(actions(plan).values()), plan.records), ({"unchanged"}, ()))
        self.assertEqual([s.reference for s in plan.steps if s.reference["id"] == "lease"], [reference_to(FIRST[1])])
        self.assertEqual(plan.as_dict()["counts"], {"new": 0, "revised": 0, "unchanged": 9, "absent": 0, "unresolved": 0})

    def test_one_changed_page_takes_along_what_pins_it(self):
        plan = plan_rebuild(FIRST, build(lease=LEASE + " Pets are allowed.", at=T2, by="fixture:second"))
        steps = {s.reference["id"]: s for s in plan.steps}
        revised = {name for name, step in steps.items() if step.action == "revised"}
        self.assertEqual(revised, {"lease", "shown-0", "shown-1", "check-0", "check-1"})
        self.assertEqual([r["id"] for r in plan.records], [s.reference["id"] for s in plan.steps if s.action == "revised"])
        self.assertEqual((steps["lease"].changed, steps["lease"].pins_only), (("content",), False))
        self.assertEqual((steps["shown-0"].changed, steps["shown-0"].pins_only), (("resource",), True))
        self.assertEqual((steps["check-0"].changed, steps["check-0"].pins_only), (("evidence", "extensions"), True))
        self.assertEqual((steps["check-1"].changed, steps["check-1"].pins_only), (("evidence",), True))
        for body in plan.records:
            self.assertEqual((body["revision"], body["recorded_at"], body["recorded_by"]), (2, T2, "fixture:second"))
            before = next(r for r in FIRST if r["id"] == body["id"])
            self.assertEqual(body["predecessor"], reference_to(before))
            self.assertEqual(steps[body["id"]].reference, reference_to(body))
        after = [*FIRST, *plan.records]
        self.assertEqual([p.id for p in stale_pins(after) if p.revision == 2], [])
        self.assertTrue(verify_bundle(after).ok)
        self.assertEqual(plan_rebuild(after, build(lease=LEASE + " Pets are allowed.", at=T3)).records, ())

    def test_content_and_pin_changes_are_told_apart(self):
        plan = plan_rebuild(FIRST, build(lease=LEASE.replace("$900", "$950"), note="b", at=T2))
        steps = {s.reference["id"]: s for s in plan.steps}
        self.assertEqual((steps["shown-0"].changed, steps["shown-0"].pins_only), (("quote", "resource", "selector"), False))
        self.assertEqual((steps["check-0"].changed, steps["check-0"].pins_only), (("evidence", "extensions"), False))
        self.assertTrue(steps["check-1"].pins_only)

    def test_a_pin_to_another_record_is_a_change_of_content(self):
        built = build(at=T2)
        built[-1]["evidence"] = [reference_to(built[5])]  # shown-0 instead of shown-1
        step, = [s for s in plan_rebuild(FIRST, built).steps if s.action == "revised"]
        self.assertEqual((step.reference["id"], step.changed, step.pins_only), ("check-1", ("evidence",), False))

    def test_pins_in_a_tuple_move_like_pins_in_a_list(self):
        def noted(kind, **kwargs):
            built = build(**kwargs)
            built[-1]["extensions"] = {NOTE: {"seen": kind([{"page": kind([reference_to(built[2])])}])}}
            return built
        first = plan_rebuild([], noted(tuple)).records
        second = [*first, *plan_rebuild(first, noted(tuple, rules="Other rules.", at=T2)).records]
        self.assertEqual([r["id"] for r in second[9:]], ["rules", "check-1"])
        self.assertEqual(second[-1]["extensions"][NOTE]["seen"], [{"page": [reference_to(second[9])]}])
        for kind in (tuple, list):
            for built in (noted(kind, rules="Other rules.", at=T3), noted(kind, rules="Other rules.", at=T3)[::-1]):
                plan = plan_rebuild(second, built)
                self.assertEqual((plan.records, plan.unresolved), ((), ()))

    def test_extension_pins_that_lead_nowhere_are_listed(self):
        def without_rules(at):
            built = build(at=at)
            built[-1]["extensions"] = {NOTE: {"seen": [reference_to(built[2]), reference_to({**built[2], "id": "other"})]}}
            return [b for b in built if b["id"] != "rules"]
        plan = plan_rebuild(FIRST, without_rules(T2))
        step, = [s for s in plan.steps if s.action == "revised"]
        self.assertFalse(step.pins_only)
        at = "/extensions/org.example.note~1v1/seen"
        self.assertEqual([(p.id, p.revision, p.pointer, p.state, p.latest_revision) for p in plan.unresolved],
                         [("check-1", 2, f"{at}/0", "mismatch", 1), ("check-1", 2, f"{at}/1", "missing", None)])
        self.assertEqual(plan.as_dict()["counts"]["unresolved"], 2)
        self.assertEqual(plan.as_dict()["unresolved"][1]["pin"]["id"], "other")
        self.assertEqual([p for p in stale_pins([*FIRST, *plan.records]) if p.revision == 2], list(plan.unresolved))
        built = [*without_rules(T2), build(rules="Other rules.", at=T2, by="fixture:other")[2]]
        self.assertEqual([p.latest_revision for p in plan_rebuild(FIRST, built).unresolved], [2, None])  # the planned one
        again = plan_rebuild([*FIRST, *plan.records], without_rules(T3))
        self.assertEqual([(s.reference["revision"], s.pins_only) for s in again.steps if s.action == "revised"], [(3, False)])
        self.assertEqual(plan_rebuild(FIRST, build(lease=LEASE + " Pets are allowed.", at=T2)).unresolved, ())

    def test_a_pin_that_led_nowhere_before_is_not_a_change(self):
        def noted(**kwargs):
            built = build(**kwargs)
            elsewhere = {"record_type": "resource_snapshot", "id": "elsewhere", "revision": 1, "digest": "sha256:" + "1" * 64}
            built[-1]["extensions"] = {NOTE: {"seen": [elsewhere]}}  # kept in another store
            return built
        first = plan_rebuild([], noted()).records
        plan = plan_rebuild(first, noted(lease=LEASE + " Pets are allowed.", at=T2))
        self.assertEqual({s.reference["id"]: s.pins_only for s in plan.steps if s.action == "revised"},
                         {"lease": False, "shown-0": True, "shown-1": True, "check-0": True, "check-1": True})
        self.assertEqual([(p.id, p.state) for p in plan.unresolved], [("check-1", "missing")])

    def test_a_pin_to_a_planned_revision_does_not_depend_on_the_order(self):
        def noted(at=T1, rules=RULES, seen=None):
            built = build(rules=rules, at=at)
            built[-1]["extensions"] = {NOTE: {"seen": [seen or reference_to(built[2])]}}
            return built
        first = plan_rebuild([], noted()).records
        dry = plan_rebuild(first, noted(T2, "Other rules."))
        planned = next(s.reference for s in dry.steps if s.reference["id"] == "rules")
        built = noted(T2, "Other rules.", seen=planned)
        seen = set()
        for order in (built, built[::-1], built[-1:] + built[:-1]):
            plan = plan_rebuild(first, order)
            seen.add((tuple(sorted((s.reference["id"], s.action, s.pins_only) for s in plan.steps)), plan.unresolved,
                      tuple(sorted(record_digest(r) for r in plan.records))))
        (steps, unresolved, _), = seen
        self.assertEqual((unresolved, ("check-1", "revised", True) in steps), ((), True))
        # The same for a core pin: a quote that pins the revision of its page that the plan writes.
        dry = plan_rebuild(FIRST, build(lease=LEASE + " Pets are allowed.", at=T2))
        lease = next(s.reference for s in dry.steps if s.reference["id"] == "lease")
        built = build(lease=LEASE + " Pets are allowed.", at=T2)
        built[5] = {**built[5], "resource": lease}
        built[7] = {**built[7], "evidence": [reference_to(built[5])]}
        for order in (built, built[::-1], built[5:6] + built[:5] + built[6:]):  # the quote first
            plan = plan_rebuild(FIRST, order)
            self.assertEqual(sorted(record_digest(r) for r in plan.records), sorted(record_digest(r) for r in dry.records))
            written = {(r["record_type"], r["id"], r["revision"]) for r in FIRST}
            for body in plan.records:  # each record after what it pins, so that the store takes them
                self.assertLessEqual({(p["record_type"], p["id"], p["revision"]) for _, p in _references(body)}, written)
                written.add((body["record_type"], body["id"], body["revision"]))

    def test_the_latest_revision_of_a_lost_pin_is_a_whole_number(self):
        built = build()
        built[2] = {**built[2], "revision": 1.0}
        built[-1]["extensions"] = {NOTE: {"seen": [{**reference_to(built[2]), "revision": 1, "digest": "sha256:" + "0" * 64}]}}
        (pin,) = plan_rebuild([], built).unresolved
        self.assertIs(type(pin.latest_revision), int)
        self.assertEqual(json.dumps(plan_rebuild([], built).as_dict()["unresolved"][0]["latest"]["revision"]), "1")

    def test_compared_with_the_latest_revision(self):
        second = grown(FIRST, build(rules="Keep the stairs clean.", at=T2))
        plan = plan_rebuild(second, build(at=T3))
        self.assertEqual([(r["id"], r["revision"]) for r in plan.records], [("rules", 3)])
        self.assertEqual(plan.records[0]["content"], FIRST[2]["content"])
        self.assertEqual(plan.records[0]["predecessor"], reference_to(second[-1]))
        self.assertEqual(plan_rebuild(reversed(second), build(at=T3)), plan)

    def test_ignored_members(self):
        recaptured = [{**b, "captured_at": T2} if b["id"] == "rules" else b for b in build(at=T2)]
        self.assertEqual([r["id"] for r in plan_rebuild(FIRST, recaptured).records], ["rules"])
        names = ("recorded_by", "recorded_at", "captured_at")
        self.assertEqual(plan_rebuild(FIRST, recaptured, ignore=names).records, ())
        plan = plan_rebuild(FIRST, recaptured, ignore=["recorded_by", "captured_at"])
        self.assertEqual(len(plan.records), 9)
        self.assertEqual({s.changed for s in plan.steps if s.reference["id"] == "rules"}, {("recorded_at",)})
        # An ignored member still takes the built value when the record changes for another reason.
        renewed = [{**b, "captured_at": T2} if b["id"] == "rules" else b for b in build(rules="Other rules.", at=T2)]
        body = plan_rebuild(FIRST, renewed, ignore=names).records[0]
        self.assertEqual((body["captured_at"], body["recorded_at"]), (T2, T2))

    def test_ignore_is_checked(self):
        for names, expected in (
            ("recorded_at", [("/ignore", reasons.INVALID_TYPE)]),
            (None, [("/ignore", reasons.INVALID_TYPE)]),
            (["recorded_at", 3], [("/ignore/1", reasons.INVALID_TYPE)]),
            (["id", "schema", "record_type"], [(f"/ignore/{n}", reasons.INVALID_VALUE) for n in range(3)]),
        ):
            with self.subTest(names=names), self.assertRaises(RefusalError) as error:
                plan_rebuild(FIRST, FIRST, ignore=names)
            self.assertEqual(codes(error), expected)

    def test_true_is_not_one(self):
        def noted(value, at):
            return [{**FIRST[2], "recorded_at": at, "extensions": {NOTE: {"flag": value}}}]
        self.assertEqual(len(plan_rebuild(noted(True, T1), noted(1, T2)).records), 1)
        self.assertEqual(len(plan_rebuild(noted(1, T1), noted(1.0, T2)).records), 0)

    def test_members_that_come_and_go(self):
        noted = {**FIRST[2], "extensions": {NOTE: {"text": "x"}}}
        for before, after in ((FIRST[2], noted), (noted, FIRST[2])):
            step, = plan_rebuild([before], [after]).steps
            self.assertEqual((step.action, step.changed, step.pins_only), ("revised", ("extensions",), False))

    def test_absent_records_are_listed_not_removed(self):
        second = grown(FIRST, build(rules="Keep the stairs clean.", at=T2))
        fewer = [b for b in build(at=T3) if b["id"] not in ("rules", "check-1")]
        plan = plan_rebuild(second, fewer)
        self.assertEqual(plan.records, ())
        self.assertEqual([(p["id"], p["revision"]) for p in plan.absent], [("check-1", 1), ("rules", 2)])
        self.assertEqual(plan.absent[1], reference_to(second[-1]))

    def test_a_build_may_pin_records_that_are_only_stored(self):
        built = build(at=T2)
        later = [b for b in build(at=T2, note="b") if b["id"] == "check-0"]
        later[0] = json.loads(json.dumps(later[0]).replace(
            record_digest(built[1]), record_digest(FIRST[1])).replace(
            record_digest(built[3]), record_digest(FIRST[3])).replace(
            record_digest(built[5]), record_digest(FIRST[5])))
        plan = plan_rebuild(FIRST, later)
        self.assertEqual([(r["id"], r["revision"]) for r in plan.records], [("check-0", 2)])
        self.assertEqual(plan.records[0]["evidence"], [reference_to(FIRST[5])])

    def test_an_exact_pin_to_an_earlier_stored_revision_is_kept(self):
        second = grown(FIRST, build(lease=LEASE + " Pets are allowed.", at=T2))
        built = build(lease=LEASE + " Pets are allowed.", at=T3)
        built[-2]["extensions"][NOTE]["seen"] = [reference_to(FIRST[1])]
        plan = plan_rebuild(second, built)
        self.assertEqual([r["id"] for r in plan.records], ["check-0"])
        self.assertEqual(plan.records[0]["extensions"][NOTE]["seen"], [reference_to(FIRST[1])])

    def test_order_of_the_build_does_not_matter(self):
        built = build(lease=LEASE + " Pets are allowed.", at=T2)
        expected = {r["id"]: record_digest(r) for r in plan_rebuild(FIRST, built).records}
        for order in (list(reversed(built)), built[4:] + built[:4], built[-1:] + built[:-1]):
            plan = plan_rebuild(FIRST, order)
            self.assertEqual({r["id"]: record_digest(r) for r in plan.records}, expected)
            stored = {(r["record_type"], r["id"], r["revision"]) for r in FIRST}
            for body in plan.records:
                pins = [body["predecessor"], body.get("resource"), body.get("assertion"), *body.get("evidence", [])]
                self.assertLessEqual({(p["record_type"], p["id"], p["revision"]) for p in pins if p}, stored)
                stored.add((body["record_type"], body["id"], body["revision"]))

    def test_inputs_are_not_changed(self):
        built = build(lease=LEASE + " Pets are allowed.", at=T2)
        before = copy.deepcopy((FIRST, built))
        plan = plan_rebuild(FIRST, built)
        plan.records[0]["extensions"] = {"org.example.other/v1": {}}
        plan.steps[0].reference["id"] = "other"
        self.assertEqual((FIRST, built), before)

    def test_a_long_chain(self):
        def chain(at, text):
            bodies = [{**FIRST[2], "recorded_at": at, "content": snapshot_content(text.encode(), "text/plain")}]
            for n in range(1500):
                bodies.append({**FIRST[2], "id": f"copy-{n}", "recorded_at": at,
                               "extensions": {NOTE: {"of": reference_to(bodies[-1])}}})
            return bodies
        first = chain(T1, "one")
        self.assertEqual(plan_rebuild(first, reversed(chain(T2, "one"))).records, ())
        self.assertEqual(len(plan_rebuild(first, reversed(chain(T2, "two"))).records), 1501)

    def test_integral_floats_are_whole_numbers(self):
        built = build(lease=LEASE + " Pets are allowed.", at=T2)
        text = json.dumps(built).replace('"revision": 1,', '"revision": 1.0,')
        self.assertIn("1.0", text)
        self.assertEqual([record_digest(r) for r in plan_rebuild(FIRST, json.loads(text)).records],
                         [record_digest(r) for r in plan_rebuild(FIRST, built).records])

    def test_as_dict_is_json(self):
        plan = plan_rebuild(FIRST, build(lease=LEASE + " Pets are allowed.", at=T2)[:-1])
        shown = json.loads(json.dumps(plan.as_dict()))
        self.assertEqual(shown["counts"], {"new": 0, "revised": 4, "unchanged": 4, "absent": 1, "unresolved": 0})
        self.assertEqual(shown["steps"][0], plan.steps[0].as_dict())
        self.assertEqual({s["reference"]["id"]: s["pins_only"] for s in shown["steps"] if s["action"] == "revised"},
                         {"lease": False, "shown-0": True, "shown-1": True, "check-0": True})
        self.assertEqual((shown["absent"], shown["base"]), ([reference_to(FIRST[-1])], plan.base))


class Refusals(unittest.TestCase):
    def refused(self, stored, built, expected):
        with self.assertRaises(RefusalError) as error:
            plan_rebuild(stored, built)
        self.assertEqual(codes(error), expected)

    def test_only_first_revisions(self):
        second = revise(FIRST[2], data_origin="synthetic", recorded_by="fixture:desk", recorded_at=T2)
        self.refused(FIRST, [FIRST[0], second], [("/1/revision", reasons.NOT_A_FIRST_REVISION)])

    def test_invalid_and_conflicting_records(self):
        broken = {**FIRST[2], "language": 7}
        self.refused([], [FIRST[0], broken], [("/1/language", reasons.INVALID_TYPE)])
        self.refused([broken], [FIRST[0]], [("/stored/0/language", reasons.INVALID_TYPE)])
        self.refused([], [FIRST[2], {**FIRST[2], "language": "fr"}], [("", reasons.REVISION_CONFLICT)])

    def test_the_same_record_twice_counts_once(self):
        self.assertEqual(len(plan_rebuild([], [FIRST[2], copy.deepcopy(FIRST[2])]).records), 1)

    def test_earlier_than_the_stored_revision(self):
        second = grown(FIRST, build(rules="Keep the stairs clean.", at=T2))
        self.refused(second, build(), [("/2/recorded_at", reasons.RECORDED_BEFORE_PREDECESSOR)])
        self.assertEqual(len(plan_rebuild(second, build(at=T2)).records), 1)
        self.assertEqual(plan_rebuild(second, build(rules="Keep the stairs clean.")).records, ())

    def test_pins_that_cannot_be_followed(self):
        self.refused([], FIRST[3:4], [("/0/resource", reasons.UNRESOLVED_REFERENCE)])
        other = {**FIRST[3], "resource": {**FIRST[3]["resource"], "digest": "sha256:" + "0" * 64}}
        for bodies in ([FIRST[0], other], [other, FIRST[0]]):
            self.refused([], bodies, [(f"/{bodies.index(other)}/resource", reasons.REFERENCE_DIGEST_MISMATCH)])
        self.refused([], [WITH_RULES, FIRST[0], FIRST[2]], [("/0/resource", reasons.UNRESOLVED_REFERENCE)])  # written last
        self.refused(FIRST[:1], [{**other, "recorded_at": T2}], [("/0/resource", reasons.REFERENCE_DIGEST_MISMATCH)])

    def test_every_problem_is_listed(self):
        self.refused([], [FIRST[3], FIRST[5]], [("/0/resource", reasons.UNRESOLVED_REFERENCE),
                                              ("/1/resource", reasons.UNRESOLVED_REFERENCE)])


class Apply(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "store"
        RecordStore.create(self.path).close()
        with RecordStore(self.path, writer=True) as store:
            apply_rebuild(store, plan_rebuild(store, FIRST))

    def bytes_held(self):
        return {str(p.relative_to(self.path)): p.read_bytes() for p in sorted(self.path.rglob("*"))
                if p.is_file() and p.name != "writer.lock"}

    def test_rebuilds_into_one_store(self):
        before = self.bytes_held()
        with RecordStore(self.path, writer=True) as store:
            self.assertEqual(apply_rebuild(store, plan_rebuild(store, build(at=T2, by="fixture:second"))), ())
        self.assertEqual(self.bytes_held(), before)
        with RecordStore(self.path, writer=True) as store:
            written = apply_rebuild(store, plan_rebuild(store, build(lease=LEASE + " Pets are allowed.", at=T3)))
            self.assertEqual([(e.id, e.revision, e.appended) for e in written][0], ("lease", 2, True))
            self.assertEqual(len(written), 5)
        with RecordStore(self.path) as store:
            self.assertTrue(store.verify().ok)
            self.assertEqual(len(store.entries()), 14)

    def test_a_refused_record_leaves_the_store_as_it_was(self):
        before = self.bytes_held()
        with RecordStore(self.path, writer=True) as store:
            plan = plan_rebuild(store, build(lease=LEASE + " Pets are allowed.", at=T2))
            plan.records[-1]["verdict"] = "perhaps"
            with self.assertRaises(RefusalError) as error:
                apply_rebuild(store, plan)
            self.assertEqual(codes(error), [("/4/verdict", reasons.INVALID_VALUE)])
        self.assertEqual(self.bytes_held(), before)

    def test_profiles_are_checked_before_writing(self):
        before = self.bytes_held()
        built = build(rules="Other rules.", at=T2)
        built[2]["extensions"] = {"org.comuvia.dependencies/v1": {"origin": "perhaps"}}
        with RecordStore(self.path, writer=True) as store:
            plan = plan_rebuild(store, built)
            with self.assertRaises(RefusalError):
                apply_rebuild(store, plan, check_profiles=True)
            self.assertEqual(self.bytes_held(), before)
            self.assertEqual(len(apply_rebuild(store, plan)), 1)

    def test_a_store_that_changed_is_refused(self):
        with RecordStore(self.path, writer=True) as store:
            plan = plan_rebuild(store, build(lease=LEASE + " Pets are allowed.", at=T2))
            unrelated = {**FIRST[2], "id": "other"}
            store.append(unrelated)
            before = self.bytes_held()
            with self.assertRaises(RefusalError) as error:
                apply_rebuild(store, plan)
            self.assertEqual(codes(error), [("", reasons.STORE_CHANGED)])
            self.assertEqual(self.bytes_held(), before)
            self.assertEqual(len(apply_rebuild(store, plan_rebuild(store, build(at=T2)))), 0)

    def test_another_revision_under_a_planned_name_is_refused(self):
        with RecordStore(self.path, writer=True) as store:
            plan = plan_rebuild(store, build(rules="Keep the stairs clean.", at=T2))
            store.append(plan_rebuild(store, build(rules="Use the lift.", at=T2)).records[0])
            with self.assertRaises(RefusalError) as error:
                apply_rebuild(store, plan)
            self.assertEqual(codes(error), [("", reasons.STORE_CHANGED)])

    def test_an_interrupted_run_is_finished(self):
        with RecordStore(self.path, writer=True) as store:
            plan = plan_rebuild(store, build(lease=LEASE + " Pets are allowed.", at=T2))
            for body in plan.records[:2]:
                store.append(body)
            self.assertEqual([e.appended for e in apply_rebuild(store, plan)], [False, False, True, True, True])
            self.assertEqual([e.appended for e in apply_rebuild(store, plan)], [False] * 5)
            self.assertEqual(len(store.entries()), 14)
        # Planning again after an interruption works as well.
        other = build(lease=LEASE + " No smoking.", at=T3)
        with RecordStore(self.path, writer=True) as store:
            for body in plan_rebuild(store, other).records[:2]:
                store.append(body)
            self.assertEqual(len(apply_rebuild(store, plan_rebuild(store, other))), 3)
            self.assertTrue(store.verify().ok)

    def test_plan_from_records_or_from_the_store(self):
        built = build(lease=LEASE + " Pets are allowed.", at=T2)
        with RecordStore(self.path) as store:
            from_store = plan_rebuild(store, built)
            self.assertEqual(from_store, plan_rebuild(reversed(store.records()), built))
            with self.assertRaises(RefusalError) as error:
                apply_rebuild(store, from_store)
            self.assertEqual(codes(error), [("", reasons.READ_ONLY_STORE)])

    def test_a_missing_body_is_refused(self):
        with RecordStore(self.path) as store:
            (self.path / "records" / f"{record_digest(FIRST[2])[7:]}.json").unlink()
            with self.assertRaises(RefusalError) as error:
                plan_rebuild(store, FIRST)
        self.assertEqual(codes(error), [("", reasons.MISSING_BODY)])

    def test_a_damaged_index_line_is_refused(self):
        index = self.path / "index.jsonl"
        lines = index.read_bytes().splitlines(keepends=True)
        index.write_bytes(b"".join([*lines[:2], lines[2].replace(b"}", b""), *lines[3:]]))
        for writer in (True, False):
            with RecordStore(self.path, writer=writer) as store, self.assertRaises(RefusalError) as error:
                plan_rebuild(store, FIRST)
            self.assertEqual(codes(error), [("index.jsonl:3", reasons.INDEX_ENTRY_INVALID)], writer)

    def test_apply_refuses_a_damaged_index_too(self):
        index = self.path / "index.jsonl"
        lines = index.read_bytes().splitlines(keepends=True)
        index.write_bytes(b"".join([*lines[:-1], lines[-1].replace(b"}", b"")]))  # the last record, check-1
        with RecordStore(self.path, writer=True) as store:
            plan = plan_rebuild(store.records(), FIRST)  # the store's reader leaves the damaged line out
            self.assertEqual([s.action for s in plan.steps].count("new"), 1)
            with self.assertRaises(RefusalError) as error:
                apply_rebuild(store, plan)
        self.assertEqual(codes(error), [(f"index.jsonl:{len(lines)}", reasons.INDEX_ENTRY_INVALID)])
        self.assertEqual(index.read_bytes().count(b"\n"), len(lines))

    def test_a_torn_index_is_repaired_and_the_plan_finished(self):
        with RecordStore(self.path, writer=True) as store:
            plan = plan_rebuild(store, build(lease=LEASE + " Pets are allowed.", at=T2))
            for body in plan.records[:2]:
                store.append(body)
        index = self.path / "index.jsonl"
        index.write_bytes(index.read_bytes()[:-9])
        with RecordStore(self.path, writer=True) as store:
            with self.assertRaises(RefusalError) as error:
                apply_rebuild(store, plan)
            self.assertEqual(codes(error), [("", reasons.INDEX_TORN)])
            with self.assertRaises(RefusalError) as error:
                store.append(plan.records[1])
            self.assertEqual(codes(error), [("", reasons.INDEX_TORN)])
            store.truncate_torn_tail()
            self.assertEqual([e.appended for e in apply_rebuild(store, plan)], [False, True, True, True, True])
            self.assertTrue(store.verify().ok)

    def test_random_edits_always_converge(self):
        texts = {"letter": (LETTER, LETTER + " Thank you."), "lease": (LEASE, LEASE.replace("$900", "$950")),
                 "rules": (RULES, "No rules.")}
        seen = 0
        for number, choice in enumerate(itertools.product((0, 1), repeat=3)):
            at = f"2030-06-{number + 1:02d}T09:00:00Z"
            built = build(**{name: texts[name][pick] for name, pick in zip(texts, choice, strict=True)}, at=at)
            with RecordStore(self.path, writer=True) as store:
                seen += len(apply_rebuild(store, plan_rebuild(store, built)))
                current = {name: body for (_, name), body in store.latest().items()}
                for body in built:
                    for member in ("content", "quote", "selector", "verdict"):
                        self.assertEqual(current[body["id"]].get(member), body.get(member))
                newest = list(current.values())
                self.assertEqual(stale_pins(newest), [])
                self.assertTrue(store.verify().ok)
                self.assertEqual(plan_rebuild(store, built).records, ())
        self.assertGreater(seen, 20)


class Payloads(unittest.TestCase):
    def test_pins_inside_bytes_are_not_rewritten(self):
        listing = canonicalize({"page": reference_to(FIRST[2])})
        holder = {**FIRST[2], "id": "listing", "content": snapshot_content(listing, "application/json")}
        rebuilt = build(at=T2)
        held = canonicalize({"page": reference_to(rebuilt[2])})
        plan = plan_rebuild([*FIRST, holder], [*rebuilt, {**holder, "content": snapshot_content(held, "application/json")}])
        self.assertEqual([r["id"] for r in plan.records], ["listing"])

    def test_unretained_content_is_compared_like_any_other(self):
        gone = unretained_content("text/plain", byte_length=NOT_KNOWN, digest=NOT_KNOWN)
        withdrawn = {**FIRST[2], "recorded_at": T2, "captured_assets": [], "not_captured": ["text"], "content": gone}
        step, = plan_rebuild(FIRST, [withdrawn]).steps
        self.assertEqual((step.action, step.changed), ("revised", ("captured_assets", "content", "not_captured")))


if __name__ == "__main__":
    unittest.main()
