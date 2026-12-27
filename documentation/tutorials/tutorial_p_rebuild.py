"""Tutorial P: rebuilding into the same store, and calculations that can be re-run.

Runs offline against an installed comuvia wheel and the example module ``calculation_example``
next to this script. The sources are written below, so it needs no fixture:

    python tutorial_p_rebuild.py --work <empty directory>
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

import comuvia
from comuvia.profiles import claim_support

sys.path.insert(0, str(Path(__file__).resolve().parent))  # the helper; package_smoke runs this with -I
import calculation_example as calc  # noqa: E402

CLUB = {"name": "Elm Corner Garden Club (fictional)", "basis": "document_text"}
MEMBER = {"name": "A member (fictional)", "basis": "document_text"}
NOT_STATED = {"unknown": "not_stated"}
TEXT, JSON = "text/plain; charset=utf-8", "application/json"
RUN_FIELDS = ("recorded_by", "recorded_at", "assessed_at")  # they say when and by whom the script ran

SOURCES = {
    "letter": (
        "The season lasted 92 days. I made 3 payments. I paid $149.50 in total. "
        "The fee rose by $12.50. That is 136.79 euros."),
    "agreement-2031": (
        "The season starts on 1 April 2031 and ends on 2 July 2031. The fee for the 2031 season is $149.50. "
        "The club counts 0.915 euros for one dollar."),
    "agreement-2030": "The fee for the 2030 season is $137.00.",
    "payments": json.dumps({"payments": [
        {"on": "2031-04-01", "amount": "50.00"},
        {"on": "2031-05-01", "amount": "50.00"},
        {"on": "2031-06-02", "amount": "49.50"},
    ]}),
}


def check(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"TUTORIAL P CHECK FAILED: {message}")


def build(sources: dict[str, str], *, at: str, by: str) -> list[dict]:
    """Every record, made from the sources, as if the store were empty."""
    who = {"data_origin": "synthetic", "recorded_by": by, "recorded_at": at}
    pages = {
        name: comuvia.new_record(
            "resource_snapshot", name, resource_type="document_page", locator=f"https://example.org/{name}", language="en",
            source_version=NOT_STATED, source_published_at=NOT_STATED, captured_at="2031-08-01T08:00:00Z",
            captured_assets=["text"], not_captured=[],
            content=comuvia.snapshot_content(text.encode("utf-8"), JSON if name == "payments" else TEXT), **who)
        for name, text in sources.items()
    }

    def quote(name, page, exact, writer, **support):
        return comuvia.new_record(
            "source_assertion", name, resource=comuvia.reference_to(pages[page]), attributed_to=writer,
            quote={"exact": exact, "verbatim": True, "language": "en", "translation": None},
            selector=comuvia.locate_quote(exact, sources[page], context_chars=0), assertion_kind="factual_claim",
            stated_probability=None, extensions={claim_support.NAMESPACE: support}, **who)

    def labelled(label, kind, value, text, unit=None):
        return {"label": label, "kind": kind, "value": value, "text": text, **({"unit": unit} if unit else {})}

    season = quote("agreed-season", "agreement-2031", "The season starts on 1 April 2031 and ends on 2 July 2031.", CLUB, facts=[
        labelled("first_day", "date", "2031-04-01", "1 April 2031"), labelled("last_day", "date", "2031-07-02", "2 July 2031")])
    fee = quote("agreed-fee", "agreement-2031", "The fee for the 2031 season is $149.50.", CLUB, facts=[
        labelled("fee", "amount", "149.50", "$149.50", "USD")])
    rate = quote("agreed-rate", "agreement-2031", "The club counts 0.915 euros for one dollar.", CLUB, facts=[
        labelled("rate", "number", "0.915", "0.915", "EUR per USD")])
    earlier = quote("agreed-fee-2030", "agreement-2030", "The fee for the 2030 season is $137.00.", CLUB, facts=[
        labelled("fee", "amount", "137.00", "$137.00", "USD")])
    records = [*pages.values(), season, fee, rate, earlier]

    paid = [calc.value_at(pages["payments"], f"/payments/{n}/amount")
            for n in range(len(json.loads(sources["payments"])["payments"]))]
    cent = {"places": 2, "mode": "half_up"}
    for name, exact, stated, operation, inputs, rounding, evidence in (
        ("days", "The season lasted 92 days.", labelled("season_days", "number", "92", "92", "day"),
         "days_between", [calc.fact(season, "first_day"), calc.fact(season, "last_day")], None, [season]),
        ("count", "I made 3 payments.", labelled("payment_count", "number", "3", "3"),
         "count", paid, None, [pages["payments"]]),
        ("total", "I paid $149.50 in total.", labelled("paid_total", "amount", "149.50", "$149.50", "USD"),
         "sum", paid, None, [pages["payments"]]),
        ("rise", "The fee rose by $12.50.", labelled("fee_rise", "amount", "12.50", "$12.50", "USD"),
         "difference", [calc.fact(fee, "fee"), calc.fact(earlier, "fee")], None, [fee, earlier]),
        ("euros", "That is 136.79 euros.", labelled("paid_euros", "amount", "136.79", "136.79", "EUR"),
         "product", [calc.fact(fee, "fee"), calc.fact(rate, "rate")], cent, [fee, rate]),
    ):
        statement = quote(f"says-{name}", "letter", exact, MEMBER, basis="calculation", facts=[stated])
        records += [statement, comuvia.new_record(
            "assessment", f"check-{name}", assertion=comuvia.reference_to(statement), checker="person:example-treasurer",
            evidence=[comuvia.reference_to(e) for e in evidence], rubric={"id": "statement-against-record", "version": "1"},
            verdict="supported", checker_confidence=NOT_STATED, assessed_at=at,
            coverage={"scope": "full", "items_checked": 1, "items_total": 1},
            extensions={calc.NAMESPACE: {"operation": operation, "inputs": inputs, "rounding": rounding,
                                         "result": stated["value"], "result_fact": stated["label"]}}, **who)]
    return records


def held_bytes(folder: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file() and p.name != "writer.lock"}


def refusal(action) -> list[tuple[str, str]]:
    try:
        action()
    except comuvia.RefusalError as error:
        return [(issue.pointer, issue.code) for issue in error.issues]
    raise SystemExit("TUTORIAL P CHECK FAILED: expected a refusal")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fixtures", help="not used; accepted so that all tutorials take the same arguments")
    parser.add_argument("--work", required=True, help="an empty working directory")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    folder = work / "store"
    comuvia.RecordStore.create(folder).close()
    kept: dict[str, bytes] = {}  # every page text ever used, by digest; the store holds records, not pages
    runs = []

    def run(sources: dict[str, str], *, at: str, by: str) -> comuvia.RebuildPlan:
        """One run of the script: build, plan, write."""
        kept.update({comuvia.content_digest(t.encode("utf-8")): t.encode("utf-8") for t in sources.values()})
        with comuvia.RecordStore(folder, writer=True) as store:
            plan = comuvia.plan_rebuild(store, build(sources, at=at, by=by), ignore=RUN_FIELDS)
            written = comuvia.apply_rebuild(store, plan)
        check(len(written) == len(plan.records), "everything planned was written")
        runs.append(plan.as_dict()["counts"])
        return plan

    def current() -> tuple[list[dict], dict, dict]:
        """All records, the latest checks and the page bytes by record."""
        with comuvia.RecordStore(folder) as store:
            records, latest = store.records(), store.latest()
        checks = {body["id"]: body for (kind, _), body in latest.items() if kind == "assessment"}
        contents = {(b["record_type"], b["id"], b["revision"]): kept[b["content"]["digest"]] for b in records if "content" in b}
        return records, checks, contents

    def states() -> dict[str, str]:
        records, checks, contents = current()
        return {name: calc.rerun(records, body, contents)["state"] for name, body in sorted(checks.items())}

    # 1. The first run fills an empty store, and every calculation can be done again.
    run(SOURCES, at="2031-08-01T09:00:00Z", by="script:first-run")
    check(runs[-1] == {"new": 18, "revised": 0, "unchanged": 0, "absent": 0, "unresolved": 0}, f"first run {runs[-1]}")
    records, checks, contents = current()
    check(comuvia.verify_bundle(records, contents=contents).ok, "the bundle verifies")
    check(set(states().values()) == {"match"}, f"calculations {states()}")
    warned = {(i.record, i.code) for i in claim_support.check_claim_support(records)}
    check(warned == {(f"assessment/{name}/r1", "fact_not_in_evidence") for name in checks},
          "no evidence gives a calculated number, and the profile says so")

    # 2. The same sources a day later: nothing to write.
    before = held_bytes(folder)
    run(SOURCES, at="2031-08-02T09:00:00Z", by="script:second-run")
    check(runs[-1] == {"new": 0, "revised": 0, "unchanged": 18, "absent": 0, "unresolved": 0}, f"second run {runs[-1]}")
    check(held_bytes(folder) == before, "no byte of the store changed")
    with comuvia.RecordStore(folder) as store:
        default = comuvia.plan_rebuild(store, build(SOURCES, at="2031-08-02T09:00:00Z", by="script:second-run"))
    check({s.changed for s in default.steps if s.action == "revised"} == {("assessed_at",)} and len(default.records) == 5,
          "without naming assessed_at, every check looks new")

    # 3. One page gets another line. That page and what pins it are written, and nothing else.
    longer = {**SOURCES, "agreement-2031": SOURCES["agreement-2031"] + " Dogs must be kept on a lead."}
    plan = run(longer, at="2031-08-03T09:00:00Z", by="script:third-run")
    check(runs[-1] == {"new": 0, "revised": 7, "unchanged": 11, "absent": 0, "unresolved": 0}, f"third run {runs[-1]}")
    revised = {s.reference["id"]: s.pins_only for s in plan.steps if s.action == "revised"}
    check(revised == {"agreement-2031": False, "agreed-season": True, "agreed-fee": True, "agreed-rate": True,
                      "check-days": True, "check-rise": True, "check-euros": True}, f"revised {revised}")
    check(set(states().values()) == {"match"}, "the calculations moved with their inputs")

    # 4. A payment was entered wrongly. The calculation that rests on it no longer matches.
    corrected = {**longer, "payments": longer["payments"].replace("49.50", "45.90")}
    run(corrected, at="2031-08-04T09:00:00Z", by="script:fourth-run")
    check(runs[-1] == {"new": 0, "revised": 3, "unchanged": 15, "absent": 0, "unresolved": 0}, f"fourth run {runs[-1]}")
    fourth = states()
    check(fourth == {"check-count": "match", "check-days": "match", "check-euros": "match", "check-rise": "match",
                     "check-total": "mismatch"}, f"after the correction {fourth}")
    records, checks, contents = current()
    total = calc.rerun(records, checks["check-total"], contents)
    check(total["reasons"] == ["the result is 145.90, not 149.50", "the statement says 149.50, not 145.90"], total["reasons"])
    check(comuvia.verify_bundle(records, contents=contents).ok and len(records) == 28, "the history is one valid bundle")

    # 5. A refused record: nothing is written, whether the plan or the store refuses it.
    before = held_bytes(folder)
    late = build({**corrected, "agreement-2030": "The fee for the 2030 season is $137.00. Thank you."},
                 at="2031-08-05T09:00:00Z", by="script:fifth-run")
    without_page = [b for b in late if b["id"] != "agreement-2030"]
    with comuvia.RecordStore(folder, writer=True) as store:
        check(refusal(lambda: comuvia.plan_rebuild(store, without_page, ignore=RUN_FIELDS))
              == [("/6/resource", "reference_digest_mismatch")], "a quote of a page that the build left out")
        plan = comuvia.plan_rebuild(store, late, ignore=RUN_FIELDS)
        plan.records[-1]["verdict"] = "perhaps"
        check(refusal(lambda: comuvia.apply_rebuild(store, plan)) == [("/2/verdict", "invalid_value")], "one bad record")
    check(held_bytes(folder) == before, "no byte of the store changed")

    # 6. What the calculation sample refuses to calculate.
    reasons = {}
    for name, change in (
        ("no such value", lambda c: c["inputs"][0].update(json_pointer="/payments/7/amount")),
        ("the same payment twice", lambda c: c["inputs"].append(c["inputs"][0])),
        ("not in the evidence", lambda c: c["inputs"][0].update(pin=comuvia.reference_to(records[0]))),
        ("a date among amounts", lambda c: c["inputs"][0].update(json_pointer="/payments/0/on")),
        ("unknown operation", lambda c: c.update(operation="average")),
        ("unknown rounding", lambda c: c.update(rounding={"places": 2, "mode": "up"})),
    ):
        changed = copy.deepcopy(checks["check-total"])
        change(changed["extensions"][calc.NAMESPACE])
        report = calc.rerun(records, changed, contents)
        check(report["state"] == "unavailable" and len(report["reasons"]) == 1, f"{name}: {report}")
        reasons[name] = report["reasons"][0]
    check(calc.rerun(records, checks["check-total"])["state"] == "unavailable", "without the bytes nothing is calculated")

    # 7. A right number with a wrong unit is not a match.
    for name, label, unit in (("rise", "fee_rise", "EUR"), ("days", "season_days", "week")):
        statement = copy.deepcopy(next(b for b in records if b["id"] == f"says-{name}"))
        statement["extensions"][claim_support.NAMESPACE]["facts"][0]["unit"] = unit
        other = {**checks[f"check-{name}"], "assertion": comuvia.reference_to(statement)}
        report = calc.rerun([*(b for b in records if b["id"] != statement["id"]), statement], other, contents)
        check(report["state"] == "mismatch" and len(report["reasons"]) == 1 and unit in report["reasons"][0], f"{label}: {report}")
        # A statement that names no unit is compared by its number alone.
        fact = statement["extensions"][claim_support.NAMESPACE]["facts"][0]
        fact.pop("unit")
        fact["kind"] = "number"
        other = {**checks[f"check-{name}"], "assertion": comuvia.reference_to(statement)}
        report = calc.rerun([*(b for b in records if b["id"] != statement["id"]), statement], other, contents)
        check(report["state"] == "match", f"{label} without a unit: {report}")

    summary = {"tutorial": "P", "runs": runs, "stored_records": len(records), "after_the_correction": fourth,
               "refused_calculations": reasons}
    print(json.dumps(summary) if args.json else json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
