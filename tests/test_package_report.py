import unittest
from pathlib import Path

from fab_equivalence.report import probe_package


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "examples" / "breath555"


class PackageReportTests(unittest.TestCase):
    def test_real_package_is_self_consistent(self):
        report = probe_package(
            FIXTURE / "Breath555-Gerber.zip",
            FIXTURE / "Breath555-PnP.csv",
            FIXTURE / "Breath555-BOM.xlsx",
            FIXTURE / "project" / "Breath555.eprj3",
        )
        self.assertTrue(report["summary"]["ok"])
        self.assertEqual(report["summary"]["difference_count"], 0)
        self.assertEqual(report["drills"]["total_holes"], 8)
        self.assertEqual(report["drills"]["plated_holes"], 6)
        self.assertEqual(report["drills"]["non_plated_holes"], 2)
        self.assertEqual(report["truth"]["connected_pin_count"], 46)
        self.assertEqual(report["truth"]["net_count"], 10)
        self.assertEqual(len(report["pin_net_table"]), 55)
        self.assertEqual(len(report["inputs"]), 4)
        self.assertTrue(all(64 == len(item["sha256"]) for item in report["inputs"].values()))

    def test_report_is_deterministic(self):
        kwargs = dict(
            gerber_zip=FIXTURE / "Breath555-Gerber.zip",
            pnp=FIXTURE / "Breath555-PnP.csv",
            bom=FIXTURE / "Breath555-BOM.xlsx",
            project=FIXTURE / "project" / "Breath555.eprj3",
        )
        self.assertEqual(probe_package(**kwargs), probe_package(**kwargs))


if __name__ == "__main__":
    unittest.main()
