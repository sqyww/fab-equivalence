"""End-to-end verification of connectivity reconstruction.

These tests are the executable form of the validation argument: the truth comes
from an independent netlist, detection power comes from faults injected into
the fabrication files themselves, and specificity comes from invariance
transforms that must not change the verdict.
"""

from __future__ import annotations

from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from fab_equivalence.cli import main
from fab_equivalence.fixtures import (
    NETLIST,
    PINS,
    fixture_sources,
    make_gerber_zip,
    mutate,
    write_fixture,
)
from fab_equivalence.rebuild import (
    PinSite,
    check_equivalence,
    compare_to_truth,
    dumps_report,
    load_netlist,
    load_pin_sites,
    rebuild_partitions,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURE_DIR = REPO_ROOT / "examples" / "connectivity-fixture"


def _pin_sites(sources: dict[str, str]) -> list[PinSite]:
    return [
        PinSite(
            designator=row["designator"],
            pin=row["pin"],
            x=row["x"],
            y=row["y"],
            layer=row["layer"],
        )
        for row in json.loads(sources["pins.json"])["pins"]
    ]


class _FixtureCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.sources = fixture_sources()
        self.paths = write_fixture(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def _rebuild(self, sources: dict[str, str]):
        zip_path = self.root / "case.zip"
        zip_path.write_bytes(make_gerber_zip(sources))
        return rebuild_partitions(zip_path, _pin_sites(sources))

    def _verdict(self, sources: dict[str, str]) -> dict:
        return compare_to_truth(
            self._rebuild(sources), json.loads(sources["netlist.json"])["pin_net"]
        )


class FixtureDeterminismTests(_FixtureCase):
    def test_zip_bytes_are_stable(self):
        first = make_gerber_zip(self.sources)
        second = make_gerber_zip(fixture_sources())
        self.assertEqual(first, second)
        self.assertEqual(
            hashlib.sha256(first).hexdigest(), hashlib.sha256(second).hexdigest()
        )

    def test_generated_files_are_stable(self):
        again = fixture_sources()
        self.assertEqual(self.sources, again)

    def test_repository_fixture_matches_generator(self):
        """The committed fixture must not have been hand-edited."""
        if not (FIXTURE_DIR / "fixture-Gerber.zip").exists():
            self.skipTest("fixture files are not checked out")
        self.assertEqual(
            (FIXTURE_DIR / "fixture-Gerber.zip").read_bytes(),
            make_gerber_zip(self.sources),
        )
        self.assertEqual(
            (FIXTURE_DIR / "pins.json").read_text(encoding="utf-8"),
            self.sources["pins.json"],
        )
        self.assertEqual(
            (FIXTURE_DIR / "netlist.json").read_text(encoding="utf-8"),
            self.sources["netlist.json"],
        )


class ReconstructionTests(_FixtureCase):
    def test_rebuild_matches_native_netlist(self):
        result = self._rebuild(self.sources)
        verdict = compare_to_truth(result, dict(NETLIST))
        self.assertEqual(verdict["expected_pair_count"], 7)
        self.assertEqual(verdict["observed_pair_count"], 7)
        self.assertEqual(verdict["metrics"]["precision"], 1.0)
        self.assertEqual(verdict["metrics"]["recall"], 1.0)
        self.assertTrue(verdict["equivalent"])
        self.assertEqual(verdict["differences"], [])

    def test_geometry_summary(self):
        result = self._rebuild(self.sources)
        self.assertEqual(len(result.layer_roles), 2)
        self.assertEqual(result.plated_holes, 2)
        self.assertEqual(result.non_plated_holes, 1)
        self.assertEqual(result.floating_pins, [])
        self.assertEqual(result.island_count, 1)  # copper island with no pin
        self.assertEqual(result.partition_count, 5)
        self.assertEqual(result.warnings, [])

    def test_three_nets_are_separate_partitions(self):
        result = self._rebuild(self.sources)
        self.assertEqual(result.partitions["R1.1"], result.partitions["R2.1"])
        self.assertEqual(result.partitions["R1.2"], result.partitions["R4.1"])
        self.assertEqual(result.partitions["R2.2"], result.partitions["R4.2"])
        self.assertNotEqual(result.partitions["R1.1"], result.partitions["R1.2"])

    def test_coarse_pitch_keeps_the_verdict(self):
        zip_path = self.root / "coarse.zip"
        zip_path.write_bytes(make_gerber_zip(self.sources))
        for pitch in (0.05, 0.08, 0.10):
            result = rebuild_partitions(zip_path, _pin_sites(self.sources), pitch=pitch)
            verdict = compare_to_truth(result, dict(NETLIST))
            self.assertTrue(verdict["equivalent"], f"pitch={pitch}")


class DetectionTests(_FixtureCase):
    """Faults are injected into the Gerber/drill text, not into a netlist."""

    def test_cut_trace_is_detected_as_open(self):
        verdict = self._verdict(mutate(self.sources, "cut_trace"))
        self.assertFalse(verdict["equivalent"])
        self.assertAlmostEqual(verdict["metrics"]["recall"], 6 / 7, places=5)
        self.assertIn("open_circuit", {d["type"] for d in verdict["differences"]})

    def test_bridge_is_detected_as_short(self):
        verdict = self._verdict(mutate(self.sources, "bridge_nets"))
        self.assertFalse(verdict["equivalent"])
        self.assertEqual(verdict["metrics"]["precision"], 7 / 16)
        self.assertIn("short_circuit", {d["type"] for d in verdict["differences"]})

    def test_missing_via_is_detected(self):
        verdict = self._verdict(mutate(self.sources, "drop_via"))
        self.assertFalse(verdict["equivalent"])
        self.assertAlmostEqual(verdict["metrics"]["recall"], 6 / 7, places=5)

    def test_layer_misalignment_is_detected(self):
        sources = mutate(self.sources, "shift_layer")
        result = self._rebuild(sources)
        verdict = compare_to_truth(result, dict(NETLIST))
        self.assertFalse(verdict["equivalent"])
        self.assertTrue(result.floating_pins)
        self.assertIn("floating_pin", {d["type"] for d in verdict["differences"]})


class SpecificityTests(_FixtureCase):
    """Invariance transforms must not flip the verdict (false positives)."""

    def test_aperture_renumbering(self):
        verdict = self._verdict(mutate(self.sources, "renumber_apertures"))
        self.assertTrue(verdict["equivalent"])
        self.assertEqual(verdict["differences"], [])

    def test_drill_order_change(self):
        verdict = self._verdict(mutate(self.sources, "reorder_drill"))
        self.assertTrue(verdict["equivalent"])
        self.assertEqual(verdict["differences"], [])

    def test_board_translation(self):
        verdict = self._verdict(mutate(self.sources, "translate_board"))
        self.assertTrue(verdict["equivalent"])
        self.assertEqual(verdict["differences"], [])

    def test_all_invariance_transforms_zero_false_positives(self):
        total_fp = 0
        for name in ("renumber_apertures", "reorder_drill", "translate_board"):
            verdict = self._verdict(mutate(self.sources, name))
            total_fp += verdict["metrics"]["false_positive"]
        self.assertEqual(total_fp, 0)


class ReportAndCliTests(_FixtureCase):
    def test_report_is_reproducible(self):
        first = check_equivalence(
            self.paths["gerber_zip"], self.paths["pins.json"], self.paths["netlist.json"]
        )
        second = check_equivalence(
            self.paths["gerber_zip"], self.paths["pins.json"], self.paths["netlist.json"]
        )
        self.assertEqual(dumps_report(first), dumps_report(second))
        self.assertTrue(first["summary"]["equivalent"])

    def test_loaders_round_trip(self):
        self.assertEqual(len(load_pin_sites(self.paths["pins.json"])), len(PINS))
        self.assertEqual(load_netlist(self.paths["netlist.json"]), dict(NETLIST))

    def test_cli_clean_exit(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(
                [
                    "check-equivalence",
                    self.paths["gerber_zip"],
                    "--pins",
                    self.paths["pins.json"],
                    "--netlist",
                    self.paths["netlist.json"],
                    "--require-clean",
                ]
            )
        self.assertEqual(code, 0)
        self.assertIn("equivalent=True", out.getvalue())

    def test_cli_blocks_a_bad_package(self):
        bad = mutate(self.sources, "cut_trace")
        zip_path = self.root / "bad.zip"
        zip_path.write_bytes(make_gerber_zip(bad))
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(
                [
                    "check-equivalence",
                    str(zip_path),
                    "--pins",
                    self.paths["pins.json"],
                    "--netlist",
                    self.paths["netlist.json"],
                    "--require-clean",
                ]
            )
        self.assertEqual(code, 1)
        self.assertIn("equivalent=False", out.getvalue())
        self.assertIn("open_circuit", out.getvalue())

    def test_make_fixture_cli(self):
        target = self.root / "generated"
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["make-fixture", str(target)])
        self.assertEqual(code, 0)
        self.assertEqual((target / "fixture-Gerber.zip").read_bytes(), make_gerber_zip())


if __name__ == "__main__":
    unittest.main()
