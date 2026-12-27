"""Reference checker for the paper-first governance profiles (B-104).

Standard library plus the unchanged in-tree ``comuvia`` package; Python 3.11+.
Lives outside ``packages/comuvia/src/`` per SDK Roadmap Principle 9 until two
independent consumers adopt the profiles.

Checks ``org.comuvia.data-governance/v1`` and ``org.comuvia.ai-system-run/v1``
extensions on ``comuvia/0.1`` records without modifying any core schema:
- validates every extension object against the Draft 2020-12 JSON Schemas under
  ``documentation/profiles/schemas/`` using ``comuvia``'s strict schema interpreter,
  including strict ``unknown`` XOR ``withheld`` marker structure (never coercing
  missing values to ``"public"`` or ``"human"``);
- enforces allowed host ``record_type``s, sorted lists, and ``eval_only`` vs
  ``public_redistribution`` separation;
- checks ``missing_terms_checked_at``, ``unknown_origin_class``, ``retention_expired``;
- checks symmetric ``origin_propagation_violation``, direct and multi-hop
  ``prohibited_training_use`` (preventing ``no_model_training`` / ``eval_only``
  laundering), and ``classification_downgrade`` across
  ``org.comuvia.dependencies/v1..v3`` edges;
- checks ``missing_autonomy_tier``, ``bitwise_reproducibility_incomplete``,
  ``prompt_snapshot_mismatch``, and ``t3_unapproved_external_write`` (requiring an
  un-superseded current human ``person:`` assessment or ``current``/``approved``
  ``edition-review/1`` review) on ``org.comuvia.ai-system-run/v1``.

Technical control evidence only — never emits legal-compliance or ISO/IEC 42001
certification verdicts.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import json
import re
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "packages" / "comuvia" / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "packages" / "comuvia" / "src"))

from comuvia import (  # noqa: E402
    iter_references,
    latest_revisions,
    load_record,
    parse_json,
    record_digest,
    validate,
    verify_bundle,
)
from comuvia.profiles import edition_review  # noqa: E402
from comuvia.validation import _check_keywords, _Interpreter  # noqa: E402

DATA_GOV_NS = "org.comuvia.data-governance/v1"
AI_RUN_NS = "org.comuvia.ai-system-run/v1"
SUPPORTED_PROFILES = frozenset({DATA_GOV_NS, AI_RUN_NS})
AUTONOMY_ORDER = {"T0": 0, "T1": 1, "T2": 2, "T3": 3, "T4": 4}
DEPS_NAMESPACES = (
    "org.comuvia.dependencies/v3",
    "org.comuvia.dependencies/v2",
    "org.comuvia.dependencies/v1",
)

DATA_GOV_RECORD_TYPES = frozenset({"resource_snapshot", "artifact_descriptor"})
AI_RUN_RECORD_TYPES = frozenset({
    "artifact_descriptor",
    "assessment",
    "interpretation",
    "forecast",
    "evaluation",
})

CLASSIFICATION_ORDER = {
    "public": 0,
    "internal": 1,
    "confidential": 2,
    "regulated_pii_phi": 3,
}
PERMITTED_USES = frozenset({
    "eval_only",
    "rag_only",
    "no_model_training",
    "internal_analytics",
    "public_redistribution",
})
ORIGIN_CLASSES = frozenset({"human", "synthetic", "mixed"})
INTENDED_USES = frozenset({"model_training", "rag_retrieval", "evaluation", "analytics", "publication"})
DOMAIN_CATEGORIES = frozenset({
    "creative_media_entertainment",
    "global_economy_macro_research",
    "scientific_editorial_provenance",
    "general_software",
})
AUTONOMY_TIERS = frozenset({"T0", "T1", "T2", "T3", "T4"})
ADAPTATION_MODES = frozenset({"fixed", "precompiled_branch", "dynamic_generation"})
NETWORK_ACCESS = frozenset({"none", "allowlisted_readonly", "external_write"})
REPRO_CLASSES = frozenset({"bitwise", "statistical", "none"})

_MARKER_CODE = re.compile(r"[a-z][a-z0-9_]*\Z")
_DATE_OR_TS = re.compile(r"\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2}))?\Z")
_SHA256 = re.compile(r"sha256:[0-9a-f]{64}\Z")
_CODE_DIGEST = re.compile(r"(?:sha256:[0-9a-f]{64}|git-tree:[0-9a-f]{40})\Z")
_MAX_SAFE_SEED = 9007199254740991


@dataclass(frozen=True)
class GovernanceFinding:
    record_id: str
    namespace: str
    code: str
    severity: str  # "error" | "warning"
    pointer: str
    message: str


@functools.lru_cache(maxsize=1)
def load_profile_schemas() -> tuple[dict[str, dict], _Interpreter]:
    """Load and check the Draft 2020-12 governance profile schemas offline."""
    schema_dir = REPO / "documentation" / "profiles" / "schemas"
    by_ns: dict[str, dict] = {}
    registry: dict[str, dict] = {}
    for ns, filename in (
        (DATA_GOV_NS, "data-governance.v1.schema.json"),
        (AI_RUN_NS, "ai-system-run.v1.schema.json"),
    ):
        schema = parse_json((schema_dir / filename).read_bytes())
        _check_keywords(schema, filename)
        by_ns[ns] = schema
        registry[schema["$id"]] = schema
    return by_ns, _Interpreter(registry)


def validate_against_profile_schema(namespace: str, payload: object, pointer: str = "") -> list[str]:
    """Validate an extension payload against its Draft 2020-12 JSON Schema file."""
    by_ns, interp = load_profile_schemas()
    schema = by_ns[namespace]
    issues = interp.check(payload, schema, pointer, schema["$id"], [])
    return [f"{iss.pointer or '/'}: {iss.code} ({iss.message})" for iss in issues]


def _is_valid_marker(val: object) -> bool:
    """Strict comuvia/0.1 marker check: exactly one of unknown/withheld with snake_case code and optional non-empty note."""
    if not isinstance(val, Mapping):
        return False
    has_u = "unknown" in val
    has_w = "withheld" in val
    if has_u == has_w:
        return False
    key = "unknown" if has_u else "withheld"
    allowed = {key} | ({"note"} if "note" in val else set())
    if set(val) != allowed:
        return False
    code = val[key]
    if not isinstance(code, str) or not _MARKER_CODE.match(code):
        return False
    if "note" in val and (not isinstance(val["note"], str) or not val["note"]):
        return False
    return True


def _ref_tuple(ref: Mapping) -> tuple[str, str, int]:
    return (str(ref["record_type"]), str(ref["id"]), int(ref["revision"]))


def _upstream_refs(record: Mapping) -> list[Mapping]:
    ext = record.get("extensions")
    if not isinstance(ext, Mapping):
        return []
    refs: list[Mapping] = []
    for ns in DEPS_NAMESPACES:
        block = ext.get(ns)
        if not isinstance(block, Mapping):
            continue
        for item in block.get("depends_on", []) if isinstance(block.get("depends_on"), list) else []:
            if isinstance(item, Mapping):
                target = (
                    item.get("pin")
                    if isinstance(item.get("pin"), Mapping)
                    else item.get("target")
                    if isinstance(item.get("target"), Mapping)
                    else item
                )
                if isinstance(target, Mapping) and {"record_type", "id", "revision"} <= set(target):
                    refs.append(target)
    return refs


def _normalize_er_contents(records: list[Mapping], contents: Mapping | None) -> dict:
    if not isinstance(contents, Mapping):
        return {}
    er_contents: dict = {}
    for k, v in contents.items():
        if isinstance(k, tuple) and len(k) == 3:
            er_contents[k] = v
    for rec in records:
        k = edition_review.key_of(rec)
        if k not in er_contents:
            cblock = rec.get("content")
            cdig = cblock.get("digest") if isinstance(cblock, Mapping) else None
            if isinstance(cdig, str) and cdig in contents:
                er_contents[k] = contents[cdig]
    return er_contents


def _human_decider_ok(decided_by: object, *, is_fixture: bool) -> bool:
    if not isinstance(decided_by, str):
        return False
    if decided_by.startswith("person:"):
        return True
    if is_fixture and decided_by.startswith("fixture:person"):
        return True
    return False


def check_governance_profiles(
    records: Iterable[Mapping],
    *,
    as_of: str | None = None,
    strict: bool = True,
    contents: Mapping | None = None,
    required_profiles: Iterable[str] = (),
    policy: Mapping | None = None,
) -> list[GovernanceFinding]:
    """Check ``org.comuvia.data-governance/v1`` and ``org.comuvia.ai-system-run/v1`` offline with optional fail-closed policy."""
    all_records = list(records)
    by_key = {(str(r["record_type"]), str(r["id"]), int(r["revision"])): r for r in all_records}
    by_digest = {record_digest(r): r for r in all_records}
    raw_latest = latest_revisions(all_records)
    if isinstance(raw_latest, Mapping):
        latest_by_id = {(str(k[0]), str(k[1])): v for k, v in raw_latest.items()}
        current = list(raw_latest.values())
    else:
        current = list(raw_latest)
        latest_by_id = {(str(r["record_type"]), str(r["id"])): r for r in current}
    er_contents = _normalize_er_contents(all_records, contents)
    findings: list[GovernanceFinding] = []
    warn_sev = "error" if strict else "warning"
    policy_map = dict(policy or {})

    # Fail-closed required profile check (CLI --require-profile union policy.required_profiles).
    req_set: set[str] = set(required_profiles)
    if isinstance(policy_map.get("required_profiles"), list):
        req_set.update(str(p) for p in policy_map["required_profiles"])
    present_profiles: set[str] = set()
    for rec in current:
        ext = rec.get("extensions")
        if isinstance(ext, Mapping):
            present_profiles.update(str(k) for k in ext)
    for prof in sorted(req_set):
        if prof not in SUPPORTED_PROFILES:
            findings.append(
                GovernanceFinding(
                    "<bundle>",
                    prof,
                    "unknown_required_profile",
                    "error",
                    "/extensions",
                    f"required profile {prof!r} is not supported by this checker (supported: {sorted(SUPPORTED_PROFILES)})",
                )
            )
        elif prof not in present_profiles:
            findings.append(
                GovernanceFinding(
                    "<bundle>",
                    prof,
                    "missing_required_profile",
                    "error",
                    "/extensions",
                    f"no current record in bundle carries required profile {prof!r}",
                )
            )

    def _walk_extension_pins(rid_label: str, ns: str, ext_obj: Mapping, base_ptr: str) -> None:
        for rel_ptr, pin in iter_references(ext_obj, include_extensions=True):
            full_ptr = f"{base_ptr}{rel_ptr}"
            if (
                not isinstance(pin.get("record_type"), str)
                or not isinstance(pin.get("id"), str)
                or not isinstance(pin.get("revision"), int)
                or isinstance(pin.get("revision"), bool)
                or not isinstance(pin.get("digest"), str)
            ):
                findings.append(
                    GovernanceFinding(rid_label, ns, "invalid_governance_profile", "error", full_ptr, "malformed 4-tuple reference pin")
                )
                continue
            key = (pin["record_type"], pin["id"], int(pin["revision"]))
            target = by_key.get(key)
            if target is None:
                findings.append(
                    GovernanceFinding(
                        rid_label,
                        ns,
                        "extension_pin_unresolved",
                        "error",
                        full_ptr,
                        f"extension pin {key[0]}/{key[1]}/r{key[2]} does not resolve to any record in bundle",
                    )
                )
                continue
            actual_digest = record_digest(target)
            if actual_digest != pin["digest"]:
                findings.append(
                    GovernanceFinding(
                        rid_label,
                        ns,
                        "extension_pin_digest_mismatch",
                        "error",
                        full_ptr,
                        f"extension pin {key[0]}/{key[1]}/r{key[2]} digest {pin['digest']} != target record_digest {actual_digest}",
                    )
                )
            latest_target = latest_by_id.get((key[0], key[1]))
            if latest_target is not None and int(latest_target["revision"]) != key[2]:
                findings.append(
                    GovernanceFinding(
                        rid_label,
                        ns,
                        "extension_pin_stale",
                        "error",
                        full_ptr,
                        f"extension pin {key[0]}/{key[1]}/r{key[2]} is superseded by r{latest_target['revision']}",
                    )
                )

    for rec in sorted(current, key=lambda r: (str(r["record_type"]), str(r["id"]))):
        rec_type = str(rec["record_type"])
        rid = f"{rec_type}:{rec['id']}@r{rec['revision']}"
        ext = rec.get("extensions")
        if not isinstance(ext, Mapping):
            continue

        if DATA_GOV_NS in ext:
            dg = ext[DATA_GOV_NS]
            base_ptr = f"/extensions/{DATA_GOV_NS.replace('/', '~1')}"
            if rec_type not in DATA_GOV_RECORD_TYPES:
                findings.append(
                    GovernanceFinding(
                        rid,
                        DATA_GOV_NS,
                        "invalid_governance_profile",
                        "error",
                        "/record_type",
                        f"{DATA_GOV_NS} is permitted only on {sorted(DATA_GOV_RECORD_TYPES)}, found {rec_type!r}",
                    )
                )
            schema_errs = validate_against_profile_schema(DATA_GOV_NS, dg, base_ptr)
            if schema_errs or not isinstance(dg, Mapping):
                findings.append(
                    GovernanceFinding(
                        rid,
                        DATA_GOV_NS,
                        "invalid_governance_profile",
                        "error",
                        base_ptr,
                        "; ".join(schema_errs) or "invalid data-governance/1 payload",
                    )
                )
            else:
                cls_val = dg["classification"]
                if not _is_valid_marker(cls_val) and cls_val not in CLASSIFICATION_ORDER:
                    findings.append(GovernanceFinding(rid, DATA_GOV_NS, "invalid_governance_profile", "error", f"{base_ptr}/classification", f"invalid classification {cls_val!r}"))
                allowed_cls = policy_map.get("allowed_classifications")
                if isinstance(allowed_cls, list) and not _is_valid_marker(cls_val) and cls_val not in allowed_cls:
                    findings.append(
                        GovernanceFinding(
                            rid, DATA_GOV_NS, "policy_classification_violation", "error", f"{base_ptr}/classification",
                            f"classification {cls_val!r} is not permitted by policy {allowed_cls!r}",
                        )
                    )
                allowed_doms = policy_map.get("allowed_domains")
                dom_val = dg.get("domain_category")
                if isinstance(allowed_doms, list) and isinstance(dom_val, str) and dom_val not in allowed_doms:
                    findings.append(
                        GovernanceFinding(
                            rid, DATA_GOV_NS, "policy_domain_violation", "error", f"{base_ptr}/domain_category",
                            f"domain_category {dom_val!r} is not permitted by policy {allowed_doms!r}",
                        )
                    )
                _walk_extension_pins(rid, DATA_GOV_NS, dg, base_ptr)

                lic = dg["licence_id"]
                if not _is_valid_marker(lic) and (not isinstance(lic, str) or not lic.strip()):
                    findings.append(GovernanceFinding(rid, DATA_GOV_NS, "invalid_governance_profile", "error", f"{base_ptr}/licence_id", "licence_id must be a non-empty string or valid marker"))

                tca = dg["terms_checked_at"]
                if _is_valid_marker(tca):
                    findings.append(GovernanceFinding(rid, DATA_GOV_NS, "missing_terms_checked_at", warn_sev, f"{base_ptr}/terms_checked_at", "terms_checked_at is unknown/withheld"))
                elif not isinstance(tca, str) or not _DATE_OR_TS.match(tca):
                    findings.append(GovernanceFinding(rid, DATA_GOV_NS, "invalid_governance_profile", "error", f"{base_ptr}/terms_checked_at", f"invalid terms_checked_at {tca!r}"))

                uses = dg["permitted_uses"]
                if not _is_valid_marker(uses):
                    if (
                        not isinstance(uses, list)
                        or not uses
                        or uses != sorted(uses)
                        or len(set(uses)) != len(uses)
                        or any(u not in PERMITTED_USES for u in uses)
                        or ("eval_only" in uses and "public_redistribution" in uses)
                    ):
                        findings.append(
                            GovernanceFinding(
                                rid,
                                DATA_GOV_NS,
                                "invalid_governance_profile",
                                "error",
                                f"{base_ptr}/permitted_uses",
                                f"permitted_uses must be sorted, unique, and must not combine eval_only with public_redistribution: {uses!r}",
                            )
                        )

                ret = dg["retention_until"]
                if not _is_valid_marker(ret) and ret != "indefinite":
                    if not isinstance(ret, str) or not _DATE_OR_TS.match(ret):
                        findings.append(GovernanceFinding(rid, DATA_GOV_NS, "invalid_governance_profile", "error", f"{base_ptr}/retention_until", f"invalid retention_until {ret!r}"))
                    elif as_of is not None and ret[:10] < as_of[:10]:
                        findings.append(GovernanceFinding(rid, DATA_GOV_NS, "retention_expired", "error", f"{base_ptr}/retention_until", f"retention_until {ret} expired before as_of {as_of}"))

                orig = dg["origin_class"]
                if _is_valid_marker(orig):
                    findings.append(GovernanceFinding(rid, DATA_GOV_NS, "unknown_origin_class", warn_sev, f"{base_ptr}/origin_class", "origin_class is unknown and is never read as human"))
                elif orig not in ORIGIN_CLASSES:
                    findings.append(GovernanceFinding(rid, DATA_GOV_NS, "invalid_governance_profile", "error", f"{base_ptr}/origin_class", f"invalid origin_class {orig!r}"))

                intended = dg.get("intended_use")
                if intended is not None and intended not in INTENDED_USES:
                    findings.append(GovernanceFinding(rid, DATA_GOV_NS, "invalid_governance_profile", "error", f"{base_ptr}/intended_use", f"invalid intended_use {intended!r}"))

                dom_cat = dg.get("domain_category")
                if dom_cat is not None and not _is_valid_marker(dom_cat) and dom_cat not in DOMAIN_CATEGORIES:
                    findings.append(
                        GovernanceFinding(
                            rid,
                            DATA_GOV_NS,
                            "invalid_governance_profile",
                            "error",
                            f"{base_ptr}/domain_category",
                            f"invalid domain_category {dom_cat!r}",
                        )
                    )

                # Propagation checks across dependencies
                upstreams = [by_key[_ref_tuple(ref)] for ref in _upstream_refs(rec) if _ref_tuple(ref) in by_key]
                if upstreams:
                    up_dgs = [(u.get("extensions") or {}).get(DATA_GOV_NS) for u in upstreams]
                    # 1. Symmetric origin propagation (human requires all human; synthetic requires all synthetic)
                    if orig in ("human", "synthetic"):
                        for u, udg in zip(upstreams, up_dgs):
                            u_orig = udg.get("origin_class") if isinstance(udg, Mapping) else None
                            if u_orig != orig:
                                findings.append(
                                    GovernanceFinding(
                                        rid,
                                        DATA_GOV_NS,
                                        "origin_propagation_violation",
                                        "error",
                                        f"{base_ptr}/origin_class",
                                        f"derived record claims {orig!r} despite upstream {u['id']} having origin_class={u_orig!r}",
                                    )
                                )
                    # 2. Direct & multi-hop training/eval restriction propagation
                    for u, udg in zip(upstreams, up_dgs):
                        u_uses = udg.get("permitted_uses") if isinstance(udg, Mapping) else None
                        if intended == "model_training":
                            if not isinstance(u_uses, list) or "no_model_training" in u_uses or "eval_only" in u_uses:
                                findings.append(
                                    GovernanceFinding(
                                        rid,
                                        DATA_GOV_NS,
                                        "prohibited_training_use",
                                        "error",
                                        f"{base_ptr}/intended_use",
                                        f"model_training prohibited by upstream {u['id']} permitted_uses={u_uses!r}",
                                    )
                                )
                        if isinstance(u_uses, list) and isinstance(uses, list):
                            for restricted in ("no_model_training", "eval_only"):
                                if restricted in u_uses and restricted not in uses:
                                    findings.append(
                                        GovernanceFinding(
                                            rid,
                                            DATA_GOV_NS,
                                            "prohibited_training_use",
                                            "error",
                                            f"{base_ptr}/permitted_uses",
                                            f"derived permitted_uses drops upstream {u['id']} restriction {restricted!r}",
                                        )
                                    )
                    # 3. Classification floor & portfolio domain separation
                    if isinstance(cls_val, str) and cls_val in CLASSIFICATION_ORDER:
                        for u, udg in zip(upstreams, up_dgs):
                            u_cls = udg.get("classification") if isinstance(udg, Mapping) else None
                            if isinstance(u_cls, str) and u_cls in CLASSIFICATION_ORDER:
                                if CLASSIFICATION_ORDER[cls_val] < CLASSIFICATION_ORDER[u_cls]:
                                    findings.append(
                                        GovernanceFinding(
                                            rid,
                                            DATA_GOV_NS,
                                            "classification_downgrade",
                                            "error",
                                            f"{base_ptr}/classification",
                                            f"classification {cls_val!r} is lower than upstream {u['id']} {u_cls!r}",
                                        )
                                    )
                    if isinstance(dom_cat, str) and dom_cat in DOMAIN_CATEGORIES:
                        for u, udg in zip(upstreams, up_dgs):
                            u_dom = udg.get("domain_category") if isinstance(udg, Mapping) else None
                            if isinstance(u_dom, str) and u_dom in DOMAIN_CATEGORIES and u_dom != dom_cat:
                                findings.append(
                                    GovernanceFinding(
                                        rid,
                                        DATA_GOV_NS,
                                        "mixed_domain_category",
                                        warn_sev,
                                        f"{base_ptr}/domain_category",
                                        f"derived domain_category {dom_cat!r} mixes with upstream {u['id']} {u_dom!r}",
                                    )
                                )

        if AI_RUN_NS in ext:
            ai = ext[AI_RUN_NS]
            base_ptr = f"/extensions/{AI_RUN_NS.replace('/', '~1')}"
            if rec_type not in AI_RUN_RECORD_TYPES:
                findings.append(
                    GovernanceFinding(
                        rid,
                        AI_RUN_NS,
                        "invalid_governance_profile",
                        "error",
                        "/record_type",
                        f"{AI_RUN_NS} is permitted only on {sorted(AI_RUN_RECORD_TYPES)}, found {rec_type!r}",
                    )
                )
            schema_errs = validate_against_profile_schema(AI_RUN_NS, ai, base_ptr)
            if schema_errs or not isinstance(ai, Mapping):
                findings.append(
                    GovernanceFinding(
                        rid,
                        AI_RUN_NS,
                        "invalid_governance_profile",
                        "error",
                        base_ptr,
                        "; ".join(schema_errs) or "invalid ai-system-run/1 payload",
                    )
                )
            else:
                for sfield in ("model_id", "model_snapshot"):
                    sval = ai[sfield]
                    if not _is_valid_marker(sval) and (not isinstance(sval, str) or not sval.strip()):
                        findings.append(GovernanceFinding(rid, AI_RUN_NS, "invalid_governance_profile", "error", f"{base_ptr}/{sfield}", f"{sfield} must be a non-empty string or valid marker"))

                pdig = ai["prompt_digest"]
                if not _is_valid_marker(pdig) and (not isinstance(pdig, str) or not _SHA256.match(pdig)):
                    findings.append(GovernanceFinding(rid, AI_RUN_NS, "invalid_governance_profile", "error", f"{base_ptr}/prompt_digest", "prompt_digest must be sha256:<64hex> or valid marker"))

                psnap = ai.get("prompt_snapshot")
                if psnap is not None:
                    snap_ok = False
                    if isinstance(psnap, Mapping) and psnap.get("record_type") == "resource_snapshot":
                        snap_rec = by_digest.get(str(psnap.get("digest")))
                        if (
                            snap_rec is not None
                            and (str(snap_rec.get("record_type")), str(snap_rec.get("id")), int(snap_rec.get("revision"))) == _ref_tuple(psnap)
                            and isinstance(pdig, str)
                            and isinstance(snap_rec.get("content"), Mapping)
                            and snap_rec["content"].get("digest") == pdig
                        ):
                            snap_ok = True
                    if not snap_ok:
                        findings.append(
                            GovernanceFinding(
                                rid,
                                AI_RUN_NS,
                                "prompt_snapshot_mismatch",
                                "error",
                                f"{base_ptr}/prompt_snapshot",
                                "prompt_snapshot must resolve to a resource_snapshot whose content.digest equals prompt_digest",
                            )
                        )

                cdig = ai["code_digest"]
                if not _is_valid_marker(cdig) and (not isinstance(cdig, str) or not _CODE_DIGEST.match(cdig)):
                    findings.append(GovernanceFinding(rid, AI_RUN_NS, "invalid_governance_profile", "error", f"{base_ptr}/code_digest", "code_digest must be sha256:<64hex>, git-tree:<40hex>, or valid marker"))

                tscope = ai["tool_scope"]
                net = tscope.get("network_access") if isinstance(tscope, Mapping) else None
                acts = tscope.get("allowed_actions") if isinstance(tscope, Mapping) else None
                if (
                    not isinstance(acts, list)
                    or not acts
                    or acts != sorted(acts)
                    or len(set(acts)) != len(acts)
                    or any(not isinstance(a, str) or not a.strip() for a in acts)
                    or net not in NETWORK_ACCESS
                ):
                    findings.append(GovernanceFinding(rid, AI_RUN_NS, "invalid_governance_profile", "error", f"{base_ptr}/tool_scope", f"allowed_actions must be sorted unique non-empty strings: {tscope!r}"))

                tier = ai["autonomy_tier"]
                if _is_valid_marker(tier):
                    findings.append(GovernanceFinding(rid, AI_RUN_NS, "missing_autonomy_tier", "error", f"{base_ptr}/autonomy_tier", "autonomy_tier is unknown/withheld"))
                elif tier not in AUTONOMY_TIERS:
                    findings.append(GovernanceFinding(rid, AI_RUN_NS, "invalid_governance_profile", "error", f"{base_ptr}/autonomy_tier", f"invalid autonomy_tier {tier!r}"))

                seed = ai["seed"]
                if not _is_valid_marker(seed) and (
                    not isinstance(seed, int) or isinstance(seed, bool) or seed < 0 or seed > _MAX_SAFE_SEED
                ):
                    findings.append(GovernanceFinding(rid, AI_RUN_NS, "invalid_governance_profile", "error", f"{base_ptr}/seed", f"invalid seed {seed!r}"))

                repro = ai["reproducibility_class"]
                if repro == "bitwise":
                    msnap = ai["model_snapshot"]
                    if _is_valid_marker(cdig) or (_is_valid_marker(msnap) and msnap.get("unknown") != "not_applicable"):
                        findings.append(
                            GovernanceFinding(
                                rid,
                                AI_RUN_NS,
                                "bitwise_reproducibility_incomplete",
                                "error",
                                f"{base_ptr}/reproducibility_class",
                                "bitwise reproducibility requires concrete code_digest and pinned or not_applicable model_snapshot",
                            )
                        )

                adapt = ai.get("adaptation_mode")
                branch_id = ai.get("selected_branch_id")
                if adapt is not None:
                    if adapt not in ADAPTATION_MODES:
                        findings.append(
                            GovernanceFinding(
                                rid,
                                AI_RUN_NS,
                                "invalid_governance_profile",
                                "error",
                                f"{base_ptr}/adaptation_mode",
                                f"invalid adaptation_mode {adapt!r}",
                            )
                        )
                    elif adapt == "dynamic_generation" and tier in ("T0", "T1", "T2"):
                        findings.append(
                            GovernanceFinding(
                                rid,
                                AI_RUN_NS,
                                "unattended_dynamic_adaptation_forbidden",
                                "error",
                                f"{base_ptr}/adaptation_mode",
                                f"unattended {tier} run forbids Mode B dynamic_generation; use fixed or precompiled_branch",
                            )
                        )
                    elif adapt == "precompiled_branch" and (not isinstance(branch_id, str) or not branch_id.strip()):
                        findings.append(
                            GovernanceFinding(
                                rid,
                                AI_RUN_NS,
                                "invalid_governance_profile",
                                "error",
                                f"{base_ptr}/selected_branch_id",
                                "adaptation_mode 'precompiled_branch' requires a non-empty selected_branch_id",
                            )
                        )
                    elif adapt == "fixed" and branch_id is not None:
                        findings.append(
                            GovernanceFinding(
                                rid,
                                AI_RUN_NS,
                                "invalid_governance_profile",
                                "error",
                                f"{base_ptr}/selected_branch_id",
                                "selected_branch_id must be omitted when adaptation_mode is 'fixed'",
                            )
                        )
                elif branch_id is not None:
                    findings.append(
                        GovernanceFinding(
                            rid,
                            AI_RUN_NS,
                            "invalid_governance_profile",
                            "error",
                            f"{base_ptr}/selected_branch_id",
                            "selected_branch_id requires adaptation_mode 'precompiled_branch'",
                        )
                    )

                approval = ai.get("human_approval")
                _walk_extension_pins(rid, AI_RUN_NS, ai, base_ptr)
                max_tier = policy_map.get("max_autonomy_tier")
                if (
                    isinstance(max_tier, str)
                    and max_tier in AUTONOMY_ORDER
                    and isinstance(tier, str)
                    and tier in AUTONOMY_ORDER
                    and AUTONOMY_ORDER[tier] > AUTONOMY_ORDER[max_tier]
                ):
                    findings.append(
                        GovernanceFinding(
                            rid, AI_RUN_NS, "policy_autonomy_tier_exceeded", "error", f"{base_ptr}/autonomy_tier",
                            f"autonomy_tier {tier!r} exceeds policy max_autonomy_tier {max_tier!r}",
                        )
                    )
                expected_dest = policy_map.get("expected_approval_destination")
                forbid_fixtures = bool(policy_map.get("forbid_fixture_actors", False))
                if tier in ("T3", "T4") and net == "external_write":
                    approved_ok = False
                    if isinstance(approval, Mapping) and {"record_type", "id", "revision", "digest"} <= set(approval):
                        latest_rec = latest_by_id.get((str(approval["record_type"]), str(approval["id"])))
                        if (
                            latest_rec is not None
                            and int(latest_rec["revision"]) == int(approval["revision"])
                            and record_digest(latest_rec) == str(approval["digest"])
                        ):
                            if latest_rec.get("record_type") == "assessment":
                                checker = latest_rec.get("checker")
                                if (
                                    latest_rec.get("verdict") == "supported"
                                    and isinstance(checker, str)
                                    and checker.startswith("person:")
                                ):
                                    if forbid_fixtures and "fictional" in checker.lower():
                                        findings.append(
                                            GovernanceFinding(
                                                rid, AI_RUN_NS, "policy_fixture_actor_forbidden", "error",
                                                f"{base_ptr}/human_approval",
                                                f"policy forbids fixture/fictional approver {checker!r}",
                                            )
                                        )
                                    else:
                                        approved_ok = True
                            elif (
                                latest_rec.get("record_type") == "artifact_descriptor"
                                and latest_rec.get("content_schema") == edition_review.REVIEW
                            ):
                                rev_obj, rev_invalid = edition_review._review_object(latest_rec, er_contents)
                                if not rev_invalid and rev_obj is not None:
                                    st = (
                                        edition_review.review_status(latest_rec, all_records, er_contents, destination=expected_dest)
                                        if isinstance(expected_dest, str) and expected_dest
                                        else edition_review.review_status(latest_rec, all_records, er_contents)
                                    )
                                    is_fix = bool(rev_obj.get("fixture"))
                                    decider = rev_obj.get("decided_by")
                                    if forbid_fixtures and (is_fix or (isinstance(decider, str) and decider.startswith("fixture:"))):
                                        findings.append(
                                            GovernanceFinding(
                                                rid, AI_RUN_NS, "policy_fixture_actor_forbidden", "error",
                                                f"{base_ptr}/human_approval",
                                                f"policy forbids fixture edition-review actor {decider!r}",
                                            )
                                        )
                                    elif isinstance(expected_dest, str) and expected_dest and st.get("covers") is not True:
                                        findings.append(
                                            GovernanceFinding(
                                                rid, AI_RUN_NS, "policy_destination_not_approved", "error",
                                                f"{base_ptr}/human_approval",
                                                f"edition-review does not cover policy destination {expected_dest!r}",
                                            )
                                        )
                                    elif (
                                        st["state"] == "current"
                                        and st["status"] == "approved"
                                        and _human_decider_ok(decider, is_fixture=is_fix)
                                    ):
                                        approved_ok = True
                    if not approved_ok:
                        findings.append(
                            GovernanceFinding(
                                rid,
                                AI_RUN_NS,
                                "t3_unapproved_external_write",
                                "error",
                                f"{base_ptr}/human_approval",
                                f"{tier} external_write run requires an un-superseded human person: approval assessment or current/approved edition-review/1 record",
                            )
                        )

    return sorted(findings, key=lambda f: (f.record_id, f.namespace, f.code, f.pointer))


def check_bundle_dir(
    directory: Path,
    *,
    as_of: str | None = None,
    strict: bool = True,
    required_profiles: Iterable[str] = (),
    policy: Mapping | None = None,
) -> dict:
    records = [load_record(p.read_bytes()) for p in sorted((directory / "records").glob("*.json"))]
    for rec in records:
        issues = validate(rec)
        if issues:
            raise SystemExit(f"{rec['id']}: comuvia.validate failed: {issues}")
    contents = {}
    for subdir in ("source", "artifacts"):
        folder = directory / subdir
        if folder.is_dir():
            for p in sorted(folder.iterdir()):
                data = p.read_bytes()
                contents["sha256:" + hashlib.sha256(data).hexdigest()] = data
    bundle_report = verify_bundle(records, contents=contents, check_profiles=True)
    gov_findings = check_governance_profiles(
        records,
        as_of=as_of,
        strict=strict,
        contents=contents,
        required_profiles=required_profiles,
        policy=policy,
    )
    return {
        "directory": directory.name,
        "records": len(records),
        "bundle_ok": bundle_report.ok,
        "bundle_issues": [iss.code for iss in bundle_report.issues],
        "governance_ok": not any(f.severity == "error" for f in gov_findings),
        "governance_findings": [f.__dict__ for f in gov_findings],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundles", nargs="*", help="fixture directories to verify")
    parser.add_argument("--as-of", default="2026-12-20", help="ISO date for retention checks")
    parser.add_argument("--require-profile", action="append", default=[],
                        help="profile namespace that must be present and supported (repeatable; fails closed)")
    parser.add_argument("--policy", help="path to an independent governance policy JSON file")
    args = parser.parse_args(argv)
    policy_doc = None
    if args.policy:
        policy_doc = parse_json(Path(args.policy).read_bytes())
        if not isinstance(policy_doc, Mapping):
            raise SystemExit("--policy file must decode to a JSON object")
    targets = (
        [Path(p) for p in args.bundles]
        if args.bundles
        else [
            REPO / "fixtures" / "synthetic" / "data-governance",
            REPO / "fixtures" / "synthetic" / "ai-system-run",
        ]
    )
    results = [
        check_bundle_dir(t, as_of=args.as_of, required_profiles=args.require_profile, policy=policy_doc)
        for t in targets
    ]
    print(json.dumps({"results": results}, indent=2))
    return 0 if all(r["bundle_ok"] and r["governance_ok"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
