"""Tests for public traversal helpers, verification reports, ecosystem exports,
offline OTS header verification, salted commitments / RFC 6962 Merkle proofs,
tiered egress projection, and new comuvia CLI parity subcommands.
"""

from __future__ import annotations

import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import comuvia
from comuvia import (
    RecordStore,
    RefusalError,
    canonicalize,
    cli,
    content_digest,
    export_in_toto,
    export_prov_json,
    iter_references,
    locate_quote,
    merkle_inclusion_proof,
    merkle_leaf_hash,
    merkle_root,
    new_record,
    ots,
    project_records,
    record_digest,
    reference_to,
    render_markdown,
    resolve_pointer,
    revise,
    salted_commitment,
    salted_digest_commitment,
    scan_egress,
    snapshot_content,
    verification_report,
    verify_merkle_inclusion_proof,
    verify_salted_commitment,
    verify_salted_digest_commitment,
)


def _run_cli(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def _make_sample_bundle(root: Path) -> tuple[list[dict], dict[str, bytes], dict[str, str]]:
    source_text = "Quarterly municipal water reserves rose 4.2 percent in Q3 2026.\n"
    source_bytes = source_text.encode("utf-8")
    source_path = root / "source.txt"
    source_path.write_bytes(source_bytes)

    snap = new_record(
        "resource_snapshot",
        "snap-water-q3",
        data_origin="synthetic",
        recorded_by="agent:test-harvester",
        recorded_at="2026-10-15T12:00:00Z",
        resource_type="document_page",
        source_version="2026-Q3",
        locator="https://example.org/water/2026-q3.txt",
        captured_at="2026-10-15T12:00:00Z",
        source_published_at={"unknown": "not_recorded"},
        language="en",
        captured_assets=["text"],
        not_captured=[],
        content=snapshot_content(source_bytes, media_type="text/plain"),
    )
    exact = "reserves rose 4.2 percent"
    selector = locate_quote(exact, source_text)
    assertion = new_record(
        "source_assertion",
        "claim-water-q3",
        data_origin="synthetic",
        recorded_by="agent:test-harvester",
        recorded_at="2026-10-15T12:01:00Z",
        resource=reference_to(snap),
        attributed_to={"name": "Municipal Water Board", "basis": "document_text"},
        quote={"exact": exact, "verbatim": True, "language": "en", "translation": None},
        selector=selector,
        assertion_kind="factual_claim",
        stated_probability=None,
    )
    assessment = new_record(
        "assessment",
        "check-water-q3",
        data_origin="synthetic",
        recorded_by="person:test-reviewer",
        recorded_at="2026-10-15T12:02:00Z",
        assertion=reference_to(assertion),
        checker="person:test-reviewer",
        evidence=[reference_to(assertion)],
        rubric={"id": "verbatim-check", "version": "1"},
        verdict="supported",
        checker_confidence={"unknown": "not_stated"},
        coverage={"scope": "full", "items_checked": 1, "items_total": 1},
        assessed_at="2026-10-15T12:02:00Z",
    )
    records = [snap, assertion, assessment]
    contents = {"resource_snapshot/snap-water-q3/r1": source_bytes}
    content_map_paths = {"resource_snapshot/snap-water-q3/r1": "source.txt"}
    return records, contents, content_map_paths


def _encode_varuint(value: int) -> bytes:
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _synthetic_bitcoin_ots(data: bytes, height: int = 870123) -> tuple[bytes, str]:
    """Build a valid synthetic OpenTimestamps proof with one sha256 append op and Bitcoin attestation."""
    digest = hashlib.sha256(data).digest()
    salt = b"synthetic-ots-salt"
    after_append = digest + salt
    merkle_raw = hashlib.sha256(after_append).digest()
    display_root = merkle_raw[::-1].hex()

    btc_tag = bytes.fromhex("0588960d73d71901")
    payload = _encode_varuint(height)
    proof_bytes = (
        ots.OTS_MAGIC
        + _encode_varuint(1)
        + bytes([0x08])  # sha256
        + digest
        + bytes([0xF0])  # append
        + _encode_varuint(len(salt))
        + salt
        + bytes([0x08])  # sha256
        + bytes([0x00])  # attestation
        + btc_tag
        + _encode_varuint(len(payload))
        + payload
    )
    return proof_bytes, display_root


class TraversalHelpersTest(unittest.TestCase):
    def test_iter_references_core_vs_extensions(self):
        with tempfile.TemporaryDirectory() as tmp:
            records, _, _ = _make_sample_bundle(Path(tmp))
            snap, assertion, assessment = records
            assessment_ext = dict(assessment)
            assessment_ext["extensions"] = {
                "org.example.custom/v1": {"extra_pin": reference_to(snap)}
            }
            core_ptrs = [p for p, _ in iter_references(assessment_ext)]
            all_ptrs = [p for p, _ in iter_references(assessment_ext, include_extensions=True)]
            self.assertEqual(core_ptrs, ["/assertion", "/evidence/0"])
            self.assertIn("/extensions/org.example.custom~1v1/extra_pin", all_ptrs)

    def test_resolve_pointer_rfc6901_strict(self):
        doc = {"a/b": [{"~key": 42}], "empty": ""}
        self.assertEqual(resolve_pointer(doc, ""), doc)
        self.assertEqual(resolve_pointer(doc, "/a~1b/0/~0key"), 42)
        self.assertEqual(resolve_pointer(doc, "/empty"), "")
        for bad in ("no-slash", "/a~1b/01", "/a~1b/-1", "/a~1b/-", "/a~1b/9", "/missing"):
            with self.subTest(pointer=bad), self.assertRaises(KeyError):
                resolve_pointer(doc, bad)


class ReportAndExportTest(unittest.TestCase):
    def test_verification_report_and_markdown_honesty(self):
        with tempfile.TemporaryDirectory() as tmp:
            records, contents, _ = _make_sample_bundle(Path(tmp))
            rep = verification_report(
                records,
                contents=contents,
                require_content=True,
                title="Water Reserves Verification",
                subject="Q3 2026 Draft",
                prepared_for="Audit Committee",
                prepared_at="2026-10-16T09:00:00Z",
            )
            self.assertTrue(rep["ok"], rep)
            self.assertEqual(rep["kind"], "procedures_and_findings")
            self.assertEqual(rep["summary"]["record_count"], 3)
            self.assertEqual(rep["summary"]["selector_checks"].get("match"), 1)
            md = render_markdown(rep)
            self.assertIn("# Water Reserves Verification", md)
            self.assertIn("not a certification", md)
            self.assertIn("PASS (0 issues)", md)
            self.assertIn("Audit Committee", md)

    def test_export_prov_json_and_in_toto_v1(self):
        with tempfile.TemporaryDirectory() as tmp:
            records, _, _ = _make_sample_bundle(Path(tmp))
            prov = export_prov_json(records)
            self.assertEqual(len(prov["entity"]), 3)
            self.assertIn("comuvia:resource_snapshot/snap-water-q3/r1", prov["entity"])
            self.assertTrue(prov["wasAttributedTo"])
            self.assertTrue(prov["wasDerivedFrom"])

            stmt = export_in_toto(records)
            self.assertEqual(stmt["_type"], "https://in-toto.io/Statement/v1")
            self.assertEqual(stmt["predicateType"], "https://comuvia.com/attestation/bundle/v1")
            self.assertEqual(stmt["predicate"]["record_count"], 3)
            self.assertEqual(stmt["subject"][0]["name"], "resource_snapshot/snap-water-q3/r1")
            self.assertEqual(len(stmt["subject"][0]["digest"]["sha256"]), 64)


class CommitmentsAndOtsHeadersTest(unittest.TestCase):
    def test_salted_commitments_and_openings(self):
        salt = "a1" * 32
        target = content_digest(b"private manifest bytes")
        c1 = salted_commitment(b"hello", salt)
        self.assertTrue(verify_salted_commitment(c1, b"hello", salt))
        self.assertFalse(verify_salted_commitment(c1, b"hello!", salt))
        self.assertFalse(verify_salted_commitment(c1, b"hello", "b2" * 32))

        c2 = salted_digest_commitment(target, salt, domain="comuvia-sep-v2")
        self.assertTrue(verify_salted_digest_commitment(c2, target, salt, domain="comuvia-sep-v2"))
        self.assertFalse(verify_salted_digest_commitment(c2, target, salt, domain="other-domain"))
        with self.assertRaises(RefusalError):
            salted_commitment(b"x", "short")

    def test_rfc6962_merkle_tree_and_inclusion_proofs(self):
        self.assertEqual(merkle_root([]), "sha256:" + hashlib.sha256(b"").hexdigest())
        self.assertEqual(merkle_root([b"only"]), merkle_leaf_hash(b"only"))
        for n in (1, 2, 3, 4, 5, 7, 8, 9):
            leaves = [f"leaf-{i}".encode() for i in range(n)]
            root = merkle_root(leaves)
            for idx in range(n):
                proof = merkle_inclusion_proof(leaves, idx)
                self.assertEqual(proof["root"], root)
                self.assertTrue(verify_merkle_inclusion_proof(leaves[idx], proof), (n, idx))
                self.assertFalse(verify_merkle_inclusion_proof(b"tampered", proof), (n, idx))

    def test_project_records_and_scan_egress(self):
        with tempfile.TemporaryDirectory() as tmp:
            records, _, _ = _make_sample_bundle(Path(tmp))
            proj = project_records(
                records,
                omit_ids=["check-water-q3"],
                redact_fields={"snap-water-q3": ["locator"]},
                forbidden_tokens=["example.org"],
            )
            self.assertTrue(proj["ok"], proj)
            self.assertEqual(proj["projected_count"], 2)
            self.assertEqual(proj["omitted_ids"], ["check-water-q3"])
            self.assertEqual(proj["records"][0]["locator"], {"withheld": "tier_withheld"})

            leaked = scan_egress(proj["records"], ["water reserves"])
            self.assertEqual(len(leaked), 0)
            caught = scan_egress(proj["records"], ["reserves rose 4.2"])
            self.assertEqual(len(caught), 1)

    def test_ots_verify_against_caller_supplied_headers_and_cli(self):
        payload = b"sealed public record bytes\n"
        proof_bytes, display_root = _synthetic_bitcoin_ots(payload, height=870123)
        proof = ots.parse_proof(proof_bytes)

        ok_res = ots.verify_against_headers(
            proof,
            {"bitcoin:870123": {"merkle_root": display_root, "timestamp": "2026-12-20T12:00:00Z"}},
            content=payload,
        )
        self.assertTrue(ok_res.matched)
        self.assertEqual(ok_res.status, "matched_caller_header")

        bad_res = ots.verify_against_headers(
            proof,
            {"bitcoin:870123": {"merkle_root": "00" * 32}},
            content=payload,
        )
        self.assertFalse(bad_res.matched)
        self.assertEqual(bad_res.status, "header_mismatch")
        self.assertEqual([i.code for i in bad_res.issues], ["proof_header_mismatch"])

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            (td / "data.txt").write_bytes(payload)
            (td / "data.ots").write_bytes(proof_bytes)
            (td / "headers.json").write_text(json.dumps({"bitcoin:870123": {"merkle_root": display_root}}), encoding="utf-8")
            code, stdout, _ = _run_cli("--json", "verify", "--ots", str(td / "data.ots"), "--content", str(td / "data.txt"), "--block-headers", str(td / "headers.json"))
            self.assertEqual(code, 0, stdout)
            parsed = json.loads(stdout)
            self.assertEqual(parsed["timestamp_assurance"], "caller_header_verified")
            self.assertTrue(parsed["ots_proof"]["header_verification"]["matched"])


class CliParityTest(unittest.TestCase):
    def test_new_cli_subcommands_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            records, _, cmap = _make_sample_bundle(td)
            jsonl = td / "bundle.jsonl"
            jsonl.write_bytes(b"".join(canonicalize(r) + b"\n" for r in records))
            cmap_path = td / "content-map.json"
            cmap_path.write_text(json.dumps(cmap), encoding="utf-8")

            # 1. schema list & show
            code, out, _ = _run_cli("--json", "schema", "list")
            self.assertEqual(code, 0)
            self.assertEqual(len(json.loads(out)["schemas"]), 10)
            code, out, _ = _run_cli("--json", "schema", "show", "forecast")
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out)["$id"], "urn:comuvia:schema:0.1:forecast")

            # 2. clean-text
            dirty = td / "dirty.txt"
            dirty.write_text("Line one-\nwrapped\u00a0words.\n", encoding="utf-8")
            code, out, _ = _run_cli("--json", "clean-text", str(dirty))
            self.assertEqual(code, 0)
            self.assertIn("cleaned_digest", json.loads(out))

            # 3. bundle report (markdown & json) + bundle export (prov-json & in-toto)
            rep_md = td / "report.md"
            code, out, _ = _run_cli("bundle", "report", str(jsonl), "--content-map", str(cmap_path), "--out", str(rep_md))
            self.assertEqual(code, 0, out)
            self.assertIn("PASS (0 issues)", rep_md.read_text(encoding="utf-8"))

            prov_out = td / "prov.json"
            code, _, _ = _run_cli("bundle", "export", str(jsonl), "--format", "prov-json", "--out", str(prov_out))
            self.assertEqual(code, 0)
            self.assertEqual(len(json.loads(prov_out.read_text(encoding="utf-8"))["entity"]), 3)

            intoto_out = td / "intoto.json"
            code, _, _ = _run_cli("bundle", "export", str(jsonl), "--format", "in-toto", "--out", str(intoto_out))
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(intoto_out.read_text(encoding="utf-8"))["_type"], "https://in-toto.io/Statement/v1")

            # 4. store rebuild (dry-run plan, then --apply)
            store_dir = td / "store"
            RecordStore.create(store_dir)
            with RecordStore(store_dir, writer=True) as st:
                for rec in records:
                    st.append(rec)
            # Build revised v1 set where source bytes changed
            revised_bytes = b"Quarterly municipal water reserves rose 5.1 percent in Q3 2026.\n"
            (td / "source-v2.txt").write_bytes(revised_bytes)
            snap_fresh = new_record(
                "resource_snapshot",
                "snap-water-q3",
                data_origin="synthetic",
                recorded_by="agent:test-harvester",
                recorded_at="2026-10-16T12:00:00Z",
                resource_type="document_page",
                source_version="2026-Q3-rev",
                locator="https://example.org/water/2026-q3.txt",
                captured_at="2026-10-16T12:00:00Z",
                source_published_at={"unknown": "not_recorded"},
                language="en",
                captured_assets=["text"],
                not_captured=[],
                content=snapshot_content(revised_bytes, media_type="text/plain"),
            )
            fresh_jsonl = td / "fresh.jsonl"
            fresh_jsonl.write_bytes(canonicalize(snap_fresh) + b"\n")
            code, out, _ = _run_cli("--json", "store", "rebuild", str(store_dir), str(fresh_jsonl))
            self.assertEqual(code, 0, out)
            plan_json = json.loads(out)
            self.assertFalse(plan_json["applied"])
            self.assertEqual(plan_json["counts"]["revised"], 1)

            code, out, _ = _run_cli("--json", "store", "rebuild", str(store_dir), str(fresh_jsonl), "--apply")
            self.assertEqual(code, 0, out)
            applied_json = json.loads(out)
            self.assertTrue(applied_json["applied"])
            self.assertEqual(applied_json["appended_count"], 1)

            # 5. affected-checks on the revised snapshot in the store
            revised_rec = [r for r in RecordStore(store_dir).records() if r["id"] == "snap-water-q3" and r["revision"] == 2][0]
            changed_path = td / "snap-r2.json"
            changed_path.write_bytes(canonicalize(revised_rec))
            cmap2 = td / "content-map2.json"
            cmap2.write_text(json.dumps({"resource_snapshot/snap-water-q3/r2": "source-v2.txt"}), encoding="utf-8")
            code, out, _ = _run_cli("--json", "affected-checks", str(store_dir), "--changed", str(changed_path), "--content-map", str(cmap2))
            self.assertEqual(code, 0, out)
            ac = json.loads(out)
            self.assertEqual(ac["summary"]["changed"], 1)


if __name__ == "__main__":
    unittest.main()
