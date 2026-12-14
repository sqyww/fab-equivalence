"""End-to-end check on a real EDA project with a deliberately incomplete package.

The 555 board's exported copper is pad-only (no traces). Feeding it through the
full pipeline is a real-project negative control: the checker must refuse to
call it equivalent, must not invent any false connection, and must separate
known tool capability limits from genuine package defects.
"""

from __future__ import annotations

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

from fab_equivalence.cli import main
from fab_equivalence.pinmap import build_pin_map
from fab_equivalence.rebuild import check_equivalence, dumps_report

ROOT = Path(__file__).resolve().parent.parent
BOARD = ROOT / "examples" / "breath555"
PROJECT = BOARD / "project" / "Breath555.eprj3"
CPL = BOARD / "Breath555-PnP.csv"
GERBER = BOARD / "Breath555-Gerber.zip"
REPORT = ROOT / "reports" / "real-board-equivalence.json"


def _report() -> dict:
    pin_map = build_pin_map(PROJECT, CPL, GERBER)
    return check_equivalence(
        GERBER,
        sites=pin_map.sites,
        truth=pin_map.netlist,
        pin_source={"project": str(PROJECT), "cpl": str(CPL)},
        calibration=pin_map.calibration,
    )


class RealBoardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = _report()

    def test_pad_only_package_is_not_equivalent(self):
        self.assertFalse(self.report["summary"]["equivalent"])
        self.assertEqual(self.report["truth"]["same_net_pair_count"], 181)
        self.assertEqual(self.report["rebuild"]["same_net_pair_count"], 0)

    def test_all_missing_connections_are_reported(self):
        kinds = [diff["type"] for diff in self.report["differences"]]
        self.assertEqual(kinds.count("open_circuit"), 181)
        self.assertEqual(self.report["summary"]["difference_count"], 185)

    def test_no_false_connections(self):
        # precision=1.0: the pad-only package produces no invented same-net pair.
        self.assertEqual(self.report["comparison"]["precision"], 1.0)
        self.assertEqual(self.report["comparison"]["false_positive"], 0)
        self.assertEqual(self.report["comparison"]["false_negative"], 181)

    def test_unsupported_geometry_is_separated_from_real_defects(self):
        rebuild = self.report["rebuild"]
        unsupported = rebuild["unsupported_pad_geometries"]
        self.assertEqual(len(unsupported), 4)
        self.assertEqual(self.report["summary"]["unsupported_pad_geometry_count"], 4)
        # All four floating pins are explained by an unsupported aperture, so
        # there is no unexplained missing pad.
        self.assertEqual(sorted(rebuild["floating_pins"]), sorted(unsupported))
        self.assertTrue(
            any("unsupported aperture" in warning for warning in self.report["geometry"]["unsupported_construct_warnings"])
        )

    def test_calibration_is_embedded(self):
        self.assertEqual(self.report["calibration"]["transform"], "identity")
        self.assertLess(self.report["calibration"]["max_residual_mm"], 0.001)
        self.assertEqual(self.report["inputs"]["pins"]["source"], "eprj3")

    def test_in_memory_input_without_pin_source(self):
        # Regression: in-memory sites/truth must not require file paths.
        pin_map = build_pin_map(PROJECT, CPL, GERBER)
        report = check_equivalence(GERBER, sites=pin_map.sites, truth=pin_map.netlist)
        self.assertEqual(report["inputs"]["pins"], {"source": "in-memory"})
        self.assertEqual(report["inputs"]["netlist"], {"source": "in-memory"})
        self.assertFalse(report["summary"]["equivalent"])

    def test_committed_report_is_reproducible(self):
        pin_map = build_pin_map(PROJECT, CPL, GERBER)
        regenerated = check_equivalence(
            GERBER,
            sites=pin_map.sites,
            truth=pin_map.netlist,
            pin_source={
                "project": {"path": PROJECT.name, "sha256": "x" * 64},
                "cpl": {"path": CPL.name, "sha256": "y" * 64},
                "pcb": {"path": "PCB1.epcb2", "sha256": "z" * 64},
            },
            calibration=pin_map.calibration,
        )
        # The committed report uses real hashes; compare everything else.
        self.assertEqual(
            {k: v for k, v in regenerated.items() if k != "inputs"},
            {k: v for k, v in json.loads(REPORT.read_text(encoding="utf-8")).items() if k != "inputs"},
        )


class CliTests(unittest.TestCase):
    def test_project_mode_exit_codes(self):
        base = [
            "check-equivalence",
            str(GERBER),
            "--project",
            str(PROJECT),
            "--cpl",
            str(CPL),
        ]
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(base), 0)
            self.assertEqual(main(base + ["--require-clean"]), 1)

    def test_project_requires_cpl(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["check-equivalence", str(GERBER), "--project", str(PROJECT)])
        self.assertEqual(code, 2)
        self.assertIn("--cpl is required", out.getvalue())

    def test_missing_both_input_modes(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["check-equivalence", str(GERBER)])
        self.assertEqual(code, 2)

    def test_make_pins_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            out = io.StringIO()
            with redirect_stdout(out):
                code = main(
                    [
                        "make-pins",
                        str(PROJECT),
                        "--cpl",
                        str(CPL),
                        "--gerber",
                        str(GERBER),
                        "--output-dir",
                        temp,
                    ]
                )
            self.assertEqual(code, 0)
            self.assertIn("55 pin(s)", out.getvalue())
            for name in ("pins.json", "netlist.json", "calibration.json"):
                self.assertTrue((Path(temp) / name).exists(), name)


if __name__ == "__main__":
    unittest.main()
