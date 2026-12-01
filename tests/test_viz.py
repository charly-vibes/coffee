#!/usr/bin/env python3
"""Tests de viz-gantt.py: anuncio retro accesible (coffe-tmm.13).

El ex test_viz.py se dividió en archivos por preocupación (test_viz_matriz.py,
test_viz_pages.py, test_viz_ctx_*.py…); este archivo cubre el anuncio del
Gantt —el equivalente al de index.html— según el contrato de coffe-tmm.13:

- sin <marquee> obsoleto (scroll continuo sin control)
- @media (prefers-reduced-motion: reduce) → animación OFF, texto completo
  visible (wrap, sin recorte); reacciona en vivo al cambio del SO
- en modo normal, botón nativo pausa/reanudar (teclado: Enter/Espacio;
  toque: tap) con estado en aria-pressed
- franja amarilla del tema y tipografía intactas
"""

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

_spec = importlib.util.spec_from_file_location(
    "viz_gantt", ROOT / "scripts" / "viz-gantt.py")
viz_gantt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(viz_gantt)


def render_gantt():
    """Render mínimo del TEMPLATE sin tocar data/: mismo encadenado de
    reemplazos que main(), con datos de juguete."""
    return (viz_gantt.TEMPLATE
            .replace("@@THEME_BASE@@", viz_gantt.site_theme.base_css())
            .replace("@@BACK@@", viz_gantt.site_theme.back_link())
            .replace("@@MARGINALIA@@", "")
            .replace("__DATA__", '{"days": [], "matrix": {}}')
            .replace("__SUB__", "render de prueba"))


class TestAnuncioGanttAccesible(unittest.TestCase):
    """coffe-tmm.13 sobre data/gantt-multitasking.html."""

    def setUp(self):
        self.html = render_gantt()

    def _css(self):
        return self.html.split("<style>")[1].split("</style>")[0]

    def test_sin_elemento_marquee(self):
        self.assertNotIn("<marquee", self.html)

    def test_franja_amarilla_conservada(self):
        bloque = self._css().split(".anuncio {")[1].split("}")[0]
        self.assertIn("background: var(--yellow)", bloque)
        self.assertIn("border: 2px inset #fff", bloque)

    def test_media_query_reduce_apaga_la_animacion(self):
        mq = self._css().split("@media (prefers-reduced-motion: reduce)")[1].split("}")[0]
        self.assertIn("animation: none", mq)
        self.assertIn("white-space: normal", mq)

    def test_boton_pausa_nativo_con_estado_aria(self):
        self.assertIn('<button type="button" id="anuncio-pausa"', self.html)
        self.assertIn('aria-pressed="false"', self.html)
        self.assertIn('aria-controls="anuncio-pista"', self.html)

    def test_pausa_manual_mismo_tratamiento_que_reduce(self):
        css = self._css()
        self.assertIn(".anuncio.pausado .anuncio-pista { animation: none; white-space: normal; }", css)
        self.assertIn(".anuncio.pausado .anuncio-texto + .anuncio-texto { display: none; }", css)

    def test_texto_del_anuncio_intacto(self):
        self.assertIn("NUEVO: modo activo/inactivo", self.html)
        self.assertIn("hasta 12 proyectos simultáneos", self.html)
        self.assertIn("Netscape Navigator 4.0", self.html)

    def test_toggle_actualiza_aria_pressed(self):
        self.assertIn("classList.toggle('pausado')", self.html)
        self.assertIn("setAttribute('aria-pressed'", self.html)


class TestGanttDetalleTecladoToque(unittest.TestCase):
    """coffe-tmm.6: detalle del Gantt por toque y teclado, con readout
    persistente (patrón FPA-175 de scripts/viz_fpa_render_script.py:
    tap/focus/hover escriben en un contenedor con el mismo body del
    tooltip, roving selection — 1 solo tab stop para la grilla)."""

    def setUp(self):
        self.html = render_gantt()
        self.css = self.html.split("<style>")[1].split("</style>")[0]
        self.js = "".join(
            s.split("</script>")[0]
            for s in self.html.split("<script>")[1:])

    def test_readout_persistente_aria_live(self):
        self.assertIn('id="readout"', self.html)
        self.assertIn('aria-live="polite"', self.html)

    def test_toque_en_celda_selecciona_y_actualiza_readout(self):
        self.assertIn("addEventListener('click'", self.js)
        self.assertIn("classList.add('sel')", self.js)
        # el readout recibe exactamente el mismo body que arma el tooltip
        self.assertIn("cellBody(el)", self.js)
        self.assertIn("readout.innerHTML", self.js)

    def test_navegacion_teclado_roving(self):
        # un solo tab stop: la grilla es focusable, las celdas NO
        self.assertIn('id="grid" class="grid" tabindex="0"', self.html)
        cell_tpl = '<div class="cell'
        i = self.js.find(cell_tpl)
        self.assertNotIn("tabindex", self.js[i:i + 200])
        for k in ("ArrowRight", "ArrowLeft", "ArrowDown", "ArrowUp", "Home", "End"):
            self.assertIn(f"key === '{k}'", self.js)
        self.assertIn("addEventListener('keydown'", self.js)
        self.assertIn("scrollIntoView", self.js)

    def test_escape_y_click_afuera_limpian(self):
        self.assertIn("key === 'Escape'", self.js)
        self.assertIn("readout.innerHTML = ''", self.js)
        self.assertIn("closest('#grid')", self.js)

    def test_foco_visible(self):
        sel = self.css.split(".cell.sel")[1].split("}")[0]
        self.assertIn("outline", sel)
        self.assertIn(":focus-visible", self.css)

    def test_hover_mousemove_conservado(self):
        self.assertIn("addEventListener('mousemove'", self.js)
        self.assertIn("tip.style.display = 'block'", self.js)

    def test_sticky_labels_conservadas(self):
        label = self.css.split(".label {")[1].split("}")[0]
        self.assertIn("position: sticky", label)
        self.assertIn("left: 0", label)


if __name__ == "__main__":
    unittest.main()
