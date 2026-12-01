"""Tests de ops.runway (scripts/agent_metrics_ops_runway.py) — coffe-z31.

Red-first: definidos antes de la implementación del slice. Sintéticos, sin
dependencia de logs reales. Cubre: (a) aritmética exacta de créditos
(tokens × multipliers ÷ 10000 — sin imputación en dólares), (b) factor
off-peak 0.5 contra la ventana peak (Mon-Fri 14:00-18:00 SGT =
03:00-07:00 ART), (c) runway = headroom / burn con null-con-razón cuando
burn=0 o falta el snapshot, (d) split por canal (openrouter NO
plan-eligible: sin runway, razón honesta), (e) validación del bloque
contra el schema del epic, y el contrato compute (fpa.json COMPLETO desde
root, providers inyectables; el bloque agent_behavior de run_slice no
aporta el credit_formula).
"""
import json
import re
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import agent_metrics_ops_runway as rw  # noqa: E402
from agent_metrics_turns import _pi_assistant_turn  # noqa: E402

MULT = {"input": 2.3, "cached_input": 1.15, "output": 0.56}
FORMULA = {
    "formula": ("credits = (input * input_mult + cached_input * "
                "cached_mult + output * out_mult) / 10000"),
    "credit_multipliers": {"glm-5.3-flash": dict(MULT)},
    "peak_window": {"days": "Mon-Fri", "sgt": "14:00-18:00",
                    "art": "03:00-07:00"},
    "off_peak_factor": 0.5,
    "plan_tiers": {"pro": {"credits_5h": 12000, "credits_week": 60000}},
}
SNAP = "2026-11-30T19:12:18Z"
SIGS = {
    "$comment": "meta",
    "glm-plan": {
        "error_patterns": [],
        "windows": {
            "5h": {"limit": 12000, "used": 173, "remaining": 11826,
                   "provenance": "reported", "snapshot_at": SNAP},
            "week": {"limit": 60000, "used": 173, "remaining": 59826,
                     "provenance": "reported", "snapshot_at": SNAP},
        },
        "credit_formula": FORMULA,
    },
}
SIGS_SIN_WEEK = {
    "glm-plan": {
        "error_patterns": [],
        "windows": {
            "5h": {"limit": 12000, "used": 173, "remaining": 11826,
                   "provenance": "reported", "snapshot_at": SNAP},
        },
        "credit_formula": FORMULA,
    },
}
MAPPING = [(re.compile(r"z-ai/glm-5\.3-flash", re.IGNORECASE), "glm",
            "glm-5.3-flash")]

# 2026-12-01 es martes. PEAK: SGT 17:00 (= ART 06:00, dentro de
# 03:00-07:00); OFFPEAK: SGT 19:00 (= ART 08:00, fuera).
PEAK_TS = datetime(2026, 12, 1, 9, 0, 0, tzinfo=timezone.utc)
OFFPEAK_TS = datetime(2026, 12, 1, 11, 0, 0, tzinfo=timezone.utc)
USAGE = {"input": 1000, "output": 500, "cacheRead": 200}

PROVIDERS = {"s": [(datetime(2026, 12, 1, 8, 0, 0, tzinfo=timezone.utc),
                    "zai")]}
PROVIDERS_OR = {"s": [(datetime(2026, 12, 1, 8, 0, 0, tzinfo=timezone.utc),
                       "openrouter")]}


def T(ts, model="glm-5.3-flash", usage=None, ses="s"):
    return _pi_assistant_turn({"model": model, "usage": usage or {}}, ts,
                              ses, model)


def block(pi_turns, sigs=SIGS, providers=PROVIDERS, mapping=MAPPING,
          claude_turns=None):
    return rw.runway_block({"pi": pi_turns, "claude-cli": claude_turns or []},
                           sigs, mapping=mapping, providers=providers)


def credits_peak():
    return (1000 * 2.3 + 200 * 1.15 + 500 * 0.56) / 10000


class TestCredits(unittest.TestCase):
    """(a) créditos = tokens × multipliers / 10000, aritmética exacta."""

    def test_exact_arithmetic_peak(self):
        c = rw.credits_for_tokens(
            {"in": 1000, "out": 500, "cache_read": 200},
            "glm-5.3-flash", FORMULA, PEAK_TS)
        self.assertEqual(c, credits_peak())

    def test_unknown_model_is_none_not_zero(self):
        self.assertIsNone(rw.credits_for_tokens(
            {"in": 10, "out": 10, "cache_read": 0}, "glm-9.9", FORMULA,
            PEAK_TS))

    def test_monetary_fields_ignored(self):
        """Tokens × multipliers, nada de imputación en dólares: un campo
        monetario en el usage no entra al cálculo (FPA: sin proxy $)."""
        c = rw.credits_for_tokens(
            {"in": 1000, "out": 500, "cache_read": 200, "cost": 999.0},
            "glm-5.3-flash", FORMULA, PEAK_TS)
        self.assertEqual(c, credits_peak())


class TestPeakWindow(unittest.TestCase):
    """(b) PEAK = Mon-Fri 14:00-18:00 SGT (= 03:00-07:00 ART); off-peak ×0.5."""

    def test_weekday_inside_window_is_peak(self):
        self.assertTrue(rw.is_peak(PEAK_TS))

    def test_start_inclusive_end_exclusive(self):
        self.assertTrue(rw.is_peak(
            datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)))   # SGT 14:00
        self.assertFalse(rw.is_peak(
            datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)))  # SGT 18:00

    def test_weekend_is_off_peak(self):
        # 2026-12-05 es sábado (SGT 17:00)
        self.assertFalse(rw.is_peak(
            datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)))

    def test_off_peak_factor_half(self):
        toks = {"in": 1000, "out": 500, "cache_read": 200}
        c_peak = rw.credits_for_tokens(toks, "glm-5.3-flash", FORMULA,
                                       PEAK_TS)
        c_off = rw.credits_for_tokens(toks, "glm-5.3-flash", FORMULA,
                                      OFFPEAK_TS)
        self.assertEqual(c_off, 0.5 * c_peak)

    def test_naive_ts_assumed_utc(self):
        self.assertTrue(rw.is_peak(datetime(2026, 12, 1, 9, 0, 0)))


class TestRunway(unittest.TestCase):
    """(c) runway = headroom / burn; null-con-razón cuando burn=0."""

    def test_runway_is_headroom_over_burn(self):
        t1 = T(PEAK_TS, usage=USAGE)
        t2 = T(PEAK_TS + timedelta(minutes=30), usage=USAGE)
        b = block([t1, t2])
        g = b["channels"]["glm-plan"]
        w5 = g["windows"]["5h"]
        w7 = g["windows"]["week"]
        burn = (2 * credits_peak()) / 30.0
        self.assertAlmostEqual(w5["burn_credits_per_min"], burn, places=12)
        self.assertAlmostEqual(w5["runway_minutes"], 11826 / burn, places=6)
        self.assertAlmostEqual(w7["runway_minutes"], 59826 / burn, places=6)
        self.assertEqual(w5["headroom_remaining"], 11826)
        self.assertEqual(w5["elapsed_active_minutes"], 30.0)
        self.assertEqual(w5["provenance"],
                         {"burn": "derived", "headroom": "reported",
                          "runway": "derived"})
        self.assertIsNone(w5["reason"])
        self.assertEqual(w5["snapshot_at"], SNAP)

    def test_single_point_minimum_elapsed_one_minute(self):
        b = block([T(PEAK_TS, usage=USAGE)])
        w = b["channels"]["glm-plan"]["windows"]["5h"]
        self.assertAlmostEqual(w["burn_credits_per_min"],
                               credits_peak() / 1.0, places=12)
        self.assertEqual(w["elapsed_active_minutes"], 1.0)

    def test_runway_null_with_reason_when_burn_zero(self):
        old = T(PEAK_TS - timedelta(days=2), usage=USAGE)
        recent = T(PEAK_TS + timedelta(hours=48), usage={})
        b = block([old, recent])
        w = b["channels"]["glm-plan"]["windows"]["5h"]
        self.assertEqual(w["burn_credits_per_min"], 0.0)
        self.assertIsNone(w["runway_minutes"])
        self.assertEqual(w["reason"], "no_consumption_in_window")
        # el headroom sigue reportado del snapshot aunque el runway sea n/a
        self.assertEqual(w["headroom_remaining"], 11826)
        self.assertEqual(w["provenance"]["headroom"], "reported")

    def test_missing_week_snapshot_null_with_reason(self):
        b = block([T(PEAK_TS, usage=USAGE)], sigs=SIGS_SIN_WEEK)
        w = b["channels"]["glm-plan"]["windows"]["week"]
        self.assertIsNone(w["headroom_remaining"])
        self.assertIsNone(w["runway_minutes"])
        self.assertEqual(w["reason"], "no_headroom_snapshot_for_window")
        self.assertGreater(w["burn_credits_per_min"], 0.0)


class TestChannels(unittest.TestCase):
    """(d) split por canal: openrouter NO plan-eligible."""

    def test_openrouter_no_headroom_no_runway_with_reason(self):
        t = T(PEAK_TS, model="z-ai/glm-5.3-flash", usage=USAGE)
        b = block([t], providers=PROVIDERS_OR)
        w = b["channels"]["openrouter"]["windows"]["5h"]
        self.assertGreater(w["burn_credits_per_min"], 0.0)  # créditos notionales
        self.assertIsNone(w["headroom_remaining"])
        self.assertIsNone(w["runway_minutes"])
        self.assertEqual(w["reason"], "channel_not_plan_eligible")
        self.assertEqual(w["provenance"]["burn"], "derived")
        self.assertIsNone(w["provenance"]["headroom"])
        # el canal del plan no vio ese consumo
        self.assertEqual(
            b["channels"]["glm-plan"]["windows"]["5h"]["burn_credits_per_min"],
            0.0)

    def test_prefixed_openrouter_model_credits_match_bare_id(self):
        """coffe-z31: los turnos openrouter traen ids con prefijo de
        agregador (z-ai/glm-5.3-flash); el lookup de multipliers se
        empareja por slug (segmento final, la misma lógica del fallback
        de canal) → créditos no nulos con la misma aritmética que el id
        pelado glm-5.3-flash. Sin mapping: el match es del slug."""
        t = T(PEAK_TS, model="z-ai/glm-5.3-flash", usage=USAGE)
        b = block([t], providers=PROVIDERS_OR, mapping=[])
        w = b["channels"]["openrouter"]["windows"]["5h"]
        self.assertGreater(w["burn_credits_per_min"], 0.0)
        # Un solo punto: burn = créditos del turno / 1 min — la misma
        # aritmética que el id pelado (tokens × multipliers ÷ 10000).
        self.assertEqual(w["burn_credits_per_min"], credits_peak())
        self.assertEqual(b["channels"]["openrouter"]["turns_skipped"], 0)

    def test_other_channel_no_plan_coverage(self):
        t = T(PEAK_TS, model="MiniMax-M2.7", usage=USAGE)
        b = block([t], providers={})
        w = b["channels"]["other"]["windows"]["5h"]
        self.assertIsNone(w["headroom_remaining"])
        self.assertIsNone(w["runway_minutes"])
        self.assertEqual(w["burn_credits_per_min"], 0.0)
        self.assertEqual(w["reason"], "no_credit_multipliers_for_model")
        self.assertEqual(b["channels"]["other"]["reason"],
                         "channel_not_plan_eligible")
        self.assertEqual(b["channels"]["other"]["turns_skipped"], 1)
        # estado NO_MULTIPLIERS: ningún turno del canal computa créditos
        self.assertEqual(b["channels"]["other"]["turns_credits"], 0)

    def test_channel_credits_but_empty_window_no_consumption_reason(self):
        """coffe-9of8: el canal computó créditos (turns_credits > 0) pero la
        ventana actual no tiene consumo → la razón de ventana es la verdad
        de la ventana (no_consumption_in_window), NO
        no_credit_multipliers_for_model: los turnos skipped de modelos sin
        multipliers (qwen/deepseek) no tapan la ventana."""
        old = T(PEAK_TS - timedelta(days=2), model="z-ai/glm-5.3-flash",
                usage=USAGE)
        recent = T(PEAK_TS, model="MiniMax-M2.7", usage=USAGE)
        b = block([old, recent], providers=PROVIDERS_OR)
        ch = b["channels"]["openrouter"]
        self.assertEqual(ch["turns_credits"], 1)
        self.assertEqual(ch["turns_skipped"], 1)  # MiniMax sin multipliers
        w = ch["windows"]["5h"]
        self.assertEqual(w["burn_credits_per_min"], 0.0)
        self.assertEqual(w["reason"], "no_consumption_in_window")
        # la ventana semanal sí ve ese consumo (no es un canal muerto)
        self.assertGreater(ch["windows"]["week"]["burn_credits_per_min"], 0.0)

    def test_fallback_slug_without_route_event(self):
        """Sin evento de ruta: el slug 'z-ai/…' (formato que OpenRouter
        hostea, evidencia coffe-z31) cae a openrouter best-effort."""
        t = T(PEAK_TS, model="z-ai/glm-5.3-flash", usage=USAGE)
        b = block([t], providers={})
        w = b["channels"]["openrouter"]["windows"]["5h"]
        self.assertGreater(w["burn_credits_per_min"], 0.0)
        self.assertEqual(b["channels"]["openrouter"]["reason"],
                         rw.NO_PROVIDER_ROUTE)


class TestCoverage(unittest.TestCase):
    def test_coverage_per_source_with_omp_reason(self):
        b = block([T(PEAK_TS, usage=USAGE), T(PEAK_TS, usage={})])
        cov = {c["source"]: c for c in b["coverage"]}
        self.assertEqual(cov["pi"]["coverage_pct"], 50.0)
        self.assertIsNone(cov["pi"]["reason"])
        self.assertEqual(cov["claude-cli"]["coverage_pct"], 0.0)
        self.assertEqual(cov["claude-cli"]["reason"],
                         "no_plan_signal_in_source")
        # agent_metrics_turns no expone loader de turnos omp: se declara
        self.assertEqual(cov["omp"]["coverage_pct"], 0.0)
        self.assertEqual(cov["omp"]["reason"],
                         "omp_turns_not_loadable_by_pipeline")

    def test_formula_missing_reason_and_empty_channels(self):
        b = block([T(PEAK_TS, usage=USAGE)],
                  sigs={"glm-plan": {"error_patterns": [], "windows": {}}})
        self.assertEqual(b["channels"], {})
        self.assertEqual(b["reason"], "no_credit_formula_configured")
        cov = {c["source"]: c for c in b["coverage"]}
        self.assertEqual(cov["pi"]["reason"],
                         "no_credit_formula_configured")

    def test_meta_keys_excluded(self):
        b = block([])
        self.assertNotIn("$comment", b["channels"])
        self.assertNotIn("$", json.dumps(b))


class TestSchema(unittest.TestCase):
    def test_schema_shape(self):
        from schema_validate import validate_against_schema
        from agent_metrics_ops import SCHEMA_PATH
        provs = {"s": [(datetime(2026, 12, 1, 8, 0, 0, tzinfo=timezone.utc),
                        "zai")],
                 "s2": [(datetime(2026, 12, 1, 8, 0, 0, tzinfo=timezone.utc),
                         "openrouter")]}
        b = rw.runway_block(
            {"pi": [T(PEAK_TS, usage=USAGE),
                    T(PEAK_TS, model="z-ai/glm-5.3-flash", usage=USAGE,
                      ses="s2")],
             "claude-cli": []},
            SIGS, mapping=MAPPING, providers=provs)
        base = Path(__file__).resolve().parent.parent / "data" / \
            "agent_metrics.json"
        doc = json.loads(base.read_text(encoding="utf-8"))
        doc.setdefault("ops", {})
        doc["ops"]["runway"] = b
        self.assertEqual(validate_against_schema(
            doc, json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))), [])


class TestRenderSection(unittest.TestCase):
    def test_missing_key_is_na(self):
        html = rw.render_section({})
        self.assertIn("n/a", html)
        self.assertIn("runway", html)

    def test_present_renders_channel_rows(self):
        html = rw.render_section({"runway": block([T(PEAK_TS, usage=USAGE)])})
        self.assertIn("<table>", html)
        self.assertIn("glm-plan", html)
        self.assertIn("openrouter", html)
        self.assertIn("Runway", html)


class TestProviderEvents(unittest.TestCase):
    def test_model_change_provider_threaded(self):
        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp) / "2026-12-01"
            sdir.mkdir()
            (sdir / "s1.jsonl").write_text(
                "\n".join([
                    json.dumps({"type": "session", "id": "s1"}),
                    json.dumps({"type": "model_change",
                                "timestamp": "2026-12-01T08:00:00Z",
                                "provider": "openrouter",
                                "modelId": "z-ai/glm-5.3-flash"}),
                ]) + "\n", encoding="utf-8")
            events = rw._provider_events(Path(tmp))
        self.assertEqual(
            events["s1"],
            [(datetime(2026, 12, 1, 8, 0, 0, tzinfo=timezone.utc),
              "openrouter")])
        self.assertEqual(rw.provider_at(events, "s1", PEAK_TS), "openrouter")
        self.assertIsNone(rw.provider_at(events, "otra", PEAK_TS))


class TestComputeConfigSource(unittest.TestCase):
    """Contrato compute: fpa.json COMPLETO desde root; providers
    inyectables; el bloque agent_behavior que run_slice entrega como
    inputs['config'] no trae credit_formula."""
    FPA = {"agent_behavior": {"model_mapping": {"entries": []}},
           "quota_signatures": SIGS}

    def test_compute_reads_full_fpa_from_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "fpa.json").write_text(
                json.dumps(self.FPA), encoding="utf-8")
            b = rw.compute({"root": root, "config": {},
                            "providers": PROVIDERS,
                            "turns": {"pi": [T(PEAK_TS, usage=USAGE)],
                                      "claude-cli": []}})
        self.assertIn("glm-plan", b["channels"])
        self.assertGreater(
            b["channels"]["glm-plan"]["windows"]["5h"]["burn_credits_per_min"],
            0.0)

    def test_compute_without_root_and_sigs_gives_na(self):
        b = rw.compute({"config": {}, "providers": {},
                        "turns": {"pi": [T(PEAK_TS, usage=USAGE)],
                                  "claude-cli": []}})
        self.assertEqual(b["reason"], rw.NO_FORMULA)


if __name__ == "__main__":
    unittest.main()
