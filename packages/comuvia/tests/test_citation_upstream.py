"""Amendment A2: cited upstream sources that were not analysed (``cites``, ``excerpt_of_upstream``, ``upstream_disclosed``)."""

from __future__ import annotations

import copy
import unittest

from comuvia import (
    canonicalize,
    descriptor_content,
    locate_quote,
    new_record,
    reference_to,
    snapshot_content,
    unretained_content,
)
from comuvia.profiles import citation_hygiene as ch
from comuvia.profiles import dependencies as dp

NS = ch.NAMESPACE
PTR = "/extensions/org.comuvia.citation-hygiene~1v1"
ARTICLE_URL = "https://news.example.net/2027/01/synthland-margins"
POST = ("Synthetic Analyst Notes. As " + ARTICLE_URL + " reports, Synthland margins rose to 14 percent. "
        "My view: the trend holds.").encode("utf-8")
QUOTE = "Synthland margins rose to 14 percent"
LINK = {"exact": ARTICLE_URL, "prefix": "As ", "suffix": " reports"}
FILING = b"Synthland Utility Board filing: operating margin 14 percent in FY2026."


def _snapshot(rec_id: str, locator, data: bytes | None, resource_type: str) -> dict:
    content = (snapshot_content(data, "text/plain; charset=utf-8") if data is not None else
               unretained_content("text/html", byte_length={"unknown": "not_retrieved"},
                                  digest={"unknown": "not_retrieved"}))
    return new_record(
        "resource_snapshot", rec_id, data_origin="synthetic", recorded_by="recorder:test",
        recorded_at="2027-01-10T10:00:00Z", resource_type=resource_type, locator=locator,
        captured_at="2027-01-10T10:00:00Z", source_published_at={"date": "2027-01-09", "precision": "day"},
        source_version="1", content=content, language="en",
        captured_assets=["source_text"] if data is not None else [],
        not_captured=[] if data is not None else ["source_text"],
    )


ARTICLE = _snapshot("src-article", ARTICLE_URL, None, "news_article")
ARTICLE_RETAINED = _snapshot("src-article-retained", ARTICLE_URL, b"Synthland margins rose.", "news_article")
EXPERT = _snapshot("src-expert-post", "https://analyst.example.org/notes/2027-01-10", POST, "blog_post")
FILED = _snapshot("src-filing", "https://filings.example.org/fy2026.txt", FILING, "filing")


def identification(**changes) -> dict:
    return {"method": "link_in_source", "confidence": "exact", "performed_at": "2027-01-11T09:00:00Z",
            "performed_by": "citation_linker", **changes}


def cite(**changes) -> dict:
    entry = {"selector": dict(LINK), "source": reference_to(ARTICLE), "identification": identification(),
             "analysis": {"status": "not_analysed", "reason": "terms_restrict_automated_use",
                          "terms": {"locator": "https://news.example.net/terms", "read_at": "2027-01-11T08:00:00Z"}}}
    entry.update(changes)
    return {k: v for k, v in entry.items() if v is not None}


def expert_assertion(rec_id: str = "asr-expert", cites: list | None = None, **extra) -> dict:
    value = {"cites": [cite()] if cites is None else cites, **extra}
    return new_record(
        "source_assertion", rec_id, data_origin="synthetic", recorded_by="recorder:test",
        recorded_at="2027-01-10T10:05:00Z", resource=reference_to(EXPERT),
        quote={"exact": QUOTE, "verbatim": True, "language": "en", "translation": None},
        selector=locate_quote(QUOTE, POST), attributed_to={"name": "Synthetic Analyst", "basis": "byline"},
        assertion_kind="factual_claim", stated_probability=None, extensions={NS: value},
    )


def claim(citations: list, criticality: str | None = "quantitative", rec_id: str = "card") -> dict:
    value = {"citations": citations}
    if criticality is not None:
        value["claim_criticality"] = criticality
    data = canonicalize({"card": rec_id})
    return new_record(
        "artifact_descriptor", rec_id, data_origin="synthetic", recorded_by="recorder:test",
        recorded_at="2027-01-10T11:00:00Z", content=descriptor_content(data, "application/json"),
        content_schema="example/1", origin={"name": "Synthetic test producer", "locator": "https://example.org/producer"},
        published_at={"date": "2027-01-10", "precision": "day"}, retrieved_at="2027-01-10T11:00:00Z",
        units=["percent"], rights_reference={"unknown": "synthetic_fixture"}, access="public",
        locator=f"https://example.org/artifacts/{rec_id}.json", extensions={NS: value},
    )


def label(body: dict) -> str:
    return dp.label(dp.key_of(body))


def run(records, **kwargs) -> set[tuple[str, str, str, str]]:
    kwargs.setdefault("contents", {dp.key_of(EXPERT): POST, dp.key_of(FILED): FILING})
    return {(f.record, f.pointer, f.code, f.severity) for f in ch.check_citation_hygiene(records, **kwargs)}


def profile_errors(asr: dict, *extra) -> set[str]:
    """Pointers of ``invalid_citation_profile`` findings on ``asr``."""
    found = run([ARTICLE, ARTICLE_RETAINED, EXPERT, FILED, asr, *extra])
    return {p for (r, p, c, _) in found if r == label(asr) and c == "invalid_citation_profile"}


class CitesShapeTest(unittest.TestCase):
    def test_reference_only_snapshot_convention_is_valid_0_1(self):
        self.assertEqual(ARTICLE["content"]["retained"], False)
        self.assertEqual(ARTICLE["content"]["digest"], {"unknown": "not_retrieved"})
        self.assertEqual((ARTICLE["captured_assets"], ARTICLE["not_captured"]), ([], ["source_text"]))
        unknown = _snapshot("src-unknown", {"unknown": "not_identified"}, None, "news_article")
        self.assertEqual(run([unknown]), set())

    def test_valid_entries(self):
        valid = {
            "terms with terms object": cite(),
            "paywall": cite(analysis={"status": "not_analysed", "reason": "paywall"}),
            "not_retrieved": cite(analysis={"status": "not_analysed", "reason": "not_retrieved"}),
            "unavailable": cite(analysis={"status": "not_analysed", "reason": "unavailable"}),
            "not identified": cite(source={"unknown": "not_identified"}, identification=None,
                                   analysis={"status": "not_analysed", "reason": "not_identified"}),
            "metadata search high": cite(identification=identification(method="metadata_search", confidence="high")),
            "manual low": cite(identification=identification(method="manual", confidence="low")),
            "analysed retained": cite(source=reference_to(ARTICLE_RETAINED), analysis={"status": "analysed"}),
            "human reviewed": cite(analysis={"status": "human_reviewed", "reason": "terms_restrict_automated_use",
                                             "review": {"reviewer_role": "desk_editor", "reviewed_at": "2027-01-12T09:00:00Z",
                                                        "finding": "inconsistent"}}),
            "policy": cite(analysis={"status": "not_analysed", "reason": "paywall",
                                     "policy": {"id": "source-terms-policy", "digest": "sha256:" + "a" * 64}}),
        }
        for name, entry in valid.items():
            with self.subTest(name):
                self.assertEqual(profile_errors(expert_assertion(cites=[entry])), set())

    def test_refusal_twins(self):
        at = f"{PTR}/cites/0"
        not_analysed = {"status": "not_analysed", "reason": "paywall"}
        review = {"reviewer_role": "desk_editor", "reviewed_at": "2027-01-12T09:00:00Z", "finding": "consistent"}
        cases = {
            "unknown member": (cite(note="x"), f"{at}/note"),
            "missing selector": (cite(selector=None), f"{at}/selector"),
            "missing source": (cite(source=None), f"{at}/source"),
            "missing analysis": (cite(analysis=None), f"{at}/analysis"),
            "missing identification for a pin": (cite(identification=None), f"{at}/identification"),
            "selector with kind": (cite(selector={**LINK, "kind": "text_quote"}), f"{at}/selector"),
            "selector empty exact": (cite(selector={**LINK, "exact": ""}), f"{at}/selector"),
            "source pins an assertion": (cite(source=reference_to(expert_assertion("asr-other")),
                                              identification=identification(confidence="high")), f"{at}/source"),
            "source other marker": (cite(source={"unknown": "not_retrieved"}), f"{at}/source"),
            "identification extra key": (cite(identification={**identification(), "who": "x"}), f"{at}/identification"),
            "bad method": (cite(identification=identification(method="search_engine", confidence="high")),
                           f"{at}/identification/method"),
            "bad confidence": (cite(identification=identification(confidence="0.9")), f"{at}/identification/confidence"),
            "exact without link_in_source": (cite(identification=identification(method="metadata_search")),
                                             f"{at}/identification/confidence"),
            "exact without verbatim locator": (cite(selector={"exact": "the article", "prefix": "As ", "suffix": " reports"}),
                                               f"{at}/identification/confidence"),
            "bad performed_at": (cite(identification=identification(performed_at="yesterday")),
                                 f"{at}/identification/performed_at"),
            "performer is a name": (cite(identification=identification(performed_by="Jane Example")),
                                    f"{at}/identification/performed_by"),
            "unknown status": (cite(analysis={"status": "skipped"}), f"{at}/analysis"),
            "analysed without retained bytes": (cite(analysis={"status": "analysed"}), f"{at}/analysis/status"),
            "not_analysed without reason": (cite(analysis={"status": "not_analysed"}), f"{at}/analysis/reason"),
            "unknown reason": (cite(analysis={"status": "not_analysed", "reason": "licensing"}), f"{at}/analysis/reason"),
            "terms reason without terms": (cite(analysis={"status": "not_analysed", "reason": "terms_restrict_automated_use"}),
                                           f"{at}/analysis/terms"),
            "bad terms": (cite(analysis={**not_analysed, "terms": {"locator": "terms page", "read_at": "2027-01-11T08:00:00Z"}}),
                          f"{at}/analysis/terms"),
            "analysed with reason": (cite(source=reference_to(ARTICLE_RETAINED), analysis={"status": "analysed", "reason": "paywall"}),
                                     f"{at}/analysis/reason"),
            "human_reviewed without review": (cite(analysis={"status": "human_reviewed"}), f"{at}/analysis/review"),
            "bad finding": (cite(analysis={"status": "human_reviewed", "review": {**review, "finding": "true"}}),
                            f"{at}/analysis/review"),
            "human_reviewed bad reason": (cite(analysis={"status": "human_reviewed", "review": review, "reason": "x"}),
                                          f"{at}/analysis/reason"),
            "review text": (cite(analysis={"status": "human_reviewed", "review": review, "text": "copied"}),
                            f"{at}/analysis/text"),
            "bad policy digest": (cite(analysis={**not_analysed, "policy": {"id": "p", "digest": "abc"}}),
                                  f"{at}/analysis/policy"),
            "policy extra key": (cite(analysis={**not_analysed, "policy": {"id": "p", "digest": "sha256:" + "a" * 64, "v": 1}}),
                                 f"{at}/analysis/policy"),
            "entry not an object": ("x", at),
        }
        for name, (entry, pointer) in cases.items():
            with self.subTest(name):
                self.assertIn(pointer, profile_errors(expert_assertion(cites=[entry])))
        self.assertEqual(profile_errors(expert_assertion(cites=[cite()] * 17)), {f"{PTR}/cites"})
        self.assertEqual(profile_errors(expert_assertion(cites={"0": cite()})), {f"{PTR}/cites"})
        self.assertEqual(profile_errors(expert_assertion(excerpt_of_upstream="yes")), {f"{PTR}/excerpt_of_upstream"})

    def test_upstream_disclosed_must_be_bool(self):
        asr = expert_assertion()
        card = claim([{"pin": reference_to(asr), "upstream_disclosed": "yes"}])
        found = run([ARTICLE, EXPERT, asr, card])
        self.assertIn((label(card), f"{PTR}/citations/0/upstream_disclosed", "invalid_citation_profile", "error"), found)

    def test_cites_selector_is_checked_against_the_assertion_bytes(self):
        moved = cite(selector={"exact": ARTICLE_URL, "prefix": "Per ", "suffix": " reports"},
                     identification=identification(confidence="high"))
        asr = expert_assertion(cites=[moved])
        found = run([ARTICLE, EXPERT, asr])
        self.assertIn((label(asr), f"{PTR}/cites/0/selector", "verbatim_quote_mismatch", "error"), found)
        self.assertNotIn("verbatim_quote_mismatch", {c for (_, _, c, _) in run([ARTICLE, EXPERT, asr], contents={})})


class UpstreamRulesTest(unittest.TestCase):
    def codes(self, records, **kwargs) -> set[tuple[str, str, str]]:
        return {(p, c, s) for (r, p, c, s) in run(records, **kwargs) if r == "artifact_descriptor/card/r1"}

    def test_undisclosed_and_disclosed_quantitative(self):
        asr = expert_assertion()
        undisclosed = claim([{"pin": reference_to(asr)}])
        self.assertEqual(self.codes([ARTICLE, EXPERT, asr, undisclosed]),
                         {(f"{PTR}/citations/0", "unverified_upstream", "error")})
        self.assertEqual(self.codes([ARTICLE, EXPERT, asr, undisclosed], strict=False),
                         {(f"{PTR}/citations/0", "unverified_upstream", "warning")})
        disclosed = claim([{"pin": reference_to(asr), "upstream_disclosed": True}])
        self.assertEqual(self.codes([ARTICLE, EXPERT, asr, disclosed]),
                         {(f"{PTR}/citations/0", "unverified_upstream", "warning")})

    def test_institutional_factual_warns_and_opinion_is_exempt(self):
        asr = expert_assertion()
        self.assertEqual(self.codes([ARTICLE, EXPERT, asr, claim([{"pin": reference_to(asr)}], "institutional_factual")]),
                         {(f"{PTR}/citations/0", "unverified_upstream", "warning")})
        for criticality in ("opinion_disclosed", "contextual", None):
            with self.subTest(criticality=criticality):
                self.assertEqual(self.codes([ARTICLE, EXPERT, asr, claim([{"pin": reference_to(asr)}], criticality)]), set())
        per_entry = claim([{"pin": reference_to(asr), "claim_criticality": "opinion_disclosed"}])
        self.assertEqual(self.codes([ARTICLE, EXPERT, asr, per_entry]), set())

    def test_retained_support_downgrades_to_warning(self):
        asr = expert_assertion()
        card = claim([{"pin": reference_to(asr)}, {"pin": reference_to(FILED)}])
        self.assertEqual(self.codes([ARTICLE, EXPERT, FILED, asr, card]),
                         {(f"{PTR}/citations/0", "unverified_upstream", "warning")})

    def test_verified_upstream_clears_the_finding(self):
        consistent = {"status": "human_reviewed", "review": {"reviewer_role": "desk_editor",
                                                             "reviewed_at": "2027-01-12T09:00:00Z", "finding": "consistent"}}
        for name, entry, expected in (
            ("analysed", cite(source=reference_to(ARTICLE_RETAINED), analysis={"status": "analysed"}), set()),
            ("human reviewed consistent", cite(analysis=consistent), set()),
            ("human reviewed inconsistent",
             cite(analysis={**consistent, "review": {**consistent["review"], "finding": "inconsistent"}}),
             {(f"{PTR}/citations/0", "unverified_upstream", "error")}),
            ("human reviewed not_checkable",
             cite(analysis={**consistent, "review": {**consistent["review"], "finding": "not_checkable"}}),
             {(f"{PTR}/citations/0", "unverified_upstream", "error")}),
        ):
            with self.subTest(name):
                asr = expert_assertion(cites=[entry])
                self.assertEqual(self.codes([ARTICLE, ARTICLE_RETAINED, EXPERT, asr, claim([{"pin": reference_to(asr)}])]),
                                 expected)

    def test_each_not_analysed_reason_is_unverified(self):
        for reason in ch.NOT_ANALYSED_REASONS:
            with self.subTest(reason=reason):
                analysis = {"status": "not_analysed", "reason": reason}
                if reason == "terms_restrict_automated_use":
                    analysis["terms"] = {"locator": "https://news.example.net/terms", "read_at": "2027-01-11T08:00:00Z"}
                entry = (cite(source={"unknown": "not_identified"}, identification=None, analysis=analysis)
                         if reason == "not_identified" else cite(analysis=analysis))
                asr = expert_assertion(cites=[entry])
                self.assertEqual(self.codes([ARTICLE, EXPERT, asr, claim([{"pin": reference_to(asr)}])]),
                                 {(f"{PTR}/citations/0", "unverified_upstream", "error")})

    def test_only_when_every_supporting_assertion_cites_upstream(self):
        asr = expert_assertion()
        plain = new_record(
            "source_assertion", "asr-plain", data_origin="synthetic", recorded_by="recorder:test",
            recorded_at="2027-01-10T10:06:00Z", resource=reference_to(EXPERT),
            quote={"exact": "My view: the trend holds.", "verbatim": True, "language": "en", "translation": None},
            selector=locate_quote("My view: the trend holds.", POST),
            attributed_to={"name": "Synthetic Analyst", "basis": "byline"}, assertion_kind="factual_claim",
            stated_probability=None,
        )
        card = claim([{"pin": reference_to(asr)}, {"pin": reference_to(plain)}])
        self.assertEqual(self.codes([ARTICLE, EXPERT, asr, plain, card]), set())
        second = expert_assertion("asr-expert-2")
        card = claim([{"pin": reference_to(asr)}, {"pin": reference_to(second)}])
        self.assertEqual(self.codes([ARTICLE, EXPERT, asr, second, card]),
                         {(f"{PTR}/citations/0", "unverified_upstream", "error"),
                          (f"{PTR}/citations/1", "unverified_upstream", "error")})

    def test_excerpt_as_support(self):
        excerpt = expert_assertion(excerpt_of_upstream=True)
        card = claim([{"pin": reference_to(excerpt), "upstream_disclosed": True}])
        self.assertEqual(self.codes([ARTICLE, EXPERT, excerpt, card]), {
            (f"{PTR}/citations/0/pin", "upstream_excerpt_as_support", "error"),
            (f"{PTR}/citations/0", "unverified_upstream", "warning"),
        })
        self.assertIn((f"{PTR}/citations/0/pin", "upstream_excerpt_as_support", "error"),
                      self.codes([ARTICLE, EXPERT, excerpt, claim([{"pin": reference_to(excerpt)}], "contextual")]))
        own_words = expert_assertion(excerpt_of_upstream=False)
        card = claim([{"pin": reference_to(own_words), "upstream_disclosed": True}])
        self.assertEqual(self.codes([ARTICLE, EXPERT, own_words, card]),
                         {(f"{PTR}/citations/0", "unverified_upstream", "warning")})

    def test_profiled_scope_reaches_the_cited_upstream_snapshot(self):
        leaky = copy.deepcopy(ARTICLE)
        leaky["locator"] = ARTICLE_URL + "?utm_source=chatgpt.com"
        entry = cite(source=reference_to(leaky), identification=identification(confidence="high"))
        asr = expert_assertion(cites=[entry])
        found = {(r, c) for (r, _, c, _) in run([leaky, EXPERT, asr], scope="profiled")}
        self.assertIn((label(leaky), "llm_referral_leak"), found)

    def test_vocabulary_is_neutral(self):
        self.assertEqual(ch.NOT_ANALYSED_REASONS,
                         ("terms_restrict_automated_use", "paywall", "not_retrieved", "not_identified", "unavailable"))
        self.assertEqual(ch.IDENTIFICATION_METHODS, ("link_in_source", "metadata_search", "manual"))
        self.assertEqual(ch.IDENTIFICATION_CONFIDENCES, ("exact", "high", "medium", "low"))
        self.assertEqual(ch.ANALYSIS_STATUSES, ("analysed", "not_analysed", "human_reviewed"))
        self.assertEqual(ch.REVIEW_FINDINGS, ("consistent", "inconsistent", "not_found", "not_checkable"))


if __name__ == "__main__":
    unittest.main()
