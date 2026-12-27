# comuvia changelog

## 0.1.6 — 2026-12-27

Additive statement-checking, labelled-fact, scanned-page, incremental-rebuild, verification-report, PROV/in-toto export, offline `.ots` caller-header, commitment/Merkle, and CLI-parity capabilities on the unchanged `comuvia/0.1` schema and `comuvia-store/1` layout. Zero runtime dependencies; every existing profile, rule, report and issue code is unchanged, and existing 0.1.0 to 0.1.5 records, stores and evaluations need no rebuild.

- **Checks after a correction (`comuvia.affected_checks`, `comuvia.checks`).** `affected_checks(records, changed, *, contents=None)` follows the pins of every `assessment` from a corrected record and reports, for the latest revision of each check, whether it is `affected`, `unaffected` or `unknown`. An affected check says what happened to the words it quotes: `changed`, `ambiguous`, `unscoped` (with a reason), `context_changed` or `unchanged`. Two quotes from one page are judged separately. Words cut out of a longer word or number do not count as still there (`$900` is not in `$9000`). A page that was withdrawn is `unscoped`, also when it keeps its digest. Corrected bytes count only when their digest matches the corrected record. Read-only, with a deterministic `affected-checks/1` report.
- **Claim support (`comuvia.profiles.claim_support`, `org.comuvia.claim-support/v1`).**
  - A statement or evidence quote may label the dates, amounts and numbers it states, and say what it rests on (`basis`) and when it holds (`true_as_of`, `valid_until`). A check may give one role per evidence item: `supports`, `contradicts`, `context` or `none_found`.
  - `check_claim_support(records, *, as_of=None)` compares facts that share a label (catching a wrong date even when that date appears elsewhere on the page under another label), reports labels the evidence lacks, flags values that cannot be compared, reports roles that conflict with the verdict, and checks statement expiry against caller-supplied `as_of`. Only current revisions are judged, and no verdict is ever changed.
  - `verify_bundle(check_profiles=True)` reports error-severity findings when a record carries the extension.
  - **Reason codes:** `invalid_claim_support`, `fact_text_mismatch`, `fact_differs`, `fact_not_in_evidence`, `fact_not_comparable`, `evidence_role_conflict` and `statement_expired`, in `CLAIM_SUPPORT_CODES`.
- **Text cleaning and page evidence (`comuvia.clean_text`, `comuvia.TEXT_CLEANING`, `comuvia.profiles.page_evidence`, `org.comuvia.page-evidence/v1`).**
  - `clean_text()` collapses runs of white space in extracted text into a single space using a fixed character table (`comuvia.text-cleaning/1`) so quotes spanning line breaks match deterministically across Python versions and operating systems; hyphenated words are not joined.
  - `org.comuvia.page-evidence/v1` lets a page record state its page label, original-file/image/raw-text digests, extraction method and tool, filing state, and `redacted_copy_of` pin (referencing the unredacted source snapshot),
    and lets a quote state its page, `0..10000` integer bounding rectangle on the page image, and reader note.
  - `check_page_evidence(records, *, contents=None, images=None, files=None, raw_texts=None)` verifies record-to-bytes agreement without opening images or PDFs, and `verify_bundle(check_profiles=True)` reports error-severity findings when present.
  - **Reason codes:** `invalid_page_evidence`, `page_label_mismatch`, `page_image_mismatch`, `cleaned_text_mismatch`, `page_not_described` and `evidence_not_filed`, in `PAGE_EVIDENCE_CODES`.
- **Rebuilding into a store (`comuvia.plan_rebuild`, `comuvia.apply_rebuild`, `RecordStore.append`).**
  - `plan_rebuild(stored, built, *, ignore=("recorded_by", "recorded_at"))` compares freshly built first revisions with latest stored revisions and returns a read-only `RebuildPlan` (`new`, `revised` or `unchanged` steps with cascaded pins, unreferenced stored records, and unresolved extension pins).
  - `apply_rebuild(store, plan, *, check_profiles=False)` validates every planned record before writing the first byte, refuses a plan if the store moved since planning, and resumes an interrupted run. `RecordStore.append` checks trailing newline integrity from the tail of the index rather than scanning the full file.
  - **Reason codes:** `not_a_first_revision` and `store_changed`, in `REBUILD_CODES`.
- **Public traversal helpers and CLI parity (`comuvia.identity`, `comuvia.cli`).**
  - Promotes `iter_references(value, *, include_extensions=False)` and strict RFC 6901 `resolve_pointer(document, pointer)` into the public API.
  - Exposes `comuvia affected-checks`, `comuvia store rebuild [--apply]`, `comuvia clean-text`, `comuvia schema list|show`, `comuvia bundle report`, and `comuvia bundle export` on the `comuvia` CLI.
- **Verification Reports and ecosystem export adapters (`comuvia.report`, `comuvia.export`).**
  - `verification_report()` and `render_markdown()` produce structured Procedures & Findings reports (JSON or Markdown) summarizing bundle integrity, retained bytes, selectors, edition reviews, post-release amendments, issues and explicit non-claims.
  - `export_prov_json()` and `export_in_toto()` export validated `comuvia/0.1` bundles deterministically to W3C PROV-JSON and in-toto Statement v1 (`https://in-toto.io/Statement/v1`).
- **Offline OTS caller-header checks, salted commitments, RFC 6962 Merkle proofs and tiered egress projection (`comuvia.ots`, `comuvia.commitments`).**
  - `ots.verify_against_headers(proof, headers)` and `comuvia verify --ots <proof> --block-headers <headers.json>` compare computed Merkle roots offline against caller-supplied block headers (`proof_header_mismatch` on disagreement; `caller_header_verified` when matched, never querying Bitcoin or calendars).
  - `comuvia.commitments` adds constant-time `salted_commitment`/`verify_salted_commitment`, canonical `salted-sha256-v2` `salted_digest_commitment`/`verify_salted_digest_commitment`, RFC 6962 `merkle_leaf_hash`/`merkle_root`/`merkle_inclusion_proof`/`verify_merkle_inclusion_proof`, `project_records()` and `scan_egress()`.
- **Documentation and fixtures.** Tutorials M, N, O and P (including `calculation_example.py` for reproducible pinned-input calculations), synthetic fixtures `statement-checks`, `claim-support` and `page-evidence`, and sections 6–11 of the 0.1 records guide.

## 0.1.5 — 2026-12-07

Additive post-release amendment and multi-destination remediation profile on the unchanged `comuvia/0.1` schema and `comuvia-store/1` layout. Zero runtime dependencies; `org.comuvia.dependencies/v1`–`v3`, `edition-review/1`, `org.comuvia.citation-hygiene/v1`, `binary-brier-v1`, and every existing issue code are unchanged.

- **Post-release amendments and remediation (`comuvia.profiles.amendment`, `org.comuvia.amendment/v1`).**
  - **Boundary with `edition-review/1`:** `edition-review/1` governs pre-release approval (both for published editions and for the text of each post-release amendment itself); `org.comuvia.amendment/v1` governs post-release span targeting, typed kind/disposition lifecycle, and append-only multi-destination observation receipts.
  - **Target shapes (no new `dependencies/v3` selector kinds):** `edition-amendment/1` targets either a pinned `source_assertion` (checked directly via `check_selector(..., media_duration=..., timed_segments=...)`, covering audiovisual `media_time` spans) or a pinned deliverable plus an existing `org.comuvia.dependencies/v3` structured selector (`json_pointer`, `text_quote`, `byte_range`, `line_range`, `table_cell`, `document_span`). `dependencies/v3` stays closed.
  - **Kinds, dispositions and strict field rules:** `VALID_KIND_DISPOSITIONS` pairs `clarification` (`addendum_only`, `scope_boundary` forbidden), `scope_note` (`addendum_only`, non-empty `scope_boundary` required), `erratum` (`addendum_only` or `supersede_required`), and `retraction` (`supersede_required` only; `addendum_only` refused). Optional fields must be omitted rather than set to `null`; `required_destinations` must be a non-empty, sorted, unique subset of the target `edition-review/1`'s `destinations`.
  - **Pre-receipt review approval:** Every active amendment requires an approved, current `edition-review/1` pinning it for all `required_destinations` with `decided_at <= observed_at` of every `"recorded"` receipt (else `unreviewed_amendment`).
  - **Observation receipts, regression and lifecycle:** `amendment-remediation/1` receipts record `observed_at` and `observed_by` (never `verified_at` or `"verified"`), require an `observation_snapshot` (retained bytes verified by digest or an explicit `comuvia/0.1` unretained marker) for `"recorded"` and `"missing"` states, chain updates per `(amendment_id, destination)` via record `predecessor` or explicit `supersedes` (unchained duplicates are refused), re-open `remediation_pending` on a `"missing"` regression, and require `waiver_reason` and `waived_by` for `"waived"`. Amendments support explicit `status: "withdrawn"` (with `withdrawal_reason`, `withdrawn_by`, `withdrawn_at`) and clear `supersede_required` into `"superseded"` via `superseded_by` or a successor `edition-review/1` `predecessor` chain.
  - **Whole-bundle verification and CLI (`comuvia.bundle`, `comuvia.cli`):** `verify_bundle(..., check_profiles=True)` validates amendment and remediation shapes, pins, pre-receipt review approval and selectors when present (accepting optional `media_durations` and `timed_segments`); `comuvia bundle amendments <target> [--review-id <id>] [--content-map <map>] [--require-remediated]` reports deterministic status and exits `1` under `--require-remediated` when any edition is `remediation_pending` or `supersede_required`.
  - **Reason codes (`comuvia.reasons`):** Adds `invalid_amendment`, `unreviewed_amendment`, `target_missing`, `target_mismatch`, `selector_invalid`, `unremediated_destination`, and `supersede_pending` (reusing `selector_mismatch`) in `AMENDMENT_CODES`.

## 0.1.4 — 2026-11-30

Two additive application profiles and deliverable selectors on the unchanged `comuvia/0.1` schema and `comuvia-store/1` layout. Zero runtime dependencies; `org.comuvia.dependencies/v1` and `v2`, `binary-brier-v1` and every existing issue code are unchanged, and existing 0.1.0 to 0.1.3 records, stores and evaluations remain byte-for-byte compatible.

- **Deliverable selectors (`org.comuvia.dependencies/v3`, `comuvia.selectors`).**
  - `org.comuvia.dependencies/v3` keeps the `v2` envelope and adds two structured `selection` kinds: `table_cell` (`sheet`, A1 `range`, optional `header` and `formula_sha256`) and `document_span` (`locator_kind`, `block_id`, optional `index` and `quote`). An invalid `v3` selection is `invalid_profile` at the edge's `/selection`; `v2` still refuses the new kinds.
  - `impact(..., contents=...)` resolves `table_cell` in tabular JSON (`sheets` with `cells` or a row grid) and CSV (`sheet` `"csv"` or `"default"`), with a `formula_sha256` pin checked on every present cell, and `document_span` in a JSON block map (`blocks`) or, with a quote, in plain UTF-8 text. Other bytes are `unscoped`. The report's `profile` names the highest version present.
  - `parse_a1_range()`, `table_cell_selector()` and `document_span_selector()` build the selections and refuse bad values with `invalid_selector`.
- **Citation hygiene (`comuvia.profiles.citation_hygiene`, `org.comuvia.citation-hygiene/v1`).**
  - `inspect_url(url, *, domain_tiers=None)`, offline: AI-assistant referral parameters (exact name and lowercased value; `canonical_url` drops only the matching pairs, byte for byte, keeping the fragment), chat-share and AI-search wrapper links, bare homepages, and an authority tier. The built-in tier table holds only `.gov`, `.mil`, `.gov.uk`, `.gc.ca`, `.gov.au` and `.europa.eu` (`primary_official`); every other host is `general_web` unless the caller's `domain_tiers` says otherwise.
  - `check_citation_hygiene(records, *, contents=None, domain_tiers=None, strict=True, scope="bundle")` returns sorted `HygieneIssue` findings with nine codes: `llm_referral_leak`, `chat_share_wrapper_url`, `authority_tier_mismatch`, `bare_homepage_citation`, `unretained_primary_claim`, `verbatim_quote_mismatch`, `invalid_citation_profile`, `unverified_upstream` and `upstream_excerpt_as_support`. Quotes are checked only against bytes whose digest matches the cited record; `strict` changes severity only. A finding whose record label is `#<position>` names a record that could not be indexed (a missing or mistyped `record_type`, `id` or `revision`); its pointer names the field.
  - Cited upstream sources that were not analysed: `cites` on a `source_assertion` (the citation's selector, a pin to a reference-only snapshot or `{"unknown": "not_identified"}`, how it was identified, and whether it was `analysed`, `not_analysed` for a neutral reason, or `human_reviewed`), `excerpt_of_upstream`, and `upstream_disclosed` on a claim's citation.
- **Whole-bundle verification (`comuvia.bundle`, `comuvia.cli`).** `verify_bundle()` runs the hygiene check when a record carries the profile (on those records and the snapshots they cite) or with `check_hygiene=True` (whole bundle), takes `domain_tiers`, reports error-severity findings as issues and sets `BundleReport.hygiene_checked`. `comuvia bundle verify --citation-hygiene` sets `check_hygiene`, and the text summary of `comuvia bundle verify` now ends with `, hygiene=True` or `, hygiene=False`. A `domain_tiers` table the profile refuses raises `RefusalError` (`invalid_citation_profile`) whether or not the check runs.
- **Known behaviour.**
  - Hosts and paths are compared as written: a percent-encoded host or path, or a path in another letter case, is not decoded or folded, so it does not match a wrapper or tier entry.
  - `verify_bundle` reports a wrong verbatim quote on an assertion twice: once by the core selector check and once as `verbatim_quote_mismatch`.
  - A `table_cell` range outside both revisions' data is `unchanged`. On a multi-cell range, `formula_sha256` passes only if every formula in it is the same text, so relative formulas end `unscoped`; on CSV the pin has no effect.

## 0.1.3 — 2026-11-20

Additive profile validation, selection-aware correction impact, pin-cascade/content builders, deterministic quote locating, audiovisual `media_time` verification, whole-bundle verification and runtime wheel identity on the unchanged `comuvia/0.1` schema and `comuvia-store/1` layout. Zero runtime dependencies; existing 0.1.0, 0.1.1 and 0.1.2 records, stores and evaluations remain byte-for-byte compatible.

- **Packaged profiles and selection-aware impact (`comuvia.profiles`).**
  - `comuvia.profiles.dependencies` ships `org.comuvia.dependencies/v1` (`check_bundle`, `impact`) and adds `org.comuvia.dependencies/v2` with structured `selection` descriptors (`json_pointer`, `text_quote`, `byte_range`, `line_range`) so `impact(..., contents=...)` reports `selection_status` (`unchanged`, `changed`, `unscoped`) on affected dependents when a container is revised, while treating `meaning_changed` as `changed` even on identical bytes.
  - `comuvia.profiles.edition_review` ships `edition-review/1`, `review-summary/1` and `contribution/1` (`review_status`).
  - Opt-in profile and extension-pin checking added to `verify(..., check_profiles=True)`, `RecordStore.append(..., check_profiles=True)`, `RecordStore.import_jsonl(..., check_profiles=True)`, `RecordStore.verify(..., check_profiles=True)` and CLI `comuvia verify --profiles` / `comuvia store append|import|verify --profiles`.
- **Pin-cascade, content and marker builders (`comuvia.builders`, `comuvia.identity`).**
  - `revise(..., repin=(), require_change=False, enforce_monotonic_time=False)` moves exact `reference_to(old)` pins across core fields and `extensions` onto a successor revision (`not_a_successor`, `pin_not_found`, `no_change`, `recorded_before_predecessor`).
  - `stale_pins(records)` reports `superseded`, `mismatch` and `missing` pins across core fields and `extensions`.
  - `snapshot_content()`, `unretained_content()`, `descriptor_content()`, `not_applicable_marker()`, `is_not_applicable()` and `runtime_identity()` (recording the loaded wheel filename, SHA-256 and byte length without host filesystem paths).
- **Deterministic quote locating and audiovisual `media_time` verification (`comuvia.selectors`).**
  - `locate_quote(exact, content, *, context_chars=32, max_context_chars=256, occurrence=None, media_time=None)` locates verbatim quotes in UTF-8 bytes, widens prefix/suffix context when `occurrence` is explicitly specified, refuses missing or ambiguous quotes (`quote_mismatch`, `ambiguous_quote`), and returns a schema-valid `selector`.
  - `check_selector(..., media_duration=None, timed_segments=None, time_tolerance=0.5)` verifies `selector.media_time` (`start_seconds`, `end_seconds`) against media duration bounds and optional speech/caption segments.
- **Whole-bundle verification and independent expectations (`comuvia.bundle`, `comuvia.cli`).**
  - `verify_bundle()`, `check_embedded()`, `preflight()`, `expectation()` and `check_expectation()`, plus CLI `comuvia bundle verify` and `comuvia bundle expectation`.

## 0.1.2 — 2026-11-18

Additive usability, typing, store portability/checkpoint, and detached proof-parsing improvements on the unchanged `comuvia/0.1` schema and `comuvia-store/1` layout. Zero runtime dependencies; existing 0.1.0 and 0.1.1 records, stores and evaluations remain byte-for-byte compatible.

- **PEP 561 typing (`comuvia/py.typed`, `comuvia.types`).** Ships `py.typed` and `comuvia.types` (generated deterministically from `schemas/v0_1/*.json` by `tools/sync_vectors.py` and imported on demand).
- **Usability improvements.**
  - `schema_dir()` returns the packaged `v0_1` schema resource directory; `schema_files()` remains available as a deprecated alias with unchanged return type.
  - `new_record(record_type, id, *, data_origin, recorded_by, recorded_at, **fields)` and `revise(record, *, data_origin, recorded_by, recorded_at, **changes)` remove mechanical envelope boilerplate (`schema`, `revision`, `predecessor`) while requiring explicit provenance (`data_origin` is never silently inherited), refusing protected envelope overrides (`protected_field`), and validating through `validate()`.
  - Supplying `retained` inside `artifact_descriptor.content` still fails with `unrecognized_member` at `/content/retained` and now explains `"artifact_descriptor content always identifies retained bytes; omit 'retained'"`.
- **Store JSONL portability and tamper-evident checkpoints.**
  - `RecordStore.export_jsonl(path=None)` verifies the store and emits canonical RFC 8785 JSONL records in sequence order; `RecordStore.import_jsonl(source)` pre-validates parsing, schemas, references and revision conflicts across the whole batch before appending.
  - `RecordStore.checkpoint()` emits a `comuvia-checkpoint/1` prefix commitment over `index.jsonl`; `RecordStore.verify(checkpoint=...)` detects tail truncation, store replacement or prefix alteration (`checkpoint_mismatch`, `checkpoint_invalid`) while permitting later append-only extensions.
  - CLI subcommands added: `comuvia store export`, `comuvia store import`, `comuvia store checkpoint`, and `comuvia store verify --checkpoint`.
- **Neutral OpenTimestamps detached proof parser (`comuvia.ots`).**
  - `comuvia.ots` (`parse_proof`, `Proof`, `Attestation`, `ProofError`, `check_proof_digest`) parses `.ots` headers, bounded operation trees and attestations offline, and `comuvia verify --ots <proof.ots>` inspects standalone proofs or checks them alongside records/content (`proof_invalid`, `proof_digest_mismatch`). Attestations are never verified against Bitcoin or calendars (`timestamp_assurance` remains `"unavailable"`).

## 0.1.1 — 2026-10-14

A repair of invalid-input handling. Results for valid input are unchanged, byte for byte.

- **`evaluate`, `evaluation_records` and `reproduce` refuse invalid input.**
  - They run `validate` on every input record first, and on the evaluation passed to `reproduce`.
  - If any record is invalid, they raise `RefusalError` with every issue. Each pointer is prefixed with `/<index>`, the record's position in the input, or with `/evaluation`.
  - No partial report is returned. This is fail-closed: an invalid record that pairs with nothing still refuses the call.
  - In 0.1.0, records passed in memory were scored even when `validate` refused them, for example a probability of 1.2 or a `resolved_value` of 2. Records read from a store were already validated.
- **`validate` refuses non-finite numbers.** A NaN, `+inf` or `-inf` float at any schema-checked position gives `non_finite_number`, the code strict parsing already uses, and no range check runs on it.
  - In 0.1.0 an in-memory NaN passed `validate`.
  - **In-memory infinity changes code:** where 0.1.0 gave `out_of_range`, 0.1.1 gives `non_finite_number`.
  - Top-level `extensions` stay unchecked by `validate`, as before.
- **Records are JSON-shaped: arrays must be lists.** A tuple where the schema expects an array (for example `limitations=()`) is refused as `invalid_type`. 0.1.0's `evaluate` scored such records, although its `validate` already refused them.
- **No change** to the schemas, the `binary-brier-v1` descriptor, the reason vocabulary, `verify`, the store or the CLI.

## 0.1.0 — 2026-10-01

First release, published on PyPI on 2026-10-01 from tag `v0.1.0`. The copy of this file inside the 0.1.0 source distribution was written before the upload and still calls this version a release candidate.

- **Records.** Nine `comuvia/0.1` record types with packaged JSON Schemas: `resource_snapshot`, `source_assertion`, `interpretation`, `assessment`, `question`, `forecast`, `outcome`, `evaluation` and `artifact_descriptor`. Unknown and withheld markers, day-precision values, required `limitations` codes, and namespaced `extensions`.
- **Strict parsing and validation** with named refusal codes, including a fixed nesting limit of 64 and refusal of integer literals that binary64 would change.
- **Identity.** RFC 8785 canonicalization (in-repository encoder, checked against the RFC's examples and an independent implementation), SHA-256 record and content digests, references that carry digests, `verify`, `revision_conflicts` and `check_selector`.
- **Store.** `RecordStore`: single writer (an OS lock on a persistent `writer.lock`), append-only, crash-safe appends, a read-time latest view, and `verify`, which reports each problem by name and states the checkpoint detection limit.
- **Evaluation.** The packaged `binary-brier-v1` rule descriptor, version `1`, pinned by digest. Every failing eligibility check is reported, including unknown question members, indeterminate day-precision order and limitation exclusions. There is no aggregate score. `evaluation_records` and `reproduce` are included.
- **CLI.** The `comuvia` console script, with `--json` and exit codes 0/1/2, and no network command.
- **No runtime dependencies.** Apache-2.0.

Pre-release development versions (`0.1.0.dev0`) and their scoring-rule descriptors are not supported. An evaluation that pins a pre-release rule digest reproduces as `unavailable` (`rule_not_found`).
