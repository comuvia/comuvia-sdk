"""Comuvia: offline, provider-neutral evidence and prediction records.

Implemented: the nine comuvia 0.1 record types as packaged JSON Schemas (with PEP 561
TypedDict definitions in ``comuvia.types``), strict parsing, single-record validation
with named refusal codes, envelope/content/marker and pin-cascade builders
(``new_record``, ``revise`` with ``repin``, ``stale_pins``), RFC 8785 canonicalization,
content and record digests, runtime wheel identity (``runtime_identity``), identity and
selector verification plus deterministic quote locating and audiovisual ``media_time``
checks (``locate_quote``, ``check_selector``), detached OpenTimestamps proof parsing
(``comuvia.ots``, never verified against a block chain), validated application profiles
(``comuvia.profiles.dependencies`` v1/v2/v3 with selection-aware impact, including
``table_cell`` and ``document_span`` selectors built by ``table_cell_selector`` and
``document_span_selector``; ``comuvia.profiles.edition_review``;
``comuvia.profiles.citation_hygiene``; ``comuvia.profiles.amendment``;
``comuvia.profiles.claim_support``; and ``comuvia.profiles.page_evidence``), whole-bundle
verification and independent expectations (``verify_bundle``, ``check_embedded``,
``expectation``, ``check_expectation``), the checks a correction touches
(``affected_checks``), a fixed rule for cleaning extracted text (``clean_text``), a
single-writer append-only record store with canonical JSONL export/import, tamper-evident
checkpoints and optional profile enforcement, the result of a fresh build added to a store
as revisions of what changed (``plan_rebuild``, ``apply_rebuild``), eligibility
and the binary-brier-v1 rule with named exclusions, reproduction of stored evaluations,
and the ``comuvia`` command-line interface. There is no aggregate score, no network
access and no runtime dependency.
"""

__version__ = "0.1.6"

from .builders import (
    StalePin,
    descriptor_content,
    is_not_applicable,
    new_record,
    not_applicable_marker,
    revise,
    snapshot_content,
    stale_pins,
    unretained_content,
)
from .bundle import (
    BundleReport,
    check_embedded,
    check_expectation,
    expectation,
    preflight,
    verify_bundle,
)
from .checks import affected_checks
from .cleaning import TEXT_CLEANING, clean_text
from .commitments import (
    MERKLE_SCHEME,
    SALTED_COMMITMENT_SCHEME,
    SALTED_DIGEST_SCHEME,
    merkle_inclusion_proof,
    merkle_leaf_hash,
    merkle_root,
    project_records,
    salted_commitment,
    salted_digest_commitment,
    scan_egress,
    verify_merkle_inclusion_proof,
    verify_salted_commitment,
    verify_salted_digest_commitment,
)
from .evaluation import (
    CandidateResult,
    EvaluationReport,
    Reproduction,
    ScoringRule,
    evaluate,
    evaluation_records,
    load_rule,
    reproduce,
)
from .export import (
    DEFAULT_IN_TOTO_PREDICATE_TYPE,
    IN_TOTO_STATEMENT_TYPE,
    export_in_toto,
    export_prov_json,
)
from .history import latest_revisions
from .identity import (
    ReferenceCheck,
    Verification,
    canonicalize,
    content_digest,
    is_marker,
    iter_references,
    parse_json,
    record_digest,
    reference_to,
    resolve_pointer,
    revision_conflicts,
    runtime_identity,
    verify,
)
from .issues import Issue, RefusalError
from .rebuild import RebuildPlan, RebuildStep, apply_rebuild, plan_rebuild
from .report import REPORT_SCHEMA, render_markdown, verification_report
from .selectors import (
    SelectorCheck,
    check_selector,
    document_span_selector,
    locate_quote,
    parse_a1_range,
    table_cell_selector,
)
from .store import RecordStore, StoreEntry, StoreReport
from .validation import RECORD_TYPES, SCHEMA_VERSION, load_record, schema_dir, schema_files, validate

__all__ = [
    "BundleReport",
    "CandidateResult",
    "DEFAULT_IN_TOTO_PREDICATE_TYPE",
    "EvaluationReport",
    "IN_TOTO_STATEMENT_TYPE",
    "Issue",
    "MERKLE_SCHEME",
    "RECORD_TYPES",
    "REPORT_SCHEMA",
    "RebuildPlan",
    "RebuildStep",
    "RecordStore",
    "ReferenceCheck",
    "RefusalError",
    "Reproduction",
    "SALTED_COMMITMENT_SCHEME",
    "SALTED_DIGEST_SCHEME",
    "SCHEMA_VERSION",
    "ScoringRule",
    "SelectorCheck",
    "StalePin",
    "StoreEntry",
    "StoreReport",
    "TEXT_CLEANING",
    "Verification",
    "affected_checks",
    "apply_rebuild",
    "canonicalize",
    "check_embedded",
    "check_expectation",
    "check_selector",
    "clean_text",
    "content_digest",
    "descriptor_content",
    "document_span_selector",
    "evaluate",
    "evaluation_records",
    "expectation",
    "export_in_toto",
    "export_prov_json",
    "is_marker",
    "is_not_applicable",
    "iter_references",
    "latest_revisions",
    "load_record",
    "load_rule",
    "locate_quote",
    "merkle_inclusion_proof",
    "merkle_leaf_hash",
    "merkle_root",
    "new_record",
    "not_applicable_marker",
    "parse_a1_range",
    "parse_json",
    "plan_rebuild",
    "preflight",
    "project_records",
    "record_digest",
    "reference_to",
    "render_markdown",
    "reproduce",
    "resolve_pointer",
    "revise",
    "revision_conflicts",
    "runtime_identity",
    "salted_commitment",
    "salted_digest_commitment",
    "scan_egress",
    "schema_dir",
    "schema_files",
    "snapshot_content",
    "stale_pins",
    "table_cell_selector",
    "unretained_content",
    "validate",
    "verification_report",
    "verify",
    "verify_bundle",
    "verify_merkle_inclusion_proof",
    "verify_salted_commitment",
    "verify_salted_digest_commitment",
]
