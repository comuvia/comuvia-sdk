"""Check the integrity of the synthetic fixtures under fixtures/synthetic.

Standard library plus the in-tree comuvia source; Python 3.11+. It checks:

- each retained source file matches exactly one snapshot's content digest and byte length
  (``source/`` is optional when a fixture has no retained snapshot);
- each file in an optional ``artifacts/`` directory matches exactly one artifact descriptor's
  content digest and byte length, one to one;
- a record file is named ``<id>.json``, or ``<id>.r<revision>.json`` when a fixture holds
  several revisions;
- every ``sha256:`` value in a record or expected.json is a real content digest, the record
  digest of a fixture record, or the digest of a formula stored in a retained tabular JSON
  source (a ``table_cell`` ``formula_sha256`` pin); no placeholders;
- JSON files have no duplicate members, no NaN/Infinity and no BOM;
- every record passes ``comuvia.validate``;
- references, including each item of an assessment's evidence list, resolve within the fixture
  and carry the target's record digest;
- text selectors (quote, prefix, suffix, code-point position) match the decoded source; a quote
  read from an image has markers instead and is not ``verbatim``;
- every record is ``comuvia/0.1`` with ``data_origin: "synthetic"``;
- Git stores source and artifact files unconverted (``text`` and ``eol`` unset), when run in a
  Git checkout;
- for a fixture whose expected.json has a ``citation_hygiene`` block: the citation-hygiene
  findings, ``verify_bundle`` result and dependency impact statuses, and every single-mutation
  probe (each changes one value, repins the records that cite it, and must produce exactly the
  expected issue code or impact status);
- for a fixture whose expected.json has an ``affected_checks`` block: the ``verify_bundle`` result,
  what ``affected_checks`` reports with and without the corrected bytes, and the stale pins;
- for a fixture whose expected.json has a ``claim_support`` block: the claim-support findings,
  the expired statements, the ``verify_bundle`` issues and every single-mutation probe;
- for a fixture whose expected.json has a ``page_evidence`` block: the page-evidence findings
  with the page's text, image, file and raw text supplied, and every single-mutation probe.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
FIXTURES = REPO / "fixtures" / "synthetic"
sys.path.insert(0, str(REPO / "packages" / "comuvia" / "src"))

from comuvia import affected_checks, record_digest, reference_to, stale_pins, validate, verify_bundle  # noqa: E402
from comuvia.profiles import amendment, citation_hygiene, claim_support, dependencies, page_evidence  # noqa: E402

DIGEST = re.compile(r"sha256:[0-9a-f]{64}")


def strict_load(path: Path):
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raise ValueError(f"{path}: BOM")

    def no_duplicates(pairs):
        keys = [k for k, _ in pairs]
        if len(keys) != len(set(keys)):
            raise ValueError(f"{path}: duplicate member in {keys}")
        return dict(pairs)

    def no_constant(token):
        raise ValueError(f"{path}: non-finite number {token}")

    return json.loads(raw.decode("utf-8"), object_pairs_hook=no_duplicates, parse_constant=no_constant)


def walk_strings(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from walk_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from walk_strings(item)
    elif isinstance(value, str):
        yield value


def ref_key(ref: dict) -> tuple:
    return (ref["record_type"], ref["id"], ref["revision"])


def check_fixture(directory: Path) -> list[str]:
    errors: list[str] = []
    sources = {
        "sha256:" + hashlib.sha256(p.read_bytes()).hexdigest(): p
        for p in (sorted((directory / "source").iterdir()) if (directory / "source").is_dir() else [])
    }
    artifact_dir = directory / "artifacts"
    artifacts = {
        "sha256:" + hashlib.sha256(p.read_bytes()).hexdigest(): p
        for p in (sorted(artifact_dir.iterdir()) if artifact_dir.is_dir() else [])
    }
    records = {}
    for path in sorted((directory / "records").glob("*.json")):
        body = strict_load(path)
        if path.stem not in (body["id"], f"{body['id']}.r{body['revision']}"):
            errors.append(f"{path.name}: file name differs from id {body['id']}")
        if body.get("schema") != "comuvia/0.1" or body.get("data_origin") != "synthetic":
            errors.append(f"{path.name}: schema/data_origin")
        for issue in validate(body):
            errors.append(f"{path.name}: refused: {issue.code} at '{issue.pointer}'")
        records[ref_key(body)] = body
    expected = strict_load(directory / "expected.json")
    record_digests = {record_digest(b): k for k, b in records.items()}
    formulas = set()
    for path in sources.values():
        try:
            sheets = json.loads(path.read_bytes().decode("utf-8")).get("sheets", {})
        except (ValueError, AttributeError):
            continue
        for sheet in sheets.values() if isinstance(sheets, dict) else []:
            cells = sheet.get("cells", {}) if isinstance(sheet, dict) else {}
            for cell in cells.values():
                if isinstance(cell, dict) and isinstance(cell.get("formula"), str):
                    formulas.add("sha256:" + hashlib.sha256(cell["formula"].encode("utf-8")).hexdigest())

    for owner, value in [*((k[1], v) for k, v in records.items()), ("expected.json", expected)]:
        for text in walk_strings(value):
            if text.startswith("sha256:") and not (text in sources or text in artifacts or text in record_digests or text in formulas):
                errors.append(f"{owner}: digest {text} is neither a source or artifact content digest, a fixture record digest nor a stored formula's digest")

    snapshots = {}
    for body in records.values():
        content = body.get("content")
        if body["record_type"] == "resource_snapshot" and content and content.get("retained"):
            source = sources.get(content["digest"])
            if source is None or source.stat().st_size != content["byte_length"]:
                errors.append(f"{body['id']}: content digest/length does not match a source file")
            else:
                snapshots[ref_key(body)] = source.read_bytes()
    if len(snapshots) != len(sources):
        errors.append("source files and retained snapshots are not one-to-one")

    described = set()
    for body in records.values():
        if body["record_type"] == "artifact_descriptor" and artifacts:
            artifact = artifacts.get(body["content"]["digest"])
            if artifact is None or artifact.stat().st_size != body["content"]["byte_length"]:
                errors.append(f"{body['id']} r{body['revision']}: content digest/length does not match an artifact file")
            else:
                described.add(body["content"]["digest"])
    if described != set(artifacts):
        errors.append("artifact files and artifact descriptors are not one-to-one")

    for body in records.values():
        for key in ("resource", "assertion", "question", "evidence"):
            pins = body.get(key, [])
            for pin in pins if isinstance(pins, list) else [pins]:
                if ref_key(pin) not in records:
                    errors.append(f"{body['id']}: unresolved reference {key}")
                elif pin["digest"] != record_digest(records[ref_key(pin)]):
                    errors.append(f"{body['id']}: reference {key} digest does not match its target")
        selector = body.get("selector")
        source = snapshots.get(ref_key(body["resource"])) if selector else None
        if source is not None and "unknown" in selector["text_quote"]:
            if body["quote"]["verbatim"] or "unknown" not in selector["text_position"]:
                errors.append(f"{body['id']}: a quote without a text selector must not claim to be verbatim text")
        elif source is not None:
            text = source.decode("utf-8")
            quote = selector["text_quote"]
            start, end = selector["text_position"]["start"], selector["text_position"]["end"]
            if text.count(quote["exact"]) != 1:
                errors.append(f"{body['id']}: quote does not occur exactly once")
            if text[start:end] != quote["exact"] or body["quote"]["exact"] != quote["exact"]:
                errors.append(f"{body['id']}: text position does not select the quote")
            if text[start - len(quote["prefix"]):start] != quote["prefix"]:
                errors.append(f"{body['id']}: prefix mismatch")
            if text[end:end + len(quote["suffix"])] != quote["suffix"]:
                errors.append(f"{body['id']}: suffix mismatch")

    for entry in expected["content_identity"]:
        snapshot = records.get(ref_key(entry["record"]))
        if snapshot is None or snapshot["content"]["digest"] != entry["digest"]:
            errors.append(f"expected.json: content identity entry for {entry['record']['id']}")

    if "citation_hygiene" in expected:
        contents = dict(snapshots)
        for body in records.values():
            if body["record_type"] == "artifact_descriptor" and body["content"]["digest"] in artifacts:
                contents[ref_key(body)] = artifacts[body["content"]["digest"]].read_bytes()
        errors += check_hygiene_block(records, contents, expected)

    if "amendments" in expected:
        contents = dict(snapshots)
        for body in records.values():
            if body["record_type"] == "artifact_descriptor" and body["content"]["digest"] in artifacts:
                contents[ref_key(body)] = artifacts[body["content"]["digest"]].read_bytes()
        errors += check_amendments_block(records, contents, expected)

    if "affected_checks" in expected:
        errors += check_affected_block(records, snapshots, expected)

    if "claim_support" in expected:
        errors += check_claim_support_block(records, snapshots, expected)

    if "page_evidence" in expected:
        held = {
            label(ref_key(body)): artifacts[body["content"]["digest"]].read_bytes()
            for body in records.values()
            if body["record_type"] == "artifact_descriptor" and body["content"]["digest"] in artifacts
        }
        errors += check_page_evidence_block(records, snapshots, held, expected)

    if shutil.which("git") and (REPO / ".git").exists():
        paths = [str(p.relative_to(REPO)) for p in [*sources.values(), *artifacts.values()]]
        attrs = subprocess.run(
            ["git", "check-attr", "text", "eol", "--", *paths],
            cwd=REPO, capture_output=True, text=True, check=True,
        ).stdout.splitlines()
        for line in attrs:
            if not line.endswith(": unset"):
                errors.append(f"git attribute not unset: {line}")
    return errors


def label(key: tuple) -> str:
    return f"{key[0]}/{key[1]}/r{key[2]}"


def hygiene_rows(records: list, contents: dict, tiers: dict) -> list[dict]:
    return [
        {"record": f.record, "pointer": f.pointer, "code": f.code, "severity": f.severity, "canonical_url": f.canonical_url}
        for f in citation_hygiene.check_citation_hygiene(records, contents=contents, domain_tiers=tiers)
    ]


def impact_statuses(records: list, changed: str, contents: dict) -> dict:
    target = next(b for b in records if label(ref_key(b)) == changed)
    report = dependencies.impact(records, target, contents=contents)
    return {
        label(ref_key(r["record"])): {k: r[k] for k in ("status", "selection_status") if k in r}
        for r in report["records"]
    }


def unescape(token: str) -> str:
    return token.replace("~1", "/").replace("~0", "~")


def mutate(records: dict, probe: dict) -> list:
    """The records after ``probe``: one value set at a JSON Pointer, then every reference repinned."""
    by_label = {label(k): k for k in records}
    bodies = {k: copy.deepcopy(b) for k, b in records.items()}

    def resolve(value):
        if isinstance(value, str) and value.startswith("@"):
            return reference_to(bodies[by_label[value[1:]]])
        if isinstance(value, dict):
            return {k: resolve(v) for k, v in value.items()}
        if isinstance(value, list):
            return [resolve(v) for v in value]
        return value

    key = by_label[probe["record"]]
    if "formula" in probe:
        value = "sha256:" + hashlib.sha256(probe["formula"].encode("utf-8")).hexdigest()
    else:
        value = resolve(probe["value"])
    tokens = [unescape(t) for t in probe["pointer"].split("/")[1:]]
    parent = bodies[key]
    for token in tokens[:-1]:
        parent = parent[int(token)] if isinstance(parent, list) else parent[token]
    if isinstance(parent, list):
        parent[int(tokens[-1])] = value
    else:
        parent[tokens[-1]] = value

    def replace(node, old, new):
        if node == old:
            return new, True
        if isinstance(node, dict):
            pairs = [(k, *replace(v, old, new)) for k, v in node.items()]
            return {k: v for k, v, _ in pairs}, any(c for _, _, c in pairs)
        if isinstance(node, list):
            items = [replace(v, old, new) for v in node]
            return [v for v, _ in items], any(c for _, c in items)
        return node, False

    queue = [key]
    while queue:
        moved = queue.pop(0)
        old, new = reference_to(records[moved]), reference_to(bodies[moved])
        if old == new:
            continue
        for other in bodies:
            if other == moved:
                continue
            before = reference_to(bodies[other])
            bodies[other], changed = replace(bodies[other], old, new)
            if changed and reference_to(bodies[other]) != before:
                queue.append(other)
    return list(bodies.values())


def check_hygiene_block(records: dict, contents: dict, expected: dict) -> list[str]:
    errors: list[str] = []
    block = expected["citation_hygiene"]
    tiers = block["domain_tiers"]
    bodies = list(records.values())
    for name, digest in expected.get("record_digests", {}).items():
        body = next((b for k, b in records.items() if label(k) == name), None)
        if body is None or record_digest(body) != digest:
            errors.append(f"expected.json: record digest of {name}")
    baseline = hygiene_rows(bodies, contents, tiers)
    if baseline != block["findings"]:
        errors.append(f"citation hygiene findings differ: {baseline}")
    report = verify_bundle(bodies, contents=contents, domain_tiers=tiers)
    if report.ok != block["verify_bundle_ok"] or not report.hygiene_checked:
        errors.append(f"verify_bundle: ok={report.ok} hygiene_checked={report.hygiene_checked} {report.issues}")
    statuses = impact_statuses(bodies, block["impact"]["changed"], contents)
    if statuses != block["impact"]["selection_status"]:
        errors.append(f"impact statuses differ: {statuses}")
    seen = {tuple(row.values()) for row in baseline}
    for probe in block["probes"]:
        mutated = mutate(records, probe)
        if probe["check"] == "hygiene":
            new = [r for r in hygiene_rows(mutated, contents, tiers) if tuple(r.values()) not in seen]
            got = {r["code"] for r in new}
            ok = got == {probe["expect"]}
        elif probe["check"] == "dependencies":
            got = {i.code for i in dependencies.check_bundle(mutated, contents)}
            ok = got == {probe["expect"]}
        else:
            found = impact_statuses(mutated, block["impact"]["changed"], contents)
            got = {k: found.get(k, {}).get("selection_status") for k in probe["expect"]}
            ok = got == probe["expect"]
        if not ok:
            errors.append(f"probe '{probe['name']}': expected {probe['expect']}, got {got}")
    return errors


def check_claim_support_block(records: dict, contents: dict, expected: dict) -> list[str]:
    errors: list[str] = []
    block = expected["claim_support"]
    bodies = list(records.values())
    for name, digest in expected.get("record_digests", {}).items():
        body = next((b for k, b in records.items() if label(k) == name), None)
        if body is None or record_digest(body) != digest:
            errors.append(f"expected.json: record digest of {name}")

    def rows(found) -> list[dict]:
        return [{k: getattr(f, k) for k in ("record", "pointer", "code", "severity", "label")} for f in found]

    baseline = rows(claim_support.check_claim_support(bodies))
    if baseline != block["findings"]:
        errors.append(f"claim support findings differ: {baseline}")
    expired = [
        f.record for f in claim_support.check_claim_support(bodies, as_of="2032-03-01") if f.code == "statement_expired"
    ]
    if expired != block["expired_as_of_2032_03_01"]:
        errors.append(f"expired statements differ: {expired}")
    issues = [[i.pointer, i.code] for i in verify_bundle(bodies, contents=contents).issues]
    if issues != block["verify_bundle_issues"]:
        errors.append(f"verify_bundle issues differ: {issues}")
    for probe in block["probes"]:
        found = rows(claim_support.check_claim_support(mutate(records, probe)))
        got = {row["code"] for row in found if row not in baseline}
        if got != {probe["expect"]}:
            errors.append(f"probe '{probe['name']}': expected {probe['expect']}, got {got}")
    return errors


def check_page_evidence_block(records: dict, contents: dict, held: dict, expected: dict) -> list[str]:
    errors: list[str] = []
    block = expected["page_evidence"]
    bodies = list(records.values())
    for name, digest in expected.get("record_digests", {}).items():
        body = next((b for k, b in records.items() if label(k) == name), None)
        if body is None or record_digest(body) != digest:
            errors.append(f"expected.json: record digest of {name}")
    supplied = {
        "contents": contents,
        "images": {block["page"]: held[block["image"]]},
        "files": {block["page"]: held[block["file"]]},
        "raw_texts": {block["page"]: held[block["raw_text"]]},
    }

    def rows(found) -> list[dict]:
        return [{k: getattr(f, k) for k in ("record", "pointer", "code", "severity")} for f in found]

    baseline = rows(page_evidence.check_page_evidence(bodies, **supplied))
    if baseline != block["findings"]:
        errors.append(f"page evidence findings differ: {baseline}")
    report = verify_bundle(bodies, contents=contents)
    if not report.ok:
        errors.append(f"verify_bundle: {report.issues}")
    for probe in block["probes"]:
        found = rows(page_evidence.check_page_evidence(mutate(records, probe), **supplied))
        got = sorted({row["code"] for row in found if row not in baseline})
        if got != probe["expect"]:
            errors.append(f"probe '{probe['name']}': expected {probe['expect']}, got {got}")
    return errors


def check_affected_block(records: dict, contents: dict, expected: dict) -> list[str]:
    errors: list[str] = []
    block = expected["affected_checks"]
    bodies = list(records.values())
    for name, digest in expected.get("record_digests", {}).items():
        body = next((b for k, b in records.items() if label(k) == name), None)
        if body is None or record_digest(body) != digest:
            errors.append(f"expected.json: record digest of {name}")
    changed = next((b for k, b in records.items() if label(k) == block["changed"]), None)
    if changed is None:
        return [*errors, f"expected.json: changed record {block['changed']} missing"]
    report = affected_checks(bodies, changed, contents=contents)
    bundle = verify_bundle(bodies, contents=contents)
    got = {
        "changed": block["changed"],
        "verify_bundle_ok": bundle.ok,
        "results": {c["record"]["id"]: c.get("result", c["status"]) for c in report["checks"]},
        "summary": report["summary"],
        "without_contents": affected_checks(bodies, changed)["summary"],
        "stale_pins": sorted(s.id for s in stale_pins(bodies)),
    }
    for name in sorted({*block, *got}):
        if block.get(name) != got.get(name):
            errors.append(f"affected checks, {name}: expected {block.get(name)}, got {got.get(name)}")
    return errors


def check_amendments_block(records: dict, contents: dict, expected: dict) -> list[str]:
    errors: list[str] = []
    block = expected["amendments"]
    bodies = list(records.values())
    for name, digest in expected.get("record_digests", {}).items():
        body = next((b for k, b in records.items() if label(k) == name), None)
        if body is None or record_digest(body) != digest:
            errors.append(f"expected.json: record digest of {name}")
    md = block.get("media_durations")
    segs = block.get("timed_segments")
    issues = amendment.check_amendments(bodies, contents, media_durations=md, timed_segments=segs)
    if issues:
        errors.append(f"amendment issues present: {issues}")
    ed_rev = next((b for k, b in records.items() if label(k) == block["edition_review"]), None)
    if ed_rev is None:
        errors.append(f"expected.json: edition_review {block['edition_review']} missing")
    else:
        st = amendment.amendment_status(ed_rev, bodies, contents, media_durations=md, timed_segments=segs)
        for field in ("effective_edition_state", "counts", "withdrawn_count", "unremediated"):
            if st[field] != block[field]:
                errors.append(f"amendment_status.{field}: expected {block[field]}, got {st[field]}")
    report = verify_bundle(bodies, contents=contents, check_embedded_pins=True, media_durations=md, timed_segments=segs)
    if report.ok != block["verify_bundle_ok"]:
        errors.append(f"verify_bundle: ok={report.ok} issues={report.issues}")
    return errors


def main() -> int:
    failed = False
    # Provider-format fixtures without comuvia records (foreglass-ledger) are checked by
    # tools/make_foreglass_fixture.py --check instead.
    for directory in sorted(p for p in FIXTURES.iterdir() if (p / "records").is_dir()):
        try:
            errors = check_fixture(directory)
        except (ValueError, KeyError, TypeError) as error:
            errors = [f"{type(error).__name__}: {error}"]
        failed |= bool(errors)
        print(f"{'FAIL' if errors else 'PASS'} {directory.name}")
        for error in errors:
            print(f"  {error}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
