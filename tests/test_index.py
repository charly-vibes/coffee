#!/usr/bin/env python3
"""Tests de viz-index.py (generador del index.html de Pages).

Cubre:
- build_stats: cifras derivadas del reporte/charges (función pura)
- render: enlaces a los 5 dashboards + JSON, título coffee, sin entradas
  retiradas (v2 sin filtrar, tool_timeline), determinismo byte-a-byte
- anuncio retro (coffe-tmm.13): sin <marquee> obsoleto; con
  prefers-reduced-motion queda 0 movimiento y texto completo sin recorte;
  en modo normal, botón nativo pausa/reanudar con aria-pressed
"""

import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "viz_index", ROOT / "scripts" / "viz-index.py")
viz_index = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(viz_index)

FIXTURE_REPORT = {
    "metadata": {
        "date_range": {"start": "2026-01-11", "end": "2026-09-20"},
        "total_interactions": 141851,
        "total_projects": 42,
    },
    # providers reales por mes (coffe-wy4b): NO son las lanes de charges
    "monthly": {
        "2026-08": {"providers": {"amp": {}, "openrouter": {}}},
        "2026-09": {"providers": {"amp": {}, "claude-cli": {},
                                  "codex": {}, "openrouter": {}}},
    },
}
FIXTURE_CHARGES = {"description": "ledger", "providers": {"claude-cli": [], "codex": []}}
# shape legacy: sin providers mensuales
LEGACY_REPORT = {
    "metadata": {
        "date_range": {"start": "2026-01-11", "end": "2026-09-20"},
        "total_interactions": 141851,
        "total_projects": 42,
    }
}

# Nombre llano del dashboard (coffe-gen.2): valor del config real.
SITE_NAME = "Uso y costos de IA"


class TestBuildStats(unittest.TestCase):
    def test_derives_all_figures_from_report(self):
        s = viz_index.build_stats(FIXTURE_REPORT, FIXTURE_CHARGES)
        self.assertEqual(s["interacciones"], 141851)
        self.assertEqual(s["proyectos"], 42)
        self.assertEqual(s["actualizado"], "2026-09-20")
        self.assertEqual(s["edicion"], "Septiembre 2026")
        self.assertEqual(s["proveedores"], 4)  # reales del reporte, no las 2 lanes de charges

    def test_legacy_report_without_monthly_providers_uses_charges(self):
        """Reporte legacy sin providers mensuales → camino viejo de charges."""
        s = viz_index.build_stats(LEGACY_REPORT, FIXTURE_CHARGES)
        self.assertEqual(s["proveedores"], 2)

    def test_without_charges_zero_providers(self):
        """Sin providers mensuales y sin charges → 0."""
        s = viz_index.build_stats(LEGACY_REPORT, None)
        self.assertEqual(s["proveedores"], 0)


class TestRender(unittest.TestCase):
    def setUp(self):
        self.html = viz_index.render(viz_index.build_stats(FIXTURE_REPORT, FIXTURE_CHARGES), SITE_NAME)

    def test_links_dashboards_and_json(self):
        for href in ("data/fpa-dashboard.html", "data/fpa-guide.html",
                     "data/gantt-multitasking.html",
                     "data/context-dashboard.html",
                     "data/ddl-dashboard.html",
                     "data/usage_report_v3.json"):
            self.assertIn(f'href="{href}"', self.html)

    def test_links_every_data_html(self):
        """Guard: todo dashboard HTML publicado en data/ aparece en el
        índice (los guardas finos viven en tests/test_site_nav.py)."""
        for page in sorted((ROOT / "data").glob("*.html")):
            self.assertIn(f'href="data/{page.name}"', self.html)

    def test_insights_eliminado_del_indice(self):
        """coffe-gen.5: el dashboard de insights se elimina — ni entrada
        en el índice ni HTML publicado."""
        self.assertNotIn("data/dashboard.html", self.html)
        self.assertNotIn("insights", self.html)
        self.assertFalse(
            (ROOT / "data" / "dashboard.html").exists(),
            "data/dashboard.html debe estar eliminado del repo/deploy")
        self.assertFalse(
            (ROOT / "scripts" / "viz-dashboard.py").exists(),
            "scripts/viz-dashboard.py debe estar eliminado del repo")

    def test_no_retired_entries(self):
        self.assertNotIn("usage_report_v2.json", self.html)
        self.assertNotIn("tool_timeline.json", self.html)
        self.assertNotIn("¡NUEVO!", self.html)

    def test_title_is_coffee(self):
        self.assertIn("<title>coffee — tracking de uso de IA</title>", self.html)
        self.assertNotIn("coffe ", self.html.replace("coffee ", ""))

    def test_anuncio_carries_dataset_figures(self):
        # derivado del reporte, no hardcodeado: la fecha es date_range.end
        # y las interacciones el total del metadata (cambia con cada regen)
        end = FIXTURE_REPORT["metadata"]["date_range"]["end"]
        total = f"{FIXTURE_REPORT['metadata']['total_interactions']:,}".replace(",", ",")
        self.assertIn(f"datos actualizados al {end}", self.html)
        self.assertIn(f"{total} interacciones", self.html)

    def test_deterministic(self):
        again = viz_index.render(viz_index.build_stats(FIXTURE_REPORT, FIXTURE_CHARGES), SITE_NAME)
        self.assertEqual(self.html, again)


class TestAnuncioAccesible(unittest.TestCase):
    """coffe-tmm.13: el anuncio retro sin movimiento forzado ni recorte.

    El <marquee> era scroll continuo sin control (elemento obsoleto).
    Contrato: con prefers-reduced-motion: reduce → 0 movimiento y texto
    completo visible (wrap, sin recorte); en modo normal → botón nativo
    de pausa/reanudar (teclado: Enter/Espacio; toque: tap) con estado en
    aria-pressed. La media query CSS maneja el cambio de preferencia en
    vivo; el JS nunca lee matchMedia.
    """

    def setUp(self):
        self.html = viz_index.render(viz_index.build_stats(FIXTURE_REPORT, FIXTURE_CHARGES), SITE_NAME)

    def _css(self):
        return self.html.split("<style>")[1].split("</style>")[0]

    def test_sin_elemento_marquee(self):
        self.assertNotIn("<marquee", self.html)

    def test_franja_amarilla_conservada(self):
        # misma franja del tema: la estética 90s no cambia (bd tmm)
        bloque = self._css().split(".anuncio {")[1].split("}")[0]
        self.assertIn("background: var(--yellow)", bloque)
        self.assertIn("border: 2px inset #fff", bloque)

    def test_media_query_reduce_apaga_la_animacion(self):
        mq = self._css().split("@media (prefers-reduced-motion: reduce)")[1].split("}")[0]
        self.assertIn("animation: none", mq)
        # sin recorte: al quedar estático el texto envuelve en vez de
        # desbordar el clip horizontal
        self.assertIn("white-space: normal", mq)

    def test_boton_pausa_nativo_con_estado_aria(self):
        self.assertIn('<button type="button" id="anuncio-pausa"', self.html)
        self.assertIn('aria-pressed="false"', self.html)
        self.assertIn('aria-controls="anuncio-pista"', self.html)
        self.assertIn('id="anuncio-pista"', self.html)

    def test_pausa_manual_mismo_tratamiento_que_reduce(self):
        css = self._css()
        self.assertIn(".anuncio.pausado .anuncio-pista { animation: none; white-space: normal; }", css)
        # el duplicado que alimenta el bucle se oculta al pausar: una sola
        # copia visible/leíble
        self.assertIn(".anuncio.pausado .anuncio-texto + .anuncio-texto { display: none; }", css)

    def test_texto_del_anuncio_intacto(self):
        self.assertIn("firma nuestro guestbook", self.html)
        self.assertIn("Netscape Navigator 4.0", self.html)
        end = FIXTURE_REPORT["metadata"]["date_range"]["end"]
        self.assertIn(f"datos actualizados al {end}", self.html)

    def test_toggle_actualiza_aria_pressed(self):
        self.assertIn("classList.toggle('pausado')", self.html)
        self.assertIn("setAttribute('aria-pressed'", self.html)


class TestGoldenRealData(unittest.TestCase):
    """El index generado desde el dataset real es estable byte-a-byte."""

    def test_real_dataset_renders(self):
        report = json.loads((ROOT / "data" / "usage_report_v3.json").read_text())
        html = viz_index.render(viz_index.build_stats(report, None), SITE_NAME)
        end = report["metadata"]["date_range"]["end"]
        self.assertIn(f"datos actualizados al {end}", html)
        self.assertNotIn("{", html.split('id="anuncio-pista"')[1].split("</div>")[0])


if __name__ == "__main__":
    unittest.main()
