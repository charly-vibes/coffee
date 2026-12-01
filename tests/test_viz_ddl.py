#!/usr/bin/env python3
"""test_viz_ddl.py — rótulos humanos y ausencias legibles en el dashboard
DDL (coffe-tmm.11):

- 0 literales None/null como valores: la ausencia es n/a + razón en
  español (patrón FPA-008 _na_cell de viz_fpa_*).
- el denominador desconocido (interactions) nunca se convierte en 0 ni
  en una tasa inventada.
- los headings no exponen ids crudos (errors_api_per_100,
  n_insuficiente): lo visible es nombre + unidad en español y el id
  crudo viaja en atributos data-* (contrato de datos/export intacto).
"""
import importlib.util
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

_spec = importlib.util.spec_from_file_location(
    "viz_ddl", REPO / "scripts" / "viz-ddl.py")
viz_ddl = importlib.util.module_from_spec(_spec)
sys.modules["viz_ddl"] = viz_ddl
_spec.loader.exec_module(viz_ddl)


def _row(repo, month, metrics, tags):
    """Fila de monthly[] sintética con la forma del panel: métricas +
    src {campo: tag}; las razones van en row["reasons"]."""
    row = {"repo": repo, "month": month}
    row.update(metrics)
    row["src"] = dict(tags)
    return row


class AusenciasLegiblesTest(unittest.TestCase):
    """coffe-tmm.11: 0 literales None/null; n/a + razón en español;
    denominador desconocido nunca 0 ni tasa inventada."""

    def test_valor_cero_es_cero_visible_no_na(self):
        """Un 0 real es un dato (no se disfraza de ausencia)."""
        row = _row("wai", "2026-01", {"errors_api_per_100": 0.0},
                   {"errors_api_per_100": "reported"})
        cell = viz_ddl._cell(row, "errors_api_per_100")
        self.assertIn("0.00", cell)
        self.assertNotIn("n/a", cell)
        self.assertNotIn("None", cell)

    def test_none_es_na_con_razon_conocida_en_espanol(self):
        row = _row("wai", "2026-01", {"errors_api_per_100": None},
                   {"errors_api_per_100": "missing"})
        row["reasons"] = {"errors_api_per_100": "missing"}
        cell = viz_ddl._cell(row, "errors_api_per_100")
        self.assertIn("n/a", cell)
        self.assertIn("sin datos en el reporte", cell)  # razón humanizada
        self.assertNotIn("None", cell)
        # contrato: la razón cruda del JSON queda inspeccionable
        self.assertIn('data-raw-reason="missing"', cell)

    def test_razon_desconocida_se_preserva_cruda(self):
        """Un motivo que el mapa no conoce se muestra tal cual (crudo en
        data-raw-reason, visible sin traducción inventada)."""
        row = _row("wai", "2026-01", {"fix_ratio": None},
                   {"fix_ratio": "missing"})
        row["reasons"] = {"fix_ratio": "rate_limit"}
        cell = viz_ddl._cell(row, "fix_ratio")
        self.assertIn("n/a", cell)
        self.assertIn('data-raw-reason="rate_limit"', cell)
        self.assertIn("rate_limit", cell)
        self.assertNotIn("None", cell)

    def test_denominador_interacciones_none_nunca_cero(self):
        """interactions None: el denominador es n/a (con razón) y las
        tasas quedan n/a — jamás 0 ni una tasa inventada."""
        report = {"metadata": {}, "repos": [], "monthly": [
            _row("wai", "2026-01",
                 {"interactions": None, "errors_api_per_100": None,
                  "errors_terapia_per_100": None},
                 {"errors_api_per_100": "missing",
                  "errors_terapia_per_100": "missing"}),
        ], "analysis": {"its": [], "did": [], "dose_response": []}}
        report["monthly"][0]["reasons"] = {"interactions": "missing"}
        html = viz_ddl.view_errores(report)
        self.assertNotIn("None", html, "literal None impreso como valor")
        self.assertNotIn("0.00", html, "tasa o denominador inventado")
        self.assertGreaterEqual(html.count("n/a"), 3)  # denominador + 2 tasas


class HeadingsHumanosTest(unittest.TestCase):
    """coffe-tmm.11: los headings muestran nombre + unidad en español;
    el id crudo solo viaja en atributos data-*."""

    REPORT = {
        "metadata": {}, "repos": [],
        "monthly": [_row("wai", "2026-01",
                         {"revert_ratio": 0.1, "fix_ratio": 0.9,
                          "test_commit_ratio": 0.5, "ah_check_findings": 3},
                         {"revert_ratio": "reported", "fix_ratio": "reported",
                          "test_commit_ratio": "reported",
                          "ah_check_findings": "reported"})],
        "analysis": {"its": [], "did": [],
                     "dose_response": [
                         {"metric": "errors_api_per_100",
                          "spearman_rho": None, "n": 2,
                          "reason": "n_insuficiente", "points": []}]},
    }

    def test_calidad_headings_sin_ids_crudos(self):
        html = viz_ddl.view_calidad(self.REPORT)
        for mid in ("revert_ratio", "fix_ratio", "test_commit_ratio",
                    "ah_check_findings"):
            self.assertIn(f'data-metric="{mid}"', html,
                          f"contrato: {mid} debe quedar en data-metric")
            self.assertNotIn(f">{mid}<", html,
                             f"heading crudo {mid} visible (coffe-tmm.11)")
        self.assertIn("fracción de commits revertidos", html)

    def test_errores_headings_con_unidad(self):
        html = viz_ddl.view_errores(self.REPORT)
        self.assertIn("errores de API por 100 interacciones", html)
        self.assertIn('data-metric="errors_api_per_100"', html)
        self.assertNotIn(">errors_api_per_100<", html)

    def test_dosis_respuesta_heading_y_razon_humanos(self):
        entry = self.REPORT["analysis"]["dose_response"][0]
        html = viz_ddl._dose_block(entry)
        self.assertIn("muestra insuficiente", html)  # n_insuficiente humano
        self.assertIn('data-raw-reason="n_insuficiente"', html)
        self.assertIn("errores de API por 100 interacciones", html)
        self.assertNotIn(">errors_api_per_100<", html)
        self.assertNotIn("None", html)


if __name__ == "__main__":
    unittest.main(verbosity=1)
