"""Offline unit tests for the first-class ``foreglass`` console CLI."""

from __future__ import annotations

import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from foreglass import cli
from foreglass.verify import HELD_COMMITMENT_V2_RECIPE, compute_held_commitment_v2


def _run(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class ForeglassCliTest(unittest.TestCase):
    def test_capabilities_json(self):
        code, out, _ = _run("--json", "capabilities")
        self.assertEqual(code, 0)
        caps = json.loads(out)
        self.assertIn("held_commitment_v2_verification", caps["implemented"])

    def test_check_freshness_fresh_stale_and_held(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            fresh = td / "latest.json"
            fresh.write_text(json.dumps({
                "date": "2026-12-26",
                "reading": 0.34,
                "staleness": {"oldest_leg_through": "2026-12-20"},
            }), encoding="utf-8")
            code, out, _ = _run("--json", "check-freshness", str(fresh), "--as-of", "2026-12-27", "--max-reading-age-days", "3", "--max-oldest-leg-age-days", "10")
            self.assertEqual(code, 0, out)
            self.assertTrue(json.loads(out)["ok"])

            code_stale, out_stale, _ = _run("--json", "check-freshness", str(fresh), "--as-of", "2027-01-15", "--max-reading-age-days", "5")
            self.assertEqual(code_stale, 1)
            self.assertFalse(json.loads(out_stale)["ok"])

            held = td / "held.json"
            held.write_text(json.dumps({"date": "2026-12-26", "reading": 0.34, "status": "held"}), encoding="utf-8")
            code_held, out_held, _ = _run("--json", "check-freshness", str(held), "--as-of", "2026-12-26")
            self.assertEqual(code_held, 1)
            self.assertTrue(json.loads(out_held)["is_held"])

    def test_verify_radar_and_open_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            radar_payload = {
                "schema_version": "foreglass.radar_state.v1",
                "issuers": [{"t": "SYNTH1", "tier": "core"}],
                "treasury": [{"m": "2026-12", "y10": 4.1}],
            }
            self_hash = hashlib.sha256(
                json.dumps(radar_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
            ).hexdigest()
            radar_path = td / "radar_state.json"
            radar_path.write_text(json.dumps({**radar_payload, "sha256": self_hash}), encoding="utf-8")

            code, out, _ = _run("--json", "verify-radar", str(radar_path))
            self.assertEqual(code, 0, out)
            self.assertTrue(json.loads(out)["ok"])

            # Open-data exact byte check against catalog
            data_bytes = b'{"synthetic":true}\n'
            data_path = td / "pack.json"
            data_path.write_bytes(data_bytes)
            cat_path = td / "catalog.json"
            cat_path.write_text(json.dumps({
                "schema": "foreglass.open-data-catalog/v2",
                "datasets": [{
                    "dataset_id": "synth-pack",
                    "sha256": hashlib.sha256(data_bytes).hexdigest(),
                    "bytes": len(data_bytes),
                }],
            }), encoding="utf-8")

            code, out, _ = _run("--json", "verify-open-data", str(data_path), "--catalog", str(cat_path), "--dataset-id", "synth-pack", "--format", "json")
            self.assertEqual(code, 0, out)
            self.assertTrue(json.loads(out)["ok"])

    def test_verify_commitment_pass_and_tamper_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            core_obj = {
                "criteria": "Synthetic test criteria",
                "due": "2026-12-31",
                "id": "lane-synth-1",
                "kind": "binary",
                "metric": "synth_metric",
                "model": "foreglass-v1",
                "predicted": 0.42,
                "run_id": "run-synth-001",
                "runtime_id": "foreglass-v1",
            }
            core_str = json.dumps(core_obj, sort_keys=True)
            salt = "0f" * 32
            commit_hex = compute_held_commitment_v2(salt, core_str)
            lane = {
                "id": "lane-synth-1",
                "metric": "synth_metric",
                "due": "2026-12-31",
                "kind": "binary",
                "model": "foreglass-v1",
                "criteria": "Synthetic test criteria",
                "core_sha256": hashlib.sha256(core_str.encode("ascii")).hexdigest(),
                "held_commitment": {"recipe": HELD_COMMITMENT_V2_RECIPE, "sha256": commit_hex},
                "seal_reveal": {"recipe": HELD_COMMITMENT_V2_RECIPE, "salt": salt, "core": core_str},
            }
            ledger = td / "ledger.json"
            ledger.write_text(json.dumps({"lanes": [lane]}), encoding="utf-8")

            code, out, _ = _run("--json", "verify-commitment", str(ledger))
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["passed"], 1)

            # Tamper commitment -> must fail
            lane["held_commitment"]["sha256"] = "00" * 32
            ledger.write_text(json.dumps({"lanes": [lane]}), encoding="utf-8")
            code_bad, out_bad, _ = _run("--json", "verify-commitment", str(ledger))
            self.assertEqual(code_bad, 1, out_bad)
            self.assertEqual(json.loads(out_bad)["failed"], 1)


if __name__ == "__main__":
    unittest.main()
