#!/usr/bin/env python3
"""coffe-wy4b: plans_detail por hora — coste/tokens por lane de suscripción.

Slice A de coffe-wy4b (restante de coffe-c15.5): HourlyBucket emite
`plans_detail` con la misma forma que `tools`, pero por plan. Ejecutable
directo: python3 tests/test_usage_buckets.py
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import usage_buckets


def fila(plan=None, cost_eff=0.0, real=0.0, tin=0, tout=0, cr=0, cw=0):
    return {
        "tool": "claude-cli", "model_raw": "claude-opus-4",
        "input_tokens": tin, "output_tokens": tout,
        "cache_read_tokens": cr, "cache_write_tokens": cw,
        "cost_effective": cost_eff, "plan": plan,
    }


class PlansDetailTest(unittest.TestCase):
    def test_planes_y_sin_plan(self):
        hb = usage_buckets.HourlyBucket()
        hb.add(fila(plan="glm-plan", cost_eff=0.5, real=0.4, tin=10, tout=20, cr=1, cw=2), 0.4)
        hb.add(fila(plan="glm-plan", cost_eff=0.25, real=0.2, tin=5, tout=7), 0.2)
        hb.add(fila(plan=None, cost_eff=9.0, real=8.0), 8.0)  # PAYG: no lane
        d = hb.to_dict()
        self.assertEqual(set(d["plans_detail"]), {"glm-plan"})
        p = d["plans_detail"]["glm-plan"]
        self.assertEqual(p["req"], 2)
        self.assertEqual(p["in"], 15)
        self.assertEqual(p["out"], 27)
        self.assertEqual(p["cache_read"], 1)
        self.assertEqual(p["cache_write"], 2)
        self.assertAlmostEqual(p["cost_eff"], 0.75)
        self.assertAlmostEqual(p["cost_real"], 0.6)

    def test_forma_igual_que_tools(self):
        hb = usage_buckets.HourlyBucket()
        hb.add(fila(plan="kimi-coding"), 0.0)
        d = hb.to_dict()
        self.assertEqual(set(d["plans_detail"]["kimi-coding"]), set(d["tools"]["claude-cli"]))

    def test_plans_conteos_y_tools_intactos(self):
        hb = usage_buckets.HourlyBucket()
        hb.add(fila(plan="glm-plan", cost_eff=0.5, real=0.4, tin=10), 0.4)
        hb.add(fila(plan=None, cost_eff=1.0, real=1.0, tout=3), 1.0)
        d = hb.to_dict()
        self.assertEqual(d["plans"], {"glm-plan": 1})  # conteos, sin nulls
        self.assertEqual(d["interactions"], 2)
        self.assertEqual(d["input_tokens"], 10)
        self.assertEqual(d["output_tokens"], 3)
        self.assertAlmostEqual(d["cost_real"], 1.4)
        self.assertEqual(d["tools"]["claude-cli"]["req"], 2)

    def test_hora_sin_planes(self):
        hb = usage_buckets.HourlyBucket()
        hb.add(fila(plan=None), 0.0)
        d = hb.to_dict()
        self.assertEqual(d["plans_detail"], {})
        self.assertEqual(d["plans"], {})

    def test_plan_falso_no_emite(self):
        hb = usage_buckets.HourlyBucket()
        hb.add(fila(plan=""), 0.0)
        hb.add(fila(plan=None), 0.0)
        self.assertEqual(hb.to_dict()["plans_detail"], {})


if __name__ == "__main__":
    unittest.main()
