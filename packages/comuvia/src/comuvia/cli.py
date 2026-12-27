"""The ``comuvia`` command-line interface (standard library ``argparse``; no network command).

Exit codes: 0 success (exclusions are results, not errors); 1 refusal or mismatch; 2 usage error.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
from pathlib import Path

from . import __version__, reasons
from .bundle import _load_bundle_source, expectation, preflight, verify_bundle
from .checks import affected_checks
from .cleaning import TEXT_CLEANING, clean_text
from .evaluation import evaluate, evaluation_records, reproduce
from .export import export_in_toto, export_prov_json
from .identity import canonicalize, content_digest, parse_json, record_digest, revision_conflicts, verify
from .issues import Issue, RefusalError, pointer_join
from .ots import ProofError, check_proof_digest, parse_proof, verify_against_headers
from .profiles import amendment as _amnd
from .profiles import dependencies as _deps
from .profiles import edition_review as _er
from .rebuild import apply_rebuild, plan_rebuild
from .report import render_markdown, verification_report
from .selectors import check_selector
from .store import RecordStore
from .validation import RECORD_TYPES, instant, load_record, schema_dir, validate

OK, FAILED, USAGE = 0, 1, 2


class _Output:
    def __init__(self, as_json: bool):
        self.as_json = as_json

    def emit(self, data: dict, lines: list[str]) -> None:
        if self.as_json:
            print(json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True))
        else:
            for line in lines:
                print(line)


def _issues(issues) -> list[dict]:
    return [{"code": i.code, "pointer": i.pointer, "message": i.message} for i in issues]


def _issue_lines(issues, indent: str = "  ") -> list[str]:
    return [f"{indent}{i.code} at '{i.pointer}': {i.message}" for i in issues]


def _read_record(path: str) -> dict:
    return load_record(Path(path).read_bytes())


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _attestation_dict(att) -> dict:
    merkle = att.result[::-1].hex() if att.kind in ("bitcoin", "litecoin", "ethereum") and att.result and len(att.result) == 32 else None
    return {
        "kind": att.kind,
        "tag": att.tag,
        "height": att.height,
        "uri": att.uri,
        "merkle_root_display": merkle,
        "description": att.describe(),
    }


def _check_ots(
    ots_path: str,
    *,
    content: bytes | None,
    expected_digest: str | None,
    block_headers_path: str | None = None,
) -> tuple[dict | None, list[Issue]]:
    raw = Path(ots_path).read_bytes()
    try:
        proof = parse_proof(raw)
    except ProofError as error:
        return None, [Issue("/ots", reasons.PROOF_INVALID, str(error))]
    header_verification = None
    if block_headers_path:
        headers_doc = parse_json(_check_regular_input_path(block_headers_path, "/block_headers").read_bytes())
        if not isinstance(headers_doc, dict):
            raise RefusalError([Issue("/block_headers", reasons.INVALID_TYPE, "block headers file must be a JSON object")])
        hv = verify_against_headers(proof, headers_doc, content=content, expected_digest=expected_digest)
        issues = list(hv.issues)
        header_verification = hv.as_dict()
    else:
        issues = check_proof_digest(proof, content=content, expected_digest=expected_digest)
    committed = f"{proof.digest_type}:{proof.digest}"
    checked_against = content is not None or expected_digest is not None
    digest_identity = ("mismatch" if any(i.code == reasons.PROOF_DIGEST_MISMATCH for i in issues) else "match") if checked_against else "unverified"
    summary = {
        "digest_type": proof.digest_type,
        "committed_digest": committed,
        "digest_identity": digest_identity,
        "operations": proof.operations,
        "verified_against_chain": False,
        "header_verification": header_verification,
        "attestations": [_attestation_dict(a) for a in proof.attestations],
    }
    return summary, issues


# ------------------------------------------------------------------ commands


def cmd_validate(args, out: _Output) -> int:
    results, lines, failed = [], [], False
    for path in args.files:
        try:
            body = _read_record(path)
            results.append({"file": path, "valid": True, "record_digest": record_digest(body), "issues": []})
            lines.append(f"valid    {path}  {record_digest(body)}")
        except RefusalError as error:
            failed = True
            results.append({"file": path, "valid": False, "issues": _issues(error.issues)})
            lines += [f"REFUSED  {path}"] + _issue_lines(error.issues)
    out.emit({"results": results}, lines)
    return FAILED if failed else OK


def cmd_digest(args, out: _Output) -> int:
    data = Path(args.file).read_bytes()
    if args.content:
        digest, kind = content_digest(data), "content"
    else:
        digest, kind = record_digest(load_record(data)), "record"
    out.emit({"kind": kind, "digest": digest, "byte_length": len(data) if args.content else None}, [digest])
    return OK


def cmd_verify(args, out: _Output) -> int:
    if args.record is None and not args.ots:
        raise _Usage("verify requires a record file or --ots <proof.ots>")
    content = Path(args.content).read_bytes() if args.content else None

    if args.record is None:
        ots_summary, issues = _check_ots(
            args.ots,
            content=content,
            expected_digest=args.expected_digest,
            block_headers_path=args.block_headers,
        )
        content_identity = "unavailable"
        if content is not None and ots_summary is not None:
            content_identity = "mismatch" if any(i.code == reasons.PROOF_DIGEST_MISMATCH for i in issues) else "match"
        hv = None if ots_summary is None else ots_summary.get("header_verification")
        ts_assurance = (
            "caller_header_verified" if hv and hv.get("matched")
            else "unavailable"
        )
        data = {
            "ots_proof": ots_summary,
            "content_identity": content_identity,
            "timestamp_assurance": ts_assurance,
            "issues": _issues(issues),
        }
        lines = []
        if ots_summary is not None:
            lines.append(f"ots digest          {ots_summary['committed_digest']} ({ots_summary['digest_identity']})")
            lines.append(f"ots operations      {ots_summary['operations']}")
            for att in ots_summary["attestations"]:
                lines.append(f"ots attestation     UNVERIFIED: {att['description']}")
            if hv is not None:
                lines.append(f"ots headers         {hv['status']} (authority: {hv['chain_authority']})")
        if ts_assurance == "caller_header_verified":
            lines.append("timestamp assurance caller_header_verified (matched caller-supplied block header; network consensus not checked)")
        else:
            lines.append("timestamp assurance unavailable (attestations parsed offline; never checked against Bitcoin)")
        lines += _issue_lines(issues)
        out.emit(data, lines)
        return FAILED if issues else OK

    body = _read_record(args.record)
    records = RecordStore(args.store).records() if args.store else []
    result = verify(body, expected_digest=args.expected_digest, content=content, records=records, check_profiles=args.profiles)
    selector = None
    if body["record_type"] == "source_assertion" and content is not None:
        snapshot = next((r for r in records if r["record_type"] == body["resource"]["record_type"]
                         and r["id"] == body["resource"]["id"] and r["revision"] == body["resource"]["revision"]), None)
        selector = check_selector(body, content, snapshot=snapshot)
    issues = list(result.issues) + (list(selector.issues) if selector else [])
    data = {
        "record_digest": result.record_digest,
        "record_identity": result.record_identity,
        "content_identity": result.content_identity,
        "references": [{"pointer": r.pointer, "result": r.result} for r in result.references],
        "selector": None if selector is None else {"result": selector.result, "checked": list(selector.checked)},
        "timestamp_assurance": result.timestamp_assurance,
        "signature": result.signature,
    }
    lines = [
        f"record digest       {result.record_digest}",
        f"record identity     {result.record_identity}",
        f"content identity    {result.content_identity}",
    ]
    lines += [f"reference {r.pointer:<10} {r.result}" for r in result.references]
    if selector is not None:
        lines.append(f"selector            {selector.result} ({', '.join(selector.checked) or 'nothing checkable'})")
    if args.ots:
        body_content = body.get("content") if isinstance(body.get("content"), dict) else None
        target_digest = (
            None if content is not None
            else body_content["digest"] if body_content and isinstance(body_content.get("digest"), str)
            else result.record_digest
        )
        ots_summary, ots_issues = _check_ots(
            args.ots,
            content=content,
            expected_digest=target_digest,
            block_headers_path=args.block_headers,
        )
        data["ots_proof"] = ots_summary
        issues += ots_issues
        if ots_summary is not None:
            lines.append(f"ots digest          {ots_summary['committed_digest']} ({ots_summary['digest_identity']})")
            for att in ots_summary["attestations"]:
                lines.append(f"ots attestation     UNVERIFIED: {att['description']}")
            hv = ots_summary.get("header_verification")
            if hv is not None:
                lines.append(f"ots headers         {hv['status']} (authority: {hv['chain_authority']})")
    data["issues"] = _issues(issues)
    lines += [f"timestamp assurance {result.timestamp_assurance}", f"signature           {result.signature}"]
    lines += _issue_lines(issues)
    out.emit(data, lines)
    mismatch = issues or (selector is not None and selector.result == "mismatch")
    return FAILED if mismatch else OK


def cmd_store_init(args, out: _Output) -> int:
    RecordStore.create(args.store)
    out.emit({"store": args.store, "created": True}, [f"created store {args.store}"])
    return OK


def cmd_store_append(args, out: _Output) -> int:
    bodies = [_read_record(path) for path in args.files]
    entries = []
    with RecordStore(args.store, writer=True) as store:
        for path, body in zip(args.files, bodies):
            entry = store.append(body, check_profiles=args.profiles)
            entries.append({"file": path, **entry.as_index(), "appended": entry.appended})
    lines = [
        f"{'appended' if e['appended'] else 'present '} seq={e['sequence']} {e['record_type']} {e['id']} r{e['revision']} {e['digest']}"
        for e in entries
    ]
    out.emit({"entries": entries}, lines)
    return OK


def cmd_store_verify(args, out: _Output) -> int:
    cp = parse_json(Path(args.checkpoint).read_bytes()) if args.checkpoint else None
    report = RecordStore(args.store).verify(checkpoint=cp, check_profiles=args.profiles)
    data = {
        "ok": report.ok,
        "entries": report.entries,
        "bodies": report.bodies,
        "checkpoint_verified": report.checkpoint_verified,
        "profiles_checked": report.profiles_checked,
        "lock_holder": report.lock_holder,
        "lock_note": "holder details last written by a writer; a reader cannot tell whether that holder is still alive",
        "scope": "identity and references only; run 'comuvia reproduce' to check stored evaluation results",
        "issues": _issues(report.issues),
        "detection_limit": report.detection_limit,
    }
    holder = report.lock_holder or "none recorded"
    lines = [f"{'OK' if report.ok else 'PROBLEMS FOUND'}: {report.entries} index entries, {report.bodies} bodies"]
    if args.checkpoint:
        lines.append(f"checkpoint: {'verified' if report.checkpoint_verified else 'FAILED'}")
    if args.profiles:
        lines.append("profiles: checked")
    lines.append(f"writer details last recorded: {holder} (a reader cannot tell whether that writer is alive)")
    lines += _issue_lines(report.issues)
    lines.append(f"limit: {report.detection_limit}")
    lines.append("scope: identity and references only; run 'comuvia reproduce' to check stored evaluation results")
    out.emit(data, lines)
    return OK if report.ok else FAILED


def cmd_store_show(args, out: _Output) -> int:
    store = RecordStore(args.store)
    if args.latest:
        bodies = [b for _, b in sorted(store.latest().items())]
    else:
        bodies = store.records()
    if args.record_type:
        bodies = [b for b in bodies if b["record_type"] == args.record_type]
    if args.id:
        bodies = [b for b in bodies if b["id"] == args.id]
    rows = [{"record_type": b["record_type"], "id": b["id"], "revision": b["revision"], "digest": record_digest(b)} for b in bodies]
    data = {"records": bodies if args.bodies else rows}
    out.emit(data, [f"{r['record_type']:<20} {r['id']} r{r['revision']} {r['digest']}" for r in rows])
    return OK


def cmd_store_export(args, out: _Output) -> int:
    store = RecordStore(args.store)
    payload = store.export_jsonl(args.out)
    count = payload.count(b"\n")
    digest = content_digest(payload)
    if args.out:
        out.emit(
            {"store": args.store, "out": args.out, "records": count, "byte_length": len(payload), "digest": digest},
            [f"exported {count} records ({len(payload)} bytes, {digest}) to {args.out}"],
        )
    elif out.as_json:
        out.emit(
            {"store": args.store, "records": count, "byte_length": len(payload), "digest": digest, "jsonl": payload.decode("utf-8")},
            [],
        )
    else:
        sys.stdout.buffer.write(payload)
        sys.stdout.flush()
    return OK


def cmd_store_import(args, out: _Output) -> int:
    with RecordStore(args.store, writer=True) as store:
        imported = store.import_jsonl(args.file, check_profiles=args.profiles)
    entries = [{**e.as_index(), "appended": e.appended} for e in imported]
    lines = [
        f"{'appended' if e['appended'] else 'present '} seq={e['sequence']} {e['record_type']} {e['id']} r{e['revision']} {e['digest']}"
        for e in entries
    ]
    out.emit({"file": args.file, "entries": entries}, lines or [f"imported 0 records from {args.file}"])
    return OK


def cmd_store_checkpoint(args, out: _Output) -> int:
    cp = RecordStore(args.store).checkpoint()
    if args.out:
        dest = Path(args.out)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(canonicalize(cp) + b"\n")
    lines = [f"checkpoint entries={cp['entries']} head={cp['head_digest'] or 'none'} index={cp['index_sha256']}"]
    if args.out:
        lines.append(f"wrote {args.out}")
    out.emit(cp, lines)
    return OK


def cmd_store_repair(args, out: _Output) -> int:
    with RecordStore(args.store, writer=True) as store:
        removed = store.truncate_torn_tail()
    out.emit({"torn_bytes_removed": removed}, [f"removed {removed} bytes of an incomplete final index line"])
    return OK


def cmd_evaluate(args, out: _Output) -> int:
    if args.append and not args.store:
        raise _Usage("--append requires --store")
    if args.append and (not args.evaluated_at or not args.recorded_by):
        raise _Usage("--append requires --evaluated-at and --recorded-by")
    for name in ("evaluated_at", "recorded_at"):
        value = getattr(args, name)
        if value is not None and instant(value) is None:
            raise _Usage(f"--{name.replace('_', '-')} must be an RFC 3339 timestamp with an offset")
    records = RecordStore(args.store).records() if args.store else [_read_record(p) for p in args.files]
    report = evaluate(records)
    data = report.as_json()
    appended = []
    if args.append:
        bodies = evaluation_records(
            report, records,
            evaluated_at=args.evaluated_at, recorded_by=args.recorded_by, recorded_at=args.recorded_at or _now(),
        )
        with RecordStore(args.store, writer=True) as store:
            for body in bodies:
                entry = store.append(body)
                appended.append({"id": body["id"], "digest": entry.digest, "appended": entry.appended})
        data["evaluation_records"] = appended
    counts = report.counts
    lines = [f"scoring rule {report.scoring_rule['id']} v{report.scoring_rule['version']} {report.scoring_rule['digest']}"]
    lines.append("counts: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
    for r in report.results:
        loss = "" if r.loss is None else f" loss {json.dumps(r.loss)}"
        why = f" ({', '.join(r.reasons)})" if r.reasons else ""
        lines.append(f"  {r.status:<10} {r.kind:<9} {r.record['id']} r{r.record['revision']}{loss}{why}")
    lines += [f"  {'appended' if a['appended'] else 'present'} evaluation {a['id']}" for a in appended]
    lines.append("no aggregate score is computed")
    out.emit(data, lines)
    return OK


def cmd_reproduce(args, out: _Output) -> int:
    store = RecordStore(args.store)
    records = store.records()
    evaluations = [b for b in records if b["record_type"] == "evaluation"]
    if args.ids:
        evaluations = [b for b in evaluations if b["id"] in set(args.ids)]
        missing = set(args.ids) - {b["id"] for b in evaluations}
        if missing:
            raise _Usage(f"no stored evaluation with id {sorted(missing)}")
    results, lines, failed = [], [], False
    for body in evaluations:
        reproduction = reproduce(body, records)
        failed |= reproduction.result != "match"
        results.append({
            "id": body["id"], "revision": body["revision"], "result": reproduction.result,
            "reason": reproduction.reason, "stored": reproduction.stored, "recomputed": reproduction.recomputed,
        })
        loss = reproduction.stored.get("loss")
        lines.append(f"{reproduction.result:<11} {body['id']} r{body['revision']} loss {json.dumps(loss)}"
                     + (f" ({reproduction.reason})" if reproduction.reason else ""))
    out.emit({"results": results}, lines or ["no stored evaluations"])
    return FAILED if failed else OK


_WINDOWS_DEVICES = frozenset({
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
})


def _check_regular_input_path(raw_path: str, pointer: str = "") -> Path:
    if "\x00" in raw_path or raw_path.startswith("\\\\") or raw_path.startswith("//"):
        raise RefusalError([Issue(pointer, reasons.INVALID_CONTENT_INPUT, "network/UNC paths are refused")])
    p = Path(raw_path)
    if p.drive.startswith("\\\\"):
        raise RefusalError([Issue(pointer, reasons.INVALID_CONTENT_INPUT, "UNC paths are refused")])
    if p.is_symlink() or not p.is_file():
        raise RefusalError([Issue(pointer, reasons.INVALID_CONTENT_INPUT, f"{raw_path} is not a regular file")])
    return p.resolve()


def _load_path_map(map_path: str) -> dict[str, bytes]:
    p = _check_regular_input_path(map_path)
    base_dir = p.parent
    raw_map = parse_json(p.read_bytes())
    if not isinstance(raw_map, dict):
        raise _Usage(f"{map_path} must be a JSON object mapping keys to relative file paths inside {base_dir}")
    loaded: dict[str, bytes] = {}
    for key, rel in raw_map.items():
        ptr = pointer_join("", str(key))
        if not isinstance(key, str) or key == "" or not isinstance(rel, str) or rel == "":
            raise RefusalError([Issue(ptr, reasons.INVALID_CONTENT_INPUT, "map entry must map a non-empty key to a relative file path")])
        if "\x00" in rel or rel.startswith(("/", "\\")):
            raise RefusalError([Issue(ptr, reasons.INVALID_CONTENT_INPUT, "mapped path must be relative to the map directory")])
        rel_path = Path(rel)
        if rel_path.is_absolute() or rel_path.drive or rel_path.root:
            raise RefusalError([Issue(ptr, reasons.INVALID_CONTENT_INPUT, "mapped path must not carry a drive, root or UNC prefix")])
        parts = rel_path.parts
        if not parts or any(part in ("..", "") for part in parts):
            raise RefusalError([Issue(ptr, reasons.INVALID_CONTENT_INPUT, "mapped path must not traverse parent directories")])
        for part in parts:
            stem = part.split(".", 1)[0].upper()
            if stem in _WINDOWS_DEVICES:
                raise RefusalError([Issue(ptr, reasons.INVALID_CONTENT_INPUT, "mapped path must not name a reserved device")])
        cur = base_dir
        for part in parts:
            if part == ".":
                continue
            cur = cur / part
            if cur.is_symlink():
                raise RefusalError([Issue(ptr, reasons.INVALID_CONTENT_INPUT, "mapped path must not traverse symlinks")])
        resolved = cur.resolve()
        if not resolved.is_relative_to(base_dir) or not resolved.is_file() or resolved.is_symlink():
            raise RefusalError([Issue(ptr, reasons.INVALID_CONTENT_INPUT, "mapped path must name a regular file inside the map directory")])
        loaded[key] = resolved.read_bytes()
    return loaded


def cmd_bundle_verify(args, out: _Output) -> int:
    content_map = _load_path_map(args.content_map) if args.content_map else None
    embedded_map = _load_path_map(args.embedded_map) if args.embedded_map else {}
    exp_manifest = parse_json(_check_regular_input_path(args.expectation, "/expectation").read_bytes()) if args.expectation else None

    def _locate_embedded(loc):
        if isinstance(loc, str):
            return embedded_map.get(loc)
        return None

    report = verify_bundle(
        args.target,
        contents=content_map,
        require_retained_content=args.require_content,
        check_selectors=not args.no_selectors,
        check_profiles=not args.no_profiles,
        check_embedded_pins=bool(args.check_embedded or args.embedded_map),
        locate_embedded=_locate_embedded if args.embedded_map else None,
        expectation_manifest=exp_manifest,
        check_hygiene=args.citation_hygiene,
    )
    data = {
        "ok": report.ok,
        "records_checked": report.records_checked,
        "contents_checked": report.contents_checked,
        "selectors_checked": report.selectors_checked,
        "profiles_checked": report.profiles_checked,
        "embedded_checked": report.embedded_checked,
        "expectation_checked": report.expectation_checked,
        "hygiene_checked": report.hygiene_checked,
        "issues": _issues(report.issues),
    }
    lines = [
        f"{'OK' if report.ok else 'PROBLEMS FOUND'}: records={report.records_checked}, "
        f"contents={report.contents_checked}, selectors={report.selectors_checked}, "
        f"profiles={report.profiles_checked}, embedded={report.embedded_checked}, "
        f"expectation={report.expectation_checked}, hygiene={report.hygiene_checked}"
    ] + _issue_lines(report.issues)
    out.emit(data, lines)
    return OK if report.ok else FAILED


def cmd_bundle_expectation(args, out: _Output) -> int:
    if "\x00" in args.target or args.target.startswith(("\\\\", "//")):
        raise RefusalError([Issue("", reasons.INVALID_CONTENT_INPUT, "network/UNC paths are refused")])
    target = Path(args.target)
    if target.is_dir():
        store = RecordStore(target)
        rep = store.verify()
        if not rep.ok:
            raise RefusalError(list(rep.issues))
        bodies = store.records()
    elif target.is_file() and not target.is_symlink():
        raw = target.read_bytes()
        raw_lines = raw.split(b"\n")
        if raw_lines and raw_lines[-1] == b"":
            raw_lines.pop()
        if not raw_lines:
            raise RefusalError([Issue("", reasons.INVALID_JSON, "JSONL input is empty")])
        bodies = []
        line_issues: list[Issue] = []
        for idx, ln in enumerate(raw_lines):
            if ln.endswith(b"\r"):
                ln = ln[:-1]
            try:
                bodies.append(load_record(ln))
            except RefusalError as error:
                line_issues.extend(Issue(f"line:{idx + 1}{i.pointer}", i.code, i.message) for i in error.issues)
        if line_issues:
            raise RefusalError(line_issues)
    else:
        raise RefusalError([Issue("", reasons.NOT_A_STORE, f"{args.target} is neither a comuvia store nor a regular JSONL file")])

    conflicts = revision_conflicts(bodies)
    if conflicts:
        raise RefusalError(conflicts)
    pf = preflight(bodies)
    if not pf["ok"]:
        raise RefusalError([
            Issue("", reasons.REVISION_CONFLICT, f"duplicate or malformed record keys: {pf}")
        ])
    exp = expectation(bodies)
    if args.out:
        dest = Path(args.out)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(canonicalize(exp) + b"\n")
    lines = [f"expectation entries={len(exp['entries'])} ids={len(exp['latest'])}"]
    if args.out:
        lines.append(f"wrote {args.out}")
    out.emit(exp, lines)
    return OK


def cmd_bundle_amendments(args, out: _Output) -> int:
    if "\x00" in args.target or args.target.startswith(("\\\\", "//")):
        raise RefusalError([Issue("", reasons.INVALID_CONTENT_INPUT, "network/UNC paths are refused")])
    content_map = _load_path_map(args.content_map) if args.content_map else {}
    bodies, load_issues = _load_bundle_source(args.target)
    issues: list[Issue] = list(load_issues)
    valid_bodies: list[dict] = []
    for pos, body in enumerate(bodies):
        if not isinstance(body, dict):
            issues.append(Issue(f"/{pos}", reasons.NOT_AN_OBJECT, "record must be a mapping"))
            continue
        v_issues = validate(body)
        if v_issues:
            rec_name = _amnd.label(_amnd.key_of(body))
            issues.extend(Issue(f"{rec_name}:{vi.pointer}", vi.code, vi.message) for vi in v_issues)
        else:
            valid_bodies.append(body)

    verified_contents: dict[tuple, bytes] = {}
    for body in valid_bodies:
        key = _amnd.key_of(body)
        raw = content_map.get(_amnd.label(key))
        if raw is not None and verify(body, content=raw).content_identity == "match":
            verified_contents[key] = raw

    integrity = _amnd.check_amendments(valid_bodies, verified_contents, require_complete=False)
    issues.extend(Issue(f"{i.record}:{i.pointer}", i.code, i.message) for i in integrity)

    review_records = [
        b for b in valid_bodies
        if b.get("record_type") == "artifact_descriptor" and b.get("content_schema") == _er.REVIEW
    ]
    if args.review_id:
        selected = [b for b in review_records if b.get("id") == args.review_id]
        if not selected:
            raise _Usage(f"no edition-review/1 record with id {args.review_id!r}")
    else:
        targeted_keys: set[tuple] = set()
        for body in valid_bodies:
            if body.get("record_type") == "artifact_descriptor" and body.get("content_schema") == _amnd.AMENDMENT_SCHEMA:
                raw = verified_contents.get(_amnd.key_of(body))
                if raw is not None:
                    try:
                        parsed = parse_json(raw)
                    except RefusalError:
                        parsed = None
                    if isinstance(parsed, dict) and isinstance(parsed.get("edition_review"), dict):
                        er_pin = parsed["edition_review"]
                        targeted_keys.add((er_pin.get("record_type"), er_pin.get("id"), er_pin.get("revision")))
        selected = [b for b in review_records if _amnd.key_of(b) in targeted_keys] or review_records

    selected = sorted(selected, key=lambda b: (b["id"], b["revision"]))
    editions = [_amnd.amendment_status(rev, valid_bodies, verified_contents) for rev in selected]
    incomplete = any(
        ed["effective_edition_state"] in ("remediation_pending", "supersede_required")
        for ed in editions
    )
    ok = not issues and not (args.require_remediated and incomplete)
    data = {
        "ok": ok,
        "profile": _amnd.NAMESPACE,
        "require_remediated": bool(args.require_remediated),
        "editions": editions,
        "issues": _issues(sorted(set(issues))),
        "limitations": list(_amnd.LIMITATIONS),
    }
    lines: list[str] = []
    for ed in editions:
        c = ed["counts"]
        name = ed["edition"] or ed["edition_review"]["id"]
        lines.append(
            f"{name}: state={ed['effective_edition_state']} "
            f"clarification={c['clarification']} scope_note={c['scope_note']} "
            f"erratum={c['erratum']} retraction={c['retraction']} "
            f"withdrawn={ed['withdrawn_count']} unremediated={len(ed['unremediated'])}"
        )
    if not lines:
        lines.append("no edition-review/1 records found")
    lines += _issue_lines(sorted(set(issues)))
    lines.append("note: remediation receipts record observations, not offline verification")
    out.emit(data, lines)
    return OK if ok else FAILED


def cmd_affected_checks(args, out: _Output) -> int:
    if "\x00" in args.target or args.target.startswith(("\\\\", "//")):
        raise RefusalError([Issue("", reasons.INVALID_CONTENT_INPUT, "network/UNC paths are refused")])
    bodies, load_issues = _load_bundle_source(args.target)
    if load_issues:
        raise RefusalError(load_issues)
    changed = _read_record(args.changed)
    content_map = _load_path_map(args.content_map) if args.content_map else None
    result = affected_checks(bodies, changed, contents=content_map)
    s = result["summary"]
    lines = [
        f"affected-checks changed={result['changed']['record_type']}/{result['changed']['id']}/r{result['changed']['revision']} "
        f"changed={s['changed']} ambiguous={s['ambiguous']} unscoped={s['unscoped']} "
        f"context_changed={s['context_changed']} unchanged={s['unchanged']} "
        f"unaffected={s['unaffected']} unknown={s['unknown']}"
    ]
    for chk in result["checks"]:
        rec = chk["record"]
        detail = chk.get("result", chk["status"])
        lines.append(f"  {rec['id']} r{rec['revision']} ({chk['verdict']}): {chk['status']} [{detail}]")
    out.emit(result, lines)
    return OK


def cmd_store_rebuild(args, out: _Output) -> int:
    built_bodies, load_issues = _load_bundle_source(args.file)
    if load_issues:
        raise RefusalError(load_issues)
    ignore = tuple(args.ignore) if args.ignore else ("recorded_by", "recorded_at")
    store = RecordStore(args.store, writer=bool(args.apply))
    try:
        plan = plan_rebuild(store, built_bodies, ignore=ignore)
        applied_entries = []
        if args.apply:
            applied_entries = [e.as_index() for e in apply_rebuild(store, plan, check_profiles=args.profiles)]
    finally:
        store.close()
    payload = {
        **plan.as_dict(),
        "applied": bool(args.apply),
        "appended_count": len(applied_entries),
        "entries": applied_entries,
    }
    c = payload["counts"]
    lines = [
        f"rebuild {'APPLIED' if args.apply else 'PLAN'}: "
        f"new={c['new']} revised={c['revised']} unchanged={c['unchanged']} "
        f"absent={c['absent']} unresolved={c['unresolved']}"
    ]
    for step in payload["steps"]:
        ref = step["reference"]
        lines.append(f"  {step['action']:<9} {ref['record_type']}/{ref['id']}/r{ref['revision']} {ref['digest']}")
    out.emit(payload, lines)
    return OK


def cmd_clean_text(args, out: _Output) -> int:
    raw_bytes = _check_regular_input_path(args.file, "/file").read_bytes()
    try:
        raw_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as error:
        raise RefusalError([Issue("/file", reasons.INVALID_UTF8, str(error))]) from None
    cleaned = clean_text(raw_text)
    cleaned_bytes = cleaned.encode("utf-8")
    if args.out:
        dest = Path(args.out)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(cleaned_bytes)
    data = {
        "rule": TEXT_CLEANING,
        "raw_digest": content_digest(raw_bytes),
        "cleaned_digest": content_digest(cleaned_bytes),
        "text": cleaned,
    }
    lines = [f"wrote {args.out} ({data['cleaned_digest']})"] if args.out else [cleaned]
    out.emit(data, lines)
    return OK


def cmd_schema_list(args, out: _Output) -> int:
    folder = schema_dir()
    entries = []
    for name in ("common", *RECORD_TYPES):
        raw = folder.joinpath(f"{name}.json").read_bytes()
        doc = parse_json(raw)
        entries.append({
            "name": name,
            "id": doc.get("$id"),
            "byte_length": len(raw),
            "sha256": content_digest(raw),
        })
    lines = [f"{e['name']:<22} {e['id']}  {e['sha256']}" for e in entries]
    out.emit({"schemas": entries}, lines)
    return OK


def cmd_schema_show(args, out: _Output) -> int:
    valid_names = ("common", *RECORD_TYPES)
    if args.name not in valid_names:
        raise _Usage(f"unknown schema {args.name!r} (expected one of {', '.join(valid_names)})")
    raw = schema_dir().joinpath(f"{args.name}.json").read_bytes()
    doc = parse_json(raw)
    if out.as_json:
        out.emit(doc, [])
    else:
        print(raw.decode("utf-8"), end="" if raw.endswith(b"\n") else "\n")
    return OK


def cmd_bundle_report(args, out: _Output) -> int:
    if "\x00" in args.target or args.target.startswith(("\\\\", "//")):
        raise RefusalError([Issue("", reasons.INVALID_CONTENT_INPUT, "network/UNC paths are refused")])
    content_map = _load_path_map(args.content_map) if args.content_map else None
    exp_manifest = parse_json(_check_regular_input_path(args.expectation, "/expectation").read_bytes()) if args.expectation else None
    bodies, load_issues = _load_bundle_source(args.target)
    if load_issues:
        raise RefusalError(load_issues)
    rep = verification_report(
        bodies,
        contents=content_map,
        require_content=args.require_content,
        check_selectors=not args.no_selectors,
        check_profiles=not args.no_profiles,
        citation_hygiene=args.citation_hygiene,
        expected=exp_manifest,
        title=args.title,
        subject=args.subject,
        prepared_for=args.prepared_for,
        prepared_at=args.prepared_at,
    )
    md = render_markdown(rep)
    if args.out:
        dest = Path(args.out)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if args.format == "json" or out.as_json:
            dest.write_text(json.dumps(rep, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
        else:
            dest.write_text(md, encoding="utf-8")
    if out.as_json or args.format == "json":
        print(json.dumps(rep, indent=2, ensure_ascii=False, sort_keys=True))
    else:
        print(md, end="")
    return OK if rep["ok"] else FAILED


def cmd_bundle_export(args, out: _Output) -> int:
    if "\x00" in args.target or args.target.startswith(("\\\\", "//")):
        raise RefusalError([Issue("", reasons.INVALID_CONTENT_INPUT, "network/UNC paths are refused")])
    bodies, load_issues = _load_bundle_source(args.target)
    if load_issues:
        raise RefusalError(load_issues)
    if args.format == "prov-json":
        exported = export_prov_json(bodies)
    else:
        exported = export_in_toto(bodies, predicate_type=args.predicate_type)
    serialized = json.dumps(exported, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    if args.out:
        dest = Path(args.out)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(serialized, encoding="utf-8")
    if out.as_json or not args.out:
        print(serialized, end="")
    else:
        print(f"wrote {args.format} export to {args.out}")
    return OK


# ------------------------------------------------------------------ parser


class _Usage(Exception):
    pass


def build_parser() -> argparse.ArgumentParser:
    # --json is accepted before or after the command; SUPPRESS keeps a subcommand's default
    # from overwriting a value given at the top level.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="machine-readable JSON output")
    parser = argparse.ArgumentParser(
        prog="comuvia",
        description="Offline evidence and prediction records: validate, digest, verify, store, evaluate, reproduce.",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable JSON output")
    parser.add_argument("--version", action="version", version=f"comuvia {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("validate", parents=[common], help="validate record files")
    p.add_argument("files", nargs="+")
    p.set_defaults(handler=cmd_validate)

    p = sub.add_parser("digest", parents=[common], help="record digest of a record file, or content digest of raw bytes")
    p.add_argument("file")
    p.add_argument("--content", action="store_true", help="digest the file's exact bytes instead of a record")
    p.set_defaults(handler=cmd_digest)

    p = sub.add_parser("verify", parents=[common], help="verify a record or detached .ots proof offline")
    p.add_argument("record", nargs="?", help="record file (optional when --ots is given)")
    p.add_argument("--content", help="retained bytes of the resource or target file")
    p.add_argument("--expected-digest", help="expected sha256:... digest")
    p.add_argument("--store", help="store whose records resolve the record's references")
    p.add_argument("--ots", help="detached OpenTimestamps proof (.ots) to parse offline")
    p.add_argument("--block-headers", help="JSON file of caller-supplied block headers for offline .ots Merkle root verification")
    p.add_argument("--profiles", action="store_true", help="also check packaged dependency profiles under extensions")
    p.set_defaults(handler=cmd_verify)

    store = sub.add_parser("store", parents=[common], help="single-writer record store").add_subparsers(dest="store_command", required=True)
    p = store.add_parser("init", parents=[common], help="create an empty store")
    p.add_argument("store")
    p.set_defaults(handler=cmd_store_init)
    p = store.add_parser("append", parents=[common], help="append record files (takes the writer lock)")
    p.add_argument("store")
    p.add_argument("files", nargs="+")
    p.add_argument("--profiles", action="store_true", help="refuse records with broken or invalid dependency profiles")
    p.set_defaults(handler=cmd_store_append)
    p = store.add_parser(
        "verify", parents=[common],
        help="check index, bodies, references and optional checkpoint (identity only; use 'reproduce' for evaluation results)",
    )
    p.add_argument("store")
    p.add_argument("--checkpoint", help="independently retained checkpoint JSON file")
    p.add_argument("--profiles", action="store_true", help="also check packaged dependency profiles on stored records")
    p.set_defaults(handler=cmd_store_verify)
    p = store.add_parser("show", parents=[common], help="list stored records")
    p.add_argument("store")
    p.add_argument("--latest", action="store_true", help="latest revision per record only")
    p.add_argument("--record-type")
    p.add_argument("--id")
    p.add_argument("--bodies", action="store_true", help="include full record bodies (with --json)")
    p.set_defaults(handler=cmd_store_show)
    p = store.add_parser("export", parents=[common], help="export verified records in sequence order as canonical JSONL")
    p.add_argument("store")
    p.add_argument("--out", help="destination JSONL file (default: stdout)")
    p.set_defaults(handler=cmd_store_export)
    p = store.add_parser("import", parents=[common], help="validate and append JSONL records (takes the writer lock)")
    p.add_argument("store")
    p.add_argument("file")
    p.add_argument("--profiles", action="store_true", help="refuse batches with broken or invalid dependency profiles")
    p.set_defaults(handler=cmd_store_import)
    p = store.add_parser("checkpoint", parents=[common], help="emit a tamper-evident index prefix checkpoint")
    p.add_argument("store")
    p.add_argument("--out", help="write canonical checkpoint JSON to this file")
    p.set_defaults(handler=cmd_store_checkpoint)
    p = store.add_parser("repair", parents=[common], help="operator action: remove an incomplete final index line")
    p.add_argument("store")
    p.add_argument("--truncate-torn-tail", action="store_true", required=True)
    p.add_argument("--confirm", action="store_true", required=True)
    p.set_defaults(handler=cmd_store_repair)
    p = store.add_parser("rebuild", parents=[common], help="plan or apply an incremental rebuild from a fresh JSONL build")
    p.add_argument("store")
    p.add_argument("file", help="JSONL file of freshly built revision-1 records")
    p.add_argument("--apply", action="store_true", help="write planned new/revised records into the store (default: dry-run plan)")
    p.add_argument("--ignore", action="append", default=[], help="top-level field to ignore when comparing (repeatable; default recorded_by, recorded_at)")
    p.add_argument("--profiles", action="store_true", help="enforce dependency profiles when applying")
    p.set_defaults(handler=cmd_store_rebuild)

    p = sub.add_parser("evaluate", parents=[common], help="evaluate forecasts and narrative candidates")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--store")
    source.add_argument("--files", nargs="+")
    p.add_argument("--append", action="store_true", help="append evaluation records to the store")
    p.add_argument("--evaluated-at", help="explicit evaluation time for appended records (RFC 3339)")
    p.add_argument("--recorded-by", help="agent recording the evaluations, e.g. evaluator:name")
    p.add_argument("--recorded-at", help="recording time (RFC 3339); defaults to now")
    p.set_defaults(handler=cmd_evaluate)

    p = sub.add_parser("reproduce", parents=[common], help="re-derive stored evaluations from their pinned inputs")
    p.add_argument("--store", required=True)
    p.add_argument("ids", nargs="*", help="evaluation ids (default: every stored evaluation)")
    p.set_defaults(handler=cmd_reproduce)

    bundle = sub.add_parser("bundle", parents=[common], help="whole-bundle verification and expectation manifests").add_subparsers(dest="bundle_command", required=True)
    p = bundle.add_parser("verify", parents=[common], help="verify records, retained bytes, selectors, profiles and expectations")
    p.add_argument("target", help="store directory or JSONL file")
    p.add_argument("--content-map", help="JSON mapping 'type/id/rN' to retained content file paths")
    p.add_argument("--require-content", action="store_true", help="fail if any retained snapshot or descriptor lacks content bytes")
    p.add_argument("--no-selectors", action="store_true", help="skip source_assertion selector checks")
    p.add_argument("--no-profiles", action="store_true", help="skip dependency, edition-review, amendment, claim-support, page-evidence and citation-hygiene profile checks")
    p.add_argument("--check-embedded", action="store_true", help="check embedded pins and {file|path, sha256} references in JSON artifacts")
    p.add_argument("--embedded-map", help="JSON mapping embedded locator strings to file paths")
    p.add_argument("--expectation", help="independently retained expectation manifest JSON")
    p.add_argument("--citation-hygiene", action="store_true",
                   help="apply org.comuvia.citation-hygiene/v1 rules to the whole bundle (they apply to records "
                        "carrying the extension without this flag)")
    p.set_defaults(handler=cmd_bundle_verify)
    p = bundle.add_parser("expectation", parents=[common], help="emit an expectation manifest for a store or JSONL bundle")
    p.add_argument("target", help="store directory or JSONL file")
    p.add_argument("--out", help="write canonical expectation JSON to this file")
    p.set_defaults(handler=cmd_bundle_expectation)
    p = bundle.add_parser("amendments", parents=[common], help="report post-release amendment and remediation observation status")
    p.add_argument("target", help="store directory or JSONL file")
    p.add_argument("--content-map", help="JSON mapping 'type/id/rN' to retained content file paths")
    p.add_argument("--review-id", help="limit report to one edition-review/1 record id")
    p.add_argument("--require-remediated", action="store_true",
                   help="exit non-zero when any edition is remediation_pending or supersede_required")
    p.set_defaults(handler=cmd_bundle_amendments)

    p = bundle.add_parser("report", parents=[common], help="emit a Procedures & Findings verification report (Markdown or JSON)")
    p.add_argument("target", help="store directory or JSONL file")
    p.add_argument("--content-map", help="JSON mapping 'type/id/rN' to retained content file paths")
    p.add_argument("--expectation", help="independently retained expectation manifest JSON")
    p.add_argument("--require-content", action="store_true")
    p.add_argument("--no-selectors", action="store_true")
    p.add_argument("--no-profiles", action="store_true")
    p.add_argument("--citation-hygiene", action="store_true")
    p.add_argument("--format", choices=("markdown", "json"), default="markdown")
    p.add_argument("--title", default="Comuvia Verification Report")
    p.add_argument("--subject")
    p.add_argument("--prepared-for")
    p.add_argument("--prepared-at")
    p.add_argument("--out", help="write report to this file")
    p.set_defaults(handler=cmd_bundle_report)

    p = bundle.add_parser("export", parents=[common], help="export verified bundle to W3C PROV-JSON or in-toto Statement v1")
    p.add_argument("target", help="store directory or JSONL file")
    p.add_argument("--format", choices=("prov-json", "in-toto"), required=True)
    p.add_argument("--predicate-type", default="https://comuvia.com/attestation/bundle/v1",
                   help="predicateType URI for --format in-toto")
    p.add_argument("--out", help="write exported JSON to this file")
    p.set_defaults(handler=cmd_bundle_export)

    p = sub.add_parser("affected-checks", parents=[common], help="report which assessments a corrected record touches")
    p.add_argument("target", help="store directory or JSONL file")
    p.add_argument("--changed", required=True, help="JSON file of the corrected revision (>= 2)")
    p.add_argument("--content-map", help="JSON mapping 'type/id/rN' to retained content file paths")
    p.set_defaults(handler=cmd_affected_checks)

    p = sub.add_parser("clean-text", parents=[common], help="apply the deterministic comuvia text-cleaning rule to a UTF-8 file")
    p.add_argument("file", help="UTF-8 input text file")
    p.add_argument("--out", help="write cleaned text to this file")
    p.set_defaults(handler=cmd_clean_text)

    schema = sub.add_parser("schema", parents=[common], help="inspect packaged authoritative comuvia JSON Schemas").add_subparsers(dest="schema_command", required=True)
    p = schema.add_parser("list", parents=[common], help="list packaged schema files and SHA-256 digests")
    p.set_defaults(handler=cmd_schema_list)
    p = schema.add_parser("show", parents=[common], help="print one packaged JSON Schema")
    p.add_argument("name", help="schema name (common or a comuvia record type)")
    p.set_defaults(handler=cmd_schema_show)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    out = _Output(args.json)
    try:
        return args.handler(args, out)
    except _Usage as error:
        parser.print_usage(sys.stderr)
        print(f"comuvia: error: {error}", file=sys.stderr)
        return USAGE
    except RefusalError as error:
        out.emit({"refused": True, "issues": _issues(error.issues)}, ["REFUSED"] + _issue_lines(error.issues))
        return FAILED
    except _deps.ChangeNotSuccessor as error:
        out.emit({"refused": True, "issues": [{"code": reasons.NOT_A_SUCCESSOR, "pointer": "", "message": str(error)}]},
                 ["REFUSED", f"  {reasons.NOT_A_SUCCESSOR}: {error}"])
        return FAILED
    except FileNotFoundError as error:
        out.emit({"refused": True, "issues": [{"code": "file_not_found", "pointer": "", "message": str(error)}]},
                 [f"REFUSED: {error}"])
        return FAILED


if __name__ == "__main__":
    sys.exit(main())
