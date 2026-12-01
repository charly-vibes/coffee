#!/usr/bin/env python3
"""test_agent_metrics_task_beads.py — atribución tarea↔bead y coste por bead.

Archivo derivado de test_agent_metrics.py (split por tema, coffe-kav.4).
Cada archivo del split es autocontenido: importa el guion como módulo y
define sus propios fixtures.
"""

import importlib.util
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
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

class TaskBeadsTest(unittest.TestCase):
    """coffe-dnx.5: atribución tarea↔bead y fórmula de coste por bead."""

    SES = {"source": "pi", "project": "coffee", "session_id": "s1"}

    def bead(self, bid, started=-3600, closed=3600):
        return {"id": bid, "repo": "charly/coffee", "path": Path("/x/coffee"),
                "started_at": T0 + timedelta(seconds=started),
                "closed_at": (T0 + timedelta(seconds=closed)) if closed else None}

    def tasks_with_prompt(self, *prompts, session_id="s1"):
        turns, ts = [], 0
        ses = dict(self.SES, session_id=session_id)
        for p in prompts:
            turns.append(at(ts, "user_prompt", text=p, ses=ses))
            turns.append(at(ts + 10, ses=ses))
            ts += 30
        tasks = am.build_tasks(turns)
        am._sessions_from_tasks(tasks)
        return tasks

    def test_prompt_con_id_es_explicit_1(self):
        rows, _ = am.attribute_task_beads(
            self.tasks_with_prompt("arregla coffe-abc ya"),
            [self.bead("coffe-abc")])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["method"], "explicit")
        self.assertEqual(rows[0]["confidence"], 1.0)
        self.assertEqual(rows[0]["bead"], "coffe-abc")

    def test_temporal_dentro_de_ventana_nosuma_coste(self):
        tasks = self.tasks_with_prompt("sin ids acá")
        rows, sessions = am.attribute_task_beads(
            tasks, [self.bead("coffe-abc")])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["method"], "temporal")
        self.assertLessEqual(rows[0]["confidence"], 0.5)
        self.assertEqual(rows[0]["window"]["started_at"],
                         (T0 - timedelta(seconds=3600)).isoformat())
        per_bead, _ = am.compute_bead_costs(
            rows, sessions, [{"session_id": "s1", "cost_effective": 7.0}])
        # temporal NO contribuye al coste (solo n_temporal)
        self.assertEqual(per_bead["coffe-abc"]["cost_per_bead"], 0.0)
        self.assertEqual(per_bead["coffe-abc"]["n_sessions"], 0)
        self.assertEqual(per_bead["coffe-abc"]["n_temporal"], 1)

    def test_temporal_emitido_como_explicit_falla(self):
        # guarda: una fila temporal lleva method temporal y confianza <= 0.5;
        # emitirla como explicit (confidence 1.0) rompe ambos asserts
        rows, _ = am.attribute_task_beads(
            self.tasks_with_prompt("sin ids acá"), [self.bead("coffe-abc")])
        self.assertTrue(rows)
        for r in rows:
            self.assertNotEqual(r["method"], "explicit")
            self.assertLessEqual(r["confidence"], 0.5)

    def test_dos_sesiones_explicit_suman_coste_exacto(self):
        tasks = (self.tasks_with_prompt("toca coffe-abc", session_id="s1")
                 + self.tasks_with_prompt("toca coffe-abc", session_id="s2"))
        rows, sessions = am.attribute_task_beads(tasks, [self.bead("coffe-abc")])
        per_bead, _ = am.compute_bead_costs(rows, sessions, [
            {"session_id": "s1", "cost_effective": 2.0},
            {"session_id": "s2", "cost_effective": 3.5}])
        self.assertEqual(per_bead["coffe-abc"]["n_sessions"], 2)
        self.assertAlmostEqual(per_bead["coffe-abc"]["cost_per_bead"], 5.5)

    def test_sesion_en_dos_beads_se_reparte_split(self):
        tasks = self.tasks_with_prompt("coffe-abc y coffe-def")
        rows, sessions = am.attribute_task_beads(
            tasks, [self.bead("coffe-abc"), self.bead("coffe-def")])
        per_bead, _ = am.compute_bead_costs(
            rows, sessions, [{"session_id": "s1", "cost_effective": 10.0}])
        splits = [r for r in rows if r.get("split")]
        self.assertEqual(len(splits), 2)
        self.assertAlmostEqual(sum(per_bead[b]["cost_per_bead"]
                                   for b in ("coffe-abc", "coffe-def")),
                               10.0, places=6)
        self.assertAlmostEqual(per_bead["coffe-abc"]["cost_per_bead"], 5.0)
        self.assertAlmostEqual(per_bead["coffe-def"]["cost_per_bead"], 5.0)

    def test_sin_beads_la_tarea_no_aparece(self):
        rows, _ = am.attribute_task_beads(
            self.tasks_with_prompt("nada que ver"), [])
        self.assertEqual(rows, [])

    # coffe-d7b: el override de clase por bead tags vive post-join, en el
    # punto donde cada tarea ya conoce su bead (attribute_task_beads).
    def _bead_with_labels(self, bid, labels, started=-3600, closed=3600):
        b = self.bead(bid, started=started, closed=closed)
        b["labels"] = list(labels)
        return b

    def test_bead_label_glue_sobre_prompt_neutro(self):
        tasks = self.tasks_with_prompt("seguí con lo que quedó")
        beads = [self._bead_with_labels("coffe-abc", ["glue"])]
        rows, _ = am.attribute_task_beads(tasks, beads)
        self.assertEqual(len(rows), 1)
        self.assertEqual(tasks[0]["class"], "glue")
        self.assertEqual(tasks[0]["class_reason"], "bead:glue")

    def test_bead_label_judgment_y_bug(self):
        tasks = self.tasks_with_prompt("mirá coffe-aaa", "tocá el botón")
        beads = [self._bead_with_labels("coffe-aaa", ["architecture"],
                                        started=-3600, closed=-60),
                 self._bead_with_labels("coffe-bbb", ["bug"])]
        rows, _ = am.attribute_task_beads(tasks, beads)
        by_task = {r["task"]: r for r in rows}
        self.assertEqual(tasks[by_task[0]["task"]]["class"], "judgment")
        self.assertEqual(tasks[by_task[1]["task"]]["class"], "repair-only")

    def test_bead_sin_labels_deja_la_clase_del_prompt(self):
        tasks = self.tasks_with_prompt("arregla el bug del login")
        before = (tasks[0]["class"], tasks[0]["class_reason"])
        beads = [self._bead_with_labels("coffe-abc", [])]
        am.attribute_task_beads(tasks, beads)
        self.assertEqual((tasks[0]["class"], tasks[0]["class_reason"]), before)
        # sin labels mapeables no hay reason nuevo de bead
        self.assertFalse(str(tasks[0]["class_reason"]).startswith("bead:"))

    def test_label_sin_mapeo_cae_a_heuristica_del_prompt(self):
        tasks = self.tasks_with_prompt("hacé un refactor del módulo")
        beads = [self._bead_with_labels("coffe-abc", ["p2", "backend"])]
        am.attribute_task_beads(tasks, beads)
        self.assertEqual(tasks[0]["class"], "judgment")
        self.assertTrue(str(tasks[0]["class_reason"]).startswith("keyword:"))

    def test_load_bead_records_trae_labels(self):
        # coffe-d7b: issues.jsonl con labels; issues sin labels → []
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "charly" / "coffee"
            (repo / ".beads").mkdir(parents=True)
            issues = [
                {"id": "coffe-abc", "labels": ["glue", "scaffold"],
                 "started_at": "2026-05-01T11:00:00Z",
                 "closed_at": "2026-05-01T13:00:00Z"},
                {"id": "coffe-def", "started_at": "2026-05-01T11:00:00Z"},
            ]
            (repo / ".beads" / "issues.jsonl").write_text(
                "\n".join(json.dumps(i) for i in issues) + "\n",
                encoding="utf-8")
            beads = am.load_bead_records([repo], prefixes=[str(root)])
        by_id = {b["id"]: b for b in beads}
        self.assertEqual(by_id["coffe-abc"]["labels"], ["glue", "scaffold"])
        self.assertEqual(by_id["coffe-def"]["labels"], [])

    def test_doc_completo_valida_contra_schema(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "charly" / "coffee"
            (repo / ".beads").mkdir(parents=True)
            issues = [{"id": "coffe-abc",
                       "started_at": (T0 - timedelta(hours=1)).isoformat(),
                       "closed_at": (T0 + timedelta(hours=1)).isoformat()}]
            (repo / ".beads" / "issues.jsonl").write_text(
                "\n".join(json.dumps(i) for i in issues), encoding="utf-8")
            tasks = self.tasks_with_prompt("implemento coffe-abc")
            spend = [{"session_id": "s1", "cost_effective": 4.0}]
            doc = am.build_task_beads_doc(
                tasks, [repo], prefixes=[tmp], session_spend=spend,
                run=lambda args, cwd: "")
        self.assertEqual(len(doc["task_beads"]), 1)
        self.assertEqual(doc["task_beads"][0]["method"], "explicit")
        self.assertEqual(doc["beads"][0]["cost_per_bead"], 4.0)
        self.assertEqual(doc["n_beads_sin_coste"], 0)
        self.assertAlmostEqual(doc["cost_per_bead_p50"], 4.0)
        self.assertEqual(am._task_beads_schema_errors(doc), [])

    def test_cli_valida_task_beads_contra_schema(self):
        import subprocess
        data = REPO / "data" / "task_beads.json"
        if not data.exists():
            self.skipTest("artefacto no generado")
        self.assertEqual(subprocess.run(
            ["python3", str(SCRIPT), "--validate-task-beads", str(data)],
            capture_output=True, text=True, timeout=120).returncode, 0)


class AcceptedBeadCostTest(unittest.TestCase):
    """coffe-v7wn.5: coste por bead aceptada (métrica 11 del epic
    ops-continuity). Bead aceptada = cerrada (closed_at del ledger,
    convención `closed` de agent_metrics_beads) Y con aceptación de la
    atribución (cohort no ambigua de ops.completion: n_sessions >= 1,
    n_temporal == 0 — reuso, no reinvención). FPA-008: mes sin beads
    aceptadas → null con razón, nunca 0. Filas temporal nunca suman coste.
    """

    SES = {"source": "pi", "project": "coffee", "session_id": "s1"}

    def bead(self, bid, started=-3600, closed=3600):
        return {"id": bid, "repo": "charly/coffee", "path": Path("/x/coffee"),
                "started_at": T0 + timedelta(seconds=started),
                "closed_at": (T0 + timedelta(seconds=closed)) if closed else None}

    def tasks_with_prompt(self, *prompts, session_id="s1"):
        turns, ts = [], 0
        ses = dict(self.SES, session_id=session_id)
        for p in prompts:
            turns.append(at(ts, "user_prompt", text=p, ses=ses))
            turns.append(at(ts + 10, ses=ses))
            ts += 30
        tasks = am.build_tasks(turns)
        am._sessions_from_tasks(tasks)
        return tasks

    def test_sesion_en_dos_beads_reparte_por_confianza(self):
        # (a) una sesión → dos beads: el coste aparece en ambas con los pesos
        # de confianza (explicit 1.0 vs git 0.8): share = c(s)·w/Σw
        tasks = self.tasks_with_prompt("toca coffe-abc", "esto va por git")
        run = lambda args, cwd: "fix/coffe-def\n"
        rows, sessions = am.attribute_task_beads(
            tasks, [self.bead("coffe-abc"), self.bead("coffe-def")], run=run)
        self.assertEqual({(r["bead"], r["method"]) for r in rows},
                         {("coffe-abc", "explicit"), ("coffe-def", "git")})
        per_bead, _ = am.compute_bead_costs(
            rows, sessions, [{"session_id": "s1", "cost_effective": 9.0}])
        self.assertAlmostEqual(per_bead["coffe-abc"]["cost_per_bead"], 5.0)
        self.assertAlmostEqual(per_bead["coffe-def"]["cost_per_bead"], 4.0)

    def test_bead_varias_sesiones_suman_completo(self):
        # (b) una bead ← varias sesiones: cada sesión aporta su coste entero;
        # el peso reparte el coste de UNA sesión entre SUS beads, no entre
        # sesiones. Métodos distintos (explicit vs git) no cambian la suma.
        tasks = (self.tasks_with_prompt("toca coffe-abc", session_id="s1")
                 + self.tasks_with_prompt("esto va por git", session_id="s2"))
        run = lambda args, cwd: "coffe-abc\n"
        rows, sessions = am.attribute_task_beads(
            tasks, [self.bead("coffe-abc")], run=run)
        methods = {r["method"] for r in rows if r["bead"] == "coffe-abc"}
        self.assertEqual(methods, {"explicit", "git"})
        per_bead, _ = am.compute_bead_costs(rows, sessions, [
            {"session_id": "s1", "cost_effective": 2.0},
            {"session_id": "s2", "cost_effective": 3.5}])
        self.assertEqual(per_bead["coffe-abc"]["n_sessions"], 2)
        self.assertAlmostEqual(per_bead["coffe-abc"]["cost_per_bead"], 5.5)

    def test_bead_solo_temporal_coste_0_contada_y_exclusion_visible(self):
        # (c) bead solo con filas temporal: coste 0 (nunca suma), contada en
        # beads_attributed, excluida de las aceptadas, y la exclusión queda
        # visible en temporal_rows_excluded_pct.
        tasks = self.tasks_with_prompt("sin ids acá")
        beads = [self.bead("coffe-abc")]
        rows, sessions = am.attribute_task_beads(tasks, beads)
        per_bead, _ = am.compute_bead_costs(
            rows, sessions, [{"session_id": "s1", "cost_effective": 7.0}])
        self.assertEqual(per_bead["coffe-abc"]["cost_per_bead"], 0.0)
        self.assertEqual(per_bead["coffe-abc"]["n_temporal"], 1)
        acc = am.accepted_beads_block(rows, beads, per_bead, months=["2026-05"])
        self.assertEqual(acc["beads_attributed"], 1)
        self.assertEqual(acc["total"], 0)
        self.assertEqual(acc["temporal_rows_excluded_pct"], 100.0)
        self.assertIsNone(acc["by_month"]["2026-05"]["cost_per_bead"])
        self.assertEqual(acc["by_month"]["2026-05"]["reason"],
                         "no_accepted_beads_in_month")

    def test_mes_agrega_coste_metodo_dominante_y_provenance(self):
        # (d) dos beads aceptadas cerradas en el mismo mes: coste del mes =
        # Σ cost_per_bead; cost_per_bead del mes = coste / beads; método
        # dominante por filas con coste (empate → mayor confianza) y
        # provenance derivado; día de cierre en by_day (TZ del reporte:
        # cierre 13:00 UTC +14h → día 2026-05-02).
        tasks = (self.tasks_with_prompt("toca coffe-abc", session_id="s1")
                 + self.tasks_with_prompt("toca coffe-def", session_id="s2"))
        beads = [self.bead("coffe-abc"), self.bead("coffe-def")]
        rows, sessions = am.attribute_task_beads(tasks, beads)
        per_bead, _ = am.compute_bead_costs(rows, sessions, [
            {"session_id": "s1", "cost_effective": 2.0},
            {"session_id": "s2", "cost_effective": 3.5}])
        acc = am.accepted_beads_block(rows, beads, per_bead,
                                      months=["2026-05", "2026-06"],
                                      tz=timezone(timedelta(hours=14)))
        cell = acc["by_month"]["2026-05"]
        self.assertEqual(cell["beads"], 2)
        self.assertAlmostEqual(cell["cost"], 5.5)
        self.assertAlmostEqual(cell["cost_per_bead"], 2.75)
        self.assertEqual(cell["dominant_method"], "explicit")
        self.assertEqual(acc["dominant_method"], "explicit")
        self.assertEqual(acc["provenance"], "derived")
        self.assertEqual(acc["total"], 2)
        self.assertEqual(acc["by_day"], {"2026-05-02": 2})
        # mes con tareas pero sin beads aceptadas: n/a con razón
        self.assertIsNone(acc["by_month"]["2026-06"]["cost_per_bead"])
        self.assertEqual(acc["by_month"]["2026-06"]["reason"],
                         "no_accepted_beads_in_month")

    def test_sin_beads_aceptadas_na_con_razon(self):
        # (e) bead abierta (closed_at null) con atribución explicit: no es
        # aceptada; el mes queda null con razón, nunca 0 (FPA-008).
        tasks = self.tasks_with_prompt("toca coffe-abc")
        beads = [self.bead("coffe-abc", closed=0)]
        rows, sessions = am.attribute_task_beads(tasks, beads)
        per_bead, _ = am.compute_bead_costs(
            rows, sessions, [{"session_id": "s1", "cost_effective": 4.0}])
        acc = am.accepted_beads_block(rows, beads, per_bead, months=["2026-05"])
        self.assertEqual(acc["total"], 0)
        self.assertEqual(acc["beads_attributed"], 1)
        cell = acc["by_month"]["2026-05"]
        self.assertIsNone(cell["cost"])
        self.assertIsNone(cell["cost_per_bead"])
        self.assertEqual(cell["reason"], "no_accepted_beads_in_month")
        self.assertEqual(acc["temporal_rows_excluded_pct"], 0.0)

    def test_doc_expone_bloque_aceptadas_y_valida_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "charly" / "coffee"
            (repo / ".beads").mkdir(parents=True)
            issues = [{"id": "coffe-abc",
                       "started_at": (T0 - timedelta(hours=1)).isoformat(),
                       "closed_at": (T0 + timedelta(hours=1)).isoformat()}]
            (repo / ".beads" / "issues.jsonl").write_text(
                "\n".join(json.dumps(i) for i in issues), encoding="utf-8")
            tasks = self.tasks_with_prompt("implemento coffe-abc")
            spend = [{"session_id": "s1", "cost_effective": 4.0}]
            doc = am.build_task_beads_doc(
                tasks, [repo], prefixes=[tmp], session_spend=spend,
                run=lambda args, cwd: "", tz=timezone(timedelta(hours=14)))
        acc = doc["accepted_beads"]
        self.assertEqual(acc["total"], 1)
        self.assertEqual(acc["provenance"], "derived")
        # cierre 13:00 UTC +14h → by_day en la TZ del reporte
        self.assertEqual(acc["by_day"], {"2026-05-02": 1})
        cell = acc["by_month"]["2026-05"]
        self.assertEqual(cell["beads"], 1)
        self.assertAlmostEqual(cell["cost_per_bead"], 4.0)
        self.assertEqual(cell["dominant_method"], "explicit")
        self.assertEqual(acc["temporal_rows_excluded_pct"], 0.0)
        self.assertEqual(am._task_beads_schema_errors(doc), [])

    def test_report_expone_metrica_11_con_metodo_y_exclusion(self):
        # visibilidad en el reporte: ops.cost_per_bead reproduce las cifras
        # del dataset con provenance derived, método dominante y % de filas
        # temporales excluidas del coste.
        import agent_metrics_ops as ops
        tb = {"accepted_beads": {
            "total": 1, "beads_attributed": 2,
            "by_day": {"2026-05-01": 1},
            "by_month": {"2026-05": {"beads": 1, "cost": 4.0,
                                     "cost_per_bead": 4.0,
                                     "dominant_method": "explicit"}},
            "dominant_method": "explicit",
            "temporal_rows_excluded_pct": 33.3,
            "provenance": "derived",
        }}
        block = ops.bead_cost_block(tb)
        self.assertEqual(block["beads_accepted_total"], 1)
        self.assertEqual(block["beads_accepted_by_day"], {"2026-05-01": 1})
        self.assertEqual(block["months"][0]["cost_per_bead"], 4.0)
        self.assertEqual(block["months"][0]["dominant_method"], "explicit")
        self.assertEqual(block["temporal_rows_excluded_pct"], 33.3)
        self.assertEqual(block["provenance"], {"cost_per_bead": "derived"})
        self.assertEqual(block["coverage"][0]["coverage_pct"], 100.0)
        self.assertNotIn("reason", block)

    def test_report_sin_beads_aceptadas_na_con_razon(self):
        import agent_metrics_ops as ops
        block = ops.bead_cost_block({})
        self.assertEqual(block["beads_accepted_total"], 0)
        self.assertEqual(block["months"], [])
        self.assertIsNone(block["temporal_rows_excluded_pct"])
        self.assertEqual(block["reason"], "no_accepted_beads")
        self.assertEqual(block["coverage"][0]["reason"], "no_accepted_beads")
        # ninguna cifra fake 0 de coste en el bloque
        self.assertNotIn("cost_per_bead", block)


if __name__ == "__main__":
    unittest.main()
