"""Human-readable Verification Report generator (procedures and findings only).

Produces a structured JSON report and executive-ready Markdown summary from a ``comuvia/0.1``
bundle, explicitly framed as procedures and findings (never a certification, legal opinion,
or safe harbor). Performs no network access and modifies no records.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping

from .bundle import expectation, verify_bundle
from .identity import canonicalize, content_digest, record_digest, runtime_identity, verify
from .profiles import amendment as _amnd
from .profiles import edition_review as _er
from .selectors import check_selector
from .validation import validate

REPORT_SCHEMA = "comuvia.verification-report/v1"
LIMITATIONS = (
    "Procedures and findings only: not a certification, legal opinion, compliance attestation, or safe harbor.",
    "Checks offline schema validity, canonical record digests, retained content bytes, selectors, and declared profiles; does not establish factual truth or model accuracy.",
    "Edition review records carry authentication='none' unless independently authenticated by external cryptographic signatures.",
    "Timestamp proofs are parsed offline; block-chain finality requires verifying against independently trusted headers or nodes.",
)


def _content_bytes_for(body: Mapping, contents) -> bytes | None:
    if contents is None:
        return None
    key = (body.get("record_type"), body.get("id"), body.get("revision"))
    label = f"{key[0]}/{key[1]}/r{key[2]}"
    if callable(contents):
        return contents(key)
    if isinstance(contents, Mapping):
        if key in contents:
            return contents[key]
        if label in contents:
            return contents[label]
        content = body.get("content")
        if isinstance(content, Mapping) and content.get("digest") in contents:
            return contents[content["digest"]]
    return None


def verification_report(
    records: Iterable[Mapping],
    *,
    contents: Mapping | Callable[[tuple], bytes | None] | None = None,
    require_content: bool = False,
    check_selectors: bool = True,
    check_profiles: bool = True,
    citation_hygiene: bool = False,
    expected: Mapping | None = None,
    title: str = "Comuvia Verification Report",
    subject: str | None = None,
    prepared_for: str | None = None,
    prepared_at: str | None = None,
) -> dict:
    """Build a structured Procedures & Findings verification report for ``records``."""
    bodies = [dict(r) for r in records]
    bundle = verify_bundle(
        bodies,
        contents=contents,
        require_retained_content=require_content,
        check_selectors=check_selectors,
        check_profiles=check_profiles,
        check_hygiene=citation_hygiene,
        expectation_manifest=expected,
    )

    by_type = dict(sorted(Counter(str(b.get("record_type", "<missing>")) for b in bodies).items()))
    valid_bodies = [b for b in bodies if not validate(b)]
    verified_contents: dict[tuple, bytes] = {}
    content_counter: Counter[str] = Counter()
    by_key: dict[tuple, dict] = {}
    for b in valid_bodies:
        key = (b["record_type"], b["id"], b["revision"])
        by_key[key] = b
        raw = _content_bytes_for(b, contents)
        v = verify(b, content=raw)
        content_counter[v.content_identity] += 1
        if raw is not None and v.content_identity == "match":
            verified_contents[key] = raw
    content_counts = dict(sorted(content_counter.items()))

    selector_counter: Counter[str] = Counter()
    if check_selectors:
        for b in valid_bodies:
            if b.get("record_type") == "source_assertion" and isinstance(b.get("resource"), Mapping):
                res = b["resource"]
                rkey = (res.get("record_type"), res.get("id"), res.get("revision"))
                raw = verified_contents.get(rkey)
                if raw is not None:
                    sc = check_selector(b, raw, snapshot=by_key.get(rkey))
                    selector_counter[sc.result] += 1
                else:
                    selector_counter["unavailable"] += 1
    selector_counts = dict(sorted(selector_counter.items()))

    reviews_summary: list[dict] = []
    amendments_summary: list[dict] = []
    for b in sorted(
        (
            r for r in valid_bodies
            if r.get("record_type") == "artifact_descriptor" and r.get("content_schema") == _er.REVIEW
        ),
        key=lambda r: (r["id"], r["revision"]),
    ):
        st = _er.review_status(b, valid_bodies, verified_contents)
        rev_obj, rev_invalid = _er._review_object(b, verified_contents)
        reviews_summary.append({
            "id": b["id"],
            "revision": b["revision"],
            "record_digest": record_digest(b),
            "edition": None if rev_invalid or not rev_obj else rev_obj.get("edition"),
            "state": st.get("state"),
            "status": st.get("status"),
            "destinations": [] if rev_invalid or not rev_obj else list(rev_obj.get("destinations") or []),
            "decided_by": None if rev_invalid or not rev_obj else rev_obj.get("decided_by"),
            "decided_at": None if rev_invalid or not rev_obj else rev_obj.get("decided_at"),
            "authentication": None if rev_invalid or not rev_obj else rev_obj.get("authentication"),
        })
        am = _amnd.amendment_status(b, valid_bodies, verified_contents)
        amendments_summary.append({
            "review_id": b["id"],
            "edition": am.get("edition"),
            "effective_edition_state": am.get("effective_edition_state"),
            "counts": am.get("counts"),
            "withdrawn_count": am.get("withdrawn_count"),
            "unremediated_count": len(am.get("unremediated") or []),
        })

    evaluations_summary: list[dict] = []
    for b in sorted((r for r in valid_bodies if r.get("record_type") == "evaluation"), key=lambda r: (r["id"], r["revision"])):
        evaluations_summary.append({
            "id": b["id"],
            "revision": b["revision"],
            "scoring_rule": b.get("scoring_rule"),
            "result": b.get("result"),
            "evaluated_at": b.get("evaluated_at"),
        })

    expectation_digest = None
    if len(valid_bodies) == len(bodies) and bodies:
        try:
            expectation_digest = content_digest(canonicalize(expectation(valid_bodies)))
        except Exception:
            expectation_digest = None

    procedures = ["schema_validation_v0_1", "canonical_record_digests", "core_reference_resolution"]
    if contents is not None or require_content:
        procedures.append("retained_content_byte_verification")
    if check_selectors:
        procedures.append("source_assertion_selector_checks")
    if check_profiles:
        procedures.append("packaged_profile_verification")
    if citation_hygiene:
        procedures.append("bundle_wide_citation_hygiene")
    if expected is not None:
        procedures.append("independent_expectation_comparison")

    issues = [{"pointer": i.pointer, "code": i.code, "message": i.message} for i in bundle.issues]
    return {
        "report_schema": REPORT_SCHEMA,
        "kind": "procedures_and_findings",
        "title": title,
        "subject": subject,
        "prepared_for": prepared_for,
        "prepared_at": prepared_at,
        "runtime": runtime_identity(),
        "ok": bundle.ok,
        "summary": {
            "record_count": len(bodies),
            "by_record_type": by_type,
            "content_identity": content_counts,
            "selector_checks": selector_counts,
            "issue_count": len(issues),
            "expectation_digest": expectation_digest,
        },
        "procedures": procedures,
        "reviews": reviews_summary,
        "amendments": amendments_summary,
        "evaluations": evaluations_summary,
        "issues": issues,
        "limitations": list(LIMITATIONS),
    }


def render_markdown(report: Mapping) -> str:
    """Render a ``verification_report`` dictionary as deterministic Markdown."""
    s = report["summary"]
    status_line = "PASS (0 issues)" if report["ok"] else f"ISSUES FOUND ({s['issue_count']} issue(s))"
    lines = [
        f"# {report.get('title') or 'Comuvia Verification Report'}",
        "",
        "> **Document type:** Procedures & Findings (offline technical verification — not a certification, legal opinion, or safe harbor).",
        "",
        "## Overview",
        "",
        "| Field | Value |",
        "|---|---|",
        f"| Verification outcome | **{status_line}** |",
    ]
    if report.get("subject"):
        lines.append(f"| Subject | {report['subject']} |")
    if report.get("prepared_for"):
        lines.append(f"| Prepared for | {report['prepared_for']} |")
    if report.get("prepared_at"):
        lines.append(f"| Prepared at | `{report['prepared_at']}` |")
    rt = report.get("runtime") or {}
    lines.append(f"| Verifier runtime | `comuvia {rt.get('version', 'unknown')}` (schema `{rt.get('schema_version', 'comuvia/0.1')}`) |")
    lines.append(f"| Records checked | {s['record_count']} |")
    if s.get("expectation_digest"):
        lines.append(f"| Expectation manifest digest | `{s['expectation_digest']}` |")

    lines.extend(["", "## Record Inventory", "", "| Record type | Count |", "|---|---:|"])
    for rtype, count in (s.get("by_record_type") or {}).items():
        lines.append(f"| `{rtype}` | {count} |")

    if s.get("content_identity"):
        lines.extend(["", "## Retained Content & Selector Checks", "", "| Check | Result | Count |", "|---|---|---:|"])
        for state, count in s["content_identity"].items():
            lines.append(f"| Content bytes | `{state}` | {count} |")
        for state, count in (s.get("selector_checks") or {}).items():
            lines.append(f"| Source selectors | `{state}` | {count} |")

    reviews = report.get("reviews") or []
    if reviews:
        lines.extend(["", "## Edition Reviews", "", "| Review ID | Edition | State | Status | Decided By | Auth |", "|---|---|---|---|---|---|"])
        for rev in reviews:
            lines.append(
                f"| `{rev['id']}` (r{rev['revision']}) | `{rev.get('edition') or '-'}` | `{rev.get('state')}` "
                f"| `{rev.get('status')}` | `{rev.get('decided_by')}` | `{rev.get('authentication')}` |"
            )

    amendments = report.get("amendments") or []
    if amendments:
        lines.extend(["", "## Post-Release Amendments", "", "| Review ID | Effective State | Unremediated | Withdrawn |", "|---|---|---:|---:|"])
        for am in amendments:
            lines.append(
                f"| `{am['review_id']}` | `{am.get('effective_edition_state')}` | {am.get('unremediated_count', 0)} | {am.get('withdrawn_count', 0)} |"
            )

    lines.extend(["", "## Procedures Executed", ""])
    for proc in report.get("procedures") or []:
        lines.append(f"- `{proc}`")

    issues = report.get("issues") or []
    lines.extend(["", "## Findings", ""])
    if not issues:
        lines.append("No integrity, schema, selector, or profile issues were detected under the executed procedures.")
    else:
        lines.extend(["| Code | Pointer | Message |", "|---|---|---|"])
        for iss in issues:
            msg = str(iss.get("message", "")).replace("|", "\\|")
            lines.append(f"| `{iss['code']}` | `{iss.get('pointer', '')}` | {msg} |")

    lines.extend(["", "## Limitations & Non-Claims", ""])
    for lim in report.get("limitations") or []:
        lines.append(f"- {lim}")
    lines.append("")
    return "\n".join(lines)


__all__ = [
    "LIMITATIONS",
    "REPORT_SCHEMA",
    "render_markdown",
    "verification_report",
]
