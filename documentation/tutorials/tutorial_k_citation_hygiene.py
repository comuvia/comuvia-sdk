"""Tutorial K: citation hygiene and deliverable selectors.

Runs offline against an installed comuvia wheel (no tutorial helper modules) and the
repository fixtures:

    python tutorial_k_citation_hygiene.py --fixtures <repo>/fixtures/synthetic --work <empty directory>
"""

from __future__ import annotations

import argparse
import copy
import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

import comuvia
from comuvia.cli import main as cli_main
from comuvia.profiles import citation_hygiene as ch
from comuvia.profiles import dependencies as dp

HYG = ch.NAMESPACE


def check(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"TUTORIAL K CHECK FAILED: {message}")


def load_fixture(fixture: Path) -> tuple[list[dict], dict[tuple, bytes]]:
    records = [comuvia.load_record(p.read_bytes()) for p in sorted((fixture / "records").glob("*.json"))]
    by_digest: dict[str, bytes] = {}
    for sub in ("source", "artifacts"):
        for path in sorted((fixture / sub).iterdir()):
            raw = path.read_bytes()
            by_digest[comuvia.content_digest(raw)] = raw
    contents = {
        dp.key_of(b): by_digest[b["content"]["digest"]]
        for b in records
        if isinstance(b.get("content", {}).get("digest"), str) and b["content"]["digest"] in by_digest
    }
    return records, contents


def rows(records, contents, tiers, **kwargs) -> list[dict]:
    return [
        {"record": f.record, "pointer": f.pointer, "code": f.code, "severity": f.severity, "canonical_url": f.canonical_url}
        for f in ch.check_citation_hygiene(records, contents=contents, domain_tiers=tiers, **kwargs)
    ]


def by_id(records: list[dict], rec_id: str, revision: int = 1) -> dict:
    return next(b for b in records if b["id"] == rec_id and b["revision"] == revision)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fixtures", required=True, help="path to fixtures/synthetic")
    parser.add_argument("--work", required=True, help="an empty working directory")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    fixture = Path(args.fixtures) / "citation-hygiene-and-selectors"
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    expected = json.loads((fixture / "expected.json").read_bytes())["citation_hygiene"]
    tiers = expected["domain_tiers"]
    records, contents = load_fixture(fixture)

    # 1. Inspecting a URL offline. Nothing is fetched.
    leak_value = ch.REFERRAL_VALUES[0]
    info = ch.inspect_url(f"https://filings.example.org/calder/q4.txt?id=7&utm_source={leak_value}#table-2")
    check(info["llm_referral_leak"] and info["referral_parameters"] == ["utm_source"], "referral parameter detected")
    check(info["canonical_url"] == "https://filings.example.org/calder/q4.txt?id=7#table-2", "only the referral pair is dropped")
    check(not ch.inspect_url("https://filings.example.org/q4.txt?utm_source=newsletter")["llm_referral_leak"],
          "a value outside REFERRAL_VALUES is not a leak")
    share = ch.inspect_url("https://" + ch.CHAT_SHARE_ENTRIES[0] + "/synthetic-0001")
    check(share["chat_share_wrapper"] and share["canonical_url"] == "", "a chat-share link has no strippable target")
    check(ch.inspect_url("https://filings.example.org/")["bare_homepage"], "bare homepage")
    check(not ch.inspect_url("https://filings.example.org/calder/q4.txt")["bare_homepage"], "a specific path is not bare")
    check(sorted(ch.BUILTIN_DOMAIN_TIERS) == [".europa.eu", ".gc.ca", ".gov", ".gov.au", ".gov.uk", ".mil"],
          "the built-in table holds only public-sector suffixes")
    check(ch.inspect_url("https://stats.example.gov/t")["authority_tier"] == "primary_official", "built-in suffix")
    check(ch.inspect_url("https://posts.example.net/a")["authority_tier"] == "general_web", "default tier")
    caller = ch.inspect_url("https://posts.example.net/a", domain_tiers=tiers)
    check((caller["authority_tier"], caller["tier_source"]) == ("unverified_ugc", "caller"), "caller tier")

    # 2. The fixture's hygiene report and whole-bundle verification.
    baseline = rows(records, contents, tiers)
    check(baseline == expected["findings"], "hygiene findings match expected.json")
    check([(r["code"], r["severity"]) for r in baseline] == [("unverified_upstream", "warning")],
          "one disclosed upstream warning")
    report = comuvia.verify_bundle(records, contents=contents, domain_tiers=tiers)
    check(report.ok and report.hygiene_checked, "verify_bundle passes; warnings are not issues")

    # 3. Rules on claims: tier, homepage, retention and verbatim quotes, each from one change.
    filing = by_id(records, "src-calder-filing")
    memo = by_id(records, "memo-calder-advisory")
    article = by_id(records, "src-calder-news-article")

    def with_filing_locator(locator: str) -> tuple[list[dict], dict]:
        """Revise the filing's locator, then repin the assertion and the memo that cite it."""
        moved = comuvia.revise(filing, data_origin="synthetic", recorded_by="fixture:synthetic-recorder",
                               recorded_at="2027-01-12T10:00:00Z", locator=locator)
        rest = [b for b in records if b["id"] not in ("src-calder-filing", "asr-calder-revenue", "memo-calder-advisory")]
        asr = comuvia.revise(by_id(records, "asr-calder-revenue"), data_origin="synthetic",
                             recorded_by="fixture:synthetic-recorder", recorded_at="2027-01-12T10:01:00Z",
                             repin=[(filing, moved)])
        new_memo = comuvia.revise(memo, data_origin="synthetic", recorded_by="fixture:synthetic-recorder",
                                  recorded_at="2027-01-12T10:02:00Z",
                                  repin=[(filing, moved), (by_id(records, "asr-calder-revenue"), asr)])
        changed = [*rest, moved, asr, new_memo]
        stale = [p for p in comuvia.stale_pins(changed) if p.pin["id"] in ("src-calder-filing", "asr-calder-revenue")]
        check(stale == [], "no stale pins to the filing or its assertion after repinning")
        return changed, {**contents, dp.key_of(moved): contents[dp.key_of(filing)],
                         dp.key_of(new_memo): contents[dp.key_of(memo)]}

    def new_codes(changed_records, changed_contents=None) -> set[str]:
        seen = {tuple(r.values()) for r in baseline}
        return {r["code"] for r in rows(changed_records, changed_contents or contents, tiers) if tuple(r.values()) not in seen}

    for locator, code in (
        (f"https://filings.example.org/calder/fy2026-annual-excerpt.txt?utm_source={leak_value}", "llm_referral_leak"),
        ("https://" + ch.CHAT_SHARE_ENTRIES[0] + "/synthetic-0001", "chat_share_wrapper_url"),
        ("https://posts.example.net/calder/fy2026-filing-copy.txt", "authority_tier_mismatch"),
        ("https://filings.example.org/", "bare_homepage_citation"),
    ):
        check(new_codes(*with_filing_locator(locator)) == {code}, f"{code} from one locator change")

    unretained = copy.deepcopy(memo)
    unretained["extensions"][HYG]["citations"][0] = {"pin": comuvia.reference_to(article)}
    swapped = [b for b in records if b is not memo] + [unretained]
    check(new_codes(swapped, {**contents, dp.key_of(unretained): contents[dp.key_of(memo)]}) == {"unretained_primary_claim"},
          "an unretained article cannot support a quantitative claim")
    loose = rows(swapped, contents, tiers, strict=False)
    check(("unretained_primary_claim", "warning") in {(r["code"], r["severity"]) for r in loose}, "strict=False warns")

    altered = copy.deepcopy(memo)
    altered["extensions"][HYG]["citations"][2]["selector"]["quote"]["exact"] = "operating margin fell to 18.2% in FY2026."
    check(new_codes([b for b in records if b is not memo] + [altered]) == {"verbatim_quote_mismatch"},
          "a two-word change to a slide quote is caught against the verified deck bytes")

    # 4. A cited upstream source that was not analysed (Amendment A2).
    asr = by_id(records, "asr-calder-desk-volumes")
    card = by_id(records, "card-calder-volumes")
    entry = asr["extensions"][HYG]["cites"][0]
    check(entry["identification"]["method"] == "link_in_source" and entry["identification"]["confidence"] == "exact",
          "the analyst's link identifies the article exactly")
    check(article["locator"] in entry["selector"]["exact"], "exact confidence needs the locator verbatim in the quote")
    check(entry["analysis"]["status"] == "not_analysed" and entry["analysis"]["reason"] == "terms_restrict_automated_use",
          "the article was not analysed, for a recorded reason")
    check(article["content"]["retained"] is False and article["content"]["digest"] == {"unknown": "not_retrieved"},
          "the article is a reference-only snapshot")

    undisclosed = copy.deepcopy(card)
    undisclosed["extensions"][HYG]["citations"][0]["upstream_disclosed"] = False
    others = [b for b in records if b is not card]
    found = {(r["code"], r["severity"]) for r in rows(others + [undisclosed], contents, tiers)}
    check(found == {("unverified_upstream", "error")}, "undisclosed quantitative claim on an unanalysed upstream is an error")

    reviewed_asr = copy.deepcopy(asr)
    reviewed_asr["extensions"][HYG]["cites"][0]["analysis"] = {
        "status": "human_reviewed", "reason": "terms_restrict_automated_use",
        "review": {"reviewer_role": "desk_editor", "reviewed_at": "2027-01-11T15:00:00Z", "finding": "consistent"},
    }
    reviewed_card = copy.deepcopy(card)
    reviewed_card["extensions"][HYG]["citations"][0]["pin"] = comuvia.reference_to(reviewed_asr)
    reviewed = [b for b in records if b is not card and b is not asr] + [reviewed_asr, reviewed_card]
    check(rows(reviewed, contents, tiers) == [], "a person's consistent reading clears the finding")

    excerpt_asr = copy.deepcopy(asr)
    excerpt_asr["extensions"][HYG]["excerpt_of_upstream"] = True
    excerpt_card = copy.deepcopy(card)
    excerpt_card["extensions"][HYG]["citations"][0]["pin"] = comuvia.reference_to(excerpt_asr)
    excerpt = [b for b in records if b is not card and b is not asr] + [excerpt_asr, excerpt_card]
    check("upstream_excerpt_as_support" in {r["code"] for r in rows(excerpt, contents, tiers)},
          "reproduced upstream text is not the analyst's support")

    # 5. Deliverable selectors (org.comuvia.dependencies/v3).
    check(comuvia.parse_a1_range("C14:F14") == ((3, 14), (6, 14)), "A1 range parsed")
    try:
        comuvia.table_cell_selector("P&L", "F14:C14")
    except comuvia.RefusalError as error:
        check([(i.pointer, i.code) for i in error.issues] == [("/range", "invalid_selector")], "reversed range refused")
    else:
        check(False, "reversed range refused")
    edges = memo["extensions"][dp.NAMESPACE_V3]["depends_on"]
    check(edges[0]["selection"] == comuvia.table_cell_selector("P&L", "C14:F14", header="Operating margin (%)"),
          "the memo's table_cell edge is what the builder makes")
    check(edges[1]["selection"]["kind"] == "document_span" and edges[1]["selection"]["block_id"] == "slide-4-shape-2",
          "the memo's document_span edge")
    check(dp.check_bundle(records, contents) == [], "dependencies/v3 bundle check passes")
    model_r2 = by_id(records, "src-calder-model", 2)
    impact = dp.impact(records, model_r2, contents=contents)
    statuses = {
        f"{r['record']['record_type']}/{r['record']['id']}/r{r['record']['revision']}":
            {k: r[k] for k in ("status", "selection_status") if k in r}
        for r in impact["records"]
    }
    check(impact["profile"] == dp.NAMESPACE_V3, "impact reports the v3 profile")
    check(statuses == expected["impact"]["selection_status"], "impact statuses match expected.json")

    # 6. The command line: --citation-hygiene on a JSONL bundle with a content map.
    bundle = work / "bundle.jsonl"
    bundle.write_bytes(b"".join(comuvia.canonicalize(b) + b"\n" for b in records))
    files = {}
    for key, data in contents.items():
        name = f"{key[1]}.r{key[2]}.bin"
        (work / name).write_bytes(data)
        files[dp.label(key)] = name
    (work / "content-map.json").write_text(json.dumps(files), encoding="utf-8")
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = cli_main(["--json", "bundle", "verify", str(bundle), "--content-map", str(work / "content-map.json"),
                       "--require-content", "--citation-hygiene"])
    cli = json.loads(buf.getvalue())
    check(rc == 0 and cli["ok"] and cli["hygiene_checked"], "bundle verify --citation-hygiene passes")

    summary = {
        "tutorial": "K",
        "records": len(records),
        "findings": [(r["code"], r["severity"]) for r in baseline],
        "selection_statuses": {k: v.get("selection_status") for k, v in statuses.items() if "selection_status" in v},
        "cli": {"bundle_verify": cli["ok"], "hygiene_checked": cli["hygiene_checked"]},
    }
    print(json.dumps(summary) if args.json else json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
