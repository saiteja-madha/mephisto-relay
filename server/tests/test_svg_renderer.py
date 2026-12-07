import unittest
from xml.etree import ElementTree

from server.svg_renderer import render_analysis_svg

START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


class SvgRendererTests(unittest.TestCase):
    def test_renders_board_pieces_and_two_arrows(self):
        svg = render_analysis_svg(START_FEN, "white", "e2e4", "e7e5", "riohacha").decode()
        self.assertTrue(svg.startswith("<svg"))
        ElementTree.fromstring(svg)
        self.assertEqual(svg.count("<rect "), 64)
        self.assertEqual(svg.count("<svg x="), 32)
        self.assertEqual(svg.count("<line "), 2)
        self.assertNotIn("data:image/png", svg)
        self.assertIn('viewBox="6150 1350 1333 1333"', svg)
        self.assertIn('marker-end="url(#best-arrow-', svg)
        self.assertIn('marker-end="url(#response-arrow-', svg)
        self.assertIn('markerUnits="strokeWidth" markerWidth="13"', svg)
        self.assertIn('stroke-width="17.5"', svg)

    def test_arrows_use_extension_geometry_and_transparency(self):
        root = ElementTree.fromstring(render_analysis_svg(START_FEN, "white", "e2e4", "e7e5"))
        ns = {'s': 'http://www.w3.org/2000/svg'}
        primary, response = root.findall('s:line', ns)
        self.assertEqual(primary.attrib['stroke'], '#004db8')
        self.assertEqual(response.attrib['stroke'], '#bf0000')
        self.assertEqual(float(primary.attrib['stroke-width']), 70 * 0.25)
        self.assertEqual(float(response.attrib['stroke-width']), 70 * 0.225)
        self.assertEqual(float(primary.attrib['y1']), 455 - 70 * 0.1)
        self.assertEqual(float(primary.attrib['y2']), 315 + 70 * 0.4)
        for line in [primary, response]:
            self.assertEqual(line.attrib['opacity'], '0.4')
            self.assertEqual(line.attrib['stroke-linecap'], 'butt')
        for marker in root.findall('s:defs/s:marker', ns):
            self.assertEqual(marker.attrib['refX'], '1')
            self.assertEqual(marker.attrib['refY'], '7')
            self.assertEqual(marker.find('s:path', ns).attrib['d'], 'M1,5.75 L3,7 L1,8.25')

    def test_black_orientation_flips_piece_coordinates(self):
        white_svg = render_analysis_svg(START_FEN, "white", "e2e4", "e7e5").decode()
        black_svg = render_analysis_svg(START_FEN, "black", "e2e4", "e7e5").decode()
        self.assertIn('<svg x="3" y="493" width="64" height="64"', white_svg)
        self.assertIn('<svg x="493" y="3" width="64" height="64"', black_svg)

    def test_all_extension_piece_styles_render_without_changing_arrows(self):
        from server.svg_renderer import PIECE_THEMES
        self.assertEqual(len(PIECE_THEMES), 14)
        for theme, details in PIECE_THEMES.items():
            with self.subTest(theme=theme):
                svg = render_analysis_svg(START_FEN, "black", "e2e4", "e7e5", theme).decode()
                ElementTree.fromstring(svg)
                self.assertEqual(svg.count("<line "), 2)
                if details['extension'] == 'png':
                    self.assertEqual(svg.count('data:image/png;base64,'), 32)
                else:
                    self.assertEqual(svg.count('<svg x='), 32)

    def test_rejects_unknown_theme_before_reading_files(self):
        with self.assertRaises(ValueError):
            render_analysis_svg(START_FEN, "white", "e2e4", "e7e5", "../wikipedia")

    def test_terminal_move_omits_arrow(self):
        svg = render_analysis_svg(START_FEN, "white", "(none)", "(none)").decode()
        self.assertNotIn("<line ", svg)


if __name__ == "__main__":
    unittest.main()
