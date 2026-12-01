"""Tests del slice ops.offpeak (scripts/agent_metrics_ops_offpeak.py) —
coffe-9gw: capture rate off-peak por provider desde hourly × tabla de
ventanas peak/off-peak.

Limitación declarada (coffe-9gw): los buckets hourly de
data/usage_report_v3.json exponen `providers` como CONTEOS de interacciones
por provider (coffe-c15.5) — NO tokens por provider — así que el capture es
share de INTERACCIONES en ventana off-peak, no de tokens.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import agent_metrics_ops_offpeak as op  # noqa: E402


def H(hour, providers):
    """Bucket hourly sintético: 'YYYY-MM-DD HH:00' → providers {p: n}."""
    return {f"2026-11-20 {hour:02d}:00": {"providers": providers}}


class TestDeepSeekWindow(unittest.TestCase):
    def test_capture_exacto_dentro_y_fuera_de_peak(self):
        # deepseek peak ART: 22:00-01:00 + 03:00-07:00 → off-peak el resto.
        # 4 interacciones off-peak (09h, 12h, 20h) + 2 en peak (04h, 23h)
        # → capture = 4/6 ≈ 0.6667.
        hourly = {}
        hourly.update(H(9, {"deepseek": 2}))
        hourly.update(H(12, {"deepseek": 1}))
        hourly.update(H(20, {"deepseek": 1}))
        hourly.update(H(4, {"deepseek": 1}))
        hourly.update(H(23, {"deepseek": 1}))
        block = op.compute_offpeak(hourly)
        d = block["by_provider"]["deepseek"]
        self.assertEqual(d["capture"], round(4 / 6, 4))
        self.assertEqual(d["interactions_offpeak"], 4)
        self.assertEqual(d["interactions_total"], 6)
        self.assertIsNone(d["reason"])
        # fronteras: el bucket 'HH:00' cubre la hora HH:00→HH+1:00, y los
        # intervalos son start-inclusive / end-exclusive — 03:00 peak,
        # 07:00 (bucket 07:00-08:00) off-peak
        hourly2 = {}
        hourly2.update(H(3, {"deepseek": 1}))
        hourly2.update(H(7, {"deepseek": 1}))
        hourly2.update(H(2, {"deepseek": 1}))
        d2 = op.compute_offpeak(hourly2)["by_provider"]["deepseek"]
        # 02:00 y 07:00 off-peak; 03:00 peak
        self.assertEqual(d2["capture"], round(2 / 3, 4))
        self.assertEqual(d2["interactions_offpeak"], 2)


class TestQwenWindow(unittest.TestCase):
    def test_night_wrap_2100_1100(self):
        # qwen night (off-peak) ART: 21:00-11:00 (cruza medianoche).
        hourly = {}
        hourly.update(H(22, {"qwen": 3}))
        hourly.update(H(5, {"qwen": 2}))
        hourly.update(H(11, {"qwen": 1}))  # 11:00 end-exclusive → peak
        hourly.update(H(12, {"qwen": 4}))
        block = op.compute_offpeak(hourly)
        q = block["by_provider"]["qwen"]
        self.assertAlmostEqual(q["capture"], 5 / 10)
        self.assertEqual(q["interactions_offpeak"], 5)
        self.assertEqual(q["interactions_total"], 10)


class TestProvidersSinVentana(unittest.TestCase):
    def test_time_independent_na_con_razon(self):
        hourly = H(10, {"gemini": 3, "openai": 2})
        block = op.compute_offpeak(hourly)
        for p in ("gemini", "openai"):
            e = block["by_provider"][p]
            self.assertIsNone(e["capture"])
            self.assertTrue(e["reason"])
            self.assertEqual(e["interactions_total"], 3 if p == "gemini" else 2)

    def test_unknown_excluido_con_razon(self):
        block = op.compute_offpeak(H(10, {"unknown": 7, "deepseek": 1}))
        self.assertNotIn("unknown", block["by_provider"])
        self.assertEqual(block["excluded"]["unknown"], 7)
        self.assertTrue(block["excluded_reason"])


class TestMalformed(unittest.TestCase):
    def test_hora_malformada_ignorada(self):
        hourly = {
            "2026-11-20 10:00": {"providers": {"deepseek": 1}},
            "not-a-date": {"providers": {"deepseek": 5}},
            "2026-13-99 99:00": {"providers": {"deepseek": 5}},
            "sin hora": {"providers": {"deepseek": 5}},
        }
        block = op.compute_offpeak(hourly)
        d = block["by_provider"]["deepseek"]
        self.assertEqual(d["interactions_total"], 1)
        self.assertEqual(block["metadata"]["buckets_ignored"], 3)

    def test_vacio(self):
        block = op.compute_offpeak({})
        self.assertEqual(block["by_provider"], {})
        self.assertEqual(block["excluded"], {})


class TestLimitacion(unittest.TestCase):
    def test_metadata_declara_interacciones_no_tokens(self):
        block = op.compute_offpeak(H(10, {"deepseek": 1}))
        self.assertIn("tokens", block["metadata"]["limitation"])
        self.assertEqual(block["metadata"]["unit"], "interactions")


if __name__ == "__main__":
    unittest.main()
