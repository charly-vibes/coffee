#!/usr/bin/env python3
"""test_agent_metrics_tasks.py — reconstrucción de tareas, series y cobertura.

Archivo derivado de test_agent_metrics.py (split por tema, coffe-kav.4).
Cada archivo del split es autocontenido: importa el guion como módulo y
define sus propios fixtures.
"""

import importlib.util
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "agent-metrics-tracker.py"

spec = importlib.util.spec_from_file_location("agent_tracker", SCRIPT)
am = importlib.util.module_from_spec(spec)
spec.loader.exec_module(am)

T0 = datetime(2026, 5, 1, 12, 0, tzinfo=timezone.utc)


def at(seconds, role="assistant", **kw):
    turn = {"ts": T0 + timedelta(seconds=seconds), "role": role}
    turn.update(kw)
    return turn


class BuildTasksTest(unittest.TestCase):
    def test_prompt_abre_y_siguiente_prompt_cierra(self):
        tasks = am.build_tasks([
            at(0, "user_prompt"),
            at(10),
            at(60, "user_prompt"),
            at(70),
        ])
        self.assertEqual(len(tasks), 2)
        self.assertAlmostEqual(tasks[0]["busy_s"], 10.0)
        self.assertAlmostEqual(tasks[1]["busy_s"], 10.0)

    def test_turnos_sin_prompt_no_crean_tarea(self):
        self.assertEqual(am.build_tasks([at(0), at(5)]), [])

    def test_gap_cap_recorta_espera_larga(self):
        tasks = am.build_tasks([at(0, "user_prompt"), at(3600)],
                               gap_cap_s=1800)
        self.assertAlmostEqual(tasks[0]["busy_s"], 1800.0)
        self.assertAlmostEqual(tasks[0]["span_s"], 3600.0)

    def test_duration_ms_gana_al_gap(self):
        tasks = am.build_tasks([at(0, "user_prompt"),
                                at(600, dur_s=42.0)])
        self.assertAlmostEqual(tasks[0]["busy_s"], 42.0)

    def test_aborto_y_error_marcan_flags(self):
        tasks = am.build_tasks([
            at(0, "user_prompt"), at(5, stop="aborted"), at(10, stop="error"),
            at(50, "user_prompt"), at(55),
        ])
        self.assertEqual(am.task_flags(tasks[0]), am.FLAG_ABORTED | am.FLAG_ERROR)
        # el prompt que sigue a un fallo dentro de la ventana es reintento
        self.assertEqual(am.task_flags(tasks[1]), am.FLAG_RETRY)

    def test_tool_error_marca_flag(self):
        tasks = am.build_tasks([
            at(0, "user_prompt"), at(3, "tool", is_error=True), at(6),
            at(20, "user_prompt"), at(25),
        ])
        self.assertEqual(am.task_flags(tasks[0]), am.FLAG_TOOL_ERROR)

    def test_retry_solo_si_la_tarea_previa_termino_en_fallo(self):
        tasks = am.build_tasks([
            at(0, "user_prompt"), at(5, stop="error"),      # termina en fallo
            at(30, "user_prompt"), at(35),                  # reintento
            at(400, "user_prompt"), at(405),                # fuera de ventana
            at(800, "user_prompt"), at(805),                # previa limpia
        ], retry_window_s=300)
        self.assertEqual(am.task_flags(tasks[0]), am.FLAG_ERROR)
        self.assertEqual(am.task_flags(tasks[1]), am.FLAG_RETRY)
        self.assertFalse(am.task_flags(tasks[2]) & am.FLAG_RETRY)
        self.assertFalse(am.task_flags(tasks[3]) & am.FLAG_RETRY)

    def test_retry_fuera_de_ventana_no_se_marca(self):
        # la tarea falla a los 5 s; el prompt llega 10 min después
        tasks = am.build_tasks([
            at(0, "user_prompt"), at(5, stop="error"),
            at(600, "user_prompt"), at(605),
        ], retry_window_s=300)
        self.assertEqual(am.task_flags(tasks[1]), 0)

    def test_retry_no_se_marca_si_la_tarea_previa_no_tuvo_actividad(self):
        # tarea con error pero sin turnos con tiempo (busy 0) → no es reintento
        tasks = am.build_tasks([
            at(0, "user_prompt"), at(0, stop="error"),
            at(10, "user_prompt"), at(15),
        ], retry_window_s=300)
        self.assertEqual(len(tasks), 1)
        self.assertEqual(am.task_flags(tasks[0]), 0)

    def test_orphan_turns_se_cuentan(self):
        stats = {}
        am.build_tasks([at(0), at(5), at(10, "user_prompt"), at(15)], stats=stats)
        self.assertEqual(stats["orphan_turns"], 2)

    def test_span_mide_hasta_el_ultimo_turno_de_la_tarea(self):
        tasks = am.build_tasks([at(0, "user_prompt"), at(5),
                                at(10 * 3600, "user_prompt"), at(10 * 3600 + 5)])
        self.assertEqual(tasks[0]["span_s"], 5)
        self.assertFalse(tasks[0]["clipped"])

    def test_span_se_recorta_a_max_task(self):
        tasks = am.build_tasks([at(0, "user_prompt"), at(10 * 3600),
                                at(10 * 3600 + 1, "user_prompt"),
                                at(10 * 3600 + 2)],
                               max_task_s=14400)
        self.assertEqual(tasks[0]["span_s"], 14400)
        self.assertTrue(tasks[0]["clipped"])

    def test_busy_nunca_supera_el_span(self):
        tasks = am.build_tasks([at(0, "user_prompt"), at(5, dur_s=3600)])
        self.assertLessEqual(tasks[0]["busy_s"], tasks[0]["span_s"])

    def test_turnos_fuera_de_orden_se_ordenan(self):
        tasks = am.build_tasks([at(60, "user_prompt"), at(0, "user_prompt"),
                                at(10)])
        # ordenado: prompt 0 → assistant 10 → prompt 60 (sin turnos = sin tarea)
        self.assertEqual(len(tasks), 1)
        self.assertAlmostEqual(tasks[0]["busy_s"], 10.0)


class SeriesTest(unittest.TestCase):
    def setUp(self):
        self.tasks = am.build_tasks([
            at(0, "user_prompt"), at(30, stop="aborted"),
            at(86400, "user_prompt"), at(86430),
        ])
        self.tasks[0]["source"] = "pi"
        self.tasks[0]["model"] = "m1"
        self.tasks[1]["source"] = "pi"
        self.tasks[1]["model"] = "m2"

    def test_series_indices_y_flags(self):
        days = sorted({t["_start"].date().isoformat() for t in self.tasks})
        s = am.series(self.tasks, days, ["pi"], ["m1", "m2"])
        self.assertEqual(s["day"], [0, 1])
        self.assertEqual(s["s"], [30, 30])
        self.assertEqual(s["sp"], [30, 30])
        self.assertEqual(s["f"][0], am.FLAG_ABORTED)
        self.assertEqual(s["model"], [0, 1])

    def test_daily_suma_por_dia(self):
        daily = am.daily_from_tasks(self.tasks)
        self.assertEqual(daily["2026-05-01"]["prompts"], 1)
        self.assertEqual(daily["2026-05-01"]["aborted"], 1)
        self.assertEqual(daily["2026-05-02"]["aborted"], 0)

    def test_dia_local_usa_la_tz_del_reporte(self):
        tz = am.tz_from_offset("-03")
        # 01:00Z = 22:00 del día anterior en -03: cambia de día
        late = {"_start": T0.replace(hour=1, minute=0)}
        self.assertEqual(am.task_day(late), "2026-05-01")
        self.assertEqual(am.task_day(late, tz), "2026-04-30")
        # 12:00Z = 09:00 local: mismo día
        self.assertEqual(am.task_day({"_start": T0}, tz), "2026-05-01")

    def test_tz_from_offset_formatos(self):
        self.assertEqual(am.tz_from_offset("-03").utcoffset(None),
                         timedelta(hours=-3))
        self.assertEqual(am.tz_from_offset("+05:30").utcoffset(None),
                         timedelta(hours=5, minutes=30))
        self.assertIsNone(am.tz_from_offset(""))
        self.assertIsNone(am.tz_from_offset("no-tz"))


class CoverageTest(unittest.TestCase):
    def test_cobertura_declara_fuentes_sin_turnos(self):
        cov = am.summarize_coverage({"sessions": 3}, {"sessions": 2})
        by = {c["source"]: c for c in cov}
        self.assertTrue(by["pi"]["abort_signal"])
        self.assertFalse(by["claude-cli"]["abort_signal"])
        self.assertFalse(by["amp"]["turn_level"])
        self.assertIsNone(by["amp"]["sessions"])
        self.assertIn("turnos", by["amp"]["note"])


class TasklessPromptTest(unittest.TestCase):
    """Prompt abortado antes de la respuesta ⇒ cost == 0, s == 0, y ninguna
    fila en sessions[] (la sesión solo entra si tuvo alguna tarea)."""

    def test_prompt_sin_respuesta_no_deja_tarea_ni_sesion(self):
        ses = {"source": "pi", "project": "p", "session_id": "s1"}
        tasks = am.build_tasks([at(0, "user_prompt", ses=ses)])
        self.assertEqual(tasks, [])
        self.assertEqual(am._sessions_from_tasks(tasks), [])

    def test_sesion_con_una_tarea_y_un_prompt_abortado(self):
        ses = {"source": "pi", "project": "p", "session_id": "s1"}
        tasks = am.build_tasks([
            at(0, "user_prompt", ses=ses),          # abortado: sin respuesta
            at(10, "user_prompt", ses=ses),
            at(20, ses=ses, cost=0.5,
               usage={"in": 3, "out": 1, "cache_read": 0, "cache_write": 0}),
        ])
        self.assertEqual(len(tasks), 1)
        self.assertAlmostEqual(tasks[0]["cost"], 0.5)
        self.assertEqual(tasks[0]["busy_s"], 10.0)
        self.assertEqual(am._sessions_from_tasks(tasks), [
            {"source": "pi", "project": "p", "session_id": "s1"}])
        s = am.series(tasks, ["2026-05-01"], ["pi"], ["m1"])
        self.assertEqual(s["s"], [10])
        self.assertEqual(s["sid"], [0])
        self.assertEqual(s["cost"], [0.5])
        self.assertEqual(s["tokens"],
                         [{"in": 3, "out": 1, "cache_read": 0,
                           "cache_write": 0}])


class TaskTokensTest(unittest.TestCase):
    """coffe-o50: tasks.tokens recibe los tokens de los turnos assistant.

    Diagnóstico del ticket: el feed NO está roto — turns_from_pi /
    turns_from_claude ya traen `usage` (verificado sobre los logs reales:
    ~298k/301k turnos pi y ~7.9k/8k claude con usage) y _apply_assistant_turn
    lo acumula. Las tareas con tokens en 0 son las de turnos assistant sin
    usage (abortos, respuestas vacías); la invarianta observable es:
    coste > 0 ⇒ tokens > 0, y tokens == 0 solo cuando el turno no trajo
    usage (coste también 0) — nunca pérdida silenciosa de usage presente."""

    def test_tokens_suman_los_turnos_assistant_de_la_tarea(self):
        tasks = am.build_tasks([
            at(0, "user_prompt"),
            at(10, cost=0.1,
               usage={"in": 100, "out": 20, "cache_read": 500, "cache_write": 7}),
            at(20, cost=0.2,
               usage={"in": 50, "out": 30, "cache_read": 400, "cache_write": 3}),
            at(30, "user_prompt"),
        ])
        self.assertEqual(len(tasks), 1)
        self.assertAlmostEqual(tasks[0]["cost"], 0.3)
        self.assertEqual(tasks[0]["tokens"],
                         {"in": 150, "out": 50, "cache_read": 900,
                          "cache_write": 10})
        s = am.series(tasks, ["2026-05-01"], ["pi"], ["m1"])
        self.assertEqual(s["tokens"],
                         [{"in": 150, "out": 50, "cache_read": 900,
                           "cache_write": 10}])

    def test_turno_sin_usage_deja_tokens_en_cero_y_sin_coste(self):
        # Caso bug del ticket: feed sin usage. No hay pérdida silenciosa de
        # usage presente: si el turno no trajo usage, tampoco trajo coste
        # (_cost_from → 0.0), así que la tarea queda 0/0 de forma explícita
        # y detectable (tokens 0 ∧ cost 0 ⇒ turnos sin telemetría).
        tasks = am.build_tasks([
            at(0, "user_prompt"),
            at(10, cost=0.0, usage={}),
            at(20, "user_prompt"),
        ])
        self.assertEqual(len(tasks), 1)
        self.assertAlmostEqual(tasks[0]["cost"], 0.0)
        self.assertEqual(tasks[0]["tokens"],
                         {"in": 0, "out": 0, "cache_read": 0, "cache_write": 0})

    def test_invariante_coste_positivo_implica_usage(self):
        # El feed real no puede producir coste > 0 con tokens en 0: el coste
        # viaja en el mismo usage que los tokens (coffe-o50).
        turns = [
            at(0, "user_prompt"),
            at(10, cost=0.7,
               usage={"in": 10, "out": 5, "cache_read": 0, "cache_write": 0}),
            at(20, "user_prompt"),
        ]
        tasks = am.build_tasks(turns)
        self.assertTrue(tasks[0]["cost"] > 0)
        self.assertTrue(any(tasks[0]["tokens"].values()))


class SessionBoundaryTest(unittest.TestCase):
    """Una tarea no cruza sesiones: el primer turno de otra sesión cierra la
    tarea abierta, aunque no haya prompt nuevo en el medio."""

    def test_respuesta_de_otra_sesion_cierra_la_tarea(self):
        sa = {"source": "pi", "project": "a", "session_id": "s-a"}
        sb = {"source": "pi", "project": "b", "session_id": "s-b"}
        stats = {}
        tasks = am.build_tasks([
            at(0, "user_prompt", ses=sa), at(5, ses=sa),
            at(10, ses=sb),                                  # otra sesión
            at(20, "user_prompt", ses=sb), at(25, ses=sb),
        ], stats=stats)
        self.assertEqual(len(tasks), 2)
        sessions = am._sessions_from_tasks(tasks)
        self.assertEqual([s["session_id"] for s in sessions], ["s-a", "s-b"])
        self.assertEqual([t["_sid"] for t in tasks], [0, 1])
        self.assertEqual([s["project"] for s in sessions], ["a", "b"])


class TaskClassTest(unittest.TestCase):
    """coffe-d7b: clasificador determinista glue/judgment/repair-only sobre
    el opening prompt. Precedencia judgment > glue > repair-only; sin match
    → unknown con razón; el tag del bead (labels) gana sobre la heurística."""

    def test_glue_exploracion(self):
        for p in ("Explora el módulo de beads", "investiga por qué falla",
                  "lee el README y documenta la API", "write docs for X",
                  "test scaffold para el loader", "spike: cómo funciona series"):
            cls, why = am.classify_task(p)
            self.assertEqual(cls, "glue", p)
            self.assertTrue(why, p)

    def test_judgment_diseno(self):
        for p in ("Refactoriza aggregate", "migra a series compactas",
                  "rediseña el routing cross-file", "arquitectura del tracker",
                  "fix final del bug de atribución", "cierra el bug de retry",
                  "decide el diseño del cache"):
            cls, _ = am.classify_task(p)
            self.assertEqual(cls, "judgment", p)

    def test_repair_only(self):
        for p in ("fix the flaky test", "bug en el parser", "corrige el typo",
                  "repará el join de sesiones"):
            cls, _ = am.classify_task(p)
            self.assertEqual(cls, "repair-only", p)

    def test_precedencia_judgment_sobre_glue_y_repair(self):
        cls, _ = am.classify_task("explora y documenta, luego refactoriza")
        self.assertEqual(cls, "judgment")
        cls, _ = am.classify_task("fix final del bug en docs y explora el módulo")
        self.assertEqual(cls, "judgment")
        cls, _ = am.classify_task("lee el módulo y arregla el typo")
        self.assertEqual(cls, "glue")

    def test_unknown_con_razon(self):
        cls, why = am.classify_task("agregá la columna de coste a la tabla")
        self.assertEqual(cls, "unknown")
        self.assertTrue(why)
        cls, why = am.classify_task("")
        self.assertEqual(cls, "unknown")
        self.assertTrue(why)

    def test_bead_tag_gana_sobre_heuristica(self):
        # prompt de repair, bead etiquetada docs → glue (el tag gana)
        cls, why = am.classify_task("fix the bug", bead_labels=["docs"])
        self.assertEqual(cls, "glue")
        self.assertIn("docs", why)
        # bead etiquetada architecture → judgment aunque el prompt sea glue
        cls, _ = am.classify_task("explora el módulo",
                                  bead_labels=["architecture"])
        self.assertEqual(cls, "judgment")
        # labels sin mapeo → cae a la heurística
        cls, _ = am.classify_task("fix the bug", bead_labels=["urgent"])
        self.assertEqual(cls, "repair-only")

    def test_build_tasks_clasifica_cada_tarea(self):
        turns = [at(0, "user_prompt", text="explora el módulo"),
                 at(10, "assistant"),
                 at(20, "user_prompt", text="fix the bug del parser"),
                 at(30, "assistant")]
        tasks = am.build_tasks(turns)
        self.assertEqual([t["class"] for t in tasks], ["glue", "repair-only"])
        self.assertTrue(all(t["class_reason"] for t in tasks))

    def test_series_incluye_array_cls(self):
        turns = [at(0, "user_prompt", text="explora", ses={"session_id": "s"}),
                 at(10, "assistant")]
        tasks = am.build_tasks(turns)
        days, sources, models = ["2026-05-01"], ["pi"], ["m"]
        out = am.series(tasks, days, sources, models)
        self.assertEqual(out["cls"], ["glue"])

    def test_series_incluye_array_route_decision(self):
        # coffe-9j3: array paralelo nullable — la tarea cuyo turno trae
        # route_decision lo lleva; la sin señal va null (runner omp sin
        # escribir la señal todavía).
        ses = {"session_id": "s"}  # ses compara por identidad (coffe-dnx.3)
        turns = [at(0, "user_prompt", text="fix del parser",
                    ses=ses, route_decision="escalated"),
                 at(10, "assistant"),
                 at(60, "user_prompt", text="explora", ses=ses),
                 at(70, "assistant")]
        tasks = am.build_tasks(turns)
        out = am.series(tasks, ["2026-05-01"], ["pi"], ["m"])
        self.assertEqual(out["route_decision"], ["escalated", None])
        # convención de unique_route_decision: mixed con conflicto también viaja
        turns_mixed = [at(0, "user_prompt", text="fix",
                          ses={"session_id": "s"}, route_decision="mixed"),
                       at(10, "assistant")]
        out2 = am.series(am.build_tasks(turns_mixed),
                         ["2026-05-01"], ["pi"], ["m"])
        self.assertEqual(out2["route_decision"], ["mixed"])

    def test_models_stats_por_clase(self):
        def t(prompt, model):
            return am.build_tasks([
                at(0, "user_prompt", text=prompt), at(10, "assistant")])[0] \
                | {"model": model}
        tasks = [t("explora el módulo", "haiku"),
                 t("escribe docs", "haiku"),
                 t("refactoriza aggregate", "glm"),
                 t("fix the bug", "glm")]
        agg = am.models_from_tasks(tasks)
        self.assertEqual(agg["haiku"]["class_n"]["glue"], 2)
        self.assertEqual(agg["haiku"]["class_share"]["glue"], 1.0)
        self.assertEqual(agg["glm"]["class_n"]["judgment"], 1)
        self.assertEqual(agg["glm"]["class_n"]["repair-only"], 1)
        self.assertAlmostEqual(agg["glm"]["class_share"]["repair-only"], 0.5)


class RetryAmplificationTest(unittest.TestCase):
    """coffe-wdr: attempts_total / logical_requests por tarea y vista
    by-model, con la MISMA definición de retry del daily (prompt que abre
    tarea ≤ retry_window_s tras una tarea previa que terminó en fallo y
    tuvo actividad). attempts = tareas; logical = tareas no-retry."""

    def test_tarea_sin_reintento_es_uno_a_uno(self):
        tasks = am.build_tasks([at(0, "user_prompt"), at(10)])
        self.assertEqual(tasks[0]["att"], 1)
        self.assertEqual(tasks[0]["log"], 1)

    def test_cadena_de_reintentos_amplifica(self):
        # 1 petición lógica, 3 intentos: prompt → fallo → retry ×2
        tasks = am.build_tasks([
            at(0, "user_prompt"), at(5, stop="error"),
            at(60, "user_prompt"), at(65, stop="error"),     # retry
            at(120, "user_prompt"), at(125),                 # retry
        ], retry_window_s=300)
        self.assertEqual(len(tasks), 3)
        self.assertEqual([t["att"] for t in tasks], [1, 1, 1])
        self.assertEqual([t["log"] for t in tasks], [1, 0, 0])
        self.assertEqual(sum(t["att"] for t in tasks), 3)
        self.assertEqual(sum(t["log"] for t in tasks), 1)

    def test_reintento_fuera_de_ventana_es_logico(self):
        tasks = am.build_tasks([
            at(0, "user_prompt"), at(5, stop="error"),
            at(600, "user_prompt"), at(605),                 # fuera de ventana
        ], retry_window_s=300)
        self.assertEqual([t["log"] for t in tasks], [1, 1])

    def test_tarea_de_un_turno(self):
        # un prompt + una respuesta: 1 tarea, 1:1
        tasks = am.build_tasks([at(0, "user_prompt"), at(5)])
        self.assertEqual(len(tasks), 1)
        self.assertEqual((tasks[0]["att"], tasks[0]["log"]), (1, 1))

    def test_series_traen_arrays_att_y_log(self):
        tasks = am.build_tasks([
            at(0, "user_prompt", model="m1"), at(5, stop="error"),
            at(60, "user_prompt", model="m1"), at(65),
        ], retry_window_s=300)
        out = am.series(tasks, ["2026-05-01"], ["pi"], ["m1"])
        self.assertEqual(out["att"], [1, 1])
        self.assertEqual(out["log"], [1, 0])

    def test_models_stats_agrega_por_modelo(self):
        tasks = am.build_tasks([
            # m1: 1 lógica + 2 reintentos (amplificación 3:1); el modelo de
            # la tarea viene de sus turnos assistant
            at(0, "user_prompt"), at(5, model="m1", stop="error"),
            at(60, "user_prompt"), at(65, model="m1", stop="error"),
            at(120, "user_prompt"), at(125, model="m1"),
            # m2: sin reintentos
            at(200, "user_prompt"), at(205, model="m2"),
        ], retry_window_s=300)
        stats = am.models_from_tasks(tasks)
        unkn = {"glue": 0, "judgment": 0, "repair-only": 0, "unknown": 3}
        self.assertEqual(stats["m1"], {"attempts": 3, "logical": 1,
                                       "retries": 2, "retry_rate": 0.6667,
                                       "class_n": dict(unkn),
                                       "class_share": {c: v / 3 for c, v
                                                       in unkn.items()}})
        self.assertEqual(stats["m2"], {"attempts": 1, "logical": 1,
                                       "retries": 0, "retry_rate": 0.0,
                                       "class_n": {c: int(c == "unknown")
                                                   for c in unkn},
                                       "class_share": {c: float(c == "unknown")
                                                       for c in unkn}})
        for cell in stats.values():
            self.assertGreaterEqual(cell["attempts"], cell["logical"])
            self.assertGreaterEqual(1.0, cell["retry_rate"])
            self.assertGreaterEqual(cell["retry_rate"], 0.0)


class AcceptanceReworkTest(unittest.TestCase):
    """coffe-x4k: first-pass acceptance + rework multiplier por modelo,
    cruzando task_beads (filas de atribución por índice de tarea) con el
    modelo de cada tarea. Gate del promotion: acceptance dentro de 10 pts
    del baseline Y rework_multiplier < 2×."""

    @staticmethod
    def _fixtures():
        # ledger: b-ok cerrada; b-open abierta (closed_at None)
        beads = [{"id": "b-ok", "closed_at": T0},
                 {"id": "b-open", "closed_at": None},
                 {"id": "b-multi", "closed_at": T0}]
        # cohort no ambigua (n_sessions >= 1, n_temporal == 0)
        per_bead = {"b-ok": {"n_sessions": 1, "n_temporal": 0},
                    "b-open": {"n_sessions": 1, "n_temporal": 0},
                    "b-multi": {"n_sessions": 2, "n_temporal": 0}}
        tasks = [{"model": "m1"}, {"model": "m1"}, {"model": "m1"},
                 {"model": "m2"}, {"model": "m2"}, {"model": "m3"}]
        rows = [
            {"task": 0, "bead": "b-ok", "method": "explicit"},
            {"task": 1, "bead": "b-open", "method": "git"},
            # tarea 2: fila temporal sola → fuera del denominador (conf 0.5,
            # nunca aceptación): no suma tasks_with_bead
            {"task": 2, "bead": "b-ok", "method": "temporal"},
            # m2: dos tareas sobre la misma bead → multiplier 2.0
            {"task": 3, "bead": "b-multi", "method": "explicit"},
            {"task": 4, "bead": "b-multi", "method": "explicit"},
            # tarea 5 (m3) sin bead
        ]
        return tasks, rows, per_bead, beads

    def test_acceptance_y_multiplier_por_modelo(self):
        tasks, rows, per_bead, beads = self._fixtures()
        out = am.acceptance_from_task_beads(tasks, rows, per_bead, beads)
        self.assertEqual(out["by_model"]["m1"]["tasks_with_bead"], 2)
        self.assertEqual(out["by_model"]["m1"]["accepted_first_pass"], 1)
        self.assertEqual(out["by_model"]["m1"]["acceptance_rate"], 0.5)
        self.assertEqual(out["by_model"]["m1"]["rework_multiplier"], 1.0)
        # m2: 2 tareas → 1 bead = rework 2× (en el borde del gate)
        m2 = out["by_model"]["m2"]
        self.assertEqual((m2["accepted_first_pass"],
                          m2["rework_multiplier"]), (2, 2.0))
        # cohort del bloque declarada
        self.assertEqual(out["tasks_with_bead"], 4)
        self.assertEqual(out["n_tasks"], 6)

    def test_modelo_sin_beads_es_na_con_razon(self):
        tasks, rows, per_bead, beads = self._fixtures()
        out = am.acceptance_from_task_beads(tasks, rows, per_bead, beads)
        m3 = out["by_model"]["m3"]
        self.assertIsNone(m3["acceptance_rate"])
        self.assertIsNone(m3["rework_multiplier"])
        self.assertEqual(m3["tasks_with_bead"], 0)
        self.assertTrue(m3["reason"])

    def test_fila_temporal_no_denomina(self):
        # solo filas temporal → n/a con razón, nunca rate 0 inflado
        tasks = [{"model": "m1"}]
        rows = [{"task": 0, "bead": "b-ok", "method": "temporal"}]
        per_bead = {"b-ok": {"n_sessions": 0, "n_temporal": 1}}
        out = am.acceptance_from_task_beads(
            tasks, rows, per_bead, [{"id": "b-ok", "closed_at": T0}])
        self.assertIsNone(out["by_model"]["m1"]["acceptance_rate"])


class AttentionCostTest(unittest.TestCase):
    """coffe-93vb: coste por accepted ticket en moneda de atención —
    interventions_per_accepted por lane/modelo, attention minutes/day vs
    budget 150, y best lane/model por accepted per human minute."""

    @staticmethod
    def _fixtures(with_lane=False):
        beads = [{"id": "b-ok", "closed_at": T0},
                 {"id": "b-open", "closed_at": None},
                 {"id": "b-multi", "closed_at": T0}]
        per_bead = {"b-ok": {"n_sessions": 1, "n_temporal": 0},
                    "b-open": {"n_sessions": 1, "n_temporal": 0},
                    "b-multi": {"n_sessions": 2, "n_temporal": 0}}
        lane = (lambda: {"lane": "glm"}) if with_lane else (lambda: {})
        tasks = [
            {"model": "m1", "aborted": True, **lane()},
            {"model": "m1", **lane()},
            {"model": "m1", "retry": True, **lane()},
            {"model": "m2", "retry": True, **lane()},
            {"model": "m2", **lane()},
            {"model": "m3", **lane()},
        ]
        rows = [
            {"task": 0, "bead": "b-ok", "method": "explicit"},
            {"task": 1, "bead": "b-open", "method": "git"},
            {"task": 3, "bead": "b-multi", "method": "explicit"},
            {"task": 4, "bead": "b-multi", "method": "explicit"},
        ]
        return tasks, rows, per_bead, beads

    KW = {"window_days": 10, "minutes_per_intervention": 6,
          "daily_budget_minutes": 150}

    def test_interventions_per_100_y_attention_por_modelo(self):
        tasks, rows, per_bead, beads = self._fixtures()
        acc = am.acceptance_from_task_beads(tasks, rows, per_bead, beads)
        out = am.models_attention(tasks, acc, **self.KW)
        m1 = out["by_model"]["m1"]
        # m1: 2 intervenciones (abort+retry), 1 accepted → 200.0/100
        self.assertEqual((m1["interventions"], m1["accepted_first_pass"]),
                         (2, 1))
        self.assertEqual(m1["interventions_per_100_accepted"], 200.0)
        m2 = out["by_model"]["m2"]
        self.assertEqual(m2["interventions_per_100_accepted"], 50.0)
        # atención total: 3 interv × 6 min / 10 días = 1.8 min/día, within
        self.assertAlmostEqual(out["attention_minutes_per_day"], 1.8)
        self.assertEqual(out["budget_status"], "within")
        self.assertAlmostEqual(out["budget_ratio"], 0.012)
        # cohort declarada
        self.assertEqual(out["cohort"]["window_days"], 10)
        self.assertEqual(out["cohort"]["denominator"], "accepted_first_pass")

    def test_budget_over(self):
        tasks, rows, per_bead, beads = self._fixtures()
        acc = am.acceptance_from_task_beads(tasks, rows, per_bead, beads)
        out = am.models_attention(
            [{"model": "m1", "aborted": True}] * 30,
            {"by_model": {"m1": {"accepted_first_pass": 5, "reason": None}}},
            window_days=1, minutes_per_intervention=6,
            daily_budget_minutes=150)
        # 30 × 6 = 180 min/día > 150 budget → over, ratio 1.2
        self.assertEqual(out["budget_status"], "over")
        self.assertEqual(out["by_model"]["m1"]["budget_status"], "over")

    def test_best_model_per_human_minute(self):
        tasks, rows, per_bead, beads = self._fixtures()
        acc = am.acceptance_from_task_beads(tasks, rows, per_bead, beads)
        out = am.models_attention(tasks, acc, **self.KW)
        # m2: 2 accepted / 6 min = 0.3333 > m1 1/12
        self.assertEqual(out["best_model_per_human_minute"]["key"], "m2")
        self.assertAlmostEqual(
            out["best_model_per_human_minute"]["accepted_per_human_minute"],
            round(2 / 6, 4))

    def test_lane_na_con_razon(self):
        tasks, rows, per_bead, beads = self._fixtures(with_lane=False)
        acc = am.acceptance_from_task_beads(tasks, rows, per_bead, beads)
        out = am.models_attention(tasks, acc, **self.KW)
        self.assertIsNone(out["by_lane"]["by_lane"])
        self.assertEqual(out["by_lane"]["reason"], "sin_lane_en_tarea")

    def test_lane_split_cuando_la_tarea_trae_lane(self):
        tasks, rows, per_bead, beads = self._fixtures(with_lane=True)
        acc = am.acceptance_from_task_beads(tasks, rows, per_bead, beads)
        out = am.models_attention(tasks, acc, **self.KW, rows=rows,
                                  per_bead=per_bead, beads=beads)
        glm = out["by_lane"]["by_lane"]["glm"]
        self.assertEqual((glm["interventions"], glm["accepted_first_pass"]),
                         (3, 3))
        self.assertEqual(glm["interventions_per_100_accepted"], 100.0)

    def test_best_lane_na_sin_intervenciones(self):
        # lane sin intervenciones: ratio n/a con razón (división por 0 de
        # atención), nunca ∞ inventado; con un solo lane no hay best
        out = am.best_lane_per_human_minute(
            {"glm": {"accepted": 5, "interventions": 0, "window_days": 10}},
            minutes_per_intervention=6, daily_budget_minutes=150)
        glm = out["by_lane"]["glm"]
        self.assertIsNone(glm["accepted_per_human_minute"])
        self.assertEqual(glm["reason"], "sin_intervenciones")
        self.assertIsNone(out["best_lane"])

    def test_best_lane_elige_max_ratio(self):
        out = am.best_lane_per_human_minute(
            {"cheap": {"accepted": 10, "interventions": 20,
                       "window_days": 10},
             "strong": {"accepted": 10, "interventions": 4,
                        "window_days": 10}},
            minutes_per_intervention=6, daily_budget_minutes=150)
        # cheap: 10/120; strong: 10/24 → strong gana por human minute
        self.assertEqual(out["best_lane"], "strong")
        self.assertAlmostEqual(
            out["by_lane"]["strong"]["accepted_per_human_minute"],
            round(10 / 24, 4))

    def test_lane_con_modelo_sin_beads_na(self):
        # modelo sin accepted (m3 sin bead): per_100 n/a con razón
        tasks, rows, per_bead, beads = self._fixtures()
        acc = am.acceptance_from_task_beads(tasks, rows, per_bead, beads)
        out = am.models_attention(tasks, acc, **self.KW)
        m3 = out["by_model"]["m3"]
        self.assertIsNone(m3["interventions_per_100_accepted"])
        self.assertEqual(m3["reason"], "sin_bead_atribuido")


class RouteDecisionTest(unittest.TestCase):
    """coffe-9j3: plumbing de la decisión de routing cheap-first por tarea.

    Señal futura: el runner omp todavía no escribe route_decision (patrón
    coffe-q0l/lane), así que hoy las tareas no la traen. Si el turno que
    abre la tarea la trae, la tarea la lleva con la convención
    _unique_lane: el ÚNICO valor no-null gana; valores distintos →
    ("mixed", razón); sin señal → claves ausentes (nunca inventado).
    Escalar solo por señal (suite fallida, tool errors repetidos, planner
    loop) — NUNCA por task type (coffe-d7b es taxonomía, no señal de
    routing)."""

    def test_tarea_sin_senal_no_declara_route_decision(self):
        # estado HOY: ninguna fuente emite route_decision
        tasks = am.build_tasks([at(0, "user_prompt"), at(10)])
        self.assertEqual(1, len(tasks))
        self.assertNotIn("route_decision", tasks[0])
        self.assertNotIn("route_reason", tasks[0])

    def test_tarea_trae_route_decision_del_prompt(self):
        tasks = am.build_tasks([
            at(0, "user_prompt", route_decision="cheap_first"), at(10)])
        self.assertEqual("cheap_first", tasks[0]["route_decision"])
        self.assertNotIn("route_reason", tasks[0])  # razón solo si mixed

    def test_unico_valor_no_null_gana(self):
        self.assertEqual(("escalated", None),
                         am.unique_route_decision([None, "escalated", None]))

    def test_valores_distintos_es_mixed_con_razon(self):
        dec, why = am.unique_route_decision(["cheap_first", "escalated"])
        self.assertEqual("mixed", dec)
        self.assertIn("cheap_first", why)
        self.assertIn("escalated", why)

    def test_sin_senal_es_none_sin_razon(self):
        self.assertEqual((None, None), am.unique_route_decision([None, None]))
        self.assertEqual((None, None), am.unique_route_decision([]))


class EscalationRateTest(unittest.TestCase):
    """coffe-9j3: escalation rate como función pura + kill rule.

    Kill rule del sweep: >40% de tareas escaladas ⇒ el router cheap-first
    cuesta más que correr el strong model directo (colapso a single strong
    model). Sin tareas con decisión → n/a con razón (estado actual
    esperado: el runner no escribe la señal todavía)."""

    def _task(self, route=None):
        t = am.build_tasks([at(0, "user_prompt"), at(10)])[0]
        if route is not None:
            t["route_decision"] = route
        return t

    def test_sin_decisiones_es_na_con_razon(self):
        r = am.escalation_rate([self._task(), self._task()])
        self.assertIsNone(r["escalation_rate"])
        self.assertIsNone(r["router_not_worth_it"])
        self.assertIn("route_decision", r["reason"])

    def test_lista_vacia_es_na(self):
        self.assertIsNone(am.escalation_rate([])["escalation_rate"])

    def test_rate_y_kill_rule_flag(self):
        # 2/4 escaladas = 50% > 40% → router_not_worth_it
        tasks = [self._task("escalated"), self._task("escalated"),
                 self._task("cheap_first"), self._task("cheap_first")]
        r = am.escalation_rate(tasks)
        self.assertEqual(4, r["decided"])
        self.assertEqual(2, r["escalated"])
        self.assertAlmostEqual(0.5, r["escalation_rate"])
        self.assertTrue(r["router_not_worth_it"])

    def test_bajo_umbral_no_flag(self):
        tasks = [self._task("escalated")] + [self._task("cheap_first")] * 4
        r = am.escalation_rate(tasks)
        self.assertAlmostEqual(0.2, r["escalation_rate"])
        self.assertFalse(r["router_not_worth_it"])

    def test_sin_decision_no_denomina_y_mixed_no_clasifica(self):
        tasks = [self._task("escalated"), self._task(),
                 self._task("mixed")]
        r = am.escalation_rate(tasks)
        self.assertEqual(1, r["decided"])
        self.assertEqual(1, r["escalated"])
        self.assertEqual(1, r["mixed"])
        self.assertAlmostEqual(1.0, r["escalation_rate"])


if __name__ == "__main__":
    unittest.main()
