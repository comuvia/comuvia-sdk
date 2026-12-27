"""Tests for the B-104 paper-first governance profiles and synthetic sample bundles."""

from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
for p in (REPO / "tools", REPO / "packages" / "comuvia" / "src"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import check_fixtures  # noqa: E402
import check_governance_profiles as cgp  # noqa: E402
from comuvia import canonicalize, load_record, record_digest, reference_to, revise, validate  # noqa: E402


def _load_records(fixture_name: str) -> list[dict]:
    folder = REPO / "fixtures" / "synthetic" / fixture_name / "records"
    return [load_record(p.read_bytes()) for p in sorted(folder.glob("*.json"))]


class PaperFirstGovernanceProfileTests(unittest.TestCase):
    def test_zero_files_added_under_comuvia_or_foreglass_src(self):
        # B-104 hard boundary: paper-first profiles live outside packages/*/src/
        self.assertFalse((REPO / "packages" / "comuvia" / "src" / "comuvia" / "profiles" / "data_governance.py").exists())
        self.assertFalse((REPO / "packages" / "comuvia" / "src" / "comuvia" / "profiles" / "ai_system_run.py").exists())

    def test_both_synthetic_bundles_pass_core_validation_bundle_verify_and_check_fixtures(self):
        for name in ("data-governance", "ai-system-run"):
            folder = REPO / "fixtures" / "synthetic" / name
            self.assertEqual(check_fixtures.check_fixture(folder), [], name)
            summary = cgp.check_bundle_dir(folder, as_of="2026-12-20")
            self.assertTrue(summary["bundle_ok"], summary)
            self.assertTrue(summary["governance_ok"], summary)
            self.assertEqual(summary["governance_findings"], [], summary)

        cli = subprocess.run(
            [sys.executable, "-I", str(REPO / "tools" / "check_governance_profiles.py"), "--as-of", "2026-12-20"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(cli.returncode, 0, cli.stderr + cli.stdout)
        parsed = json.loads(cli.stdout)
        self.assertEqual(len(parsed["results"]), 2)

    def test_profile_json_schemas_validate_positive_fixtures_and_reject_bad_markers(self):
        # Validate every extension block in both fixtures directly against the Draft 2020-12 JSON Schemas
        for fixture_name, ns in (("data-governance", cgp.DATA_GOV_NS), ("ai-system-run", cgp.AI_RUN_NS)):
            for rec in _load_records(fixture_name):
                ext = rec.get("extensions") or {}
                if ns in ext:
                    self.assertEqual(cgp.validate_against_profile_schema(ns, ext[ns]), [], rec["id"])

        # Strict marker oneOf/anyOf checks: {"note": "x"}, {"unknown": "a", "withheld": "b"}, {"unknown": 123}, {"unknown": "BAD-CODE"}
        dg_base = _load_records("data-governance")[0]["extensions"][cgp.DATA_GOV_NS]
        ai_base = _load_records("ai-system-run")[2]["extensions"][cgp.AI_RUN_NS]
        bad_markers = [
            {"note": "only_a_note"},
            {"unknown": "not_recorded", "withheld": "proprietary"},
            {"unknown": 123},
            {"unknown": "BAD-UPPERCASE"},
            {"withheld": "secret", "note": ""},
            {"unknown": "not_recorded", "extra": "nope"},
        ]
        for bad in bad_markers:
            dg_probe = {**dg_base, "classification": bad}
            ai_probe = {**ai_base, "model_id": bad}
            self.assertTrue(cgp.validate_against_profile_schema(cgp.DATA_GOV_NS, dg_probe), f"expected schema error for {bad}")
            self.assertTrue(cgp.validate_against_profile_schema(cgp.AI_RUN_NS, ai_probe), f"expected schema error for {bad}")

            m_dg = _load_records("data-governance")
            m_dg[0]["extensions"][cgp.DATA_GOV_NS]["classification"] = bad
            self.assertIn("invalid_governance_profile", {f.code for f in cgp.check_governance_profiles(m_dg)})

        # Valid unknown and withheld markers pass schema validation
        for good in ({"unknown": "not_recorded"}, {"withheld": "commercial_terms", "note": "NDA clause 4"}):
            self.assertEqual(cgp.validate_against_profile_schema(cgp.DATA_GOV_NS, {**dg_base, "classification": good}), [])
            self.assertEqual(cgp.validate_against_profile_schema(cgp.AI_RUN_NS, {**ai_base, "model_id": good}), [])

    def test_data_governance_negative_vectors_symmetric_origin_and_laundering(self):
        base = _load_records("data-governance")

        # 1. Missing (unknown) terms_checked_at -> missing_terms_checked_at (never coerced)
        m_tca = copy.deepcopy(base)
        snap = next(r for r in m_tca if r["id"] == "snap-public-survey")
        snap["extensions"][cgp.DATA_GOV_NS]["terms_checked_at"] = {"unknown": "not_recorded"}
        self.assertEqual(validate(snap), [])
        self.assertIn("missing_terms_checked_at", {f.code for f in cgp.check_governance_profiles(m_tca, strict=True)})

        # 2. Unknown origin_class -> unknown_origin_class (never read as human)
        m_orig = copy.deepcopy(base)
        s0 = next(r for r in m_orig if r["id"] == "snap-public-survey")
        s0["extensions"][cgp.DATA_GOV_NS]["origin_class"] = {"unknown": "unlabelled_feed"}
        self.assertIn("unknown_origin_class", {f.code for f in cgp.check_governance_profiles(m_orig)})

        # 3. Direct prohibited model training & multi-hop permitted_uses laundering
        m_train = copy.deepcopy(base)
        derived = next(r for r in m_train if r["id"] == "art-rag-eval-pack")
        derived["extensions"][cgp.DATA_GOV_NS]["intended_use"] = "model_training"
        self.assertEqual(validate(derived), [])
        self.assertIn("prohibited_training_use", {f.code for f in cgp.check_governance_profiles(m_train)})

        m_launder = copy.deepcopy(base)
        derived_l = next(r for r in m_launder if r["id"] == "art-rag-eval-pack")
        derived_l["extensions"][cgp.DATA_GOV_NS]["permitted_uses"] = ["eval_only", "internal_analytics"]
        self.assertIn("prohibited_training_use", {f.code for f in cgp.check_governance_profiles(m_launder)})

        # 4. Symmetric origin propagation violations: claiming 'human' OR 'synthetic' on mixed human+synthetic inputs
        for false_claim in ("human", "synthetic"):
            m_prop = copy.deepcopy(base)
            derived_prop = next(r for r in m_prop if r["id"] == "art-rag-eval-pack")
            derived_prop["extensions"][cgp.DATA_GOV_NS]["origin_class"] = false_claim
            self.assertIn(
                "origin_propagation_violation",
                {f.code for f in cgp.check_governance_profiles(m_prop)},
                false_claim,
            )

        # 5. Classification downgrade, retention expiry, and disallowed host record_type
        m_down = copy.deepcopy(base)
        derived_down = next(r for r in m_down if r["id"] == "art-rag-eval-pack")
        derived_down["extensions"][cgp.DATA_GOV_NS]["classification"] = "public"
        codes_down = {f.code for f in cgp.check_governance_profiles(m_down, as_of="2028-06-01")}
        self.assertIn("classification_downgrade", codes_down)
        self.assertIn("retention_expired", codes_down)

        # 5b. Cross-domain IP mixing (e.g. mixing global_economy_macro_research into creative_media_entertainment)
        m_dom = copy.deepcopy(base)
        s_macro = next(r for r in m_dom if r["id"] == "snap-public-survey")
        s_macro["extensions"][cgp.DATA_GOV_NS]["domain_category"] = "global_economy_macro_research"
        d_media = next(r for r in m_dom if r["id"] == "art-rag-eval-pack")
        d_media["extensions"][cgp.DATA_GOV_NS]["domain_category"] = "creative_media_entertainment"
        self.assertIn("mixed_domain_category", {f.code for f in cgp.check_governance_profiles(m_dom, strict=True)})

        wrong_host = {
            "schema": "comuvia/0.1",
            "record_type": "question",
            "id": "q-wrong-host",
            "revision": 1,
            "predecessor": None,
            "data_origin": "synthetic",
            "extensions": {cgp.DATA_GOV_NS: copy.deepcopy(base[0]["extensions"][cgp.DATA_GOV_NS])},
        }
        self.assertIn("invalid_governance_profile", {f.code for f in cgp.check_governance_profiles([wrong_host])})

    def test_ai_system_run_negative_vectors_prompt_snapshot_and_human_approval(self):
        base = _load_records("ai-system-run")

        # 1. Missing (unknown) autonomy_tier -> missing_autonomy_tier
        m_tier = copy.deepcopy(base)
        run_rec = next(r for r in m_tier if r["id"] == "art-release-summary")
        run_rec["extensions"][cgp.AI_RUN_NS]["autonomy_tier"] = {"unknown": "unclassified_agent"}
        self.assertEqual(validate(run_rec), [])
        self.assertIn("missing_autonomy_tier", {f.code for f in cgp.check_governance_profiles(m_tier)})

        # 2. T3 external_write without approved human_approval -> t3_unapproved_external_write
        m_t3 = copy.deepcopy(base)
        run_t3 = next(r for r in m_t3 if r["id"] == "art-release-summary")
        del run_t3["extensions"][cgp.AI_RUN_NS]["human_approval"]
        self.assertEqual(validate(run_t3), [])
        self.assertIn("t3_unapproved_external_write", {f.code for f in cgp.check_governance_profiles(m_t3)})

        # 3. Agent self-approval (checker starting with 'agent:') rejected
        m_self = copy.deepcopy(base)
        appr = next(r for r in m_self if r["id"] == "check-human-release-approval")
        appr["checker"] = "agent:self-approver"
        appr["recorded_by"] = "agent:self-approver"
        self.assertEqual(validate(appr), [])
        run_self = next(r for r in m_self if r["id"] == "art-release-summary")
        run_self["extensions"][cgp.AI_RUN_NS]["human_approval"] = reference_to(appr)
        self.assertIn("t3_unapproved_external_write", {f.code for f in cgp.check_governance_profiles(m_self)})

        # 4. Superseded approval revision (r1 supported, r2 contradicted) rejected
        m_sup = copy.deepcopy(base)
        appr_r1 = next(r for r in m_sup if r["id"] == "check-human-release-approval")
        appr_r2 = revise(
            appr_r1,
            data_origin="synthetic",
            recorded_at="2026-12-20T11:20:00Z",
            recorded_by="person:release-reviewer-fictional",
            verdict="contradicted",
            assessed_at="2026-12-20T11:20:00Z",
        )
        self.assertEqual(validate(appr_r2), [])
        m_sup.append(appr_r2)
        self.assertIn("t3_unapproved_external_write", {f.code for f in cgp.check_governance_profiles(m_sup)})

        # 5. edition-review/1 artifact_descriptor: pending fails, current/approved by human fixture passes
        m_er = copy.deepcopy(base)
        summary_rec = next(r for r in m_er if r["id"] == "art-runner-code")
        member_rec = next(r for r in m_er if r["id"] == "snap-prompt-template")
        for status_val, decided_by, decided_at, expect_ok in (
            ("pending", {"unknown": "not_decided"}, {"unknown": "not_decided"}, False),
            ("approved", "fixture:person-editor", "2026-12-20T11:12:00Z", True),
            ("approved", "agent:auto-publisher", "2026-12-20T11:12:00Z", False),
        ):
            er_payload = {
                "edition": "ed-2026-12-20",
                "members": [{"role": "prompt", "pin": reference_to(member_rec)}],
                "summary": reference_to(summary_rec),
                "status": status_val,
                "destinations": ["public_site"],
                "decided_by": decided_by,
                "decided_at": decided_at,
                "authentication": "none",
                "fixture": True,
                "note": "Synthetic edition review test",
            }
            er_bytes = canonicalize(er_payload)
            er_sha = "sha256:" + hashlib.sha256(er_bytes).hexdigest()
            er_desc = {
                "schema": "comuvia/0.1",
                "record_type": "artifact_descriptor",
                "id": "rev-release-edition",
                "revision": 1,
                "predecessor": None,
                "data_origin": "synthetic",
                "content": {
                    "media_type": "application/json",
                    "byte_length": len(er_bytes),
                    "digest": er_sha,
                },
                "content_schema": "edition-review/1",
                "origin": {"name": "Synthetic Edition Review", "locator": "https://example.org/synthetic/review"},
                "published_at": {"unknown": "not_published"},
                "retrieved_at": "2026-12-20T11:12:00Z",
                "units": {"unknown": "not_applicable"},
                "rights_reference": "Apache-2.0 synthetic test",
                "access": "private",
                "locator": "urn:example:review:r1",
                "recorded_by": "fixture:review-desk",
                "recorded_at": "2026-12-20T11:12:00Z",
            }
            self.assertEqual(validate(er_desc), [])
            probe_recs = copy.deepcopy(m_er) + [er_desc]
            run_er = next(r for r in probe_recs if r["id"] == "art-release-summary")
            run_er["extensions"][cgp.AI_RUN_NS]["human_approval"] = reference_to(er_desc)
            contents = {
                er_sha: er_bytes,
                member_rec["content"]["digest"]: (REPO / "fixtures/synthetic/ai-system-run/source/prompt-template.txt").read_bytes(),
                summary_rec["content"]["digest"]: (REPO / "fixtures/synthetic/ai-system-run/artifacts/runner_script.py").read_bytes(),
            }
            codes_er = {f.code for f in cgp.check_governance_profiles(probe_recs, contents=contents)}
            if expect_ok:
                self.assertNotIn("t3_unapproved_external_write", codes_er, (status_val, decided_by))
            else:
                self.assertIn("t3_unapproved_external_write", codes_er, (status_val, decided_by))

        # 6. prompt_snapshot mismatch against prompt_digest -> prompt_snapshot_mismatch
        m_ps = copy.deepcopy(base)
        run_ps = next(r for r in m_ps if r["id"] == "art-release-summary")
        run_ps["extensions"][cgp.AI_RUN_NS]["prompt_digest"] = "sha256:" + ("00" * 32)
        self.assertIn("prompt_snapshot_mismatch", {f.code for f in cgp.check_governance_profiles(m_ps)})

        # 7. Bitwise reproducibility claimed with unknown code_digest -> bitwise_reproducibility_incomplete
        m_bit = copy.deepcopy(base)
        run_bit = next(r for r in m_bit if r["id"] == "art-t2-daily-check")
        run_bit["extensions"][cgp.AI_RUN_NS]["code_digest"] = {"unknown": "untracked_notebook"}
        self.assertEqual(validate(run_bit), [])
        self.assertIn("bitwise_reproducibility_incomplete", {f.code for f in cgp.check_governance_profiles(m_bit)})

        # 8. Disallowed host record_type for ai-system-run/1 (e.g. resource_snapshot)
        bad_ai_host = copy.deepcopy(next(r for r in base if r["id"] == "snap-prompt-template"))
        bad_ai_host["extensions"] = {cgp.AI_RUN_NS: copy.deepcopy(base[2]["extensions"][cgp.AI_RUN_NS])}
        self.assertIn("invalid_governance_profile", {f.code for f in cgp.check_governance_profiles([bad_ai_host])})

        # 9. Unattended Mode A (fixed / precompiled_branch) vs Mode B (dynamic_generation forbidden on T0..T2)
        m_mode_b = copy.deepcopy(base)
        t2_b = next(r for r in m_mode_b if r["id"] == "art-t2-daily-check")
        t2_b["extensions"][cgp.AI_RUN_NS]["adaptation_mode"] = "dynamic_generation"
        self.assertIn(
            "unattended_dynamic_adaptation_forbidden",
            {f.code for f in cgp.check_governance_profiles(m_mode_b)},
        )

        m_pre_ok = copy.deepcopy(base)
        t2_pre = next(r for r in m_pre_ok if r["id"] == "art-t2-daily-check")
        t2_pre["extensions"][cgp.AI_RUN_NS]["adaptation_mode"] = "precompiled_branch"
        t2_pre["extensions"][cgp.AI_RUN_NS]["selected_branch_id"] = "route_oecd_cpi_c2018_v1"
        self.assertEqual(cgp.check_governance_profiles(m_pre_ok), [])

        m_pre_missing = copy.deepcopy(m_pre_ok)
        del next(r for r in m_pre_missing if r["id"] == "art-t2-daily-check")["extensions"][cgp.AI_RUN_NS]["selected_branch_id"]
        self.assertIn("invalid_governance_profile", {f.code for f in cgp.check_governance_profiles(m_pre_missing)})

    def test_fail_closed_required_profiles_policy_and_extension_pin_walk(self):
        dg_recs = _load_records("data-governance")
        ai_recs = _load_records("ai-system-run")

        # 1. Fail closed on unknown required profile (never silently pass)
        unknown_codes = {
            f.code for f in cgp.check_governance_profiles(
                ai_recs,
                required_profiles=["org.comuvia.specification-separation/v1"],
            )
        }
        self.assertIn("unknown_required_profile", unknown_codes)

        # 2. Fail closed on missing required profile (ai-system-run lacks data-governance/v1)
        missing_codes = {
            f.code for f in cgp.check_governance_profiles(
                ai_recs,
                required_profiles=[cgp.DATA_GOV_NS],
            )
        }
        self.assertIn("missing_required_profile", missing_codes)

        # 3. 4-tuple extension pin walk catches valid digest paired with wrong ID/revision
        m_pin = copy.deepcopy(ai_recs)
        run_rec = next(r for r in m_pin if r["id"] == "art-release-summary")
        other_rec = next(r for r in m_pin if r["id"] == "art-runner-code")
        run_rec["extensions"][cgp.AI_RUN_NS]["prompt_snapshot"]["digest"] = record_digest(other_rec)
        pin_codes = {f.code for f in cgp.check_governance_profiles(m_pin)}
        self.assertIn("extension_pin_digest_mismatch", pin_codes)

        # 4. Policy enforcement: max_autonomy_tier, allowed_classifications, forbid_fixture_actors
        tier_codes = {
            f.code for f in cgp.check_governance_profiles(
                ai_recs,
                policy={"max_autonomy_tier": "T2", "forbid_fixture_actors": True},
            )
        }
        self.assertIn("policy_autonomy_tier_exceeded", tier_codes)
        self.assertIn("policy_fixture_actor_forbidden", tier_codes)

        cls_codes = {
            f.code for f in cgp.check_governance_profiles(
                dg_recs,
                policy={"allowed_classifications": ["public"], "allowed_domains": ["general_software"]},
            )
        }
        self.assertIn("policy_classification_violation", cls_codes)
        self.assertIn("policy_domain_violation", cls_codes)

        # 5. CLI --require-profile fails non-zero when required profile is missing
        cli_fail = subprocess.run(
            [
                sys.executable, "-I", str(REPO / "tools" / "check_governance_profiles.py"),
                "--as-of", "2026-12-20",
                "--require-profile", cgp.DATA_GOV_NS,
                str(REPO / "fixtures" / "synthetic" / "ai-system-run"),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(cli_fail.returncode, 1, cli_fail.stdout + cli_fail.stderr)


if __name__ == "__main__":
    unittest.main()
