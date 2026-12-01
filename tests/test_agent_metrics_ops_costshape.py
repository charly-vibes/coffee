#!/usr/bin/env python3
"""Tests coffe-2h7: ops.costshape — output-token share por modelo y
tier-cliff exposure desde context_metrics. Fixtures chicos, funciones puras:
no tocan data/ real (regla del ticket)."""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import agent_metrics_ops_costshape as cs  # noqa: E402

RATES = {  # pricing table estilo fpa.json versions[].rates
    "claude": {"haiku": {"input": 1e-6, "output": 5e-6, "cache_read": 1e-7}},
    "openai-codex": {"gpt-5.4": {"input": 1e-5, "output": 4e-5,
                                 "cache_read": 1e-6}},
}
import re  # noqa: E402

# mapping compilado, mismo contrato que run_slice (compile_mapping)
MAPPING = [(re.compile(p), f, v) for p, f, v in [
    ("haiku", "claude", "haiku"),
    ("gpt-5.4", "openai-codex", "gpt-5.4"),
    ("desconocido", "other", "x"),  # familia/version SIN tarifa en RATES
]]
CFG = {"model_pricing": {"versions": [
    {"effective": "2026-01-01", "rates": RATES}],
    "default_rates": {"input": 3e-6, "output": 1.5e-5, "cache_read": 3e-7},
    "cache_write_factor": 1.25}}
CLIFFS = {"haiku-5.5": {"threshold_prompt_tokens": 100000, "multiplier": 5}}


def _tok(in_=100, out=100, cr=0, cw=0):
    return {"in": in_, "out": out, "cache_read": cr, "cache_write": cw}


# --- output share ----------------------------------------------------------

def test_share_out_reported_exacto():
    entry = cs.output_share_entry("claude-haiku-5.5", _tok(), RATES, MAPPING,
                                  1.25)
    assert entry["share_out"] == 0.5
    # cost_out=500e-6, cost_in=100e-6 → 500/600
    assert abs(entry["est_share_cost_out"] - 5 / 6) < 1e-12
    assert entry["est_reason"] is None


def test_modelo_sin_pricing_na_con_razon():
    entry = cs.output_share_entry("modelo-desconocido-v9", _tok(), RATES,
                                  MAPPING, 1.25)
    assert entry["share_out"] == 0.5  # el share de tokens sigue reportado
    assert entry["est_share_cost_out"] is None
    assert entry["est_reason"] == cs.NO_PRICING


def test_tokens_cero_na_con_razon():
    entry = cs.output_share_entry("claude-haiku-5.5", _tok(0, 0, 0, 0), RATES,
                                  MAPPING, 1.25)
    assert entry["share_out"] is None
    assert entry["est_share_cost_out"] is None
    assert entry["est_reason"] == cs.NO_TOKENS


def test_cache_write_usa_factor():
    # cost_in = (100 + 100*1.25)*1e-6 = 225e-6; cost_out = 100*5e-6 = 500e-6
    entry = cs.output_share_entry("claude-haiku-5.5", _tok(cr=100, cw=100),
                                  RATES, MAPPING, 1.25)
    # cost_in=100e-6, cost_cw=125e-6, cost_cr=10e-6, cost_out=500e-6
    assert abs(entry["est_share_cost_out"] - 500 / 735) < 1e-12


def test_output_share_by_model_por_mes():
    monthly = {"2026-01": {"tokens_by_model": {
        "claude-haiku-5.5": _tok(),
        "gpt-5.4": _tok(in_=300, out=100),
    }}}
    out = cs.output_share_by_model(monthly, CFG, MAPPING)
    assert out["2026-01"]["claude-haiku-5.5"]["share_out"] == 0.5
    assert out["2026-01"]["gpt-5.4"]["share_out"] == 0.25
    assert out["provenance"] == {"share_out": "reported",
                                 "est_share_cost_out": "assumed"}


# --- tier cliffs -----------------------------------------------------------

def _ses(model, peak, tokens=1000):
    return {"model": model, "peak_ctx_est": peak, "turns": 3,
            "tokens_reported": tokens}


def test_cliff_cruzado_y_no_cruzado():
    sessions = [_ses("claude-haiku-5.5", 150000),
                _ses("claude-haiku-5.5", 90000)]
    out = cs.tier_cliff_exposure(sessions, CLIFFS)
    blk = out["per_cliff"]["haiku-5.5"]
    assert blk["sessions_exposed"] == 1
    assert blk["sessions_total"] == 2
    assert blk["exposed_tokens_reported"] == 1000
    assert out["totals"]["sessions_exposed"] == 1


def test_modelo_sin_cliff_fuera_del_conteo():
    out = cs.tier_cliff_exposure([_ses("gpt-5.4", 999999)], CLIFFS)
    assert out["per_cliff"]["haiku-5.5"]["sessions_total"] == 0
    assert out["totals"]["sessions_exposed"] == 0
    assert out["totals"]["sessions_no_cliff"] == 1


def test_peak_ya_estimado_no_se_reestima():
    # el pico viene YA estimado del context_metrics (chars // cpt): el slice
    # lo usa tal cual (coffe-2h7), sin re-estimar con chars/token propio.
    out = cs.tier_cliff_exposure([_ses("claude-haiku-5.5", 100001)], CLIFFS)
    assert out["per_cliff"]["haiku-5.5"]["sessions_exposed"] == 1


def test_sesion_sin_modelo_ignorada():
    out = cs.tier_cliff_exposure([{"peak_ctx_est": 1e9}], CLIFFS)
    assert out["totals"]["sessions_no_model"] == 1
    assert out["totals"]["sessions_exposed"] == 0


# --- bloque completo -------------------------------------------------------

def test_costshape_block_contrato():
    """coffe-2h7 fixup: pricing va por inputs['fpa'] (fpa.json completo);
    config solo trae agent_behavior — así lo inyecta run_slice en producción."""
    inputs = {
        "config": {},  # producción: sin model_pricing, sin tier_cliffs
        "fpa": dict(CFG, tier_cliffs=CLIFFS),
        "mapping": MAPPING,
        "report": {"monthly": {
            "2026-01": {"tokens_by_model": {"claude-haiku-5.5": _tok()}}},
            "context_metrics": {"available": True,
                                "sessions": [_ses("claude-haiku-5.5", 150000)]}},
    }
    blk = cs.compute(inputs)
    assert blk["output_share_by_model"]["2026-01"]["claude-haiku-5.5"][
        "share_out"] == 0.5
    assert blk["tier_cliffs"]["totals"]["sessions_exposed"] == 1
    assert blk["provenance"]["share_out"] == "reported"
    assert blk["provenance"]["est_share_cost_out"] == "assumed"
    assert blk["provenance"]["tier_cliffs"] == "derived"


def test_context_metrics_no_disponible_razon_honesta():
    inputs = {"config": {}, "fpa": dict(CFG, tier_cliffs=CLIFFS),
              "mapping": MAPPING,
              "report": {"monthly": {}, "context_metrics": {
                  "available": False, "reason": "missing"}}}
    blk = cs.compute(inputs)
    assert blk["tier_cliffs"]["available"] is False
    assert blk["tier_cliffs"]["reason"] == "context_metrics_unavailable"


# --- fixup: cliffs vía inputs["fpa"] (camino de producción, run_slice) ------

def _report_ctx():
    return {"monthly": {},
            "context_metrics": {"available": True,
                                "sessions": [_ses("claude-haiku-5.5", 150000)]}}


def test_cliffs_llegan_via_fpa_no_solo_config():
    """Hallazgo del orquestador: run_slice inyecta inputs['fpa'] con
    load_fpa_config(); costshape debe leer tier_cliffs de ahí, no solo de
    config (que solo trae agent_behavior)."""
    inputs = {"config": {},  # SIN tier_cliffs ni model_pricing (producción)
              "fpa": dict(CFG, tier_cliffs=CLIFFS),
              "mapping": MAPPING,
              "report": _report_ctx()}
    blk = cs.compute(inputs)
    assert blk["tier_cliffs"]["available"] is True
    assert blk["tier_cliffs"]["totals"]["sessions_exposed"] == 1


def test_sin_cliffs_en_fpa_razon_honesta():
    """Sin cliffs ni en fpa ni en config → bloque vacío con razón honesta."""
    inputs = {"config": {}, "fpa": {}, "mapping": MAPPING,
              "report": _report_ctx()}
    blk = cs.compute(inputs)
    assert blk["tier_cliffs"]["available"] is False
    assert blk["tier_cliffs"]["reason"] == "no_tier_cliffs_in_fpa_config"


def test_fpa_sin_model_pricing_est_null_razon_sin_crash():
    """Regresión coffe-2h7 (nightly): rates_for(config, ...) con el config
    chico de agent_behavior tiraba KeyError 'model_pricing'. El pricing
    ahora sale de inputs['fpa']; si ese fpa no trae model_pricing →
    est_share_cost_out null con razón, NADA crash."""
    inputs = {"config": {}, "fpa": {"tier_cliffs": CLIFFS},  # sin pricing
              "mapping": MAPPING,
              "report": {"monthly": {
                  "2026-01": {"tokens_by_model": {"claude-haiku-5.5": _tok()}}},
                  "context_metrics": {"available": True, "sessions": []}}}
    blk = cs.compute(inputs)  # antes: KeyError
    entry = blk["output_share_by_model"]["2026-01"]["claude-haiku-5.5"]
    assert entry["share_out"] == 0.5
    assert entry["est_share_cost_out"] is None
    assert entry["est_reason"] == cs.NO_PRICING_CFG
