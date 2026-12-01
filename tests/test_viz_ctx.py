#!/usr/bin/env python3
"""
test_viz_ctx.py — smoke Chromium del export CSV/SVG de viz-ctx (coffe-tmm.10)

El SVG descargado debe ser standalone: lleva un <style> embebido con las
reglas del documento que matchean sus clases (.axis/.bar/...) para que
colores, ejes y categorías sobrevivan fuera del dashboard (file:// sin CSS
externo, sin <link>, sin @import).

Requiere playwright + chromium; SKIPPED si no está.
"""

import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

try:
    from playwright.sync_api import sync_playwright
    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False

# reutiliza el fixture sintético y el render del test python-side
import sys
sys.path.insert(0, str(REPO / "tests"))
from test_viz_ctx_render import VIZ, _MODEL, _HTML  # noqa: E402


def _chrome():
    import glob
    for pat in ("~/.cache/ms-playwright/chromium-*/chrome-linux*/chrome",
                "~/.cache/ms-playwright/chromium_headless_shell-*/"
                "chrome-linux*/headless_shell"):
        found = sorted(glob.glob(str(Path(pat).expanduser())))
        if found:
            return found[-1]
    raise unittest.SkipTest("chromium de playwright no encontrado")


@unittest.skipUnless(HAS_PLAYWRIGHT, "playwright no instalado (opcional)")
class TestCtxExportSvgStandalone(unittest.TestCase):
    """coffe-tmm.10: export SVG de Context standalone."""

    @classmethod
    def setUpClass(cls):
        cls.chrome = _chrome()
        cls.tmp = tempfile.TemporaryDirectory()
        cls.page_path = Path(cls.tmp.name) / "ctx.html"
        cls.page_path.write_text(_HTML)
        cls._pw = sync_playwright().start()
        cls._browser = cls._pw.chromium.launch(
            executable_path=cls.chrome, args=["--no-sandbox"])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()
        cls._browser.close()
        cls._pw.stop()

    def test_export_svg_standalone(self):
        """El SVG descargado (hist/scatter/stack) embebe las reglas que
        estilan sus clases y no referencia CSS del documento origen."""
        errors = []
        pg = self._browser.new_page()
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(f"file://{self.page_path}")
        pg.wait_for_timeout(300)
        svg = pg.locator(".ctx-hist, .scatter, .stack").first
        self.assertIsNotNone(svg.element_handle(), "sin chart en ctx")
        with pg.expect_download() as dl_info:
            pg.click("button.dl-svg >> nth=0")
        xml = Path(dl_info.value.path()).read_text()
        self.assertTrue(xml.startswith("<?xml"))
        self.assertIn("<svg", xml)
        self.assertIn('xmlns="http://www.w3.org/2000/svg"', xml)
        # reglas embebidas con propiedades resueltas para ejes/barras
        self.assertIn("<style", xml)
        self.assertIn(".axis", xml)
        self.assertIn("stroke", xml)
        self.assertIn(".bar", xml)
        self.assertIn("fill", xml)
        # sin referencias al documento origen
        self.assertNotIn("<link", xml)
        self.assertNotIn("@import", xml)
        self.assertNotIn("url(http", xml)
        self.assertEqual(errors, [], f"pageerrors: {errors}")
        pg.close()


if __name__ == "__main__":
    unittest.main()
