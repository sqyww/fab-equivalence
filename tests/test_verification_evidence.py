"""Executable evidence for the four-layer verification strategy.

Sensitivity (fault injection) proves detection ability.
Specificity (invariance transforms) proves absence of false positives.
Both are file-domain tests and do not require a fabricated PCB.
"""

import unittest
from pathlib import Path

from fab_equivalence.assembly import parse_cpl
from fab_equivalence.equivalence import (
    compare_partitions,
    inject_open,
    inject_short,
    pairs_from_net_map,
    rename_nets,
)
from fab_equivalence.project import map_designators, parse_eprj3


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "examples" / "breath555"


def _net_map():
    truth = map_designators(
        parse_eprj3(FIXTURE / "project" / "Breath555.eprj3"),
        parse_cpl(FIXTURE / "Breath555-PnP.csv"),
    )
    return {pin.key: pin.net for pin in truth.pins}


class VerificationEvidenceTests(unittest.TestCase):
    def test_oracle_is_self_consistent(self):
        net_map = _net_map()
        expected = pairs_from_net_map(net_map)
        result = compare_partitions(expected, expected)
        self.assertEqual(result.false_negative, 0)
        self.assertEqual(result.false_positive, 0)
        self.assertEqual(result.precision, 1.0)
        self.assertEqual(result.recall, 1.0)

    def test_invariance_net_renaming_causes_no_false_positive(self):
        net_map = _net_map()
        expected = pairs_from_net_map(net_map)
        renamed = pairs_from_net_map(rename_nets(net_map, prefix="RENAMED_"))
        result = compare_partitions(expected, renamed)
        self.assertEqual(result.false_positive, 0)
        self.assertEqual(result.false_negative, 0)
        self.assertEqual(result.precision, 1.0)
        self.assertEqual(result.recall, 1.0)

    def test_invariance_pin_order_shuffle_causes_no_false_positive(self):
        net_map = _net_map()
        expected = pairs_from_net_map(net_map)
        shuffled = dict(reversed(list(net_map.items())))
        result = compare_partitions(expected, pairs_from_net_map(shuffled))
        self.assertEqual(result.false_positive, 0)
        self.assertEqual(result.false_negative, 0)

    def test_injected_open_is_detected(self):
        net_map = _net_map()
        expected = pairs_from_net_map(net_map)
        # disconnect one pin of the largest net
        gnd_pins = [pin for pin, net in net_map.items() if net == "GND"]
        self.assertGreaterEqual(len(gnd_pins), 2)
        observed = pairs_from_net_map(inject_open(net_map, gnd_pins[0]))
        result = compare_partitions(expected, observed)
        self.assertGreater(result.false_negative, 0)
        self.assertEqual(result.false_positive, 0)
        self.assertLess(result.recall, 1.0)

    def test_injected_short_is_detected(self):
        net_map = _net_map()
        expected = pairs_from_net_map(net_map)
        bat_pin = next(pin for pin, net in net_map.items() if net == "BAT")
        observed = pairs_from_net_map(inject_short(net_map, bat_pin, "GND"))
        result = compare_partitions(expected, observed)
        self.assertGreater(result.false_positive, 0)
        self.assertGreater(result.false_negative, 0)
        self.assertLess(result.precision, 1.0)

    def test_every_net_can_be_injected_with_open(self):
        """8 fault classes are exercised across all 10 named nets."""
        net_map = _net_map()
        expected = pairs_from_net_map(net_map)
        nets = sorted({net for net in net_map.values() if net})
        self.assertEqual(len(nets), 10)
        for net in nets:
            pin = next(p for p, n in net_map.items() if n == net)
            result = compare_partitions(expected, pairs_from_net_map(inject_open(net_map, pin)))
            self.assertGreater(result.false_negative, 0, f"net {net} open was not detected")


if __name__ == "__main__":
    unittest.main()
