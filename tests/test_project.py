import unittest
from pathlib import Path

from fab_equivalence.assembly import parse_cpl
from fab_equivalence.project import map_designators, parse_eprj3, parse_epcb


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "examples" / "breath555"


class ProjectTruthTests(unittest.TestCase):
    def setUp(self):
        self.cpl = parse_cpl(FIXTURE / "Breath555-PnP.csv")
        self.truth = map_designators(
            parse_eprj3(FIXTURE / "project" / "Breath555.eprj3"), self.cpl
        )

    def test_native_netlist_truth_counts(self):
        self.assertEqual(len(self.truth.components), 14)
        self.assertEqual(len(self.truth.pins), 55)
        self.assertEqual(len(self.truth.connected_pins), 46)
        self.assertEqual(len(self.truth.no_connect_pins), 9)
        self.assertEqual(len(self.truth.nets), 10)
        self.assertEqual(len(self.truth.component_map), 14)
        self.assertEqual(self.truth.warnings, [])

    def test_every_pin_has_a_designator(self):
        self.assertTrue(all(pin.designator for pin in self.truth.pins))
        keys = {pin.key for pin in self.truth.pins}
        self.assertEqual(len(keys), 55)

    def test_expected_nets_are_present(self):
        self.assertEqual(
            self.truth.nets,
            ["BAT", "CC1", "CC2", "DISCH", "GND", "LED_A", "OUT", "PROG", "THRES", "VBUS"],
        )

    def test_same_net_pairs_are_nonempty_and_finite(self):
        pairs = self.truth.same_net_pairs
        self.assertGreater(len(pairs), 0)
        # 46 connected pins across 10 nets; all pairs must be sorted 2-tuples
        self.assertTrue(all(len(pair) == 2 and pair[0] < pair[1] for pair in pairs))

    def test_epcb_direct_parse_matches_manifest_parse(self):
        direct = parse_epcb(FIXTURE / "project" / "pcb" / "PCB1.epcb2")
        self.assertEqual(len(direct.pins), len(self.truth.pins))
        self.assertEqual(len(direct.components), len(self.truth.components))


if __name__ == "__main__":
    unittest.main()
