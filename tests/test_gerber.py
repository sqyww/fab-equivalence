import unittest

from fab_equivalence.gerber import parse_gerber_bytes


SIMPLE_GERBER = """G04 synthetic test*
%FSLAX45Y45*%
%MOMM*%
%ADD10R,1.0X0.5*%
%ADD11C,0.2*%
G54D10*
G01X1000000Y2000000D03*
G54D11*
G01X1500000Y2000000D03*
M02*
"""


class GerberParserTests(unittest.TestCase):
    def test_apertures_and_flash_coordinates(self):
        layer = parse_gerber_bytes(SIMPLE_GERBER, source="synthetic.gtl")
        self.assertEqual(layer.unit, "mm")
        self.assertEqual(set(layer.apertures), {10, 11})
        self.assertEqual(layer.apertures[10].kind, "R")
        self.assertEqual(layer.apertures[10].params, (1.0, 0.5))
        self.assertEqual(len(layer.flashes), 2)
        self.assertAlmostEqual(layer.flashes[0].x, 10.0)
        self.assertAlmostEqual(layer.flashes[0].y, 20.0)
        self.assertEqual(layer.flashes[0].aperture, 10)
        self.assertEqual(layer.flashes[1].aperture, 11)
        self.assertEqual(layer.undefined_aperture_references, 0)

    def test_draw_and_region(self):
        source = """%FSLAX45Y45*%
%MOMM*%
%ADD10C,0.2*%
G54D10*
G01X0Y0D02*
G01X1000000Y0D01*
G01X1000000Y1000000D01*
G36*
G01X2000000Y0D02*
G01X3000000Y0D01*
G01X3000000Y1000000D01*
G01X2000000Y1000000D01*
G37*
M02*
"""
        layer = parse_gerber_bytes(source)
        self.assertEqual(len(layer.draws), 2)
        self.assertEqual(layer.draws[0].start.x, 0.0)
        self.assertEqual(layer.draws[0].end.x, 10.0)
        self.assertEqual(len(layer.regions), 1)
        self.assertEqual(len(layer.regions[0].points), 4)

    def test_undefined_aperture_is_reported(self):
        source = """%FSLAX45Y45*%
%MOMM*%
G54D99*
G01X1000000Y1000000D03*
M02*
"""
        layer = parse_gerber_bytes(source)
        self.assertEqual(layer.undefined_aperture_references, 1)
        self.assertTrue(any("D99" in warning for warning in layer.warnings))


if __name__ == "__main__":
    unittest.main()
