"""Tests de ops.subscription (scripts/agent_metrics_ops_subscription.py) —
epic coffe-a5v, hijo coffe-9fp: utilización de suscripción sobre insumos
sintéticos, sin logs reales.
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import agent_metrics_ops_subscription as sub  # noqa: E402

CONFIG = {
    "subscriptions": {
        "claude-cli": [
            {"start": "2026-04-01", "end": "2026-04-30",
             "label": "Max $100/mes", "monthly_fee": 100.0},
        ],
    },
}
MAPPING = sub.compile_mapping([
    {"priority": 10, "pattern": "claude", "family": "claude-cli", "version": "v"},
    {"priority": 20, "pattern": "gpt", "family": "codex", "version": "v"},
])


def row(source, day, model, cost):
    return {"source": source, "day": day, "model": model, "cost_effective": cost}


class TestUtilization(unittest.TestCase):
    def test_utilization_math(self):
        spend = [row("claude-cli", "2026-04-10", "claude-sonnet", 25.0),
                 row("claude-cli", "2026-04-20", "claude-sonnet", 50.0)]
        out = sub.compute_subscription(spend, CONFIG, MAPPING)
        p = out["periods"][0]
        self.assertEqual(p["cost_imputed"], 75.0)
        self.assertEqual(p["utilization"], 0.75)
        # headroom_daily = (100 - 75) / 30 días
        self.assertAlmostEqual(p["headroom_daily"], 25.0 / 30, places=2)
        self.assertNotIn("reason", p)

    def test_fee_zero_null_with_reason(self):
        cfg = {"subscriptions": {"codex": [
            {"start": "2026-10-06", "end": "2026-11-06", "label": "trial", "monthly_fee": 0}]}}
        spend = [row("codex", "2026-10-10", "gpt-5", 12.0)]
        out = sub.compute_subscription(spend, cfg, MAPPING)
        p = out["periods"][0]
        self.assertIsNone(p["utilization"])
        self.assertIn(sub.NO_FEE_REASON, p["reason"])
        self.assertEqual(p["cost_imputed"], 12.0)

    def test_absent_config_lists_all_models(self):
        spend = [row("claude-cli", "2026-04-10", "claude-sonnet", 5.0),
                 row("codex", "2026-04-11", "gpt-5", 3.0)]
        out = sub.compute_subscription(spend, {}, MAPPING)
        self.assertEqual(out["periods"], [])
        self.assertEqual(len(out["models_without_period"]), 2)
        self.assertTrue(all(m["reason"] == sub.NO_CONFIG_REASON
                            for m in out["models_without_period"]))

    def test_period_filter_respected(self):
        spend = [row("claude-cli", "2026-04-05", "claude-sonnet", 10.0),
                 row("claude-cli", "2026-05-05", "claude-sonnet", 99.0),
                 row("codex", "2026-04-05", "gpt-5", 7.0)]
        out = sub.compute_subscription(spend, CONFIG, MAPPING)
        self.assertEqual(out["periods"][0]["cost_imputed"], 10.0)

    def test_provider_scoped_period_filters_by_model_family(self):
        """coffe-9ev: entrada de suscripción con campo `provider` (familia del
        model_mapping) suma solo sesiones cuya familia matchea — fuente de
        sesión irrelevante (GLM llega vía pi, compartido con deepseek).
        RED-first: hoy compute_subscription filtra solo por source."""
        mapping = sub.compile_mapping([
            {"priority": 10, "pattern": "z-ai/glm|glm-", "family": "glm", "version": "v"},
            {"priority": 20, "pattern": "deepseek", "family": "deepseek", "version": "v"},
        ])
        cfg = {"subscriptions": [
            {"source": "glm-plan", "provider": "glm", "start": "2026-11-01",
             "end": "2026-11-30", "label": "GLM Coding Plan Pro $80/mes",
             "monthly_fee": 80.0},
        ]}
        spend = [row("pi", "2026-11-05", "z-ai/glm-5.3-flash", 30.0),
                 row("pi", "2026-11-10", "glm-5.3-flash", 20.0),
                 row("pi", "2026-11-12", "deepseek-v4.1-flash-1017", 99.0),
                 row("pi", "2026-12-01", "z-ai/glm-5.3-flash", 50.0)]
        out = sub.compute_subscription(spend, cfg, mapping)
        p = out["periods"][0]
        self.assertEqual(p["cost_imputed"], 50.0)  # solo glm dentro del período
        self.assertEqual(p["utilization"], 0.625)
        # deepseek queda sin período; los glm cubiertos
        wo = {m["model"] for m in out["models_without_period"]}
        self.assertIn("deepseek-v4.1-flash-1017", wo)
        self.assertNotIn("z-ai/glm-5.3-flash", wo)

    def test_models_without_period_populated(self):
        spend = [row("claude-cli", "2026-04-05", "claude-sonnet", 1.0),
                 row("amp", "2026-04-05", "amp", 2.0),
                 row("gemini-cli", "2026-04-05", "gemini", 3.0)]
        out = sub.compute_subscription(spend, CONFIG, MAPPING)
        unmapped = {m["model"] for m in out["models_without_period"]}
        self.assertIn("amp", unmapped)
        self.assertIn("gemini", unmapped)
        self.assertNotIn("claude-sonnet", unmapped)
        self.assertTrue(all(m["reason"] == sub.NO_MODEL_REASON
                            for m in out["models_without_period"]))

    def test_provenance_and_coverage_emitted(self):
        spend = [row("claude-cli", "2026-04-01", "claude-sonnet", 10.0),
                 row("claude-cli", "2026-04-02", "claude-sonnet", 10.0)]
        out = sub.compute_subscription(spend, CONFIG, MAPPING)
        self.assertEqual(out["provenance"], {"subscription": "derived"})
        cov = out["coverage"][0]
        # 2 días con gasto de 30 del período → 6.7%
        self.assertAlmostEqual(cov["coverage_pct"], 100.0 * 2 / 30, places=1)
        self.assertIsNone(cov["reason"])

    def test_headroom_null_without_bounds(self):
        cfg = {"subscriptions": {"claude-cli": [
            {"start": None, "end": None, "label": "sin fechas", "monthly_fee": 50.0}]}}
        out = sub.compute_subscription([], cfg, MAPPING)
        p = out["periods"][0]
        self.assertIsNone(p["headroom_daily"])
        self.assertIn(sub.NO_BOUNDS_REASON, p["reason"])


class TestQwenCreditLane(unittest.TestCase):
    """coffe-9of8: lane notional de créditos qwen-token-plan-individual."""

    def _qwen_mapping(self):
        return sub.compile_mapping([
            {"priority": 10, "pattern": "qwen|deepseek",
             "family": "qwen-token-plan-individual", "version": "v"},
        ])

    def _qwen_cfg(self):
        return {"subscriptions": {"qwen-token-plan-individual": [
            {"start": "2026-11-01", "end": "2026-11-30",
             "label": "Token Plan Individual (notional, créditos)",
             "monthly_fee": None, "promo": True,
             "credits": {"night_window": {"start": "22:00", "end": "08:00",
                                          "tz": "UTC+8"},
                         "night_factors": {"qwen3.8-max": 0.4,
                                           "qwen3.8-flash": 0.4,
                                           "deepseek-v4.1-flash-1017": 0.5}}}]}}

    def test_qwen_period_present_and_normalized(self):
        # (a) la entrada existe en config/fpa.json real y normaliza completa
        config = json.loads((Path(__file__).resolve().parent.parent
                             / "config" / "fpa.json").read_text(encoding="utf-8"))
        periods = [p for p in sub.subscription_periods(config)
                   if p["source"] == "qwen-token-plan-individual"]
        self.assertEqual(len(periods), 1)
        p = periods[0]
        self.assertEqual((p["start"], p["end"]), ("2026-11-01", "2026-11-30"))
        self.assertIsNone(p["monthly_fee"])  # notional-unpriced: no se inventa
        self.assertTrue(p["promo"])  # limited-time, validez no publicada
        credits = p["credits"]
        self.assertEqual(credits["night_window"]["tz"], "UTC+8")
        self.assertEqual(credits["night_factors"]["qwen3.8-max"], 0.4)
        self.assertEqual(credits["night_factors"]["deepseek-v4.1-flash-1017"], 0.5)
        self.assertEqual(credits["night_factors"]["auto"], 1.0)
        # $comment vive en la entrada cruda de config (se pierde al normalizar)
        raw = config["subscriptions"]["qwen-token-plan-individual"][0]
        comment = raw.get("$comment", "")
        self.assertIn("notional", comment)

    def test_qwen_lane_never_dollar_imputed(self):
        # (b) utilization n/a con razón — NUNCA cost_effective/fee
        spend = [row("qwen-token-plan-individual", "2026-11-05",
                     "qwen3.8-max", 25.0)]
        out = sub.compute_subscription(spend, self._qwen_cfg(),
                                       self._qwen_mapping())
        p = out["periods"][0]
        self.assertIsNone(p["utilization"])
        self.assertIsNone(p["cost_imputed"])  # no proxy en dólares
        self.assertIsNone(p["headroom_daily"])
        self.assertIn(sub.NO_CREDIT_RATES_REASON, p["reason"])
        self.assertEqual(p["pricing"], "credits_notional")
        self.assertEqual(p["sessions_in_period"], 1)
        # el gasto del lane no contamina el resto ni models_without_period
        self.assertNotIn("qwen3.8-max",
                         {m["model"] for m in out["models_without_period"]})

    def test_night_factor_window_utc8(self):
        # (c) ventana 22:00–08:00 UTC+8, cruza medianoche
        lane = self._qwen_cfg()["subscriptions"]["qwen-token-plan-individual"][0]
        self.assertEqual(sub.night_factor("qwen3.8-max", 23, lane), 0.4)
        self.assertEqual(sub.night_factor("qwen3.8-max", 12, lane), 1.0)
        self.assertEqual(sub.night_factor("deepseek-v4.1-flash-1017", 23, lane), 0.5)
        self.assertEqual(sub.night_factor("auto", 23, lane), 1.0)
        # borde: 22:00 entra, 08:00 sale
        self.assertEqual(sub.night_factor("qwen3.8-flash", 22, lane), 0.4)
        self.assertEqual(sub.night_factor("qwen3.8-flash", 8, lane), 1.0)

    def test_night_factor_ventana_sin_cruce_de_medianoche(self):
        # ventana genérica 09:00–18:00 (w_start < w_end): dentro aplica el
        # factor del modelo, fuera 1.0. La ventana viene de config
        # (night_window), así que el guard del caso genérico es contrato.
        lane = {"credits": {"night_window": {"start": "09:00", "end": "18:00"},
                            "night_factors": {"qwen3.8-max": 0.4}}}
        self.assertEqual(sub.night_factor("qwen3.8-max", 12, lane), 0.4)
        self.assertEqual(sub.night_factor("qwen3.8-max", 9, lane), 0.4)
        self.assertEqual(sub.night_factor("qwen3.8-max", 17, lane), 0.4)
        self.assertEqual(sub.night_factor("qwen3.8-max", 8, lane), 1.0)
        self.assertEqual(sub.night_factor("qwen3.8-max", 18, lane), 1.0)
        self.assertEqual(sub.night_factor("qwen3.8-max", 5, lane), 1.0)


if __name__ == "__main__":
    unittest.main()
