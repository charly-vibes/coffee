#!/usr/bin/env python3
"""
tests/test_usage_filtered.py — coffe-c15.6: filtered_out en unidades
consistentes.

Lo excluido por el filtro charly (FPA-141) se reporta en las MISMAS
unidades que el resto del reporte:
  - interactions: lo que el parser habría emitido (turnos assistant /
    llamadas facturadas), NO archivos ni sesiones;
  - files: archivos (o sesiones) excluidos, contador separado;
  - cost_effective: suma del costo por fila cuando el extractor lo
    produce; None + cost_reason (FPA-008) cuando no es calculable;
  - share: excluidos / (in-scope + excluidos), ambos en interacciones.

Fixtures tmpdir, std-lib only (como el resto de tests/).
"""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TRACKER_PATH = REPO / "scripts" / "usage-tracker.py"


def load_tracker():
    spec = importlib.util.spec_from_file_location("usage_tracker_filtered",
                                                  TRACKER_PATH)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


ut = load_tracker()

TS = "2026-05-10T14:23:00Z"


# ============================ fixtures ============================

def pi_entry(ts=TS, usage=None, cost=0.5):
    """Turno assistant de Pi con cost *reported* determinista."""
    u = {"input_tokens": 1000, "output_tokens": 500}
    if usage is not None:
        u = usage
    if cost is not None:
        u["cost"] = {"total": cost}
    return {"type": "message", "timestamp": ts,
            "provider": "google-gemini-cli",
            "message": {"role": "assistant", "model": "gemini-3-pro",
                        "usage": u}}


def write_pi_files(tmp, proj, n_files, n_msgs, cost=0.5):
    """N archivos × M mensajes assistant en un proyecto de Pi."""
    d = tmp / proj
    d.mkdir(parents=True, exist_ok=True)
    for i in range(n_files):
        lines = [pi_entry(ts=f"2026-05-10T14:2{i}:00Z", cost=cost)
                 for _ in range(n_msgs)]
        (d / f"s{i}.jsonl").write_text(
            "\n".join(json.dumps(l) for l in lines) + "\n")


def claude_line(ts=TS):
    """Evento assistant de claude-cli (fila por estimate, como in-scope)."""
    return {"type": "assistant", "timestamp": ts,
            "message": {"model": "claude-sonnet-4-6",
                        "usage": {"input_tokens": 1000, "output_tokens": 500,
                                  "cache_read_input_tokens": 0,
                                  "cache_creation_input_tokens": 0}}}


# ============================ pi ============================

class TestPiExcludedUnits(unittest.TestCase):
    """coffe-c15.6: extract_pi cuenta interacciones reales (parse del
    mismo _PiFileParser), separadas de archivos; costo por fila real."""

    def test_files_vs_interactions(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_pi_files(tmp, "otro-repo", n_files=3, n_msgs=2)
            write_pi_files(tmp, "charly-coffee", n_files=1, n_msgs=1)
            rows, excluded = ut.extract_pi(sessions_dir=tmp)
        self.assertEqual(1, len(rows))          # el in-scope no se toca
        self.assertEqual(1, len(excluded))
        e = excluded[0]
        self.assertEqual("pi", e["tool"])
        self.assertEqual(3, e["files"])          # archivos, contador aparte
        self.assertEqual(6, e["interactions"])   # 3 archivos × 2 turnos
        self.assertAlmostEqual(3.0, e["cost_effective"])  # 6 × 0.5 reported

    def test_by_tool_suma_entre_proyectos(self):
        # una fila por proyecto excluido: by_tool debe SUMARLAS (antes el
        # dict comprehension pisaba repetidos — coffe-c15.6)
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_pi_files(tmp, "otro-repo", n_files=3, n_msgs=2)
            write_pi_files(tmp, "trabajo-ajeno", n_files=2, n_msgs=2)
            rows, excluded = ut.extract_pi(sessions_dir=tmp)
        self.assertEqual(2, len(excluded))
        fo = ut.aggregate(rows, [], excluded=excluded)["filtered_out"]
        self.assertEqual(5, fo["files"])
        self.assertEqual(10, fo["interactions"])
        self.assertEqual({"pi": 10}, fo["by_tool"])
        self.assertAlmostEqual(5.0, fo["cost_effective"])

    def test_archivo_roto_no_infla_interacciones(self):
        # línea corrupta → el archivo se cuenta en files, el turno no entra
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_pi_files(tmp, "otro-repo", n_files=1, n_msgs=1)
            d = tmp / "otro-repo"
            (d / "roto.jsonl").write_text("{no-json\n")
            rows, excluded = ut.extract_pi(sessions_dir=tmp)
        e = excluded[0]
        self.assertEqual(2, e["files"])
        self.assertEqual(1, e["interactions"])


# ============================ claude ============================

class TestClaudeExcludedUnits(unittest.TestCase):
    """coffe-c15.6: extract_claude normaliza su fila excluded a la misma
    forma (files + interacciones reales del parse + costo estimado)."""

    def test_files_vs_interactions(self):
        old = ut.CLAUDE_DIR
        try:
            with tempfile.TemporaryDirectory() as td:
                tmp = Path(td)
                # extract_claude camina CLAUDE_DIR/projects/<proj>/
                for proj, n_files in (("-tmp-test", 2), ("charly-coffee", 1)):
                    d = tmp / "projects" / proj
                    d.mkdir(parents=True)
                    for i in range(n_files):
                        (d / f"s{i}.jsonl").write_text(
                            json.dumps(claude_line()) + "\n")
                ut.CLAUDE_DIR = tmp
                rows, excluded = ut.extract_claude()
        finally:
            ut.CLAUDE_DIR = old
        self.assertEqual(1, len(rows))
        self.assertEqual(1, len(excluded))
        e = excluded[0]
        self.assertEqual("claude-cli", e["tool"])
        self.assertEqual(2, e["files"])
        self.assertEqual(2, e["interactions"])
        self.assertIsInstance(e["cost_effective"], float)
        self.assertGreaterEqual(e["cost_effective"], 0.0)


# ============================ omp ============================

OMP_TS = "2026-11-11T15:28:57.060Z"


def omp_out_of_scope_lines():
    """Sesión omp fuera de scope: 1 assistant + 1 model_usage = 2 llamadas
    facturadas (interacciones), 1 archivo."""
    def cost_block(c):
        return dict(input=c * 0.9, output=c * 0.1, cacheRead=0,
                    cacheWrite=0, total=c)
    return [
        {"type": "session", "version": 3, "id": "01a1cb39",
         "timestamp": "2026-11-11T15-27-59.682Z",
         "cwd": "/var/home/sasha/para/areas/dev/gh/at/catherine"},
        {"type": "message", "id": "a1", "timestamp": OMP_TS,
         "message": {"role": "assistant", "model": "z-ai/glm-5.3-flash",
                     "stopReason": "stop",
                     "usage": {"input": 100, "output": 10, "cacheRead": 0,
                               "cacheWrite": 0, "totalTokens": 110,
                               "cost": cost_block(0.002)}}},
        {"type": "model_usage", "timestamp": OMP_TS, "purpose": "title",
         "role": None, "api": "openrouter", "provider": "openrouter",
         "model": "z-ai/glm-5.3-flash",
         "usage": {"input": 100, "output": 10, "cacheRead": 0,
                   "cacheWrite": 0, "totalTokens": 110,
                   "cost": cost_block(0.0001)},
         "stopReason": "stop"},
    ]


class TestOmpExcludedUnits(unittest.TestCase):
    """coffe-c15.6: la fila omp expone files (1 por archivo) junto a las
    interacciones reales que ya contaba; costo None con razón (FPA-008)."""

    def setUp(self):
        self._old_filter = ut.CHARLY_FILTER
        ut.CHARLY_FILTER = True
        self._old_since, self._old_until = ut.SINCE, ut.UNTIL
        ut.SINCE = ut.UNTIL = None

    def tearDown(self):
        ut.CHARLY_FILTER = self._old_filter
        ut.SINCE, ut.UNTIL = self._old_since, self._old_until

    def test_files_expuesto_y_costo_null_con_razon(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            d = tmp / "-para-areas-dev-gh-at-catherine"
            d.mkdir()
            (d / "2026-11-11T15-27-59-682Z_01a1cb39.jsonl").write_text(
                "\n".join(json.dumps(l) for l in omp_out_of_scope_lines())
                + "\n")
            rows, excluded = ut.extract_omp(sessions_dir=tmp)
        self.assertEqual([], rows)
        self.assertEqual(1, len(excluded))
        e = excluded[0]
        self.assertEqual("omp", e["tool"])
        self.assertEqual(1, e["files"])
        self.assertEqual(2, e["interactions"])
        self.assertIsNone(e["cost_effective"])
        fo = ut.aggregate([], [], excluded=excluded)["filtered_out"]
        self.assertEqual(2, fo["interactions"])
        self.assertIsNone(fo["cost_effective"])
        self.assertTrue(fo.get("cost_reason"))


# ============================ agregación ============================

class TestAggFilteredOut(unittest.TestCase):
    """coffe-c15.6: _agg_filtered_out — forma, compat y caso vacío."""

    def full_row(self, cost=0.01, tool="claude-cli"):
        # fila completa estilo fixtures (sin files ni interactions: cuenta 1)
        return {"project": "otro-repo", "tool": tool, "cost_effective": cost,
                "timestamp": None}

    def test_vacio_mantiene_forma_golden(self):
        # sin excluidos la forma NO cambia (golden test comparación exacta)
        self.assertEqual({"interactions": 0, "cost_effective": 0.0,
                          "by_tool": {}, "share": 0.0},
                         ut._agg_filtered_out([], {}))

    def test_filas_completas_sin_files_no_agrega_clave(self):
        fo = ut._agg_filtered_out([self.full_row(), self.full_row()], {})
        self.assertEqual(2, fo["interactions"])
        self.assertAlmostEqual(0.02, fo["cost_effective"])
        self.assertNotIn("files", fo)
        self.assertNotIn("cost_reason", fo)

    def test_share_denominador_consistente(self):
        # in-scope (hourly) + excluidos, ambos en interacciones
        class B:
            def __init__(self, n):
                self.interactions = n
        fo = ut._agg_filtered_out([{"project": "p", "tool": "pi",
                                    "files": 2, "interactions": 8,
                                    "cost_effective": 1.0,
                                    "timestamp": None}],
                                  {"h1": B(2)})
        self.assertEqual(8, fo["interactions"])
        self.assertEqual(2, fo["files"])
        self.assertAlmostEqual(round(8 / 10, 4), fo["share"])

    def test_costo_parcial_con_razon(self):
        # pi con costo real + omp sin costo → suma parcial + razón (FPA-008)
        excl = [{"project": "p1", "tool": "pi", "files": 1,
                 "interactions": 4, "cost_effective": 2.0, "timestamp": None},
                {"project": "p2", "tool": "omp", "files": 1,
                 "interactions": 2, "cost_effective": None, "timestamp": None}]
        fo = ut._agg_filtered_out(excl, {})
        self.assertAlmostEqual(2.0, fo["cost_effective"])
        self.assertIn("omp", fo["cost_reason"])


if __name__ == "__main__":
    unittest.main()
