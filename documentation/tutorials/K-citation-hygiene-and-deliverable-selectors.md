# Tutorial K: citation hygiene and deliverable selectors

`comuvia` 0.1.4 adds two application profiles, both additive to `comuvia/0.1`:

- `org.comuvia.citation-hygiene/v1` (`comuvia.profiles.citation_hygiene`): offline URL inspection, authority-tier and retention rules on claims, verbatim quotes checked against verified bytes, and a record of cited upstream sources that were not analysed.
- `org.comuvia.dependencies/v3` (`comuvia.profiles.dependencies`): two more structured selections, `table_cell` and `document_span`, for spreadsheets and documents.

Everything runs offline against the installed `comuvia` wheel and the synthetic fixture in `fixtures/synthetic/citation-hygiene-and-selectors/`:

```sh
python tutorial_k_citation_hygiene.py --fixtures <repo>/fixtures/synthetic --work <empty directory>
```

The script checks every statement below and stops at the first one that does not hold.

## 1. Inspecting a URL offline

`inspect_url(url, domain_tiers=None)` reads the URL text only. It never fetches anything.

- **Referral parameters.** A parameter named `utm_source`, `utm_medium`, `utm_campaign`, `ref`, `source` or `referrer` whose lowercased value equals one of `REFERRAL_VALUES` is an AI-assistant referral. `canonical_url` drops only those `name=value` pairs; every other pair, and the fragment, stays byte for byte. `?id=7&utm_source=<a referral value>#table-2` becomes `?id=7#table-2`. A value outside the list (`utm_source=newsletter`) is not a referral.
- **Chat-share links.** A URL under one of `CHAT_SHARE_ENTRIES` is a link to a chat transcript, not to a source. It has no strippable target, so `canonical_url` is `""`.
- **Bare homepages.** `https://filings.example.org/` names a site, not a document.
- **Authority tier.** The built-in table holds only the public-sector suffixes `.gov`, `.mil`, `.gov.uk`, `.gc.ca`, `.gov.au` and `.europa.eu` (`primary_official`). Every other host is `general_web` unless the caller's `domain_tiers` says otherwise. Which outlet, platform or publisher belongs to which tier is the caller's policy, never the SDK's. The fixture's caller table marks `posts.example.net` as `unverified_ugc`.

A tier is a declared classification, not a judgement of truth.

A `domain_tiers` entry is a host made of letters, digits and hyphens (one leading dot is allowed, as in `.gov`), optionally followed by `/path`. An entry that could never match a URL (a scheme, a port, user info, a wildcard such as `*.example.org`, or a `?` or `#` in the path), or one that repeats another after letter case, dots and a trailing slash are normalised, is refused with `invalid_citation_profile`, so a caller's policy is never silently skipped.

**Limitation.** Hosts and paths are compared as written. A percent-encoded host or path (`%2E` for a dot, `/%73hare/`), or a path in another letter case, is not decoded or folded, so it does not match a wrapper or tier entry.

## 2. The fixture's report

`check_citation_hygiene(records, contents=..., domain_tiers=...)` returns sorted `HygieneIssue(record, pointer, code, severity, canonical_url)` findings. On the fixture it returns one: an `unverified_upstream` **warning** (section 4). `verify_bundle` runs the same check whenever a record carries the extension, and reports only error-severity findings as issues, so the fixture's bundle is `ok`.

Quotes are checked only against bytes whose digest matches the cited record. Bytes that do not match are never read.

## 3. Rules on claims

A claim is a `source_assertion` or an `artifact_descriptor` with a `claim_criticality`. For `institutional_factual` and `quantitative` claims (an assertion without one counts as `institutional_factual`), each cited `resource_snapshot` must not be:

| Finding | When |
|---|---|
| `authority_tier_mismatch` | its tier is `unverified_ugc` (a snapshot may declare a higher tier with an `authority_override_reason`) |
| `unretained_primary_claim` | its bytes were not retained |
| `bare_homepage_citation` | its locator is a bare homepage |

`strict=False` turns these into warnings. `opinion_disclosed` and `contextual` claims are exempt. Referral and chat-share locators (`llm_referral_leak`, `chat_share_wrapper_url`) are always errors, and `verbatim_quote_mismatch` covers an assertion's quote and selector, a citation's quote, and a quoted `dependencies/v3` edge. The tutorial produces each finding from one change: four locator revisions of the filing (with `revise(..., repin=...)` for the records that cite it), the memo citing the unretained article directly, and two words changed in a slide quote.

## 4. A cited source that was not analysed

The fictional analyst's post links to a news article. The article's terms restrict automated use, so it was not analysed. The records say so without holding any of its text:

- The article is a **reference-only snapshot**: its URL as `locator`, `content.retained` false, `byte_length` and `digest` `{"unknown": "not_retrieved"}`, `captured_assets` `[]`, `not_captured` `["source_text"]`.
- The analyst's assertion carries a `cites` entry: a `selector` locating the link in the post (`exact`, `prefix`, `suffix`), the `source` pin, an `identification` (`link_in_source`, confidence `exact`, which is allowed only because the article's locator occurs verbatim in the selector), and an `analysis` of `not_analysed` with reason `terms_restrict_automated_use` and the `terms` page that was read.
- The volumes card cites the assertion with `upstream_disclosed: true`: its public text says the upstream source was not analysed.

Then:

- Supported only by unanalysed upstream sources, the card gets `unverified_upstream` as a **warning**.
- Without `upstream_disclosed`, a `quantitative` claim with no other retained support gets it as an **error** under `strict=True`.
- A person's reading, `human_reviewed` with a `review` of `{reviewer_role, reviewed_at, finding: "consistent"}`, clears it. The record never holds the reviewed text.
- An assertion marked `excerpt_of_upstream: true` reproduces the upstream text instead of stating the analyst's own words; citing it as support is `upstream_excerpt_as_support`.

The reasons are neutral codes (`terms_restrict_automated_use`, `paywall`, `not_retrieved`, `not_identified`, `unavailable`). Which source falls under which reason is the consuming system's policy; an `analysis` may name that policy as an opaque `{"id", "digest"}`.

## 5. Deliverable selectors (`org.comuvia.dependencies/v3`)

| `selection.kind` | Keys | Slice compared between revisions |
|---|---|---|
| `table_cell` | `sheet`, `range` (A1, e.g. `C14:F14`), optional `header`, `formula_sha256` | The present cells in the rectangle, from tabular JSON (`sheets` → `cells` or a row grid) or CSV (`sheet` `"csv"` or `"default"`). With `formula_sha256`, every present cell's formula must match the pin |
| `document_span` | `locator_kind`, `block_id`, optional `index`, `quote` | The block in a JSON block map (`blocks`), or its uniquely anchored quote; in plain text, the quote |

Build them with `table_cell_selector` and `document_span_selector`; both refuse a bad value with `invalid_selector` (for example the reversed range `F14:C14`). Under `v2` these kinds are refused (`invalid_profile`), so `v2` is unchanged.

The fixture's model correction changes only `P&L!C20`. `impact(records, model_r2, contents=...)` reports the memo (`C14:F14`) and the margin card (`C14`, formula pinned) `unchanged`, and the dredging-reserve card (`C20`) `changed`. Bytes that are neither JSON nor text, such as a ZIP container, are `unscoped`.

Three consequences of the rules:

- A range that lies outside both revisions' data selects no cells in either, so it is `unchanged`: absent cells are compared as absent.
- On a range of several cells, `formula_sha256` passes only if every formula present in the range is the same text. Relative formulas such as `=C12/C10*100` and `=D12/D10*100` differ, so a pinned multi-cell range over them is `unscoped`; pin single cells instead. A CSV holds no formulas, so the pin has no effect there.
- A quote that cannot be read (bytes that are not UTF-8, a JSON object that is not a block map, a block without `text`) is unresolvable, not wrong: `impact` reports `unscoped`, and the hygiene check skips it rather than reporting `verbatim_quote_mismatch`.

## 6. The command line

```sh
comuvia --json bundle verify bundle.jsonl --content-map content-map.json --require-content --citation-hygiene
```

`--citation-hygiene` runs the check over the whole bundle even when no record carries the extension. Without it, a bundle with no `citation-hygiene/v1` record is checked exactly as before.
