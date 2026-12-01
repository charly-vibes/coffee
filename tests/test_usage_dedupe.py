#!/usr/bin/env python3
"""test_usage_dedupe.py — dedupe global con identidad nativa del evento.

coffe-c15.9: la clave (timestamp, tool, model_raw, source, project)
descartaba llamadas reales: eventos de archivos/sesiones distintos al mismo
ms contaban 1 (102 amp, 3 pi en la auditoría) y el criterio no era
consciente de los forks pi (184 idénticos copiados entre archivos — dedupe
correcto de casualidad). Fixtures de los tres escenarios del ticket:
  - amp: N hilos (o N archivos tocados del mismo hilo) al mismo ms → N.
  - pi: fork con entries copiados verbatim → 1; llamadas distintas al mismo
    ms → 2.
  - claude: mismo requestId = misma respuesta API logueada 2 veces → 1;
    requestIds distintos → 2.

Run: python3 -m pytest tests/test_usage_dedupe.py -q
"""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TRACKER_PATH = REPO / "scripts" / "usage-tracker.py"


def load_tracker():
    spec = importlib.util.spec_from_file_location("usage_tracker_dedupe",
                                                  TRACKER_PATH)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


ut = load_tracker()


def row(ts="2026-05-10T14:23:00+00:00", overrides=None):
    """Row sintética con el shape exacto que producen los extractores."""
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
    if overrides:
        base.update(overrides)
    return base


class TestDedupeIdentidadNativa(unittest.TestCase):
    """coffe-c15.9: la identidad nativa (row_id / session_file+change_file)
    entra en la clave — eventos reales distintos al mismo ms ya no se
    descartan y los duplicados nativos (mismo response logueado N veces,
    forks pi) dedupan una sola vez."""

    def test_amp_hilos_distintos_mismo_ms_cuentan(self):
        # 4 archivos de sesión (hilos) distintos con filas al mismo ms → 4
        rows = [row(overrides=dict(tool="amp", source="amp", session_file=f"T-{i}",
                                   model_raw="amp", change_file=f"f{i}.json"))
                for i in range(4)]
        self.assertEqual(4, len(ut._main_unique(rows)))

    def test_amp_mismo_hilo_archivos_distintos_mismo_ms_cuentan(self):
        # auditoría: 102 amp eran eventos de archivos DISTINTOS del mismo
        # hilo al mismo ms — deben contar
        rows = [row(overrides=dict(tool="amp", source="amp", session_file="T-1",
                                   model_raw="amp", change_file=f"f{i}.json"))
                for i in range(2)]
        self.assertEqual(2, len(ut._main_unique(rows)))

    def test_amp_mismo_hilo_mismo_archivo_dedupa(self):
        rows = [row(overrides=dict(tool="amp", source="amp", session_file="T-1",
                                   model_raw="amp", change_file="f1.json"))
                for _ in range(2)]
        self.assertEqual(1, len(ut._main_unique(rows)))

    def test_pi_fork_mensajes_identicos_una_interaccion(self):
        # fork pi: dos archivos, entries copiados verbatim (mismo row_id) →
        # la fila cuenta UNA vez, en el archivo original
        shared = dict(tool="pi", source="pi", model_raw="gemini-3-pro",
                      row_id="4f663911", input_tokens=9454,
                      output_tokens=110)
        rows = [
            row(overrides=dict(shared, session_file="a-original.jsonl")),
            row(overrides=dict(shared, session_file="z-fork.jsonl")),
        ]
        unique = ut._main_unique(rows)
        self.assertEqual(1, len(unique))
        self.assertEqual("a-original.jsonl", unique[0]["session_file"])

    def test_pi_llamadas_distintas_mismo_ms_cuentan(self):
        # dos llamadas reales al mismo ms (tokens distintos, ids distintos,
        # sesiones paralelas) → 2; la clave vieja las descartaba
        rows = [
            row(overrides=dict(tool="pi", source="pi", row_id="b42d203f",
                               input_tokens=572, output_tokens=1196)),
            row(overrides=dict(tool="pi", source="pi", row_id="00f9aa50",
                               input_tokens=1186, output_tokens=540)),
        ]
        self.assertEqual(2, len(ut._main_unique(rows)))

    def test_pi_mismo_ms_mismo_id_dedupa(self):
        rows = [
            row(overrides=dict(tool="pi", source="pi", row_id="4f663911")),
            row(overrides=dict(tool="pi", source="pi", row_id="4f663911")),
        ]
        self.assertEqual(1, len(ut._main_unique(rows)))

    def test_claude_mismo_requestid_dedupa(self):
        # claude escribe 1 línea por bloque de la MISMA respuesta (mismo
        # requestId): 13 pares de la auditoría — dedupe correcto, ahora
        # explícito
        rows = [
            row(overrides=dict(session_file="s1.jsonl", row_id="req_011X")),
            row(overrides=dict(session_file="s1.jsonl", row_id="req_011X")),
        ]
        self.assertEqual(1, len(ut._main_unique(rows)))

    def test_claude_requestids_distintos_cuentan(self):
        rows = [
            row(overrides=dict(session_file="s1.jsonl", row_id="req_A")),
            row(overrides=dict(session_file="s1.jsonl", row_id="req_B")),
        ]
        self.assertEqual(2, len(ut._main_unique(rows)))

    def test_cache_only_sin_identidad_dedupa(self):
        # claude_cache_only no trae sesión nativa: la clave base dedupa
        # como siempre
        rows = [row(overrides=dict(source="claude_cache_only")),
                row(overrides=dict(source="claude_cache_only"))]
        self.assertEqual(1, len(ut._main_unique(rows)))


class TestExtractoresTraenIdentidad(unittest.TestCase):
    """coffe-c15.9: los extractores viajan con la identidad nativa mínima —
    pi con el id del entry (fork-copiado verbatim) y amp con el archivo
    tocado; el walk queda ordenado para que el sobreviviente del dedupe de
    forks sea determinista (el archivo original)."""

    def _pi_file(self, d, name, sid, entries):
        # entries: [(id, timestamp)] — el fork copia entries verbatim
        out = [{"type": "session", "id": sid,
                "timestamp": "2026-05-10T14:22:00Z"}]
        for eid, ets in entries:
            out.append({
                "type": "message", "id": eid, "timestamp": ets,
                "provider": "google-gemini-cli",
                "message": {"role": "assistant", "model": "gemini-3-pro",
                            "content": [{"type": "text", "text": "hola"}],
                            "usage": {"input_tokens": 1000,
                                      "output_tokens": 500}}})
        (d / name).write_text("\n".join(json.dumps(e) for e in out) + "\n")

    def test_extract_pi_trae_row_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "charly-coffee"
            d.mkdir()
            self._pi_file(d, "a.jsonl", "sid-1",
                          [("e1", "2026-05-10T14:23:00Z"),
                           ("e2", "2026-05-10T14:23:05Z")])
            rows, _ = ut.extract_pi(sessions_dir=Path(tmp))
        self.assertEqual(2, len(rows))
        self.assertEqual(["e1", "e2"], [r["row_id"] for r in rows])

    def test_extract_pi_fork_sobrevive_el_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "charly-coffee"
            d.mkdir()
            self._pi_file(d, "a-original.jsonl", "sid-a",
                          [("e1", "2026-05-10T14:23:00Z"),
                           ("e2", "2026-05-10T14:23:05Z")])
            # fork: header nuevo, entries copiados verbatim
            self._pi_file(d, "z-fork.jsonl", "sid-z",
                          [("e1", "2026-05-10T14:23:00Z"),
                           ("e2", "2026-05-10T14:23:05Z")])
            rows, _ = ut.extract_pi(sessions_dir=Path(tmp))
        unique = ut._main_unique(rows)
        self.assertEqual(2, len(unique))
        self.assertEqual({"a-original.jsonl"},
                         {r["session_file"] for r in unique})

    def test_extract_amp_trae_change_file(self):
        entry = {"uri": "file:///var/home/sasha/para/areas/dev/gh/charly/"
                        "coffee/README.md",
                 "timestamp": "2026-05-10T14:23:00.000Z"}
        orig = ut.AMP_DIR
        try:
            with tempfile.TemporaryDirectory() as tmp:
                ut.set_state("AMP_DIR", Path(tmp))
                td = Path(tmp) / "file-changes" / "T-1"
                td.mkdir(parents=True)
                (td / "f1.json").write_text(json.dumps(entry))
                (td / "f2.json").write_text(json.dumps(entry))
                rows = ut.extract_amp()
        finally:
            ut.set_state("AMP_DIR", orig)
        self.assertEqual(2, len(rows))
        self.assertEqual({"f1.json", "f2.json"},
                         {r["change_file"] for r in rows})
        self.assertEqual("T-1", rows[0]["session_file"])


if __name__ == "__main__":
    unittest.main()
