import unittest
from pathlib import Path

from fab_equivalence.gerber import probe_gerber


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "examples" / "breath555" / "Breath555-Gerber.zip"


class Breath555ProbeTests(unittest.TestCase):
    def test_real_gerber_pad_flashes_are_identifiable(self):
        report = probe_gerber(FIXTURE)
        summary = report["summary"]
        self.assertEqual(summary["copper_layers"], 2)
        self.assertEqual(summary["flashes"], 61)
        self.assertEqual(summary["undefined_aperture_references"], 0)
        self.assertTrue(summary["pad_recognition_feasible"])
        by_source = {layer["source"]: layer for layer in report["layers"]}
        self.assertEqual(by_source["Gerber_TopLayer.GTL"]["counts"]["flashes"], 55)
        self.assertEqual(by_source["Gerber_BottomLayer.GBL"]["counts"]["flashes"], 6)

    def test_current_fixture_is_pad_only_and_is_not_connectivity_golden(self):
        report = probe_gerber(FIXTURE)
        summary = report["summary"]
        self.assertEqual(summary["draws"], 0)
        self.assertEqual(summary["regions"], 0)
        self.assertFalse(summary["connectivity_fixture_ready"])
        self.assertTrue(any("not yet a connectivity golden fixture" in note for note in report["notes"]))


if __name__ == "__main__":
    unittest.main()
