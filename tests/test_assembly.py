import unittest
from pathlib import Path

from fab_equivalence.assembly import BOMRow, CPLRow, compare_designators, parse_bom, parse_cpl


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "examples" / "breath555"


class AssemblyTests(unittest.TestCase):
    def test_real_cpl_and_bom_designator_sets_match(self):
        cpl = parse_cpl(FIXTURE / "Breath555-PnP.csv")
        bom = parse_bom(FIXTURE / "Breath555-BOM.xlsx")
        self.assertEqual(len(cpl), 14)
        result = compare_designators(cpl, bom)
        self.assertTrue(result.ok)
        self.assertEqual(len(result.cpl_designators), 14)
        self.assertEqual(len(result.bom_designators), 14)
        self.assertEqual(result.differences, [])

    def test_cpl_fields_are_parsed(self):
        cpl = parse_cpl(FIXTURE / "Breath555-PnP.csv")
        by_ref = {row.designator: row for row in cpl}
        self.assertAlmostEqual(by_ref["BT1"].mid_x, 35.291, places=3)
        self.assertAlmostEqual(by_ref["BT1"].mid_y, -19.854, places=3)
        self.assertEqual(by_ref["J1"].pins, 16)
        self.assertEqual(by_ref["U2"].pins, 8)
        self.assertEqual(sum(row.pins for row in cpl), 55)

    def test_bom_expands_grouped_designators(self):
        bom = parse_bom(FIXTURE / "Breath555-BOM.xlsx")
        grouped = [row for row in bom if len(row.designators) > 1]
        self.assertTrue(grouped)
        self.assertTrue(all(row.quantity == len(row.designators) for row in bom))

    def test_injected_designator_typo_is_detected(self):
        cpl = parse_cpl(FIXTURE / "Breath555-PnP.csv")
        bom = parse_bom(FIXTURE / "Breath555-BOM.xlsx")
        cpl[3].designator = "CX_TYPO"
        result = compare_designators(cpl, bom)
        self.assertFalse(result.ok)
        self.assertIn("CX_TYPO", result.missing_in_bom)
        self.assertIn("C3", result.extra_in_bom)

    def test_duplicate_bom_designator_is_detected(self):
        cpl = [
            CPLRow("R1", "", "", 0, 0, 0, 0, 2, "T", 0, "Yes"),
            CPLRow("R2", "", "", 0, 0, 0, 0, 2, "T", 0, "Yes"),
        ]
        bom = [
            BOMRow(1, "", ["R1"], "", "", "", ""),
            BOMRow(1, "", ["R1"], "", "", "", ""),
        ]
        result = compare_designators(cpl, bom)
        self.assertFalse(result.ok)
        self.assertIn("R2", result.missing_in_bom)
        self.assertEqual(result.duplicate_designators, ["R1"])

    def test_quantity_mismatch_is_detected(self):
        cpl = [CPLRow("R1", "", "", 0, 0, 0, 0, 2, "T", 0, "Yes")]
        bom = [BOMRow(3, "", ["R1"], "", "", "", "")]
        result = compare_designators(cpl, bom)
        self.assertFalse(result.ok)
        self.assertEqual(len(result.quantity_mismatches), 1)


if __name__ == "__main__":
    unittest.main()
