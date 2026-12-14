"""Evidence for verification on real routed open-source boards."""

from __future__ import annotations

import json
from pathlib import Path
import unittest
from zipfile import ZipFile

from fab_equivalence.excellon import parse_drill_bytes
from fab_equivalence.gerber import _is_copper_layer, parse_gerber_bytes
from fab_equivalence.geometry import _bounds
from fab_equivalence.realboards import (
    BOARDS,
    BOARD_BY_KEY,
    FAULT_TRANSFORMS,
    INVARIANCE_TRANSFORMS,
    anchor_sites,
    fingerprint,
    mutate,
    sha256_bytes,
    verify_package,
)

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "oshwhub-boards" / "brushless-esc.zip"
REPORT = ROOT / "reports" / "real-boards.json"


class SourceTests(unittest.TestCase):
    def test_board_metadata_is_unique_and_complete(self):
        self.assertEqual(len(BOARDS), len(BOARD_BY_KEY))
        for board in BOARDS:
            self.assertTrue(board.project.startswith("https://oshwhub.com/"))
            self.assertTrue(board.url.startswith("https://image.lceda.cn/"))
            self.assertEqual(len(board.sha256), 64)
            self.assertIn(board.copper_layers, (2, 4))
            self.assertTrue(board.license)

    def test_offline_sample_matches_recorded_digest(self):
        self.assertTrue(SAMPLE.exists())
        board = BOARD_BY_KEY["brushless-esc"]
        self.assertEqual(board.license, "Public Domain")
        self.assertEqual(sha256_bytes(SAMPLE.read_bytes()), board.sha256)

    def test_committed_report_matches_source_metadata(self):
        if not REPORT.exists():
            self.skipTest("real-boards report not generated")
        report = json.loads(REPORT.read_text(encoding="utf-8"))
        keys = {row["source"]["key"] for row in report["boards"]}
        self.assertEqual(keys, set(BOARD_BY_KEY))
        for row in report["boards"]:
            if row["status"] == "verified":
                self.assertTrue(row["sha256_matches_record"])
        self.assertNotIn("day", report)


class DialectTests(unittest.TestCase):
    """Regression tests for the real EDA dialects these boards exposed."""

    def test_inch_gerber_is_normalised_to_millimetres(self):
        source = "%FSLAX36Y36*%\n%MOIN*%\n%ADD10C,0.0200*%\nG54D10*\nX1000000Y2000000D03*\nM02*\n"
        layer = parse_gerber_bytes(source, source="inch.gtl")
        self.assertEqual(layer.unit, "mm")
        self.assertEqual(layer.source_unit, "in")
        self.assertAlmostEqual(layer.flashes[0].x, 25.4)
        self.assertAlmostEqual(layer.flashes[0].y, 50.8)
        self.assertAlmostEqual(layer.apertures[10].params[0], 0.508)

    def test_excellon_file_format_decimals_and_inch_diameter(self):
        source = (
            "M48\nINCH,LZ\n;FILE_FORMAT=2:4\n;TYPE=PLATED\nT01C0.0260\n%\nG90\n"
            "T01\nX008888Y001942\nM30\n"
        )
        drill = parse_drill_bytes(source, source="inch.drl")
        self.assertEqual(drill.unit, "in")
        self.assertAlmostEqual(drill.holes[0].x, 0.8888 * 25.4)
        self.assertAlmostEqual(drill.holes[0].y, 0.1942 * 25.4)
        self.assertAlmostEqual(drill.holes[0].diameter, 0.026 * 25.4)

    def test_excellon_metric_mask_decimals(self):
        source = (
            "M48\nMETRIC,LZ,000.000\n;TYPE=PLATED\nT01C0.305\n%\nG90\n"
            "T01\nX066840Y030969\nM30\n"
        )
        drill = parse_drill_bytes(source, source="metric.drl")
        self.assertAlmostEqual(drill.holes[0].x, 66.840)
        self.assertAlmostEqual(drill.holes[0].y, 30.969)

    def test_macro_aperture_does_not_expand_bounds(self):
        source = (
            "%FSLAX36Y36*%\n%MOMM*%\n"
            "%ADD10MACRO1,0.8636,0.80772,2286.0*%\n"
            "%ADD11R,75.0X2.0*%\n"
            "G54D10*\nX35000000Y33000000D03*\n"
            "G54D11*\nX37000000Y99000000D03*\nM02*\n"
        )
        layer = parse_gerber_bytes(source, source="macro.gtl")
        bounds = _bounds([layer], [])
        self.assertLess(bounds[2] - bounds[0], 100.0)
        self.assertLess(bounds[3] - bounds[1], 105.0)


class RealBoardEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not SAMPLE.exists():
            raise unittest.SkipTest("offline sample not available")
        cls.data = SAMPLE.read_bytes()
        cls.baseline = fingerprint(cls.data, pitch=0.1)

    def test_anchors_are_deterministic_and_all_mapped(self):
        first = anchor_sites(self.data)
        second = anchor_sites(self.data)
        self.assertEqual(first, second)
        self.assertEqual(len(first), 60)
        self.assertEqual(self.baseline["mapped_anchors"], 60)
        self.assertEqual(self.baseline["floating_anchors"], 0)
        self.assertEqual(self.baseline["unsupported_anchors"], 0)
        self.assertGreater(self.baseline["same_domain_pairs"], 0)
        self.assertEqual(self.baseline["warning_count"], 0)

    def test_mutations_are_deterministic_and_change_the_archive(self):
        for transform in INVARIANCE_TRANSFORMS + FAULT_TRANSFORMS:
            with self.subTest(transform=transform):
                first = mutate(self.data, transform)
                second = mutate(self.data, transform)
                self.assertEqual(first, second)
                self.assertNotEqual(first, self.data)

    def test_invariance_transforms_do_not_change_fingerprint(self):
        for transform in INVARIANCE_TRANSFORMS:
            with self.subTest(transform=transform):
                observed = fingerprint(mutate(self.data, transform), pitch=0.1)
                self.assertEqual(observed["signature"], self.baseline["signature"])

    def test_injected_faults_change_fingerprint(self):
        for transform in FAULT_TRANSFORMS:
            with self.subTest(transform=transform):
                observed = fingerprint(mutate(self.data, transform), pitch=0.1)
                self.assertNotEqual(observed["signature"], self.baseline["signature"])

    def test_full_verification_is_clean(self):
        result = verify_package(SAMPLE, pitch=0.1)
        summary = result["summary"]
        self.assertEqual(summary["false_positives"], 0)
        self.assertEqual(summary["false_negatives"], 0)
        self.assertEqual(summary["invariance_pass"], 3)
        self.assertEqual(summary["faults_detected"], 3)


if __name__ == "__main__":
    unittest.main()
