# Paper-First Profile Specification: `org.comuvia.ai-system-run/v1`

Status: **PAPER-FIRST SPECIFICATION & SYNTHETIC SAMPLE (`B-104`, 2026-12-20)** — outside `packages/comuvia/src/` per SDK Roadmap Principle 9.
Namespace key: `extensions["org.comuvia.ai-system-run/v1"]`
JSON Schema: [`schemas/ai-system-run.v1.schema.json`](schemas/ai-system-run.v1.schema.json)
Synthetic fixture: [`../../fixtures/synthetic/ai-system-run/`](../../fixtures/synthetic/ai-system-run/)
Reference sample checker (outside wheel): [`../../tools/check_governance_profiles.py`](../../tools/check_governance_profiles.py)

## 1. Purpose and Explicit Non-Goals

`org.comuvia.ai-system-run/v1` pins the execution identity, tool scope, autonomy envelope, adaptation mode, and reproducibility class of an AI model, agent, or automated pipeline run on `comuvia/0.1` records (`artifact_descriptor`, `assessment`, `interpretation`, `forecast`, or `evaluation`) without changing frozen `comuvia/0.1` core schemas. It aligns with SDK Roadmap Principle 3, `NIST CAISI` AI Agent Standards, scientific model-lineage reproducibility, and `ISO/IEC 42001` operational controls across creative media rendering, editorial verification, and global macroeconomic research.

### Explicit Non-Goals
- **Technical control evidence only — never legal or certification sign-off:** Validating an `ai-system-run/1` extension proves structural completeness and cross-record pin consistency offline. It never certifies `ISO/IEC 42001` conformity or statutory compliance (`CO SB 26-189`, `TX TRAIGA`, `CA SB 53`, `OMB M-25-21`).
- **Zero runtime enforcement gateway or network dependency:** Records what ran and checks declared bounds offline; runtime sandboxing belongs to the host execution environment.
- **Two-consumer promotion gate:** Remains outside `packages/comuvia/src/comuvia/profiles/` until validated by two real consumers (e.g., unattended macroeconomic data/simulation pipelines and creative media/editorial production workflows).

## 2. Profile Fields (`extensions["org.comuvia.ai-system-run/v1"]`)

| Field | Required | Allowed Values | Unknown / Missing Rule |
|---|---|---|---|
| `profile` | Yes | `"ai-system-run/1"` | Must equal `"ai-system-run/1"`. |
| `model_id` | Yes | Non-empty string (e.g., `"ibm-granite/granite-3.1-8b-instruct"`, `"deterministic-pipeline/python-3.13"`) or `{"unknown": "<code>"}` | Explicit `unknown` marker required when provider hides model ID. |
| `model_snapshot` | Yes | `"sha256:<64hex>"`, immutable provider checkpoint ID, `{"unknown": "not_applicable"}` (pure deterministic code), or `{"unknown": "<code>"}` | Distinguishes pinned weights from mutable hosted aliases. |
| `prompt_digest` | Yes | `"sha256:<64hex>"`, `{"unknown": "not_applicable"}`, or `{"unknown": "<code>"}` | Must match retained prompt snapshot digest when pinned via `prompt_snapshot`. |
| `prompt_snapshot` | Optional | Pinned `reference_to(resource_snapshot)` | When supplied, must resolve in the bundle to a `resource_snapshot` whose `content.digest` equals `prompt_digest` (`prompt_snapshot_mismatch` otherwise). |
| `code_digest` | Yes | `"sha256:<64hex>"` or `"git-tree:<40hex>"` or `{"unknown": "<code>"}` | Identifies exact executing code tree or script digest. |
| `tool_scope` | Yes | Object `{"allowed_actions": [<sorted non-empty strings>], "network_access": "none" \| "allowlisted_readonly" \| "external_write"}` | Declares the bounded action and network envelope of the run. |
| `autonomy_tier` | Yes | `"T0"`, `"T1"`, `"T2"`, `"T3"`, `"T4"`, or `{"unknown": "<code>"}` | Missing or `{"unknown": ...}` reports `missing_autonomy_tier`. |
| `seed` | Yes | Integer (`0..2^53-1`) or `{"unknown": "not_applicable"}` / `{"unknown": "<code>"}` | Explicit when stochastic sampling uses a fixed PRNG seed. |
| `reproducibility_class` | Yes | `"bitwise"`, `"statistical"`, `"none"` | `"bitwise"` requires a concrete `code_digest` and forbids unresolved `unknown` `model_snapshot` (unless `not_applicable`). |
| `adaptation_mode` | Optional | `"fixed"`, `"precompiled_branch"`, `"dynamic_generation"` | Distinguishes Mode A fixed implementations (`"fixed"`), Mode A closed precompiled alternatives (`"precompiled_branch"`, requiring `selected_branch_id`), and Mode B runtime code/schema/config generation (`"dynamic_generation"`, forbidden on unattended `T0`–`T2` runs via `unattended_dynamic_adaptation_forbidden`). |
| `selected_branch_id` | Optional | Non-empty string | Required when `adaptation_mode == "precompiled_branch"` (logs which pre-approved compiled route/header branch matched); forbidden when `adaptation_mode == "fixed"`. |
| `human_approval` | Optional | Pinned `reference_to(assessment)` (`verdict: "supported"`, `checker` starting with `"person:"`) or `reference_to(artifact_descriptor)` (`content_schema: "edition-review/1"`, `review_status` `"current"` & `"approved"` by a human reviewer) | **Mandatory for `T3` and `T4` runs** whenever `tool_scope.network_access == "external_write"`; must resolve to an **un-superseded** current revision (`t3_unapproved_external_write` otherwise). |

## 3. Autonomy Tier Definitions (`T0`–`T4`)

- **`T0` (Read-Only Analysis):** Inspects pinned inputs and emits local diagnostic reports; mutates zero state.
- **`T1` (Local Staging / Draft):** Writes candidate artifacts or records to an isolated staging store; zero live/external side effects.
- **`T2` (Bounded Reversible Local Automation):** Executes scheduled local data checks or store appends within pre-registered contract gates; halts automatically on schema/semantic drift.
- **`T3` (Human-Gated External Release):** Prepares or executes public/external publication only when bound to a current, approved `edition-review/1` human approval record.
- **`T4` (High-Impact / Consequential Action):** Requires dual independent human authorization outside single-agent credentials.
