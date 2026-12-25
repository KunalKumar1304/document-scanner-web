"""Focused tests verifying final corrective activity: M1 (D7 validator), m1 (D3 sampler), m2 (env), m3 (cleanup).

Uses synthetic in-memory / tempdir data only. Zero real datasets accessed.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from evaluation.benchmarks import (
    capture_runtime_environment,
    select_midv500_smoke_subset,
    select_midv500_timing_subset,
    validate_licensing_evidence_file,
)
from evaluation.contracts import ContractValidationError
from evaluation.geometry import validation as geom_validation
from evaluation.tests.test_consolidated_capabilities import _make_synthetic_midv500_full_inventory

CLI_PATH = Path(__file__).resolve().parents[2] / "scripts" / "benchmark" / "run_benchmark.py"


def _base_evidence(sha_hex: str, *, status: str = "unverified", decision: str = "pending_determination") -> dict:
    return {
        "dataset_id": "midv500",
        "original_source_and_release": "Synthetic Release v1.0",
        "license_identifier": "SYNTHETIC-TEST-ONLY",
        "authoritative_supporting_evidence": "https://example.invalid/license",
        "attribution_and_citation_obligations": "Cite synthetic test dataset.",
        "modification_restrictions": "Synthetic test only.",
        "commercial_use_restrictions": "Unverified.",
        "redistribution_restrictions": "Do not redistribute.",
        "dataset_version_and_acquisition_details": "Generated locally in tempdir.",
        "access_date": "2026-12-25",
        "verification_status": status,
        "intended_operation_decision": decision,
        "sha256_integrity_manifest": {"asset.bin": sha_hex},
    }


class TestFinalCorrections(unittest.TestCase):
    # --- M1: Structured D7 licensing evidence validator ---
    def test_m1_missing_and_malformed_evidence_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "does_not_exist.json"
            r_miss = validate_licensing_evidence_file(missing)
            self.assertFalse(r_miss.structurally_valid)
            self.assertEqual(r_miss.errors[0].code, "LICENSING_EVIDENCE_MISSING")

            bad_json = Path(tmp) / "bad.json"
            bad_json.write_text("{broken json", encoding="utf-8")
            r_bad = validate_licensing_evidence_file(bad_json)
            self.assertFalse(r_bad.structurally_valid)
            self.assertEqual(r_bad.errors[0].code, "LICENSING_EVIDENCE_MALFORMED_JSON")

    def test_m1_incomplete_and_invalid_fields_rejected(self) -> None:
        valid_hex = "a" * 64
        with tempfile.TemporaryDirectory() as tmp:
            ev = _base_evidence(valid_hex)
            del ev["attribution_and_citation_obligations"]
            ev["access_date"] = "not-a-date"
            ev["verification_status"] = "magic_cleared"
            ev["intended_operation_decision"] = "maybe"
            ev["sha256_integrity_manifest"] = {"../escape.bin": "not_sha256"}
            p = Path(tmp) / "invalid.json"
            p.write_text(json.dumps(ev), encoding="utf-8")

            rep = validate_licensing_evidence_file(p)
            self.assertFalse(rep.structurally_valid)
            self.assertFalse(rep.permits_intended_operation)
            codes = {e.code for e in rep.errors}
            self.assertIn("LICENSING_MISSING_FIELD", codes)
            self.assertIn("LICENSING_INVALID_ACCESS_DATE", codes)
            self.assertIn("LICENSING_INVALID_STATUS", codes)
            self.assertIn("LICENSING_INVALID_OPERATION_DECISION", codes)
            self.assertIn("LICENSING_INVALID_SHA256", codes)

    def test_m1_hash_verification_and_traversal_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            asset = root / "asset.bin"
            asset.write_bytes(b"synthetic dataset payload")
            actual_hex = hashlib.sha256(b"synthetic dataset payload").hexdigest()
            wrong_hex = "0" * 64

            # Matching hash + unverified status => structurally valid, NOT permitted
            p_ok = root / "ev_ok.json"
            p_ok.write_text(json.dumps(_base_evidence(actual_hex, status="unverified")), encoding="utf-8")
            rep_ok = validate_licensing_evidence_file(p_ok, file_root=root)
            self.assertTrue(rep_ok.structurally_valid)
            self.assertEqual(rep_ok.files_hash_checked, 1)
            self.assertFalse(rep_ok.self_declared_independently_verified)
            self.assertFalse(rep_ok.permits_intended_operation)

            # Mismatched hash => rejected
            p_bad = root / "ev_bad_hash.json"
            p_bad.write_text(json.dumps(_base_evidence(wrong_hex, status="independently_verified", decision="permitted")), encoding="utf-8")
            rep_bad = validate_licensing_evidence_file(p_bad, file_root=root)
            self.assertFalse(rep_bad.structurally_valid)
            self.assertEqual(rep_bad.errors[0].code, "LICENSING_HASH_MISMATCH")

            # Path traversal => rejected
            ev_trav = _base_evidence(actual_hex)
            ev_trav["sha256_integrity_manifest"] = {"../outside.bin": actual_hex}
            p_trav = root / "ev_trav.json"
            p_trav.write_text(json.dumps(ev_trav), encoding="utf-8")
            rep_trav = validate_licensing_evidence_file(p_trav, file_root=root)
            self.assertFalse(rep_trav.structurally_valid)
            self.assertEqual(rep_trav.errors[0].code, "LICENSING_MANIFEST_PATH_TRAVERSAL")

    def test_m1_cli_enforces_evidence_and_keeps_real_runner_disabled(self) -> None:
        valid_hex = "b" * 64
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"

            # Old Boolean bypass flag must no longer exist
            p_old = subprocess.run(
                [sys.executable, str(CLI_PATH), "--mode", "real-dataset", "--output-dir", str(out_dir), "--licensing-cleared"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(p_old.returncode, 2)
            self.assertIn("unrecognized arguments", p_old.stderr)

            # No evidence file => D7_LICENSING_GATE_BLOCKED
            p_none = subprocess.run(
                [sys.executable, str(CLI_PATH), "--mode", "real-dataset", "--output-dir", str(out_dir)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(p_none.returncode, 2)
            self.assertEqual(json.loads(p_none.stderr)["error"]["code"], "D7_LICENSING_GATE_BLOCKED")

            # Structurally valid but unverified => D7_LICENSING_GATE_BLOCKED
            ev_unv = Path(tmp) / "ev_unv.json"
            ev_unv.write_text(json.dumps(_base_evidence(valid_hex, status="unverified", decision="pending_determination")), encoding="utf-8")
            p_unv = subprocess.run(
                [sys.executable, str(CLI_PATH), "--mode", "real-dataset", "--output-dir", str(out_dir), "--licensing-evidence", str(ev_unv)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(p_unv.returncode, 2)
            self.assertEqual(json.loads(p_unv.stderr)["error"]["code"], "D7_LICENSING_GATE_BLOCKED")

            # Invalid evidence => D7_LICENSING_EVIDENCE_INVALID
            ev_bad = Path(tmp) / "ev_bad.json"
            ev_bad.write_text("{}", encoding="utf-8")
            p_bad = subprocess.run(
                [sys.executable, str(CLI_PATH), "--mode", "real-dataset", "--output-dir", str(out_dir), "--licensing-evidence", str(ev_bad)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(p_bad.returncode, 2)
            self.assertEqual(json.loads(p_bad.stderr)["error"]["code"], "D7_LICENSING_EVIDENCE_INVALID")

            # Self-declared independently_verified + permitted => STILL hard-disabled!
            ev_perm = Path(tmp) / "ev_perm.json"
            ev_perm.write_text(json.dumps(_base_evidence(valid_hex, status="independently_verified", decision="permitted")), encoding="utf-8")
            p_perm = subprocess.run(
                [sys.executable, str(CLI_PATH), "--mode", "real-dataset", "--output-dir", str(out_dir), "--licensing-evidence", str(ev_perm)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(p_perm.returncode, 2)
            self.assertEqual(json.loads(p_perm.stderr)["error"]["code"], "REAL_DATASET_RUNNER_NOT_AUTHORIZED")

    # --- m1: Strengthened D3 timing sampler ---
    def test_m1_timing_sampler_expected_categories_clips_and_smoke_disjointness(self) -> None:
        # 50 categories × 8 clips × 2 frames = 800 frames (enough for 150 smoke + 500 disjoint timing)
        full = _make_synthetic_midv500_full_inventory(num_categories=50, clips_per_category=8, frames_per_clip=2)
        smoke = select_midv500_smoke_subset(full, seed=42)
        smoke_ids = {r.sample.sample_id for r in smoke.selected_records}

        timing_a = select_midv500_timing_subset(full, target_total=500, expected_categories=50, exclude_sample_ids=smoke_ids, min_distinct_clips_per_category=2, seed=99)
        timing_b = select_midv500_timing_subset(list(reversed(full)), target_total=500, expected_categories=50, exclude_sample_ids=smoke_ids, min_distinct_clips_per_category=2, seed=99)
        timing_ids = {r.sample.sample_id for r in timing_a.selected_records}

        self.assertEqual(len(timing_a.selected_records), 500)
        self.assertEqual(len(timing_a.category_counts), 50)
        self.assertTrue(all(v == 10 for v in timing_a.category_counts.values()))
        self.assertEqual(len(timing_ids & smoke_ids), 0)
        self.assertEqual(
            [r.sample.sample_id for r in timing_a.selected_records],
            [r.sample.sample_id for r in timing_b.selected_records],
        )

        # Missing expected categories fails explicitly
        few_cats = _make_synthetic_midv500_full_inventory(num_categories=49, clips_per_category=6, frames_per_clip=2)
        with self.assertRaises(ContractValidationError) as ctx_cat:
            select_midv500_timing_subset(few_cats, target_total=490, expected_categories=50)
        self.assertEqual(ctx_cat.exception.errors[0].code, "TIMING_CONSTRAINT_CONFLICT")

        # Insufficient distinct clip coverage fails explicitly
        with self.assertRaises(ContractValidationError) as ctx_clip:
            select_midv500_timing_subset(full, target_total=500, expected_categories=50, min_distinct_clips_per_category=20)
        self.assertEqual(ctx_clip.exception.errors[0].code, "TIMING_CONSTRAINT_CONFLICT")

    # --- m2: Runtime environment capture does NOT import torch unnecessarily ---
    def test_m2_env_capture_avoids_torch_import(self) -> None:
        code = (
            "import sys; "
            "from evaluation.benchmarks import capture_runtime_environment; "
            "env = capture_runtime_environment(); "
            "assert 'torch' not in sys.modules, 'torch must not be imported!'; "
            "assert env.opencv_version is not None; "
            "assert env.numpy_version is not None; "
            "assert env.pillow_version is not None; "
            "print('OK', env.opencv_version, env.numpy_version, env.pillow_version)"
        )
        proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertTrue(proc.stdout.startswith("OK "))

    # --- m3: Unused _on_segment removed without altering validation behavior ---
    def test_m3_unused_on_segment_removed(self) -> None:
        self.assertFalse(hasattr(geom_validation, "_on_segment"))
        ok = geom_validation.validate_quadrilateral([(0, 0), (10, 0), (10, 10), (0, 10)])
        self.assertTrue(ok.is_valid)
        bowtie = geom_validation.validate_quadrilateral([(0, 0), (10, 10), (10, 0), (0, 10)])
        self.assertFalse(bowtie.is_valid)


if __name__ == "__main__":
    unittest.main()
