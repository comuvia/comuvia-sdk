# Fixture K: citation hygiene and deliverable selectors

Status: valid `comuvia/0.1` records using two application profiles, `org.comuvia.citation-hygiene/v1` and `org.comuvia.dependencies/v3`. `python -I tools/check_fixtures.py` checks every value in `expected.json` and runs every probe. [Tutorial K](../../../documentation/tutorials/K-citation-hygiene-and-deliverable-selectors.md) walks through the same records.

## Provenance

Original synthetic content in the fictional Port Calder setting. Every organisation, analyst, figure and text is invented. Locators use `example.org` and `example.net` hosts and are never dereferenced. The news article is never retained: the fixture holds only a reference-only record of it.

## The records (12)

| Record | Content |
|---|---|
| `src-calder-filing` r1 | Retained filing excerpt (plain text) |
| `src-calder-model` r1, r2 | Retained tabular JSON model (`sheets` / `cells`); r2 corrects only `P&L!C20` |
| `src-calder-deck` r1 | Retained board deck as a JSON block map (`blocks`) |
| `src-calder-desk-post` r1 | Retained post by a fictional analyst, which links to a news article |
| `src-calder-news-article` r1 | Reference-only snapshot of that article (A2.1): `content.retained` false, `byte_length` and `digest` `{"unknown": "not_retrieved"}`, `captured_assets` `[]`, `not_captured` `["source_text"]` |
| `asr-calder-revenue` r1 | Assertion quoting the filing (`institutional_factual`) |
| `asr-calder-desk-volumes` r1 | Assertion quoting the analyst; its `cites` entry records the article: found by `link_in_source` with `exact` confidence, `not_analysed` for `terms_restrict_automated_use` |
| `memo-calder-advisory` r1 | Advisory memo (`quantitative`): cites the filing with a `text_quote`, the filing assertion, and the deck with a `document_span`; depends on `P&L!C14:F14` (`table_cell`) and slide 4 (`document_span`) |
| `card-calder-margin` r1 | Card depending on `P&L!C14` with a `formula_sha256` pin |
| `card-calder-volumes` r1 | Card (`quantitative`) supported only by the analyst assertion, with `upstream_disclosed: true` |
| `card-calder-dredging-reserve` r1 | Card depending on `P&L!C20` |

## Expected results

- Citation hygiene, with the caller tiers in `expected.json` (`filings.example.org` as `primary_official`, `posts.example.net` as `unverified_ugc`): one finding, an `unverified_upstream` **warning** on the volumes card. The upstream article was not analysed, and the card discloses that, so it is not an error.
- `verify_bundle` is `ok`: warnings are not reported as issues.
- Impact of the model correction (r1 to r2): the memo (`C14:F14`) and the margin card (`C14`) are `unchanged`; the dredging-reserve card (`C20`) is `changed`; the deck is `unaffected`.

## Probes

Each probe in `expected.json` sets one value, repins every record that cites the changed record, and must produce exactly one new issue code (or the stated impact status):

| Probe | Expected |
|---|---|
| referral parameter on the filing locator | `llm_referral_leak` |
| chat-share link as the filing locator | `chat_share_wrapper_url` |
| filing moved to a caller-declared unverified host | `authority_tier_mismatch` |
| filing cited by its bare homepage | `bare_homepage_citation` |
| memo cites the unretained article directly | `unretained_primary_claim` |
| two words of the slide quote altered | `verbatim_quote_mismatch` |
| unknown member in the memo's profile | `invalid_citation_profile` |
| the volumes card stops disclosing the unanalysed upstream | `unverified_upstream` (error) |
| the analyst statement is marked as an excerpt of the article | `upstream_excerpt_as_support` |
| `table_cell` range reversed | `invalid_profile` |
| `document_span` index zero | `invalid_profile` |
| `table_cell` formula pin names another formula | margin card `unscoped` |
| `table_cell` range widened to include the corrected cell | memo `changed` |
| `document_span` quote altered on the dependency edge | `verbatim_quote_mismatch` |

The referral and chat-share probes use values from the profile's own detection lists (`REFERRAL_VALUES`, `CHAT_SHARE_ENTRIES`), because those lists are what the rules detect. They appear only in `expected.json`, never in a record.

## Files

| Path | Role |
|---|---|
| `source/` | The retained snapshot bytes. Git stores them unconverted (`-text -eol`) |
| `artifacts/<id>.r1.<ext>` | Each descriptor's exact bytes, also unconverted |
| `records/<id>.r<revision>.json` | The 12 records |
| `expected.json` | Content and record identities, the hygiene findings, the impact statuses and the probes |
