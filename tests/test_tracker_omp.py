#!/usr/bin/env python3
"""
Tests del extractor omp (~/.omp/agent/sessions).

Formato verificado 2026-11-11 (runtime 18.18.8):
  - record "session" con cwd REAL (no mungeado)
  - turno principal = "message" role=assistant con message.usage
    (input/output/cacheRead/cacheWrite + cost.total *reported*)
  - llamadas auxiliares del harness = record "model_usage" (purpose
    title/find/…) — facturan tokens, no son turnos de conversación
  - prompts = "message" role=user (attribution user)
  - tools = "custom" customType=tool_execution_start (data.toolName)
"""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TRACKER_PATH = REPO / "scripts" / "usage-tracker.py"


def load_tracker():
    spec = importlib.util.spec_from_file_location("usage_tracker_omp", TRACKER_PATH)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


ut = load_tracker()


# ============================ fixtures ============================

# ts/sid del fixture estándar (una sesión omp del 2026-11-11)
TS_SESSION = "2026-11-11T15-27-59.682Z"
SID = "01a1cb39"


def _cost_block(cost):
    """Desglose de coste *reported* que usa omp en usage.cost."""
    return dict(input=cost * 0.9, output=cost * 0.1,
                cacheRead=0, cacheWrite=0, total=cost)


def assistant_msg_line(ts, inp_out, cost=0.002, error=False, provider=None):
    """Turno assistant con usage facturado; (inp, out) en tupla. provider:
    campo crudo de ruta del record (coffe-v7wn.1); None = legacy sin él."""
    inp, out = inp_out
    msg = {"role": "assistant", "model": "z-ai/glm-5.3-flash",
           "stopReason": "stop",
           "usage": {"input": inp, "output": out, "cacheRead": 0,
                     "cacheWrite": 0, "totalTokens": inp + out,
                     "cost": _cost_block(cost)}}
    if error:
        msg["errorId"] = "e1"
        msg["errorMessage"] = "boom"
    if provider is not None:
        msg["provider"] = provider  # coffe-v7wn.1: ruta cruda en .message
    return {"type": "message", "id": "a1", "timestamp": ts, "message": msg}


def model_usage_line(ts, purpose="title"):
    """Llamada auxiliar del harness (factura tokens, no es turno)."""
    return {"type": "model_usage", "timestamp": ts, "purpose": purpose,
            "role": None, "api": "openrouter", "provider": "openrouter",
            "model": "z-ai/glm-5.3-flash",
            "usage": {"input": 100, "output": 10, "cacheRead": 0,
                      "cacheWrite": 0, "totalTokens": 110,
                      "cost": _cost_block(0.0001)},
            "stopReason": "stop"}


def write_session(tmp, lines, proj="-para-areas-dev-gh-charly-coffee",
                  name="2026-11-11T15-27-59-682Z_01a1cb39.jsonl"):
    d = tmp / proj
    d.mkdir(parents=True, exist_ok=True)
    p = d / name
    p.write_text("\n".join(json.dumps(l) for l in lines) + "\n")
    return p


CWD_COFFEE = "/var/home/sasha/para/areas/dev/gh/charly/coffee"
CWD_FUERA = "/var/home/sasha/para/areas/dev/gh/at/catherine"


def subagent_session_line(
        parent_name="2026-11-11T15-27-59-682Z_01a1cb39.jsonl",
        cwd=CWD_COFFEE):
    """Record session de un subagente anidado (formato real 2026-11-11)."""
    return {"type": "session", "version": 3, "id": SID + "-sub",
            "timestamp": TS_SESSION, "cwd": cwd,
            "parentSession": f"/omp/sessions/{parent_name}"}


def write_subagent(tmp, lines, proj="-para-areas-dev-gh-charly-coffee",
                   sess_dir="2026-11-11T15-27-59-682Z_01a1cb39",
                   name="Planner.jsonl"):
    """Subagente anidado: <proj>/<sess-dir>/<name>.jsonl (coffe-c15.1)."""
    d = tmp / proj / sess_dir
    d.mkdir(parents=True, exist_ok=True)
    p = d / name
    p.write_text("\n".join(json.dumps(l) for l in lines) + "\n")
    return p

BASE_LINES = [
    {"type": "session", "version": 3, "id": SID, "timestamp": TS_SESSION,
     "cwd": CWD_COFFEE},
    {"type": "message", "id": "u1", "timestamp": "2026-11-11T15:28:46.905Z",
     "message": {"role": "user",
                 "content": [{"type": "text", "text": "hola"}],
                 "attribution": "user"}},
    assistant_msg_line("2026-11-11T15:28:57.060Z", (12000, 300), cost=0.002),
    {"type": "custom", "customType": "tool_execution_start",
     "timestamp": "2026-11-11T15:28:58.000Z",
     "data": {"toolName": "bash", "toolCallId": "t1"}},
    {"type": "custom", "customType": "tool_execution_start",
     "timestamp": "2026-11-11T15:28:59.000Z",
     "data": {"toolName": "read", "toolCallId": "t1"}},
    model_usage_line("2026-11-11T15:29:01.000Z"),
    assistant_msg_line("2026-11-11T15:29:10.000Z", (9000, 100), cost=0.001),
]


class OmpTestBase(unittest.TestCase):
    def setUp(self):
        self._old_filter = ut.CHARLY_FILTER
        ut.CHARLY_FILTER = True
        self._old_since, self._old_until = ut.SINCE, ut.UNTIL
        ut.SINCE = ut.UNTIL = None

    def tearDown(self):
        ut.CHARLY_FILTER = self._old_filter
        ut.SINCE, ut.UNTIL = self._old_since, self._old_until


# ============================ extract_omp ============================

class TestExtractOmp(OmpTestBase):
    """Una fila por llamada facturada; costo *reported*; proyecto por cwd."""

    def test_rows_per_billed_call(self):
        with tempfile.TemporaryDirectory() as td:
            write_session(Path(td), BASE_LINES)
            rows, excluded = ut.extract_omp(sessions_dir=Path(td))
            self.assertEqual(len(excluded), 0)
            # 2 assistant + 1 model_usage = 3 filas
            self.assertEqual(len(rows), 3)
            kinds = [r["kind"] for r in rows]
            self.assertEqual(kinds.count("assistant_turn"), 2)
            self.assertEqual(kinds.count("aux_model_call"), 1)

    def test_row_fields(self):
        with tempfile.TemporaryDirectory() as td:
            write_session(Path(td), BASE_LINES)
            rows, _ = ut.extract_omp(sessions_dir=Path(td))
            main = [r for r in rows if r["kind"] == "assistant_turn"][0]
            self.assertEqual(main["source"], "omp")
            self.assertEqual(main["tool"], "omp")
            self.assertEqual(main["project"], "charly-coffee")
            self.assertEqual(main["model_raw"], "z-ai/glm-5.3-flash")
            self.assertEqual(main["input_tokens"], 12000)
            self.assertEqual(main["output_tokens"], 300)
            self.assertEqual(main["cost_effective"], 0.002)  # reported, no estimated
            # hour_key usa la TZ local de la máquina (documentado en el
            # tracker): solo la fecha es estable entre máquinas
            self.assertTrue(main["hour"].startswith("2026-11-11 "))
            self.assertTrue(main["session_file"].endswith(".jsonl"))

    def test_raw_provider_zai_sets_route_and_plan(self):
        # coffe-v7wn.1: provider crudo 'zai' con model id pelado va por la
        # lane GLM Coding Pro — NO por zen (provider-crudo ≠ gateway)
        with tempfile.TemporaryDirectory() as td:
            write_session(Path(td), [
                {"type": "session", "version": 3, "id": SID,
                 "timestamp": TS_SESSION, "cwd": CWD_COFFEE},
                assistant_msg_line("2026-11-20T15:28:57.060Z", (12000, 300),
                                   provider="zai")])
            rows, _ = ut.extract_omp(sessions_dir=Path(td))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["route"], "zai")
            self.assertEqual(rows[0]["provider"], "z.ai")
            self.assertEqual(rows[0]["plan"], "glm-plan")

    def test_model_usage_provider_carries_route(self):
        # record model_usage: provider a nivel TOP-LEVEL del record → misma
        # regla en la fila aux (agregador openrouter ⇒ PAYG, sin plan)
        with tempfile.TemporaryDirectory() as td:
            write_session(Path(td), [
                {"type": "session", "version": 3, "id": SID,
                 "timestamp": TS_SESSION, "cwd": CWD_COFFEE},
                model_usage_line("2026-11-12T15:29:01.000Z")])
            rows, _ = ut.extract_omp(sessions_dir=Path(td))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["kind"], "aux_model_call")
            self.assertEqual(rows[0]["route"], "openrouter")
            self.assertEqual(rows[0]["provider"], "openrouter")
            self.assertIsNone(rows[0]["plan"])

    def test_legacy_rows_without_provider_infer_and_no_route(self):
        # BASE_LINES (records sin provider): provider por prefijo del model
        # id, route ausente/None — comportamiento previo intacto
        with tempfile.TemporaryDirectory() as td:
            write_session(Path(td), BASE_LINES)
            rows, _ = ut.extract_omp(sessions_dir=Path(td))
            mains = [r for r in rows if r["kind"] == "assistant_turn"]
            self.assertTrue(mains)
            for r in mains:
                self.assertIsNone(r.get("route"))
                self.assertEqual(r["provider"], "z.ai")  # prefijo z-ai/

    def test_user_prompts_do_not_generate_rows_but_count_kinds(self):
        with tempfile.TemporaryDirectory() as td:
            write_session(Path(td), BASE_LINES)
            kinds = {}
            rows, _ = ut.extract_omp(sessions_dir=Path(td), kinds=kinds)
            self.assertEqual(kinds["2026-11"]["user_prompt"], 1)
            self.assertNotIn("user_prompt", [r["kind"] for r in rows])

    def test_reported_cost_wins_over_estimate(self):
        # costo exacto del log, no una estimación por tokens
        with tempfile.TemporaryDirectory() as td:
            write_session(Path(td), BASE_LINES)
            rows, _ = ut.extract_omp(sessions_dir=Path(td))
            self.assertEqual(sum(r["cost_effective"] for r in rows), 0.0031)

    def test_cost_fallback_estimates_without_cost(self):
        # costo AUSENTE (sin bloque cost) → estimación coffe-8t8
        line = assistant_msg_line("2026-11-11T15:28:57.060Z", (1000, 50), cost=0)
        line["message"]["usage"].pop("cost")
        with tempfile.TemporaryDirectory() as td:
            write_session(Path(td), [
                {"type": "session", "version": 3, "id": SID,
                 "timestamp": TS_SESSION, "cwd": CWD_COFFEE}, line])
            rows, _ = ut.extract_omp(sessions_dir=Path(td))
            self.assertEqual(len(rows), 1)
            self.assertGreater(rows[0]["cost_effective"], 0)

    def test_nested_subagent_calls_enter_exactly_once(self):
        # coffe-c15.1: el nivel anidado entra; una llamada espejo
        # (mismo timestamp+model que el padre) se integra una sola vez.
        with tempfile.TemporaryDirectory() as td:
            write_session(Path(td), BASE_LINES)
            espejo = model_usage_line("2026-11-11T15:29:01.000Z",
                                      purpose="task-completion-probe")
            write_subagent(Path(td), [
                subagent_session_line(),
                assistant_msg_line("2026-11-11T15:30:00.000Z", (5000, 200),
                                   cost=0.001),
                espejo,
            ])
            rows, excluded = ut.extract_omp(sessions_dir=Path(td))
            self.assertEqual(len(excluded), 0)
            # 2 assistant + 1 model_usage (padre) + 1 assistant (hijo);
            # el model_usage espejo del hijo se deduplica contra el padre.
            self.assertEqual(len(rows), 4)
            self.assertEqual(
                len([r for r in rows if r["kind"] == "aux_model_call"]), 1)
            self.assertTrue(
                any(r["session_file"] == "Planner.jsonl" for r in rows))

    def test_subagentes_profundidad_3_entran_exactamente_una_vez(self):
        # coffe-0158: <sess>/<Subdir>/<file>.jsonl también es subagente;
        # rglob en vez de dos globs de un nivel.
        with tempfile.TemporaryDirectory() as td:
            write_session(Path(td), BASE_LINES)
            write_subagent(Path(td), [
                subagent_session_line(),
                assistant_msg_line("2026-11-11T15:30:00.000Z", (5000, 200)),
            ], name="Planner.jsonl")
            # profundidad 3: <sess>/<Subdir>/<file>.jsonl
            d3 = (Path(td) / "-para-areas-dev-gh-charly-coffee"
                  / "2026-11-11T15-27-59-682Z_01a1cb39" / "Core")
            d3.mkdir(parents=True, exist_ok=True)
            (d3 / "Deep.jsonl").write_text("\n".join(
                json.dumps(l) for l in [
                    subagent_session_line(),
                    assistant_msg_line("2026-11-11T15:31:00.000Z", (3000, 100)),
                ]) + "\n")
            rows, excluded = ut.extract_omp(sessions_dir=Path(td))
            self.assertEqual(len(excluded), 0)
            # 2 assistant + 1 model_usage (padre) + 1 (Planner) + 1 (Deep)
            self.assertEqual(len(rows), 5)
            self.assertTrue(
                any(r["session_file"] == "Deep.jsonl" for r in rows))
            sessions = ut.extract_omp_sessions(sessions_dir=Path(td))
            self.assertEqual(3, len(sessions))
            deep = next(s for s in sessions
                        if s["session_file"] == "Deep.jsonl")
            self.assertTrue(deep["has_agent"])

    def test_nested_subagent_sessions_counted_and_flagged(self):
        with tempfile.TemporaryDirectory() as td:
            write_session(Path(td), BASE_LINES)
            write_subagent(Path(td), [
                subagent_session_line(),
                assistant_msg_line("2026-11-11T15:30:00.000Z", (5000, 200)),
            ])
            sessions = ut.extract_omp_sessions(sessions_dir=Path(td))
            self.assertEqual(len(sessions), 2)
            by_src = {s["session_file"]: s for s in sessions}
            sub = by_src["Planner.jsonl"]
            self.assertTrue(sub["has_agent"])          # es un subagente
            self.assertEqual(sub["n_turns"], 1)
            parent = by_src["2026-11-11T15-27-59-682Z_01a1cb39.jsonl"]
            self.assertTrue(parent["has_agent"])       # su padre lo sabe
            self.assertIn("subagente", ut.OMP_AGENT_SEMANTICS)


    def test_cero_reportado_no_se_estima(self):
        # coffe-c15.2: cost.total presente (aun 0) es *reported* — la
        # ruta OpenRouter factura ~0; estimarlo inventa gasto.
        line = assistant_msg_line("2026-11-11T15:28:57.060Z", (1000, 50),
                                  cost=0)
        with tempfile.TemporaryDirectory() as td:
            write_session(Path(td), [
                {"type": "session", "version": 3, "id": SID,
                 "timestamp": TS_SESSION, "cwd": CWD_COFFEE}, line])
            rows, _ = ut.extract_omp(sessions_dir=Path(td))
            self.assertEqual(0.0, rows[0]["cost_effective"])

    def test_window_filter(self):
        from datetime import date
        ut.SINCE = date(2026, 11, 12)
        ut.UNTIL = None
        with tempfile.TemporaryDirectory() as td:
            write_session(Path(td), BASE_LINES)
            rows, _ = ut.extract_omp(sessions_dir=Path(td))
            self.assertEqual(rows, [])


# ============================ sessions ============================

class TestExtractOmpSessions(OmpTestBase):
    """1 archivo = 1 sesión; n_turns solo assistant; señal real de errores."""

    def test_one_file_one_session(self):
        with tempfile.TemporaryDirectory() as td:
            write_session(Path(td), BASE_LINES)
            sessions = ut.extract_omp_sessions(sessions_dir=Path(td))
            self.assertEqual(len(sessions), 1)
            s = sessions[0]
            self.assertEqual(s["tool"], "omp")
            self.assertEqual(s["source"], "omp_session_files")
            self.assertEqual(s["project"], "charly-coffee")
            self.assertEqual(s["first_ts"], "2026-11-11")
            self.assertEqual(s["duration_msgs"], 1)   # 1 prompt de usuario
            self.assertEqual(s["n_turns"], 2)         # solo assistant, no aux
            self.assertEqual(s["n_tools"], 2)         # bash + read
            self.assertFalse(s["has_agent"])

    def test_error_signal(self):
        lines = BASE_LINES + [
            assistant_msg_line("2026-11-11T15:29:20.000Z", (100, 10),
                               error=True),
        ]
        with tempfile.TemporaryDirectory() as td:
            write_session(Path(td), lines)
            sessions = ut.extract_omp_sessions(sessions_dir=Path(td))
            self.assertEqual(sessions[0]["n_errors"], 1)
            rows, _ = ut.extract_omp(sessions_dir=Path(td))
            self.assertEqual(len(rows), 4)  # la errónea también facturó

    def test_out_of_scope_not_listed(self):
        with tempfile.TemporaryDirectory() as td:
            fuera = {"type": "session", "version": 3, "id": SID,
                     "timestamp": TS_SESSION, "cwd": CWD_FUERA}
            write_session(Path(td), [fuera, *BASE_LINES[1:]],
                          proj="-para-areas-dev-gh-at-catherine")
            sessions = ut.extract_omp_sessions(sessions_dir=Path(td))
            self.assertEqual(sessions, [])


# ============================ filtro / scope ============================

class TestExtractOmpExcluded(OmpTestBase):
    """FPA-141: lo fuera de scope se registra en excluded, no se descarta
    en silencio."""

    def test_excluded_rows_registered(self):
        with tempfile.TemporaryDirectory() as td:
            fuera = {"type": "session", "version": 3, "id": SID,
                     "timestamp": TS_SESSION, "cwd": CWD_FUERA}
            write_session(Path(td), [fuera, *BASE_LINES[1:]],
                          proj="-para-areas-dev-gh-at-catherine")
            rows, excluded = ut.extract_omp(sessions_dir=Path(td))
            self.assertEqual(rows, [])
            self.assertEqual(len(excluded), 1)
            self.assertEqual(excluded[0]["tool"], "omp")
            self.assertEqual(excluded[0]["project"], "at-catherine")
            self.assertEqual(excluded[0]["interactions"], 3)

    def test_filter_all_includes_everything(self):
        ut.CHARLY_FILTER = False
        with tempfile.TemporaryDirectory() as td:
            fuera = {"type": "session", "version": 3, "id": SID,
                     "timestamp": TS_SESSION, "cwd": CWD_FUERA}
            write_session(Path(td), [fuera, *BASE_LINES[1:]],
                          proj="-para-areas-dev-gh-at-catherine")
            rows, excluded = ut.extract_omp(sessions_dir=Path(td))
            self.assertEqual(len(rows), 3)
            self.assertEqual(excluded, [])

    def test_missing_dir_returns_empty(self):
        self.assertEqual(ut.extract_omp(sessions_dir=Path("/no-existe")),
                         ([], []))
        self.assertEqual(ut.extract_omp_sessions(sessions_dir=Path("/no-existe")),
                         [])


class TestOmpRouteDecisionParse(unittest.TestCase):
    """coffe-9j3: parseo DEFENSIVO de la decisión de routing cheap-first
    en el record "session" de omp. El runner todavía NO escribe la señal
    (patrón coffe-q0l/lane: plumbing hoy, señal futura) → None; si algún
    día aparece, se mapea sin crash. Valores interpretados: cheap_first /
    escalated / direct_strong; un string crudo no matcheado se PRESERVA
    (no se inventa ni se descarta); sin señal → None."""

    def test_sin_senal_route_none(self):
        # formato real de hoy: ni route_decision/routing/escalated
        self.assertIsNone(ut._omp_route_decision({}))
        self.assertIsNone(ut._omp_route_decision({"cwd": "/x"}))

    def test_route_decision_interpretable(self):
        for v in ("cheap_first", "escalated", "direct_strong"):
            self.assertEqual(v, ut._omp_route_decision({"route_decision": v}))
        # case-insensitive + tolera espacios
        self.assertEqual("escalated",
                         ut._omp_route_decision({"route_decision": " Escalated "}))
        self.assertEqual("cheap_first",
                         ut._omp_route_decision({"routing": "CHEAP_FIRST"}))

    def test_route_decision_crudo_no_matcheado_se_preserva(self):
        # señal futura con vocabulario distinto: el string crudo gana
        self.assertEqual("planner_loop",
                         ut._omp_route_decision({"route_decision": "planner_loop"}))

    def test_escalated_bool(self):
        self.assertEqual("escalated", ut._omp_route_decision({"escalated": True}))
        # False no permite inferir cheap_first (no se inventa)
        self.assertIsNone(ut._omp_route_decision({"escalated": False}))

    def test_vacio_o_no_string_es_none(self):
        self.assertIsNone(ut._omp_route_decision({"route_decision": ""}))
        self.assertIsNone(ut._omp_route_decision({"route_decision": None}))
        self.assertIsNone(ut._omp_route_decision({"route_decision": 42}))

    def test_route_decision_key_explicita_gana(self):
        rec = {"route_decision": "cheap_first", "escalated": True}
        self.assertEqual("cheap_first", ut._omp_route_decision(rec))

    def _extract(self, session_extra):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "2026-12-01T10-00-00-000Z_q9j3"
            d.mkdir()
            lines = [
                {"type": "session", "id": "q9j3",
                 "timestamp": "2026-12-01T10-00-00.000Z",
                 "cwd": "/var/home/sasha/para/areas/dev/gh/charly/coffee"},
                {"type": "message", "id": "a1",
                 "timestamp": "2026-12-01T10:01:00.000Z",
                 "message": {"role": "assistant",
                             "model": "z-ai/glm-5.3-flash",
                             "usage": {"input": 100, "output": 10,
                                       "cacheRead": 0, "cacheWrite": 0,
                                       "cost": {"total": 0.001}}}},
            ]
            if session_extra:
                lines[0].update(session_extra)
            (d / "sess.jsonl").write_text(
                "\n".join(json.dumps(l) for l in lines) + "\n")
            return ut.extract_omp(sessions_dir=Path(td))

    def test_senal_del_record_session_propaga_a_las_filas(self):
        rows, _ = self._extract({"route_decision": "escalated"})
        self.assertTrue(rows)
        self.assertTrue(all(r.get("route_decision") == "escalated"
                            for r in rows))

    def test_sin_senal_filas_sin_route_decision(self):
        rows, _ = self._extract(None)
        self.assertTrue(rows)
        self.assertTrue(all(r.get("route_decision") is None for r in rows))


if __name__ == "__main__":
    unittest.main()
