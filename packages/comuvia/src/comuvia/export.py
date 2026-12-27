"""Lossless ecosystem export adapters: W3C PROV-JSON and in-toto Statement v1.

Standard library only; zero network access. Preserves exact ``comuvia/0.1`` record and
content SHA-256 digests so external CI/CD and provenance toolchains can consume verified
Comuvia bundles without inventing custom converters.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from . import reasons
from .bundle import expectation
from .identity import DIGEST_PATTERN, iter_references, record_digest, runtime_identity
from .issues import Issue, RefusalError
from .profiles import dependencies as _deps
from .validation import validate

IN_TOTO_STATEMENT_TYPE = "https://in-toto.io/Statement/v1"
DEFAULT_IN_TOTO_PREDICATE_TYPE = "https://comuvia.com/attestation/bundle/v1"


def _entity_id(record_type: str, rid: str, revision: int) -> str:
    return f"comuvia:{record_type}/{rid}/r{revision}"


def _validated_records(records: Iterable[Mapping]) -> list[dict]:
    bodies = [dict(r) for r in records]
    issues: list[Issue] = []
    for idx, body in enumerate(bodies):
        for iss in validate(body):
            issues.append(Issue(f"/{idx}{iss.pointer}", iss.code, iss.message))
    if issues:
        raise RefusalError(issues)
    return sorted(bodies, key=lambda b: (b["record_type"], b["id"], int(b["revision"])))


def export_prov_json(records: Iterable[Mapping]) -> dict:
    """Export validated ``comuvia/0.1`` records as deterministic W3C PROV-JSON."""
    bodies = _validated_records(records)
    entity: dict[str, dict] = {}
    agent: dict[str, dict] = {}
    was_attributed_to: dict[str, dict] = {}
    was_revision_of: dict[str, dict] = {}
    was_derived_from: dict[str, dict] = {}

    attr_idx = 0
    rev_idx = 0
    der_idx = 0

    for body in bodies:
        eid = _entity_id(body["record_type"], body["id"], int(body["revision"]))
        rdig = record_digest(body)
        props: dict = {
            "comuvia:schema": body["schema"],
            "comuvia:record_type": body["record_type"],
            "comuvia:id": body["id"],
            "comuvia:revision": int(body["revision"]),
            "comuvia:record_digest": rdig,
            "comuvia:data_origin": body["data_origin"],
            "comuvia:recorded_at": body["recorded_at"],
        }
        content = body.get("content")
        if isinstance(content, Mapping):
            if isinstance(content.get("digest"), str):
                props["comuvia:content_digest"] = content["digest"]
            if isinstance(content.get("byte_length"), int):
                props["comuvia:content_byte_length"] = content["byte_length"]
            if isinstance(content.get("media_type"), str):
                props["comuvia:media_type"] = content["media_type"]
        if isinstance(body.get("content_schema"), str):
            props["comuvia:content_schema"] = body["content_schema"]
        entity[eid] = props

        rec_by = body.get("recorded_by")
        if isinstance(rec_by, str) and rec_by:
            ag_id = f"comuvia:agent/{rec_by}"
            agent.setdefault(ag_id, {"comuvia:identifier": rec_by})
            attr_idx += 1
            was_attributed_to[f"_:attr{attr_idx}"] = {
                "prov:entity": eid,
                "prov:agent": ag_id,
                "comuvia:role": "recorded_by",
            }
        for role_field in ("checker", "forecaster"):
            actor = body.get(role_field)
            if isinstance(actor, str) and actor:
                ag_id = f"comuvia:agent/{actor}"
                agent.setdefault(ag_id, {"comuvia:identifier": actor})
                attr_idx += 1
                was_attributed_to[f"_:attr{attr_idx}"] = {
                    "prov:entity": eid,
                    "prov:agent": ag_id,
                    "comuvia:role": role_field,
                }

        pred = body.get("predecessor")
        if isinstance(pred, Mapping):
            pid = _entity_id(pred["record_type"], pred["id"], int(pred["revision"]))
            rev_idx += 1
            was_revision_of[f"_:rev{rev_idx}"] = {
                "prov:newer": eid,
                "prov:older": pid,
                "comuvia:pinned_digest": pred["digest"],
            }

        for pointer, ref in iter_references(body, include_extensions=False):
            if pointer == "/predecessor":
                continue
            target_id = _entity_id(ref["record_type"], ref["id"], int(ref["revision"]))
            der_idx += 1
            was_derived_from[f"_:der{der_idx}"] = {
                "prov:generatedEntity": eid,
                "prov:usedEntity": target_id,
                "comuvia:pointer": pointer,
                "comuvia:pinned_digest": ref["digest"],
            }

        profile = _deps.profile_of(body)
        if profile is not None and isinstance(profile.get("depends_on"), list):
            for edge in profile["depends_on"]:
                pin = edge.get("pin") if isinstance(edge, Mapping) else None
                if isinstance(pin, Mapping) and {"record_type", "id", "revision", "digest"} <= set(pin):
                    target_id = _entity_id(pin["record_type"], pin["id"], int(pin["revision"]))
                    der_idx += 1
                    entry = {
                        "prov:generatedEntity": eid,
                        "prov:usedEntity": target_id,
                        "comuvia:profile": profile.get("profile"),
                        "comuvia:role": edge.get("role"),
                        "comuvia:pinned_digest": pin["digest"],
                    }
                    if "selection" in edge:
                        entry["comuvia:selection"] = edge["selection"]
                    was_derived_from[f"_:der{der_idx}"] = entry

    return {
        "prefix": {
            "comuvia": "urn:comuvia:schema:0.1:",
            "prov": "http://www.w3.org/ns/prov#",
            "xsd": "http://www.w3.org/2001/XMLSchema#",
        },
        "entity": entity,
        "agent": agent,
        "wasAttributedTo": was_attributed_to,
        "wasRevisionOf": was_revision_of,
        "wasDerivedFrom": was_derived_from,
    }


def export_in_toto(
    records: Iterable[Mapping],
    *,
    subjects: Iterable[Mapping] | None = None,
    predicate_type: str = DEFAULT_IN_TOTO_PREDICATE_TYPE,
) -> dict:
    """Export validated ``comuvia/0.1`` records as a deterministic in-toto Statement v1."""
    bodies = _validated_records(records)
    if not bodies:
        raise RefusalError([Issue("", reasons.INVALID_VALUE, "in-toto export requires at least one record")])

    if subjects is not None:
        subject_list = []
        for idx, item in enumerate(subjects):
            if not isinstance(item, Mapping) or not isinstance(item.get("name"), str) or not isinstance(item.get("digest"), Mapping):
                raise RefusalError([Issue(f"/subjects/{idx}", reasons.INVALID_TYPE, "subject must have 'name' and 'digest' mapping")])
            subject_list.append({"name": item["name"], "digest": dict(item["digest"])})
        if not subject_list:
            raise RefusalError([Issue("/subjects", reasons.INVALID_VALUE, "subjects cannot be empty")])
    else:
        subject_list = []
        for body in bodies:
            content = body.get("content")
            if isinstance(content, Mapping) and isinstance(content.get("digest"), str) and DIGEST_PATTERN.fullmatch(content["digest"]):
                subject_list.append({
                    "name": f"{body['record_type']}/{body['id']}/r{body['revision']}",
                    "digest": {"sha256": content["digest"].split(":", 1)[1]},
                })
        if not subject_list:
            for body in bodies:
                subject_list.append({
                    "name": f"{body['record_type']}/{body['id']}/r{body['revision']}",
                    "digest": {"sha256": record_digest(body).split(":", 1)[1]},
                })

    summary_records = []
    for body in bodies:
        entry: dict = {
            "record_type": body["record_type"],
            "id": body["id"],
            "revision": int(body["revision"]),
            "record_digest": record_digest(body),
            "data_origin": body["data_origin"],
            "recorded_by": body["recorded_by"],
            "recorded_at": body["recorded_at"],
        }
        content = body.get("content")
        if isinstance(content, Mapping) and isinstance(content.get("digest"), str):
            entry["content_digest"] = content["digest"]
        if isinstance(body.get("content_schema"), str):
            entry["content_schema"] = body["content_schema"]
        summary_records.append(entry)

    return {
        "_type": IN_TOTO_STATEMENT_TYPE,
        "subject": sorted(subject_list, key=lambda s: s["name"]),
        "predicateType": predicate_type,
        "predicate": {
            "schema": "comuvia/0.1",
            "runtime": runtime_identity(),
            "record_count": len(bodies),
            "bundle_expectation": expectation(bodies),
            "records": summary_records,
        },
    }


__all__ = [
    "DEFAULT_IN_TOTO_PREDICATE_TYPE",
    "IN_TOTO_STATEMENT_TYPE",
    "export_in_toto",
    "export_prov_json",
]
