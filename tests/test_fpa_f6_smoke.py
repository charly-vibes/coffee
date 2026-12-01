#!/usr/bin/env python3
"""
test_fpa_f6_smoke.py — smoke Playwright de viz-fpa.py F6 (coffe-lat.7)

Alcance: smoke 390×844 (FPA-109: título + period selector + primera headline
en el primer viewport, sin scroll horizontal ni errores de consola), tabs
mobile (FPA-152), Mostrar todo (FPA-155), share view con restauración y
parámetros inválidos ignorados (FPA-149/170/171), Export CSV / Download SVG
(FPA-169) y readout persistente (FPA-175).

Igual que test_viz.py / test_fpa_f3_parity.py: requiere playwright +
chromium; SKIPPED si no está.
"""

import importlib.util
import json
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CONFIG = json.loads((REPO / "config" / "fpa.json").read_text())

try:
    from playwright.sync_api import sync_playwright
    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False


def _load(name, relpath):
    spec = importlib.util.spec_from_file_location(name, REPO / relpath)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


f2 = _load("test_fpa_f2", "tests/test_fpa_f2.py")
f6 = _load("test_fpa_f6", "tests/test_fpa_f6.py")
viz = _load("viz_fpa_f6_smoke", "scripts/viz-fpa.py")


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
class TestF6Smoke(unittest.TestCase):
    """FPA-109/149: smoke mobile + share view."""

    @classmethod
    def setUpClass(cls):
        chrome = _chrome()
        cls.html_path = Path("/tmp/fpa_f6_smoke.html")
        cls.html_path.write_text(
            viz.render_html(f6.f6_fixture(), CONFIG, generated="T"))
        cls._pw = sync_playwright().start()
        cls.browser = cls._pw.chromium.launch(executable_path=chrome,
                                              args=["--no-sandbox"])
        cls.page = cls.browser.new_page(viewport={"width": 390, "height": 844})
        cls.errors = []
        cls.page.on("pageerror", lambda e: cls.errors.append(str(e)))
        cls.url = f"file://{cls.html_path}"
        cls.page.goto(cls.url)
        cls.page.wait_for_timeout(300)

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "browser"):
            cls.browser.close()
            cls._pw.stop()

    def _sin_errores(self):
        self.assertEqual([], self.errors, "errores JS en la página")

    def _fresh(self):
        """Recargar: cada test UI arranca del default (los tests comparten
        página y el estado JS persiste)."""
        self.page.goto(self.url)
        self.page.wait_for_timeout(200)

    def test_00_smoke_390x844(self):
        """FPA-109: primer viewport con título, selector y primera headline;
        sin scroll horizontal."""
        p = self.page
        for sel in ("header.site h1", "#period-select", ".headline"):
            box = p.locator(sel).first.bounding_box()
            self.assertIsNotNone(box, sel)
            self.assertLessEqual(box["y"] + box["height"], 844,
                                 f"{sel} fuera del primer viewport")
        width = p.evaluate("document.documentElement.scrollWidth")
        self.assertLessEqual(width, 390, "scroll horizontal en 390px")
        self._sin_errores()

    def test_tabs_mobile(self):
        """FPA-152: una vista a la vez en <600px; el tab cambia la vista."""
        self._fresh()
        p = self.page
        p.click('.tab[data-view="habits"]')
        p.wait_for_timeout(100)
        self.assertEqual("habits", p.get_attribute("body", "data-view"))
        self.assertTrue(p.locator("#habits").is_visible())
        self.assertFalse(p.locator("#summary").is_visible())
        self.assertFalse(p.locator("#outlook").is_visible())
        # volver al default
        p.click('.tab[data-view="summary"]')
        p.wait_for_timeout(100)

    def test_mostrar_todo(self):
        """FPA-155: el botón revela las filas extra sin recargar.
        coffe-2ni: el pareto ya no abre por defecto (política de
        disclosure D5/F5.1 — solo la primaria de la vista) → el test lo
        abre explícito antes de operar."""
        self._fresh()
        p = self.page
        p.click('.tab[data-view="breakdown"]')  # pareto vive en Breakdown
        p.wait_for_timeout(100)
        p.click("#pareto > summary")  # abrir sección colapsada por defecto
        p.wait_for_timeout(100)
        n_hidden = p.evaluate(
            "document.querySelectorAll('#pareto tr.extra-row').length")
        self.assertGreater(n_hidden, 0)
        p.click("#pareto button.show-all")
        p.wait_for_timeout(100)
        self.assertEqual(
            0, p.evaluate(
                "Array.from(document.querySelectorAll('#pareto tr.extra-row'))"
                ".filter(r => r.hidden).length"))
        self.assertEqual(
            0, p.evaluate("document.querySelectorAll('#pareto .show-all').length"))

    def test_skills_commands_toggle(self):
        """FPA-156: el toggle muestra comandos y oculta skills.
        coffe-2ni: skills-commands ya no abre por defecto (política de
        disclosure D5/F5.1) → se abre el summary antes de operar."""
        self._fresh()
        p = self.page
        p.click('.tab[data-view="habits"]')  # skills-commands vive en Habits
        p.click("#skills-commands > summary")  # abrir sección colapsada
        p.wait_for_timeout(100)
        self.assertFalse(p.locator("#commands-panel").is_visible())
        p.click('.ptoggle[data-panel="commands-panel"]')
        p.wait_for_timeout(100)
        self.assertFalse(p.locator("#skills-panel").is_visible())
        self.assertTrue(p.locator("#commands-panel").is_visible())

    def test_share_view_restaura(self):
        """FPA-149/170: la URL con view/period/open restaura el estado."""
        self._fresh()
        p = self.page
        url = p.evaluate("window.__fpa.shareUrl()")
        p.goto(url)
        p.wait_for_timeout(200)
        self.assertEqual("summary", p.get_attribute("body", "data-view"))
        self.assertEqual("all",
                         p.input_value("#period-select"))
        # estado compartido real: vista habits + periodo + árbol abierto
        p.evaluate("window.__fpa.setView('habits')")
        p.select_option("#period-select", "month:2026-06")
        p.evaluate("document.querySelector('details[data-tree=\\'heatmap\\']')"
                   ".open = false")  # cerrar uno para ver la restauración
        shared = p.evaluate("window.__fpa.shareUrl()")
        p.goto(shared)
        p.wait_for_timeout(200)
        self.assertEqual("habits", p.get_attribute("body", "data-view"))
        self.assertEqual("month:2026-06", p.input_value("#period-select"))
        self.assertFalse(
            p.evaluate(
                "document.querySelector('details[data-tree=\\'heatmap\\']')"
                ".open"))
        self._sin_errores()

    def test_params_invalidos_ignorados(self):
        """FPA-171: parámetros inválidos → defaults, sin errores."""
        self._fresh()
        p = self.page
        p.goto(f"{self.url}?view=bogus&period=zzz&open=<script>")
        p.wait_for_timeout(200)
        self.assertEqual("summary", p.get_attribute("body", "data-view"))
        self.assertEqual("all", p.input_value("#period-select"))
        self._sin_errores()

    def test_export_csv_y_svg(self):
        """FPA-169: CSV de tabla (filas visibles) y XML del chart, sin deps."""
        self._fresh()
        p = self.page
        csv = p.evaluate(
            "window.__fpa.tableToCSV(document.querySelector('#pareto table'))")
        lines = csv.strip().split("\n")
        self.assertGreaterEqual(len(lines), 2)
        self.assertIn("Proyecto", lines[0])
        # filas ocultas (extra-row) no van al CSV
        self.assertNotIn("charly-proy-5", "\n".join(lines[1:]))
        xml = p.evaluate("window.__fpa.svgXml("
                         "document.querySelector('.wf.chart'))")
        self.assertTrue(xml.startswith("<?xml"))
        self.assertIn("<svg", xml)
        self._sin_errores()

    def test_export_svg_standalone(self):
        """coffe-tmm.10: el XML del chart lleva un <style> con las reglas
        que estilan sus clases (.axis/.bar/...) — stroke/fill/fuentes
        resueltas — y no depende del CSS del documento."""
        self._fresh()
        p = self.page
        xml = p.evaluate("window.__fpa.svgXml("
                         "document.querySelector('.wf.chart'))")
        self.assertTrue(xml.startswith("<?xml"))
        self.assertIn("<svg", xml)
        self.assertIn("xmlns=\"http://www.w3.org/2000/svg\"", xml)
        # reglas embebidas con propiedades resueltas para ejes/barras
        self.assertIn("<style", xml)
        self.assertIn("stroke", xml)
        self.assertIn("fill", xml)
        self.assertIn("font-family", xml)
        # sin referencias al documento origen
        self.assertNotIn("<link", xml)
        self.assertNotIn("@import", xml)
        self.assertNotIn("url(http", xml)
        self._sin_errores()

    def test_readout_persistente(self):
        """FPA-175: focus en una barra del chart actualiza el readout.
        coffe-2ni: el bridge ya no abre por defecto (D5/F5.1) → se abre
        el summary antes de enfocar una barra del waterfall."""
        self._fresh()
        p = self.page
        p.click('.tab[data-view="cost"]')  # el waterfall vive en Costo
        p.click("#bridge > summary")  # abrir sección colapsada
        p.wait_for_timeout(100)
        p.focus(".wf.chart rect[data-label]")
        p.wait_for_timeout(100)
        text = p.text_content("#wf-readout")
        self.assertTrue(text and text.strip(), "readout vacío")
        self._fresh()


class TestShareQueryContrato(unittest.TestCase):
    """coffe-tmm.7 (CORR-002): URL compartida canónica sin hash de vista;
    query con autoridad; contexto fresco restaura vista/período/disclosures
    para sin-query, hash legado, query, ambos e inválidos. Los tests abren
    PÁGINA/contexto nuevo (no navegan el fragmento de la página viva)."""

    @classmethod
    def setUpClass(cls):
        chrome = _chrome()
        cls.html_path = Path("/tmp/fpa_f7_share.html")
        cls.html_path.write_text(
            viz.render_html(f6.f6_fixture(), CONFIG, generated="T"))
        cls._pw = sync_playwright().start()
        cls.browser = cls._pw.chromium.launch(executable_path=chrome,
                                              args=["--no-sandbox"])
        cls.url = f"file://{cls.html_path}"

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "browser"):
            cls.browser.close()
            cls._pw.stop()

    def _new_page(self):
        return self.browser.new_page(
            viewport={"width": 1280, "height": 900})

    def test_share_url_canonica_sin_hash(self):
        # CORR-002 repro: click en tab (desktop: el ancla navega → el hash
        # queda en location) y luego share — la URL compartida lleva la
        # query ANTES de cualquier fragmento y no repite el hash.
        p = self._new_page()
        p.goto(self.url)
        p.wait_for_timeout(200)
        p.click('.tab[data-view="habits"]')
        p.wait_for_timeout(200)
        url = p.evaluate("window.__fpa.shareUrl()")
        self.assertNotIn("#", url, url)
        self.assertIn("view=habits", url)
        p.close()

    def test_fresh_con_query_restaura_todo(self):
        period = "month:2026-06"
        p = self._new_page()
        p.goto(f"{self.url}?view=habits&period={period}&open=portfolio")
        p.wait_for_timeout(200)
        self.assertEqual("habits", p.get_attribute("body", "data-view"))
        self.assertEqual(period, p.input_value("#period-select"))
        self.assertTrue(p.locator('details[data-tree="portfolio"]').
                        get_attribute("open") in ("", "true"))
        p.close()

    def test_fresh_hash_no_sobreescribe_query(self):
        p = self._new_page()
        p.goto(self.url + "?view=habits&period=all#summary")
        p.wait_for_timeout(200)
        self.assertEqual("habits", p.get_attribute("body", "data-view"))
        p.close()

    def test_fresh_parametros_invalidos_defaults(self):
        p = self._new_page()
        p.goto(self.url + "?view=no-existe&period=bogus&open=<script>")
        p.wait_for_timeout(200)
        self.assertEqual("summary", p.get_attribute("body", "data-view"))
        self.assertEqual("all", p.input_value("#period-select"))
        p.close()


@unittest.skipUnless(HAS_PLAYWRIGHT, "playwright no instalado (opcional)")
class TestQueryNavHistoria(unittest.TestCase):
    """coffe-tmm.12: atrás/adelante restauran la vista navegando por QUERY
    (pushState/popstate, coffe-tmm.7: query antes de cualquier fragmento);
    el hash queda solo como fallback no-JS y la query manda sobre él.
    Los tests renderizan el HTML fresco con el código actual (no dependen
    de data/fpa-dashboard.html pre-regenerado)."""

    @classmethod
    def setUpClass(cls):
        chrome = _chrome()
        cls.html_path = Path("/tmp/fpa_tmm12_nav.html")
        cls.html_path.write_text(
            viz.render_html(f6.f6_fixture(), CONFIG, generated="T"))
        cls._pw = sync_playwright().start()
        cls.browser = cls._pw.chromium.launch(executable_path=chrome,
                                              args=["--no-sandbox"])
        cls.url = f"file://{cls.html_path}"

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "browser"):
            cls.browser.close()
            cls._pw.stop()

    def _new_page(self):
        return self.browser.new_page(
            viewport={"width": 1280, "height": 900})

    def test_atras_adelante_restauran_vista(self):
        # Summary → Habits → Cost con atrás/adelante: cada entrada de
        # historial lleva su query y popstate re-aplica el estado exacto.
        p = self._new_page()
        errors = []
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.goto(self.url)
        p.wait_for_timeout(200)
        p.click('.tab[data-view="habits"]')
        p.wait_for_timeout(100)
        p.click('.tab[data-view="cost"]')
        p.wait_for_timeout(100)
        self.assertEqual("cost", p.get_attribute("body", "data-view"))
        self.assertIn("view=cost", p.evaluate("location.search"))
        # período cambia la URL canónica sin entradas extra de historial
        p.select_option("#period-select", "month:2026-06")
        p.wait_for_timeout(100)
        self.assertIn("period=month%3A2026-06",
                      p.evaluate("location.search"))
        # atrás: vuelve a Habits con período default (cada tab es una
        # entrada; el cambio de período reemplaza la actual)
        p.go_back()
        p.wait_for_timeout(200)
        self.assertEqual("habits", p.get_attribute("body", "data-view"))
        self.assertIn("view=habits", p.evaluate("location.search"))
        self.assertEqual("all", p.input_value("#period-select"))
        # atrás de nuevo: entrada inicial sin query → default summary
        p.go_back()
        p.wait_for_timeout(200)
        self.assertEqual("summary", p.get_attribute("body", "data-view"))
        # adelante: Habits de nuevo
        p.go_forward()
        p.wait_for_timeout(200)
        self.assertEqual("habits", p.get_attribute("body", "data-view"))
        # adelante hasta Cost: período restaurado por la query
        p.go_forward()
        p.wait_for_timeout(200)
        self.assertEqual("cost", p.get_attribute("body", "data-view"))
        self.assertEqual("month:2026-06", p.input_value("#period-select"))
        # disclosures también viajan en la query: abrir/cerrar restaura
        p.evaluate("document.querySelector('details[data-tree=\\'portfolio\\']')"
                   ".open = false")
        p.wait_for_timeout(100)
        self.assertIn(
            "portfolio",
            p.evaluate("new URLSearchParams(location.search).get('closed')"))
        p.go_back()
        p.wait_for_timeout(200)
        self.assertTrue(
            p.evaluate("document.querySelector("
                       "'details[data-tree=\\'portfolio\\']').open"))
        self.assertEqual([], errors, "errores JS en la página")
        p.close()

    def test_fresh_query_manda_sobre_hash(self):
        # spec CORR-002: abrir fresco ?view=cost#habits muestra cost
        # (la query manda; la parte detrás de # no cuenta) y la URL
        # canónica queda sin hash de vista.
        p = self._new_page()
        p.goto(self.url + "?view=cost#habits")
        p.wait_for_timeout(200)
        self.assertEqual("cost", p.get_attribute("body", "data-view"))
        self.assertEqual("", p.evaluate("location.hash"))
        p.close()

    def test_fresh_hash_legado_restaura_y_canonicaliza(self):
        # hash legado sin query: el fallback restaura la vista y la URL
        # queda canónica sin hash de vista (JS activo).
        p = self._new_page()
        p.goto(self.url + "#habits")
        p.wait_for_timeout(200)
        self.assertEqual("habits", p.get_attribute("body", "data-view"))
        self.assertEqual("", p.evaluate("location.hash"))
        shared = p.evaluate("window.__fpa.shareUrl()")
        self.assertNotIn("#", shared)
        self.assertIn("view=habits", shared)
        p.close()

    def test_invalidos_ignorados_sin_perder_estado(self):
        # parámetros inválidos ignorados: view inválido → default; un
        # view válido con período inválido conserva la vista (cero
        # pérdidas de estado).
        p = self._new_page()
        p.goto(self.url + "?view=no-existe&period=zzz")
        p.wait_for_timeout(200)
        self.assertEqual("summary", p.get_attribute("body", "data-view"))
        self.assertEqual("all", p.input_value("#period-select"))
        p.goto(self.url + "?view=habits&period=bogus")
        p.wait_for_timeout(200)
        self.assertEqual("habits", p.get_attribute("body", "data-view"))
        self.assertEqual("all", p.input_value("#period-select"))
        p.close()

    def test_url_copiada_sin_hash_de_vista(self):
        # navegar por tabs nunca deja hash de vista en la URL: la query
        # va antes de cualquier fragmento y la URL es compartible tal cual.
        p = self._new_page()
        p.goto(self.url)
        p.wait_for_timeout(200)
        p.click('.tab[data-view="habits"]')
        p.wait_for_timeout(200)
        self.assertEqual("", p.evaluate("location.hash"))
        self.assertIn("view=habits", p.evaluate("location.search"))
        p.close()


if __name__ == "__main__":
    unittest.main()
