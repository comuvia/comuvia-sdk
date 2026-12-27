"""Offline unit tests for foreglass.radar and foreglass.open_data (synthetic payloads only)."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import unittest
from pathlib import Path

import comuvia
from comuvia import RefusalError

import foreglass
from foreglass import (
    FED_SLOOS_DATASET_ID,
    FED_SLOOS_SCHEMA,
    OPEN_DATA_CATALOG_SCHEMA,
    RADAR_SCHEMA_VERSION,
    SENTINEL_VALUE,
    check_reading_freshness,
    find_catalog_dataset,
    read_fed_sloos,
    read_radar_state,
    read_reading,
    verify_fed_sloos,
    verify_open_data_bytes,
    verify_radar_state,
)


def _make_radar_bytes(extra_top: dict | None = None, tamper_after_hash: dict | None = None) -> bytes:
    payload = {
        "schema_version": RADAR_SCHEMA_VERSION,
        "generated_utc": "2027-01-15T12:00:00Z",
        "originators": [
            {"agency": "Synthetic Market Feed", "series": "Synthetic Corporate Spreads"}
        ],
        "engine": {"regime": "Baseline", "calibration": "synthetic"},
        "issuers": [
            {
                "t": "ACME",
                "name": "Acme Fiber Corp",
                "entity_type": "corporate",
                "tier": "Q3",
                "sector": "tmt",
                "hub": "nbfi",
                "bp": 285.4,
                "pd": 19.8,
                "tenor_yr": 5.0,
                "spread_regime": "Elevated",
                "pos": 3,
                "notional_m": 25.0,
                "ai": True,
            },
            {
                "t": "LANTERN",
                "name": "Lantern Utilities",
                "entity_type": "corporate",
                "tier": "Q1",
                "sector": "utilities",
                "hub": "bank",
                "bp": 95.0,
                "pd": 4.1,
                "tenor_yr": 4.7,
                "spread_regime": "Normal",
                "pos": 1,
                "notional_m": 12.5,
                "ai": False,
            },
        ],
        "treasury": [
            {"m": "2026-10", "int_bn": 1120.5, "debt_tn": 35.8, "rate": 3.31},
            {"m": "2026-11", "int_bn": 1132.0, "debt_tn": 36.0, "rate": 3.33},
        ],
    }
    if extra_top:
        payload.update(extra_top)
    self_hash = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    ).hexdigest()
    doc = {"sha256": self_hash, **payload}
    if tamper_after_hash:
        doc.update(tamper_after_hash)
    return json.dumps(doc, indent=2).encode("utf-8")


def _make_sloos_and_catalog() -> tuple[bytes, bytes, bytes, bytes, bytes]:
    sloos_doc = {
        "schema": FED_SLOOS_SCHEMA,
        "dataset_id": FED_SLOOS_DATASET_ID,
        "published_date": "2026-12-10",
        "publisher": "Comuvia LLC (Synthetic Test Fixture)",
        "license": "Public Domain (17 U.S.C. 105); structured compilation CC0-1.0",
        "license_tier": "tier_a_public_domain",
        "originators": [
            {
                "agency": "Synthetic Survey Board",
                "series": "Synthetic Lending Standards Survey",
                "source_sha256": "sha256:" + ("a1" * 32),
            }
        ],
        "notes": ["Synthetic test vector; -9999 sentinels already stripped to null."],
        "summary": {
            "latest_quarter": "2026Q4",
            "latest_quarter_end_date": "2026-11-04",
            "quarters_count": 2,
            "tidy_rows_count": 3,
            "sentinels_stripped_from_raw_xml": 4,
        },
        "rows": [
            {
                "quarter": "2026Q3",
                "obs_date": "2026-07-15",
                "survey_conduct_date": "2026-07-15",
                "approximate_release_date": "2026-08-04",
                "quarter_end_date": "2026-09-30",
                "is_partial_quarter": 0,
                "nber_recession_flag": 0,
                "ci_large_tightening_net_pct": 7.9,
                "ci_small_tightening_net_pct": None,
            },
            {
                "quarter": "2026Q4",
                "obs_date": "2026-10-15",
                "survey_conduct_date": "2026-10-15",
                "approximate_release_date": "2026-11-04",
                "quarter_end_date": "2026-11-04",
                "is_partial_quarter": 1,
                "nber_recession_flag": 0,
                "ci_large_tightening_net_pct": 1.7,
                "ci_small_tightening_net_pct": 4.2,
            },
        ],
        "sloos_full_tidy": [
            {
                "quarter": "2026Q3",
                "survey_conduct_date": "2026-07-15",
                "approximate_release_date": "2026-08-04",
                "quarter_end_date": "2026-09-30",
                "is_partial_quarter": 0,
                "series_name": "SUBLPDCILS_LG_N.Q",
                "bank_size": "large_banks",
                "value_net_pct": 7.9,
                "description": "Large banks tightening C&I standards",
            },
            {
                "quarter": "2026Q4",
                "survey_conduct_date": "2026-10-15",
                "approximate_release_date": "2026-11-04",
                "quarter_end_date": "2026-11-04",
                "is_partial_quarter": 1,
                "series_name": "SUBLPDCILS_LG_N.Q",
                "bank_size": "large_banks",
                "value_net_pct": 1.7,
                "description": "Large banks tightening C&I standards",
            },
            {
                "quarter": "2026Q4",
                "survey_conduct_date": "2026-10-15",
                "approximate_release_date": "2026-11-04",
                "quarter_end_date": "2026-11-04",
                "is_partial_quarter": 1,
                "series_name": "SUBLPDCILS_OT_N.Q",
                "bank_size": "other_banks",
                "value_net_pct": None,
                "description": "Other banks tightening C&I standards",
            },
        ],
    }
    json_bytes = json.dumps(sloos_doc).encode("utf-8")
    csv_bytes = b"quarter,ci_large_tightening_net_pct\n2026Q3,7.9\n2026Q4,1.7\n"
    parquet_bytes = b"PAR1synthetic-wide-parquet-bytesPAR1"
    tidy_parquet_bytes = b"PAR1synthetic-tidy-parquet-bytesPAR1"

    catalog_doc = {
        "schema": OPEN_DATA_CATALOG_SCHEMA,
        "published_date": "2026-12-10",
        "dataset_count": 1,
        "datasets": [
            {
                "dataset_id": FED_SLOOS_DATASET_ID,
                "bytes": len(json_bytes),
                "sha256": "sha256:" + hashlib.sha256(json_bytes).hexdigest(),
                "csv_bytes": len(csv_bytes),
                "csv_sha256": "sha256:" + hashlib.sha256(csv_bytes).hexdigest(),
                "parquet_bytes": len(parquet_bytes),
                "parquet_sha256": "sha256:" + hashlib.sha256(parquet_bytes).hexdigest(),
                "companion_tables": [
                    {
                        "table_id": "us-fed-sloos-full-tidy",
                        "csv_bytes": len(csv_bytes),
                        "csv_sha256": "sha256:" + hashlib.sha256(csv_bytes).hexdigest(),
                        "parquet_bytes": len(tidy_parquet_bytes),
                        "parquet_sha256": "sha256:" + hashlib.sha256(tidy_parquet_bytes).hexdigest(),
                    }
                ],
            }
        ],
    }
    catalog_bytes = json.dumps(catalog_doc).encode("utf-8")
    return json_bytes, csv_bytes, parquet_bytes, tidy_parquet_bytes, catalog_bytes


class RadarStateTests(unittest.TestCase):
    def test_verify_and_read_radar_state_pass_and_epistemic_invariants(self):
        raw = _make_radar_bytes(extra_top={"experimental_banner": "synthetic-note"})
        raw_sha = "sha256:" + hashlib.sha256(raw).hexdigest()

        v = verify_radar_state(raw, expected_raw_sha256=raw_sha)
        self.assertTrue(v.ok)
        self.assertTrue(v.digest_match)
        self.assertEqual(v.raw_sha256, raw_sha)
        self.assertEqual(v.declared_sha256, v.computed_sha256)

        state = read_radar_state(raw, expected_raw_sha256=raw_sha.removeprefix("sha256:"))
        self.assertIs(state.is_forecast, False)
        self.assertIsNone(state.probability)
        self.assertEqual(dict(state.unknown_top_level_fields), {"experimental_banner": "synthetic-note"})

        acme = state.issuer("ACME")
        self.assertIsNotNone(acme)
        assert acme is not None
        self.assertEqual((acme.name, acme.entity_type, acme.tier, acme.bp, acme.ai), ("Acme Fiber Corp", "corporate", "Q3", 285.4, True))
        self.assertFalse(hasattr(acme, "sp"))
        self.assertFalse(hasattr(acme, "mdy"))
        self.assertIsNone(state.issuer("MISSING"))
        self.assertEqual(len(state.issuers_by_tier("Q3")), 1)
        self.assertEqual(state.treasury[0].month, "2026-10")

        with self.assertRaises(TypeError):
            state.engine["regime"] = "Mutated"  # type: ignore[index]
        with self.assertRaises(TypeError):
            acme.raw["bp"] = 0  # type: ignore[index]

    def test_radar_string_originators_list_preserved(self):
        str_orig = ["SEC EDGAR Form N-PORT-P (CDS Swaps)", "U.S. Treasury Fiscal Data (Debt Service)"]
        raw = _make_radar_bytes(extra_top={"originators": str_orig})
        state = read_radar_state(raw)
        self.assertEqual(state.originators, tuple(str_orig))

    def test_radar_tamper_schema_and_strict_json_refusals(self):
        tampered = _make_radar_bytes(tamper_after_hash={"generated_utc": "2027-01-16T00:00:00Z"})
        v_tampered = verify_radar_state(tampered)
        self.assertFalse(v_tampered.ok)
        self.assertFalse(v_tampered.digest_match)
        self.assertEqual({i.code for i in v_tampered.issues}, {"digest_mismatch"})
        with self.assertRaises(RefusalError) as ctx:
            read_radar_state(tampered)
        self.assertEqual(ctx.exception.codes, {"digest_mismatch"})
        # verify_sha256=False permits inspection of self-hash-mismatched but schema-valid bytes
        self.assertEqual(read_radar_state(tampered, verify_sha256=False).generated_utc, "2027-01-16T00:00:00Z")

        valid = _make_radar_bytes()
        v_bad_exp = verify_radar_state(valid, expected_raw_sha256="0" * 64)
        self.assertFalse(v_bad_exp.ok)
        self.assertEqual({i.code for i in v_bad_exp.issues}, {"digest_mismatch"})

        wrong_schema = _make_radar_bytes(extra_top={"schema_version": "foreglass.radar_state.v99"})
        self.assertEqual({i.code for i in verify_radar_state(wrong_schema).issues}, {"schema_mismatch"})

        dup_json = b'{"a": 1, "a": 2}'
        self.assertEqual({i.code for i in verify_radar_state(dup_json).issues}, {"parse_refused"})


class OpenDataAndFedSloosTests(unittest.TestCase):
    def test_catalog_digest_checks_and_fed_sloos_panel(self):
        json_b, csv_b, pq_b, tidy_pq_b, cat_b = _make_sloos_and_catalog()
        entry = find_catalog_dataset(cat_b, FED_SLOOS_DATASET_ID)
        self.assertIsNotNone(entry)
        self.assertIsNone(find_catalog_dataset(cat_b, "nonexistent-pack"))

        for fmt, payload in (("json", json_b), ("csv", csv_b), ("parquet", pq_b)):
            chk = verify_open_data_bytes(payload, catalog_entry=entry, format=fmt)
            self.assertTrue(chk.ok, chk.issues)
            bad = verify_open_data_bytes(payload + b"x", catalog_entry=entry, format=fmt)
            self.assertFalse(bad.ok)
            self.assertEqual({i.code for i in bad.issues}, {"digest_mismatch"})

        comp_chk = verify_open_data_bytes(
            tidy_pq_b, catalog_entry=entry, format="parquet", table_id="us-fed-sloos-full-tidy"
        )
        self.assertTrue(comp_chk.ok, comp_chk.issues)

        v = verify_fed_sloos(json_b, catalog_entry=entry, as_of_date="2026-12-10")
        self.assertTrue(v.ok, v.issues)
        self.assertTrue(v.catalog_match)
        self.assertTrue(v.counts_match)
        self.assertTrue(v.originator_digests_valid)
        self.assertTrue(v.pit_clean)

        panel = read_fed_sloos(json_b, catalog_entry=entry, as_of_date="2026-12-10")
        self.assertIs(panel.is_forecast, False)
        self.assertIsNone(panel.probability)
        q3 = panel.row("2026Q3")
        self.assertIsNotNone(q3)
        assert q3 is not None
        self.assertIsNone(q3.values["ci_small_tightening_net_pct"])
        self.assertEqual(q3.values["ci_large_tightening_net_pct"], 7.9)
        self.assertEqual(len(panel.tidy_series("SUBLPDCILS_LG_N.Q", bank_size="large_banks")), 2)
        self.assertIsNone(panel.tidy_series("SUBLPDCILS_OT_N.Q")[0].value_net_pct)

        with self.assertRaises(TypeError):
            q3.values["ci_large_tightening_net_pct"] = 0.0  # type: ignore[index]

    def test_fed_sloos_refusals_counts_originators_sentinels_and_pit_lookahead(self):
        json_b, _, _, _, _ = _make_sloos_and_catalog()
        base = json.loads(json_b)

        # Count mismatch
        bad_counts = {**base, "summary": {**base["summary"], "quarters_count": 99}}
        v_counts = verify_fed_sloos(json.dumps(bad_counts).encode("utf-8"))
        self.assertFalse(v_counts.ok)
        self.assertIn("counts_mismatch", {i.code for i in v_counts.issues})

        # Malformed originator sha256
        bad_orig = {**base, "originators": [{"agency": "X", "series": "Y", "source_sha256": "not-a-hex"}]}
        v_orig = verify_fed_sloos(json.dumps(bad_orig).encode("utf-8"))
        self.assertFalse(v_orig.ok)
        self.assertIn("digest_mismatch", {i.code for i in v_orig.issues})

        # Uncleaned -9999 sentinel in wide row and tidy row
        bad_wide = json.loads(json_b)
        bad_wide["rows"][0]["ci_small_tightening_net_pct"] = SENTINEL_VALUE
        with self.assertRaises(RefusalError) as ctx_w:
            read_fed_sloos(json.dumps(bad_wide).encode("utf-8"))
        self.assertIn("schema_mismatch", ctx_w.exception.codes)

        bad_tidy = json.loads(json_b)
        bad_tidy["sloos_full_tidy"][2]["value_net_pct"] = float(SENTINEL_VALUE)
        with self.assertRaises(RefusalError) as ctx_t:
            read_fed_sloos(json.dumps(bad_tidy).encode("utf-8"))
        self.assertIn("schema_mismatch", ctx_t.exception.codes)

        # PIT future-date violation relative to as_of_date
        v_pit = verify_fed_sloos(json_b, as_of_date="2026-10-01")
        self.assertFalse(v_pit.ok)
        self.assertFalse(v_pit.pit_clean)
        self.assertIn("schema_mismatch", {i.code for i in v_pit.issues})

        # Invalid calendar date in as_of_date rejected immediately
        with self.assertRaises(ValueError):
            verify_fed_sloos(json_b, as_of_date="2026-02-30")

    def test_fed_sloos_string_notes_and_completed_vs_partial_quarter_pit_rules(self):
        json_b, _, _, _, _ = _make_sloos_and_catalog()
        completed_only = json.loads(json_b)
        completed_only["notes"] = "Plain-string note matching live Pack #17 JSON."
        completed_only["rows"] = [completed_only["rows"][0]]
        completed_only["sloos_full_tidy"] = [completed_only["sloos_full_tidy"][0]]
        completed_only["summary"] = {
            **completed_only["summary"],
            "latest_quarter": "2026Q3",
            "quarters_count": 1,
            "tidy_rows_count": 1,
        }
        completed_bytes = json.dumps(completed_only).encode("utf-8")
        # 2026Q3 released 2026-08-04 with calendar quarter_end_date 2026-09-30 (is_partial_quarter == 0):
        # on 2026-08-15 it is already released and PIT-clean
        panel = read_fed_sloos(completed_bytes, as_of_date="2026-08-15")
        self.assertEqual(panel.notes, ("Plain-string note matching live Pack #17 JSON.",))

        # Conversely, a partial quarter (is_partial_quarter == 1) with future quarter_end_date fails both wide & tidy
        partial_leak = json.loads(json_b)
        partial_leak["rows"][1]["quarter_end_date"] = "2026-12-31"
        partial_leak["sloos_full_tidy"][1]["quarter_end_date"] = "2026-12-31"
        v_leak = verify_fed_sloos(json.dumps(partial_leak).encode("utf-8"), as_of_date="2026-12-10")
        self.assertFalse(v_leak.ok)
        self.assertFalse(v_leak.pit_clean)
        pointers = {i.pointer for i in v_leak.issues}
        self.assertIn("/rows/1/quarter_end_date", pointers)
        self.assertIn("/sloos_full_tidy/1/quarter_end_date", pointers)

    def test_zero_network_events_under_audit_hook(self):
        raw_radar = _make_radar_bytes()
        json_b, _, _, _, cat_b = _make_sloos_and_catalog()
        roots = list(dict.fromkeys(str(Path(m.__file__).resolve().parents[1]) for m in (comuvia, foreglass)))
        probe = (
            "import sys\n"
            f"sys.path[:0] = {roots!r}\n"
            "events = []\n"
            "sys.addaudithook(lambda e, a: events.append(e) if e.startswith(('socket.', 'urllib.', 'http.')) else None)\n"
            "import foreglass\n"
            f"r = foreglass.read_radar_state({raw_radar!r})\n"
            f"e = foreglass.find_catalog_dataset({cat_b!r}, foreglass.FED_SLOOS_DATASET_ID)\n"
            f"p = foreglass.read_fed_sloos({json_b!r}, catalog_entry=e, as_of_date='2026-12-10')\n"
            "assert not r.is_forecast and not p.is_forecast\n"
            "print(len(events))\n"
        )
        result = subprocess.run([sys.executable, "-I", "-c", probe], capture_output=True, text=True, timeout=60)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "0"), result.stderr)


class ReadingFreshnessAndFreezeHoldTests(unittest.TestCase):
    def _sample_reading_bytes(self, **overrides) -> bytes:
        doc = {
            "date": "2026-12-19",
            "reading": 0.34,
            "regime": "watch",
            "provisional": True,
            "leg_freshness": [
                {"leg": "the yield curve", "through": "2026-12-18"},
                {"leg": "equity valuation", "through": "2026-10-29"},
            ],
            "staleness": {"oldest_leg_through": "2026-10-29", "max_age_days": 5},
            "caveat": "synthetic macroeconomic reading",
        }
        doc.update(overrides)
        return json.dumps(doc).encode("utf-8")

    def test_reading_freshness_oldest_leg_and_baked_fallback_detection(self):
        raw = self._sample_reading_bytes()
        r = read_reading(raw)
        self.assertEqual((r.regime, r.provisional, r.oldest_leg_through, r.is_forecast), ("watch", True, "2026-10-29", False))
        self.assertEqual(len(r.leg_freshness), 2)

        # Fresh within 3-day reading window and 90-day quarterly-carry oldest-leg window
        fresh = check_reading_freshness(r, as_of_date="2026-12-20", max_reading_age_days=3, max_oldest_leg_age_days=90)
        self.assertTrue(fresh.ok, fresh.issues)
        self.assertEqual((fresh.reading_age_days, fresh.oldest_leg_age_days, fresh.is_held), (1, 52, False))

        # Stale HTTP 200 baked fallback / unrefreshed blob + excessive oldest-leg carry
        stale = check_reading_freshness(raw, as_of_date="2027-05-01", max_reading_age_days=5, max_oldest_leg_age_days=120)
        self.assertFalse(stale.ok)
        self.assertEqual({i.code for i in stale.issues}, {"reading_stale", "oldest_leg_stale"})

    def test_explicit_freeze_hold_and_invalid_as_of_date_refusals(self):
        held_raw = self._sample_reading_bytes(status="held")
        held_chk = check_reading_freshness(held_raw, as_of_date="2026-12-20", max_reading_age_days=5)
        self.assertFalse(held_chk.ok)
        self.assertTrue(held_chk.is_held)
        self.assertIn("reading_held", {i.code for i in held_chk.issues})

        with self.assertRaises(ValueError):
            check_reading_freshness(held_raw, as_of_date="2026-02-30")


if __name__ == "__main__":
    unittest.main()
