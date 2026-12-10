import unittest

from fab_equivalence.excellon import parse_drill_archive, parse_drill_bytes


SYNTHETIC = """;TYPE=PLATED
M48
METRIC,LZ,0000.00000
T01C0.60000
T02C0.80000
%
G05
G90
T01
X10.0Y-20.0
T02
X30.0Y-40.0G85X32.0Y-40.0
M30
"""

NON_PLATED = """;TYPE=NON_PLATED
M48
METRIC,LZ,0000.00000
T01C1.00000
%
G90
T01
X1.5Y-2.5
M30
"""


class ExcellonTests(unittest.TestCase):
    def test_round_and_slot_holes(self):
        result = parse_drill_bytes(SYNTHETIC)
        self.assertEqual(result.unit, "mm")
        self.assertTrue(result.plated)
        self.assertEqual(result.tools, {1: 0.6, 2: 0.8})
        self.assertEqual(len(result.holes), 2)
        self.assertEqual(result.holes[0].kind, "round")
        self.assertEqual((result.holes[0].x, result.holes[0].y), (10.0, -20.0))
        self.assertEqual(result.holes[0].diameter, 0.6)
        self.assertEqual(result.holes[1].kind, "slot")
        self.assertEqual(result.holes[1].slot_end, (32.0, -40.0))
        self.assertEqual(result.holes[1].diameter, 0.8)

    def test_non_plated_file(self):
        result = parse_drill_bytes(NON_PLATED)
        self.assertFalse(result.plated)
        self.assertEqual(len(result.holes), 1)
        self.assertFalse(result.holes[0].plated)

    def test_real_archive_plated_vs_non_plated(self):
        from pathlib import Path

        fixture = Path(__file__).resolve().parents[1] / "examples/breath555/Breath555-Gerber.zip"
        files = parse_drill_archive(fixture)
        self.assertEqual(len(files), 2)
        by_source = {f.source: f for f in files}
        pth = by_source["Drill_PTH_Through.DRL"]
        npth = by_source["Drill_NPTH_Through.DRL"]
        self.assertTrue(pth.plated)
        self.assertFalse(npth.plated)
        self.assertEqual(len(pth.holes), 6)
        self.assertEqual(len(npth.holes), 2)
        self.assertEqual(sum(1 for h in pth.holes if h.kind == "slot"), 6)
        self.assertEqual(sum(1 for h in npth.holes if h.kind == "round"), 2)


if __name__ == "__main__":
    unittest.main()
