"""Unit tests for the dependency-free copper geometry engine."""

from __future__ import annotations

import unittest

from fab_equivalence.excellon import Hole
from fab_equivalence.geometry import (
    CopperRaster,
    build_connectivity,
    label_components,
    rasterize_package,
)
from fab_equivalence.gerber import parse_gerber_bytes


def _raster(width: int = 40, height: int = 40, pitch: float = 0.05) -> CopperRaster:
    return CopperRaster(
        source="<test>",
        x0=0.0,
        y0=0.0,
        pitch=pitch,
        width=width,
        height=height,
        cells=bytearray(width * height),
    )


class RasterTests(unittest.TestCase):
    def test_disk_and_rect_stamp_copper(self):
        raster = _raster()
        raster.stamp_disk(0.5, 0.5, 0.1)
        self.assertGreater(raster.copper_pixels, 0)
        before = raster.copper_pixels
        raster.stamp_rect(1.0, 1.0, 0.2, 0.2)
        self.assertGreater(raster.copper_pixels, before)

    def test_clear_polarity_removes_copper(self):
        raster = _raster()
        raster.stamp_disk(0.5, 0.5, 0.1)
        self.assertGreater(raster.copper_pixels, 0)
        raster.stamp_disk(0.5, 0.5, 0.1, value=0)
        self.assertEqual(raster.copper_pixels, 0)

    def test_polygon_scanline_fill(self):
        from fab_equivalence.gerber import Point

        raster = _raster()
        points = (
            Point(0.2, 0.2),
            Point(1.0, 0.2),
            Point(1.0, 0.8),
            Point(0.2, 0.8),
        )
        raster.stamp_polygon(points)
        self.assertGreater(raster.copper_pixels, 100)
        self.assertEqual(raster.cells[raster.ij(0.6, 0.5)[1] * 40 + raster.ij(0.6, 0.5)[0]], 1)
        self.assertEqual(raster.cells[raster.ij(1.5, 0.5)[1] * 40 + raster.ij(1.5, 0.5)[0]], 0)

    def test_segment_is_continuous(self):
        from fab_equivalence.gerber import Aperture, Point

        raster = _raster()
        aperture = Aperture(10, "C", (0.1,), "ADD10C,0.1")
        raster.stamp_segment(Point(0.2, 0.5), Point(1.4, 0.5), aperture)
        row = raster.ij(0, 0.5)[1]
        # Every pixel along the segment must be copper, with no gaps.
        for i in range(raster.ij(0.2, 0)[0], raster.ij(1.4, 0)[0] + 1):
            self.assertEqual(raster.cells[row * 40 + i], 1)


class ComponentTests(unittest.TestCase):
    def test_separate_islands(self):
        raster = _raster()
        raster.stamp_disk(0.3, 0.3, 0.08)
        raster.stamp_disk(1.2, 1.2, 0.08)
        labeled = label_components(raster)
        self.assertEqual(labeled.component_count, 2)

    def test_diagonal_touch_is_connected(self):
        raster = _raster()
        # Two single-cell islands touching only at a corner are one net.
        raster.cells[10 * 40 + 10] = 1
        raster.cells[11 * 40 + 11] = 1
        labeled = label_components(raster)
        self.assertEqual(labeled.component_count, 1)


class LayerJoinTests(unittest.TestCase):
    def _two_layers(self):
        top = _raster()
        bottom = _raster()
        top.stamp_disk(0.5, 0.5, 0.15)
        bottom.stamp_disk(0.5, 0.5, 0.15)
        return [label_components(top), label_components(bottom)]

    def test_plated_hole_joins_layers(self):
        labeled = self._two_layers()
        hole = Hole(
            x=0.5, y=0.5, diameter=0.3, plated=True, tool=1, kind="round"
        )
        uf, count = build_connectivity(labeled, [hole])
        self.assertEqual(count, 1)
        self.assertEqual(uf.find((0, 1)), uf.find((1, 1)))

    def test_non_plated_hole_does_not_join_layers(self):
        labeled = self._two_layers()
        hole = Hole(
            x=0.5, y=0.5, diameter=0.3, plated=False, tool=2, kind="round"
        )
        uf, count = build_connectivity(labeled, [hole])
        self.assertEqual(count, 0)
        self.assertNotEqual(uf.find((0, 1)), uf.find((1, 1)))

    def test_slot_hole_joins_layers(self):
        labeled = self._two_layers()
        hole = Hole(
            x=0.5,
            y=0.5,
            diameter=0.2,
            plated=True,
            tool=1,
            kind="slot",
            slot_end=(0.75, 0.5),
        )
        uf, _ = build_connectivity(labeled, [hole])
        self.assertEqual(uf.find((0, 1)), uf.find((1, 1)))


class ParserIntegrationTests(unittest.TestCase):
    def test_polarity_is_order_sensitive(self):
        text = "\n".join(
            [
                "%FSLAX24Y24*%",
                "%MOMM*%",
                "%ADD10R,2.0X2.0*%",
                "%LPD*%",
                "G01*",
                "D10*",
                "X100000Y100000D03*",
                "%LPC*%",
                "X100000Y100000D03*",
                "%LPD*%",
                "M02*",
            ]
        )
        layer = parse_gerber_bytes(text, "polarity.GTL")
        rasters, warnings = rasterize_package([layer], [], pitch=0.05)
        self.assertEqual(warnings, [])
        self.assertEqual(rasters[0].copper_pixels, 0)

    def test_unsupported_macro_aperture_is_reported(self):
        text = "\n".join(
            [
                "%FSLAX24Y24*%",
                "%MOMM*%",
                "%ADD14PolygonMacro1*%",
                "%LPD*%",
                "G01*",
                "D14*",
                "X100000Y100000D03*",
                "M02*",
            ]
        )
        layer = parse_gerber_bytes(text, "macro.GTL")
        _, warnings = rasterize_package([layer], [], pitch=0.05)
        self.assertTrue(any("unsupported aperture" in w for w in warnings))


if __name__ == "__main__":
    unittest.main()
