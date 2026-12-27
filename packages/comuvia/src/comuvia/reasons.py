"""Reason-code vocabulary shared by parsing, validation, verification, storage and evaluation.

A *refusal* rejects invalid input; the record is never stored. A *verification* result
reports an identity check. An *exclusion* keeps a valid record but leaves it out of an
evaluation.
"""

# Strict JSON parsing (refused before canonicalization).
BYTE_ORDER_MARK = "byte_order_mark"
INVALID_UTF8 = "invalid_utf8"
INVALID_JSON = "invalid_json"
DUPLICATE_MEMBER = "duplicate_member"
LONE_SURROGATE = "lone_surrogate"
NON_FINITE_NUMBER = "non_finite_number"
NUMBER_OUT_OF_RANGE = "number_out_of_range"
INTEGER_OUT_OF_RANGE = "integer_out_of_range"
NESTING_TOO_DEEP = "nesting_too_deep"

# Record validation.
MISSING_REQUIRED_FIELD = "missing_required_field"
UNRECOGNIZED_MEMBER = "unrecognized_member"
UNSUPPORTED_SCHEMA_VERSION = "unsupported_schema_version"
UNKNOWN_RECORD_TYPE = "unknown_record_type"
NOT_AN_OBJECT = "not_an_object"
INVALID_TYPE = "invalid_type"
NULL_NOT_ALLOWED = "null_not_allowed"
INVALID_VALUE = "invalid_value"
OUT_OF_RANGE = "out_of_range"
INVALID_MARKER = "invalid_marker"
INVALID_TIMESTAMP = "invalid_timestamp"
INVALID_DATE = "invalid_date"
INVALID_PERIOD = "invalid_period"
INVALID_IDENTIFIER = "invalid_identifier"
INVALID_EXTENSION_KEY = "invalid_extension_key"
MALFORMED_DIGEST = "malformed_digest"
UNSUPPORTED_DIGEST_ALGORITHM = "unsupported_digest_algorithm"
INVALID_PREDECESSOR = "invalid_predecessor"
INVALID_SELECTOR = "invalid_selector"
INVALID_COVERAGE = "invalid_coverage"
INFORMATION_CUTOFF_AFTER_ISSUED_AT = "information_cutoff_after_issued_at"
RESOLUTION_DEADLINE_BEFORE_FORECAST_DEADLINE = "resolution_deadline_before_forecast_deadline"
PROTECTED_FIELD = "protected_field"
INVALID_CONTENT_INPUT = "invalid_content_input"
NOT_A_SUCCESSOR = "not_a_successor"
PIN_NOT_FOUND = "pin_not_found"
RECORDED_BEFORE_PREDECESSOR = "recorded_before_predecessor"
NO_CHANGE = "no_change"

# Identity and detached-proof verification.
RECORD_DIGEST_MISMATCH = "record_digest_mismatch"
CONTENT_DIGEST_MISMATCH = "content_digest_mismatch"
REFERENCE_DIGEST_MISMATCH = "reference_digest_mismatch"
REVISION_CONFLICT = "revision_conflict"
PROOF_INVALID = "proof_invalid"
PROOF_DIGEST_MISMATCH = "proof_digest_mismatch"
PROOF_HEADER_MISMATCH = "proof_header_mismatch"

# Selector check against retained bytes.
QUOTE_MISMATCH = "quote_mismatch"
SELECTOR_MISMATCH = "selector_mismatch"
AMBIGUOUS_QUOTE = "ambiguous_quote"

# Profile and bundle verification.
UNSUPPORTED_PROFILE_VERSION = "unsupported_profile_version"
INVALID_PROFILE = "invalid_profile"
UNSUPPORTED_ROLE = "unsupported_role"
DUPLICATE_PIN = "duplicate_pin"
OBSERVED_HAS_INPUTS = "observed_has_inputs"
DERIVED_WITHOUT_INPUTS = "derived_without_inputs"
ORIGIN_CONFLICT = "origin_conflict"
UNIT_CONFLICT = "unit_conflict"
LIMIT_EXCEEDED = "limit_exceeded"
MISSING_PIN = "missing_pin"
PIN_MISMATCH = "pin_mismatch"
MISSING_CONTENT = "missing_content"
EMBEDDED_REFERENCE_FAILED = "embedded_reference_failed"
EXPECTATION_FAILED = "expectation_failed"

# Citation hygiene (``org.comuvia.citation-hygiene/v1``, emitted by comuvia.profiles.citation_hygiene).
LLM_REFERRAL_LEAK = "llm_referral_leak"
CHAT_SHARE_WRAPPER_URL = "chat_share_wrapper_url"
AUTHORITY_TIER_MISMATCH = "authority_tier_mismatch"
BARE_HOMEPAGE_CITATION = "bare_homepage_citation"
UNRETAINED_PRIMARY_CLAIM = "unretained_primary_claim"
VERBATIM_QUOTE_MISMATCH = "verbatim_quote_mismatch"
INVALID_CITATION_PROFILE = "invalid_citation_profile"
UNVERIFIED_UPSTREAM = "unverified_upstream"
UPSTREAM_EXCERPT_AS_SUPPORT = "upstream_excerpt_as_support"

# Post-release amendments (``org.comuvia.amendment/v1``, emitted by comuvia.profiles.amendment).
INVALID_AMENDMENT = "invalid_amendment"
UNREVIEWED_AMENDMENT = "unreviewed_amendment"
TARGET_MISSING = "target_missing"
TARGET_MISMATCH = "target_mismatch"
SELECTOR_INVALID = "selector_invalid"
UNREMEDIATED_DESTINATION = "unremediated_destination"
SUPERSEDE_PENDING = "supersede_pending"

# Claim support (``org.comuvia.claim-support/v1``, emitted by comuvia.profiles.claim_support).
INVALID_CLAIM_SUPPORT = "invalid_claim_support"
FACT_TEXT_MISMATCH = "fact_text_mismatch"
FACT_DIFFERS = "fact_differs"
FACT_NOT_IN_EVIDENCE = "fact_not_in_evidence"
FACT_NOT_COMPARABLE = "fact_not_comparable"
EVIDENCE_ROLE_CONFLICT = "evidence_role_conflict"
STATEMENT_EXPIRED = "statement_expired"

# Page evidence (``org.comuvia.page-evidence/v1``, emitted by comuvia.profiles.page_evidence).
INVALID_PAGE_EVIDENCE = "invalid_page_evidence"
PAGE_LABEL_MISMATCH = "page_label_mismatch"
PAGE_IMAGE_MISMATCH = "page_image_mismatch"
CLEANED_TEXT_MISMATCH = "cleaned_text_mismatch"
PAGE_NOT_DESCRIBED = "page_not_described"
EVIDENCE_NOT_FILED = "evidence_not_filed"

# Rebuilding into an existing store (emitted by comuvia.rebuild).
NOT_A_FIRST_REVISION = "not_a_first_revision"
STORE_CHANGED = "store_changed"

# Record store: append refusals and writer lock.
NOT_A_STORE = "not_a_store"
STORE_EXISTS = "store_exists"
STORE_LOCKED = "store_locked"
READ_ONLY_STORE = "read_only_store"
UNRESOLVED_REFERENCE = "unresolved_reference"
INDEX_TORN = "index_torn"

# Record store verification.
MISSING_BODY = "missing_body"
BODY_DIGEST_MISMATCH = "body_digest_mismatch"
TORN_INDEX_LINE = "torn_index_line"
ORPHAN_BODY = "orphan_body"
DUPLICATE_INDEX_ENTRY = "duplicate_index_entry"
INDEX_ENTRY_INVALID = "index_entry_invalid"
INDEX_ENTRY_MISMATCH = "index_entry_mismatch"
INDEX_SEQUENCE_GAP = "index_sequence_gap"
UNEXPECTED_FILE = "unexpected_file"
LEFTOVER_TEMP_FILE = "leftover_temp_file"
CHECKPOINT_INVALID = "checkpoint_invalid"
CHECKPOINT_MISMATCH = "checkpoint_mismatch"

# Reproduction of a stored evaluation.
EVALUATION_INPUT_NOT_FOUND = "evaluation_input_not_found"
RULE_NOT_FOUND = "rule_not_found"

# Evaluation exclusions (emitted by comuvia.evaluation).
NO_DECLARED_PROBABILITY = "no_declared_probability"
CONDITIONAL_SCENARIO = "conditional_scenario"
NO_PINNED_QUESTION = "no_pinned_question"
NOT_A_FORECAST = "not_a_forecast"
QUESTION_MISMATCH = "question_mismatch"
UNIT_MISMATCH = "unit_mismatch"
ISSUED_AFTER_FORECAST_DEADLINE = "issued_after_forecast_deadline"
UNRESOLVED_OUTCOME = "unresolved_outcome"
AMBIGUOUS_OUTCOME = "ambiguous_outcome"
MISSING_REQUIRED_TIME = "missing_required_time"
INDETERMINATE_TIME_ORDER = "indeterminate_time_order"
ANNULLED_QUESTION = "annulled_question"
UNKNOWN_CONDITIONS = "unknown_conditions"
QUESTION_NOT_FOUND = "question_not_found"
NO_OUTCOME_RECORDED = "no_outcome_recorded"
MULTIPLE_OUTCOMES = "multiple_outcomes"
INCOMPLETE_QUESTION = "incomplete_question"
RETROSPECTIVE_REGISTRATION = "retrospective_registration"
RESOLUTION_RULE_INCOMPLETE = "resolution_rule_incomplete"

# Limitation codes recorded in question/forecast `limitations` (a record's own known limits).
# The scoring-rule descriptor states which of them exclude a forecast.
OUTCOME_PUBLISHED_BEFORE_REGISTRATION = "outcome_published_before_registration"
TEXT_POSSIBLY_TRUNCATED = "text_possibly_truncated"
PROVIDER_FIELDS_WITHHELD = "provider_fields_withheld"

PARSE_CODES = frozenset({
    BYTE_ORDER_MARK, INVALID_UTF8, INVALID_JSON, DUPLICATE_MEMBER, LONE_SURROGATE,
    NON_FINITE_NUMBER, NUMBER_OUT_OF_RANGE, INTEGER_OUT_OF_RANGE, NESTING_TOO_DEEP,
})
VALIDATION_CODES = frozenset({
    MISSING_REQUIRED_FIELD, UNRECOGNIZED_MEMBER, UNSUPPORTED_SCHEMA_VERSION, UNKNOWN_RECORD_TYPE,
    NOT_AN_OBJECT, INVALID_TYPE, NULL_NOT_ALLOWED, INVALID_VALUE, OUT_OF_RANGE, INVALID_MARKER,
    INVALID_TIMESTAMP, INVALID_DATE, INVALID_PERIOD, INVALID_IDENTIFIER, INVALID_EXTENSION_KEY,
    MALFORMED_DIGEST, UNSUPPORTED_DIGEST_ALGORITHM, INVALID_PREDECESSOR, INVALID_SELECTOR,
    INVALID_COVERAGE, INFORMATION_CUTOFF_AFTER_ISSUED_AT, RESOLUTION_DEADLINE_BEFORE_FORECAST_DEADLINE,
    PROTECTED_FIELD,
})
VERIFICATION_CODES = frozenset({
    RECORD_DIGEST_MISMATCH, CONTENT_DIGEST_MISMATCH, REFERENCE_DIGEST_MISMATCH, REVISION_CONFLICT,
    PROOF_INVALID, PROOF_DIGEST_MISMATCH, PROOF_HEADER_MISMATCH,
})
EXCLUSION_CODES = frozenset({
    NO_DECLARED_PROBABILITY, CONDITIONAL_SCENARIO, NO_PINNED_QUESTION, NOT_A_FORECAST,
    QUESTION_MISMATCH, UNIT_MISMATCH, ISSUED_AFTER_FORECAST_DEADLINE, UNRESOLVED_OUTCOME,
    AMBIGUOUS_OUTCOME, MISSING_REQUIRED_TIME, INDETERMINATE_TIME_ORDER, ANNULLED_QUESTION,
    UNKNOWN_CONDITIONS, QUESTION_NOT_FOUND, NO_OUTCOME_RECORDED, MULTIPLE_OUTCOMES, INCOMPLETE_QUESTION,
    RETROSPECTIVE_REGISTRATION, RESOLUTION_RULE_INCOMPLETE,
})
LIMITATION_CODES = frozenset({OUTCOME_PUBLISHED_BEFORE_REGISTRATION, TEXT_POSSIBLY_TRUNCATED, PROVIDER_FIELDS_WITHHELD})
STORE_CODES = frozenset({
    NOT_A_STORE, STORE_EXISTS, STORE_LOCKED, READ_ONLY_STORE, UNRESOLVED_REFERENCE, INDEX_TORN,
    MISSING_BODY, BODY_DIGEST_MISMATCH, TORN_INDEX_LINE, ORPHAN_BODY, DUPLICATE_INDEX_ENTRY, INDEX_ENTRY_INVALID,
    INDEX_ENTRY_MISMATCH, INDEX_SEQUENCE_GAP, UNEXPECTED_FILE, LEFTOVER_TEMP_FILE,
    CHECKPOINT_INVALID, CHECKPOINT_MISMATCH,
})
SELECTOR_CODES = frozenset({QUOTE_MISMATCH, SELECTOR_MISMATCH, AMBIGUOUS_QUOTE})
AUTHORING_CODES = frozenset({
    PROTECTED_FIELD, INVALID_CONTENT_INPUT, NOT_A_SUCCESSOR, PIN_NOT_FOUND,
    RECORDED_BEFORE_PREDECESSOR, NO_CHANGE,
})
PROFILE_CODES = frozenset({
    UNSUPPORTED_PROFILE_VERSION, INVALID_PROFILE, UNSUPPORTED_ROLE, DUPLICATE_PIN,
    OBSERVED_HAS_INPUTS, DERIVED_WITHOUT_INPUTS, ORIGIN_CONFLICT, UNIT_CONFLICT,
    LIMIT_EXCEEDED, MISSING_PIN, PIN_MISMATCH,
})
BUNDLE_CODES = frozenset({MISSING_CONTENT, EMBEDDED_REFERENCE_FAILED, EXPECTATION_FAILED})
REPRODUCTION_CODES = frozenset({EVALUATION_INPUT_NOT_FOUND, RULE_NOT_FOUND})
HYGIENE_CODES = frozenset({
    LLM_REFERRAL_LEAK, CHAT_SHARE_WRAPPER_URL, AUTHORITY_TIER_MISMATCH, BARE_HOMEPAGE_CITATION,
    UNRETAINED_PRIMARY_CLAIM, VERBATIM_QUOTE_MISMATCH, INVALID_CITATION_PROFILE, UNVERIFIED_UPSTREAM,
    UPSTREAM_EXCERPT_AS_SUPPORT,
})
AMENDMENT_CODES = frozenset({
    INVALID_AMENDMENT, UNREVIEWED_AMENDMENT, TARGET_MISSING, TARGET_MISMATCH,
    SELECTOR_INVALID, SELECTOR_MISMATCH, UNREMEDIATED_DESTINATION, SUPERSEDE_PENDING,
})
CLAIM_SUPPORT_CODES = frozenset({
    INVALID_CLAIM_SUPPORT, UNSUPPORTED_PROFILE_VERSION, FACT_TEXT_MISMATCH, FACT_DIFFERS, FACT_NOT_IN_EVIDENCE,
    FACT_NOT_COMPARABLE, EVIDENCE_ROLE_CONFLICT, STATEMENT_EXPIRED, UNRESOLVED_REFERENCE, REFERENCE_DIGEST_MISMATCH,
})
PAGE_EVIDENCE_CODES = frozenset({
    INVALID_PAGE_EVIDENCE, UNSUPPORTED_PROFILE_VERSION, PAGE_LABEL_MISMATCH, PAGE_IMAGE_MISMATCH,
    CONTENT_DIGEST_MISMATCH, CLEANED_TEXT_MISMATCH, UNRESOLVED_REFERENCE, REFERENCE_DIGEST_MISMATCH,
    PAGE_NOT_DESCRIBED, EVIDENCE_NOT_FILED,
})
REBUILD_CODES = frozenset({
    NOT_A_FIRST_REVISION, STORE_CHANGED, RECORDED_BEFORE_PREDECESSOR, UNRESOLVED_REFERENCE,
    REFERENCE_DIGEST_MISMATCH, MISSING_BODY,
})
