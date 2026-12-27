"""The verifier on a frozen copy of a real published sealed record set, when one is supplied.

The copy is not part of the source tree or of any distribution. Set FOREGLASS_SEALED_RECORD_COPY to a
folder holding the seven files named below, byte for byte; their SHA-256 digests are recorded here and
checked first. Without the variable every test here skips. The sealed record file itself is withheld
by its publisher: its digest comes from the stamping tool's sidecar, ``<record>.ots.sha256``.
"""

import hashlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from foreglass.verify import verify_sealed_record

ENVIRONMENT = "FOREGLASS_SEALED_RECORD_COPY"
RECORD = "felt-downturn-forecast-v1.0-stage-2.json"
LEDGER = RECORD + ".ledger.jsonl"
FROZEN = RECORD + ".ledger.scored.jsonl"
CORRECTIONS = RECORD + ".corrections.jsonl"
# The seven files of the real copy (ledger updated 2026-11-15 with lines 10–11, the v1.1 agreement run).
LEDGER_9_LINE_SHA256 = "6ec91190552d2ffad57df0fa24b8c4da56c76f3fc68d0ff70a50dc8d7d2bcb9b"
FILES = {
    CORRECTIONS: "0b9c138f002dac91d24cff83df13b6a12dfe94b4a7c740eb0bbed5c6dd6a4134",
    LEDGER: "e9a022e90bdd506a39e3b0e3e41da5cdd9290603281b0fa5d5059d21e3d8d591",
    FROZEN: "0752339cac666764f62fcdb6eb2bf62cf6bb2612577706080e89601c3b7c77e4",
    FROZEN + ".ots": "c0a571827ca5adc46636c4134ec0c8f3161136ccd42d079be30e38f8a60e47b9",
    FROZEN + ".ots.sha256": "7e4945fef5c5b00e43f077d64d0d606b6d1574b5d9b1f42473f53e2c10843183",
    RECORD + ".ots": "8999d56a8e470e103ad2c70678a0f6f136edccce87e1eed5366e43c114f7970e",
    RECORD + ".ots.sha256": "b883a82d5268e7d197a134fbe964febd4ce070ad67ac3dd85e522e9ddbee2779",
}
RECORD_DIGEST = "fa3447f66e7df248fb9d8d1787dd33a7db1b6ed6105c4c2642d3baef42051faa"
FROZEN_DIGEST = FILES[FROZEN]
RECORD_HEIGHTS = [974903, 974903]  # two calendars' attestations, in one block
FROZEN_HEIGHTS = [974974, 974970, 974981]  # in the proof's order
MERKLE_ROOT_974903 = "17e587e2827e9cfcef33583c608b08dc9301e97f0f6d79d52cf93c9b575bc11c"  # as the record states it
STATED_RECEIPT = "2026-11-07T19:04:43Z"  # the calendars' receipt of the frozen copy, as the record states it
VARIANT_OPENED_AT = "2026-11-07T19:08:50Z"
RECORDED_AT = "2026-11-09T12:00:00Z"
COPY = os.environ.get(ENVIRONMENT)


@unittest.skipUnless(COPY, f"{ENVIRONMENT} is not set: no copy of the published files to verify")
class RealSealedRecord(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.tmp.name) / "published"
        cls.folder.mkdir()
        for name, digest in FILES.items():  # exactly the seven files; nothing else in the copy's folder is read
            data = (Path(COPY) / name).read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                cls.tmp.cleanup()
                raise AssertionError(f"{name} in {ENVIRONMENT} is not the recorded copy (sha256 {hashlib.sha256(data).hexdigest()})")
            (cls.folder / name).write_bytes(data)
        cls.result = verify_sealed_record(cls.folder, recorded_at=RECORDED_AT)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def checks(self, code, result=None):
        return [c for c in (result or self.result).checks if c.code == code]

    def test_pass_with_only_stated_and_unverified_lines(self):
        result = self.result
        self.assertEqual((result.verdict, result.ok), ("supported", True), result.report)
        self.assertEqual({c.label for c in result.checks}, {"PASS", "STATED", "UNVERIFIED"})
        self.assertNotIn("FAIL", [c.label for c in result.checks])
        self.assertEqual({c.code for c in result.checks if c.label == "STATED"}, {"stated_order"})
        self.assertEqual({c.code for c in result.checks if c.label == "UNVERIFIED"}, {"proof_attestations", "named_output"})
        self.assertIn("VERDICT: PASS (supported)", result.report)
        self.assertEqual(len(result.files), 7)

    def test_the_record_digest_comes_from_the_stamping_tool_s_sidecar(self):
        (digest,) = self.checks("record_digest")
        self.assertEqual((digest.verdict, digest.data["digest"]), ("supported", RECORD_DIGEST))
        self.assertEqual(digest.data["sources"], [f"the stamping tool's sidecar {RECORD}.ots.sha256"])
        sidecars = {c.subject: c for c in self.checks("sidecar")}
        self.assertEqual(sorted(sidecars), [FROZEN + ".ots.sha256", RECORD + ".ots.sha256"])
        for check in sidecars.values():
            self.assertEqual((check.verdict, check.data["convention"]), ("supported", "stamped_file"))
        self.assertEqual(sidecars[RECORD + ".ots.sha256"].data["declared"], RECORD_DIGEST)
        self.assertEqual(sidecars[RECORD + ".ots.sha256"].data["compared_with"], [f"the digest {RECORD}.ots commits to"])
        self.assertEqual(sidecars[FROZEN + ".ots.sha256"].data["declared"], FROZEN_DIGEST)
        self.assertEqual(sidecars[FROZEN + ".ots.sha256"].data["compared_with"], [f"sha256({FROZEN})", f"the digest {FROZEN}.ots commits to"])

    def test_both_chains_pass(self):
        chain = self.checks("chain")
        ledger = [c for c in chain if c.subject.startswith(LEDGER + " ")]
        corrections = [c for c in chain if c.subject.startswith(CORRECTIONS + " ")]
        self.assertEqual((len(ledger), len(corrections), len(chain)), (11, 2, 13))
        self.assertEqual({c.verdict for c in chain}, {"supported"})
        self.assertEqual((ledger[0].data["expected"], corrections[0].data["expected"]), (RECORD_DIGEST, RECORD_DIGEST))
        self.assertEqual({c.data["convention"] for c in ledger[1:] + corrections[1:]}, {"the previous line's bytes"})

    def test_the_frozen_copy_is_the_ledger_through_line_5(self):
        (frozen,) = self.checks("frozen_copy")
        self.assertEqual((frozen.verdict, frozen.data["closing_line"], frozen.data["frozen_sha256"]), ("supported", 5, FROZEN_DIGEST))

    def test_both_proofs_commit_to_their_targets_and_list_their_bitcoin_blocks(self):
        digests = {c.subject: c for c in self.checks("proof_digest")}
        self.assertEqual({c.verdict for c in digests.values()}, {"supported"})
        self.assertEqual((digests[RECORD + ".ots"].data["digest"], digests[RECORD + ".ots"].data["basis"]),
                         (RECORD_DIGEST, "the declared record digest"))
        self.assertEqual((digests[FROZEN + ".ots"].data["digest"], digests[FROZEN + ".ots"].data["basis"]),
                         (FROZEN_DIGEST, f"sha256 of {FROZEN}"))
        attestations = {c.subject: c for c in self.checks("proof_attestations")}
        self.assertEqual({(c.verdict, c.label, c.required) for c in attestations.values()}, {("not_checkable", "UNVERIFIED", False)})
        record = [a for a in attestations[RECORD + ".ots"].data["attestations"] if a["kind"] == "bitcoin"]
        frozen = [a for a in attestations[FROZEN + ".ots"].data["attestations"] if a["kind"] == "bitcoin"]
        self.assertEqual([a["height"] for a in record], RECORD_HEIGHTS)
        self.assertEqual([a["height"] for a in frozen], FROZEN_HEIGHTS)
        self.assertEqual({a["merkle_root_display"] for a in record}, {MERKLE_ROOT_974903})
        self.assertEqual(attestations[RECORD + ".ots"].data["bitcoin_heights"], [974903])
        self.assertEqual(attestations[FROZEN + ".ots"].data["bitcoin_heights"], sorted(FROZEN_HEIGHTS))
        self.assertEqual([a["kind"] for a in attestations[RECORD + ".ots"].data["attestations"]].count("pending"), 3)
        self.assertEqual([a["kind"] for a in attestations[FROZEN + ".ots"].data["attestations"]].count("pending"), 3)

    def test_only_the_closing_entries_files_blocks_name_outputs(self):
        named = self.checks("named_output")
        absent = {c.subject: c for c in named if c.label == "UNVERIFIED"}
        self.assertEqual(sorted(absent), [f"{LEDGER} line 11", f"{LEDGER} line 5", f"{LEDGER} line 7"])
        for subject in (f"{LEDGER} line 5", f"{LEDGER} line 7"):
            check = absent[subject]
            self.assertEqual(sorted(a["locator"] for a in check.data["absent"]), ["cases.jsonl", "fits.json", "summary.json", "voids.jsonl"])
            self.assertEqual((check.verdict, check.required), ("insufficient_evidence", False))
        self.assertEqual([a["locator"] for a in absent[f"{LEDGER} line 11"].data["absent"]], ["agreement.json"])
        self.assertEqual((absent[f"{LEDGER} line 11"].verdict, absent[f"{LEDGER} line 11"].required), ("insufficient_evidence", False))
        (primary,) = [c for c in named if c.subject.endswith("primary_cases_sha256")]
        self.assertEqual((primary.verdict, primary.data["file"], primary.data["back_test_line"]), ("supported", "cases.jsonl", 5))
        self.assertEqual(len(named), 4)
        text = " ".join(c.subject + " " + c.detail for c in named).lower()
        self.assertNotIn(".dll", text)  # the ran_on block's library digests are never outputs
        self.assertNotIn("ran_on", text)

    def test_order_with_a_check_after_the_correction(self):
        (order,) = self.checks("order")
        self.assertEqual(order.verdict, "supported", order.detail)
        self.assertIn("declaration(1), first check(2,3), back-test(4,5), variant(6,7), later(8,9,10,11)", order.detail)
        self.assertIn("the later check at implementation_id b96a0045..., the back-test's is 32fc09f1...", order.detail)
        with tempfile.TemporaryDirectory() as tmp:
            prefix_dir = Path(tmp) / "v1_0_prefix"
            shutil.copytree(self.folder, prefix_dir)
            nine_lines = b"".join((prefix_dir / LEDGER).read_bytes().splitlines(keepends=True)[:9])
            self.assertEqual(hashlib.sha256(nine_lines).hexdigest(), LEDGER_9_LINE_SHA256)
            (prefix_dir / LEDGER).write_bytes(nine_lines)
            prefix_res = verify_sealed_record(prefix_dir, recorded_at=RECORDED_AT)
            self.assertEqual((prefix_res.verdict, prefix_res.ok), ("supported", True))
            (prefix_order,) = self.checks("order", prefix_res)
            self.assertIn("declaration(1), first check(2,3), back-test(4,5), variant(6,7), later(8,9)", prefix_order.detail)

    def test_the_stated_order_rests_on_the_record_s_statement(self):
        (stated,) = self.checks("stated_order")
        self.assertEqual((stated.verdict, stated.label, stated.data["stated_receipt"]), ("not_checkable", "STATED", None))
        self.assertEqual((stated.data["variant_opening_line"], stated.data["variant_opened_at"]), (6, VARIANT_OPENED_AT))
        stated_run = verify_sealed_record(self.folder, recorded_at=RECORDED_AT, record_digest=RECORD_DIGEST,
                                          stated_stamp_time=STATED_RECEIPT)
        self.assertEqual(stated_run.verdict, "supported", stated_run.report)
        (digest,) = self.checks("record_digest", stated_run)
        self.assertEqual(digest.data["sources"], ["--record-digest", f"the stamping tool's sidecar {RECORD}.ots.sha256"])
        (stated,) = self.checks("stated_order", stated_run)
        self.assertIn(f"as stated, {STATED_RECEIPT} is before the variant's opening entry at {VARIANT_OPENED_AT}", stated.detail)

    def test_a_changed_byte_is_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "changed"
            shutil.copytree(self.folder, folder)
            ledger = folder / LEDGER
            ledger.write_bytes(ledger.read_bytes().replace(b"2026-11-07T16:25:55Z", b"2026-11-07T16:25:56Z"))  # line 4's time
            result = verify_sealed_record(folder, recorded_at=RECORDED_AT)
            self.assertEqual(result.verdict, "contradicted")
            failed = sorted((c.code, c.subject) for c in result.checks if c.label == "FAIL" and c.code != "overall")
            self.assertEqual(failed, [("chain", f"{LEDGER} line 5"), ("frozen_copy", FROZEN)])


if __name__ == "__main__":
    unittest.main()
