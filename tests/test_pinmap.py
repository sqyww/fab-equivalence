"""Tests for deriving pin coordinates from an .eprj3 project."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from fab_equivalence.assembly import parse_cpl
from fab_equivalence.pinmap import (
    build_pin_map,
    calibration_report,
    component_positions,
    gerber_flash_sites,
    parse_pad_net_records,
    parse_pad_templates,
    write_pin_table,
)
from fab_equivalence.rebuild import load_netlist, load_pin_sites

ROOT = Path(__file__).resolve().parent.parent
BOARD = ROOT / "examples" / "breath555"
PROJECT = BOARD / "project" / "Breath555.eprj3"
PCB = BOARD / "project" / "pcb" / "PCB1.epcb2"
CPL = BOARD / "Breath555-PnP.csv"
GERBER = BOARD / "Breath555-Gerber.zip"
DERIVED = BOARD / "derived"


class SourceTests(unittest.TestCase):
    def test_pad_templates(self):
        templates = parse_pad_templates(PCB)
        self.assertEqual(len(templates), 31)
        self.assertEqual(sum(len(group) for group in templates.values()), 41)
        self.assertEqual(sum(1 for group in templates.values() if len(group) > 1), 10)

    def test_pad_net_records(self):
        records = parse_pad_net_records(PCB)
        self.assertEqual(len(records), 55)
        self.assertEqual(sum(1 for record in records if record.net), 46)
        self.assertEqual(len({record.net for record in records if record.net}), 10)

    def test_component_positions_match_cpl(self):
        positions = component_positions(PCB)
        self.assertEqual(len(positions), 14)
        cpl = {row.designator: (row.mid_x, row.mid_y) for row in parse_cpl(CPL)}
        for x, y in positions.values():
            self.assertTrue(
                any(abs(x - cx) < 0.01 and abs(y - cy) < 0.01 for cx, cy in cpl.values())
            )

    def test_gerber_flash_sites(self):
        sites = gerber_flash_sites(GERBER)
        self.assertEqual(len(sites), 61)
        self.assertEqual({site.layer for site in sites}, {"top", "bottom"})


class CalibrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pin_map = build_pin_map(PROJECT, CPL, GERBER)

    def test_every_pin_is_matched(self):
        self.assertEqual(len(self.pin_map.sites), 55)
        self.assertEqual(len(self.pin_map.netlist), 55)
        self.assertEqual(len(self.pin_map.residuals), 55)
        self.assertEqual(self.pin_map.warnings, [])

    def test_transform_is_identity(self):
        calibration = self.pin_map.calibration
        self.assertEqual(calibration["transform"], "identity")
        self.assertFalse(calibration["mirror"])
        self.assertEqual(calibration["rotation_deg"], 0.0)
        self.assertEqual(calibration["offset_mm"], [0.0, 0.0])
        self.assertEqual(calibration["pad_net_records"], 55)
        self.assertEqual(calibration["gerber_flash_count"], 61)

    def test_residuals_are_sub_micron(self):
        self.assertLess(self.pin_map.calibration["max_residual_mm"], 0.001)
        self.assertEqual(self.pin_map.calibration["residual_over_tolerance"], 0)

    def test_netlist_matches_eprj3_truth(self):
        nets = {net for net in self.pin_map.netlist.values() if net}
        self.assertEqual(
            nets,
            {
                "BAT", "CC1", "CC2", "DISCH", "GND", "LED_A",
                "OUT", "PROG", "THRES", "VBUS",
            },
        )
        self.assertEqual(sum(1 for net in self.pin_map.netlist.values() if net), 46)

    def test_calibration_report_has_input_hashes(self):
        report = calibration_report(self.pin_map, CPL)
        self.assertEqual(len(report["inputs"]["pcb"]["sha256"]), 64)
        self.assertEqual(len(report["inputs"]["cpl"]["sha256"]), 64)
        self.assertEqual(report["calibration"]["transform"], "identity")

    def test_derived_files_match_generator(self):
        """Committed reviewable artefacts must not drift from the generator."""
        self.assertEqual(
            json.loads((DERIVED / "pins.json").read_text(encoding="utf-8"))["pins"],
            [
                {
                    "designator": site.designator,
                    "pin": site.pin,
                    "x": round(site.x, 6),
                    "y": round(site.y, 6),
                    "layer": site.layer,
                }
                for site in self.pin_map.sites
            ],
        )
        self.assertEqual(load_netlist(DERIVED / "netlist.json"), self.pin_map.netlist)

    def test_write_pin_table_is_stable(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_pin_table(self.pin_map, root / "pins.json", root / "netlist.json")
            write_pin_table(self.pin_map, root / "pins2.json", root / "netlist2.json")
            self.assertEqual(
                (root / "pins.json").read_bytes(), (root / "pins2.json").read_bytes()
            )
            self.assertEqual(
                (root / "netlist.json").read_bytes(), (root / "netlist2.json").read_bytes()
            )
            self.assertEqual(len(load_pin_sites(root / "pins.json")), 55)


if __name__ == "__main__":
    unittest.main()
