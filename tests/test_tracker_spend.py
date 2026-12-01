#!/usr/bin/env python3
"""
test_tracker_spend.py — gasto por proyecto × día y por sesión
(openspec add-session-spend-report)

- project_daily_spend[proj][day]: coste efectivo, coste real sub_cost y
  tokens por proyecto y día (sparse, agregación pura).
- Cuadres: contra el bucket diario global y contra project_monthly.
- Schema: la sección es requerida por specs/usage-report-v3.schema.json.

Run: python3 tests/test_tracker_spend.py
"""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TRACKER_PATH = REPO / "scripts" / "usage-tracker.py"
SCHEMA_PATH = REPO / "specs" / "usage-report-v3.schema.json"


def load_tracker():
    spec = importlib.util.spec_from_file_location("usage_tracker", TRACKER_PATH)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


ut = load_tracker()


def row(ts="2026-05-10T14:23:00+00:00", session_file=None, overrides=None):
    """Row sintético con el shape exacto que producen los extractores;
    `overrides` ajusta campos puntuales (project, tool, tokens, ...)."""
    base = {
        "source": "test", "tool": "claude-cli",
        "model_raw": "claude-sonnet-4-6",
        "model_family": "claude", "model_version": "sonnet-4.6",
        "project": "charly-coffee", "timestamp": ts,
        "hour": ut.hour_key(ut.parse_ts(ts)),
        "input_tokens": 1000, "output_tokens": 500,
        "cache_read_tokens": 100, "cache_write_tokens": 20,
        "cost_effective": 0.01,
    }
    if session_file:
        base["session_file"] = session_file
    if overrides:
        base.update(overrides)
    return base


def spend_rows():
    """2 proyectos × 2 días × 2 meses; claude-cli en suscripción y codex p2p."""
    return [
        # día 1, proyecto A: 2 interacciones claude-cli (suscripción → real 0)
        row('2026-05-10T14:23:00+00:00', '019eaaaa-1111-2222-3333-444444444444.jsonl', overrides=dict(project='charly-coffee')),
        row('2026-05-10T15:40:00+00:00', '019eaaaa-1111-2222-3333-444444444444.jsonl', overrides=dict(project='charly-coffee')),
        # día 1, proyecto B: codex pay-per-token (real = efectivo)
        row('2026-05-10T16:10:00+00:00', 'rollout-2026-05-10-019ebbbb.jsonl', overrides=dict(project='charly-atril', tool='codex', model_raw='gpt-5.4', model_family='codex', model_version='gpt-5.4')),
        # día 2, proyecto A: mes siguiente (rollup mensual)
        row('2026-06-01T09:00:00+00:00', '019ecccc.jsonl', overrides=dict(project='charly-coffee')),
    ]


class TestProjectDailySpend(unittest.TestCase):

    def setUp(self):
        self.rep = ut.aggregate(spend_rows(), [])
        self.pds = self.rep.get("project_daily_spend")

    def test_seccion_existe_y_es_sparse(self):
        self.assertIsNotNone(self.pds, "falta project_daily_spend")
        self.assertEqual(
            sorted(self.pds.keys()), ["charly-atril", "charly-coffee"])
        # día sin actividad del proyecto: no hay clave
        self.assertNotIn("2026-05-11", self.pds["charly-coffee"])

    def test_coste_y_tokens_por_proyecto_dia(self):
        a = self.pds["charly-coffee"]["2026-05-10"]
        self.assertEqual(2, a["interactions"])
        self.assertAlmostEqual(0.02, a["cost_effective"], places=8)
        self.assertEqual(
            {"in": 2000, "out": 1000, "cache_read": 200, "cache_write": 40},
            a["tokens"])
        # claude-cli en suscripción → coste real 0 (get_sub_cost)
        self.assertAlmostEqual(0.0, a["cost_real"], places=8)
        b = self.pds["charly-atril"]["2026-05-10"]
        self.assertEqual(1, b["interactions"])
        # coste real consistente con get_sub_cost (misma semántica que buckets)
        expected_real, _, _ = ut.get_sub_cost("codex", "2026-05-10T16:10:00+00:00",
                                              b["cost_effective"])
        self.assertAlmostEqual(expected_real, b["cost_real"], places=8)

    def test_cuadre_con_bucket_diario_global(self):
        for day, bucket in self.rep["daily"].items():
            total = sum(
                self.pds[p].get(day, {}).get("cost_effective", 0.0)
                for p in self.pds)
            self.assertAlmostEqual(
                bucket["cost_effective"], total, places=2,
                msg=f"día {day}: project_daily_spend no cuadra con daily")

    @staticmethod
    def _dias_del_mes(days, month):
        return {d: v for d, v in days.items() if d[:7] == month}

    def _cuadre_costes(self, pm_m, m_days):
        """Costes del mes cuadran contra project_monthly."""
        self.assertAlmostEqual(
            sum(v["cost_effective"] for v in m_days.values()),
            pm_m["cost_effective"], places=8,
            msg="coste efectivo no cuadra")
        self.assertAlmostEqual(
            sum(v["cost_real"] for v in m_days.values()),
            pm_m["cost_real"], places=8,
            msg="coste real no cuadra")

    def _cuadre_tokens(self, pm_m, m_days):
        for t in ("in", "out", "cache_read", "cache_write"):
            self.assertEqual(
                sum(v["tokens"][t] for v in m_days.values()),
                pm_m["tokens"][t],
                msg=f"tokens[{t}] no cuadra")

    def test_rollup_mensual_cuadra_con_project_monthly(self):
        self.assertTrue(self.rep["project_monthly"])  # hay datos que rolear
        pm = self.rep["project_monthly"]
        for proj, days in self.pds.items():
            for month in sorted({d[:7] for d in days}):
                m_days = self._dias_del_mes(days, month)
                pm_m = pm[proj][month]
                self._cuadre_costes(pm_m, m_days)
                self._cuadre_tokens(pm_m, m_days)


class TestSessionSpend(unittest.TestCase):

    def setUp(self):
        self.rep = ut.aggregate(spend_rows(), [])
        self.ss = self.rep.get("session_spend")
        self.by_id = {r["session_id"]: r for r in (self.ss or [])}

    def test_seccion_existe_una_fila_por_sesion(self):
        self.assertIsNotNone(self.ss, "falta session_spend")
        self.assertEqual(3, len(self.ss))
        self.assertIn("019eaaaa-1111-2222-3333-444444444444", self.by_id)

    def test_campos_minimos_y_coste(self):
        s = self.by_id["019eaaaa-1111-2222-3333-444444444444"]
        self.assertEqual("charly-coffee", s["project"])
        self.assertEqual("2026-05-10", s["day"])
        self.assertEqual("claude-cli", s["source"])
        self.assertEqual("claude-sonnet-4-6", s["model"])
        self.assertEqual(2, s["n_interactions"])
        self.assertAlmostEqual(0.02, s["cost_effective"], places=8)
        self.assertEqual(
            {"in": 2000, "out": 1000, "cache_read": 200, "cache_write": 40},
            s["tokens"])
        self.assertIsNone(s["cost_reason"])
        # start/end (drill-down: hora de inicio + flag medianoche)
        self.assertIn("2026-05-10T14:23", s["start"])
        self.assertIn("2026-05-10T15:40", s["end"])
        self.assertFalse(s["crosses_midnight"])

    def test_medianoche_flag_explicito(self):
        rows = [
            row('2026-05-10T23:59:00-03:00', '019eeee.jsonl', overrides=dict(project='charly-coffee')),
            row('2026-05-11T00:01:00-03:00', '019eeee.jsonl', overrides=dict(project='charly-coffee')),
        ]
        rep = ut.aggregate(rows, [])
        ss = rep["session_spend"]
        self.assertTrue(ss[0]["crosses_midnight"])
        self.assertEqual("2026-05-10", ss[0]["day"])

    def test_modelo_cambiado_es_mixed(self):
        rows = spend_rows() + [
            row('2026-05-10T15:50:00+00:00', '019eaaaa-1111-2222-3333-444444444444.jsonl', overrides=dict(project='charly-coffee', model_raw='claude-opus-4-6', model_version='opus-4.6'))]
        ss = {r["session_id"]: r for r in ut.aggregate(rows, [])["session_spend"]}
        self.assertEqual("mixed", ss["019eaaaa-1111-2222-3333-444444444444"]["model"])

    def test_coste_ausente_es_null_con_razon(self):
        rows = [row('2026-05-10T14:23:00+00:00', '019edddd.jsonl', overrides=dict(cost_effective=0, input_tokens=0, output_tokens=0, cache_read_tokens=0, cache_write_tokens=0))]
        ss = ut.aggregate(rows, [])["session_spend"]
        self.assertEqual(1, len(ss))
        self.assertIsNone(ss[0]["cost_effective"])
        self.assertIsNone(ss[0]["cost_real"])
        self.assertIn("sin usage.cost", ss[0]["cost_reason"])

    def test_sin_archivo_de_sesion_fallback_hash(self):
        rows = [row(ts="2026-05-10T14:23:00+00:00")]  # sin session_file
        ss = ut.aggregate(rows, [])["session_spend"]
        self.assertEqual(1, len(ss))
        self.assertTrue(ss[0]["session_id_fallback"])
        self.assertTrue(ss[0]["session_id"])

    def test_sesion_cruza_medianoche_atribuye_primer_dia(self):
        # TZ local del runner es -03: 23:59 y 00:01 locales son días distintos
        rows = [
            row('2026-05-10T23:59:00-03:00', '019eeee.jsonl', overrides=dict(project='charly-coffee')),
            row('2026-05-11T00:01:00-03:00', '019eeee.jsonl', overrides=dict(project='charly-coffee')),
        ]
        rep = ut.aggregate(rows, [])
        ss = rep["session_spend"]
        self.assertEqual(1, len(ss))
        self.assertEqual("2026-05-10", ss[0]["day"])
        self.assertAlmostEqual(0.02, ss[0]["cost_effective"], places=8)
        # el bucket diario reparta por interacción: día 1 tiene solo 0.01
        self.assertAlmostEqual(
            0.01, rep["daily"]["2026-05-10"]["cost_effective"], places=8)

    def test_cuadre_mismo_dia_con_project_daily_spend(self):
        rep = ut.aggregate(spend_rows(), [])
        for day in {r["day"] for r in rep["session_spend"]}:
            total_ss = sum(r["cost_effective"] for r in rep["session_spend"]
                           if r["day"] == day)
            total_pds = sum(v["cost_effective"]
                            for days in rep["project_daily_spend"].values()
                            for d, v in days.items() if d == day)
            self.assertAlmostEqual(total_pds, total_ss, places=8,
                                   msg=f"día {day}: session_spend no cuadra")

    def test_hilo_multirepo_es_una_fila_project_mixed_con_desglose(self):
        # coffe-c15.9: hilo amp que tocó 2 repos — UNA fila (la clave vieja
        # (tool, project, session_file) lo partía en 2 con el mismo
        # session_id), project "mixed" + desglose por repo
        rows = [
            row('2026-05-10T14:23:00+00:00', 'T-hilo',
                overrides=dict(tool="amp", source="amp", model_raw="amp",
                               project="charly-coffee")),
            row('2026-05-10T15:40:00+00:00', 'T-hilo',
                overrides=dict(tool="amp", source="amp", model_raw="amp",
                               project="charly-atril", input_tokens=200,
                               output_tokens=100, cache_read_tokens=0,
                               cache_write_tokens=0, cost_effective=0.0)),
        ]
        ss = ut.aggregate(rows, [])["session_spend"]
        self.assertEqual(1, len(ss))
        s = ss[0]
        self.assertEqual("T-hilo", s["session_id"])
        self.assertFalse(s["session_id_fallback"])
        self.assertEqual("mixed", s["project"])
        self.assertEqual(2, s["n_interactions"])
        # tokens/costes agregados de TODAS sus filas
        self.assertEqual(
            {"in": 1200, "out": 600, "cache_read": 100, "cache_write": 20},
            s["tokens"])
        self.assertAlmostEqual(0.01, s["cost_effective"], places=8)
        # desglose por repo: interacciones + coste + tokens
        self.assertEqual(
            {"charly-atril", "charly-coffee"}, set(s["projects"].keys()))
        self.assertEqual(1, s["projects"]["charly-coffee"]["interactions"])
        self.assertAlmostEqual(
            0.01, s["projects"]["charly-coffee"]["cost_effective"], places=8)
        self.assertEqual(
            {"in": 1000, "out": 500, "cache_read": 100, "cache_write": 20},
            s["projects"]["charly-coffee"]["tokens"])
        self.assertEqual(1, s["projects"]["charly-atril"]["interactions"])
        self.assertEqual(0.0, s["projects"]["charly-atril"]["cost_effective"])

    def test_sesion_monorepo_sin_cambio_y_sin_desglose(self):
        # coffe-c15.9: sesión mono-repo igual que hoy, sin clave projects
        s = self.by_id["019eaaaa-1111-2222-3333-444444444444"]
        self.assertEqual("charly-coffee", s["project"])
        self.assertNotIn("projects", s)

    def test_cache_only_fallback_no_fusiona_proyectos(self):
        # rows sin session_file: pseudo-sesión por proyecto (hash con
        # project en la seed), nunca fusionadas entre repos
        rows = [
            row('2026-05-10T14:23:00+00:00',
                overrides=dict(source="claude_cache_only",
                               project="charly-coffee")),
            row('2026-05-10T14:23:00+00:00',
                overrides=dict(source="claude_cache_only",
                               project="charly-atril")),
        ]
        ss = ut.aggregate(rows, [])["session_spend"]
        self.assertEqual(2, len(ss))
        self.assertEqual({"charly-atril", "charly-coffee"},
                         {s["project"] for s in ss})
        self.assertTrue(all(s["session_id_fallback"] for s in ss))
        # ids de reserva distintos: la seed del hash incluye el proyecto
        # (sin sesión nativa, pseudo-sesiones de repos distintos nunca
        # comparten id — como hoy)
        self.assertEqual(2, len({s["session_id"] for s in ss}))

    def test_orden_dia_project_session_id_con_mixed(self):
        # el sort key (day, project, session_id) sigue funcionando: la fila
        # mixed ("mixed" > "charly-coffee") ordena entre las reales
        rows = [
            row('2026-05-10T14:23:00+00:00', 'T-hilo',
                overrides=dict(tool="amp", source="amp", model_raw="amp",
                               project="charly-coffee")),
            row('2026-05-10T15:40:00+00:00', 'T-hilo',
                overrides=dict(tool="amp", source="amp", model_raw="amp",
                               project="charly-atril")),
            row('2026-05-10T16:10:00+00:00', '019ezzzz.jsonl',
                overrides=dict(project="charly-coffee")),
        ]
        ss = ut.aggregate(rows, [])["session_spend"]
        self.assertEqual(["charly-coffee", "mixed"],
                         [s["project"] for s in ss])

    def test_schema_requiere_session_spend(self):
        schema = json.loads(SCHEMA_PATH.read_text())
        self.assertIn("session_spend", schema["required"])


class TestSchemaDailySpend(unittest.TestCase):

    def test_schema_requiere_project_daily_spend(self):
        schema = json.loads(SCHEMA_PATH.read_text())
        self.assertIn("project_daily_spend", schema["required"])


# ============================ coffe-q0l: lane batch/sync ============================

class TestSpendLane(unittest.TestCase):
    """coffe-q0l: lane (batch/sync) de la sesión en session_spend.

    Convención (misma que _unique_plan para plan): el ÚNICO lane no-null
    de las filas; lanes distintas → "mixed" + lane_reason; sin señal en
    ninguna fila (el runner omp aún no la escribe) → la fila NO lleva
    lane/lane_reason (ausente, no un "sync" inventado por defecto).
    """

    def _by_id(self, rows):
        return {s["session_id"]: s
                for s in ut.aggregate(rows, [])["session_spend"]}

    def test_sesion_batch_declara_lane(self):
        rows = [
            row('2026-05-10T14:23:00+00:00', '019eq0l0.jsonl',
                overrides=dict(project="charly-coffee", lane="batch")),
            row('2026-05-10T15:40:00+00:00', '019eq0l0.jsonl',
                overrides=dict(project="charly-coffee", lane="batch")),
        ]
        s = self._by_id(rows)["019eq0l0"]
        self.assertEqual("batch", s["lane"])
        self.assertNotIn("lane_reason", s)  # razón solo si mixed

    def test_lanes_distintas_es_mixed_con_razon(self):
        rows = [
            row('2026-05-10T14:23:00+00:00', '019eq0l1.jsonl',
                overrides=dict(project="charly-coffee", lane="batch")),
            row('2026-05-10T15:40:00+00:00', '019eq0l1.jsonl',
                overrides=dict(project="charly-coffee", lane="sync")),
        ]
        s = self._by_id(rows)["019eq0l1"]
        self.assertEqual("mixed", s["lane"])
        self.assertIn("batch", s["lane_reason"])
        self.assertIn("sync", s["lane_reason"])

    def test_unico_lane_no_null_gana_sobre_filas_sin_senal(self):
        rows = [
            row('2026-05-10T14:23:00+00:00', '019eq0l2.jsonl',
                overrides=dict(project="charly-coffee", lane="sync")),
            row('2026-05-10T15:40:00+00:00', '019eq0l2.jsonl',
                overrides=dict(project="charly-coffee")),
        ]
        self.assertEqual("sync", self._by_id(rows)["019eq0l2"]["lane"])

    def test_sin_senal_lane_ausente(self):
        # estado HOY: ningún extractor escribe lane → sin claves
        rows = [row('2026-05-10T14:23:00+00:00', '019eq0l3.jsonl',
                    overrides=dict(project="charly-coffee"))]
        s = self._by_id(rows)["019eq0l3"]
        self.assertNotIn("lane", s)
        self.assertNotIn("lane_reason", s)


class TestOmpLaneParse(unittest.TestCase):
    """coffe-q0l: parseo DEFENSIVO de la señal lane en el record "session"
    de omp. El runner aún no la escribe (formato verificado 2026-11-11:
    ni batch/lane/endpoint) → lane None; si algún día aparece, se mapea
    sin crash y sin inventar valores no interpretables."""

    def setUp(self):
        self._old_filter = ut.CHARLY_FILTER
        ut.CHARLY_FILTER = True
        self._old_since, self._old_until = ut.SINCE, ut.UNTIL
        ut.SINCE = ut.UNTIL = None

    def tearDown(self):
        ut.CHARLY_FILTER = self._old_filter
        ut.SINCE, ut.UNTIL = self._old_since, self._old_until

    @staticmethod
    def _lines(session_extra=None):
        session = {"type": "session", "id": "q0l",
                   "timestamp": "2026-11-11T15-27-59.682Z",
                   "cwd": "/var/home/sasha/para/areas/dev/gh/charly/coffee"}
        if session_extra:
            session.update(session_extra)
        msg = {"type": "message", "id": "a1",
               "timestamp": "2026-11-11T15:28:57.060Z",
               "message": {"role": "assistant", "model": "z-ai/glm-5.3-flash",
                           "usage": {"input": 100, "output": 10, "cacheRead": 0,
                                     "cacheWrite": 0,
                                     "cost": {"total": 0.001}}}}
        return [session, msg]

    def _extract(self, session_extra):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "2026-11-11T15-27-59-682Z_q0l"
            d.mkdir()
            (d / "sess.jsonl").write_text(
                "\n".join(json.dumps(l) for l in self._lines(session_extra)) + "\n")
            return ut.extract_omp(sessions_dir=Path(td))

    def test_sin_senal_lane_none_sin_crash(self):
        # fixture SIN batch/lane/endpoint (formato real de hoy)
        rows, _ = self._extract(None)
        self.assertTrue(rows)
        self.assertTrue(all(r.get("lane") is None for r in rows))

    def test_senal_del_record_session_propaga_a_las_filas(self):
        rows, _ = self._extract({"lane": "batch"})
        self.assertEqual("batch", rows[0]["lane"])

    def test_lane_explicito(self):
        self.assertEqual("batch", ut._omp_lane({"lane": "batch"}))
        self.assertEqual("batch", ut._omp_lane({"lane": "Batch"}))
        self.assertEqual("sync", ut._omp_lane({"lane": "sync"}))

    def test_batch_bool(self):
        self.assertEqual("batch", ut._omp_lane({"batch": True}))
        self.assertEqual("sync", ut._omp_lane({"batch": False}))

    def test_endpoint_con_sabor_batch(self):
        self.assertEqual("batch", ut._omp_lane(
            {"endpoint": "https://batch.api.example.com/v1"}))
        # endpoint neutro: NO permite inferir sync → None (no se inventa)
        self.assertIsNone(
            ut._omp_lane({"endpoint": "https://api.example.com/v1"}))

    def test_valor_no_interpretable_no_se_inventa(self):
        self.assertIsNone(ut._omp_lane({"lane": "experimental"}))
        self.assertIsNone(ut._omp_lane({"endpoint": 42}))
        self.assertIsNone(ut._omp_lane({}))
        self.assertIsNone(ut._omp_lane({"lane": None}))


if __name__ == "__main__":
    unittest.main()
