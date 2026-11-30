"""``org.comuvia.citation-hygiene/v1``: offline URL inspection, claim rules, quotes and bundle integration."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from comuvia import (
    RefusalError,
    canonicalize,
    descriptor_content,
    document_span_selector,
    locate_quote,
    new_record,
    reference_to,
    snapshot_content,
    unretained_content,
    verify_bundle,
)
from comuvia.cli import main as cli_main
from comuvia.profiles import citation_hygiene as ch
from comuvia.profiles import dependencies as dp

NS = ch.NAMESPACE
PTR = "/extensions/org.comuvia.citation-hygiene~1v1"
FILING = b"Synthland Utility Board filing. Revenue grew 12 percent in Q4 while costs were flat."
UGC = {"medium.com": "unverified_ugc"}


def snapshot(rec_id: str, locator: str = "https://example.org/filings/2026-q4.txt", data: bytes | None = FILING,
             ext: dict | None = None) -> dict:
    content = (snapshot_content(data, "text/plain; charset=utf-8") if data is not None else
               unretained_content("text/html", byte_length={"unknown": "not_retrieved"},
                                  digest={"unknown": "not_retrieved"}))
    return new_record(
        "resource_snapshot",
        rec_id,
        data_origin="synthetic",
        recorded_by="recorder:test",
        recorded_at="2027-01-10T10:00:00Z",
        resource_type="filing" if data is not None else "news_article",
        locator=locator,
        captured_at="2027-01-10T10:00:00Z",
        source_published_at={"date": "2027-01-10", "precision": "day"},
        source_version="1",
        content=content,
        language="en",
        captured_assets=["source_text"] if data is not None else [],
        not_captured=[] if data is not None else ["source_text"],
        extensions={NS: ext} if ext is not None else {},
    )


def assertion(rec_id: str, resource: dict, quote: str, data: bytes = FILING, ext: dict | None = None,
              selector: dict | None = None) -> dict:
    return new_record(
        "source_assertion",
        rec_id,
        data_origin="synthetic",
        recorded_by="recorder:test",
        recorded_at="2027-01-10T10:05:00Z",
        resource=reference_to(resource),
        quote={"exact": quote, "verbatim": True, "language": "en", "translation": None},
        selector=selector if selector is not None else locate_quote(quote, data),
        attributed_to={"name": "Synthland Utility Board", "basis": "filing"},
        assertion_kind="factual_claim",
        stated_probability=None,
        extensions={NS: ext} if ext is not None else {},
    )


def claim(rec_id: str, cited: list, criticality: str | None = "quantitative", extra: dict | None = None,
          extensions: dict | None = None) -> tuple[dict, bytes]:
    """An ``artifact_descriptor`` claim citing ``cited`` (records, or ready-made citation entries)."""
    data = canonicalize({"card": rec_id})
    value: dict = {"citations": [c if "pin" in c else {"pin": reference_to(c)} for c in cited]}
    if criticality is not None:
        value["claim_criticality"] = criticality
    value.update(extra or {})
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
        extensions={NS: value, **(extensions or {})},
    )
    return body, data


def findings(records, **kwargs) -> set[tuple[str, str, str, str]]:
    return {(f.record, f.pointer, f.code, f.severity) for f in ch.check_citation_hygiene(records, **kwargs)}


def label(body: dict) -> str:
    return dp.label(dp.key_of(body))


class InspectUrlTest(unittest.TestCase):
    def test_referral_parameters_are_stripped_byte_for_byte(self):
        cases = {
            "https://example.org/report?utm_source=chatgpt.com": "https://example.org/report",
            "https://example.org/report?utm_source=perplexity&id=42": "https://example.org/report?id=42",
            "https://example.org/report?id=42&utm_source=ChatGPT#section-2": "https://example.org/report?id=42#section-2",
            "https://example.org/r?b=1%20x&utm_source=claude&a=2&page=12": "https://example.org/r?b=1%20x&a=2&page=12",
            "https://example.org/r?referrer=claude.ai&ref=grok#top": "https://example.org/r#top",
            "https://example.org/r?utm_medium=copilot&&x": "https://example.org/r?&x",
        }
        for url, canonical in cases.items():
            with self.subTest(url=url):
                info = ch.inspect_url(url)
                self.assertTrue(info["llm_referral_leak"])
                self.assertEqual(info["canonical_url"], canonical)
        self.assertEqual(ch.inspect_url("https://example.org/r?ref=grok&utm_source=openai")["referral_parameters"],
                         ["ref", "utm_source"])

    def test_no_substring_or_unlisted_matches(self):
        for url in (
            "https://example.org/r?utm_source=chatgpt-fans",
            "https://example.org/r?utm_source=notclaude",
            "https://example.org/r?utm_source=newsletter",
            "https://example.org/r?%20referrer=claude",
            "https://example.org/r?utm_term=chatgpt",
            "https://example.org/r?utm_source",
            "https://example.org/chatgpt.com",
        ):
            with self.subTest(url=url):
                info = ch.inspect_url(url)
                self.assertFalse(info["llm_referral_leak"])
                self.assertEqual(info["canonical_url"], "")
                self.assertEqual(info["referral_parameters"], [])

    def test_chat_share_wrappers(self):
        for url in (
            "https://chatgpt.com/share/abc-123",
            "https://chatgpt.com/share",
            "https://www.perplexity.ai/search/synthetic-q",
            "https://claude.ai/share/abc?utm_source=claude",
            "https://g.co/gemini/share/xyz",
            "https://copilot.microsoft.com/shares/1",
        ):
            with self.subTest(url=url):
                info = ch.inspect_url(url)
                self.assertTrue(info["chat_share_wrapper"])
                self.assertEqual(info["canonical_url"], "")
        for url in ("https://chatgpt.com/sharex/1", "https://chatgpt.com/", "https://share.example/chatgpt.com/share/1"):
            with self.subTest(url=url):
                self.assertFalse(ch.inspect_url(url)["chat_share_wrapper"])

    def test_bare_homepage(self):
        for url, bare in {
            "https://www.example.com/": True,
            "https://www.example.com": True,
            "http://www.example.com:8080/": True,
            "https://www.example.com/?a=1": False,
            "https://www.example.com/#top": False,
            "https://www.example.com/filings/2026-q3.txt": False,
        }.items():
            with self.subTest(url=url):
                self.assertIs(ch.inspect_url(url)["bare_homepage"], bare)

    def test_builtin_table_is_public_sector_suffixes_only(self):
        self.assertEqual(dict(ch.BUILTIN_DOMAIN_TIERS), {s: "primary_official" for s in
                                                         (".gov", ".mil", ".gov.uk", ".gc.ca", ".gov.au", ".europa.eu")})
        with self.assertRaises(TypeError):
            ch.BUILTIN_DOMAIN_TIERS["example.org"] = "peer_reviewed"  # type: ignore[index]
        for url, tier, source, entry in (
            ("https://data.example.gov/x", "primary_official", "builtin", ".gov"),
            ("https://EXAMPLE.Gov.UK./report", "primary_official", "builtin", ".gov.uk"),
            ("https://stats.example.europa.eu/t", "primary_official", "builtin", ".europa.eu"),
            ("https://notgov.example/", "general_web", "default", ""),
            ("https://govt.example/x", "general_web", "default", ""),
            ("https://doi.org/10.0000/synthetic", "general_web", "default", ""),
            ("https://writer.medium.com/p/1", "general_web", "default", ""),
        ):
            with self.subTest(url=url):
                info = ch.inspect_url(url)
                self.assertEqual((info["authority_tier"], info["tier_source"], info["tier_entry"]), (tier, source, entry))

    def test_host_normalisation_and_non_http(self):
        info = ch.inspect_url("https://user:pw@Example.ORG.:8443/x")
        self.assertEqual((info["http"], info["host"]), (True, "example.org"))
        for url in ("ftp://files.example.gov/x", "urn:isbn:0000000000", "https:///nohost", "not a url", "https://[::1"):
            with self.subTest(url=url):
                info = ch.inspect_url(url)
                self.assertFalse(info["http"])
                self.assertIsNone(info["authority_tier"])
                self.assertFalse(info["bare_homepage"])

    def test_caller_domain_tiers(self):
        tiers = {
            "medium.com": "unverified_ugc",
            "example.org": "general_web",
            "example.org/posts": "unverified_ugc",
            "journal.example.org": "peer_reviewed",
            "posts.example": "unverified_ugc",
            "agency.example.gov": "general_web",
        }
        for url, tier, entry in (
            ("https://medium.com/@writer/post", "unverified_ugc", "medium.com"),
            ("https://writer.medium.com/p/1", "unverified_ugc", "medium.com"),
            ("https://notposts.example/p/1", "general_web", None),
            ("https://example.org/posts", "unverified_ugc", "example.org/posts"),
            ("https://example.org/posts/1", "unverified_ugc", "example.org/posts"),
            ("https://example.org/postsx", "general_web", "example.org"),
            ("https://a.journal.example.org/posts/1", "peer_reviewed", "journal.example.org"),
            ("https://agency.example.gov/x", "general_web", "agency.example.gov"),
            ("https://other.example.gov/x", "primary_official", ".gov"),
        ):
            with self.subTest(url=url):
                info = ch.inspect_url(url, domain_tiers=tiers)
                self.assertEqual(info["authority_tier"], tier)
                if entry is not None:
                    self.assertEqual(info["tier_entry"], entry)

    def test_refusals(self):
        with self.assertRaises(RefusalError) as caught:
            ch.inspect_url(None)  # type: ignore[arg-type]
        self.assertEqual([(i.pointer, i.code) for i in caught.exception.issues], [("/url", "invalid_value")])
        for tiers, pointer in (
            (["medium.com"], "/domain_tiers"),
            ({"medium.com": "trusted"}, "/domain_tiers/medium.com"),
            ({"": "general_web"}, "/domain_tiers/"),
            ({"a..b": "general_web"}, "/domain_tiers/a..b"),
            ({"bad host": "general_web"}, "/domain_tiers/bad host"),
        ):
            with self.subTest(tiers=tiers):
                with self.assertRaises(RefusalError) as caught:
                    ch.inspect_url("https://example.org/", domain_tiers=tiers)
                self.assertEqual([(i.pointer, i.code) for i in caught.exception.issues], [(pointer, "invalid_citation_profile")])


class ClaimRulesTest(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(ch.NAMESPACE, "org.comuvia.citation-hygiene/v1")
        self.assertEqual(len(ch.ISSUE_CODES), 9)
        self.assertEqual(ch.ISSUE_CODES[:7], ("llm_referral_leak", "chat_share_wrapper_url", "authority_tier_mismatch",
                                              "bare_homepage_citation", "unretained_primary_claim",
                                              "verbatim_quote_mismatch", "invalid_citation_profile"))
        self.assertEqual(ch.ISSUE_CODES[7:], ("unverified_upstream", "upstream_excerpt_as_support"))
        issue = ch.HygieneIssue("resource_snapshot/a/r1", "/locator", "chat_share_wrapper_url", "error")
        self.assertEqual(issue.canonical_url, "")
        self.assertLess(issue, ch.HygieneIssue("resource_snapshot/a/r1", "/locator", "llm_referral_leak", "error", "https://x.example/"))

    def test_ugc_tier_by_criticality_and_override(self):
        post = snapshot("src-post", "https://writer.medium.com/p/synthetic-margin", data=b"A synthetic post.")
        for criticality, expected in (("quantitative", "error"), ("institutional_factual", "error"),
                                      ("opinion_disclosed", None), ("contextual", None)):
            with self.subTest(criticality=criticality):
                card, _ = claim("card", [post], criticality)
                got = findings([post, card], domain_tiers=UGC)
                want = {(label(card), f"{PTR}/citations/0/pin", "authority_tier_mismatch", expected)} if expected else set()
                self.assertEqual(got, want)
        card, _ = claim("card", [post])
        self.assertEqual(findings([post, card]), set(), "medium.com is general_web without a caller entry")
        self.assertEqual(findings([post, card], domain_tiers=UGC, strict=False),
                         {(label(card), f"{PTR}/citations/0/pin", "authority_tier_mismatch", "warning")})
        cited = snapshot("src-post", "https://writer.medium.com/p/synthetic-margin", data=b"A synthetic post.",
                         ext={"authority_tier": "institutional_press", "authority_override_reason": "Synthetic board statement mirror"})
        card, _ = claim("card", [cited])
        self.assertEqual(findings([cited, card], domain_tiers=UGC), set())
        no_reason = snapshot("src-post", "https://writer.medium.com/p/synthetic-margin", data=b"A synthetic post.",
                             ext={"authority_tier": "institutional_press"})
        card, _ = claim("card", [no_reason])
        self.assertIn((label(no_reason), f"{PTR}/authority_tier", "invalid_citation_profile", "error"),
                      findings([no_reason, card], domain_tiers=UGC))
        declared_ugc = snapshot("src-blog", "https://blog.example.net/x", data=b"Blog.", ext={"authority_tier": "unverified_ugc"})
        card, _ = claim("card", [declared_ugc])
        self.assertEqual(findings([declared_ugc, card]),
                         {(label(card), f"{PTR}/citations/0/pin", "authority_tier_mismatch", "error")})

    def test_bare_homepage(self):
        home = snapshot("src-home", "https://www.example.com/")
        card, _ = claim("card", [home])
        self.assertEqual(findings([home, card]), {(label(home), "/locator", "bare_homepage_citation", "error")})
        self.assertEqual(findings([home, card], strict=False), {(label(home), "/locator", "bare_homepage_citation", "warning")})
        card, _ = claim("card", [home], "contextual")
        self.assertEqual(findings([home, card]), set())
        self.assertEqual(findings([home]), set(), "an uncited homepage is not a citation")
        path = snapshot("src-path", "https://www.example.com/filings/2026-q3.txt")
        card, _ = claim("card", [path])
        self.assertEqual(findings([path, card]), set())

    def test_unretained_primary_claim(self):
        article = snapshot("src-article", "https://news.example.net/2027/01/margin", data=None)
        card, _ = claim("card", [article])
        pointer = f"{PTR}/citations/0/pin"
        self.assertEqual(findings([article, card]), {(label(card), pointer, "unretained_primary_claim", "error")})
        self.assertEqual(findings([article, card], strict=False), {(label(card), pointer, "unretained_primary_claim", "warning")})
        card, _ = claim("card", [{"pin": reference_to(article), "claim_criticality": "contextual"}])
        self.assertEqual(findings([article, card]), set())

    def test_source_assertion_defaults_and_resource(self):
        article = snapshot("src-article", "https://news.example.net/2027/01/margin", data=None)
        asr = new_record(
            "source_assertion", "asr-article", data_origin="synthetic", recorded_by="recorder:test",
            recorded_at="2027-01-10T10:05:00Z", resource=reference_to(article),
            quote={"exact": "margin rose", "verbatim": True, "language": "en", "translation": None},
            selector={"text_quote": {"unknown": "not_retrieved"}, "text_position": {"unknown": "not_retrieved"},
                      "media_time": {"unknown": "not_applicable"}},
            attributed_to={"name": "Synthetic Desk", "basis": "byline"}, assertion_kind="factual_claim",
            stated_probability=None,
        )
        self.assertEqual(findings([article, asr]), {(label(asr), "/resource", "unretained_primary_claim", "error")})
        self.assertEqual(findings([article, asr], scope="profiled"), set(), "profiled scope ignores unprofiled records")

    def test_url_rules_and_scope(self):
        leaky = snapshot("src-leaky", "https://example.org/filings/q4.txt?utm_source=chatgpt.com&id=7#p2")
        wrapper = snapshot("src-wrapper", "https://chatgpt.com/share/abc-123")
        other = snapshot("src-other", "https://example.org/other?ref=perplexity")
        card, _ = claim("card", [leaky, wrapper], "contextual")
        issues = ch.check_citation_hygiene([leaky, wrapper, other, card], scope="profiled")
        self.assertEqual(
            [(i.record, i.code, i.canonical_url) for i in issues],
            [(label(leaky), "llm_referral_leak", "https://example.org/filings/q4.txt?id=7#p2"),
             (label(wrapper), "chat_share_wrapper_url", "")],
        )
        self.assertEqual({i.severity for i in issues}, {"error"})
        bundle = findings([leaky, wrapper, other, card], strict=False)
        self.assertIn((label(other), "/locator", "llm_referral_leak", "error"), bundle)
        self.assertEqual(len(bundle), 3)
        with self.assertRaises(RefusalError):
            ch.check_citation_hygiene([card], scope="everything")

    def test_invalid_profiles(self):
        src = snapshot("src-filing")
        ghost = dict(reference_to(src), id="src-ghost")
        cases = {
            "unknown key": ({"claim_criticality": "quantitative", "note": "x"}, f"{PTR}/note"),
            "bad criticality": ({"claim_criticality": "vital"}, f"{PTR}/claim_criticality"),
            "dangling pin": ({"citations": [{"pin": ghost}]}, f"{PTR}/citations/0/pin"),
            "bad digest pin": ({"citations": [{"pin": dict(reference_to(src), digest="sha256:" + "0" * 64)}]}, f"{PTR}/citations/0/pin"),
            "citation unknown key": ({"citations": [{"pin": reference_to(src), "why": "x"}]}, f"{PTR}/citations/0/why"),
            "citation bad selector": ({"citations": [{"pin": reference_to(src), "selector": {"kind": "table_cell"}}]},
                                      f"{PTR}/citations/0/selector"),
            "citation bad criticality": ({"citations": [{"pin": reference_to(src), "claim_criticality": "x"}]},
                                         f"{PTR}/citations/0/claim_criticality"),
            "citations not a list": ({"citations": {"pin": reference_to(src)}}, f"{PTR}/citations"),
            "too many citations": ({"citations": [{"pin": reference_to(src)}] * 65}, f"{PTR}/citations"),
            "cites on a descriptor": ({"cites": []}, f"{PTR}/cites"),
            "not an object": ([], PTR),
        }
        for name, (value, pointer) in cases.items():
            with self.subTest(name):
                card, _ = claim("card", [])
                card["extensions"][NS] = value
                got = findings([src, card])
                self.assertIn((label(card), pointer, "invalid_citation_profile", "error"), got)
        bad_tier = snapshot("src-x", "https://example.org/x", ext={"authority_tier": "gold"})
        self.assertEqual(findings([bad_tier]), {(label(bad_tier), f"{PTR}/authority_tier", "invalid_citation_profile", "error")})
        bad_reason = snapshot("src-x", "https://example.org/x", ext={"authority_override_reason": " "})
        self.assertEqual(findings([bad_reason]),
                         {(label(bad_reason), f"{PTR}/authority_override_reason", "invalid_citation_profile", "error")})
        other_version = snapshot("src-x", "https://example.org/x")
        other_version["extensions"] = {"org.comuvia.citation-hygiene/v9": {"anything": 1}}
        self.assertEqual(findings([other_version]), set())


class QuoteRulesTest(unittest.TestCase):
    def test_two_word_alteration_is_caught_against_verified_bytes(self):
        src = snapshot("src-filing")
        original = "Revenue grew 12 percent in Q4"
        altered = "Revenue fell 12 percent in Q3"
        contents = {dp.key_of(src): FILING}
        good = assertion("asr-good", src, original)
        self.assertEqual(findings([src, good], contents=contents), set())
        selector = dict(locate_quote(original, FILING), text_quote={"exact": altered, "prefix": "filing. ", "suffix": " while"})
        bad = assertion("asr-bad", src, altered, selector=selector)
        self.assertEqual(findings([src, bad], contents=contents), {
            (label(bad), "/quote/exact", "verbatim_quote_mismatch", "error"),
            (label(bad), "/selector/text_quote", "verbatim_quote_mismatch", "error"),
        })
        self.assertEqual(findings([src, bad], contents={label(src): FILING}), findings([src, bad], contents=contents))
        self.assertEqual(findings([src, bad]), set(), "no bytes, no quote check")
        self.assertEqual(findings([src, bad], contents={dp.key_of(src): FILING + b" "}), set(),
                         "bytes whose digest does not match are never read")
        self.assertEqual(findings([src, bad], contents=contents, scope="profiled"), set())

    def test_citation_and_v3_edge_quotes(self):
        deck = canonicalize({"blocks": {"slide-4-shape-2": {"text": "Table 2 shows that margin was 14.2% in FY2026. Next."}}})
        src = new_record(
            "resource_snapshot", "src-deck", data_origin="synthetic", recorded_by="recorder:test",
            recorded_at="2027-01-10T10:00:00Z", resource_type="presentation", locator="https://example.org/deck.json",
            captured_at="2027-01-10T10:00:00Z", source_published_at={"date": "2027-01-10", "precision": "day"},
            source_version="1", content=snapshot_content(deck, "application/json"), language="en",
            captured_assets=["deck"], not_captured=[],
        )
        contents = {dp.key_of(src): deck}
        right = {"exact": "margin was 14.2% in FY2026.", "prefix": "Table 2 shows that ", "suffix": " Next."}
        wrong = dict(right, exact="margin was 41.2% in FY2026.")
        for quote, expected in ((right, set()), (wrong, {"citation"})):
            with self.subTest(exact=quote["exact"]):
                card, _ = claim("card", [{"pin": reference_to(src),
                                          "selector": document_span_selector("slide", "slide-4-shape-2", index=4, quote=quote)}])
                got = findings([src, card], contents=contents)
                want = {(label(card), f"{PTR}/citations/0/selector", "verbatim_quote_mismatch", "error")} if expected else set()
                self.assertEqual(got, want)
        meaning = {"measure": "operating_margin", "unit": "percent", "period": "FY2026", "geography": "Synthland"}
        for quote, mismatched in ((right, False), (wrong, True)):
            with self.subTest(edge=quote["exact"]):
                v3 = {dp.NAMESPACE_V3: {"value_origin": "derived", "meaning": meaning, "coverage": "complete",
                                        "depends_on": [{"role": "data_input", "pin": reference_to(src),
                                                        "selection": document_span_selector("slide", "slide-4-shape-2", quote=quote)}]}}
                card, _ = claim("card", [], "contextual", extensions=v3)
                got = findings([src, card], contents=contents)
                pointer = "/extensions/org.comuvia.dependencies~1v3/depends_on/0/selection"
                self.assertEqual(got, {(label(card), pointer, "verbatim_quote_mismatch", "error")} if mismatched else set())


class VerifyBundleAndCliTest(unittest.TestCase):
    def _bundle(self, profiled: bool):
        leaky = snapshot("src-leaky", "https://example.org/filings/q4.txt?utm_source=chatgpt.com")
        records = [leaky]
        if profiled:
            card, data = claim("card", [leaky], "contextual")
            records.append(card)
            return records, {dp.key_of(leaky): FILING, dp.key_of(card): data}
        return records, {dp.key_of(leaky): FILING}

    def test_unprofiled_bundles_are_unaffected_unless_asked(self):
        records, contents = self._bundle(profiled=False)
        report = verify_bundle(records, contents=contents)
        self.assertTrue(report.ok, report.issues)
        self.assertFalse(report.hygiene_checked)
        report = verify_bundle(records, contents=contents, check_hygiene=True)
        self.assertFalse(report.ok)
        self.assertTrue(report.hygiene_checked)
        self.assertEqual([(i.pointer, i.code) for i in report.issues],
                         [("resource_snapshot/src-leaky/r1:/locator", "llm_referral_leak")])
        self.assertIn("https://example.org/filings/q4.txt", report.issues[0].message)

    def test_profiled_bundles_run_automatically_and_only_errors_are_reported(self):
        records, contents = self._bundle(profiled=True)
        report = verify_bundle(records, contents=contents)
        self.assertTrue(report.hygiene_checked)
        self.assertEqual([i.code for i in report.issues], ["llm_referral_leak"])
        self.assertTrue(verify_bundle(records, contents=contents, check_profiles=False).ok)
        article = snapshot("src-article", "https://news.example.net/a", data=None)
        expert = snapshot("src-post", "https://blog.example.net/post", data=b"As https://news.example.net/a reports, margins rose.")
        asr = assertion("asr-expert", expert, "margins rose", data=b"As https://news.example.net/a reports, margins rose.", ext={
            "cites": [{"selector": {"exact": "https://news.example.net/a", "prefix": "As ", "suffix": " reports"},
                       "source": reference_to(article),
                       "identification": {"method": "link_in_source", "confidence": "exact",
                                          "performed_at": "2027-01-11T09:00:00Z", "performed_by": "citation_linker"},
                       "analysis": {"status": "not_analysed", "reason": "paywall"}}]})
        card, data = claim("card", [{"pin": reference_to(asr), "upstream_disclosed": True}])
        warn_only = [article, expert, asr, card]
        self.assertEqual({f.severity for f in ch.check_citation_hygiene(warn_only)}, {"warning"})
        report = verify_bundle(warn_only, contents={dp.key_of(card): data})
        self.assertTrue(report.ok, report.issues)
        self.assertTrue(report.hygiene_checked)

    def test_domain_tiers_keyword(self):
        post = snapshot("src-post", "https://writer.medium.com/p/x", data=b"A synthetic post.")
        card, data = claim("card", [post])
        contents = {dp.key_of(post): b"A synthetic post.", dp.key_of(card): data}
        self.assertTrue(verify_bundle([post, card], contents=contents).ok)
        report = verify_bundle([post, card], contents=contents, domain_tiers=UGC)
        self.assertEqual([(i.pointer, i.code) for i in report.issues],
                         [(f"artifact_descriptor/card/r1:{PTR}/citations/0/pin", "authority_tier_mismatch")])

    def test_cli_flag(self):
        records, _ = self._bundle(profiled=False)
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "bundle.jsonl"
            bundle.write_bytes(b"".join(canonicalize(r) + b"\n" for r in records))
            for extra, code, checked in (((), 0, False), (("--citation-hygiene",), 1, True)):
                with self.subTest(extra=extra):
                    buf = io.StringIO()
                    with redirect_stdout(buf):
                        got = cli_main(["--json", "bundle", "verify", str(bundle), *extra])
                    data = json.loads(buf.getvalue())
                    self.assertEqual(got, code)
                    self.assertIs(data["hygiene_checked"], checked)
                    self.assertEqual([i["code"] for i in data["issues"]], ["llm_referral_leak"] if checked else [])
            buf = io.StringIO()
            with redirect_stdout(buf):
                cli_main(["bundle", "verify", str(bundle), "--citation-hygiene"])
            self.assertIn("hygiene=True", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
