"""Tests del bloque ops (scripts/agent_metrics_ops.py) — slices del epic coffe-a5v.

Hijo 1 (coffe-9ia): ops.latency — p50/p90/p95 sobre TODA la población de turnos
con duración, por fuente y por proveedor (familia del model_mapping de config),
con coverage_pct y null-con-razón para fuentes sin señal.
"""
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import agent_metrics_attr as am  # noqa: E402
import agent_metrics_ops as ops  # noqa: E402


def T(ts, role="assistant", model="m", dur_s=None, stop="stop"):
    return {"ts": ts, "role": role, "model": model, "stop": stop, "dur_s": dur_s}


class TestPercentile(unittest.TestCase):
    def test_exact_interpolation(self):
        self.assertEqual(ops.percentile([10.0, 20.0, 30.0, 40.0], 0.5), 25.0)
        self.assertEqual(ops.percentile([10.0], 0.95), 10.0)
        self.assertEqual(ops.percentile([1.0, 2.0], 0.0), 1.0)
        self.assertEqual(ops.percentile([1.0, 2.0], 1.0), 2.0)

    def test_single_and_empty(self):
        self.assertEqual(ops.percentile([7.0], 0.9), 7.0)
        self.assertIsNone(ops.percentile([], 0.5))


class TestLatencyStats(unittest.TestCase):
    def test_coverage(self):
        st = ops.latency_stats([1000.0, 2000.0, 3000.0, 4000.0], turns_total=5)
        self.assertEqual(st["n"], 4)
        self.assertEqual(st["p50_ms"], 2500.0)
        self.assertEqual(st["coverage_pct"], 80.0)
        self.assertNotIn("reason", st)

    def test_no_duration_signal(self):
        st = ops.latency_stats([], turns_total=7)
        self.assertEqual(st["n"], 0)
        self.assertIsNone(st["p50_ms"])
        self.assertIsNone(st["p90_ms"])
        self.assertIsNone(st["p95_ms"])
        self.assertEqual(st["coverage_pct"], 0.0)
        self.assertTrue(st["reason"])


class TestProviderMapping(unittest.TestCase):
    def test_priority_order_wins(self):
        mapping = ops.compile_mapping([
            {"priority": 20, "pattern": "glm", "family": "glm-other", "version": "x"},
            {"priority": 10, "pattern": "glm-5\\.3", "family": "zai", "version": "5.3-flash"},
        ])
        self.assertEqual(ops.provider_for("z-ai/glm-5.3-flash", mapping), "zai")

    def test_no_match_is_other(self):
        mapping = ops.compile_mapping([
            {"priority": 10, "pattern": "glm", "family": "zai", "version": "v"},
        ])
        self.assertEqual(ops.provider_for("modelo-desconocido", mapping), "other")

    def test_compile_mapping_fails_loud(self):
        with self.assertRaises(ValueError):
            ops.compile_mapping([{"priority": 10, "pattern": "x"}])


class TestLatencyBlock(unittest.TestCase):
    MAPPING = [
        {"priority": 10, "pattern": "glm-5\\.3", "family": "zai", "version": "5.3-flash"},
        {"priority": 20, "pattern": "kimi", "family": "kimi", "version": "coding"},
    ]

    def test_pi_grouped_by_model(self):
        pi = [T(1, model="z-ai/glm-5.3-flash", dur_s=1.0),
              T(2, model="z-ai/glm-5.3-flash", dur_s=3.0),
              T(3, model="z-ai/glm-5.3-flash"),
              T(4, model="kimi-for-coding", dur_s=2.0),
              T(5, role="user", model=None)]
        cl = [T(6, model="claude-sonnet-4-5"), T(7, model="claude-sonnet-4-5")]
        block = ops.latency_block(pi_turns=pi, claude_turns=cl,
                                  mapping=ops.compile_mapping(self.MAPPING))

        pi_entry = block["sources"]["pi"]
        self.assertEqual(pi_entry["turns_with_duration"], 3)
        self.assertEqual(pi_entry["coverage_pct"], 75.0)
        glm = pi_entry["models"]["z-ai/glm-5.3-flash"]
        self.assertEqual(glm["n"], 2)
        self.assertEqual(glm["p50_ms"], 2000.0)
        self.assertEqual(glm["turns_total"], 3)
        self.assertEqual(block["providers"]["zai"]["p50_ms"], 2000.0)

        # claude-cli: sin señal de duración -> null con razón, coverage 0
        cl_entry = block["sources"]["claude-cli"]
        self.assertEqual(cl_entry["turns_with_duration"], 0)
        self.assertEqual(cl_entry["coverage_pct"], 0.0)
        self.assertTrue(cl_entry["reason"])
        cl_model = cl_entry["models"]["claude-sonnet-4-5"]
        self.assertIsNone(cl_model["p95_ms"])
        self.assertEqual(cl_model["n"], 0)
        self.assertTrue(cl_model["reason"])

        self.assertEqual(block["sources"]["pi"]["models"]["kimi-for-coding"]["n"], 1)

    def test_provenance_and_coverage_shape(self):
        block = ops.latency_block(pi_turns=[], claude_turns=[],
                                  mapping=ops.compile_mapping(self.MAPPING))
        self.assertEqual(block["provenance"]["latency"], "measured")
        self.assertIsInstance(block["coverage"], list)


class TestMergeOps(unittest.TestCase):
    def test_preserves_existing_keys(self):
        doc = {"metadata": {}, "ops": {"fallback": {"events": 3}}}
        block = ops.latency_block(pi_turns=[], claude_turns=[],
                                  mapping=ops.compile_mapping(
                                      [{"priority": 10, "pattern": "x",
                                        "family": "f", "version": "v"}]))
        ops.merge_ops(doc, {"latency": block})
        self.assertEqual(doc["ops"]["fallback"]["events"], 3)
        self.assertEqual(doc["ops"]["latency"]["provenance"]["latency"], "measured")


class TestLaneModelBreakdown(unittest.TestCase):
    """coffe-v7wn.5.2: coste por bead aceptada desglosado por lane facturada
    (session_spend.plan; omp solo reclama lane desde ruta cruda verificada)
    y modelo (session_spend.model). Filas sin lane verificable → bucket
    'sin-lane-verificada', etiquetadas route inferred (ledger v7wn.1:
    ruta explícita = verified, resto inferred) — nunca se inventa una lane.
    Mismo reparto por confianza y exclusiones temporales que el bloque
    padre (v7wn.5). FPA-008: mes sin beads aceptadas → null con razón."""

    T0 = datetime(2026, 5, 1, 12, 0, tzinfo=timezone.utc)

    def bead(self, bid):
        return {"id": bid, "repo": "charly/coffee", "path": Path("/x/coffee"),
                "started_at": self.T0 - timedelta(hours=1),
                "closed_at": self.T0 + timedelta(hours=1)}

    def block(self, rows, beads, spend):
        sessions = [{"session_id": r["session_id"]} for r in spend]
        per_bead, _ = am.compute_bead_costs(rows, sessions, spend)
        return am.accepted_beads_block(
            rows, beads, per_bead, months=["2026-05"],
            sessions=sessions, session_spend=spend)

    def spend(self, sid, plan, model, cost):
        return {"session_id": sid, "plan": plan, "model": model,
                "cost_effective": cost}

    def test_breakdown_por_lane_y_modelo_con_pesos(self):
        # dos sesiones en la misma bead, lanes y modelos distintos: el
        # desglose separa el coste por (lane, model) con el mismo reparto
        # de confianza del padre (share = c(s)·w/Σw), y suma el coste
        # completo del mes.
        rows = [{"task": 0, "session": 0, "bead": "coffe-abc",
                 "method": "explicit", "confidence": 1.0},
                {"task": 1, "session": 1, "bead": "coffe-abc",
                 "method": "git", "confidence": 0.8}]
        beads = [self.bead("coffe-abc")]
        spend = [self.spend("s1", "glm-plan", "glm-5.3", 6.0),
                 self.spend("s2", "qwen-token", "qwen3-coder", 4.0)]
        acc = self.block(rows, beads, spend)
        cell = acc["by_month_lane_model"]["2026-05"]
        self.assertEqual(cell["beads"], 1)
        glm = cell["lanes"]["glm-plan"]["models"]["glm-5.3"]
        self.assertAlmostEqual(glm["cost"], 6.0)
        self.assertEqual(glm["beads"], 1)
        self.assertAlmostEqual(glm["cost_per_bead"], 6.0)
        qwen = cell["lanes"]["qwen-token"]["models"]["qwen3-coder"]
        self.assertAlmostEqual(qwen["cost"], 4.0)
        self.assertEqual(cell["lanes"]["glm-plan"]["route"], "verified")
        # el desglose reparte el mismo coste que el bloque padre
        self.assertAlmostEqual(
            sum(lm["models"][mo]["cost"] for lm in cell["lanes"].values()
                for mo in lm["models"]),
            acc["by_month"]["2026-05"]["cost"])
        self.assertEqual(acc["provenance"], "derived")

    def test_split_reparto_por_confianza(self):
        # una sesión en dos beads: cada bead recibe su share c(s)·w/Σw y el
        # desglose por (lane, model) lo hereda tal cual.
        rows = [{"task": 0, "session": 0, "bead": "coffe-abc",
                 "method": "explicit", "confidence": 1.0},
                {"task": 0, "session": 0, "bead": "coffe-def",
                 "method": "git", "confidence": 0.8}]
        beads = [self.bead("coffe-abc"), self.bead("coffe-def")]
        spend = [self.spend("s1", "glm-plan", "glm-5.3", 9.0)]
        acc = self.block(rows, beads, spend)
        cell = acc["by_month_lane_model"]["2026-05"]
        glm = cell["lanes"]["glm-plan"]["models"]["glm-5.3"]
        self.assertAlmostEqual(glm["cost"], 9.0)  # la suma completa
        self.assertEqual(glm["beads"], 2)
        self.assertAlmostEqual(glm["cost_per_bead"], 4.5)

    def test_temporal_excluido_del_desglose(self):
        # filas temporal nunca suman coste: no aparecen en el desglose.
        rows = [{"task": 0, "session": 0, "bead": "coffe-abc",
                 "method": "temporal", "confidence": 0.5}]
        beads = [self.bead("coffe-abc")]
        spend = [self.spend("s1", "glm-plan", "glm-5.3", 7.0)]
        acc = self.block(rows, beads, spend)
        self.assertEqual(acc["total"], 0)
        self.assertEqual(acc["by_month_lane_model"]["2026-05"]["reason"],
                         "no_accepted_beads_in_month")
        self.assertNotIn("lanes", acc["by_month_lane_model"]["2026-05"])

    def test_sin_lane_verificada_nunca_lane_inventada(self):
        # sesiones sin plan (ruta sin lane facturada o legacy): bucket
        # 'sin-lane-verificada' con route inferred; ninguna otra lane.
        rows = [{"task": 0, "session": 0, "bead": "coffe-abc",
                 "method": "explicit", "confidence": 1.0},
                {"task": 1, "session": 1, "bead": "coffe-def",
                 "method": "explicit", "confidence": 1.0}]
        beads = [self.bead("coffe-abc"), self.bead("coffe-def")]
        spend = [self.spend("s1", None, "openrouter/glm-5.3", 3.0),
                 self.spend("s2", "glm-plan", "glm-5.3", 2.0)]
        acc = self.block(rows, beads, spend)
        cell = acc["by_month_lane_model"]["2026-05"]
        self.assertEqual(set(cell["lanes"]),
                         {"sin-lane-verificada", "glm-plan"})
        sin = cell["lanes"]["sin-lane-verificada"]
        self.assertEqual(sin["route"], "inferred")
        self.assertAlmostEqual(sin["models"]["openrouter/glm-5.3"]["cost"], 3.0)
        self.assertEqual(cell["lanes"]["glm-plan"]["route"], "verified")

    def test_mes_sin_beads_aceptadas_na_con_razon(self):
        # bead abierta (closed_at null): no aceptada → desglose n/a con razón
        rows = [{"task": 0, "session": 0, "bead": "coffe-abc",
                 "method": "explicit", "confidence": 1.0}]
        beads = [dict(self.bead("coffe-abc"), closed_at=None)]
        spend = [self.spend("s1", "glm-plan", "glm-5.3", 5.0)]
        acc = self.block(rows, beads, spend)
        cell = acc["by_month_lane_model"]["2026-05"]
        self.assertIsNone(cell["cost_per_bead"])
        self.assertEqual(cell["reason"], "no_accepted_beads_in_month")

    def test_report_expone_desglose_por_lane_modelo(self):
        # visibilidad en el reporte: ops.cost_per_bead reproduce el
        # desglose mes × lane × model del dataset, passthrough additivo.
        lm = {"2026-05": {
            "beads": 1,
            "lanes": {"glm-plan": {"route": "verified", "models": {
                "glm-5.3": {"beads": 1, "cost": 4.0, "cost_per_bead": 4.0}}}}}}
        tb = {"accepted_beads": {
            "total": 1, "beads_attributed": 1, "by_day": {"2026-05-01": 1},
            "by_month": {"2026-05": {"beads": 1, "cost": 4.0,
                                     "cost_per_bead": 4.0,
                                     "dominant_method": "explicit"}},
            "by_month_lane_model": lm,
            "dominant_method": "explicit",
            "temporal_rows_excluded_pct": 0.0,
            "provenance": "derived"}}
        block = ops.bead_cost_block(tb)
        m = block["months"][0]
        self.assertEqual(m["lane_model"]["lanes"]["glm-plan"]["route"],
                         "verified")
        self.assertAlmostEqual(
            m["lane_model"]["lanes"]["glm-plan"]["models"]["glm-5.3"]["cost"],
            4.0)
        # sin desglose (dataset viejo): campo ausente, nada inventado
        old = ops.bead_cost_block({"accepted_beads": {
            "total": 1, "by_day": {}, "by_month": {"2026-05": {
                "beads": 1, "cost": 1.0, "cost_per_bead": 1.0}},
            "temporal_rows_excluded_pct": 0.0, "provenance": "derived"}})
        self.assertNotIn("lane_model", old["months"][0])


if __name__ == "__main__":
    unittest.main()
