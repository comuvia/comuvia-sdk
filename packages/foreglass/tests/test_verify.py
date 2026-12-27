"""The sealed-record verifier on a made-up record set: every check, its named failures, the records and the CLI."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import comuvia

import foreglass
from foreglass import verify as fv
from foreglass.verify import ProofError, parse_proof, verify_sealed_record, write_outputs

import sealed_record_fixture as fixture

RECORDED_AT = "2027-03-03T12:00:00Z"
# Where comuvia and foreglass were imported from (a source tree or an installed environment): each
# subprocess below imports the same code.
IMPORT_ROOTS = list(dict.fromkeys(str(Path(m.__file__).resolve().parents[1]) for m in (comuvia, foreglass)))


def run(folder, **options):
    options.setdefault("data_origin", "synthetic")
    options.setdefault("recorded_at", RECORDED_AT)
    return verify_sealed_record(folder, **options)


def by_code(result, code):
    return [c for c in result.checks if c.code == code]


def verdicts(result, code):
    return [c.verdict for c in by_code(result, code)]


def line_check(result, line):
    """The named_output line that lists the absent files of ledger line ``line``."""
    return next(c for c in by_code(result, "named_output") if c.subject == f"{fixture.LEDGER} line {line}")


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / "published"

    def tearDown(self):
        self.tmp.cleanup()

    def build(self, **options):
        return fixture.build(self.folder, **options)


class GoodSet(Fixture):
    def test_every_byte_check_holds_and_the_record_file_is_not_needed(self):
        built = self.build()
        self.assertFalse((self.folder / fixture.RECORD).exists())
        result = run(self.folder)
        self.assertTrue(result.ok, result.report)
        self.assertEqual(result.verdict, "supported")
        self.assertLessEqual({c.label for c in result.checks}, {"PASS", "STATED", "UNVERIFIED"})
        self.assertEqual(verdicts(result, "record_digest"), ["supported"])
        self.assertIn("the record file is not published", by_code(result, "record_digest")[0].detail)
        self.assertEqual(by_code(result, "record_digest")[0].data["digest"], built["record_hex"])
        # 1. sidecars: five, every one supported; a .ots.sha256 holds the stamped file's digest, not the proof's.
        sidecars = {c.subject: c for c in by_code(result, "sidecar")}
        self.assertEqual(len(sidecars), 5)
        self.assertEqual({c.verdict for c in sidecars.values()}, {"supported"})
        record_sidecar = sidecars[fixture.RECORD + ".sha256"]
        self.assertEqual((record_sidecar.data["target_present"], record_sidecar.data["convention"]), (False, "file"))
        stamped = sidecars[fixture.FROZEN + ".ots.sha256"]
        self.assertEqual(stamped.data["convention"], "stamped_file")
        self.assertEqual(stamped.data["compared_with"], [f"sha256({fixture.FROZEN})", f"the digest {fixture.FROZEN}.ots commits to"])
        self.assertEqual(stamped.data["declared"], built["frozen_full_hex"])
        self.assertNotEqual(stamped.data["declared"], fixture.sha256(built["frozen_proof"]))
        self.assertIn("the .ots.sha256 convention: the SHA-256 of the stamped file", stamped.detail)
        record_stamped = sidecars[fixture.RECORD + ".ots.sha256"]
        self.assertEqual(record_stamped.data["compared_with"],
                         [f"the record digest from the sidecar {fixture.RECORD}.sha256", f"the digest {fixture.RECORD}.ots commits to"])
        # 2. the chain: nine ledger links and one corrections link, all supported, hashed without the newline.
        chain = by_code(result, "chain")
        self.assertEqual(len(chain), 10)
        self.assertEqual({c.verdict for c in chain}, {"supported"})
        self.assertEqual(chain[0].data["expected"], built["record_hex"])
        self.assertEqual({c.data.get("convention") for c in chain[1:9]}, {"the previous line's bytes"})
        self.assertTrue(chain[9].subject.startswith(fixture.CORRECTIONS))
        # 3. the frozen copy.
        (frozen,) = by_code(result, "frozen_copy")
        self.assertEqual((frozen.verdict, frozen.data["closing_line"], frozen.data["frozen_sha256"]), ("supported", 5, built["frozen_hex"]))
        # 4. proofs: both commit to their targets; attestations are listed, never verified.
        digests = {c.subject: c for c in by_code(result, "proof_digest")}
        self.assertEqual({c.verdict for c in digests.values()}, {"supported"})
        self.assertIn("itself is not published", digests[fixture.RECORD + ".ots"].detail)
        self.assertIn(f"sha256 of {fixture.FROZEN}", digests[fixture.FROZEN + ".ots"].detail)
        attestations = {c.subject: c for c in by_code(result, "proof_attestations")}
        self.assertEqual({c.verdict for c in attestations.values()}, {"not_checkable"})
        self.assertEqual({c.label for c in attestations.values()}, {"UNVERIFIED"})
        self.assertEqual(attestations[fixture.RECORD + ".ots"].data["bitcoin_heights"], fixture.RECORD_HEIGHTS)
        self.assertEqual(attestations[fixture.FROZEN + ".ots"].data["bitcoin_heights"], fixture.FROZEN_HEIGHTS)
        roots = [a["merkle_root_display"] for a in attestations[fixture.FROZEN + ".ots"].data["attestations"] if a["kind"] == "bitcoin"]
        self.assertEqual(roots, built["frozen_roots"])
        for check in attestations.values():
            self.assertIn("ots verify", check.detail)
            self.assertIn("blockstream.info/api/block-height/", check.detail)
            self.assertIn("Not verified against Bitcoin", check.detail)
        # 5. named outputs: the two closing entries' files blocks; the unpublished files are listed as unverified.
        named = by_code(result, "named_output")
        matched = [c for c in named if c.verdict == "supported" and "file" in c.data and "locator" in c.data]
        self.assertEqual(sorted(c.data["file"] for c in matched), [fixture.BACKTEST_SUMMARY, fixture.VARIANT_SUMMARY])
        for line, locator in ((5, fixture.BACKTEST_CASES), (7, fixture.VARIANT_FITS)):
            absent = line_check(result, line)
            self.assertEqual((absent.verdict, absent.label, absent.required), ("insufficient_evidence", "UNVERIFIED", False))
            self.assertEqual([a["locator"] for a in absent.data["absent"]], [locator])
        (primary,) = [c for c in named if c.subject.endswith(fv.PRIMARY_CASES_FIELD)]
        self.assertEqual((primary.verdict, primary.data["file"], primary.data["back_test_line"]), ("supported", fixture.BACKTEST_CASES, 5))
        self.assertEqual(len(named), 5)
        # 6. order, with the check after the correction, and the statement the bytes cannot prove.
        (order,) = by_code(result, "order")
        self.assertEqual(order.verdict, "supported")
        self.assertIn("declaration(1), first check(2,3), back-test(4,5), variant(6,7), later(8,9)", order.detail)
        self.assertIn(f"the back-test's is {fixture.IMPLEMENTATION[7:15]}...", order.detail)
        (stated,) = by_code(result, "stated_order")
        self.assertEqual((stated.verdict, stated.label, stated.required), ("not_checkable", "STATED", False))
        self.assertEqual(stated.data["stated_receipt"], fixture.CALENDAR_RECEIPT)
        self.assertEqual(stated.data["stated_source"], "line 6 member /frozen_copy/calendar_submitted_at")  # never line 1's /timestamp
        self.assertEqual(stated.data["variant_opening_line"], 6)
        self.assertIn("stated by the record", stated.detail)
        self.assertIn("is before the variant's opening entry", stated.detail)
        # the overall line is last
        self.assertEqual((result.checks[-1].code, result.checks[-1].verdict), ("overall", "supported"))
        self.assertIn("VERDICT: PASS (supported)", result.report)
        self.assertIn("No network request was made", result.report)

    def test_records_are_valid_comuvia_records_that_verify_against_each_other(self):
        self.build()
        result = run(self.folder)
        records = list(result.records)
        kinds = [r["record_type"] for r in records]
        checks = len(result.checks)
        self.assertEqual((kinds.count("source_assertion"), kinds.count("assessment")), (checks, checks))
        self.assertEqual(kinds.count("resource_snapshot"), len({rel for c in result.checks for rel in c.evidence}))
        self.assertEqual({r["data_origin"] for r in records}, {"synthetic"})
        for record in records:
            self.assertEqual(comuvia.validate(record), [])
            verification = comuvia.verify(record, records=records)
            self.assertEqual({check.result for check in verification.references}, {"match"} if verification.references else set())
            self.assertEqual(verification.timestamp_assurance, "unavailable")
        files = {rel: (self.folder / rel).read_bytes() for rel in result.files}
        snapshots = {r["id"]: r for r in records if r["record_type"] == "resource_snapshot"}
        for snapshot in snapshots.values():
            rel = next(rel for rel in files if fv._identifier("file", rel) == snapshot["id"])
            self.assertEqual(comuvia.verify(snapshot, content=files[rel]).content_identity, "match")
        verbatim = 0
        for assertion in (r for r in records if r["record_type"] == "source_assertion"):
            snapshot = next(s for s in snapshots.values() if comuvia.reference_to(s) == assertion["resource"])
            rel = next(rel for rel in files if fv._identifier("file", rel) == snapshot["id"])
            check = comuvia.check_selector(assertion, files[rel], snapshot=snapshot)
            if assertion["quote"]["verbatim"]:
                verbatim += 1
                self.assertEqual((check.result, check.checked), ("match", ("quote", "text_position")), assertion["id"])
            else:
                self.assertEqual(check.result, "unavailable")
        self.assertGreaterEqual(verbatim, 5 + 10 + 3)  # sidecars, chain links, named digests (two files and primary_cases)
        for assessment in (r for r in records if r["record_type"] == "assessment"):
            self.assertEqual(assessment["rubric"], fv.RUBRIC)
            self.assertIn(assessment["verdict"], fv.VERDICTS)
            self.assertIn("check", assessment["extensions"][fv.EXTENSION])
            self.assertEqual(assessment["checker"], fv.DEFAULT_RECORDED_BY)
            self.assertEqual(assessment["checker_confidence"] == 1, assessment["verdict"] in ("supported", "contradicted"))

    def test_outputs_are_written_beside_the_inputs_deterministically_and_are_not_inputs(self):
        self.build()
        first = run(self.folder)
        records_path, report_path = write_outputs(first)
        self.assertEqual((records_path.parent, report_path.parent), (self.folder, self.folder))
        lines = records_path.read_bytes().split(b"\n")
        self.assertEqual(lines.pop(), b"")
        self.assertEqual(len(lines), len(first.records))
        for line, record in zip(lines, first.records):
            self.assertEqual(line, comuvia.canonicalize(record))
            self.assertEqual(comuvia.parse_json(line), record)
        self.assertEqual(report_path.read_text(encoding="utf-8"), first.report)
        second = run(self.folder)  # the written outputs are excluded from the inputs
        self.assertEqual(second.files, first.files)
        self.assertEqual(second.records, first.records)
        self.assertEqual(second.report, first.report)
        self.assertEqual(write_outputs(second)[0].read_bytes(), b"".join(comuvia.canonicalize(r) + b"\n" for r in first.records))
        out = Path(self.tmp.name) / "elsewhere"
        self.assertEqual(write_outputs(second, out)[0].parent, out)

    def test_record_file_present_is_hashed_and_compared_with_its_sidecars(self):
        built = self.build(publish_record=True)
        result = run(self.folder)
        self.assertTrue(result.ok, result.report)
        (digest,) = by_code(result, "record_digest")
        self.assertEqual(digest.data["sources"], ["the record file's bytes", f"the sidecar {fixture.RECORD}.sha256",
                                                  f"the stamping tool's sidecar {fixture.RECORD}.ots.sha256"])
        self.assertIn("the record file is present", digest.detail)
        sidecars = {c.subject: c for c in by_code(result, "sidecar")}
        self.assertEqual((sidecars[fixture.RECORD + ".sha256"].verdict, sidecars[fixture.RECORD + ".sha256"].data["actual"]),
                         ("supported", built["record_hex"]))
        self.assertEqual(sidecars[fixture.RECORD + ".ots.sha256"].data["compared_with"],
                         [f"sha256({fixture.RECORD})", f"the digest {fixture.RECORD}.ots commits to"])
        proof = next(c for c in by_code(result, "proof_digest") if c.subject == fixture.RECORD + ".ots")
        self.assertIn(f"sha256 of {fixture.RECORD}", proof.detail)

    def test_the_newline_convention_is_accepted_and_named(self):
        self.build(newline_convention=True)
        result = run(self.folder)
        self.assertTrue(result.ok, result.report)
        self.assertEqual({c.data.get("convention") for c in by_code(result, "chain")[1:9]}, {"the previous line's bytes with its newline"})

    def test_a_custom_kind_field(self):
        self.build(kind_field="event")
        self.assertEqual(verdicts(run(self.folder), "frozen_copy"), ["contradicted"])  # no 'kind' member
        self.assertTrue(run(self.folder, kind_field="event").ok)


class DeclaredDigest(Fixture):
    def unlink_record_sidecars(self, *suffixes):
        for suffix in suffixes:
            (self.folder / (fixture.RECORD + suffix)).unlink()

    def test_without_sidecars_or_argument_the_first_link_cannot_be_checked(self):
        self.build()
        self.unlink_record_sidecars(".sha256", ".ots.sha256")
        result = run(self.folder)
        self.assertEqual(result.verdict, "insufficient_evidence")
        self.assertEqual(verdicts(result, "record_digest"), ["insufficient_evidence"])
        # the first link of the ledger and of the corrections log cannot be compared; the other eight hold
        self.assertEqual(verdicts(result, "chain"), ["insufficient_evidence"] + ["supported"] * 8 + ["insufficient_evidence"])
        proof = next(c for c in by_code(result, "proof_digest") if c.subject == fixture.RECORD + ".ots")
        self.assertEqual(proof.verdict, "insufficient_evidence")
        self.assertIn("VERDICT: NOT VERIFIED", result.report)

    def test_the_stamping_sidecar_alone_declares_the_withheld_record(self):
        built = self.build()
        self.unlink_record_sidecars(".sha256")
        result = run(self.folder)
        self.assertTrue(result.ok, result.report)
        self.assertEqual(by_code(result, "record_digest")[0].data["sources"], [f"the stamping tool's sidecar {fixture.RECORD}.ots.sha256"])
        (stamped,) = [c for c in by_code(result, "sidecar") if c.subject == fixture.RECORD + ".ots.sha256"]
        self.assertEqual(stamped.data["compared_with"], [f"the digest {fixture.RECORD}.ots commits to"])
        self.assertIn("this sidecar is the record digest's only source", stamped.detail)
        self.assertEqual(by_code(result, "chain")[0].data["expected"], built["record_hex"])

    def test_the_command_line_digest_stands_in_for_the_unpublished_record(self):
        built = self.build()
        self.unlink_record_sidecars(".sha256", ".ots.sha256")
        result = run(self.folder, record_digest="sha256:" + built["record_hex"].upper())
        self.assertTrue(result.ok, result.report)
        self.assertEqual(by_code(result, "record_digest")[0].data["sources"], ["--record-digest"])
        proof = next(c for c in by_code(result, "proof_digest") if c.subject == fixture.RECORD + ".ots")
        self.assertEqual((proof.verdict, proof.data["basis"]), ("supported", "the declared record digest"))
        self.assertIn("from --record-digest", proof.detail)

    def test_disagreeing_declared_digests_are_contradicted(self):
        self.build()
        result = run(self.folder, record_digest="0" * 64)
        self.assertEqual(result.verdict, "contradicted")
        (digest,) = by_code(result, "record_digest")
        self.assertEqual(digest.verdict, "contradicted")
        self.assertIn("disagree", digest.detail)
        self.assertIn("contradicted", verdicts(result, "sidecar"))  # each record sidecar disagrees with --record-digest

    def test_a_malformed_digest_argument_is_refused(self):
        self.build()
        with self.assertRaises(ValueError):
            run(self.folder, record_digest="not-a-digest")


class StampingSidecars(Fixture):
    def test_a_stamping_sidecar_holding_the_proof_s_digest_fails_and_names_the_convention(self):
        built = self.build()
        proof_digest = fixture.sha256(built["frozen_proof"])
        (self.folder / (fixture.FROZEN + ".ots.sha256")).write_bytes(f"{proof_digest}\r\n".encode("ascii"))
        result = run(self.folder)
        (stamped,) = [c for c in by_code(result, "sidecar") if c.subject == fixture.FROZEN + ".ots.sha256"]
        self.assertEqual(stamped.verdict, "contradicted")
        self.assertIn(f"sha256({fixture.FROZEN}) is {built['frozen_hex']}", stamped.detail)
        self.assertIn(f"the digest {fixture.FROZEN}.ots commits to is {built['frozen_full_hex']}", stamped.detail)
        self.assertIn("not of the proof's bytes", stamped.detail)
        self.assertEqual(result.verdict, "contradicted")

    def test_a_stamping_sidecar_is_compared_with_the_proof_as_well_as_the_file(self):
        self.build()
        other, _ = fixture.make_proof(fixture.sha256(b"other bytes"), nonce=b"\x00", heights=[5], calendars=[])
        (self.folder / (fixture.FROZEN + ".ots")).write_bytes(other)
        result = run(self.folder)
        (stamped,) = [c for c in by_code(result, "sidecar") if c.subject == fixture.FROZEN + ".ots.sha256"]
        self.assertEqual(stamped.verdict, "contradicted")
        self.assertIn(f"the digest {fixture.FROZEN}.ots commits to is {fixture.sha256(b'other bytes')}", stamped.detail)
        self.assertNotIn(f"sha256({fixture.FROZEN}) is", stamped.detail)  # the file itself matches

    def test_the_withheld_record_s_stamping_sidecar_must_match_its_proof(self):
        self.build()
        (self.folder / (fixture.RECORD + ".sha256")).unlink()
        (self.folder / (fixture.RECORD + ".ots.sha256")).write_bytes(("d" * 64 + "\r\n").encode("ascii"))
        result = run(self.folder)
        (stamped,) = [c for c in by_code(result, "sidecar") if c.subject == fixture.RECORD + ".ots.sha256"]
        self.assertEqual(stamped.verdict, "contradicted")
        self.assertIn(f"the digest {fixture.RECORD}.ots commits to is", stamped.detail)
        self.assertEqual(result.verdict, "contradicted")

    def test_every_ots_sha256_is_read_under_the_stamping_convention(self):
        built = self.build()
        fixture.write_sidecar(self.folder, fixture.FROZEN + ".ots", fixture.sha256(built["frozen_proof"]))  # <frozen>.ots.sha256, plain
        (plain,) = [c for c in by_code(run(self.folder), "sidecar") if c.subject == fixture.FROZEN + ".ots.sha256"]
        # the name decides the convention: a .ots.sha256 is the stamping tool's, even one written as sha256sum of the proof
        self.assertEqual((plain.verdict, plain.data["convention"]), ("contradicted", "stamped_file"))


class Chain(Fixture):
    def test_a_deliberate_break_is_named_by_line_and_nothing_else_fails(self):
        self.build(break_at=4)
        result = run(self.folder)
        self.assertEqual(result.verdict, "contradicted")
        failed = [c for c in result.checks if c.verdict == "contradicted" and c.code != "overall"]
        self.assertEqual([(c.code, c.subject) for c in failed], [("chain", f"{fixture.LEDGER} line 4")])
        self.assertIn("the chain breaks here", failed[0].detail)
        self.assertIn("is not sha256 of line 3", failed[0].detail)
        self.assertEqual(failed[0].data["previous_line"], 3)
        self.assertIn("VERDICT: FAIL", result.report)
        self.assertEqual(verdicts(result, "frozen_copy"), ["supported"])  # the frozen copy still copies the (broken) ledger

    def test_a_break_in_the_first_link_names_the_record_digest(self):
        self.build(break_at=1)
        (failed,) = [c for c in by_code(run(self.folder), "chain") if c.verdict == "contradicted"]
        self.assertTrue(failed.subject.endswith("line 1"))
        self.assertIn("is not the record digest", failed.detail)

    def test_a_broken_corrections_log_is_named(self):
        self.build()
        path = self.folder / fixture.CORRECTIONS
        entry = json.loads(path.read_bytes())
        entry["previous_sha256"] = "f" * 64
        path.write_bytes(json.dumps(entry).encode("utf-8") + b"\n")
        failed = [c for c in by_code(run(self.folder), "chain") if c.verdict == "contradicted"]
        self.assertEqual([c.subject for c in failed], [f"{fixture.CORRECTIONS} line 1"])

    def test_a_line_that_is_not_strict_json_is_named(self):
        self.build()
        path = self.folder / fixture.LEDGER
        lines = path.read_bytes().split(b"\n")
        lines[2] = b'{"entry": 3, "entry": 3}'
        path.write_bytes(b"\n".join(lines))
        result = run(self.folder)
        (bad,) = by_code(result, "ledger_entry")
        self.assertEqual((bad.subject, bad.verdict), (f"{fixture.LEDGER} line 3", "contradicted"))
        self.assertIn("duplicate_member", bad.detail)
        self.assertEqual(result.verdict, "contradicted")


class FrozenCopy(Fixture):
    def test_a_copy_that_stops_early_is_contradicted(self):
        self.build(frozen_lines=4)
        (frozen,) = by_code(run(self.folder), "frozen_copy")
        self.assertEqual(frozen.verdict, "contradicted")
        self.assertIn("shorter than the ledger through line 5", frozen.detail)

    def test_a_copy_that_goes_further_is_contradicted(self):
        self.build(frozen_lines=6)
        (frozen,) = by_code(run(self.folder), "frozen_copy")
        self.assertEqual(frozen.verdict, "contradicted")
        self.assertIn("1 further line(s)", frozen.detail)

    def test_a_copy_that_is_not_a_prefix_is_contradicted(self):
        self.build()
        path = self.folder / fixture.FROZEN
        data = bytearray(path.read_bytes())
        data[40] ^= 0x01
        path.write_bytes(bytes(data))
        fixture.write_sidecar(self.folder, fixture.FROZEN, fixture.sha256(bytes(data)))
        result = run(self.folder)
        (frozen,) = by_code(result, "frozen_copy")
        self.assertEqual(frozen.verdict, "contradicted")
        self.assertIn("first difference at byte 40", frozen.detail)
        proof = next(c for c in by_code(result, "proof_digest") if c.subject == fixture.FROZEN + ".ots")
        self.assertEqual(proof.verdict, "contradicted")  # the proof commits to the original copy's digest
        stamped = next(c for c in by_code(result, "sidecar") if c.subject == fixture.FROZEN + ".ots.sha256")
        self.assertEqual(stamped.verdict, "contradicted")  # and so does the stamping tool's sidecar

    def test_a_ledger_without_the_closing_entry(self):
        self.build()
        path = self.folder / fixture.LEDGER
        path.write_bytes(path.read_bytes().replace(b'"back_test_scored"', b'"back_test_closed"'))
        (frozen,) = by_code(run(self.folder), "frozen_copy")
        self.assertEqual(frozen.verdict, "contradicted")
        self.assertIn("no back_test_scored entry", frozen.detail)


class Proofs(Fixture):
    def test_parse_proof_reads_header_operations_and_attestations(self):
        built = self.build()
        proof = parse_proof((self.folder / (fixture.FROZEN + ".ots")).read_bytes())
        self.assertEqual((proof.digest_type, proof.digest), ("sha256", built["frozen_full_hex"]))
        self.assertEqual(proof.operations, 2 + 2 * len(fixture.FROZEN_HEIGHTS))
        kinds = [a.kind for a in proof.attestations]
        self.assertEqual(kinds, ["pending"] + ["bitcoin"] * 3)
        self.assertEqual([a.uri for a in proof.attestations if a.kind == "pending"], fixture.CALENDARS[:1])
        bitcoin = [a for a in proof.attestations if a.kind == "bitcoin"]
        self.assertEqual([a.height for a in bitcoin], fixture.FROZEN_HEIGHTS)
        self.assertEqual([a.result[::-1].hex() for a in bitcoin], built["frozen_roots"])
        self.assertEqual({a.tag for a in bitcoin}, {"0588960d73d71901"})
        self.assertIn("merkle root", bitcoin[0].describe())

    def test_malformed_proofs_are_named(self):
        self.build()
        good = (self.folder / (fixture.RECORD + ".ots")).read_bytes()
        cases = {
            "magic": b"\x00OpenTimestamps\x00\x00Proof\x00" + b"\x00" * 8 + good[31:],
            "truncated": good[:-3],
            "trailing": good + b"\x00",
            "unknown op": good[:31 + 1 + 1 + 32] + b"\xee" + good[31 + 1 + 1 + 32 + 1:],
            "unknown digest type": good[:32] + b"\x7f" + good[33:],
            "version": good[:31] + b"\x02" + good[32:],
        }
        for name, data in cases.items():
            with self.subTest(name):
                with self.assertRaises(ProofError):
                    parse_proof(data)
        (self.folder / (fixture.RECORD + ".ots")).write_bytes(cases["trailing"])
        result = run(self.folder)
        proof = next(c for c in by_code(result, "proof_digest") if c.subject == fixture.RECORD + ".ots")
        self.assertEqual(proof.verdict, "contradicted")
        self.assertIn("trailing bytes", proof.detail)
        self.assertEqual([c.subject for c in by_code(result, "proof_attestations")], [fixture.FROZEN + ".ots"])
        stamped = next(c for c in by_code(result, "sidecar") if c.subject == fixture.RECORD + ".ots.sha256")
        self.assertIn("is not a well-formed proof", stamped.detail)

    def test_a_proof_of_other_bytes_is_contradicted(self):
        self.build()
        other, _ = fixture.make_proof(fixture.sha256(b"other bytes"), nonce=b"\x00", heights=[5], calendars=[])
        (self.folder / (fixture.FROZEN + ".ots")).write_bytes(other)
        result = run(self.folder)
        proof = next(c for c in by_code(result, "proof_digest") if c.subject == fixture.FROZEN + ".ots")
        self.assertEqual(proof.verdict, "contradicted")
        self.assertIn(f"but sha256 of {fixture.FROZEN} is", proof.detail)
        self.assertEqual(result.verdict, "contradicted")

    def test_a_proof_without_a_target_or_a_digest_is_reported_not_failed(self):
        self.build()
        orphan, _ = fixture.make_proof(fixture.sha256(b"orphan"), nonce=b"\x00", heights=[7], calendars=[])
        (self.folder / "orphan.bin.ots").write_bytes(orphan)
        result = run(self.folder)
        proof = next(c for c in by_code(result, "proof_digest") if c.subject == "orphan.bin.ots")
        self.assertEqual(proof.verdict, "insufficient_evidence")
        self.assertEqual(result.verdict, "insufficient_evidence")


class NamedOutputsAndSidecars(Fixture):
    def test_only_the_closing_entries_files_blocks_name_outputs(self):
        self.build(after=({"kind": "agreement_started", "timestamp": "2027-03-03T09:00:00Z"},
                          {"kind": "agreement", "timestamp": "2027-03-03T09:00:05Z",
                           "files": {"agreement.json": fixture.sha256(b"fictional agreement summary")}}))
        # a file that the ran_on block names by digest, saved beside the record with other bytes, is never an output
        (self.folder / fixture.LIBRARY).write_bytes(b"other library bytes")
        result = run(self.folder)
        self.assertTrue(result.ok, result.report)
        named = by_code(result, "named_output")
        locators = sorted(c.data["locator"] for c in named if "locator" in c.data)
        locators += [a["locator"] for c in named for a in c.data.get("absent", [])]
        self.assertEqual(sorted(locators), sorted([fixture.BACKTEST_SUMMARY, fixture.BACKTEST_CASES,
                                                   fixture.VARIANT_SUMMARY, fixture.VARIANT_FITS, "agreement.json"]))
        absent = next(c for c in named if c.subject == f"{fixture.LEDGER} line 11")
        self.assertEqual((absent.label, absent.verdict, absent.required), ("UNVERIFIED", "insufficient_evidence", False))
        self.assertEqual([a["locator"] for a in absent.data["absent"]], ["agreement.json"])
        (self.folder / "agreement.json").write_bytes(b"fictional agreement summary")
        present = run(self.folder)
        self.assertTrue(present.ok, present.report)
        matched = next(c for c in by_code(present, "named_output") if c.data.get("locator") == "agreement.json")
        self.assertEqual(matched.verdict, "supported")
        text = " ".join(c.subject + " " + c.detail for c in named)
        for member in (fixture.LIBRARY, fixture.FROZEN, "tide_gauge", "implementation_id", "specification_sha256"):
            self.assertNotIn(member, text)

    def test_a_changed_output_file_is_contradicted(self):
        self.build()
        path = self.folder / fixture.VARIANT_SUMMARY
        path.write_bytes(path.read_bytes().replace(b"0.02", b"0.03"))
        result = run(self.folder)
        failed = [c for c in by_code(result, "named_output") if c.verdict == "contradicted"]
        self.assertEqual([c.data["file"] for c in failed], [fixture.VARIANT_SUMMARY])
        self.assertTrue(failed[0].subject.endswith(f"line 7 names {fixture.VARIANT_SUMMARY}"))

    def test_an_output_matched_by_file_name_is_said_so_only_when_the_name_is_unambiguous(self):
        self.build()
        (self.folder / "cases.csv").write_bytes(b"fictional cases table, not published")  # the bytes line 5 names, saved flat
        result = run(self.folder)
        cases = next(c for c in by_code(result, "named_output") if c.data.get("locator") == fixture.BACKTEST_CASES)
        self.assertEqual((cases.verdict, cases.data["file"]), ("supported", "cases.csv"))
        self.assertIn("matched by file name", cases.detail)
        self.assertFalse([c for c in by_code(result, "named_output") if c.subject == f"{fixture.LEDGER} line 5"])  # nothing absent
        # two entries name a 'summary.json'; a flat copy of one is never taken for the other
        (self.folder / fixture.VARIANT_SUMMARY).rename(self.folder / "summary.json")
        absent = line_check(run(self.folder), 7)
        self.assertEqual([a["locator"] for a in absent.data["absent"]], [fixture.VARIANT_SUMMARY, fixture.VARIANT_FITS])
        self.assertIn("not taken for it", absent.detail)

    def test_a_primary_cases_digest_that_names_no_back_test_file_is_contradicted(self):
        self.build(primary_cases=fixture.sha256(b"some other cases table"))
        result = run(self.folder)
        (primary,) = [c for c in by_code(result, "named_output") if c.subject.endswith(fv.PRIMARY_CASES_FIELD)]
        self.assertEqual(primary.verdict, "contradicted")
        self.assertIn("is none of the files the back-test's closing entry (line 5) names", primary.detail)
        self.assertEqual(result.verdict, "contradicted")

    def test_a_wrong_sidecar_and_a_sidecar_for_another_file(self):
        self.build()
        fixture.write_sidecar(self.folder, fixture.LEDGER, "a" * 64)
        result = run(self.folder)
        ledger_sidecar = next(c for c in by_code(result, "sidecar") if c.subject == fixture.LEDGER + ".sha256")
        self.assertEqual(ledger_sidecar.verdict, "contradicted")
        self.assertIn("declares " + "a" * 64 + f", but sha256({fixture.LEDGER}) is", ledger_sidecar.detail)
        (self.folder / (fixture.LEDGER + ".sha256")).write_bytes(("b" * 64 + "  other.jsonl\n").encode())
        other = next(c for c in by_code(run(self.folder), "sidecar") if c.subject == fixture.LEDGER + ".sha256")
        self.assertEqual(other.verdict, "contradicted")
        self.assertIn("names 'other.jsonl'", other.detail)

    def test_a_sidecar_without_its_target_is_reported_not_failed(self):
        self.build()
        (self.folder / fixture.BACKTEST_SUMMARY).unlink()
        fixture.write_sidecar(self.folder, fixture.BACKTEST_SUMMARY, "c" * 64)
        result = run(self.folder)
        check = next(c for c in by_code(result, "sidecar") if c.subject == fixture.BACKTEST_SUMMARY + ".sha256")
        self.assertEqual((check.verdict, check.required), ("insufficient_evidence", False))
        absent = line_check(result, 5)
        self.assertEqual([a["locator"] for a in absent.data["absent"]], [fixture.BACKTEST_SUMMARY, fixture.BACKTEST_CASES])
        self.assertIn("not taken for it", absent.detail)  # the other summary.json is never taken for it
        self.assertTrue(result.ok, result.report)


class Order(Fixture):
    def order(self, **options):
        self.build(**options)
        (order,) = by_code(run(self.folder), "order")
        return order

    def test_a_variant_entry_dated_before_the_back_test_is_contradicted(self):
        self.build(disorder=True)
        result = run(self.folder)
        (order,) = by_code(result, "order")
        self.assertEqual(order.verdict, "contradicted")
        self.assertIn("line 6's timestamp is earlier than line 5's", order.detail)
        (stated,) = by_code(result, "stated_order")
        self.assertIn("is NOT before", stated.detail)

    def test_a_kind_outside_the_vocabulary_is_reported(self):
        self.build(unknown_kind=True)
        result = run(self.folder)
        (order,) = by_code(result, "order")
        self.assertEqual(order.verdict, "insufficient_evidence")
        self.assertIn("'mystery_step'", order.detail)
        self.assertEqual(result.verdict, "insufficient_evidence")

    def test_a_stage_out_of_order_is_contradicted(self):
        self.build()
        path = self.folder / fixture.LEDGER
        lines = path.read_bytes().split(b"\n")
        lines[1] = lines[1].replace(b'"check_started"', b'"variant_opened"')  # a variant kind at line 2
        path.write_bytes(b"\n".join(lines))
        (order,) = by_code(run(self.folder), "order")
        self.assertEqual(order.verdict, "contradicted")
        self.assertIn("line 2 ('variant_opened'): an entry of the first variant before back_test_scored", order.detail)
        self.assertIn("line 4 ('back_test_started'): an entry of the back-test after the variant entries", order.detail)
        self.assertEqual(fv._stage("variant_check_started"), "check")  # the first family whose marker a kind contains

    def test_a_check_recurs_only_at_another_implementation(self):
        order = self.order(later_check_at=fixture.IMPLEMENTATION)
        self.assertEqual(order.verdict, "contradicted")
        self.assertIn("line 8: a later check at the back-test's implementation_id", order.detail)
        self.assertIn("2 logged checks at implementation_id", order.detail)
        self.assertIn("(lines [3, 9])", order.detail)

    def test_one_logged_check_per_implementation(self):
        again = ({"kind": "check_started", "timestamp": "2027-03-03T08:00:00Z", "implementation_id": fixture.CORRECTED_IMPLEMENTATION},
                 {"kind": "check", "timestamp": "2027-03-03T08:01:00Z", "implementation_id": fixture.CORRECTED_IMPLEMENTATION})
        order = self.order(after=again)
        self.assertEqual(order.verdict, "contradicted")
        self.assertIn("2 logged checks at implementation_id", order.detail)
        self.assertIn("(lines [9, 11])", order.detail)
        third = tuple(dict(e, implementation_id="sha256:" + fixture.sha256(b"a third implementation")) for e in again)
        self.assertEqual(self.order(after=third).verdict, "supported")  # a check at a third implementation is permitted

    def test_a_later_check_without_an_implementation_id_is_not_confirmed(self):
        order = self.order(later_check_at=None)
        self.assertEqual(order.verdict, "insufficient_evidence")
        self.assertIn("cannot be compared with the back-test's", order.detail)

    def test_a_check_between_the_back_test_and_the_variant_is_contradicted(self):
        inside = ({"kind": "check_started", "timestamp": "2027-03-01T17:00:00Z", "implementation_id": fixture.CORRECTED_IMPLEMENTATION},
                  {"kind": "check", "timestamp": "2027-03-01T17:01:00Z", "implementation_id": fixture.CORRECTED_IMPLEMENTATION})
        order = self.order(before_variant=inside)
        self.assertEqual(order.verdict, "contradicted")
        self.assertIn("line 6 ('check_started'): a check after the back-test opened and before the variant closed", order.detail)

    def test_a_second_back_test_or_variant_is_contradicted(self):
        back_test = ({"kind": "back_test_started", "timestamp": "2027-03-03T08:00:00Z"},
                     {"kind": "back_test_scored", "timestamp": "2027-03-03T08:05:00Z"})
        order = self.order(after=back_test)
        self.assertEqual(order.verdict, "contradicted")
        self.assertIn("the back-test is logged 2 times (lines [4, 5, 10, 11])", order.detail)
        self.assertIn("line 10 ('back_test_started'): an entry of the back-test after the later entries", order.detail)
        variant = ({"kind": "variant_started", "timestamp": "2027-03-03T08:00:00Z"},
                   {"kind": "variant_scored", "timestamp": "2027-03-03T08:05:00Z"})
        order = self.order(after=variant)
        self.assertEqual(order.verdict, "contradicted")
        self.assertIn("the first variant is logged 2 times (lines [6, 7, 10, 11])", order.detail)

    def test_a_single_post_variant_agreement_run_and_its_refusals(self):
        agreement = ({"kind": "agreement_started", "timestamp": "2027-03-03T09:00:00Z"},
                     {"kind": "agreement", "timestamp": "2027-03-03T09:00:05Z"})
        ok = self.order(after=agreement)
        self.assertEqual(ok.verdict, "supported", ok.detail)
        self.assertIn("later(8,9,10,11)", ok.detail)
        in_progress = self.order(after=({"kind": "agreement_started", "timestamp": "2027-03-03T09:00:00Z"},))
        self.assertEqual(in_progress.verdict, "supported", in_progress.detail)
        before = self.order(before_variant=agreement)
        self.assertEqual(before.verdict, "contradicted")
        self.assertIn("a later entry before the variant closed", before.detail)
        interleaved = self.order(after=(
            {"kind": "agreement_started", "timestamp": "2027-03-03T09:00:00Z"},
            {"kind": "issue_started", "timestamp": "2027-03-03T09:01:00Z"},
            {"kind": "issue", "timestamp": "2027-03-03T09:02:00Z"},
            {"kind": "agreement", "timestamp": "2027-03-03T09:03:00Z"},
        ))
        self.assertEqual(interleaved.verdict, "contradicted")
        self.assertIn("line 11 ('issue_started'): a later entry while the agreement run is open", interleaved.detail)
        twice = self.order(after=agreement + (
            {"kind": "agreement_started", "timestamp": "2027-03-03T09:05:00Z"},
            {"kind": "agreement", "timestamp": "2027-03-03T09:05:05Z"},
        ))
        self.assertEqual(twice.verdict, "contradicted")
        self.assertIn("the agreement run is logged 2 times (lines [10, 11, 12, 13])", twice.detail)
        unopened = self.order(after=({"kind": "agreement", "timestamp": "2027-03-03T09:00:05Z"},))
        self.assertEqual(unopened.verdict, "contradicted")
        self.assertIn("the agreement run closes without an opening entry", unopened.detail)
        unclosed = self.order(after=(
            {"kind": "agreement_started", "timestamp": "2027-03-03T09:00:00Z"},
            {"kind": "issue_started", "timestamp": "2027-03-03T09:10:00Z"},
        ))
        self.assertEqual(unclosed.verdict, "contradicted")
        self.assertIn("a later entry while the agreement run is open", unclosed.detail)
        self.assertIn("the agreement run opened at line 10 but never closed", unclosed.detail)
        substring = self.order(after=({"kind": "disagreement_noted", "timestamp": "2027-03-03T09:00:00Z"},))
        self.assertEqual(substring.verdict, "insufficient_evidence", substring.detail)
        self.assertIn("'disagreement_noted'", substring.detail)

    def test_the_stated_receipt_time_can_be_given_on_the_command_line(self):
        self.build()
        (stated,) = by_code(run(self.folder, stated_stamp_time="2027-03-01T19:30:00Z"), "stated_order")
        self.assertEqual(stated.data["stated_source"], "--stated-stamp-time")
        self.assertIn("is NOT before the variant's opening entry", stated.detail)

    def test_an_entry_s_own_timestamp_is_never_the_calendars_receipt(self):
        self.build(receipt=False)
        (stated,) = by_code(run(self.folder), "stated_order")
        self.assertEqual((stated.data["stated_receipt"], stated.data["stated_source"]), (None, None))
        self.assertIn("No receipt time is stated", stated.detail)


class CommandLine(Fixture):
    def cli(self, *args):
        hook = (f"import sys\nsys.path[:0] = {IMPORT_ROOTS!r}\n"
                "def audit(event, a):\n"
                "    if event.startswith(('socket.', 'urllib.', 'http.')): raise RuntimeError('network: ' + event)\n"
                "sys.addaudithook(audit)\n"
                "from foreglass.verify import main\n"
                "sys.exit(main(sys.argv[1:]))\n")
        return subprocess.run([sys.executable, "-I", "-c", hook, *args], capture_output=True, text=True, timeout=120)

    def test_exit_codes_and_the_report(self):
        self.build()
        passed = self.cli(str(self.folder), "--synthetic", "--recorded-at", RECORDED_AT)
        self.assertEqual(passed.returncode, 0, passed.stderr)
        self.assertIn("VERDICT: PASS (supported)", passed.stdout)
        self.assertIn("written: ", passed.stdout)
        self.assertTrue((self.folder / fv.RECORDS_NAME).is_file() and (self.folder / fv.REPORT_NAME).is_file())
        records = [comuvia.parse_json(line) for line in (self.folder / fv.RECORDS_NAME).read_bytes().splitlines()]
        self.assertEqual({r["data_origin"] for r in records}, {"synthetic"})
        quiet = self.cli(str(self.folder), "--synthetic", "--quiet")
        self.assertEqual((quiet.returncode, quiet.stdout.startswith("VERDICT: PASS")), (0, True))
        fixture.build(self.folder, break_at=5)
        failed = self.cli(str(self.folder), "--synthetic")
        self.assertEqual(failed.returncode, 1)
        self.assertIn("VERDICT: FAIL", failed.stdout)
        self.assertRegex(failed.stdout, rf"(?m)^FAIL\s+chain\s+{fixture.LEDGER} line 5: ")
        usage = self.cli(str(self.folder / "missing"))
        self.assertEqual((usage.returncode, usage.stdout), (2, ""))
        self.assertIn("is not a directory", usage.stderr)
        empty = Path(self.tmp.name) / "empty"
        empty.mkdir()
        nothing = self.cli(str(empty))
        self.assertEqual(nothing.returncode, 2)
        self.assertIn("nothing to verify", nothing.stderr)

    def test_the_module_entry_point_runs_without_a_warning(self):
        self.build()
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(IMPORT_ROOTS))
        result = subprocess.run([sys.executable, "-s", "-W", "error::RuntimeWarning", "-m", "foreglass.verify", str(self.folder),
                                 "--synthetic", "--quiet"], capture_output=True, text=True, timeout=120, env=env, cwd=self.tmp.name)
        self.assertEqual((result.returncode, result.stdout.strip()[:13]), (0, "VERDICT: PASS"), result.stderr)
        self.assertEqual(result.stderr, "")


class PublicSurface(unittest.TestCase):
    def test_the_verifier_is_a_submodule_imported_on_demand(self):
        self.assertFalse(hasattr(foreglass, "verify_sealed_record"))
        self.assertNotIn("verify", foreglass.__all__)
        probe = f"import sys\nsys.path[:0] = {IMPORT_ROOTS!r}\nimport foreglass\nprint('foreglass.verify' in sys.modules)\n"
        result = subprocess.run([sys.executable, "-I", "-c", probe], capture_output=True, text=True, timeout=60)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "False"), result.stderr)

    def test_capabilities(self):
        caps = foreglass.capabilities()
        self.assertIn("sealed_record_verification", caps["implemented"])
        self.assertIn(".ots.sha256 holds the stamped file's digest", caps["implemented"]["sealed_record_verification"])
        self.assertIn("proof_parsing", caps["implemented"])
        self.assertIn("held_commitment_v2_verification", caps["implemented"])
        self.assertIn("bitcoin_verification", caps["unsupported"])
        self.assertIn("never", caps["unsupported"]["bitcoin_verification"])
        self.assertIn("verification makes none", caps["network"])

    def test_attestation_tags_are_the_published_ones(self):
        self.assertEqual(fv.ATTESTATION_TAGS[bytes.fromhex("0588960d73d71901")], "bitcoin")
        self.assertEqual(fv.ATTESTATION_TAGS[bytes.fromhex("83dfe30d2ef90c8e")], "pending")
        self.assertEqual(fv.OTS_MAGIC, fixture.MAGIC)

    def test_py_typed_marker_exists(self):
        marker = Path(foreglass.__file__).resolve().parent / "py.typed"
        self.assertTrue(marker.is_file())


class OtsSharedVectors(unittest.TestCase):
    """Shared OpenTimestamps detached-proof vectors (synced with comuvia.ots via sync_vectors.py)."""

    def test_shared_ots_vectors(self):
        vectors_path = Path(__file__).resolve().parent / "vectors" / "ots.json"
        doc = comuvia.parse_json(vectors_path.read_bytes())
        self.assertGreaterEqual(len(doc["valid"]), 3)
        self.assertGreaterEqual(len(doc["refusals"]), 10)
        for case in doc["valid"]:
            with self.subTest(case["id"]):
                proof = parse_proof(bytes.fromhex(case["proof_hex"]))
                expect = case["expect"]
                self.assertEqual(proof.digest_type, expect["digest_type"])
                self.assertEqual(proof.digest, expect["digest"])
                self.assertEqual(proof.operations, expect["operations"])
                self.assertEqual(len(proof.attestations), len(expect["attestations"]))
                for got, exp in zip(proof.attestations, expect["attestations"]):
                    merkle = (
                        got.result[::-1].hex()
                        if got.kind in ("bitcoin", "litecoin", "ethereum") and got.result and len(got.result) == 32
                        else None
                    )
                    self.assertEqual(got.kind, exp["kind"])
                    self.assertEqual(got.height, exp["height"])
                    self.assertEqual(got.uri, exp["uri"])
                    self.assertEqual(merkle, exp["merkle_root_display"])
                    self.assertTrue(got.describe())
        for case in doc["refusals"]:
            with self.subTest(case["id"]):
                with self.assertRaises(ProofError) as caught:
                    parse_proof(bytes.fromhex(case["proof_hex"]))
                self.assertIn(case["expect_error"], str(caught.exception))


class HeldCommitmentV2Tests(unittest.TestCase):
    """Offline recipe-v2 salted commitment verification (comuvia.held-lane-commitment/v2)."""

    WORKED_SALT = "".join(f"{b:02x}" for b in range(32))
    WORKED_CORE = (
        '{"criteria": "Quantity: an example. Score: WIS", "due": "2099-12-31", '
        '"id": "pred-2099-01-01-example", "kind": "distribution", "metric": "example_metric", '
        '"predicted": {"percentiles": {"10": 1.0, "50": 2.0, "90": 3.0}, "unit": "percent"}, '
        '"run_id": "example-run", "runtime_id": "example-runtime"}'
    )
    WORKED_V1_SHA256 = "03e54d790d7847bd280a5bae5303aa5fb50f74b64727e044d93f7dafceadd498"
    WORKED_V2_SHA256 = "8b101f1756f63f7dce642772b4bd09f9f8762e16cd2edc4ba1cac8ad405589bc"

    def _worked_lane(self) -> dict:
        return {
            "id": "pred-2099-01-01-example",
            "kind": "interval",  # distribution projected to interval on public ledger
            "metric": "example_metric",
            "due": "2099-12-31",
            "criteria": "Quantity: an example. Score: WIS",
            "core_sha256": self.WORKED_V1_SHA256,
            "held_commitment": {"recipe": fv.HELD_COMMITMENT_V2_RECIPE, "sha256": self.WORKED_V2_SHA256},
            "seal_reveal": {
                "recipe": fv.HELD_COMMITMENT_V2_RECIPE,
                "salt": self.WORKED_SALT,
                "core": self.WORKED_CORE,
            },
        }

    def test_worked_reference_vector_matches_exact_v1_and_v2_digests(self):
        import hashlib

        self.assertEqual(len(self.WORKED_CORE.encode("utf-8")), 296)
        self.assertEqual(hashlib.sha256(self.WORKED_CORE.encode("utf-8")).hexdigest(), self.WORKED_V1_SHA256)
        self.assertEqual(
            fv.compute_held_commitment_v2(self.WORKED_SALT, self.WORKED_CORE),
            self.WORKED_V2_SHA256,
        )
        chk = fv.verify_held_commitment_v2(self._worked_lane())
        self.assertEqual((chk.verdict, chk.label, chk.required), ("supported", "PASS", True))
        self.assertEqual(chk.data["sha256"], self.WORKED_V2_SHA256)
        self.assertEqual(chk.data["core_sha256"], self.WORKED_V1_SHA256)

    def test_compute_input_validation(self):
        for bad_salt in ("", "00" * 31, "00" * 33, "AB" * 32, "zz" * 32, None):
            with self.assertRaises(ValueError):
                fv.compute_held_commitment_v2(bad_salt, self.WORKED_CORE)  # type: ignore[arg-type]
        for bad_core in ("", None):
            with self.assertRaises(ValueError):
                fv.compute_held_commitment_v2(self.WORKED_SALT, bad_core)  # type: ignore[arg-type]

    def test_unrevealed_and_v1_lanes_skip_cleanly_while_malformed_unrevealed_fails(self):
        v1_only = {"id": "lane-v1", "core_sha256": self.WORKED_V1_SHA256}
        chk_v1 = fv.verify_held_commitment_v2(v1_only)
        self.assertEqual((chk_v1.verdict, chk_v1.label, chk_v1.required), ("insufficient_evidence", "SKIP", False))

        unrevealed = {
            "id": "pred-2099-01-01-example",
            "held_commitment": {"recipe": fv.HELD_COMMITMENT_V2_RECIPE, "sha256": self.WORKED_V2_SHA256},
        }
        chk_held = fv.verify_held_commitment_v2(unrevealed)
        self.assertEqual((chk_held.verdict, chk_held.label, chk_held.required), ("insufficient_evidence", "SKIP", False))

        malformed_held = {
            "id": "pred-2099-01-01-example",
            "held_commitment": {"recipe": fv.HELD_COMMITMENT_V2_RECIPE, "sha256": "BAD"},
        }
        self.assertEqual(fv.verify_held_commitment_v2(malformed_held).verdict, "contradicted")

    def test_tamper_noncanonical_json_and_field_disagreements_are_refused(self):
        base = self._worked_lane()

        # Tampered v2 commitment digest
        t_sha = {**base, "held_commitment": {"recipe": fv.HELD_COMMITMENT_V2_RECIPE, "sha256": "0" * 64}}
        self.assertEqual(fv.verify_held_commitment_v2(t_sha).verdict, "contradicted")

        # Tampered salt
        t_salt = {**base, "seal_reveal": {**base["seal_reveal"], "salt": "ff" * 32}}
        self.assertEqual(fv.verify_held_commitment_v2(t_salt).verdict, "contradicted")

        # Wrong recipe on either block
        t_rec1 = {**base, "held_commitment": {"recipe": "other/v1", "sha256": self.WORKED_V2_SHA256}}
        t_rec2 = {**base, "seal_reveal": {**base["seal_reveal"], "recipe": "other/v1"}}
        self.assertEqual(fv.verify_held_commitment_v2(t_rec1).verdict, "contradicted")
        self.assertEqual(fv.verify_held_commitment_v2(t_rec2).verdict, "contradicted")

        # Non-canonical (unsorted keys) or duplicate-key JSON in seal_reveal.core
        unsorted = '{"id": "pred-2099-01-01-example", "criteria": "x", "due": "2099-12-31", "kind": "binary", "metric": "m", "predicted": 0.5, "run_id": "r", "runtime_id": "rt"}'
        unsorted_digest = fv.compute_held_commitment_v2(self.WORKED_SALT, unsorted)
        t_unsorted = {
            "id": "pred-2099-01-01-example",
            "held_commitment": {"recipe": fv.HELD_COMMITMENT_V2_RECIPE, "sha256": unsorted_digest},
            "seal_reveal": {"recipe": fv.HELD_COMMITMENT_V2_RECIPE, "salt": self.WORKED_SALT, "core": unsorted},
        }
        self.assertEqual(fv.verify_held_commitment_v2(t_unsorted).verdict, "contradicted")

        dup_keys = '{"criteria": "a", "criteria": "b", "due": "2099-12-31", "id": "x", "kind": "binary", "metric": "m", "predicted": 0.5, "run_id": "r", "runtime_id": "rt"}'
        dup_digest = fv.compute_held_commitment_v2(self.WORKED_SALT, dup_keys)
        t_dup = {
            "id": "x",
            "held_commitment": {"recipe": fv.HELD_COMMITMENT_V2_RECIPE, "sha256": dup_digest},
            "seal_reveal": {"recipe": fv.HELD_COMMITMENT_V2_RECIPE, "salt": self.WORKED_SALT, "core": dup_keys},
        }
        self.assertEqual(fv.verify_held_commitment_v2(t_dup).verdict, "contradicted")

        # Mismatched core_sha256 or public row fields
        self.assertEqual(fv.verify_held_commitment_v2({**base, "core_sha256": "f" * 64}).verdict, "contradicted")
        self.assertEqual(fv.verify_held_commitment_v2({**base, "metric": "wrong_metric"}).verdict, "contradicted")
        self.assertEqual(fv.verify_held_commitment_v2({**base, "due": "2099-01-01"}).verdict, "contradicted")
        self.assertEqual(fv.verify_held_commitment_v2({**base, "kind": "binary"}).verdict, "contradicted")
        self.assertEqual(fv.verify_held_commitment_v2({**base, "criteria": "Altered criteria"}).verdict, "contradicted")
        self.assertEqual(fv.verify_held_commitment_v2({**base, "id": "other-id"}).verdict, "contradicted")

    def test_220_char_truncated_criteria_and_archived_held_row_checks(self):
        import hashlib

        long_criteria = "C" * 260
        core_obj = {
            "criteria": long_criteria,
            "due": "2027-06-30",
            "id": "lane-long-criteria",
            "kind": "binary",
            "metric": "m_bin",
            "model": "model-a",
            "predicted": 0.25,
            "run_id": "run-1",
            "runtime_id": "rt-1",
        }
        core_str = json.dumps(core_obj, sort_keys=True)
        v2_sha = fv.compute_held_commitment_v2(self.WORKED_SALT, core_str)
        v1_sha = hashlib.sha256(core_str.encode("ascii")).hexdigest()
        lane = {
            "id": "lane-long-criteria",
            "kind": "binary",
            "metric": "m_bin",
            "model": "model-a",
            "due": "2027-06-30",
            "criteria": long_criteria[:220],
            "core_sha256": v1_sha,
            "held_commitment": {"recipe": fv.HELD_COMMITMENT_V2_RECIPE, "sha256": v2_sha},
            "seal_reveal": {"recipe": fv.HELD_COMMITMENT_V2_RECIPE, "salt": self.WORKED_SALT, "core": core_str},
        }
        held_row = {
            "id": "lane-long-criteria",
            "held_commitment": {"recipe": fv.HELD_COMMITMENT_V2_RECIPE, "sha256": v2_sha},
            "sealed_at": "2026-12-20",
        }
        self.assertEqual(fv.verify_held_commitment_v2(lane, held_row=held_row).verdict, "supported")

        # Archived held_row leaking unsalted core_sha256 (with or without held_commitment) or omitting held_commitment is refused
        leaked_held = {**held_row, "core_sha256": v1_sha}
        self.assertEqual(fv.verify_held_commitment_v2(lane, held_row=leaked_held).verdict, "contradicted")
        v1_only_held = {"id": "lane-long-criteria", "core_sha256": v1_sha, "sealed_at": "2026-12-20"}
        self.assertEqual(fv.verify_held_commitment_v2(lane, held_row=v1_only_held).verdict, "contradicted")
        empty_held = {"id": "lane-long-criteria", "sealed_at": "2026-12-20"}
        self.assertEqual(fv.verify_held_commitment_v2(lane, held_row=empty_held).verdict, "contradicted")

        # Archived held_row with differing commitment is refused
        mismatch_held = {**held_row, "held_commitment": {"recipe": fv.HELD_COMMITMENT_V2_RECIPE, "sha256": "1" * 64}}
        self.assertEqual(fv.verify_held_commitment_v2(lane, held_row=mismatch_held).verdict, "contradicted")

    def test_projected_model_labels_and_withheld_criteria_restatements(self):
        import hashlib

        cases = [
            ("llm", "llm-panel:foundry:model-x", "foundry:model-x", "model-x", "other-model"),
            ("ensemble", "ensemble:inverse_variance", "inverse_variance", "ens\u00b7inv-var", "ens\u00b7median"),
            ("engine", "baseline:persist-v1", "Matched naive baseline B-persist", "ForeGlass", "model-x"),
        ]
        for idx, (arm, rt, core_model, pub_model, wrong_model) in enumerate(cases):
            core_obj = {
                "criteria": "Private threshold rule",
                "due": "2027-09-30",
                "id": f"lane-proj-{idx}",
                "kind": "binary",
                "metric": "m_proj",
                "model": core_model,
                "predicted": 0.4,
                "run_id": "run-proj",
                "runtime_id": rt,
            }
            core_str = json.dumps(core_obj, sort_keys=True)
            v2_sha = fv.compute_held_commitment_v2(self.WORKED_SALT, core_str)
            v1_sha = hashlib.sha256(core_str.encode("ascii")).hexdigest()
            lane = {
                "id": f"lane-proj-{idx}",
                "arm": arm,
                "kind": "binary",
                "metric": "m_proj",
                "model": pub_model,
                "due": "2027-09-30",
                "criteria": "[sealed rule withheld - editorial restatement] Public grading summary",
                "withheld_fields": ["criteria"],
                "core_sha256": v1_sha,
                "held_commitment": {"recipe": fv.HELD_COMMITMENT_V2_RECIPE, "sha256": v2_sha},
                "seal_reveal": {"recipe": fv.HELD_COMMITMENT_V2_RECIPE, "salt": self.WORKED_SALT, "core": core_str},
            }
            self.assertEqual(fv.verify_held_commitment_v2(lane).verdict, "supported", arm)
            self.assertEqual(fv.verify_held_commitment_v2({**lane, "model": wrong_model}).verdict, "contradicted", arm)
            self.assertEqual(
                fv.verify_held_commitment_v2({**lane, "criteria": "Unmarked replacement criteria"}).verdict,
                "contradicted",
                arm,
            )


if __name__ == "__main__":
    unittest.main()
