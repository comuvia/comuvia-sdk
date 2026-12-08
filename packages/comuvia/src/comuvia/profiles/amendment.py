"""Post-release statement amendments and multi-destination remediation (``org.comuvia.amendment/v1``).

Uses only ``comuvia/0.1`` records (``artifact_descriptor``, ``source_assertion``,
``resource_snapshot``, ``assessment``) and the Python standard library; performs no network
access and never dereferences external locators.

Boundary with ``edition-review/1`` (``comuvia.profiles.edition_review``):
- ``edition-review/1`` governs **pre-release approval** — both for the original published
  edition and for the text of each post-release amendment itself.
- ``org.comuvia.amendment/v1`` governs **post-release amendment lifecycle**: pinning a
  published span (either via a pinned ``source_assertion`` checked by ``check_selector`` —
  including audiovisual ``media_time`` spans — or via a deliverable pin plus an existing
  ``org.comuvia.dependencies/v3`` structured selector), distinguishing non-error context
  (``clarification``, ``scope_note``) from factual defects (``erratum``, ``retraction``),
  enforcing pre-receipt review approval of the amendment text, and aggregating append-only
  per-destination observation receipts.

What this profile is not:
- A receipt is an **observation**, never offline verification: external comments or banners
  can be edited, hidden or deleted after capture. Receipts record ``observed_at`` and pin an
  ``observation_snapshot`` (retained bytes or an explicit unretained marker); a later
  revision with ``state: "missing"`` records a regression.
- Not a platform client or publishing gate: destination names are caller-supplied strings.
- Does not extend ``org.comuvia.dependencies/v3`` selector kinds.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from .. import reasons
from ..identity import (
    DIGEST_PATTERN,
    canonicalize,
    is_marker,
    parse_json,
    record_digest,
    reference_to,
    verify,
)
from ..issues import RefusalError
from ..selectors import check_selector
from ..validation import instant
from . import dependencies as _deps
from . import edition_review as _er

NAMESPACE = "org.comuvia.amendment/v1"
AMENDMENT_SCHEMA = "edition-amendment/1"
REMEDIATION_SCHEMA = "amendment-remediation/1"

AMENDMENT_KINDS = ("clarification", "scope_note", "erratum", "retraction")
AMENDMENT_STATUSES = ("active", "withdrawn")
DISPOSITIONS = ("addendum_only", "supersede_required")
VALID_KIND_DISPOSITIONS: dict[str, tuple[str, ...]] = {
    "clarification": ("addendum_only",),
    "scope_note": ("addendum_only",),
    "erratum": ("addendum_only", "supersede_required"),
    "retraction": ("supersede_required",),
}
REMEDIATION_STATES = ("recorded", "pending", "missing", "waived", "not_applicable")
SATISFYING_STATES = frozenset({"recorded", "waived", "not_applicable"})
EFFECTIVE_STATES = (
    "clean",
    "amended_complete",
    "remediation_pending",
    "supersede_required",
    "superseded",
)
ISSUE_CODES = (
    reasons.INVALID_AMENDMENT,
    reasons.UNREVIEWED_AMENDMENT,
    reasons.TARGET_MISSING,
    reasons.TARGET_MISMATCH,
    reasons.SELECTOR_INVALID,
    reasons.SELECTOR_MISMATCH,
    reasons.UNREMEDIATED_DESTINATION,
    reasons.SUPERSEDE_PENDING,
)
LIMITATIONS = (
    "A destination remediation receipt records an observation, not offline verification.",
    "Observation snapshots prove the bytes captured when recorded, not current live state on an external platform.",
    "Review approval proves an edition-review/1 record pins the amendment text; authentication remains caller-supplied.",
    "No network access: external locators are recorded for provenance and never fetched.",
)

_REFERENCE_KEYS = frozenset({"record_type", "id", "revision", "digest"})
_AMENDMENT_REQUIRED = frozenset({
    "amendment_id",
    "edition_review",
    "target",
    "kind",
    "disposition",
    "status",
    "summary",
    "required_destinations",
    "issued_by",
    "issued_at",
})
_AMENDMENT_OPTIONAL = frozenset({
    "scope_boundary",
    "assessment",
    "superseded_by",
    "withdrawal_reason",
    "withdrawn_by",
    "withdrawn_at",
})
_AMENDMENT_ALL = _AMENDMENT_REQUIRED | _AMENDMENT_OPTIONAL

_REMEDIATION_REQUIRED = frozenset({
    "amendment",
    "destination",
    "state",
    "method",
    "observed_by",
    "observed_at",
    "note",
})
_REMEDIATION_OPTIONAL = frozenset({
    "observation_snapshot",
    "external_locator",
    "waiver_reason",
    "waived_by",
    "supersedes",
})
_REMEDIATION_ALL = _REMEDIATION_REQUIRED | _REMEDIATION_OPTIONAL

_RECEIPT_STATUS_LABELS = {
    "recorded": "receipt recorded",
    "missing": "regression recorded (missing)",
    "pending": "pending",
    "waived": "waived",
    "not_applicable": "not_applicable",
    "unrecorded": "no receipt",
    "ambiguous": "ambiguous receipts",
}


@dataclass(frozen=True, order=True)
class AmendmentIssue:
    """One named problem in a post-release amendment bundle."""

    record: str
    pointer: str
    code: str
    message: str


def key_of(body: Mapping) -> tuple:
    return (body.get("record_type"), body.get("id"), body.get("revision"))


def label(key: tuple) -> str:
    return f"{key[0]}/{key[1]}/r{key[2]}"


def _is_text(value) -> bool:
    return isinstance(value, str) and value != ""


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_reference(value) -> bool:
    return (
        isinstance(value, Mapping)
        and set(value) == _REFERENCE_KEYS
        and _is_text(value["record_type"])
        and _is_text(value["id"])
        and _is_int(value["revision"])
        and value["revision"] >= 1
        and isinstance(value["digest"], str)
        and DIGEST_PATTERN.match(value["digest"]) is not None
    )


def _pin_key(pin: Mapping) -> tuple:
    return (pin["record_type"], pin["id"], pin["revision"])


def _lookup_content(contents: Mapping | Callable[[tuple], bytes | None] | None, key: tuple) -> bytes | None:
    if contents is None:
        return None
    if callable(contents):
        return contents(key)
    if isinstance(contents, Mapping):
        if key in contents:
            return contents[key]
        text_key = label(key)
        if text_key in contents:
            return contents[text_key]
    return None


def _lookup_timeline(mapping: Mapping | None, *keys: tuple) -> object:
    if not isinstance(mapping, Mapping):
        return None
    for key in keys:
        if key in mapping:
            return mapping[key]
        lbl = label(key)
        if lbl in mapping:
            return mapping[lbl]
        rec_id = key[1]
        if rec_id in mapping:
            return mapping[rec_id]
    return None


def carries_profile(records: Iterable[Mapping]) -> bool:
    """True when any record in ``records`` is an ``edition-amendment/1`` or ``amendment-remediation/1``."""
    return any(
        isinstance(b, Mapping)
        and b.get("record_type") == "artifact_descriptor"
        and b.get("content_schema") in (AMENDMENT_SCHEMA, REMEDIATION_SCHEMA)
        for b in records
    )


def _load_canonical_json_payload(body: Mapping, contents) -> tuple[dict | None, str | None]:
    """Return ``(parsed_dict, error_message)`` for an artifact_descriptor JSON payload."""
    key = key_of(body)
    raw = _lookup_content(contents, key)
    if raw is None:
        return None, "payload bytes are missing"
    if verify(body, content=raw).content_identity != "match":
        return None, "payload bytes do not match content digest"
    try:
        obj = parse_json(raw)
    except (RefusalError, ValueError) as exc:
        return None, f"payload is not strict JSON ({exc})"
    if not isinstance(obj, dict):
        return None, "payload must be a JSON object"
    if canonicalize(obj) != bytes(raw):
        return None, "payload bytes are not RFC 8785 canonical JSON"
    return obj, None


def _build_verified_content_map(bodies: list[Mapping], contents) -> dict[tuple, bytes]:
    verified: dict[tuple, bytes] = {}
    for body in bodies:
        key = key_of(body)
        raw = _lookup_content(contents, key)
        if raw is not None and verify(body, content=raw).content_identity == "match":
            verified[key] = bytes(raw)
    return verified


def _index_reviews(
    bodies: list[Mapping],
    verified_contents: Mapping[tuple, bytes],
) -> dict[tuple, tuple[dict, dict]]:
    """Map review record key -> ``(review_obj, review_status_dict)`` for valid ``edition-review/1`` records."""
    reviews: dict[tuple, tuple[dict, dict]] = {}
    for body in bodies:
        if body.get("record_type") == "artifact_descriptor" and body.get("content_schema") == _er.REVIEW:
            key = key_of(body)
            obj, invalid = _er._review_object(body, verified_contents)
            if obj is not None and not invalid:
                status = _er.review_status(body, bodies, verified_contents)
                reviews[key] = (obj, status)
    return reviews


def _predecessor_reaches(
    start_key: tuple,
    target_pin: Mapping,
    index: Mapping[tuple, Mapping],
) -> bool:
    """True when following ``predecessor`` links from ``start_key`` reaches ``target_pin``."""
    target_key = _pin_key(target_pin)
    seen: set[tuple] = set()
    cur_key = start_key
    while cur_key not in seen:
        seen.add(cur_key)
        body = index.get(cur_key)
        if body is None:
            return False
        pred = body.get("predecessor")
        if not _is_reference(pred):
            return False
        pred_key = _pin_key(pred)
        pred_body = index.get(pred_key)
        if pred_body is None or record_digest(pred_body) != pred["digest"]:
            return False
        if pred_key == target_key and pred["digest"] == target_pin["digest"]:
            return True
        cur_key = pred_key
    return False


def _validate_and_analyze(
    records: Iterable[Mapping],
    contents: Mapping | Callable[[tuple], bytes | None] | None,
    *,
    media_durations: Mapping | None = None,
    timed_segments: Mapping | None = None,
) -> dict:
    bodies = sorted(
        (b for b in records if isinstance(b, Mapping)),
        key=lambda b: (str(b.get("record_type")), str(b.get("id")), b.get("revision") or 0),
    )
    index: dict[tuple, Mapping] = {key_of(b): b for b in bodies}
    latest_rev: dict[tuple[str, str], int] = {}
    for rt, rid, rev in index:
        if _is_int(rev):
            pair = (rt, rid)
            latest_rev[pair] = max(rev, latest_rev.get(pair, rev))

    verified_contents = _build_verified_content_map(bodies, contents)
    reviews = _index_reviews(bodies, verified_contents)

    issues: set[AmendmentIssue] = set()
    parsed_amendments: dict[tuple, dict] = {}
    amendment_target_ok: dict[tuple, bool] = {}
    amendment_target_kind: dict[tuple, str] = {}
    parsed_remediations: dict[tuple, dict] = {}

    # 1. Parse and validate all edition-amendment/1 records.
    for body in bodies:
        if body.get("record_type") != "artifact_descriptor" or body.get("content_schema") != AMENDMENT_SCHEMA:
            continue
        key = key_of(body)
        rec_name = label(key)
        obj, err = _load_canonical_json_payload(body, contents)
        if obj is None:
            issues.add(AmendmentIssue(rec_name, "/content", reasons.INVALID_AMENDMENT, err or "invalid amendment payload"))
            continue

        obj_keys = set(obj)
        shape_bad = False
        for missing_k in sorted(_AMENDMENT_REQUIRED - obj_keys):
            issues.add(AmendmentIssue(rec_name, f"/content/{missing_k}", reasons.INVALID_AMENDMENT, f"missing required field '{missing_k}'"))
            shape_bad = True
        for extra_k in sorted(obj_keys - _AMENDMENT_ALL):
            issues.add(AmendmentIssue(rec_name, f"/content/{extra_k}", reasons.INVALID_AMENDMENT, f"unrecognized field '{extra_k}'"))
            shape_bad = True
        for k, v in sorted(obj.items()):
            if v is None:
                issues.add(AmendmentIssue(rec_name, f"/content/{k}", reasons.INVALID_AMENDMENT, "omit optional fields instead of null"))
                shape_bad = True
        if shape_bad:
            continue

        # Field-level checks.
        valid_fields = True
        if not _is_text(obj["amendment_id"]) or obj["amendment_id"] != body.get("id"):
            issues.add(AmendmentIssue(rec_name, "/content/amendment_id", reasons.INVALID_AMENDMENT, "amendment_id must be a non-empty string matching record id"))
            valid_fields = False
        if not _is_text(obj["summary"]):
            issues.add(AmendmentIssue(rec_name, "/content/summary", reasons.INVALID_AMENDMENT, "summary must be a non-empty string"))
            valid_fields = False
        if not _is_text(obj["issued_by"]):
            issues.add(AmendmentIssue(rec_name, "/content/issued_by", reasons.INVALID_AMENDMENT, "issued_by must be a non-empty string"))
            valid_fields = False
        issued_dt = instant(obj["issued_at"])
        if issued_dt is None:
            issues.add(AmendmentIssue(rec_name, "/content/issued_at", reasons.INVALID_AMENDMENT, "issued_at must be an RFC 3339 timestamp with offset"))
            valid_fields = False

        kind = obj["kind"]
        disposition = obj["disposition"]
        if kind not in AMENDMENT_KINDS:
            issues.add(AmendmentIssue(rec_name, "/content/kind", reasons.INVALID_AMENDMENT, f"kind must be one of {AMENDMENT_KINDS}"))
            valid_fields = False
        if disposition not in DISPOSITIONS:
            issues.add(AmendmentIssue(rec_name, "/content/disposition", reasons.INVALID_AMENDMENT, f"disposition must be one of {DISPOSITIONS}"))
            valid_fields = False
        elif kind in VALID_KIND_DISPOSITIONS and disposition not in VALID_KIND_DISPOSITIONS[kind]:
            issues.add(AmendmentIssue(
                rec_name,
                "/content/disposition",
                reasons.INVALID_AMENDMENT,
                f"disposition '{disposition}' is not valid for kind '{kind}' (allowed: {VALID_KIND_DISPOSITIONS[kind]})",
            ))
            valid_fields = False

        # D5: scope_boundary distinguishes scope_note from clarification.
        if kind == "scope_note":
            if "scope_boundary" not in obj or not _is_text(obj["scope_boundary"]):
                issues.add(AmendmentIssue(
                    rec_name,
                    "/content/scope_boundary",
                    reasons.INVALID_AMENDMENT,
                    "scope_note requires a non-empty scope_boundary declaring the inclusion/exclusion boundary",
                ))
                valid_fields = False
        elif "scope_boundary" in obj:
            issues.add(AmendmentIssue(
                rec_name,
                "/content/scope_boundary",
                reasons.INVALID_AMENDMENT,
                "scope_boundary is allowed only when kind is 'scope_note'",
            ))
            valid_fields = False

        # D4a: status and withdrawal fields.
        status = obj["status"]
        if status not in AMENDMENT_STATUSES:
            issues.add(AmendmentIssue(rec_name, "/content/status", reasons.INVALID_AMENDMENT, f"status must be one of {AMENDMENT_STATUSES}"))
            valid_fields = False
        elif status == "withdrawn":
            for wf in ("withdrawal_reason", "withdrawn_by"):
                if wf not in obj or not _is_text(obj[wf]):
                    issues.add(AmendmentIssue(rec_name, f"/content/{wf}", reasons.INVALID_AMENDMENT, f"withdrawn amendment requires non-empty '{wf}'"))
                    valid_fields = False
            w_at = obj.get("withdrawn_at")
            w_dt = instant(w_at) if isinstance(w_at, str) else None
            if w_dt is None:
                issues.add(AmendmentIssue(rec_name, "/content/withdrawn_at", reasons.INVALID_AMENDMENT, "withdrawn amendment requires RFC 3339 withdrawn_at"))
                valid_fields = False
            elif issued_dt is not None and w_dt < issued_dt:
                issues.add(AmendmentIssue(rec_name, "/content/withdrawn_at", reasons.INVALID_AMENDMENT, "withdrawn_at precedes issued_at"))
                valid_fields = False
        else:
            for wf in ("withdrawal_reason", "withdrawn_by", "withdrawn_at"):
                if wf in obj:
                    issues.add(AmendmentIssue(rec_name, f"/content/{wf}", reasons.INVALID_AMENDMENT, f"'{wf}' is allowed only when status is 'withdrawn'"))
                    valid_fields = False

        # edition_review pin.
        ed_rev_pin = obj["edition_review"]
        ed_rev_obj: dict | None = None
        if not _is_reference(ed_rev_pin) or ed_rev_pin["record_type"] != "artifact_descriptor":
            issues.add(AmendmentIssue(rec_name, "/content/edition_review", reasons.INVALID_AMENDMENT, "edition_review must pin an artifact_descriptor"))
            valid_fields = False
        else:
            ed_key = _pin_key(ed_rev_pin)
            ed_body = index.get(ed_key)
            if ed_body is None:
                issues.add(AmendmentIssue(rec_name, "/content/edition_review", reasons.TARGET_MISSING, "pinned edition_review is not in bundle"))
            elif record_digest(ed_body) != ed_rev_pin["digest"]:
                issues.add(AmendmentIssue(rec_name, "/content/edition_review", reasons.TARGET_MISMATCH, "pinned edition_review digest differs"))
            elif ed_body.get("content_schema") != _er.REVIEW:
                issues.add(AmendmentIssue(rec_name, "/content/edition_review", reasons.TARGET_MISMATCH, "pinned edition_review is not an edition-review/1 record"))
            elif ed_key in reviews:
                ed_rev_obj = reviews[ed_key][0]
            else:
                issues.add(AmendmentIssue(rec_name, "/content/edition_review", reasons.TARGET_MISMATCH, "pinned edition_review payload is missing or invalid"))

        # D5: required_destinations — non-empty sorted unique strings, subset of edition_review.destinations.
        req_dests = obj["required_destinations"]
        if (
            not isinstance(req_dests, list)
            or not req_dests
            or not all(_is_text(d) for d in req_dests)
            or req_dests != sorted(set(req_dests))
        ):
            issues.add(AmendmentIssue(
                rec_name,
                "/content/required_destinations",
                reasons.INVALID_AMENDMENT,
                "required_destinations must be a non-empty sorted unique list of non-empty strings",
            ))
            valid_fields = False
        elif ed_rev_obj is not None and not (set(req_dests) <= set(ed_rev_obj["destinations"])):
            extra_dests = sorted(set(req_dests) - set(ed_rev_obj["destinations"]))
            issues.add(AmendmentIssue(
                rec_name,
                "/content/required_destinations",
                reasons.INVALID_AMENDMENT,
                f"required_destinations contains destinations not in edition_review: {extra_dests}",
            ))
            valid_fields = False

        # Optional assessment pin.
        if "assessment" in obj:
            asmt_pin = obj["assessment"]
            if not _is_reference(asmt_pin) or asmt_pin["record_type"] != "assessment":
                issues.add(AmendmentIssue(rec_name, "/content/assessment", reasons.INVALID_AMENDMENT, "assessment must pin an assessment record"))
                valid_fields = False
            else:
                asmt_body = index.get(_pin_key(asmt_pin))
                if asmt_body is None:
                    issues.add(AmendmentIssue(rec_name, "/content/assessment", reasons.TARGET_MISSING, "pinned assessment is not in bundle"))
                elif record_digest(asmt_body) != asmt_pin["digest"]:
                    issues.add(AmendmentIssue(rec_name, "/content/assessment", reasons.TARGET_MISMATCH, "pinned assessment digest differs"))

        # Optional superseded_by pin (D4c).
        if "superseded_by" in obj:
            sup_pin = obj["superseded_by"]
            if not _is_reference(sup_pin) or sup_pin["record_type"] != "artifact_descriptor":
                issues.add(AmendmentIssue(rec_name, "/content/superseded_by", reasons.INVALID_AMENDMENT, "superseded_by must pin an edition-review/1 artifact_descriptor"))
                valid_fields = False
            else:
                sup_key = _pin_key(sup_pin)
                sup_body = index.get(sup_key)
                if sup_body is None:
                    issues.add(AmendmentIssue(rec_name, "/content/superseded_by", reasons.TARGET_MISSING, "pinned superseded_by review is not in bundle"))
                elif record_digest(sup_body) != sup_pin["digest"]:
                    issues.add(AmendmentIssue(rec_name, "/content/superseded_by", reasons.TARGET_MISMATCH, "pinned superseded_by digest differs"))
                elif _is_reference(ed_rev_pin) and sup_key == _pin_key(ed_rev_pin) and sup_pin["digest"] == ed_rev_pin["digest"]:
                    issues.add(AmendmentIssue(rec_name, "/content/superseded_by", reasons.INVALID_AMENDMENT, "superseded_by must name a distinct successor edition-review/1"))
                    valid_fields = False
                elif sup_key not in reviews:
                    issues.add(AmendmentIssue(rec_name, "/content/superseded_by", reasons.TARGET_MISMATCH, "superseded_by is not a valid edition-review/1"))
                else:
                    sup_obj, sup_status = reviews[sup_key]
                    if sup_status["state"] != "current" or sup_obj["status"] != "approved":
                        issues.add(AmendmentIssue(
                            rec_name,
                            "/content/superseded_by",
                            reasons.TARGET_MISMATCH,
                            f"superseded_by must be an approved current edition-review/1 (got state={sup_status['state']}, status={sup_obj['status']})",
                        ))

        # D3: target validation (either pinned source_assertion OR pinned deliverable + closed v3 selector).
        target = obj["target"]
        target_ok = False
        target_kind = "unknown"
        if not isinstance(target, Mapping):
            issues.add(AmendmentIssue(rec_name, "/content/target", reasons.INVALID_AMENDMENT, "target must be a JSON object"))
            valid_fields = False
        elif set(target) == {"assertion"}:
            target_kind = "source_assertion"
            asr_pin = target["assertion"]
            if not _is_reference(asr_pin) or asr_pin["record_type"] != "source_assertion":
                issues.add(AmendmentIssue(rec_name, "/content/target/assertion", reasons.INVALID_AMENDMENT, "target.assertion must pin a source_assertion"))
                valid_fields = False
            else:
                asr_key = _pin_key(asr_pin)
                asr_body = index.get(asr_key)
                if asr_body is None:
                    issues.add(AmendmentIssue(rec_name, "/content/target/assertion", reasons.TARGET_MISSING, "pinned source_assertion is not in bundle"))
                elif record_digest(asr_body) != asr_pin["digest"]:
                    issues.add(AmendmentIssue(rec_name, "/content/target/assertion", reasons.TARGET_MISMATCH, "pinned source_assertion digest differs"))
                else:
                    res_pin = asr_body.get("resource")
                    if not _is_reference(res_pin):
                        issues.add(AmendmentIssue(rec_name, "/content/target/assertion", reasons.TARGET_MISMATCH, "source_assertion has invalid resource reference"))
                    else:
                        res_key = _pin_key(res_pin)
                        res_body = index.get(res_key)
                        if res_body is None:
                            issues.add(AmendmentIssue(rec_name, "/content/target/assertion", reasons.TARGET_MISSING, "source_assertion resource snapshot is not in bundle"))
                        elif record_digest(res_body) != res_pin["digest"]:
                            issues.add(AmendmentIssue(rec_name, "/content/target/assertion", reasons.TARGET_MISMATCH, "source_assertion resource snapshot digest differs"))
                        else:
                            res_bytes = _lookup_content(contents, res_key)
                            md = _lookup_timeline(media_durations, asr_key, res_key)
                            segs = _lookup_timeline(timed_segments, asr_key, res_key)
                            sel_check = check_selector(
                                asr_body,
                                res_bytes,
                                snapshot=res_body,
                                media_duration=md,
                                timed_segments=segs,
                            )
                            if sel_check.result == "mismatch":
                                for s_issue in sel_check.issues:
                                    if s_issue.code == reasons.CONTENT_DIGEST_MISMATCH:
                                        issues.add(AmendmentIssue(rec_name, "/content/target/assertion", reasons.TARGET_MISMATCH, s_issue.message))
                                    else:
                                        issues.add(AmendmentIssue(rec_name, "/content/target/assertion", reasons.SELECTOR_MISMATCH, s_issue.message))
                            elif sel_check.result == "match":
                                target_ok = True
        elif set(target) == {"pin", "selector"}:
            target_kind = "deliverable_selector"
            deliv_pin = target["pin"]
            sel = target["selector"]
            pin_valid = _is_reference(deliv_pin) and deliv_pin["record_type"] in ("artifact_descriptor", "resource_snapshot")
            if not pin_valid:
                issues.add(AmendmentIssue(rec_name, "/content/target/pin", reasons.INVALID_AMENDMENT, "target.pin must pin an artifact_descriptor or resource_snapshot"))
                valid_fields = False
            sel_valid = _deps._is_structured_selection(sel)
            if not sel_valid:
                issues.add(AmendmentIssue(
                    rec_name,
                    "/content/target/selector",
                    reasons.SELECTOR_INVALID,
                    "target.selector must be a valid org.comuvia.dependencies/v3 structured selection",
                ))
            if pin_valid:
                deliv_key = _pin_key(deliv_pin)
                deliv_body = index.get(deliv_key)
                if deliv_body is None:
                    issues.add(AmendmentIssue(rec_name, "/content/target/pin", reasons.TARGET_MISSING, "pinned target deliverable is not in bundle"))
                elif record_digest(deliv_body) != deliv_pin["digest"]:
                    issues.add(AmendmentIssue(rec_name, "/content/target/pin", reasons.TARGET_MISMATCH, "pinned target deliverable digest differs"))
                else:
                    deliv_bytes = _lookup_content(contents, deliv_key)
                    if deliv_bytes is not None:
                        if verify(deliv_body, content=deliv_bytes).content_identity != "match":
                            issues.add(AmendmentIssue(rec_name, "/content/target/pin", reasons.TARGET_MISMATCH, "target deliverable bytes do not match content digest"))
                        elif sel_valid:
                            slice_digest = _deps._extract_slice_digest(sel, deliv_body, deliv_bytes)
                            if slice_digest is None:
                                issues.add(AmendmentIssue(
                                    rec_name,
                                    "/content/target/selector",
                                    reasons.SELECTOR_MISMATCH,
                                    "structured selector does not resolve uniquely against verified target bytes",
                                ))
                            else:
                                target_ok = True
        else:
            issues.add(AmendmentIssue(
                rec_name,
                "/content/target",
                reasons.INVALID_AMENDMENT,
                "target must be {'assertion': <pin>} or {'pin': <pin>, 'selector': <v3 selection>}",
            ))
            valid_fields = False

        if valid_fields:
            parsed_amendments[key] = obj
            amendment_target_ok[key] = target_ok
            amendment_target_kind[key] = target_kind

    # 2. Parse and validate all amendment-remediation/1 records.
    for body in bodies:
        if body.get("record_type") != "artifact_descriptor" or body.get("content_schema") != REMEDIATION_SCHEMA:
            continue
        key = key_of(body)
        rec_name = label(key)
        obj, err = _load_canonical_json_payload(body, contents)
        if obj is None:
            issues.add(AmendmentIssue(rec_name, "/content", reasons.INVALID_AMENDMENT, err or "invalid remediation payload"))
            continue

        obj_keys = set(obj)
        shape_bad = False
        for missing_k in sorted(_REMEDIATION_REQUIRED - obj_keys):
            issues.add(AmendmentIssue(rec_name, f"/content/{missing_k}", reasons.INVALID_AMENDMENT, f"missing required field '{missing_k}'"))
            shape_bad = True
        for extra_k in sorted(obj_keys - _REMEDIATION_ALL):
            issues.add(AmendmentIssue(rec_name, f"/content/{extra_k}", reasons.INVALID_AMENDMENT, f"unrecognized field '{extra_k}'"))
            shape_bad = True
        for k, v in sorted(obj.items()):
            if v is None:
                issues.add(AmendmentIssue(rec_name, f"/content/{k}", reasons.INVALID_AMENDMENT, "omit optional fields instead of null"))
                shape_bad = True
        if shape_bad:
            continue

        valid_fields = True
        for text_field in ("destination", "method", "observed_by", "note"):
            if not _is_text(obj[text_field]):
                issues.add(AmendmentIssue(rec_name, f"/content/{text_field}", reasons.INVALID_AMENDMENT, f"{text_field} must be a non-empty string"))
                valid_fields = False
        obs_dt = instant(obj["observed_at"])
        if obs_dt is None:
            issues.add(AmendmentIssue(rec_name, "/content/observed_at", reasons.INVALID_AMENDMENT, "observed_at must be an RFC 3339 timestamp with offset"))
            valid_fields = False
        state = obj["state"]
        if state not in REMEDIATION_STATES:
            issues.add(AmendmentIssue(rec_name, "/content/state", reasons.INVALID_AMENDMENT, f"state must be one of {REMEDIATION_STATES}"))
            valid_fields = False

        if "external_locator" in obj and not _is_text(obj["external_locator"]):
            issues.add(AmendmentIssue(rec_name, "/content/external_locator", reasons.INVALID_AMENDMENT, "external_locator must be a non-empty string when present"))
            valid_fields = False

        # D4d: waiver justification.
        if state == "waived":
            for wf in ("waiver_reason", "waived_by"):
                if wf not in obj or not _is_text(obj[wf]):
                    issues.add(AmendmentIssue(rec_name, f"/content/{wf}", reasons.INVALID_AMENDMENT, f"waived receipt requires non-empty '{wf}'"))
                    valid_fields = False
        else:
            for wf in ("waiver_reason", "waived_by"):
                if wf in obj:
                    issues.add(AmendmentIssue(rec_name, f"/content/{wf}", reasons.INVALID_AMENDMENT, f"'{wf}' is allowed only when state is 'waived'"))
                    valid_fields = False

        # Amendment pin.
        amnd_pin = obj["amendment"]
        amnd_obj: dict | None = None
        if not _is_reference(amnd_pin) or amnd_pin["record_type"] != "artifact_descriptor":
            issues.add(AmendmentIssue(rec_name, "/content/amendment", reasons.INVALID_AMENDMENT, "amendment must pin an edition-amendment/1 artifact_descriptor"))
            valid_fields = False
        else:
            amnd_key = _pin_key(amnd_pin)
            amnd_body = index.get(amnd_key)
            if amnd_body is None:
                issues.add(AmendmentIssue(rec_name, "/content/amendment", reasons.TARGET_MISSING, "pinned amendment is not in bundle"))
            elif record_digest(amnd_body) != amnd_pin["digest"]:
                issues.add(AmendmentIssue(rec_name, "/content/amendment", reasons.TARGET_MISMATCH, "pinned amendment digest differs"))
            elif amnd_body.get("content_schema") != AMENDMENT_SCHEMA:
                issues.add(AmendmentIssue(rec_name, "/content/amendment", reasons.TARGET_MISMATCH, "pinned amendment is not an edition-amendment/1 record"))
            elif amnd_key in parsed_amendments:
                amnd_obj = parsed_amendments[amnd_key]
                if _is_text(obj["destination"]) and obj["destination"] not in amnd_obj["required_destinations"]:
                    issues.add(AmendmentIssue(
                        rec_name,
                        "/content/destination",
                        reasons.INVALID_AMENDMENT,
                        f"destination '{obj['destination']}' is not in amendment required_destinations",
                    ))
                    valid_fields = False
                amnd_issued = instant(amnd_obj["issued_at"])
                if obs_dt is not None and amnd_issued is not None and obs_dt < amnd_issued:
                    issues.add(AmendmentIssue(rec_name, "/content/observed_at", reasons.INVALID_AMENDMENT, "observed_at precedes amendment issued_at"))
                    valid_fields = False

        # D1: observation_snapshot required for recorded/missing; retained bytes must match digest or carry explicit unretained marker.
        if state in ("recorded", "missing") and "observation_snapshot" not in obj:
            issues.add(AmendmentIssue(
                rec_name,
                "/content/observation_snapshot",
                reasons.INVALID_AMENDMENT,
                f"state '{state}' requires observation_snapshot pinning a resource_snapshot",
            ))
            valid_fields = False
        if "observation_snapshot" in obj:
            snap_pin = obj["observation_snapshot"]
            if not _is_reference(snap_pin) or snap_pin["record_type"] != "resource_snapshot":
                issues.add(AmendmentIssue(rec_name, "/content/observation_snapshot", reasons.INVALID_AMENDMENT, "observation_snapshot must pin a resource_snapshot"))
                valid_fields = False
            else:
                snap_key = _pin_key(snap_pin)
                snap_body = index.get(snap_key)
                if snap_body is None:
                    issues.add(AmendmentIssue(rec_name, "/content/observation_snapshot", reasons.TARGET_MISSING, "pinned observation_snapshot is not in bundle"))
                elif record_digest(snap_body) != snap_pin["digest"]:
                    issues.add(AmendmentIssue(rec_name, "/content/observation_snapshot", reasons.TARGET_MISMATCH, "pinned observation_snapshot digest differs"))
                else:
                    c_desc = snap_body.get("content")
                    if isinstance(c_desc, Mapping) and c_desc.get("retained") is True:
                        snap_bytes = _lookup_content(contents, snap_key)
                        if snap_bytes is None:
                            issues.add(AmendmentIssue(
                                rec_name,
                                "/content/observation_snapshot",
                                reasons.TARGET_MISMATCH,
                                "retained observation_snapshot bytes were not supplied",
                            ))
                        elif verify(snap_body, content=snap_bytes).content_identity != "match":
                            issues.add(AmendmentIssue(
                                rec_name,
                                "/content/observation_snapshot",
                                reasons.TARGET_MISMATCH,
                                "retained observation_snapshot bytes do not match content digest",
                            ))
                    elif isinstance(c_desc, Mapping) and c_desc.get("retained") is False:
                        if not is_marker(c_desc.get("digest")):
                            issues.add(AmendmentIssue(
                                rec_name,
                                "/content/observation_snapshot",
                                reasons.INVALID_AMENDMENT,
                                "unretained observation_snapshot must carry an explicit marker digest",
                            ))
                            valid_fields = False
                    else:
                        issues.add(AmendmentIssue(rec_name, "/content/observation_snapshot", reasons.INVALID_AMENDMENT, "observation_snapshot content descriptor is invalid"))
                        valid_fields = False

        # D4b: optional supersedes pin shape/resolution check (cross-receipt checks happen after all receipts are parsed).
        if "supersedes" in obj:
            sup_pin = obj["supersedes"]
            if not _is_reference(sup_pin) or sup_pin["record_type"] != "artifact_descriptor":
                issues.add(AmendmentIssue(rec_name, "/content/supersedes", reasons.INVALID_AMENDMENT, "supersedes must pin an amendment-remediation/1 artifact_descriptor"))
                valid_fields = False
            else:
                sup_key = _pin_key(sup_pin)
                sup_body = index.get(sup_key)
                if sup_body is None:
                    issues.add(AmendmentIssue(rec_name, "/content/supersedes", reasons.TARGET_MISSING, "pinned supersedes receipt is not in bundle"))
                elif record_digest(sup_body) != sup_pin["digest"]:
                    issues.add(AmendmentIssue(rec_name, "/content/supersedes", reasons.TARGET_MISMATCH, "pinned supersedes receipt digest differs"))
                elif sup_body.get("content_schema") != REMEDIATION_SCHEMA:
                    issues.add(AmendmentIssue(rec_name, "/content/supersedes", reasons.TARGET_MISMATCH, "pinned supersedes record is not an amendment-remediation/1"))
                elif sup_key == key:
                    issues.add(AmendmentIssue(rec_name, "/content/supersedes", reasons.INVALID_AMENDMENT, "receipt cannot supersede itself"))
                    valid_fields = False

        if valid_fields:
            parsed_remediations[key] = obj

    # Cross-check supersedes consistency on parsed receipts.
    for r_key, r_obj in sorted(parsed_remediations.items()):
        if "supersedes" not in r_obj:
            continue
        sup_key = _pin_key(r_obj["supersedes"])
        prev_obj = parsed_remediations.get(sup_key)
        if prev_obj is None:
            continue
        rec_name = label(r_key)
        if prev_obj["destination"] != r_obj["destination"] or prev_obj["amendment"]["id"] != r_obj["amendment"]["id"]:
            issues.add(AmendmentIssue(
                rec_name,
                "/content/supersedes",
                reasons.INVALID_AMENDMENT,
                "supersedes must reference a receipt for the same amendment id and destination",
            ))
        cur_dt, prev_dt = instant(r_obj["observed_at"]), instant(prev_obj["observed_at"])
        if cur_dt is not None and prev_dt is not None and cur_dt < prev_dt:
            issues.add(AmendmentIssue(
                rec_name,
                "/content/observed_at",
                reasons.INVALID_AMENDMENT,
                "superseding receipt observed_at precedes superseded receipt observed_at",
            ))

    # 3. D2: Check edition-review/1 approval for each amendment and before earliest recorded receipt.
    amendment_reviews: dict[tuple, list[tuple[tuple, dict, dict]]] = {}
    for a_key, a_obj in sorted(parsed_amendments.items()):
        a_body = index[a_key]
        a_ref = reference_to(a_body)
        is_latest = a_key[2] == latest_rev.get((a_key[0], a_key[1]), a_key[2])
        allowed_states = ("current",) if is_latest else ("current", "stale")
        req_dests = set(a_obj["required_destinations"])
        matching: list[tuple[tuple, dict, dict]] = []
        for rv_key, (rv_obj, rv_status) in sorted(reviews.items()):
            if rv_obj["status"] != "approved" or rv_status["state"] not in allowed_states:
                continue
            if not any(m["pin"] == a_ref for m in rv_obj["members"]):
                continue
            if not (req_dests <= set(rv_obj["destinations"])):
                continue
            matching.append((rv_key, rv_obj, rv_status))
        amendment_reviews[a_key] = matching
        if is_latest and a_obj["status"] == "active" and not matching:
            issues.add(AmendmentIssue(
                label(a_key),
                "/content",
                reasons.UNREVIEWED_AMENDMENT,
                "active amendment requires an approved current edition-review/1 pinning it for all required_destinations",
            ))

    # Check every recorded receipt occurs at or after an approving review's decided_at.
    for r_key, r_obj in sorted(parsed_remediations.items()):
        if r_obj["state"] != "recorded":
            continue
        amnd_key = _pin_key(r_obj["amendment"])
        if amnd_key not in parsed_amendments:
            continue
        obs_dt = instant(r_obj["observed_at"])
        approvals = amendment_reviews.get(amnd_key, [])
        if not approvals:
            issues.add(AmendmentIssue(
                label(r_key),
                "/content/amendment",
                reasons.UNREVIEWED_AMENDMENT,
                "recorded receipt references an amendment without an approved edition-review/1",
            ))
        elif obs_dt is not None:
            dated_before = any(
                (dec := instant(rv_obj["decided_at"])) is not None and dec <= obs_dt
                for _rv_key, rv_obj, _rv_status in approvals
            )
            if not dated_before:
                issues.add(AmendmentIssue(
                    label(r_key),
                    "/content/observed_at",
                    reasons.UNREVIEWED_AMENDMENT,
                    "recorded receipt observed_at precedes every approving edition-review/1 decided_at",
                ))

    # 4. Compute per-amendment destination receipt resolution (D4b) and supersession state (D4c).
    latest_amendments: dict[tuple, dict] = {
        k: obj
        for k, obj in sorted(parsed_amendments.items())
        if k[2] == latest_rev.get((k[0], k[1]), k[2])
    }

    destination_resolution: dict[tuple, dict[str, dict]] = {}
    supersede_resolution: dict[tuple, dict | None] = {}
    completeness_issues: set[AmendmentIssue] = set()

    for a_key, a_obj in sorted(latest_amendments.items()):
        a_body = index[a_key]
        a_ref = reference_to(a_body)
        dest_map: dict[str, dict] = {}
        for dest in a_obj["required_destinations"]:
            group = {
                r_key: r_obj
                for r_key, r_obj in parsed_remediations.items()
                if r_obj["amendment"] == a_ref and r_obj["destination"] == dest
            }
            if not group:
                dest_map[dest] = {"state": "unrecorded", "receipt_key": None, "receipt_obj": None}
            else:
                outgoing: dict[tuple, set[tuple]] = {rk: set() for rk in group}
                for rk, robj in group.items():
                    rbody = index[rk]
                    pred = rbody.get("predecessor")
                    if _is_reference(pred):
                        pk = _pin_key(pred)
                        if pk in group and record_digest(index[pk]) == pred["digest"]:
                            outgoing[pk].add(rk)
                    if "supersedes" in robj:
                        sk = _pin_key(robj["supersedes"])
                        if sk in group and record_digest(index[sk]) == robj["supersedes"]["digest"]:
                            outgoing[sk].add(rk)
                terminals = sorted(rk for rk, outs in outgoing.items() if not outs)
                if len(terminals) == 1:
                    tk = terminals[0]
                    dest_map[dest] = {"state": group[tk]["state"], "receipt_key": tk, "receipt_obj": group[tk]}
                else:
                    for tk in terminals:
                        issues.add(AmendmentIssue(
                            label(tk),
                            "/content",
                            reasons.INVALID_AMENDMENT,
                            f"multiple unchained receipts for ({a_obj['amendment_id']}, {dest}); chain via revision or supersedes",
                        ))
                    dest_map[dest] = {"state": "ambiguous", "receipt_key": None, "receipt_obj": None}

            if a_obj["status"] == "active" and dest_map[dest]["state"] not in SATISFYING_STATES:
                completeness_issues.add(AmendmentIssue(
                    label(a_key),
                    "/content/required_destinations",
                    reasons.UNREMEDIATED_DESTINATION,
                    f"destination '{dest}' has state '{dest_map[dest]['state']}' (no satisfying receipt recorded)",
                ))
        destination_resolution[a_key] = dest_map

        # D4c: successor edition resolution for supersede_required amendments.
        successor_pin: dict | None = None
        if a_obj["status"] == "active" and a_obj["disposition"] == "supersede_required":
            ed_rev_pin = a_obj["edition_review"]
            if "superseded_by" in a_obj:
                sup_key = _pin_key(a_obj["superseded_by"])
                if sup_key in reviews:
                    sup_obj, sup_status = reviews[sup_key]
                    if sup_status["state"] == "current" and sup_obj["status"] == "approved" and sup_key != _pin_key(ed_rev_pin):
                        successor_pin = dict(a_obj["superseded_by"])
            if successor_pin is None:
                for rv_key, (rv_obj, rv_status) in sorted(reviews.items()):
                    if rv_status["state"] == "current" and rv_obj["status"] == "approved":
                        if _predecessor_reaches(rv_key, ed_rev_pin, index):
                            successor_pin = reference_to(index[rv_key])
                            break
            if successor_pin is None:
                completeness_issues.add(AmendmentIssue(
                    label(a_key),
                    "/content/disposition",
                    reasons.SUPERSEDE_PENDING,
                    "amendment requires superseding edition-review/1 (none approved and current)",
                ))
        supersede_resolution[a_key] = successor_pin

    return {
        "bodies": bodies,
        "index": index,
        "reviews": reviews,
        "parsed_amendments": parsed_amendments,
        "latest_amendments": latest_amendments,
        "amendment_target_ok": amendment_target_ok,
        "amendment_target_kind": amendment_target_kind,
        "amendment_reviews": amendment_reviews,
        "destination_resolution": destination_resolution,
        "supersede_resolution": supersede_resolution,
        "integrity_issues": sorted(issues),
        "completeness_issues": sorted(completeness_issues),
    }


def check_amendments(
    records: Iterable[Mapping],
    contents: Mapping | Callable[[tuple], bytes | None] | None,
    *,
    media_durations: Mapping | None = None,
    timed_segments: Mapping | None = None,
    require_complete: bool = True,
) -> list[AmendmentIssue]:
    """Validate post-release amendments and remediation receipts offline.

    Checks canonical payload shapes, pin integrity, review approval before receipts (D2),
    ``source_assertion`` / ``dependencies/v3`` target selectors (D3), observation snapshot
    bindings (D1), receipt ordering (D4b) and field validity rules (D5). When
    ``require_complete`` is true (default), also reports ``unremediated_destination`` and
    ``supersede_pending`` for active latest-revision amendments.
    """
    analysis = _validate_and_analyze(
        records,
        contents,
        media_durations=media_durations,
        timed_segments=timed_segments,
    )
    found = set(analysis["integrity_issues"])
    if require_complete:
        found.update(analysis["completeness_issues"])
    return sorted(found)


def amendment_status(
    review_record: Mapping,
    records: Iterable[Mapping],
    contents: Mapping | Callable[[tuple], bytes | None] | None,
    *,
    media_durations: Mapping | None = None,
    timed_segments: Mapping | None = None,
) -> dict:
    """Aggregate post-release amendment and remediation status for one ``edition-review/1``."""
    analysis = _validate_and_analyze(
        records,
        contents,
        media_durations=media_durations,
        timed_segments=timed_segments,
    )
    index = analysis["index"]
    reviews = analysis["reviews"]
    review_key = key_of(review_record)
    review_ref = reference_to(review_record)
    review_obj = reviews[review_key][0] if review_key in reviews else None

    counts = {k: 0 for k in AMENDMENT_KINDS}
    withdrawn_count = 0
    unremediated: list[dict] = []
    supersede_pending: list[str] = []
    successor_review: dict | None = None
    has_active_supersede_required = False
    items: list[dict] = []

    matching_keys: list[tuple] = []
    for a_key, a_obj in sorted(analysis["latest_amendments"].items()):
        if a_obj["edition_review"] != review_ref:
            continue
        matching_keys.append(a_key)
        a_body = index[a_key]
        dest_res = analysis["destination_resolution"][a_key]
        approvals = analysis["amendment_reviews"].get(a_key, [])
        first_review_pin = reference_to(index[approvals[0][0]]) if approvals else None

        if a_obj["status"] == "withdrawn":
            withdrawn_count += 1
        else:
            counts[a_obj["kind"]] += 1
            if a_obj["disposition"] == "supersede_required":
                has_active_supersede_required = True
                sup_pin = analysis["supersede_resolution"].get(a_key)
                if sup_pin is None:
                    supersede_pending.append(a_obj["amendment_id"])
                elif successor_review is None:
                    successor_review = sup_pin
            for dest in a_obj["required_destinations"]:
                st = dest_res[dest]["state"]
                if st not in SATISFYING_STATES:
                    unremediated.append({
                        "amendment_id": a_obj["amendment_id"],
                        "destination": dest,
                        "state": st,
                    })

        dest_details: dict[str, dict] = {}
        for dest in a_obj["required_destinations"]:
            entry = dest_res[dest]
            rk = entry["receipt_key"]
            robj = entry["receipt_obj"]
            st = entry["state"]
            dest_details[dest] = {
                "state": st,
                "receipt_status": _RECEIPT_STATUS_LABELS.get(st, st),
                "observed_at": robj["observed_at"] if robj else None,
                "observed_by": robj["observed_by"] if robj else None,
                "method": robj["method"] if robj else None,
                "external_locator": robj.get("external_locator") if robj else None,
                "observation_snapshot": dict(robj["observation_snapshot"]) if (robj and "observation_snapshot" in robj) else None,
                "receipt_pin": reference_to(index[rk]) if rk is not None else None,
            }

        item: dict = {
            "amendment_id": a_obj["amendment_id"],
            "record": reference_to(a_body),
            "kind": a_obj["kind"],
            "disposition": a_obj["disposition"],
            "status": a_obj["status"],
            "summary": a_obj["summary"],
            "reviewed": bool(approvals),
            "review_pin": first_review_pin,
            "target_kind": analysis["amendment_target_kind"].get(a_key, "unknown"),
            "target_selector_matched": analysis["amendment_target_ok"].get(a_key, False),
            "required_destinations": list(a_obj["required_destinations"]),
            "destinations": dest_details,
        }
        if a_obj["kind"] == "scope_note":
            item["scope_boundary"] = a_obj["scope_boundary"]
        if a_obj["status"] == "withdrawn":
            item["withdrawal_reason"] = a_obj["withdrawal_reason"]
            item["withdrawn_by"] = a_obj["withdrawn_by"]
            item["withdrawn_at"] = a_obj["withdrawn_at"]
        items.append(item)

    unremediated.sort(key=lambda e: (e["amendment_id"], e["destination"]))
    supersede_pending.sort()

    active_total = sum(counts.values())
    if has_active_supersede_required:
        effective = "supersede_required" if supersede_pending else "superseded"
    elif active_total == 0:
        effective = "clean"
    elif unremediated:
        effective = "remediation_pending"
    else:
        effective = "amended_complete"

    relevant_labels = {label(review_key)} | {label(k) for k in matching_keys}
    for k, a_obj in analysis["parsed_amendments"].items():
        if a_obj["edition_review"] == review_ref:
            relevant_labels.add(label(k))
    for k, r_obj in analysis["index"].items():
        if r_obj.get("record_type") == "artifact_descriptor" and r_obj.get("content_schema") == REMEDIATION_SCHEMA:
            # Include remediation issues belonging to amendments of this review.
            for mk in matching_keys:
                if label(k) not in relevant_labels:
                    raw_r = _lookup_content(contents, k)
                    if raw_r is not None:
                        try:
                            parsed_r = parse_json(raw_r)
                        except (RefusalError, ValueError):
                            parsed_r = None
                        if isinstance(parsed_r, Mapping) and isinstance(parsed_r.get("amendment"), Mapping):
                            if parsed_r["amendment"].get("id") == index[mk].get("id"):
                                relevant_labels.add(label(k))

    relevant_issues = [
        {"record": i.record, "pointer": i.pointer, "code": i.code, "message": i.message}
        for i in sorted(set(analysis["integrity_issues"]) | set(analysis["completeness_issues"]))
        if i.record in relevant_labels
    ]

    return {
        "profile": NAMESPACE,
        "edition_review": review_ref,
        "edition": review_obj["edition"] if review_obj else None,
        "effective_edition_state": effective,
        "counts": counts,
        "withdrawn_count": withdrawn_count,
        "unremediated": unremediated,
        "supersede_pending": supersede_pending,
        "successor_review": successor_review,
        "items": items,
        "issues": relevant_issues,
        "limitations": list(LIMITATIONS),
    }


__all__ = [
    "AMENDMENT_KINDS",
    "AMENDMENT_SCHEMA",
    "AMENDMENT_STATUSES",
    "AmendmentIssue",
    "DISPOSITIONS",
    "EFFECTIVE_STATES",
    "ISSUE_CODES",
    "LIMITATIONS",
    "NAMESPACE",
    "REMEDIATION_SCHEMA",
    "REMEDIATION_STATES",
    "SATISFYING_STATES",
    "VALID_KIND_DISPOSITIONS",
    "amendment_status",
    "carries_profile",
    "check_amendments",
    "key_of",
    "label",
]
