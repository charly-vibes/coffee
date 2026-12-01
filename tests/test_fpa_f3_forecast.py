#!/usr/bin/env python3
"""
test_fpa_f3_forecast.py — FPA-070…077: forecast con run-rate y escenarios,
y render HTML del F3.

Parte de la antigua test_fpa_f3.py (coffe-kav.5); el fixture y el config
viven en tests/test_fpa_f2.py.
"""

import importlib.util
import json
import unittest
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def _load(name, relpath):
    spec = importlib.util.spec_from_file_location(name, REPO / relpath)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


f2 = _load("test_fpa_f2", "tests/test_fpa_f2.py")
viz = f2.viz
CONFIG = f2.CONFIG


class _ForecastBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = f2.f2_fixture()
        cls.model = viz.build_model(cls.fixture, CONFIG)


class TestForecast(_ForecastBase):
    """FPA-070…077: run-rate, escenarios, outlook, mes parcial separado."""

    def test_runrate_media_fme_ultimos_3(self):
        """FPA-070: base = media FME de los últimos 3 meses con datos.
        FME eff: 50, 65, 30×31/10=93 → 69.3333; Q: 100,100,310 → 170."""
        fc = self.model["forecast"]
        self.assertFalse(fc.get("n_a_reason"))
        self.assertAlmostEqual((50.0 + 65.0 + 93.0) / 3, fc["base"]["eff_base"], places=6)
        self.assertAlmostEqual(170.0, fc["base"]["q_base"], places=6)
        self.assertAlmostEqual(fc["base"]["eff_base"] / 170.0,
                               fc["base"]["rate_base"], places=6)
        self.assertEqual(["2026-05", "2026-06", "2026-07"], fc["base"]["months_used"])

    def test_na_con_menos_de_3_meses(self):
        """FPA-070/008: <3 meses → n/a con razón, nunca forecast inventado."""
        fixture = f2.f2_fixture()
        del fixture["monthly"]["2026-05"]
        fc = viz.build_model(fixture, CONFIG)["forecast"]
        self.assertTrue(fc.get("n_a_reason"))
        self.assertIn("3", fc["n_a_reason"])
        self.assertEqual([], fc["rows"])

    def test_formula_efectivo(self):
        """FPA-072: eff_n = base × (1+g)^n × (1+r)."""
        fc = self.model["forecast"]
        out = viz.apply_scenario(fc, 0.10, 0.05, fc["default_plan"])
        base = fc["base"]["eff_base"]
        self.assertAlmostEqual(round(base * 1.1 * 1.05, 2), out["rows"][0]["eff"],
                               places=6)
        self.assertAlmostEqual(round(base * 1.1 ** 2 * 1.05, 2), out["rows"][1]["eff"],
                               places=6)

    def test_formula_cash(self):
        """FPA-073: cash_n = cuota del plan + p2p escalado por volumen."""
        fc = json.loads(json.dumps(self.model["forecast"]))
        fc["base"]["p2p_base"] = 5.0
        out = viz.apply_scenario(fc, 0.10, 0.0, fc["default_plan"])
        fee = next(p["fee"] for p in fc["plans"] if p["key"] == fc["default_plan"])
        self.assertAlmostEqual(fee + 5.0 * 1.1, out["rows"][0]["cash"], places=6)
        self.assertAlmostEqual(fee + 5.0 * 1.1 ** 2, out["rows"][1]["cash"], places=6)
        # el rate change no afecta el cash de suscripción
        out2 = viz.apply_scenario(fc, 0.10, 0.20, fc["default_plan"])
        self.assertAlmostEqual(out["rows"][0]["cash"], out2["rows"][0]["cash"], places=6)

    def test_escenario_default_precalculado(self):
        """F3: filas del escenario default (g=0, r=0) ya vienen en el modelo."""
        fc = self.model["forecast"]
        self.assertAlmostEqual(round(fc["base"]["eff_base"], 2),
                               fc["rows"][0]["eff"], places=6)
        self.assertEqual(len(fc["future_months"]), len(fc["rows"]))
        self.assertEqual({"2026-08", "2026-09", "2026-10", "2026-11", "2026-12"},
                         {r["ym"] for r in fc["rows"]})

    def test_mes_parcial_fila_separada(self):
        """FPA-075: el resto del mes parcial es una fila forecast separada."""
        fc = self.model["forecast"]
        rem = fc["remainder"]
        self.assertEqual("2026-07", rem["ym"])
        # FME 93 − real 30 = 63 de efectivo por devengar
        self.assertAlmostEqual(93.0 - 30.0, rem["eff"], places=6)
        self.assertNotIn(rem["ym"], {r["ym"] for r in fc["rows"]})

    def test_ytd_outlook_vs_budget(self):
        """FPA-074: YTD real + outlook vs presupuesto, con varianza."""
        fc = self.model["forecast"]
        out = fc["outlook"]
        # budget = pro-rata meses del reporte + futuros (ago-dic = 5 meses)
        budget_cash = 100 + 100 + 100 * 10 / 31 + 5 * 100
        self.assertAlmostEqual(budget_cash, out["budget_cash"], places=2)
        outlook_cash = fc["remainder"]["cash"] + sum(r["cash"] for r in fc["rows"])
        ytd_cash = 45.0
        self.assertAlmostEqual(ytd_cash + outlook_cash, out["projected_cash"], places=2)
        self.assertAlmostEqual(out["projected_cash"] - out["budget_cash"],
                               out["variance_cash"], places=2)
        # eff: actual 145 (50+65+30) + resto de julio (63) + meses futuros
        self.assertAlmostEqual(145.0 + fc["remainder"]["eff"]
                               + sum(r["eff"] for r in fc["rows"]),
                               out["projected_eff"], places=2)
        self.assertIn("marker_cash", out)

    def test_outlook_na_sin_runrate(self):
        """FPA-074/008: sin run-rate → outlook n/a con razón."""
        fixture = f2.f2_fixture()
        del fixture["monthly"]["2026-05"]
        fc = viz.build_model(fixture, CONFIG)["forecast"]
        self.assertTrue(fc.get("n_a_reason"))
        self.assertFalse(fc["outlook"])

    def test_actual_vs_forecast_no_solo_color(self):
        """FPA-076: distinción con símbolo + texto, no solo color."""
        fc = self.model["forecast"]
        self.assertEqual("△", fc["remainder"]["marker"]["symbol"])
        self.assertEqual("forecast", fc["remainder"]["marker"]["text"])
        for row in fc["rows"]:
            self.assertEqual("△", row["marker"]["symbol"])

    def test_provenance_assumed(self):
        """FPA-003: forecast y presupuestos derivan de config → assumed."""
        self.assertEqual("assumed", self.model["forecast"]["provenance"])
        self.assertEqual("assumed", self.model["budget"]["provenance"])

    def test_planes_del_config(self):
        """FPA-071 + FPA-082: planes futuros desde las suscripciones del
        config. Al cierre del fixture nada está activo (claude cancelado,
        trial de codex vencido 2026-11-06, glm-plan empieza 2026-11-30)
        → primary por última suscripción vigente = glm-plan (fin
        2026-12-30; coffe-9ev) y default = 'Sin suscripción' (FPA-082)."""
        fc = self.model["forecast"]
        keys = {p["key"] for p in fc["plans"]}
        self.assertIn(fc["default_plan"], keys)
        labels = " ".join(p["label"] for p in fc["plans"])
        self.assertIn("GLM Coding Plan Pro", labels)
        self.assertIn("Sin suscripción", labels)
        self.assertTrue(any(p["key"].endswith(":none") for p in fc["plans"]))
        for p in fc["plans"]:
            self.assertIsInstance(p["fee"], (int, float))

    def test_plan_default_sin_suscripcion_activa(self):
        """FPA-071 + FPA-082/reales: el calendario corregido a facturas no
        tiene ninguna suscripción activa al cierre del fixture (jul-10:
        claude cancelado, codex Free) → plan default = "sin suscripción"
        (fee $0; cash forecast = p2p escalado) y los planes del calendario
        quedan como escenarios hipotéticos."""
        fc = self.model["forecast"]
        default = next(p for p in fc["plans"] if p["key"] == fc["default_plan"])
        self.assertEqual(0.0, default["fee"])
        self.assertIn("sin suscripción", default["label"].lower())
        # los planes reales del calendario siguen listables como escenarios
        self.assertTrue(any(p["fee"] > 0 for p in fc["plans"]))

    def test_apply_scenario_cambia_filas(self):
        """FPA-077: el escenario feedea el recompute sin reload."""
        fc = self.model["forecast"]
        a = viz.apply_scenario(fc, 0.0, 0.0, fc["default_plan"])
        b = viz.apply_scenario(fc, 0.5, 0.0, fc["default_plan"])
        self.assertNotAlmostEqual(a["rows"][0]["eff"], b["rows"][0]["eff"])


class TestNotionalLaneForecast(unittest.TestCase):
    """coffe-9of8: lane notional (monthly_fee null) queda fuera del
    cash-forecast — ni primary ni fallback ni plan; nunca TypeError."""

    @classmethod
    def setUpClass(cls):
        cls.vizf = f2._load("viz_fpa_forecast_f3", "scripts/viz_fpa_forecast.py")

    @staticmethod
    def _cfg_notional():
        return {"subscriptions": {
            "claude-cli": [{"start": "2026-01-01", "end": "2026-02-01",
                            "label": "Max", "monthly_fee": 100}],
            "qwen-token-plan-individual": [
                {"start": "2026-01-01", "end": "2027-01-01",
                 "label": "Token Plan Individual (notional)",
                 "monthly_fee": None, "notional": True}],
        }}

    def test_primary_tool_no_elige_notional(self):
        """La lane notional está activa al cierre y termina más tarde que
        cualquier suscripción real: primary = la de cuota numérica."""
        cfg = self._cfg_notional()
        self.assertEqual("claude-cli", self.vizf._primary_tool(cfg, date(2026, 1, 15)))

    def test_fallback_tool_no_elige_notional(self):
        """El fin de la lane notional (2027-01-01) es el más tardío del
        calendario: igual no compite como última suscripción vigente."""
        cfg = self._cfg_notional()
        self.assertEqual("claude-cli", self.vizf._fallback_tool(cfg))

    def test_fallback_tool_solo_notional_devuelve_none(self):
        """Calendario sin ninguna cuota numérica: None, no TypeError."""
        cfg = {"subscriptions": {"qwen-token-plan-individual": [
            {"start": "2026-01-01", "end": "2027-01-01",
             "label": "Token Plan Individual (notional)",
             "monthly_fee": None, "notional": True}]}}
        self.assertIsNone(self.vizf._fallback_tool(cfg))

    def test_planes_no_incluyen_fee_null(self):
        """Ninguna entrada con monthly_fee null entra a plans como
        escenario de forecast; las cuotas de plans son numéricas."""
        cfg = {"subscriptions": {"qwen-token-plan-individual": [
            {"start": "2026-01-01", "end": "2026-02-01",
             "label": "Token Plan Individual (notional)",
             "monthly_fee": None, "notional": True},
            {"start": "2026-02-01", "end": "2026-03-01",
             "label": "Token Plan Individual", "monthly_fee": 20}]}}
        primary, plans, default_plan = self.vizf._plan_entries(cfg, date(2026, 2, 15))
        self.assertEqual("qwen-token-plan-individual", primary)
        self.assertTrue(plans)
        for p in plans:
            self.assertIsInstance(p["fee"], (int, float))
        self.assertNotIn("Token Plan Individual (notional)",
                         {p["label"] for p in plans})

    def test_default_plan_no_apunta_a_notional_activa(self):
        """La entrada activa al cierre es la notional: default no puede
        apuntar a su key (ausente de plans); cae al plan priced o None."""
        cfg = {"subscriptions": {"qwen-token-plan-individual": [
            {"start": "2026-01-01", "end": "2026-02-01",
             "label": "Token Plan Individual (notional)",
             "monthly_fee": None, "notional": True},
            {"start": "2026-02-01", "end": "2026-03-01",
             "label": "Token Plan Individual", "monthly_fee": 20}]}}
        # cierre dentro de la entrada notional (2026-01-15): activa pero
        # sin cuota ⇒ no default a "qwen-token-plan-individual:0"
        _, plans, default_plan = self.vizf._plan_entries(cfg, date(2026, 1, 15))
        priced_keys = {p["key"] for p in plans
                       if isinstance(p["fee"], (int, float))}
        self.assertNotEqual("qwen-token-plan-individual:0", default_plan)
        if priced_keys:
            self.assertIn(default_plan, priced_keys)
        # cierre dentro de la entrada priced (2026-02-15): default a ella
        _, plans2, default_plan2 = self.vizf._plan_entries(cfg, date(2026, 2, 15))
        self.assertIn(default_plan2, {p["key"] for p in plans2})


class TestRenderF3(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = f2.f2_fixture()
        cls.model = viz.build_model(cls.fixture, CONFIG)
        cls.html = viz.render_html(cls.fixture, CONFIG, generated="2026-09-20 12:00")

    def test_seccion_presupuesto(self):
        self.assertIn('id="budget"', self.html)
        self.assertIn("YTD", self.html)
        self.assertIn('id="budget-cash"', self.html)  # FPA-056: input editable
        self.assertIn('id="budget-eff"', self.html)
        self.assertIn('id="budget-target"', self.html)

    def test_markers_en_tabla(self):
        """FPA-054: símbolo y texto del marker en el HTML."""
        self.assertIn("▼", self.html)
        self.assertIn("bajo", self.html)

    def test_seccion_bridge(self):
        self.assertIn('id="bridge"', self.html)
        self.assertEqual(2, self.html.count('class="wf chart"'))  # un waterfall por par
        self.assertIn("Mix", self.html)
        self.assertIn('id="mix-stack"', self.html)

    def test_eje_truncado_label(self):
        """FPA-067: par truncado lleva la etiqueta visible."""
        model = viz.build_model(self.fixture, CONFIG)
        self.assertIn("axis_label", model["bridge"]["pairs"]["2026-06"])

    def test_seccion_forecast(self):
        self.assertIn('id="forecast"', self.html)
        self.assertIn('id="fc-growth"', self.html)   # FPA-071: inputs escenario
        self.assertIn('id="fc-rate"', self.html)
        self.assertIn('id="fc-plan"', self.html)
        self.assertIn("△", self.html)                 # FPA-076: marker forecast
        self.assertIn("forecast", self.html)

    def test_forecast_na_render(self):
        """FPA-008: sin run-rate la sección muestra la razón, no cifras."""
        fixture = f2.f2_fixture()
        del fixture["monthly"]["2026-05"]
        html = viz.render_html(fixture, CONFIG, generated="2026-09-20 12:00")
        self.assertIn("se requieren 3 meses", html)

    def test_soft_budget_efectivo(self):
        """design.md OQ-1: el presupuesto efectivo se muestra como informativo."""
        self.assertIn("informativo", self.html)

    def test_js_sin_identificadores_prohibidos(self):
        """design.md: las fórmulas JS no exponen claves del modelo crudo."""
        js = self.html.split("<script>")[-1]
        for forbidden in ("cost_effective", "cache_read", "budgets", "fme("):
            self.assertNotIn(forbidden, js)

    def test_determinismo_salvo_timestamp(self):
        a = viz.render_html(self.fixture, CONFIG, generated="T")
        b = viz.render_html(self.fixture, CONFIG, generated="T")
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
