"""Purpose: ops.nightlane — per-lane quota headroom para la ventana nocturna
fija (23:00–07:00 ART, UTC-3) + stall cost cuando la cuota binda en esa
ventana (coffe-pv1k, P2). El peak de DeepSeek ES la noche AR: mover volumen
nocturno a lanes no-DeepSeek necesita saber (a) cuántos créditos del plan
GLM alcanzan en la ventana (lógica runway de agent_metrics_ops_runway.py
reusada: credits_5h del tier vigente × cobertura de la ventana, con el
off_peak_factor que hace rendir cada crédito ×2 fuera del peak SGT) y (b)
cuánto cuesta NO moverlo: cada evento de ops.quota_events dentro de la
ventana nocturna es un agente bloqueado — minutos humanos quemados con la
convención del dossier (~6 min por intervención/bloqueo).
Responsibilities: computar headroom por lane DESDE config/fpa.json
(quota_signatures[lane].credit_formula.plan_tiers + off_peak_factor — nada
hardcode ni re-medido); filtrar los eventos de ops.quota_events (block ya
derivado por scripts/agent_metrics_ops_quota.py) a la ventana nocturna y
estimar stall minutes; exponer accepted_per_human_minute(before, after)
como FUNCIÓN PURA testeada con fixtures para la comparación before/after
del item 4 del ticket — SIN claim sobre data real.
Alcance declarado (coffe-pv1k, NO cubierto acá): (1) la regla de routing
nocturno vive en el runner EXTERNO al repo (orquestador de la flota omp —
no hay config de routing en coffee; el orquestador lo reporta como
blocked-external); (4) la medición before/after de accepted-per-human-minute
requiere night runs reales post-deploy — el comparador queda listo como
función pura, sin datos.
Rationale: la noche AR es la ventana de mayor volumen y el momento donde la
cuota 5h del GLM plan menos compite con el día; headroom nocturno + stall
cost cuantifican la decisión de mover lanes antes de tocar el runner.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from agent_metrics_common import ROOT, _dt  # noqa: E402
from agent_metrics_ops import run_slice  # noqa: E402

# Ventana nocturna fija del ticket (coffe-pv1k): 23:00–07:00 ART.
ART = timezone(timedelta(hours=-3))
NIGHT_START = 23  # hora ART inclusiva
NIGHT_END = 7     # hora ART exclusiva (07:00 ya es diurno)
NIGHT_MINUTES = 480.0
# Ventana rolling 5h del GLM Coding Plan (runway WINDOW_MINUTES["5h"]).
PLAN_WINDOW_MINUTES = 300.0
# Convención del dossier: ~6 min humanos por intervención; un evento de
# quota bloquea al agente → se cobra como minutos de espera.
STALL_MINUTES_PER_EVENT = 6.0

# Razones null-con-razón (FPA-008: ausente con razón, nunca número inventado)
NO_TIER = "no_plan_tier_in_formula"
NO_CREDIT_FORMULA = "no_credit_formula_configured"
NO_NIGHT_EVENTS = "no_night_quota_events"
NO_QUOTA_EVENTS_BLOCK = "no_quota_events_block"
NO_HUMAN_MINUTES = "no_human_minutes_in_input"

COVERAGE_SOURCE = "pi"  # quota_events deriva de turnos pi (slice quota)


def is_night(ts):
    """¿ts cae en la ventana nocturna 23:00–07:00 ART (UTC-3)? Reloj de
    offset fijo; wrap de medianoche; fin exclusivo. ts naive se asume UTC.
    No-parseable → False (fuera, explícito)."""
    dt = ts if isinstance(ts, datetime) else _dt(ts)
    if dt is None:
        return False
    if not dt.tzinfo:
        dt = dt.replace(tzinfo=timezone.utc)
    return _night_hour(dt.astimezone(ART).hour)


def _night_hour(hour):
    """Hora ART 0..23 ∈ [23,24) ∪ [0,7)?"""
    return hour >= NIGHT_START or hour < NIGHT_END


def night_headroom(formula, tier, night_minutes=NIGHT_MINUTES):
    """Headroom de créditos para la ventana nocturna, lógica runway:
    credits_5h del tier × cobertura de la ventana (ventanas 5h completas +
    fracción) = créditos nominales; fuera del peak SGT el off_peak_factor
    (0.5) aplica al consumo, así que cada crédito rinde ×1/factor →
    credits_effective. Tier ausente → null con razón (NO_TIER)."""
    tier_cfg = (formula or {}).get("plan_tiers") or {}
    spec = tier_cfg.get(tier) if isinstance(tier_cfg, dict) else None
    credits_5h = (spec or {}).get("credits_5h")
    if not credits_5h:
        return {"credits_nominal": None, "credits_effective": None,
                "windows_full": None, "fractional": None,
                "off_peak_factor": None, "provenance": None,
                "reason": NO_TIER}
    factor = (formula or {}).get("off_peak_factor") or 1.0
    full = int(night_minutes // PLAN_WINDOW_MINUTES)
    frac = (night_minutes % PLAN_WINDOW_MINUTES) / PLAN_WINDOW_MINUTES
    nominal = float(credits_5h) * (full + frac)
    return {"credits_nominal": nominal,
            "credits_effective": nominal / factor,
            "windows_full": full,
            "fractional": frac,
            "off_peak_factor": factor,
            "provenance": "derived",
            "reason": None}


def night_stall_cost(quota_events,
                     stall_minutes_per_event=STALL_MINUTES_PER_EVENT):
    """Stall cost nocturno desde ops.quota_events: eventos con ts en la
    ventana 23:00–07:00 ART × minutos humanos por bloqueo (convención del
    dossier). Cada evento nocturno = agente bloqueado esperando ventana/
    reset — los minutos se ESTIMAN, no se miden (los logs no exponen la
    duración del bloqueo)."""
    events = quota_events or []
    night = [e for e in events if is_night(e.get("ts"))]
    by_lane = {}
    for e in night:
        lane = e.get("lane") or e.get("provider") or "unknown"
        by_lane[lane] = by_lane.get(lane, 0) + 1
    return {"events_night": len(night),
            "events_total": len(events),
            "by_lane": by_lane,
            "stall_minutes_per_event": stall_minutes_per_event,
            "stall_minutes_estimated":
                len(night) * stall_minutes_per_event,
            "provenance": "estimated",
            "reason": None if night else NO_NIGHT_EVENTS}


def accepted_per_human_minute(before, after):
    """Comparador before/after del item 4 (coffe-pv1k) — FUNCIÓN PURA,
    fixtures only: cada lado es {'accepted': int, 'human_minutes': num};
    ratio = (accepted/human_min)_after ÷ (accepted/human_min)_before.
    human_minutes <= 0 → ratio null con razón (NO_HUMAN_MINUTES). SIN claim
    sobre data real: la medición exige night runs reales post-deploy (fuera
    de alcance hoy)."""
    def rate(side):
        hm = float(side.get("human_minutes") or 0.0)
        return float(side.get("accepted") or 0) / hm if hm > 0 else None

    rate_before = rate(before)
    rate_after = rate(after)
    ratio = (rate_after / rate_before
             if rate_before and rate_after else None)
    return {"rate_before": rate_before, "rate_after": rate_after,
            "ratio": ratio,
            "reason": None if ratio is not None else NO_HUMAN_MINUTES}


def compute_block(quota_events, quota_signatures, tier="pro",
                  night_minutes=NIGHT_MINUTES):
    """Bloque ops.nightlane: headroom por lane (lanes con credit_formula
    en quota_signatures; resto null-con-razón), stall cost nocturno desde
    los eventos del slice ops.quota_events, provenance y coverage."""
    events = (quota_events or {}).get("events") \
        if isinstance(quota_events, dict) else quota_events
    if events is None:
        stall = {"events_night": 0, "events_total": 0, "by_lane": {},
                 "stall_minutes_per_event": STALL_MINUTES_PER_EVENT,
                 "stall_minutes_estimated": 0.0,
                 "provenance": None, "reason": NO_QUOTA_EVENTS_BLOCK}
        coverage_pct = None
        coverage_reason = NO_QUOTA_EVENTS_BLOCK
    else:
        stall = night_stall_cost(events)
        coverage_pct = 100.0
        coverage_reason = None

    sigs = quota_signatures or {}
    lanes = sorted(k for k in sigs
                   if not str(k).startswith("$") and isinstance(sigs[k], dict))
    headroom = {}
    for lane in lanes:
        formula = sigs[lane].get("credit_formula")
        if not isinstance(formula, dict):
            headroom[lane] = {"credits_nominal": None,
                              "credits_effective": None,
                              "windows_full": None, "fractional": None,
                              "off_peak_factor": None, "provenance": None,
                              "reason": NO_CREDIT_FORMULA}
            continue
        headroom[lane] = night_headroom(formula, tier, night_minutes)

    return {
        "window": {"start": f"{NIGHT_START:02d}:00",
                   "end": f"{NIGHT_END:02d}:00",
                   "tz": "ART (UTC-3)", "minutes": night_minutes},
        "headroom_by_lane": headroom,
        "stall": stall,
        "provenance": {"nightlane": "derived"},
        "coverage": [{"source": COVERAGE_SOURCE,
                      "coverage_pct": coverage_pct,
                      "reason": coverage_reason}],
    }


def _load_fpa():
    return json.loads((ROOT / "config" / "fpa.json").read_text(
        encoding="utf-8"))


def compute(inputs):
    """Contrato run_slice: eventos de cuota desde
    inputs['doc']['ops']['quota_events'] (block derivado por el slice
    quota, que corre antes en el loop nocturno); quota_signatures desde
    inputs['root']/'config'/'fpa.json' COMPLETO (convención de
    agent_metrics_ops_quota — inputs['config'] es el bloque agent_behavior
    y no trae quota_signatures)."""
    doc = inputs.get("doc") or {}
    quota_events = (doc.get("ops") or {}).get("quota_events")
    sigs = (_load_fpa().get("quota_signatures") if inputs.get("root")
            else None) or {}
    return compute_block(quota_events, sigs)


def main(argv=None):
    _doc, block = run_slice("nightlane", compute)
    stall = block["stall"]
    print(f"ops.nightlane: lanes={len(block['headroom_by_lane'])} "
          f"eventos_nocturnos={stall['events_night']} "
          f"stall_min={stall['stall_minutes_estimated']}")
    return 0


def render_section(ops):
    """Sección HTML server-side del dashboard (sin JS)."""
    block = (ops or {}).get("nightlane")
    if not block:
        return ('<section class="block"><h2>ops: nightlane</h2>'
                '<p class="reason">n/a: bloque ops.nightlane ausente '
                '(slice no corrido).</p></section>')
    lanes = ", ".join(
        f"{lane}: {h['credits_effective'] if h['credits_nominal'] is not None else h['reason']} cr efectivos"
        for lane, h in block["headroom_by_lane"].items())
    stall = block["stall"]
    return (f'<section class="block"><h2>ops: nightlane (23:00–07:00 ART, '
            f'coffe-pv1k)</h2><p>Headroom nocturno — {lanes}</p>'
            f'<p>Stall nocturno: {stall["events_night"]} eventos → '
            f'~{stall["stall_minutes_estimated"]} min humanos '
            f'({stall["reason"] or "estimated"}).</p></section>')


if __name__ == "__main__":
    sys.exit(main())
