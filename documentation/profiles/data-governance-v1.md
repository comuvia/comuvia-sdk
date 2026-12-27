# Paper-First Profile Specification: `org.comuvia.data-governance/v1`

Status: **PAPER-FIRST SPECIFICATION & SYNTHETIC SAMPLE (`B-104`, 2026-12-20)** — outside `packages/comuvia/src/` per SDK Roadmap Principle 9.
Namespace key: `extensions["org.comuvia.data-governance/v1"]`
JSON Schema: [`schemas/data-governance.v1.schema.json`](schemas/data-governance.v1.schema.json)
Synthetic fixture: [`../../fixtures/synthetic/data-governance/`](../../fixtures/synthetic/data-governance/)
Reference sample checker (outside wheel): [`../../tools/check_governance_profiles.py`](../../tools/check_governance_profiles.py)

## 1. Purpose and Explicit Non-Goals

`org.comuvia.data-governance/v1` records verifiable technical data-governance metadata on `comuvia/0.1` `resource_snapshot` and `artifact_descriptor` records without modifying any frozen `comuvia/0.1` core schema:
- sensitivity classification (`classification`),
- recorded licence/terms identifier (`licence_id`) and explicit inspection date (`terms_checked_at`),
- permitted downstream uses (`permitted_uses`, including `"no_model_training"` and `"eval_only"`),
- retention horizon (`retention_until`), and
- data origin (`origin_class`: `"human"`, `"synthetic"`, or `"mixed"`) with strict downstream propagation.

### Explicit Non-Goals
- **Technical control evidence only — never legal advice or statutory sign-off:** Passing a structural check on `org.comuvia.data-governance/v1` proves only that the recorded metadata, digests, dates, and declared propagation rules are internally consistent. It never constitutes legal compliance with privacy, consumer-data, copyright, or AI-transparency statutes (`CCPA/CPRA`, `CA AB 2013`, `CO SB 26-189`, `TX TRAIGA`, `OMB M-25-22`) or accredited `ISO/IEC 42001` certification.
- **Zero runtime dependencies & zero network calls:** Offline JSON validation only.
- **Two-consumer promotion gate:** Remains outside `packages/comuvia/src/comuvia/profiles/` until two distinct consumers (e.g., creative media / book-and-video edition pipelines and global macroeconomic open-data research compilations) validate the profile in production.

## 2. Profile Fields (`extensions["org.comuvia.data-governance/v1"]`)

| Field | Required | Allowed Values | Unknown / Missing Rule |
|---|---|---|---|
| `profile` | Yes | `"data-governance/1"` | Must equal `"data-governance/1"`. |
| `classification` | Yes | `"public"`, `"internal"`, `"confidential"`, `"regulated_pii_phi"`, or `{"unknown": "<code>"}` / `{"withheld": "<code>"}` | Absent or `unknown` is **never** coerced to `"public"`. |
| `licence_id` | Yes | Non-empty string (SPDX identifier such as `"CC0-1.0"`, `"Apache-2.0"`, `"US-PD-17USC105"`, or recorded-terms ID) or `{"unknown": "<code>"}` | Absent or `unknown` is **never** read as permissive redistribution. |
| `terms_checked_at` | Yes | ISO date (`YYYY-MM-DD`) or RFC 3339 timestamp, or `{"unknown": "<code>"}` | If `{"unknown": ...}`, strict policy checks report `missing_terms_checked_at`. |
| `permitted_uses` | Yes | Non-empty unique sorted list of `"eval_only"`, `"rag_only"`, `"no_model_training"`, `"internal_analytics"`, `"public_redistribution"`, or `{"unknown": "<code>"}` | `eval_only` must not co-occur with `public_redistribution` unless explicitly scoped; `no_model_training` forbids downstream model-training runs (`prohibited_training_use`). |
| `retention_until` | Yes | ISO date (`YYYY-MM-DD`), RFC 3339 timestamp, `"indefinite"`, or `{"unknown": "<code>"}` | Compared against caller-supplied `as_of` date (never system wall-clock); expired records report `retention_expired`. |
| `origin_class` | Yes | `"human"`, `"synthetic"`, `"mixed"`, or `{"unknown": "<code>"}` | **Never** defaults to `"human"`. Missing or `unknown` stays `unknown` (`unknown_origin_class`). |
| `intended_use` | Optional | `"model_training"`, `"rag_retrieval"`, `"evaluation"`, `"analytics"`, `"publication"` | Declared on derived `artifact_descriptor` records so upstream `permitted_uses` restrictions can be checked mechanically. |
| `domain_category` | Optional | `"creative_media_entertainment"`, `"global_economy_macro_research"`, `"scientific_editorial_provenance"`, `"general_software"`, or `{"unknown": "<code>"}` | Tags the portfolio domain boundary (e.g. separating creative media/entertainment workloads from global macroeconomic research); cross-domain dependency mixing without explicit classification triggers `mixed_domain_category`. |

## 3. Downstream Propagation Rules (`org.comuvia.dependencies/v1..v3` Integration)

When a derived `artifact_descriptor` or `resource_snapshot` declares upstream inputs via `org.comuvia.dependencies/v1..v3`:

1. **Origin propagation (Roadmap Principle 4):**
   - If any upstream input has `origin_class` as `{"unknown": ...}` / `{"withheld": ...}` (or lacks `data-governance/1`), the derived record may not claim `"human"` or `"synthetic"` (`origin_propagation_violation`).
   - If upstream inputs combine `"human"` and `"synthetic"` (or any input is `"mixed"`), the derived record must declare `"mixed"`, never `"human"` or `"synthetic"` (`origin_propagation_violation`).
2. **Training and evaluation restriction propagation:**
   - If a derived record declares `intended_use: "model_training"` and any upstream input carries `"no_model_training"` or `"eval_only"` in `permitted_uses` (or `permitted_uses` is `{"unknown": ...}`), verification reports `prohibited_training_use`.
   - To prevent multi-hop laundering, if any upstream input carries `"no_model_training"` or `"eval_only"` in `permitted_uses`, a derived record's concrete `permitted_uses` list must preserve those restrictions (`prohibited_training_use` if stripped).
3. **Classification floor & portfolio domain separation:**
   - Severity order: `public < internal < confidential < regulated_pii_phi`. Unless an explicit redaction/de-identification assessment is pinned, a derived record declaring a lower classification than an upstream input reports `classification_downgrade`.
   - If a derived record declares a concrete `domain_category` that differs from an upstream input's concrete `domain_category` (e.g., mixing `"global_economy_macro_research"` inputs into a `"creative_media_entertainment"` job), verification reports `mixed_domain_category` so mixed workloads halt for explicit review.
