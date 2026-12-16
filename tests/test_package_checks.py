"""Evidence for package sanity checks: layers, rotation basis, drill alignment.

Each check is exercised on the real 555 package (must pass, zero differences)
and with a targeted fault injected into the package, CPL or drill file (must
be reported with the right difference type).
"""

from __future__ import annotations

from pathlib import Path
import tempfile
import types
import unittest
import zipfile

from fab_equivalence.excellon import Hole
from fab_equivalence.package_checks import (
    check_drill_alignment,
    check_layers,
    check_rotation_basis,
    classify_layer,
    drill_differences,
    layer_differences,
    rotation_differences,
)
from fab_equivalence.project import ProjectTruth
from fab_equivalence.report import probe_package

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURE = REPO_ROOT / "examples" / "breath555"


def _probe(zip_path: Path, pnp: Path | None = None):
    return probe_package(
        zip_path,
        pnp or (FIXTURE / "Breath555-PnP.csv"),
        FIXTURE / "Breath555-BOM.xlsx",
        FIXTURE / "project" / "Breath555.eprj3",
    )


class LayerTests(unittest.TestCase):
    def test_classification(self):
        self.assertEqual(classify_layer("Gerber_TopLayer.GTL"), "top_copper")
        self.assertEqual(classify_layer("Gerber_BottomLayer.GBL"), "bottom_copper")
        self.assertEqual(classify_layer("Gerber_BoardOutlineLayer.GKO"), "board_outline")
        self.assertEqual(classify_layer("Drill_PTH_Through.DRL"), "drill")
        self.assertEqual(classify_layer("Gerber_TopSolderMaskLayer.GTS"), "top_soldermask")
        self.assertEqual(classify_layer("PCB下单必读.txt"), "other")

    def test_real_package_layers_complete(self):
        with zipfile.ZipFile(FIXTURE / "Breath555-Gerber.zip") as archive:
            inventory = check_layers(archive.namelist())
        self.assertTrue(inventory["ok"])
        self.assertEqual(inventory["required_missing"], [])
        self.assertEqual(inventory["optional_missing"], ["bottom_paste"])
        self.assertEqual(layer_differences(inventory), [])

    def test_missing_required_layer_flagged(self):
        inventory = check_layers(["Gerber_TopLayer.GTL", "Drill_PTH_Through.DRL"])
        self.assertFalse(inventory["ok"])
        self.assertEqual(inventory["required_missing"], ["bottom_copper", "board_outline"])
        diffs = layer_differences(inventory)
        self.assertEqual([d["type"] for d in diffs], ["missing_layer", "missing_layer"])
        self.assertEqual({d["layer_role"] for d in diffs}, {"bottom_copper", "board_outline"})


class RotationTests(unittest.TestCase):
    def _truth(self, angles: dict[str, float]) -> ProjectTruth:
        truth = ProjectTruth(project_path="t.eprj3")
        for uuid, angle in angles.items():
            truth.components[uuid] = (0.0, 0.0)
            truth.component_angles[uuid] = angle
            truth.component_map[uuid] = f"P{uuid}"
        return truth

    def _rows(self, mapping: dict[str, float]):
        return [types.SimpleNamespace(designator=f"P{uuid}", rotation=rot) for uuid, rot in mapping.items()]

    def test_zero_angles_consistent(self):
        truth = self._truth({"a": 0.0, "b": 0.0})
        basis = check_rotation_basis(self._rows({"a": 0.0, "b": 0.0}), truth)
        self.assertTrue(basis["ok"])
        self.assertEqual(basis["offset_deg"], 0.0)
        self.assertEqual(rotation_differences(basis), [])

    def test_global_offset_is_basis_not_outlier(self):
        truth = self._truth({"a": 0.0, "b": 90.0, "c": 180.0})
        basis = check_rotation_basis(self._rows({"a": 90.0, "b": 180.0, "c": 270.0}), truth)
        self.assertEqual(basis["offset_deg"], 90.0)
        self.assertFalse(basis["basis_consistent"])
        self.assertEqual(basis["outliers"], [])
        self.assertFalse(basis["ok"])
        diffs = rotation_differences(basis)
        self.assertEqual([d["type"] for d in diffs], ["rotation_basis_offset"])
        self.assertEqual(diffs[0]["offset_deg"], 90.0)

    def test_single_part_outlier(self):
        truth = self._truth({"a": 0.0, "b": 0.0, "c": 0.0})
        basis = check_rotation_basis(self._rows({"a": 0.0, "b": 90.0, "c": 0.0}), truth)
        self.assertEqual(basis["offset_deg"], 0.0)
        self.assertEqual([o["designator"] for o in basis["outliers"]], ["Pb"])
        diffs = rotation_differences(basis)
        self.assertEqual([d["type"] for d in diffs], ["rotation_mismatch"])
        self.assertEqual(diffs[0]["designator"], "Pb")

    def test_angle_normalisation_around_wrap(self):
        truth = self._truth({"a": 270.0, "b": 0.0})
        basis = check_rotation_basis(self._rows({"a": -90.0, "b": 0.0}), truth)
        self.assertTrue(basis["ok"], basis)
        self.assertEqual(basis["offset_deg"], 0.0)

    def test_no_pairs_unverifiable(self):
        basis = check_rotation_basis([], ProjectTruth(project_path="x"))
        self.assertFalse(basis["ok"])
        self.assertEqual([d["type"] for d in rotation_differences(basis)], ["rotation_unverifiable"])


class DrillAlignmentTests(unittest.TestCase):
    def test_hole_on_pad_passes_and_off_pad_fails(self):
        flashes = [(0.0, 0.0, "top"), (10.0, 0.0, "top")]
        good = [Hole(x=0.2, y=0.0, diameter=0.6, plated=True, tool=1, kind="round")]
        bad = [Hole(x=5.0, y=5.0, diameter=0.6, plated=True, tool=1, kind="round")]
        ok = check_drill_alignment(good, flashes)
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["plated_holes_checked"], 1)
        self.assertEqual(ok["max_nearest_flash_mm"], 0.2)
        failed = check_drill_alignment(bad, flashes)
        self.assertFalse(failed["ok"])
        self.assertEqual(failed["off_pad"], 1)
        diffs = drill_differences(failed)
        self.assertEqual([d["type"] for d in diffs], ["drill_off_pad"])
        self.assertGreater(diffs[0]["nearest_flash_mm"], 6.0)

    def test_slot_checks_both_endpoints(self):
        # Centre is near a pad but the slot end is 8 mm away: every point of a
        # plated slot needs a pad, so the far endpoint must trip the check.
        flashes = [(0.0, 0.0, "top")]
        slot = Hole(x=0.2, y=0.0, diameter=0.6, plated=True, tool=1, kind="slot", slot_end=(8.0, 0.0))
        result = check_drill_alignment([slot], flashes)
        self.assertFalse(result["ok"])
        self.assertEqual(result["holes"][0]["nearest_flash_mm"], 8.0)
        self.assertEqual(result["off_pad"], 1)

    def test_npth_ignored_and_empty_is_not_applicable(self):
        flashes = [(0.0, 0.0, "top")]
        npth = [Hole(x=50.0, y=50.0, diameter=3.0, plated=False, tool=2, kind="round")]
        result = check_drill_alignment(npth, flashes)
        self.assertEqual(result["plated_holes_checked"], 0)
        self.assertFalse(result["applicable"])
        self.assertTrue(result["ok"])
        self.assertEqual(drill_differences(result), [])


class PackageIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def _repack(self, drop: tuple[str, ...] = (), replacements: dict[str, bytes] | None = None) -> Path:
        replacements = replacements or {}
        target = self.root / "case.zip"
        with zipfile.ZipFile(FIXTURE / "Breath555-Gerber.zip") as src, zipfile.ZipFile(
            target, "w", zipfile.ZIP_DEFLATED
        ) as dst:
            for info in src.infolist():
                if info.filename in drop:
                    continue
                data = replacements.get(info.filename, src.read(info.filename))
                dst.writestr(info, data)
        return target

    def _pnp(self, mutate) -> Path:
        raw = (FIXTURE / "Breath555-PnP.csv").read_bytes().decode("utf-16")
        lines = raw.splitlines()
        header = lines[0].split("\t")
        rot_index = header.index("Rotation")
        rows = []
        for line in lines[1:]:
            parts = line.split("\t")
            if len(parts) == len(header):
                parts = mutate(parts, rot_index)
            rows.append("\t".join(parts))
        rows.insert(0, lines[0])
        target = self.root / "case-PnP.csv"
        target.write_bytes(("\r\n".join(rows) + "\r\n").encode("utf-16"))
        return target

    def test_real_package_passes_all_checks(self):
        report = _probe(FIXTURE / "Breath555-Gerber.zip")
        self.assertTrue(report["summary"]["ok"])
        self.assertTrue(report["summary"]["layers_ok"])
        self.assertTrue(report["summary"]["rotation_basis_ok"])
        self.assertTrue(report["summary"]["drill_alignment_ok"])
        self.assertEqual(report["rotation_basis"]["matched_parts"], 14)
        self.assertEqual(report["drill_alignment"]["plated_holes_checked"], 6)
        self.assertLessEqual(report["drill_alignment"]["max_nearest_flash_mm"], 1.2)

    def test_missing_bottom_copper_layer_is_reported(self):
        case = self._repack(drop=("Gerber_BottomLayer.GBL",))
        report = _probe(case)
        self.assertFalse(report["summary"]["ok"])
        self.assertFalse(report["summary"]["layers_ok"])
        kinds = [d["type"] for d in report["differences"]]
        self.assertIn("missing_layer", kinds)
        missing = [d for d in report["differences"] if d["type"] == "missing_layer"]
        self.assertEqual([d["layer_role"] for d in missing], ["bottom_copper"])

    def test_global_rotation_offset_in_cpl_is_reported(self):
        def rotate_all(parts, idx):
            parts[idx] = f'"{float(parts[idx].strip(chr(34))) + 90:g}"'
            return parts

        pnp = self._pnp(rotate_all)
        report = _probe(FIXTURE / "Breath555-Gerber.zip", pnp=pnp)
        self.assertFalse(report["summary"]["ok"])
        self.assertFalse(report["summary"]["rotation_basis_ok"])
        self.assertEqual(report["rotation_basis"]["offset_deg"], 90.0)
        kinds = [d["type"] for d in report["differences"]]
        self.assertEqual(kinds, ["rotation_basis_offset"])

    def test_single_part_rotation_outlier_is_reported(self):
        def mutate(parts, idx):
            if parts[0].strip('"') == "BT1":
                parts[idx] = '"90"'
            return parts

        pnp = self._pnp(mutate)
        report = _probe(FIXTURE / "Breath555-Gerber.zip", pnp=pnp)
        self.assertFalse(report["summary"]["ok"])
        self.assertFalse(report["summary"]["rotation_basis_ok"])
        kinds = [d["type"] for d in report["differences"]]
        self.assertEqual(kinds, ["rotation_mismatch"])
        self.assertEqual(report["differences"][0]["designator"], "BT1")

    def test_displaced_plated_slot_is_reported(self):
        with zipfile.ZipFile(FIXTURE / "Breath555-Gerber.zip") as src:
            drill = src.read("Drill_PTH_Through.DRL").decode("utf-8")
        moved = drill.replace(
            "X36.09114Y-16.75438G85X34.49114Y-16.75438",
            "X52.00000Y-16.75438G85X50.40000Y-16.75438",
        )
        self.assertNotEqual(drill, moved)
        case = self._repack(replacements={"Drill_PTH_Through.DRL": moved.encode("utf-8")})
        report = _probe(case)
        self.assertFalse(report["summary"]["ok"])
        self.assertFalse(report["summary"]["drill_alignment_ok"])
        kinds = [d["type"] for d in report["differences"]]
        self.assertEqual(kinds, ["drill_off_pad"])
        self.assertEqual(report["drill_alignment"]["off_pad"], 1)
        self.assertEqual(report["drill_alignment"]["aligned"], 5)


if __name__ == "__main__":
    unittest.main()
