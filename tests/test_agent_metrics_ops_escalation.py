"""Tests del slice ops.escalation (scripts/agent_metrics_ops_escalation.py)
— coffe-9j3: escalation rate del routing cheap-first computado desde el
array paralelo tasks.route_decision del dataset, con coverage/provenance y
render de la sección (n/a-con-razón mientras el runner omp no escriba la
señal — FPA-008).

Alcance: fixtures sintéticos y el dataset real SOLO para la corrida del
slice (el nightly es quien regenera data). La escritura de route_decision
es del runner, externo al repo — fuera de alcance.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import agent_metrics_ops_escalation as esc  # noqa: E402


class TestTasksFromArrays(unittest.TestCase):
    def test_mapea_indice_a_tarea(self):
        tasks = esc.tasks_from_arrays(["escalated", None, "mixed"])
        self.assertEqual(tasks[0]["route_decision"], "escalated")
        self.assertIsNone(tasks[1]["route_decision"])
        self.assertEqual(tasks[2]["route_decision"], "mixed")

    def test_arreglo_ausente_da_lista_vacia(self):
        self.assertEqual(esc.tasks_from_arrays(None), [])


class TestComputeBlock(unittest.TestCase):
    def test_arrays_todo_null_na_con_razon(self):
        block = esc.compute_block([None, None, None])
        self.assertEqual(block["decided"], 0)
        self.assertIsNone(block["escalation_rate"])
        self.assertIsNone(block["router_not_worth_it"])
        self.assertIn("route_decision", block["reason"])
        # coverage: el runner no escribe la señal → 0% con razón
        cov = block["coverage"][0]
        self.assertEqual(cov["source"], esc.COVERAGE_SOURCE)
        self.assertEqual(cov["coverage_pct"], 0.0)
        self.assertEqual(cov["reason"], esc.NO_SIGNAL_REASON)
        self.assertEqual(block["provenance"], {"escalation": "derived"})

    def test_arrays_con_decisiones_rate_y_kill_rule(self):
        # 2 escaladas / 4 decididas = 50% > 40% → router_not_worth_it
        block = esc.compute_block(
            ["escalated", "escalated", "cheap_first", "cheap_first", None])
        self.assertEqual(block["decided"], 4)
        self.assertEqual(block["escalated"], 2)
        self.assertAlmostEqual(block["escalation_rate"], 0.5)
        self.assertTrue(block["router_not_worth_it"])
        cov = block["coverage"][0]
        self.assertEqual(cov["coverage_pct"], 100.0)
        self.assertIsNone(cov["reason"])

    def test_mixto_con_mixed_no_denomina(self):
        block = esc.compute_block(["escalated", "mixed", "cheap_first"])
        self.assertEqual(block["mixed"], 1)
        self.assertEqual(block["decided"], 2)
        self.assertAlmostEqual(block["escalation_rate"], 0.5)
        # 1 escalada / 2 decididas = 50% > 40% → kill rule disparado
        self.assertTrue(block["router_not_worth_it"])

    def test_arreglo_ausente_es_na(self):
        block = esc.compute_block(None)
        self.assertEqual(block["decided"], 0)
        self.assertIsNone(block["escalation_rate"])
        self.assertEqual(block["coverage"][0]["coverage_pct"], 0.0)

    def test_compute_lee_del_doc(self):
        doc = {"tasks": {"route_decision": [None, "escalated"]}}
        block = esc.compute({"doc": doc})
        self.assertEqual(block["decided"], 1)
        self.assertAlmostEqual(block["escalation_rate"], 1.0)


class TestRenderSection(unittest.TestCase):
    def test_h2_cita_el_ticket(self):
        html = esc.render_section({"escalation": esc.compute_block([])})
        self.assertIn("<h2>", html)
        self.assertIn("coffe-9j3", html)

    def test_na_con_razon_cuando_sin_senial(self):
        html = esc.render_section({"escalation": esc.compute_block([None])})
        self.assertIn("n/a-con-razón", html)
        self.assertIn("route_decision", html)
        self.assertNotIn("Escalation rate:", html)

    def test_muestra_el_rate_cuando_hay_decisiones(self):
        block = esc.compute_block(["escalated", "escalated",
                                   "cheap_first", "cheap_first"])
        html = esc.render_section({"escalation": block})
        self.assertIn("Escalation rate: 50,0%", html)
        self.assertIn("kill rule >40%", html)
        self.assertIn("colapsar a strong model directo", html)

    def test_kill_rule_no_disparado_bajo_umbral(self):
        block = esc.compute_block(["escalated", "cheap_first",
                                   "cheap_first", "cheap_first"])
        html = esc.render_section({"escalation": block})
        self.assertIn("no disparado", html)

    def test_bloque_ausente_se_renderiza_como_na(self):
        html = esc.render_section({})
        self.assertIn("bloque ops.escalation ausente", html)


if __name__ == "__main__":
    unittest.main()
