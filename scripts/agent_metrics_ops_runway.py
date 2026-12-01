"""Purpose: ops.runway — burn rate de créditos y runway (minutos hasta el
agotamiento de cuota) por canal de facturación y ventana (5h rolling,
semana), coffe-z31; docs/agent-ops-metrics.md §B lo define como el lead
predictor del sweep ("quota runway leads, stall minutes fires,
queue-wait-by-reason attributes").
Responsibilities: convertir los tokens de los turnos assistant de pi en
créditos con la fórmula del devpack transcrita en config/fpa.json
(quota_signatures['glm-plan'].credit_formula: credits = (input × input_mult
+ cached_input × cached_mult + output × out_mult) / 10000; multipliers
glm-5.3-flash 2.3/1.15/0.56, glm-5.3 6.9/1.7/24, glm-5.4 4.6/1.1/16 —
docs.z.ai/devpack/overview, verificados 2026-11-30), NUNCA por imputación
en dólares (el proxy viejo en $ confluía volumen de tráfico con cobertura
de plan); aplicar off_peak_factor 0.5 fuera de la ventana peak (PEAK =
Mon-Fri 14:00-18:00 Singapore UTC+8 = 03:00-07:00 ART UTC-3 — ambos
relojes de offset fijo, la ventana es equivalente en las dos columnas);
atribuir cada turno a su canal por la RUTA del harness (eventos
model_change de las sesiones pi crudas: provider zai/z-ai → lane
glm-plan plan-eligible, alineado con usage_state._TAXONOMY_PLAN_RULES;
provider openrouter → agregador PAYG sin cobertura de plan, créditos
notionales plan-equivalentes; resto → other); por ventana, burn =
créditos del tramo activo (span primer→último consumo dentro de la
ventana, mínimo 1 min) ÷ minutos; headroom = remaining del snapshot
point-in-time de quota_signatures.windows (reported — consola z.ai
2026-11-30T19:12:18Z, plan Pro: 5h 11826, semana 59826; nunca re-medido
ni imputado); runway = headroom / burn en minutos, null con razón cuando
burn=0, la ventana no registra consumo, falta el snapshot de la ventana
o el canal no tiene cobertura de plan (FPA-008: ausente con razón, nunca
número inventado). provenance por figura: reported (headroom), derived
(burn/runway), null con razón (canales sin plan). claude-cli no
participa del cálculo (sin lanes del plan → razón en coverage); omp NO
es alcanzable por este pipeline: agent_metrics_turns solo expone
load_pi_turns/load_claude_turns, no hay loader de turnos omp — se
declara en coverage con la razón y el bloque se computa desde pi.
Rationale: la decisión de compra necesita minutos hasta agotamiento, no
eventos pasados (§B). El split por canal es esencial y los modelId de pi
son ambiguos (glm-5.3-flash sirve tanto a la ruta zai directa como al
gateway opencode-zen), así que el canal sale de la ruta declarada en
model_change; el fallback por slug ('/' en el model id, p.ej.
z-ai/glm-5.3-flash — el formato que OpenRouter hostea, evidencia
coffe-z31: 61151 cr/semana openrouter-hosted NO plan-eligible vs 74827
directo plan-eligible) o por familia glm del model_mapping es
best-effort para turnos sin evento de ruta y queda marcado con razón
NO_PROVIDER_ROUTE (los forks comparten id de sesión; los eventos
(sesión, ts) se deduplican y el último archivo gana, orden
determinista). El runway es un proxy de forecast: burn/runway derived,
headroom reported del snapshot; la promo GLM-5.3-Flash (~18707
cr/semana medidos nov 2026) no se codifica porque no está publicada
como factor por token — no se imputa.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from agent_metrics_common import ROOT, _dt, _iter_jsonl  # noqa: E402
from agent_metrics_ops import run_slice  # noqa: E402
from agent_metrics_turns import (  # noqa: E402
    PI_DIR, _pi_session_id, load_claude_turns, load_pi_turns)

NO_PLAN_COVERAGE = "channel_not_plan_eligible"
NO_MULTIPLIERS = "no_credit_multipliers_for_model"
NO_HEADROOM_SNAPSHOT = "no_headroom_snapshot_for_window"
NO_CONSUMPTION = "no_consumption_in_window"
NO_FORMULA = "no_credit_formula_configured"
NO_PLAN_SIGNAL = "no_plan_signal_in_source"
NO_PROVIDER_ROUTE = "no_provider_route_event"
OMP_NOT_LOADABLE = "omp_turns_not_loadable_by_pipeline"

PI_SOURCE = "pi"
CLAUDE_SOURCE = "claude-cli"
OMP_SOURCE = "omp"

CREDIT_SCALE = 10000.0  # credits = (…) / 10000 — docs.z.ai/devpack/overview
WINDOW_MINUTES = {"5h": 300.0, "week": 7 * 24 * 60.0}
WINDOW_KEYS = ("5h", "week")
SGT = timezone(timedelta(hours=8))  # Singapore UTC+8 = ART UTC-3 (fijos)
CHANNELS = ("glm-plan", "openrouter", "other")
# (provider de model_change en sesiones pi) → canal. Alineado con
# usage_state._TAXONOMY_PLAN_RULES (('zai','pi') → glm-plan) y con la
# clasificación de agregador PAYG (openrouter: plan None).
PLAN_PROVIDERS = {"zai": "glm-plan", "z-ai": "glm-plan"}
AGGREGATOR_PROVIDERS = {"openrouter": "openrouter"}


def _as_utc(ts):
    """ts (datetime | ISO string) → datetime aware UTC; None si no parsea."""
    dt = ts if isinstance(ts, datetime) else _dt(ts)
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def is_peak(ts):
    """¿ts cae en PEAK Mon-Fri 14:00-18:00 SGT (= 03:00-07:00 ART, UTC-3)?
    Reloj SGT de offset fijo (+8); ambos relojes son fijos así que la
    comparación es exacta en las dos columnas. Fin exclusivo (18:00 SGT ya
    es off-peak). ts naive se asume UTC."""
    dt = _as_utc(ts)
    if dt is None:
        return False
    sgt = dt.astimezone(SGT)
    return sgt.weekday() < 5 and 14 <= sgt.hour < 18


def _slug(model_id):
    """Slug de un model id con prefijo de agregador: el segmento final del
    path (p.ej. 'z-ai/glm-5.3-flash' → 'glm-5.3-flash', el formato que
    OpenRouter hostea). Misma lógica que el fallback de canal."""
    return (model_id or "").rsplit("/", 1)[-1]


def credits_for_tokens(tokens, model_key, formula, ts=None):
    """Tokens {in, out, cache_read} → créditos del plan:
    (input × input_mult + cached_input × cached_mult + output × out_mult) /
    10000; fuera de la ventana peak × off_peak_factor (0.5 — el config
    manda: sin off_peak_factor en el config no hay descuento). Modelo sin
    multipliers → None (no se imputa). El cache write no participa de la
    fórmula del devpack. Nada de campos monetarios: tokens × multipliers."""
    mult = (formula or {}).get("credit_multipliers") or {}
    m = mult.get(model_key)
    if not isinstance(m, dict) and "/" in (model_key or ""):
        m = mult.get(_slug(model_key))
    if not isinstance(m, dict):
        return None
    off = (formula or {}).get("off_peak_factor", 1.0)
    credits = (tokens.get("in", 0) * m.get("input", 0)
               + tokens.get("cache_read", 0) * m.get("cached_input", 0)
               + tokens.get("out", 0) * m.get("output", 0)) / CREDIT_SCALE
    if ts is not None and not is_peak(ts):
        credits *= off
    return credits


def _provider_events(sessions_dir=None):
    """Ruta por (sesión, ts) desde los registros model_change de las
    sesiones pi crudas. agent_metrics_turns no hila provider al turno,
    así que este slice lo reconstruye con las mismas convenciones del
    loader (glob */*.jsonl, _iter_jsonl, _pi_session_id):
    {sesión: [(ts, provider)]} ordenado por ts. (sesión, ts) repetido
    entre forks → último archivo gana (orden determinista por path)."""
    base = Path(sessions_dir or PI_DIR)
    if not base.exists():
        return {}
    events = {}
    for path in sorted(base.glob("*/*.jsonl")):
        records = list(_iter_jsonl(path))
        if not records:
            continue
        sid = _pi_session_id(records) or str(path)
        for r in records:
            if r.get("type") != "model_change":
                continue
            ts = _as_utc(r.get("timestamp"))
            provider = r.get("provider")
            if ts is None or not provider:
                continue
            events.setdefault(sid, {})[ts] = provider
    return {k: sorted(v.items()) for k, v in events.items()}


def provider_at(events, ses, ts):
    """Última ruta declarada en la sesión con ts <= del turno; None si no
    hay evento previo (el canal se resuelve por fallback de slug)."""
    seq = events.get(ses or "")
    if not seq:
        return None
    t = _as_utc(ts)
    if t is None:
        return None
    found = None
    for ev_ts, provider in seq:
        if ev_ts <= t:
            found = provider
        else:
            break
    return found


def _family_for(model_id, mapping):
    for pat, family, _ver in mapping or []:
        if pat.search(model_id or ""):
            return family
    return None


def channel_for(model_id, provider, formula, mapping=None):
    """Canal de facturación del turno. Autoritativo: la RUTA del harness
    (model_change.provider: zai/z-ai → glm-plan plan-eligible; openrouter
    → agregador). Sin evento de ruta: fallback best-effort — slug con '/'
    (p.ej. z-ai/glm-5.3-flash, el formato que OpenRouter hostea) →
    openrouter; familia glm del model_mapping, o modelo con multipliers
    del plan, → glm-plan; resto → other. Devuelve (canal, fallback)."""
    if provider in PLAN_PROVIDERS:
        return PLAN_PROVIDERS[provider], False
    if provider in AGGREGATOR_PROVIDERS:
        return AGGREGATOR_PROVIDERS[provider], False
    mid = model_id or ""
    if "/" in mid:
        return "openrouter", True
    fam = _family_for(mid, mapping)
    if fam == "glm":
        return "glm-plan", True
    if mid in ((formula or {}).get("credit_multipliers") or {}):
        return "glm-plan", True
    if fam == "openrouter":
        return "openrouter", True
    return "other", True


def _multiplier_key(model_id, mapping, formula):
    """Clave en credit_multipliers: versión canónica del model_mapping si
    hay match con familia glm; si no, el model_id tal cual; ids con
    prefijo de agregador ('z-ai/glm-5.3-flash', el formato que OpenRouter
    hostea) se emparejan por slug — mismo segmento final que usa el
    fallback de canal; None si no hay multipliers (turno no convertible —
    no se imputa)."""
    mid = model_id or ""
    mult = (formula or {}).get("credit_multipliers") or {}
    for pat, family, ver in mapping or []:
        if pat.search(mid):
            if family == "glm" and ver in mult:
                return ver
            break
    if mid in mult:
        return mid
    # coffe-z31: el prefijo del agregador no cambia la fórmula; el match
    # va por slug (coffe-z31: openrouter hostea glm-5.3-flash → 61151
    # créditos/semana, no 0).
    slug = _slug(mid)
    return slug if slug != mid and slug in mult else None


def _consumption_points(turns, formula, mapping, events):
    """Turnos assistant de pi → (puntos por canal, contadores por canal).
    punto = (ts, créditos) para turnos con créditos > 0 computables; los
    turnos sin consumo (usage vacío) no estiran el tramo activo. Los
    turnos de modelo sin multipliers con tokens > 0 se cuentan en
    turns_skipped (nunca imputados). claude-cli no entra (sin lanes del
    plan → razón en coverage)."""
    points = {c: [] for c in CHANNELS}
    counts = {c: {"turns_total": 0, "turns_credits": 0, "turns_skipped": 0,
                  "fallback": False} for c in CHANNELS}
    for t in turns:
        if t.get("role") != "assistant":
            continue
        model = t.get("model")
        ses = t.get("ses")
        # load_pi_turns puede traer ses como dict {"source": "pi",
        # "project": …, "session_id": …}; provider_at indexa por id.
        sid = ses.get("session_id") if isinstance(ses, dict) else ses
        provider = provider_at(events, sid, t.get("ts"))
        channel, fallback = channel_for(model, provider, formula, mapping)
        cell = counts[channel]
        cell["turns_total"] += 1
        cell["fallback"] = cell["fallback"] or fallback
        tokens = t.get("usage") or {}
        ts = _as_utc(t.get("ts"))
        key = _multiplier_key(model, mapping, formula)
        credits = (credits_for_tokens(tokens, key, formula, ts)
                   if key is not None else None)
        if credits is None:
            if any(tokens.values()):
                cell["turns_skipped"] += 1
            continue
        if credits > 0 and ts is not None:
            points[channel].append((ts, credits))
            cell["turns_credits"] += 1
    return points, counts


def _window_figures(points, window_end, window_len_min):
    """burn = créditos dentro de la ventana ÷ minutos del tramo activo
    (primer→último consumo en la ventana, mínimo 1 min). Sin consumo →
    burn 0.0 (cero verdadero) con razón NO_CONSUMPTION y runway n/a con
    razón (FPA-008: el número inventado sería el runway, no el burn).
    Devuelve (burn, elapsed_min, credits_in_window, reason)."""
    if window_end is None:
        return 0.0, None, 0.0, NO_CONSUMPTION
    start = window_end - timedelta(minutes=window_len_min)
    pts = sorted((ts, c) for ts, c in points if ts > start)
    if not pts:
        return 0.0, None, 0.0, NO_CONSUMPTION
    total = sum(c for _ts, c in pts)
    span_min = (pts[-1][0] - pts[0][0]).total_seconds() / 60.0
    elapsed = max(1.0, span_min)
    return total / elapsed, elapsed, total, None


def _window_entry(points, window_key, headroom_spec, window_end,
                  headroom_reason):
    """Figuras de una ventana: burn derived; headroom reported desde el
    snapshot (nunca re-medido); runway = headroom / burn si hay ambos y
    burn > 0, null con razón si no."""
    burn, elapsed, total, reason = _window_figures(
        points, window_end, WINDOW_MINUTES[window_key])
    entry = {
        "burn_credits_per_min": burn,
        "credits_in_window": total,
        "elapsed_active_minutes": elapsed,
        "headroom_remaining": None,
        "runway_minutes": None,
        "provenance": {"burn": "derived", "headroom": None, "runway": None},
        "reason": reason,
    }
    if not (isinstance(headroom_spec, dict)
            and headroom_spec.get("provenance") == "reported"
            and isinstance(headroom_spec.get("remaining"), (int, float))):
        # snapshot ausente o no reported → headroom n/a con razón, nunca 0
        if entry["reason"] is None:
            entry["reason"] = headroom_reason
        return entry
    headroom = float(headroom_spec["remaining"])
    entry["headroom_remaining"] = headroom
    entry["provenance"]["headroom"] = "reported"
    entry["snapshot_at"] = headroom_spec.get("snapshot_at")
    if burn > 0.0:
        entry["runway_minutes"] = headroom / burn
        entry["provenance"]["runway"] = "derived"
    # burn == 0 → runway null; reason ya trae NO_CONSUMPTION
    return entry


def _channel_entry(points, counts, channel, lane_windows, window_end):
    """Bloque por canal: ventanas 5h/semana + contadores + razón honesta.
    glm-plan: headroom desde el snapshot de la lane; openrouter/other:
    sin cobertura de plan → headroom/runway n/a con razón (el burn sigue
    derived: créditos notionales plan-equivalentes)."""
    plan_lane = channel == "glm-plan"
    # El snapshot de la lane (headroom del plan glm) solo alimenta su
    # canal plan-eligible: openrouter/other → headroom/runway n/a con
    # razón NO_PLAN_COVERAGE (FPA-008: ausente con razón, nunca
    # prestado). Y en la lane, ventana sin snapshot → razón
    # NO_HEADROOM_SNAPSHOT (headroom ausente con razón, nunca 0).
    hr_reason = NO_HEADROOM_SNAPSHOT if plan_lane else NO_PLAN_COVERAGE
    lane_windows_spec = lane_windows if plan_lane else {}
    windows = {}
    for win in WINDOW_KEYS:
        entry = _window_entry(points[channel], win,
                              lane_windows_spec.get(win),
                              window_end, hr_reason)
        # coffe-9of8: canal con créditos computables (turns_credits > 0)
        # pero ventana sin consumo → la verdad de la ventana manda
        # (NO_CONSUMPTION); NO_MULTIPLIERS solo cuando NINGÚN turno del
        # canal computa créditos (todos skipped por multipliers ausentes).
        if entry["reason"] == NO_CONSUMPTION \
                and counts[channel]["turns_credits"] == 0 \
                and counts[channel]["turns_skipped"] > 0:
            entry["reason"] = NO_MULTIPLIERS
        windows[win] = entry
    if plan_lane:
        reason = None
    elif channel == "other":
        reason = NO_PLAN_COVERAGE
    else:
        reason = NO_PROVIDER_ROUTE if counts[channel]["fallback"] else None
    return {
        "turns_total": counts[channel]["turns_total"],
        "turns_credits": counts[channel]["turns_credits"],
        "turns_skipped": counts[channel]["turns_skipped"],
        "reason": reason,
        "windows": windows,
    }


def runway_block(turns_by_source, quota_signatures, mapping=None,
                 providers=None):
    """ops.runway: channels/windows — burn_credits_per_min,
    headroom_remaining, runway_minutes, provenance, reason — más coverage
    por fuente. `turns_by_source` es {'pi': [...], 'claude-cli': [...]}.
    providers = {sesión: [(ts, provider)]} (rutas de model_change); None →
    re-lee las sesiones pi crudas."""
    formula = ((quota_signatures or {}).get("glm-plan") or {}).get(
        "credit_formula")
    pi_turns = turns_by_source.get(PI_SOURCE) or []
    assistants = [t for t in pi_turns if t.get("role") == "assistant"]
    if formula:
        if providers is None:
            providers = _provider_events()
        points, counts = _consumption_points(pi_turns, formula, mapping,
                                             providers)
        ts_list = [t2 for t2 in (_as_utc(t.get("ts")) for t in assistants)
                   if t2 is not None]
        window_end = max(ts_list) if ts_list else None
        lane_windows = ((quota_signatures or {}).get("glm-plan") or {}).get(
            "windows") or {}
        channels = {}
        for channel in CHANNELS:
            channels[channel] = _channel_entry(points, counts, channel,
                                               lane_windows, window_end)
        pi_with_credits = sum(ch["turns_credits"] for ch in channels.values())
        provenance = {"burn_credits_per_min": "derived",
                      "headroom_remaining": "reported",
                      "runway_minutes": "derived"}
        top_reason = None
    else:
        channels = {}
        pi_with_credits = 0
        provenance = {}
        top_reason = NO_FORMULA
    examined = len(assistants)
    pi_pct = round(100.0 * pi_with_credits / examined, 1) if examined else 0.0
    coverage = [
        {"source": PI_SOURCE, "coverage_pct": pi_pct,
         "reason": None if pi_pct else (top_reason or NO_MULTIPLIERS)},
        {"source": CLAUDE_SOURCE, "coverage_pct": 0.0,
         "reason": NO_PLAN_SIGNAL},
        {"source": OMP_SOURCE, "coverage_pct": 0.0,
         "reason": OMP_NOT_LOADABLE},
    ]
    return {
        "channels": channels,
        "provenance": provenance,
        "coverage": coverage,
        "reason": top_reason,
    }


def compute(inputs):
    """Contrato run_slice (como agent_metrics_ops_quota.compute): turnos
    por fuente desde inputs_extra['turns'] o loaders propios; el
    credit_formula viene de inputs['quota_signatures'] — el fpa.json
    COMPLETO que main pasa explícito (o inputs['root'] / 'config' /
    'fpa.json' si falta) — nunca de inputs['config'], el bloque
    agent_behavior de run_slice. mapping compilado de inputs['mapping']
    (fallback de canal + clave canónica de multipliers); rutas provider
    desde inputs['providers'] o re-leyendo las sesiones pi crudas."""
    turns_by_source = inputs.get("turns")
    if turns_by_source is None:
        pi_turns, _ = load_pi_turns()
        claude_turns, _ = load_claude_turns()
        turns_by_source = {PI_SOURCE: pi_turns, CLAUDE_SOURCE: claude_turns}
    sigs = inputs.get("quota_signatures")
    if sigs is None:
        root = inputs.get("root")
        if root is None:
            return runway_block(turns_by_source, None,
                                mapping=inputs.get("mapping"),
                                providers=inputs.get("providers"))
        config = json.loads((Path(root) / "config" / "fpa.json")
                            .read_text(encoding="utf-8"))
        sigs = config.get("quota_signatures")
    return runway_block(turns_by_source, sigs,
                        mapping=inputs.get("mapping"),
                        providers=inputs.get("providers"))


def main(argv=None):
    pi_turns, _ = load_pi_turns()
    claude_turns, _ = load_claude_turns()
    config = json.loads((ROOT / "config" / "fpa.json").read_text(
        encoding="utf-8"))
    _doc, block = run_slice("runway", compute, inputs_extra={
        "turns": {PI_SOURCE: pi_turns, CLAUDE_SOURCE: claude_turns},
        "quota_signatures": config.get("quota_signatures"),
        "providers": _provider_events()})
    parts = []
    for channel in sorted(block["channels"]):
        for win in WINDOW_KEYS:
            w = (block["channels"][channel]["windows"].get(win) or {})
            parts.append(f"{channel}/{win}: "
                         f"burn={w.get('burn_credits_per_min')} cr/min "
                         f"runway={w.get('runway_minutes')} min "
                         f"({w.get('reason') or 'ok'})")
    print("ops.runway: " + "; ".join(parts))
    return 0


def render_section(ops):
    """Sección HTML server-side del dashboard (sin JS), misma forma que
    el slice quota (agent_metrics_ops_quota.py)."""
    block = (ops or {}).get("runway")
    if block is None:
        return ('<section class="block"><h2>ops: runway</h2>'
                '<p class="reason">n/a: bloque ops.runway ausente '
                '(correr scripts/agent_metrics_ops_runway.py).</p></section>')
    rows = []
    for channel, entry in sorted((block.get("channels") or {}).items()):
        for win, w in sorted((entry.get("windows") or {}).items()):
            reason = w.get("reason")
            if reason:
                cell = f"n/a: {escape(reason)}"
            elif w.get("runway_minutes") is None:
                cell = (f"burn {w.get('burn_credits_per_min'):.4f} cr/min; "
                        "runway n/a")
            else:
                cell = (f"burn {w.get('burn_credits_per_min'):.4f} cr/min, "
                        f"headroom {w.get('headroom_remaining')}, "
                        f"runway {w.get('runway_minutes'):.0f} min "
                        f"({escape((w.get('provenance') or {}).get('runway')
                                   or '')})")
            rows.append(f"<tr><td>{escape(channel)}</td>"
                        f"<td>{escape(win)}</td><td>{cell}</td></tr>")
    body = "\n".join(rows)
    cov = "; ".join(
        f"{escape(c['source'])} {c['coverage_pct']}%"
        + (f" ({escape(c['reason'])})" if c.get("reason") else "")
        for c in block.get("coverage") or [])
    return ('<section class="block"><h2>Runway de cuota (ops.runway)</h2>'
            '<p class="reason">Créditos = tokens × multipliers del devpack '
            '(config/fpa.json — NUNCA imputación en dólares); headroom del '
            'snapshot point-in-time (reported); burn/runway derivados; '
            'canales sin cobertura de plan → n/a con razón (FPA-008).</p>'
            '<table><thead><tr><th>Canal</th><th>Ventana</th>'
            '<th>Runway</th></tr></thead>'
            f"<tbody>\n{body or '<tr><td colspan=\"3\">—</td></tr>'}"
            "\n    </tbody></table>"
            f'<p class="reason">Coverage: {cov}. omp no es alcanzable por '
            'este pipeline (agent_metrics_turns no expone loader de turnos '
            'omp) — se declara con razón en coverage.</p></section>')


if __name__ == "__main__":
    sys.exit(main())
