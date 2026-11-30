#!/usr/bin/env python3
"""
test_taxonomy.py — contrato de taxonomía fuente × proveedor × plan
(coffe-c15.5, auditoría coffe-c15).

Tres dimensiones separadas en TODAS las filas de interacción:

- source  (harness/extractor): pi | claude-cli | amp | codex | omp —
  quién PRODUJO la fila. El campo legacy `tool` queda restringido a esta
  dimensión (hoy pi filtra openrouter/copilot/... dentro de `tool`).
- provider (quien sirvió/facturó los tokens): openrouter, z.ai, anthropic,
  openai, google, github-copilot, minimax, qwen, kimi, mistral, deepseek,
  opencode-zen, ampcode — nunca un harness.
- plan    (lane de suscripción, id de config/fpa.json subscriptions):
  glm-plan | qwen-token-plan-individual | kimi-coding |
  minimax-token-plan | codex | claude-cli | gemini-cli | null.

Regla de oro (evidencia coffe-fj6i): un router/agregador (openrouter,
opencode-zen) o una API PAYG (anthropic directa desde pi) NUNCA declara
plan. omp reclama plan solo desde una ruta cruda verificada (coffe-v7wn.1):
el raw provider es un alias de config con scope de período — 'zai' →
glm-plan; 'opencode-go'/'openrouter' y las filas legacy sin provider
quedan sin lane.

Evidencia de rutas archivada en ak/ryan archive/catitas/data/raw/
subscription-subsidies/provider-lanes-2026-11-30.md.

Run: python3 tests/test_taxonomy.py
"""

import importlib.util
import sys
import types
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import usage_state  # noqa: E402
import usage_pi     # noqa: E402
import usage_omp    # noqa: E402
import usage_codex  # noqa: E402
import usage_claude  # noqa: E402
import usage_spend  # noqa: E402
import usage_agg    # noqa: E402
import usage_agg_emit  # noqa: E402


def fake_turn(provider, model, usage=None):
    return types.SimpleNamespace(
        entry={"provider": provider},
        msg={"model": model, "usage": usage or {}},
        ts=usage_state.parse_ts("2026-11-30T15:00:00+00:00"),
        proj="charly-coffee", fname="sess.jsonl")


class FakeAcc:
    calls = 0
    errors = 0
    durs = ()
    mc_count = 0
    model_chain = ()

    def track_model(self, model):
        pass


class TestProviderMapping(unittest.TestCase):
    """provider canónico: el valor entry.provider de pi no es el provider."""

    def test_pi_providers_map_to_canonical(self):
        cases = {
            "openrouter": "openrouter",       # agregador (route aggregator)
            "zai": "z.ai",                    # coding plan endpoint directo
            "minimax": "minimax",
            "qwen-token-plan-individual": "qwen",
            "kimi-coding": "kimi",
            "mistral": "mistral",
            "openai": "openai",
            "openai-codex": "openai",
            "anthropic": "anthropic",         # API PAYG, NO la sub de Claude
            "google-gemini-cli": "google",
            "github-copilot": "github-copilot",
            "opencode": "opencode-zen",
        }
        for raw, want in cases.items():
            self.assertEqual(usage_state.taxonomy_provider(raw), want,
                             f"provider {raw!r} → {want}")

    def test_empty_provider_is_unknown(self):
        self.assertEqual(usage_state.taxonomy_provider(""), "unknown")
        self.assertEqual(usage_state.taxonomy_provider(None), "unknown")

    def test_model_id_prefix_maps_provider(self):
        # omp no registra provider: el prefijo del model id + gateway default
        self.assertEqual(
            usage_state.taxonomy_provider_for_model("z-ai/glm-5.3-flash",
                                                    "opencode-zen"), "z.ai")
        self.assertEqual(
            usage_state.taxonomy_provider_for_model("minimax/MiniMax-M2.7",
                                                    "opencode-zen"), "minimax")
        self.assertEqual(
            usage_state.taxonomy_provider_for_model("anthropic/claude-sonnet-4-6",
                                                    "opencode-zen"), "anthropic")

    def test_bare_model_id_defaults_to_gateway(self):
        # evidencia 2026-11-30: omp+pi piden glm-5.3-flash pelado por zen
        self.assertEqual(
            usage_state.taxonomy_provider_for_model("glm-5.3-flash",
                                                    "opencode-zen"),
            "opencode-zen")


class TestPlanMapping(unittest.TestCase):
    """plan = lane de suscripción; agregador/PAYG ⇒ None (coffe-fj6i).
    La key es la RUTA CRUDA (id configurado en pi), no el provider canónico:
    'openai-codex' (auth ChatGPT) y 'openai' pelado (API PAYG) comparten
    provider canónico 'openai' pero lanes distintas."""

    def test_plan_lanes(self):
        cases = {
            ("zai", "pi"): "glm-plan",
            ("qwen-token-plan-individual", "pi"): "qwen-token-plan-individual",
            ("kimi-coding", "pi"): "kimi-coding",
            ("minimax", "pi"): "minimax-token-plan",
            ("openai-codex", "pi"): "codex",
            ("openai-codex", "codex"): "codex",
            ("anthropic", "claude-cli"): "claude-cli",
            ("google-gemini-cli", "pi"): "gemini-cli",
            ("gemini-cli", "pi"): "gemini-cli",
        }
        for (provider, harness), want in cases.items():
            self.assertEqual(usage_state.taxonomy_plan(provider, harness), want,
                             f"plan({provider}, {harness}) → {want}")

    def test_aggregator_and_payg_have_no_plan(self):
        self.assertIsNone(usage_state.taxonomy_plan("openrouter", "pi"))
        self.assertIsNone(usage_state.taxonomy_plan("anthropic", "pi"))
        self.assertIsNone(usage_state.taxonomy_plan("opencode-zen", "omp"))
        self.assertIsNone(usage_state.taxonomy_plan("opencode-zen", "pi"))
        self.assertIsNone(usage_state.taxonomy_plan("openai", "pi"))  # PAYG,
        # a diferencia de ('openai-codex','pi') que va por auth ChatGPT

    def test_omp_routes_verified_by_raw_provider(self):
        # coffe-v7wn.1: el omp raw provider es un alias de ruta con scope
        # de período; cada alias probado mapea 1:1 a una lane facturada.
        # 'zai' = lane GLM Coding Pro de z.ai (créditos de consola ≠ 0
        # exactamente los días de tráfico zai 11-20..26, 0 el 11-27..30,
        # mensajes 429 "Weekly/Monthly Limit Exhausted").
        self.assertEqual(usage_state.taxonomy_plan("zai", "omp"), "glm-plan")
        # 'opencode-go' = zen go-plus (zen log: 4/4 match token+coste) pero
        # NO es lane en config/fpa.json — no se inventa id (v7wn.2 firmará
        # la cuota). 'openrouter' = agregador PAYG.
        self.assertIsNone(usage_state.taxonomy_plan("opencode-go", "omp"))
        self.assertIsNone(usage_state.taxonomy_plan("openrouter", "omp"))
        # sin provider (legacy) omp no reclama nada
        self.assertIsNone(usage_state.taxonomy_plan(None, "omp"))

    def test_opencode_go_maps_to_opencode_zen(self):
        # zen log 4/4 match exacto de tokens+coste contra omp records con
        # provider 'opencode-go' → mismo gateway zen (product go-plus).
        self.assertEqual(usage_state.taxonomy_provider("opencode-go"),
                         "opencode-zen")


class TestPiRows(unittest.TestCase):
    """filas pi: tool = harness SIEMPRE; provider/plan aparte."""

    def test_openrouter_row_is_pi_openrouter_noplan(self):
        row = usage_pi._pi_row_dict(
            fake_turn("openrouter", "z-ai/glm-5.3-flash"), FakeAcc())
        self.assertEqual(row["source"], "pi")
        self.assertEqual(row["tool"], "pi")       # ya no "openrouter"
        self.assertEqual(row["provider"], "openrouter")
        self.assertIsNone(row["plan"])

    def test_zai_row_declares_glm_plan(self):
        row = usage_pi._pi_row_dict(
            fake_turn("zai", "glm-5.3-flash"), FakeAcc())
        self.assertEqual(row["provider"], "z.ai")
        self.assertEqual(row["plan"], "glm-plan")
        self.assertEqual(row["tool"], "pi")

    def test_anthropic_via_pi_is_payg(self):
        row = usage_pi._pi_row_dict(
            fake_turn("anthropic", "claude-sonnet-4-6"), FakeAcc())
        self.assertEqual(row["provider"], "anthropic")
        self.assertIsNone(row["plan"])            # coffe-fj6i: NO claude-cli

    def test_openai_codex_via_pi_keeps_codex_lane(self):
        # la RUTA cruda distingue: 'openai-codex' (auth ChatGPT) → codex;
        # 'openai' pelado → PAYG. Mismo provider canónico 'openai'.
        row = usage_pi._pi_row_dict(
            fake_turn("openai-codex", "gpt-5.3"), FakeAcc())
        self.assertEqual(row["provider"], "openai")
        self.assertEqual(row["plan"], "codex")


class TestOmpRows(unittest.TestCase):
    """omp: route = raw provider (coffe-v7wn.1); prefijo solo para filas
    legacy sin campo provider."""

    def test_bare_glm_legacy_without_provider_is_zen(self):
        # fila legacy (sin provider en el record): prefijo del model id +
        # default zen, route None, sin plan — comportamiento previo
        row = usage_omp._omp_call_row(
            usage_state.parse_ts("2026-11-30T15:00:00+00:00"),
            ("glm-5.3-flash", {}, "assistant", None),
            "charly-coffee", "f.jsonl")
        self.assertEqual(row["source"], "omp")
        self.assertEqual(row["tool"], "omp")
        self.assertEqual(row["provider"], "opencode-zen")
        self.assertIsNone(row["route"])
        self.assertIsNone(row["plan"])

    def test_raw_zai_is_glm_plan_not_zen(self):
        # provider-crudo ≠ gateway: 'zai' con model id PELADO va por la
        # lane GLM Coding Pro, NO por zen (evidencia v7wn.1)
        row = usage_omp._omp_call_row(
            usage_state.parse_ts("2026-11-20T15:00:00+00:00"),
            ("glm-5.3-flash", {}, "assistant", "zai"),
            "charly-coffee", "f.jsonl")
        self.assertEqual(row["provider"], "z.ai")
        self.assertEqual(row["route"], "zai")
        self.assertEqual(row["plan"], "glm-plan")

    def test_raw_opencode_go_is_zen_route_noplan(self):
        # 'opencode-go' = zen go-plus (zen log 4/4 match) — provider zen,
        # route crudo visible, sin lane (cuota → coffe-v7wn.2)
        row = usage_omp._omp_call_row(
            usage_state.parse_ts("2026-11-30T15:00:00+00:00"),
            ("glm-5.3-flash", {}, "assistant", "opencode-go"),
            "charly-coffee", "f.jsonl")
        self.assertEqual(row["provider"], "opencode-zen")
        self.assertEqual(row["route"], "opencode-go")
        self.assertIsNone(row["plan"])

    def test_prefixed_zai_legacy_without_provider_is_zai_noplan(self):
        # fila legacy con prefijo z-ai/ (sin provider en el record):
        # provider por prefijo, plan nunca — igual que antes de v7wn.1
        row = usage_omp._omp_call_row(
            usage_state.parse_ts("2026-11-30T15:00:00+00:00"),
            ("z-ai/glm-5.3-flash", {}, "assistant", None),
            "charly-coffee", "f.jsonl")
        self.assertEqual(row["provider"], "z.ai")
        self.assertIsNone(row["route"])
        self.assertIsNone(row["plan"])

    def test_raw_openrouter_is_payg_noplan(self):
        row = usage_omp._omp_call_row(
            usage_state.parse_ts("2026-11-12T15:00:00+00:00"),
            ("z-ai/glm-5.3-flash", {}, "assistant", "openrouter"),
            "charly-coffee", "f.jsonl")
        self.assertEqual(row["provider"], "openrouter")
        self.assertEqual(row["route"], "openrouter")
        self.assertIsNone(row["plan"])


class TestCodexRows(unittest.TestCase):
    def test_codex_row_dimensions(self):
        ctx = ("claude", "sonnet-4.6", "gpt-5.3-codex", "charly-coffee",
               "sess.jsonl")
        row = usage_codex._codex_turn_row(
            usage_state.parse_ts("2026-05-10T14:23:00+00:00"),
            {"input_tokens": 100, "output_tokens": 10}, ctx)
        self.assertEqual(row["source"], "codex")
        self.assertEqual(row["tool"], "codex")
        self.assertEqual(row["provider"], "openai")
        self.assertEqual(row["plan"], "codex")


class TestClaudeRows(unittest.TestCase):
    def test_claude_row_dimensions(self):
        entry = {"message": {"model": "claude-sonnet-4-6",
                             "usage": {"input_tokens": 100,
                                       "output_tokens": 10,
                                       "cache_read_input_tokens": 0,
                                       "cache_creation_input_tokens": 0}}}
        row = usage_claude._claude_row_from_entry(
            entry, usage_state.parse_ts("2026-05-10T14:23:00+00:00"),
            "charly-coffee", "sess.jsonl")
        self.assertEqual(row["source"], "claude_jsonl")
        self.assertEqual(row["tool"], "claude-cli")
        self.assertEqual(row["provider"], "anthropic")
        self.assertEqual(row["plan"], "claude-cli")


class TestBuckets(unittest.TestCase):
    """buckets: tools cuenta harness; providers/plans son contadores nuevos."""

    def test_row_without_provider_counts_unknown(self):
        # review EDGE-001: filas sin telemetría de provider no explotan
        b = usage_agg.Bucket()
        b.add({"tool": "pi", "model_raw": "m", "timestamp":
               "2026-11-30T15:00:00+00:00", "hour": "2026-11-30 15",
               "input_tokens": 1, "output_tokens": 1,
               "cache_read_tokens": 0, "cache_write_tokens": 0,
               "cost_effective": 0.0}, 0.0)
        self.assertEqual(b.to_dict()["providers"], {"unknown": 1})
        self.assertEqual(b.to_dict()["plans"], {})

    def _row(self, overrides=None):
        base = {
            "source": "pi", "tool": "pi", "provider": "openrouter",
            "plan": None, "model_raw": "z-ai/glm-5.3-flash",
            "model_family": "glm", "model_version": "5.3-flash",
            "project": "charly-coffee",
            "timestamp": "2026-11-30T15:00:00+00:00",
            "hour": "2026-11-30 15", "input_tokens": 10, "output_tokens": 5,
            "cache_read_tokens": 0, "cache_write_tokens": 0,
            "cost_effective": 0.0,
        }
        base.update(overrides or {})
        return base

    def test_bucket_counts_dimensions(self):
        b = usage_agg.Bucket()
        b.add(self._row(), 0.0)
        b.add(self._row(overrides={"provider": "z.ai", "plan": "glm-plan"}), 0.0)
        d = b.to_dict()
        self.assertEqual(d["tools"], {"pi": 2})          # harness only
        self.assertEqual(d["providers"], {"openrouter": 1, "z.ai": 1})
        self.assertEqual(d["plans"], {"glm-plan": 1})    # nulls no emiten


class TestSpend(unittest.TestCase):
    """session_spend: source=harness; providers dict; plan único o None."""

    def _rows(self, providers=("z.ai",), plans=("glm-plan",)):
        out = []
        for i, (p, pl) in enumerate(zip(providers, plans)):
            out.append({
                "source": "pi", "tool": "pi", "provider": p, "plan": pl,
                "model_raw": "glm-5.3-flash", "model_family": "glm",
                "model_version": "5.3-flash", "project": "charly-coffee",
                "timestamp": f"2026-11-30T15:0{i}:00+00:00",
                "hour": f"2026-11-30 15:0{i}",
                "input_tokens": 10, "output_tokens": 5,
                "cache_read_tokens": 0, "cache_write_tokens": 0,
                "cost_effective": 0.0,
                "session_file": "sess.jsonl",
            })
        return out

    def test_spend_row_carries_dimensions(self):
        key = ("pi", "charly-coffee", "sess.jsonl")
        row = usage_spend._spend_row(key, self._rows())
        self.assertEqual(row["source"], "pi")
        self.assertEqual(row["providers"], {"z.ai": 1})
        self.assertEqual(row["plan"], "glm-plan")

    def test_mixed_providers_plan_is_null(self):
        key = ("pi", "charly-coffee", "sess.jsonl")
        row = usage_spend._spend_row(
            key, self._rows(providers=("z.ai", "openrouter"),
                            plans=("glm-plan", None)))
        self.assertEqual(row["providers"], {"z.ai": 1, "openrouter": 1})
        self.assertIsNone(row["plan"])  # plan+PAYG mezclados = sesión sin lane

    def test_cost_real_keys_on_plan_not_harness(self):
        # review CORR-001: la atribución de fee sigue la lane. pi con ruta
        # google-gemini-cli (plan gemini-cli, periodo activo 2026-05) → real 0;
        # pi con ruta anthropic (plan None → fallback al harness 'pi', sin
        # sub) → real = efectivo. Mismo harness, distinta lane.
        rows = [
            {"source": "pi", "tool": "pi", "provider": "google",
             "plan": "gemini-cli", "model_raw": "gemini-2.5-flash",
             "model_family": "gemini", "model_version": "2.5",
             "project": "charly-coffee",
             "timestamp": "2026-05-10T14:00:00+00:00",
             "hour": "2026-05-10 14", "input_tokens": 100,
             "output_tokens": 10, "cache_read_tokens": 0,
             "cache_write_tokens": 0, "cost_effective": 0.01,
             "session_file": "g.jsonl"},
            {"source": "pi", "tool": "pi", "provider": "anthropic",
             "plan": None, "model_raw": "claude-sonnet-4-6",
             "model_family": "claude", "model_version": "sonnet-4.6",
             "project": "charly-coffee",
             "timestamp": "2026-05-10T15:00:00+00:00",
             "hour": "2026-05-10 15", "input_tokens": 100,
             "output_tokens": 10, "cache_read_tokens": 0,
             "cache_write_tokens": 0, "cost_effective": 0.02,
             "session_file": "a.jsonl"},
        ]
        g = usage_spend._spend_row(
            ("pi", "charly-coffee", "g.jsonl"), [rows[0]])
        a = usage_spend._spend_row(
            ("pi", "charly-coffee", "a.jsonl"), [rows[1]])
        self.assertEqual(g["cost_real"], 0.0)   # lane gemini-cli → cubierta
        self.assertEqual(a["cost_real"], 0.02)  # PAYG → real = efectivo


class TestMonthlyEmit(unittest.TestCase):
    """monthly: tools (harness) + providers + planes conviven."""

    def test_monthly_emits_providers_and_plans(self):
        st = usage_agg._AggState()
        m = "2026-11"
        r = {"provider": "z.ai", "plan": "glm-plan", "tool": "pi",
             "model_raw": "glm-5.3-flash", "hour": "2026-11-30 15",
             "input_tokens": 10, "output_tokens": 5,
             "cache_read_tokens": 0, "cache_write_tokens": 0,
             "cost_effective": 1.0}
        bucket = usage_agg.Bucket()
        bucket.add(r, 0.0)
        usage_agg._agg_month_provider(st, m, r, 0.0)
        usage_agg._agg_month_plan(st, m, r, 0.0)
        monthly_dicts = {m: bucket.to_dict()}
        usage_agg._agg_tracker_split(monthly_dicts)
        usage_agg_emit._agg_month_dicts_emit(monthly_dicts, st, {}, ([], []))
        mo = monthly_dicts[m]
        self.assertEqual(mo["providers"]["z.ai"]["interactions"], 1)
        self.assertEqual(mo["plans"]["glm-plan"]["interactions"], 1)
        self.assertIn("tools", mo)  # dimensión harness sigue disponible

    def test_monthly_emits_omp_routing_ledger(self):
        # coffe-v7wn.1: completitud del ledger de rutas por fuente —
        # verified = fila con provider crudo explícito; inferred = legacy
        # sin provider (prefijo del model id).
        st = usage_agg._AggState()
        m = "2026-11"
        bucket = usage_agg.Bucket()
        omp_rows = [
            {"source": "omp", "provider": "z.ai", "route": "zai",
             "plan": "glm-plan", "tool": "omp",
             "model_raw": "glm-5.3-flash", "hour": "2026-11-20 15",
             "input_tokens": 10, "output_tokens": 5,
             "cache_read_tokens": 0, "cache_write_tokens": 0,
             "cost_effective": 0.5},
            {"source": "omp", "provider": "opencode-zen", "route": None,
             "plan": None, "tool": "omp",
             "model_raw": "glm-5.3-flash", "hour": "2026-11-11 15",
             "input_tokens": 10, "output_tokens": 5,
             "cache_read_tokens": 0, "cache_write_tokens": 0,
             "cost_effective": 0.5},
        ]
        for r in omp_rows:
            bucket.add(r, 0.0)
            usage_agg._agg_route_ledger(st, m, r)
        monthly_dicts = {m: bucket.to_dict()}
        usage_agg._agg_tracker_split(monthly_dicts)
        usage_agg_emit._agg_month_dicts_emit(monthly_dicts, st, {}, ([], []))
        led = monthly_dicts[m]["routing_ledger"]["omp"]
        self.assertEqual(led["total"], 2)
        self.assertEqual(led["verified"], 1)
        self.assertEqual(led["inferred"], 1)
        self.assertEqual(led["pct_verified"], 50.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
