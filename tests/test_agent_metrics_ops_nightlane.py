"""Tests del slice ops.nightlane (scripts/agent_metrics_ops_nightlane.py) —
coffe-pv1k: per-lane quota headroom para la ventana nocturna (23:00–07:00
ART, lógica runway de agent_metrics_ops_runway.py reusada), stall cost
desde ops.quota_events filtrados a la ventana nocturna, y comparador
accepted-per-human-minute como función pura.

Alcance (coffe-pv1k): solo fixtures sintéticos — SIN claim sobre data real.
Quedan fuera y sin test: la regla de routing nocturno en el runner (el
orquestador de la flota omp es EXTERNO al repo) y la medición before/after
post-deploy (requiere night runs reales, item 4 del ticket).
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import agent_metrics_ops_nightlane as nl  # noqa: E402

# Fixture glm-plan Pro: fórmula del devpack transcrita en config/fpa.json
# (credit_formula.plan_tiers.pro: credits_5h=12000; off_peak_factor=0.5).
FORMULA = {"off_peak_factor": 0.5,
           "plan_tiers": {"pro": {"credits_5h": 12000,
                                  "credits_week": 60000}}}


class TestIsNight(unittest.TestCase):
    def test_ventana_wrap_2300_0700_art(self):
        # 23:00 ART → dentro; 22:59 fuera; 07:00 fuera (fin exclusivo);
        # 06:59 dentro. ts en UTC (ART = UTC-3): 23:00 ART = 02:00 UTC.
        self.assertTrue(nl.is_night("2026-12-01T02:00:00Z"))
        self.assertFalse(nl.is_night("2026-12-01T01:59:00Z"))
        self.assertFalse(nl.is_night("2026-12-01T10:00:00Z"))
        self.assertTrue(nl.is_night("2026-12-01T09:59:00Z"))

    def test_ts_invalido_fuera(self):
        self.assertFalse(nl.is_night("not-a-ts"))
        self.assertFalse(nl.is_night(None))


class TestNightHeadroom(unittest.TestCase):
    def test_headroom_pro_ventana_480_min(self):
        # 480 min = 1 ventana 5h completa + 0.6 fraccional → nominal
        # 12000 × 1.6 = 19200 cr; off-peak (factor 0.5) cada crédito rinde
        # ×2 → efectivo 38400 cr.
        h = nl.night_headroom(FORMULA, "pro")
        self.assertEqual(h["windows_full"], 1)
        self.assertAlmostEqual(h["fractional"], 0.6)
        self.assertAlmostEqual(h["credits_nominal"], 19200.0)
        self.assertAlmostEqual(h["credits_effective"], 38400.0)

    def test_sin_tier_null_con_razon(self):
        h = nl.night_headroom(FORMULA, "max")
        self.assertIsNone(h["credits_nominal"])
        self.assertEqual(h["reason"], nl.NO_TIER)


class TestNightStallCost(unittest.TestCase):
    EVENTS = [
        # 3 eventos nocturnos (2 glm-plan, 1 openrouter) + 2 diurnos.
        {"ts": "2026-11-30T03:00:00Z", "lane": "glm-plan"},      # 00:00 ART
        {"ts": "2026-11-30T05:30:00Z", "lane": "glm-plan"},      # 02:30 ART
        {"ts": "2026-11-30T09:00:00Z", "lane": "openrouter"},    # 06:00 ART
        {"ts": "2026-11-30T12:00:00Z", "lane": "openrouter"},    # 09:00 ART
        {"ts": "2026-11-30T15:00:00Z", "lane": "glm-plan"},      # 12:00 ART
    ]

    def test_stall_solo_eventos_nocturnos(self):
        stall = nl.night_stall_cost(self.EVENTS)
        self.assertEqual(stall["events_night"], 3)
        self.assertEqual(stall["events_total"], 5)
        self.assertEqual(stall["by_lane"], {"glm-plan": 2, "openrouter": 1})
        # Convención del dossier: ~6 min humanos quemados por evento de
        # quota (agente bloqueado esperando ventana/reset).
        self.assertAlmostEqual(stall["stall_minutes_estimated"], 18.0)

    def test_sin_eventos_nocturnos_razon(self):
        stall = nl.night_stall_cost(self.EVENTS[3:])
        self.assertEqual(stall["events_night"], 0)
        self.assertEqual(stall["stall_minutes_estimated"], 0.0)
        self.assertEqual(stall["reason"], nl.NO_NIGHT_EVENTS)


class TestAcceptedPerHumanMinute(unittest.TestCase):
    def test_ratio_antes_despues(self):
        before = {"accepted": 100, "human_minutes": 300.0}
        after = {"accepted": 150, "human_minutes": 300.0}
        out = nl.accepted_per_human_minute(before, after)
        self.assertAlmostEqual(out["rate_before"], 100 / 300)
        self.assertAlmostEqual(out["rate_after"], 150 / 300)
        self.assertAlmostEqual(out["ratio"], 1.5)

    def test_division_cero_null_con_razon(self):
        out = nl.accepted_per_human_minute(
            {"accepted": 10, "human_minutes": 0.0},
            {"accepted": 10, "human_minutes": 10.0})
        self.assertIsNone(out["ratio"])
        self.assertEqual(out["reason"], nl.NO_HUMAN_MINUTES)

    def test_funcion_pura_sin_io(self):
        # El comparador NO lee data real (item 4 del ticket: sin claim).
        out = nl.accepted_per_human_minute(
            {"accepted": 0, "human_minutes": 1.0},
            {"accepted": 0, "human_minutes": 1.0})
        self.assertIsNone(out["ratio"])
        self.assertEqual(out["reason"], nl.NO_HUMAN_MINUTES)


class TestComputeBlock(unittest.TestCase):
    def test_block_shape_lanes_sin_formula(self):
        block = nl.compute_block(
            quota_events=[{"ts": "2026-11-30T03:00:00Z", "lane": "glm-plan"}],
            quota_signatures={"glm-plan": {"credit_formula": FORMULA},
                              "openrouter": {}},
            night_minutes=480.0)
        self.assertEqual(block["window"]["start"], "23:00")
        self.assertEqual(block["window"]["minutes"], 480.0)
        self.assertAlmostEqual(
            block["headroom_by_lane"]["glm-plan"]["credits_nominal"], 19200.0)
        self.assertEqual(
            block["headroom_by_lane"]["openrouter"]["reason"],
            nl.NO_CREDIT_FORMULA)
        self.assertEqual(block["stall"]["events_night"], 1)
        self.assertEqual(block["provenance"], {"nightlane": "derived"})
        self.assertEqual(block["coverage"][0]["source"], "pi")

    def test_block_sin_quota_events_bloque(self):
        block = nl.compute_block(quota_events=None, quota_signatures={},
                                 night_minutes=480.0)
        self.assertEqual(block["stall"]["reason"],
                         nl.NO_QUOTA_EVENTS_BLOCK)
        self.assertEqual(block["coverage"][0]["reason"],
                         nl.NO_QUOTA_EVENTS_BLOCK)


if __name__ == "__main__":
    unittest.main()
