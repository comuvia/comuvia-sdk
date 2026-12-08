# Tutorial L: post-release amendments and multi-destination remediation

`comuvia.profiles.amendment` (`org.comuvia.amendment/v1`) tracks post-release notes, scope boundaries, errata and retractions for an already-published edition without altering `comuvia/0.1` schemas or extending `org.comuvia.dependencies/v3`.

All data in this tutorial is synthetic (`fixtures/synthetic/post-release-amendment/`). Every command runs offline.

```sh
python documentation/tutorials/tutorial_l_amendments.py \
    --fixtures fixtures/synthetic --work ./tutorial-l
```

## Boundary with `edition-review/1`

- **`edition-review/1`** ([Tutorial G](G-reviewing-an-exact-edition.md)) governs **pre-release approval** — both for the original published edition (`rev-calder-q1-ed1`) and for the text of each post-release amendment itself (`rev-amnd-calder-001`, `rev-amnd-calder-002`).
- **`org.comuvia.amendment/v1`** governs **post-release lifecycle**: pinning the published span, separating non-error context from factual defects, checking that an `edition-review/1` approved the amendment before its first receipt, and aggregating per-destination observation receipts.

## 1. Two target shapes (no new `dependencies/v3` selector kinds)

An `edition-amendment/1` record (canonical RFC 8785 JSON stored as an `artifact_descriptor`) pins the published span in one of two ways:

1. **Pinned `source_assertion`** (`{"assertion": <pin>}`) — reused directly with `comuvia.check_selector(..., media_duration=..., timed_segments=...)`, which covers spoken audiovisual `media_time` spans as well as `text_quote` and `text_position` over retained transcripts.
2. **Pinned deliverable + `dependencies/v3` structured selector** (`{"pin": <pin>, "selector": <v3 selection>}`) — restricted to the closed `org.comuvia.dependencies/v3` kinds (`json_pointer`, `text_quote`, `byte_range`, `line_range`, `table_cell`, `document_span`). Passing `{"kind": "media_time", ...}` here is refused with `selector_invalid`.

## 2. Kinds, dispositions and field rules

`VALID_KIND_DISPOSITIONS` enforces four typed kinds:

| `kind` | Meaning | Allowed `disposition` | Extra rule |
|---|---|---|---|
| `clarification` | Explains phrasing or ambiguity without changing scope or factual truth | `addendum_only` | `scope_boundary` forbidden |
| `scope_note` | Declares an explicit inclusion/exclusion boundary | `addendum_only` | `scope_boundary` required (non-empty string) |
| `erratum` | Corrects a factual, numerical or citation error | `addendum_only`, `supersede_required` | `scope_boundary` forbidden |
| `retraction` | Withdraws a statement or edition | `supersede_required` | `addendum_only` refused |

Optional fields (`assessment`, `superseded_by`, `external_locator`, `supersedes`, withdrawal and waiver fields) are omitted when absent; supplying `null` is refused as `invalid_amendment`. `required_destinations` must be a non-empty, sorted, unique subset of the target `edition-review/1`'s `destinations`.

## 3. Pre-receipt review and observation receipts

Every active amendment requires an approved, current `edition-review/1` pinning it for all `required_destinations`, with `decided_at <= observed_at` of every `"recorded"` receipt (otherwise `unreviewed_amendment`).

Each `amendment-remediation/1` receipt is an **observation**, never offline verification:

- Timestamps are named `observed_at` (with `observed_by`), never `verified_at`.
- States are `recorded`, `pending`, `missing`, `waived` (requiring `waiver_reason` and `waived_by`), and `not_applicable`.
- Every `recorded` or `missing` receipt must pin an `observation_snapshot` (`resource_snapshot`) carrying either retained bytes verified by digest or an explicit `comuvia/0.1` unretained marker.
- Updates for one `(amendment_id, destination)` must chain via record `predecessor` revisions or an explicit `supersedes` pin; unchained duplicates are refused as `invalid_amendment`.
- A later revision with `state: "missing"` records a regression and re-opens `remediation_pending`.

## 4. Clearing `supersede_required` and withdrawing an amendment

- Setting `status: "withdrawn"` (with `withdrawal_reason`, `withdrawn_by`, `withdrawn_at`) removes an amendment from active counts, `unremediated` and `supersede_pending`.
- A `supersede_required` amendment moves an edition to `superseded` once an approved, current successor `edition-review/1` is pinned via `superseded_by` or chains via `predecessor` from the amended `edition-review/1`.

## 5. Command-line usage

```sh
comuvia --json bundle verify bundle.jsonl --content-map content-map.json --check-embedded
comuvia --json bundle amendments bundle.jsonl --content-map content-map.json --require-remediated
```

`comuvia bundle verify` validates amendment shapes, pins, review approval and selectors; `comuvia bundle amendments --require-remediated` exits `1` whenever any edition is `remediation_pending` or `supersede_required`.
