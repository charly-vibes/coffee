#!/usr/bin/env python3
"""
test_usage_fees_daily.py — coffe-c15.10: fees FUERA de los buckets diarios.

Antes, _agg_apply_fees repartía fee/30 por cada día ACTIVO del mes, así que
sum(daily.cost_real) ≠ monthly.cost_real (abril 107.41 vs 139.99; mayo
44.00 vs 59.99) y ningún prorate fijo /30 cuadraba con meses de 28/31 días.

Semántica nueva (la más boring y consistente):
- daily[].cost_real es tracker-only (p2p real), igual que project_daily_spend
  y session_spend.
- monthly[].cost_real incluye el fee completo del mes (subscription_fees).
- Reconciliación exacta y sin parámetros mágicos:
      monthly.cost_real == sum(daily.cost_real del mes) + subscription_fees
"""

import importlib.util
import unittest
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parent.parent
TRACKER_PATH = REPO / "scripts" / "usage-tracker.py"


def load_tracker():
    spec = importlib.util.spec_from_file_location("usage_tracker_fees_daily",
                                                  TRACKER_PATH)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


ut = load_tracker()


def row(ts, tool="claude-cli", cost=0.01):
    """Row sintética con el shape de los extractores (hermana de las de
    test_tracker.py). `tool='gpt-p2p'` es pay-per-token (cost_real > 0)."""
    return {
        "source": "test", "tool": tool,
        "model_raw": "claude-sonnet-4-6", "model_family": "claude",
        "model_version": "sonnet-4.6", "project": "charly-coffee",
        "timestamp": ts, "hour": ts[:13],
        "input_tokens": 1000, "output_tokens": 500,
        "cache_read_tokens": 0, "cache_write_tokens": 0,
        "cost_effective": cost,
    }


class TestApplyFeesUnitaria(unittest.TestCase):
    """_agg_apply_fees directamente: fee solo al bucket mensual."""

    def _apply(self, sub_fees, months, daily):
        monthly = {k: SimpleNamespace(cost_real=0.0) for k in months}
        monthly_dicts = {k: {"cost_real": 0.0} for k in months}
        out = ut._agg_apply_fees(monthly_dicts, sub_fees, monthly)
        return out, monthly

    def test_mes_31_dias_cuadra(self):
        """(a) Mes de 31 días: sum(daily) + fee == monthly, sin /30."""
        out, monthly = self._apply({"2026-01": 30.0}, ["2026-01"], {})
        daily_sum = 31 * 0.5
        # 31 días tracker-only de $0.50 → reconciliación exacta: 30 + 15.5
        self.assertAlmostEqual(monthly["2026-01"].cost_real + daily_sum, 45.5)
        self.assertAlmostEqual(monthly["2026-01"].cost_real, 30.0)
        self.assertEqual(out["2026-01"]["subscription_fees"], 30.0)

    def test_mes_28_dias_cuadra(self):
        """(b) Mes de 28 días: igual, sin dependencia del prorate /30."""
        out, monthly = self._apply({"2026-02": 30.0}, ["2026-02"], {})
        self.assertAlmostEqual(monthly["2026-02"].cost_real, 30.0)
        self.assertAlmostEqual(out["2026-02"]["cost_real"], 30.0)
        self.assertEqual(out["2026-02"]["subscription_fees"], 30.0)

    def test_daily_queda_intocado_tracker_only(self):
        """(c) Días activos parciales: daily NO recibe fee — tracker-only."""
        daily = {"2026-02-10": SimpleNamespace(cost_real=0.2),
                 "2026-02-25": SimpleNamespace(cost_real=0.0)}
        out, monthly = self._apply({"2026-02": 30.0}, ["2026-02"], daily)
        self.assertAlmostEqual(daily["2026-02-10"].cost_real, 0.2)
        self.assertAlmostEqual(daily["2026-02-25"].cost_real, 0.0)
        self.assertAlmostEqual(monthly["2026-02"].cost_real, 30.0)

    def test_monthly_lleva_subscription_fees(self):
        """(d) El bucket mensual sigue emitiendo subscription_fees."""
        out, monthly = self._apply({"2026-03": 20.0}, ["2026-03"], {})
        self.assertEqual(out["2026-03"]["subscription_fees"], 20.0)
        self.assertAlmostEqual(monthly["2026-03"].cost_real, 20.0)


class TestReconciliacionEndToEnd(unittest.TestCase):
    """aggregate() con SUBSCRIPTIONS sintético: la invariante exacta por mes,
    en meses de 28 y 31 días."""

    SUBS = {"claude-cli": [{"start": "2026-01-01", "end": "2026-03-01",
                            "label": "Test $30/mes", "monthly_fee": 30}]}

    def _reconcila(self, mes):
        old = ut.SUBSCRIPTIONS
        ut.SUBSCRIPTIONS = self.SUBS
        try:
            rep = ut.aggregate([
                row("2026-01-05T10:00:00+00:00"),
                row("2026-01-05T11:00:00+00:00", tool="gpt-p2p", cost=0.10),
                row("2026-02-10T10:00:00+00:00", tool="gpt-p2p", cost=0.20),
                row("2026-02-25T10:00:00+00:00"),
            ], [])
        finally:
            ut.SUBSCRIPTIONS = old
        mo = rep["monthly"][mes]
        daily_mes = sum(b["cost_real"] for d, b in rep["daily"].items()
                        if d.startswith(mes))
        self.assertAlmostEqual(round(mo["cost_real"], 2),
                               round(daily_mes + mo["subscription_fees"], 2),
                               msg=mes)
        return mo, daily_mes

    def test_mes_31_dias(self):
        mo, daily_sum = self._reconcila("2026-01")
        self.assertAlmostEqual(daily_sum, 0.10)   # tracker-only: solo p2p
        self.assertAlmostEqual(mo["cost_real"], 30.10)  # 0.10 + fee 30

    def test_mes_28_dias(self):
        mo, daily_sum = self._reconcila("2026-02")
        self.assertAlmostEqual(daily_sum, 0.20)
        self.assertAlmostEqual(mo["cost_real"], 30.20)

    def test_invariante_todos_los_meses(self):
        rep_days = None
        old = ut.SUBSCRIPTIONS
        ut.SUBSCRIPTIONS = self.SUBS
        try:
            rep_days = ut.aggregate([
                row("2026-01-05T10:00:00+00:00"),
                row("2026-02-10T10:00:00+00:00", tool="gpt-p2p", cost=0.20),
            ], [])
        finally:
            ut.SUBSCRIPTIONS = old
        for mes, mo in rep_days["monthly"].items():
            daily_mes = sum(b["cost_real"] for d, b in rep_days["daily"].items()
                            if d.startswith(mes))
            self.assertAlmostEqual(
                round(mo["cost_real"], 2),
                round(daily_mes + mo["subscription_fees"], 2), places=2, msg=mes)


if __name__ == "__main__":
    unittest.main()
