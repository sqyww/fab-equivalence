"""Cross-domain equivalence positive control on a real routed .eprj3 project.

Unlike the 555 package (pad-only export), this project was created and routed
with the EasyEDA Pro CLI and exported by the same EDA, so the fabrication
package and the native netlist are known to be the same design version. The
verdict must be equivalent; cutting one trace must produce a single open.
"""

from __future__ import annotations

import json
from pathlib import Path
import unittest

from fab_equivalence.pinmap import build_pin_map
from fab_equivalence.project import parse_eprj3
from fab_equivalence.realboards import mutate
from fab_equivalence.report import probe_package
from fab_equivalence.rebuild import check_equivalence

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE = REPO_ROOT / "examples" / "routed-positive"
PROJECT = SAMPLE / "project" / "FabGate Routed.eprj3"
GERBER = SAMPLE / "FabGateRouted-Gerber.zip"
CUT = SAMPLE / "FabGateRouted-Gerber-cut.zip"
PNP = SAMPLE / "FabGateRouted-PnP.csv"
BOM = SAMPLE / "FabGateRouted-BOM.xlsx"


class RoutedProjectTests(unittest.TestCase):
    def test_project_contents(self):
        truth = parse_eprj3(PROJECT)
        self.assertEqual(len(truth.components), 2)
        self.assertEqual(len(truth.pins), 4)
        self.assertEqual(len(truth.connected_pins), 4)
        self.assertEqual(sorted(truth.nets), ["NETA", "NETB"])
        self.assertEqual(len(truth.same_net_pairs), 2)
        self.assertEqual(truth.component_angles, {uuid: 0.0 for uuid in truth.components})

    def test_positive_control_is_equivalent(self):
        pin_map = build_pin_map(PROJECT, PNP, GERBER)
        self.assertEqual(len(pin_map.sites), 4)
        self.assertEqual(pin_map.calibration["matched_pins"], 4)
        self.assertEqual(pin_map.calibration["residual_over_tolerance"], 0)
        self.assertLessEqual(pin_map.calibration["max_residual_mm"], 0.001)
        result = check_equivalence(
            GERBER,
            pitch=0.05,
            sites=pin_map.sites,
            truth=pin_map.netlist,
            pin_source={"source": "eprj3"},
            calibration=pin_map.calibration,
        )
        self.assertTrue(result["summary"]["equivalent"])
        self.assertEqual(result["summary"]["difference_count"], 0)
        self.assertEqual(result["comparison"]["true_positive"], 2)
        self.assertEqual(result["comparison"]["false_positive"], 0)
        self.assertEqual(result["comparison"]["false_negative"], 0)
        self.assertEqual(result["rebuild"]["mapped_pin_count"], 4)
        self.assertEqual(result["rebuild"]["same_net_pair_count"], 2)
        top_index = result["geometry"]["layers"].index("top")
        self.assertGreater(result["geometry"]["copper_pixels"][top_index], 0)
        self.assertEqual(result["geometry"]["connected_components"][top_index], 2)

    def test_cut_trace_negative_is_detected(self):
        pin_map = build_pin_map(PROJECT, PNP, GERBER)
        result = check_equivalence(
            CUT,
            pitch=0.05,
            sites=pin_map.sites,
            truth=pin_map.netlist,
            pin_source={"source": "eprj3"},
            calibration=pin_map.calibration,
        )
        self.assertFalse(result["summary"]["equivalent"])
        self.assertEqual(result["summary"]["difference_count"], 1)
        diff = result["differences"][0]
        self.assertEqual(diff["type"], "open_circuit")
        self.assertEqual([p["pin"] for p in diff["pins"]], ["R1.1", "R2.1"])
        self.assertEqual(result["comparison"]["false_positive"], 0)
        self.assertEqual(result["comparison"]["true_positive"], 1)
        self.assertEqual(result["comparison"]["false_negative"], 1)

    def test_cut_sample_matches_deterministic_transform(self):
        self.assertEqual(CUT.read_bytes(), mutate(GERBER.read_bytes(), "cut_traces"))

    def test_package_is_self_consistent(self):
        report = probe_package(GERBER, PNP, BOM, PROJECT)
        self.assertTrue(report["summary"]["ok"], report["differences"])
        self.assertEqual(report["summary"]["difference_count"], 0)
        self.assertTrue(report["summary"]["layers_ok"])
        self.assertTrue(report["summary"]["rotation_basis_ok"])
        self.assertTrue(report["summary"]["drill_alignment_ok"])
        self.assertEqual(report["layer_inventory"]["required_missing"], [])
        self.assertFalse(report["layer_inventory"]["has_holes"])
        self.assertEqual(report["rotation_basis"]["matched_parts"], 2)
        self.assertEqual(report["truth"]["pin_count"], 4)
        self.assertEqual(report["truth"]["net_count"], 2)
        self.assertEqual(report["assembly"]["cpl_designator_count"], 2)

    def test_reports_match_repository_evidence(self):
        report = json.loads(
            (REPO_ROOT / "reports" / "routed-positive-equivalence.json").read_text(encoding="utf-8")
        )
        self.assertTrue(report["summary"]["equivalent"])
        self.assertEqual(report["summary"]["difference_count"], 0)
        neg = json.loads(
            (REPO_ROOT / "reports" / "routed-positive-negative.json").read_text(encoding="utf-8")
        )
        self.assertFalse(neg["summary"]["equivalent"])
        self.assertEqual(neg["differences"][0]["type"], "open_circuit")


if __name__ == "__main__":
    unittest.main()
