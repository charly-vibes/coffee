#!/usr/bin/env python3
"""
test_pricing_hosts.py — coffe-98w: per-model pricing verificado + pricing
host-aware.

Test-first del ticket coffe-98w (casos rojo):
- deepseek cache_read al valor verificado ($0.006/M peak = 6e-09/token;
  off-peak $0.003/M sin codificar: el pipeline no soporta tiers horarios).
- Canal openrouter: coste mensual = suma de cost_total REPORTADO por el
  export de actividad (provenance reported), con el valor imputado al lado
  (contraparte host-blind) — nunca un fantasma de ~$70/mo.
- GLM enrutado por OpenRouter NO toma precio de lista/default en la ruta
  de estimación local (cost 0 + provenance "missing"; el canal lo reporta
  el export).
- Mapeo host-aware: deepseek-v4.1-flash-1017 vía QwenCloud → familia qwen
  (no deepseek direct); vía genérica sigue deepseek.
- Lane qwen: night_factors 60% off (factor 0.4) verificados 2026-12-01
  (docs.qwencloud.com), ventana 22:00–08:00 UTC+8.

Evidencia cruda (archivada, coffe-98w): ak/ryan/archive/catitas/data/raw/
subscription-subsidies/openrouter_activity_2026-11-30.csv (38,403
generaciones, 2026-11, $0.4364 facturados) + openrouter-activity-2026-11-
analysis.md.
"""

import csv
import importlib.util
import json
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TRACKER_PATH = REPO / "scripts" / "usage-tracker.py"
CONFIG = json.loads((REPO / "config" / "fpa.json").read_text())

# Reportado por el export (análisis coffe-98w): canal openrouter 2026-11.
REPORTED_OPENROUTER_2026_11 = 0.4364


def load_tracker():
    spec = importlib.util.spec_from_file_location("usage_tracker_pricing_hosts",
                                                  TRACKER_PATH)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


ut = load_tracker()


def _load_ops_subscription():
    spec = importlib.util.spec_from_file_location(
        "agent_metrics_ops_subscription_pricing_hosts",
        REPO / "scripts" / "agent_metrics_ops_subscription.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


ROW_DEFAULTS = {
    "source": "test", "tool": "test", "model_raw": "x",
    "model_family": "other", "model_version": "unknown",
    "project": "charly-coffee", "ts": "2026-11-10T14:23:00+00:00",
    "input_tokens": 1000, "output_tokens": 500,
    "cache_read_tokens": 0, "cache_write_tokens": 0,
    "cost_effective": 0.0,
}


def row(overrides=None):
    """Row sintético con el shape exacto que producen los extractores."""
    o = dict(ROW_DEFAULTS)
    o.update(overrides or {})
    ts = o.pop("ts")
    return {
        **o,
        "timestamp": ts,
        "hour": ut.hour_key(ut.parse_ts(ts)),
    }


class TestDeepseekCacheRead(unittest.TestCase):
    """(c) coffe-98w: cache_read deepseek al valor oficial verificado."""

    def test_config_cache_read_corrected(self):
        rates = CONFIG["model_pricing"]["versions"][0]["rates"]["deepseek"]["v4-flash"]
        # $0.006 / M peak = 6e-09 / token (antes 3e-08 = 10x off-peak).
        self.assertEqual(rates["cache_read"], 6e-09)
        self.assertEqual(rates["input"], 3e-07)
        self.assertEqual(rates["output"], 1.2e-06)

    def test_fallback_matches_config(self):
        fb = ut._FALLBACK_MODEL_PRICING["deepseek"]["v4-flash"]
        cfg = CONFIG["model_pricing"]["versions"][0]["rates"]["deepseek"]["v4-flash"]
        self.assertEqual(fb, cfg)

    def test_estimate_uses_corrected_rate(self):
        # 1M tokens de cache_read a $0.006/M = $0.006
        cost = ut.estimate_cost("deepseek", "v4-flash", 0, 0,
                                cache_read=1_000_000)
        self.assertAlmostEqual(cost, 0.006, places=6)


class TestOpenrouterChannelReported(unittest.TestCase):
    """(a) coffe-98w: canal openrouter por mes = cost_total reportado por
    el export, con el valor imputado al lado (delta visible)."""

    def test_reported_matches_export_sum(self):
        rec = ut.channel_reported_by_month()
        self.assertIn("openrouter", rec)
        self.assertIn("2026-11", rec["openrouter"])
        entry = rec["openrouter"]["2026-11"]
        self.assertAlmostEqual(entry["reported_cost"],
                               REPORTED_OPENROUTER_2026_11, delta=0.001)
        self.assertEqual(entry["generations"], 38403)

    def test_record_cites_source_and_tolerance(self):
        rec = ut.channel_reported_by_month()
        entry = rec["openrouter"]["2026-11"]
        self.assertIn("openrouter_activity_2026-11-30.csv", entry["source"])
        self.assertTrue(Path(entry["source"]).exists())
        self.assertIn("tolerance_pct", entry)

    def test_missing_export_failsoft(self):
        """Export ausente/ilegible → entrada fail-soft con razón
        'unavailable' y reported None (FPA-008: ausente con razón, nunca
        reported inventado); no crashea channel_reported_by_month."""
        missing = REPO / "data" / "_no-such-openrouter-export.csv"
        orig = ut.CHANNEL_REPORTED_EXPORTS
        ut.CHANNEL_REPORTED_EXPORTS = {("openrouter", "2026-11"): missing}
        try:
            rec = ut.channel_reported_by_month()
        finally:
            ut.CHANNEL_REPORTED_EXPORTS = orig
        entry = rec["openrouter"]["2026-11"]
        self.assertIsNone(entry["reported_cost"])
        self.assertIn("unavailable", entry["reason"])

    def test_imputed_shown_side_by_side(self):
        """El valor imputado (contraparte host-blind) va al lado del
        reportado: el sesgo queda visible, no horneado en silencio.

        Definición del counterfactual: TODO el canal al precio que la ruta
        genérica (host-blind) resolvería — glm sin tarifa → default_rates
        $3/M in, $0.3/M cache, $15/M out. El ledger histórico imputaba
        menos ($70.74 en coffe-98w) porque solo imputaba las filas sin
        cost.total; el counterfactual es el techo del sesgo. En cualquier
        definición, ≫ que los $0.4364 reportados."""
        rec = ut.channel_reported_by_month()
        entry = rec["openrouter"]["2026-11"]
        self.assertIn("imputed_counterfactual_cost", entry)
        self.assertGreater(entry["imputed_counterfactual_cost"],
                           entry["reported_cost"] * 100)

    def test_channel_record_carries_tracker_side(self):
        """El registro cruza con el lado tracker (coste efectivo del canal
        que emite el pipeline) para el mismo mes."""
        rows = [
            row({"provider": "openrouter", "route": "openrouter",
                 "model_raw": "z-ai/glm-5.3-flash", "model_family": "glm",
                 "model_version": "glm-5.3-flash",
                 "cost_provenance": "missing", "cost_effective": 0.0,
                 "input_tokens": 900, "output_tokens": 100}),
            row({"provider": "openrouter", "route": "openrouter",
                 "model_raw": "z-ai/glm-5.3-flash", "model_family": "glm",
                 "model_version": "glm-5.3-flash",
                 "cost_provenance": "reported", "cost_effective": 0.01,
                 "input_tokens": 900, "output_tokens": 100}),
        ]
        report = ut.aggregate(rows, [])
        rec = ut.channel_reported_by_month(report["monthly"])
        entry = rec["openrouter"]["2026-11"]
        self.assertIn("cost_effective_tracker", entry)
        # solo la fila reported aporta: la missing NO se imputa (coffe-98w)
        self.assertAlmostEqual(entry["cost_effective_tracker"], 0.01, places=6)

    def test_openrouter_channel_no_phantom(self):
        """(3) filas openrouter sin coste NO se imputan: el canal deja de
        mostrar el fantasma de ~$70/mo."""
        rows = [
            row({"provider": "openrouter", "route": "openrouter",
                 "model_raw": "z-ai/glm-5.3-flash", "model_family": "glm",
                 "model_version": "glm-5.3-flash",
                 "input_tokens": 58_100_000, "output_tokens": 2_900_000,
                 "cache_read_tokens": 2_667_000_000}),
        ]
        report = ut.aggregate(rows, [])
        prov = report["monthly"]["2026-11"]["providers"]["openrouter"]
        self.assertEqual(prov["cost_effective"], 0.0)


class TestGlmOpenrouterNoListRates(unittest.TestCase):
    """(b) coffe-98w: GLM enrutado por OpenRouter no toma precio de
    lista/default en la ruta de estimación local."""

    def test_estimate_cost_host_openrouter_no_impute(self):
        ut.reset_default_rates_fallbacks()
        cost = ut.estimate_cost("glm", "glm-5.3-flash", 1_000_000, 1_000_000,
                                cache_read=1_000_000, host="openrouter")
        self.assertEqual(cost, 0.0)
        # sin fallback a default_rates: el "rate" no existe, no se inventa
        self.assertEqual(ut.default_rates_fallbacks(), {})

    def test_estimate_row_cost_missing_provenance(self):
        cost, prov = ut.estimate_row_cost(
            (1000, 500, 10_000, 0), ("glm", "glm-5.3-flash"),
            ut.parse_ts("2026-11-10T14:23:00+00:00"), host="openrouter")
        self.assertEqual((cost, prov), (0.0, "missing"))

    def test_generic_path_unchanged_without_host(self):
        """Filas sin host (z.ai directo, legacy) siguen la ruta genérica."""
        cost, prov = ut.estimate_row_cost(
            (1000, 500, 0, 0), ("glm", "glm-5.3-flash"),
            ut.parse_ts("2026-11-10T14:23:00+00:00"), host=None)
        self.assertGreater(cost, 0.0)
        self.assertEqual(prov, "assumed")

    def test_family_mapping_still_glm(self):
        self.assertEqual(ut.model_details("z-ai/glm-5.3-flash",
                                          host="openrouter"),
                         ("glm", "glm-5.3-flash"))


class TestHostAwareDeepseekQwen(unittest.TestCase):
    """(d) coffe-98w: deepseek-v4.1-flash-1017 via omp es SERVIDO por
    QwenCloud — el mapeo por model id solo lo facturaría a tarifas
    deepseek direct; host-aware mapea a la familia qwen."""

    def test_generic_mapping_unchanged(self):
        self.assertEqual(ut.model_details("deepseek-v4.1-flash-1017"),
                         ("deepseek", "v4-flash"))

    def test_host_mapping_qwen(self):
        self.assertEqual(ut.model_details("deepseek-v4.1-flash-1017",
                                          host="qwen"),
                         ("qwen", "deepseek-v4.1-flash-1017"))

    def test_qwen_host_no_deepseek_rates(self):
        ut.reset_default_rates_fallbacks()
        cost, prov = ut.estimate_row_cost(
            (1000, 500, 0, 0), ("qwen", "deepseek-v4.1-flash-1017"),
            ut.parse_ts("2026-11-10T14:23:00+00:00"), host="qwen")
        self.assertEqual((cost, prov), (0.0, "missing"))
        self.assertEqual(ut.default_rates_fallbacks(), {})

    def test_qwen_host_lane_models_no_impute(self):
        """qwen3.8-flash vía qwen-token-plan-individual: lane de créditos
        notional — nunca dollar-imputada a tarifas deepseek/PAYG."""
        fam, ver = ut.model_details("qwen3.8-flash", host="qwen")
        self.assertEqual((fam, ver), ("qwen", "qwen3.8-flash"))
        cost, prov = ut.estimate_row_cost(
            (1000, 500, 0, 0), (fam, ver),
            ut.parse_ts("2026-11-10T14:23:00+00:00"), host="qwen")
        self.assertEqual((cost, prov), (0.0, "missing"))


class TestQwenNightRate(unittest.TestCase):
    """(e) coffe-98w: night rate qwen = 60% off (factor 0.4), verificado
    2026-12-01 desde docs.qwencloud.com — supersede el 40% del catálogo del
    ticket. Ventana 22:00–08:00 UTC+8 = 11:00–21:00 ART."""

    @classmethod
    def setUpClass(cls):
        lane = CONFIG["subscriptions"]["qwen-token-plan-individual"][0]
        cls.credits = lane["credits"]

    def test_night_factors_60pct_off(self):
        nf = self.credits["night_factors"]
        self.assertEqual(nf["qwen3.8-max"], 0.4)
        self.assertEqual(nf["qwen3.8-flash"], 0.4)
        # deepseek-v4.1-flash-1017 servido por QwenCloud: 50% off (factor 0.5)
        self.assertEqual(nf["deepseek-v4.1-flash-1017"], 0.5)

    def test_night_window_beijing(self):
        self.assertEqual(self.credits["night_window"]["start"], "22:00")
        self.assertEqual(self.credits["night_window"]["end"], "08:00")

    def test_night_factor_semantics(self):
        ops = _load_ops_subscription()
        lane = {"credits": self.credits}
        # dentro de la ventana (hora de Pekín): factor 0.4 = 60% off
        self.assertEqual(ops.night_factor("qwen3.8-flash", 23, lane), 0.4)
        self.assertEqual(ops.night_factor("qwen3.8-flash", 7, lane), 0.4)
        # fuera: 1.0
        self.assertEqual(ops.night_factor("qwen3.8-flash", 12, lane), 1.0)
        self.assertEqual(ops.night_factor("deepseek-v4.1-flash-1017", 23, lane),
                         0.5)


if __name__ == "__main__":
    unittest.main()
