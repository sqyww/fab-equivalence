"""Evidence for difference localisation: root-cause grouping and local views.

Localisation must be deterministic, name-independent (expected nets are
recovered from pin pairs, not net labels), and derived from the same raster as
the verdict. Views are checksummed SVG files, so byte stability is testable.
"""

from __future__ import annotations

from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

from fab_equivalence.cli import main
from fab_equivalence.localize import (
    annotate_report,
    build_localization,
    cluster_differences,
    dumps_report,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
BREATH = REPO_ROOT / "examples" / "breath555"
FIXTURE = REPO_ROOT / "examples" / "connectivity-fixture"
REAL_BOARD_REPORT = REPO_ROOT / "reports" / "real-board-equivalence.json"


def _pin(key: str, x: float = 10.0, y: float = 20.0, layer: str = "top") -> dict:
    return {"pin": key, "x": x, "y": y, "layer": layer}


def _pair(kind: str, left: str, right: str) -> dict:
    return {"type": kind, "pins": [_pin(left, 10.0, 20.0), _pin(right, 12.0, 20.0)]}


def _real_report() -> dict:
    return json.loads(REAL_BOARD_REPORT.read_text(encoding="utf-8"))


class ClusterTests(unittest.TestCase):
    def test_expected_nets_recovered_without_net_names(self):
        differences = [
            _pair("open_circuit", "U1.1", "U1.2"),
            _pair("open_circuit", "U1.2", "U1.3"),
            _pair("open_circuit", "R1.1", "R1.2"),
        ]
        clusters, assignment = cluster_differences(differences)
        self.assertEqual(len(clusters), 2)
        self.assertEqual(sorted(c.pin_count for c in clusters), [2, 3])
        self.assertEqual(sorted(assignment), [0, 1, 2])
        self.assertTrue(all(c.suggestion for c in clusters))
        self.assertTrue(all(c.kind == "open_circuit" for c in clusters))

    def test_shorts_grouped_by_observed_partition(self):
        partitions = {"U1.1": "L0:1", "U1.2": "L0:1", "R1.1": "L0:2", "R1.2": "L0:2"}
        differences = [
            _pair("short_circuit", "U1.1", "U1.2"),
            _pair("short_circuit", "R1.1", "R1.2"),
            {"type": "floating_pin", "pins": [_pin("C1.1")]},
            {"type": "unsupported_pad_geometry", "pins": [_pin("J1.A1")]},
        ]
        clusters, assignment = cluster_differences(differences, partitions)
        self.assertEqual([c.group for c in clusters if c.kind == "short_circuit"], ["L0:1", "L0:2"])
        self.assertEqual(len(clusters), 4)
        self.assertEqual(len(assignment), 4)
        floating = next(c for c in clusters if c.kind == "floating_pin")
        self.assertIn("引脚中心无铜", floating.suggestion)
        unsupported = next(c for c in clusters if c.kind == "unsupported_pad_geometry")
        self.assertIn("能力边界", unsupported.suggestion)

    def test_single_pin_types_get_their_own_cluster(self):
        differences = [
            {"type": "floating_pin", "pins": [_pin("C1.1")]},
            {"type": "floating_pin", "pins": [_pin("C2.1")]},
            {"type": "pin_missing_from_package", "pins": [{"pin": "X1.1"}]},
        ]
        clusters, _ = cluster_differences(differences)
        self.assertEqual(len(clusters), 3)
        self.assertEqual([c.pin_count for c in clusters], [1, 1, 1])
        self.assertEqual([c.key for c in clusters], ["C000", "C001", "C002"])

    def test_empty_and_deterministic(self):
        self.assertEqual(cluster_differences([], {}), ([], {}))
        differences = [_pair("open_circuit", "A.1", "B.1"), _pair("short_circuit", "C.1", "D.1")]
        first = [c.to_dict() for c in cluster_differences(differences)[0]]
        second = [c.to_dict() for c in cluster_differences(list(reversed(differences)))[0]]
        self.assertNotEqual(first, second)  # difference_indices follow input order
        third = [c.to_dict() for c in cluster_differences(differences)[0]]
        self.assertEqual(first, third)


class LocalViewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.zip = BREATH / "Breath555-Gerber.zip"
        self.report = _real_report()

    def tearDown(self):
        self.temp.cleanup()

    def _localize(self, report=None, **kwargs):
        return build_localization(
            self.zip,
            self.report if report is None else report,
            self.root / "views",
            **kwargs,
        )

    def test_real_board_groups_185_differences_into_14_clusters(self):
        loc = self._localize()
        self.assertEqual(loc["summary"]["difference_count"], 185)
        self.assertEqual(loc["summary"]["cluster_count"], 14)
        self.assertEqual(loc["summary"]["views_written"], 14)
        self.assertFalse(loc["summary"]["truncated"])
        self.assertEqual(len(loc["assignment"]), 185)
        kinds = {c["kind"] for c in loc["clusters"]}
        self.assertEqual(kinds, {"open_circuit", "unsupported_pad_geometry"})
        self.assertEqual(sum(c["difference_count"] for c in loc["clusters"]), 185)
        self.assertEqual(loc["inputs"]["report_gerber"]["sha256"], self.report["inputs"]["gerber"]["sha256"])
        self.assertEqual(loc["inputs"]["report_file"], "")

    def test_views_are_valid_svg_with_checksums(self):
        loc = self._localize()
        for cluster in loc["clusters"]:
            path = self.root / "views" / cluster["file"]
            data = path.read_bytes()
            self.assertEqual(cluster["sha256"], hashlib.sha256(data).hexdigest())
            self.assertEqual(cluster["bytes"], len(data))
            root = ET.fromstring(data)
            self.assertTrue(root.tag.endswith("svg"))
            text = data.decode("utf-8")
            self.assertIn(cluster["cluster"], text)
            self.assertIn(cluster["kind"], text)
            self.assertIn("copper islands", text)
            self.assertIn("1 mm", text)
            self.assertGreaterEqual(cluster["islands_in_view"], 1)
            self.assertEqual(len(cluster["bbox_mm"]), 4)

    def test_views_are_byte_stable(self):
        first = self._localize()
        before = {c["file"]: (self.root / "views" / c["file"]).read_bytes() for c in first["clusters"]}
        second = self._localize()
        self.assertEqual(first, second)
        for cluster in second["clusters"]:
            self.assertEqual(before[cluster["file"]], (self.root / "views" / cluster["file"]).read_bytes())

    def test_truncation_keeps_full_assignment(self):
        loc = self._localize(max_clusters=2)
        self.assertEqual(loc["summary"]["views_written"], 2)
        self.assertEqual(loc["summary"]["cluster_count"], 14)
        self.assertTrue(loc["summary"]["truncated"])
        self.assertEqual(len(loc["assignment"]), 185)
        self.assertEqual(len(list((self.root / "views").glob("*.svg"))), 2)
        annotated = annotate_report(_real_report(), loc)
        self.assertEqual(annotated["localization"]["truncated"], True)
        self.assertNotIn("local_view", annotated["differences"][-1])
        self.assertIn("local_view", annotated["differences"][0])

    def test_annotate_report_links_every_difference(self):
        loc = self._localize()
        report = annotate_report(self.report, loc, "local-views/")
        self.assertEqual(report["localization"]["views_written"], 14)
        self.assertEqual(report["localization"]["cluster_count"], 14)
        for diff in report["differences"]:
            self.assertIn("cluster", diff)
            self.assertTrue(diff["local_view"].startswith("local-views/"))
        self.assertEqual(len(report["localization"]["clusters"]), 14)
        self.assertEqual(
            report["localization"]["clusters"][0]["sha256"], loc["clusters"][0]["sha256"]
        )
        self.assertTrue(dumps_report(report).endswith("\n"))

    def test_crop_radius_is_clamped_to_board_grid(self):
        small = self._localize(radius_mm=0.1)
        large = self._localize(radius_mm=500.0)
        for cluster in large["clusters"]:
            self.assertGreaterEqual(cluster["sample_step"], 1)
            self.assertEqual(len(cluster["grid_cells"]), 2)
            self.assertLessEqual(cluster["bbox_mm"][2] - cluster["bbox_mm"][0], 1000.0)
        self.assertGreater(
            max(c["bbox_mm"][2] - c["bbox_mm"][0] for c in large["clusters"]),
            max(c["bbox_mm"][2] - c["bbox_mm"][0] for c in small["clusters"]),
        )

    def test_pin_without_coordinates_uses_board_fallback(self):
        report = {
            "inputs": {"gerber": {"path": "x.zip", "sha256": "abc"}},
            "summary": {"equivalent": False},
            "rebuild": {"partitions": {}},
            "differences": [{"type": "pin_missing_from_package", "pins": [{"pin": "X1.1"}]}],
        }
        loc = build_localization(self.zip, report, self.root / "views", radius_mm=1.5)
        self.assertEqual(loc["summary"]["views_written"], 1)
        path = self.root / "views" / loc["clusters"][0]["file"]
        ET.fromstring(path.read_bytes())
        self.assertIn("X1.1", path.read_text(encoding="utf-8"))

    def test_clean_report_writes_no_views(self):
        report = {"differences": [], "inputs": {"gerber": {}}, "summary": {"equivalent": True}}
        loc = build_localization(FIXTURE / "fixture-Gerber.zip", report, self.root / "views")
        self.assertEqual(loc["summary"]["cluster_count"], 0)
        self.assertEqual(loc["summary"]["views_written"], 0)
        self.assertEqual(list((self.root / "views").glob("*.svg")), [])


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def _run(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = main([str(a) for a in argv])
        return code, buf.getvalue()

    def test_localize_subcommand(self):
        output = self.root / "localization.json"
        code, text = self._run(
            "localize",
            BREATH / "Breath555-Gerber.zip",
            "--report",
            REAL_BOARD_REPORT,
            "--output-dir",
            self.root / "views",
            "--output",
            output,
        )
        self.assertEqual(code, 0)
        self.assertIn("185 difference(s) -> 14 cluster(s), 14 view(s)", text)
        self.assertEqual(len(list((self.root / "views").glob("*.svg"))), 14)
        report = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(report["summary"]["cluster_count"], 14)
        self.assertEqual(report["inputs"]["report_file"], "real-board-equivalence.json")
        self.assertEqual(
            report["inputs"]["report_gerber"]["sha256"],
            report["inputs"]["gerber"]["sha256"],
        )

    def test_inline_local_views_and_exit_codes(self):
        output = self.root / "report.json"
        argv = [
            "check-equivalence",
            BREATH / "Breath555-Gerber.zip",
            "--project",
            BREATH / "project" / "Breath555.eprj3",
            "--cpl",
            BREATH / "Breath555-PnP.csv",
            "--local-views",
            self.root / "views",
            "--output",
            output,
        ]
        code, text = self._run(*argv)
        self.assertEqual(code, 0)
        self.assertIn("local_views=14/14 cluster(s)", text)
        self.assertIn("local_view", output.read_text(encoding="utf-8"))
        code, _ = self._run(*argv, "--require-clean")
        self.assertEqual(code, 1)

    def test_inline_truncation_flag(self):
        code, text = self._run(
            "check-equivalence",
            BREATH / "Breath555-Gerber.zip",
            "--project",
            BREATH / "project" / "Breath555.eprj3",
            "--cpl",
            BREATH / "Breath555-PnP.csv",
            "--local-views",
            self.root / "views",
            "--max-clusters",
            2,
        )
        self.assertEqual(code, 0)
        self.assertIn("local_views_truncated=True", text)

    def test_clean_fixture_needs_no_views(self):
        code, text = self._run(
            "check-equivalence",
            FIXTURE / "fixture-Gerber.zip",
            "--pins",
            FIXTURE / "pins.json",
            "--netlist",
            FIXTURE / "netlist.json",
            "--local-views",
            self.root / "views",
            "--require-clean",
        )
        self.assertEqual(code, 0)
        self.assertIn("local_views=0/0 cluster(s)", text)
        self.assertEqual(list((self.root / "views").glob("*.svg")), [])


if __name__ == "__main__":
    unittest.main()
