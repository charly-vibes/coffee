"""Purpose: ops.subscription — utilización de suscripción (epic coffe-a5v,
hijo coffe-9fp): coste notional por período de suscripción vs la cuota mensual
reportada en config/fpa.json, sin inventar cifras.

Responsibilities: leer el bloque `subscriptions` de config/fpa.json (lista de
{source, label, monthly_fee, start, end} con start/end 'YYYY-MM-DD' o null;
también acepta el formato dict {source: [períodos]} que usa hoy el repo),
imputar coste notional por período sumando session_spend.cost_effective de
data/usage_report_v3.json filtrando por source y por day ∈ [start, end]
(cuando el período tiene límites), calcular utilization = cost_imputed /
monthly_fee y headroom_daily = max(0, fee − cost_imputed) / días del período,
y listar modelos de session_spend cuya familia (model_mapping) no cae en
ninguna suscripción configurada. Lane notional; provenance {subscription:
'derived'}; coverage = % de días del período con gasto reportado.

coffe-9of8 (lane qwen-token-plan-individual): las entradas con bloque
`credits` son lanes NOTIONALES de créditos — la utilización correcta sería
créditos consumidos (tokens × rate de crédito × night_factor por hora UTC+8)
/ cuota mensual de créditos, pero el pipeline no expone rates por turno ni
hora de consumo, así que utilization es n/a con razón
(no_per_token_credit_rates) y NUNCA se imputa en dólares; night_factor()
expone el factor por (modelo, hora de Pekín) para cuando eso llegue.

Rationale: la decisión "¿renuevo la suscripción o pago por token?" necesita
comparar el coste notional imputado contra la cuota real; el coste ya está
reportado por sesión en usage_report_v3.json, así que no se vuelve a estimar.
Fee 0 o ausente → utilization null con razón (nunca 0-as-missing), igual que
el resto de los slices del epic.

Corrida: `python3 scripts/agent_metrics_ops_subscription.py` después del
tracker; mergea ops.subscription y valida contra el schema.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from agent_metrics_common import ROOT  # noqa: E402
from agent_metrics_ops import compile_mapping, provider_for, run_slice  # noqa: E402

USAGE_REPORT = ROOT / "data" / "usage_report_v3.json"
NO_CONFIG_REASON = "no_subscription_config"
NO_MODEL_REASON = "no_subscription_for_model"
NO_FEE_REASON = "no_monthly_fee"
NO_BOUNDS_REASON = "no_period_bounds"
# coffe-nk7a: tramo de una fuente trackeada que ningún período del calendario
# cubre. El compute solo ve config + session_spend (NO el ledger), así que la
# razón declara solo lo verificable aquí; el cruce contra
# charges_real_by_month vive en la reconciliación (tests + docs).
NO_PERIOD_REASON = "no_period_in_calendar"
# coffe-9of8: lane de créditos (qwen-token-plan-individual). El pipeline no
# expone rates de crédito por turno ni hora de consumo por sesión, así que la
# utilización crediticia no es computable: n/a honesto, NUNCA proxy en dólares.
NO_CREDIT_RATES_REASON = "no_per_token_credit_rates"
# coffe-suvp: período del grant — "monthly" o "YYYY-MM".
_YYYY_MM = re.compile(r"^[0-9]{4}-[0-9]{2}$")


# ----------------------------------------------------------------------
# Config: bloque subscriptions
# ----------------------------------------------------------------------

def _normalize_credit_grant(entry, source):
    """coffe-suvp: credit_grant opcional {amount, provider, period} — grant
    prepagado de créditos API que la suscripción otorga por ciclo (ChatGPT
    Pro 100/200/500 → $100/$200/$500/mes; Claude Max/Ultra $100/$200/mo).
    Paridad 1:1 (sin descuento), expira al fin del ciclo, sin rollover.
    Malformado → None con warning loud (patrón del repo: stderr)."""
    g = entry.get("credit_grant")
    if g is None:
        return None
    ok = (isinstance(g, dict)
          and isinstance(g.get("amount"), (int, float))
          and not isinstance(g.get("amount"), bool)
          and g["amount"] >= 0
          and isinstance(g.get("provider"), str)
          and isinstance(g.get("period"), str)
          and (g["period"] == "monthly" or _YYYY_MM.match(g["period"])))
    if not ok:
        print(f"subscription[{source}]: credit_grant malformado "
              f"(se ignora): {g!r}", file=sys.stderr)
        return None
    return {"amount": float(g["amount"]), "provider": g["provider"],
            "period": g["period"]}


def _normalize_entry(source, entry):
    return {
        "source": entry.get("source") or source,
        # coffe-9ev: alcance opcional por familia del model_mapping — las
        # sesiones del plan pueden fluir por una fuente compartida (GLM vía
        # pi junto a deepseek), así que el filtro por source solo no alcanza.
        "provider": entry.get("provider"),
        "label": entry.get("label") or "",
        "monthly_fee": entry.get("monthly_fee"),
        "start": entry.get("start"),
        "end": entry.get("end"),
        # coffe-9of8: datos del lane notional de créditos (transcripción de la
        # config; night_factors/ventana se consumen vía night_factor()).
        "credits": entry.get("credits"),
        "promo": entry.get("promo"),
        # coffe-suvp: grant prepagado de créditos API (None si ausente o
        # malformado — malformado avisa por stderr).
        "credit_grant": _normalize_credit_grant(entry, entry.get("source") or source),
    }


def subscription_periods(config):
    """Bloque `subscriptions` de config → lista normalizada de períodos.

    Acepta dict {source: [entry, ...]} (formato actual del repo) o lista de
    {source, label, monthly_fee, start, end}. Absente/inválido → []."""
    raw = config.get("subscriptions")
    if not raw:
        return []
    if isinstance(raw, dict):
        # coffe-bi07: claves $ (p.ej. $comment) son metadata, no tools.
        return [_normalize_entry(source, e)
                for source, entries in raw.items()
                if not source.startswith("$")
                for e in (entries or [])]
    if isinstance(raw, list):
        return [_normalize_entry(e.get("source"), e) for e in raw]
    return []


def _in_period(day, start, end):
    if start and day < start:
        return False
    if end and day > end:
        return False
    return True


def _days_in_period(period):
    """Días del período (inclusivos) o None si faltan límites."""
    if not (period["start"] and period["end"]):
        return None
    d0 = date.fromisoformat(period["start"])
    d1 = date.fromisoformat(period["end"])
    if d1 < d0:
        return None
    return (d1 - d0).days + 1


# ----------------------------------------------------------------------
# Cómputo del slice
# ----------------------------------------------------------------------

def night_factor(model, hour, lane):
    """coffe-9of8: factor notional de créditos por hora de consumo.

    `hour` es la hora local de Pekín (UTC+8, 0–23) del turno; `lane` es un
    período normalizado con bloque `credits`. Dentro de la ventana nocturna
    (22:00–08:00 UTC+8, cruza medianoche) devuelve el factor del modelo
    (qwen3.8-max/flash 0.4, deepseek-v4.* listados 0.5); fuera, 1.0. Modelos
    sin factor listado → 1.0. Los datos vienen de la config ($comment de
    fpa.json): docs.qwencloud.com/token-plan/personal/token-plan-personal-overview,
    ventana en hora de Pekín (11:00–21:00 ART).
    """
    credits = (lane or {}).get("credits") or {}
    window = credits.get("night_window") or {}
    w_start = int(str(window.get("start", "22:00")).split(":")[0])
    w_end = int(str(window.get("end", "08:00")).split(":")[0])
    in_window = ((w_start <= hour < w_end) if w_start < w_end
                 else (hour >= w_start or hour < w_end))
    if not in_window:
        return 1.0
    return (credits.get("night_factors") or {}).get(model, 1.0)


def _spend_days(rows, source):
    return {r["day"] for r in rows if r.get("source") == source and r.get("day")}


def compute_subscription(spend, config, mapping):
    """Slice ops.subscription completo desde session_spend + config."""
    periods_cfg = subscription_periods(config)
    models = sorted({r.get("model") or "(sin modelo)" for r in spend})
    out = {"periods": [], "models_without_period": [], "provenance": {},
           "coverage": []}

    if not periods_cfg:
        # Sin config: ningún período, y todos los modelos quedan sin período.
        out["models_without_period"] = [{"model": m, "reason": NO_CONFIG_REASON}
                                        for m in models]
        out["provenance"] = {"subscription": "derived"}
        out["coverage"] = [{"source": "subscription", "coverage_pct": 0.0,
                            "reason": NO_CONFIG_REASON}]
        return out

    covered_sources = {p["source"] for p in periods_cfg}
    covered_families = {p["provider"] for p in periods_cfg if p.get("provider")}
    out["models_without_period"] = [
        {"model": m, "reason": NO_MODEL_REASON}
        for m in models
        if provider_for(m, mapping) not in covered_sources
        and provider_for(m, mapping) not in covered_families
    ]
    out["provenance"] = {"subscription": "derived"}

    for period in periods_cfg:
        if period.get("credits"):
            # coffe-9of8: lane notional de créditos (qwen-token-plan-
            # individual, source-scoped). La utilización correcta sería
            # créditos consumidos (tokens × rate de crédito del modelo ×
            # night_factor(model, hora)) / cuota mensual de créditos — PERO el
            # pipeline no expone rates de crédito por turno ni hora de consumo
            # por sesión (session_spend solo trae day/model/cost_effective, un
            # agregado en dólares de precio PAYG). Imputar utilization en
            # dólares confluenciaría precio de API real con plan notional — el
            # defecto que este ticket corrige — así que queda n/a con razón.
            # LO COMPUTABLE: que las sesiones del source caen en el período,
            # y el night_factor por (modelo, hora) vía night_factor() cuando
            # se disponga de la hora. Semántica de shadow-price intacta: este
            # lane no toca cost_effective ni el resto de los períodos.
            rows = [r for r in spend
                    if r.get("source") == period["source"]
                    and _in_period(r.get("day") or "", period["start"], period["end"])]
            period_out = {
                "source": period["source"],
                "label": period["label"],
                "start": period["start"],
                "end": period["end"],
                "monthly_fee": period["monthly_fee"],
                "pricing": "credits_notional",
                "promo": bool(period.get("promo")),
                "sessions_in_period": len(rows),
                "cost_imputed": None,
                "utilization": None,
                "headroom_daily": None,
                "reason": NO_CREDIT_RATES_REASON,
            }
            out["periods"].append(period_out)
            days = _days_in_period(period)
            if days:
                covered = sum(1 for d in _spend_days(spend, period["source"])
                              if _in_period(d, period["start"], period["end"]))
                out["coverage"].append({"source": f"{period['source']} {period['label']}",
                                        "coverage_pct": round(100.0 * covered / days, 1),
                                        "reason": None})
            else:
                out["coverage"].append({"source": f"{period['source']} {period['label']}",
                                        "coverage_pct": 0.0, "reason": NO_BOUNDS_REASON})
            continue
        provider = period.get("provider")
        if provider:
            # coffe-9ev: filtro por familia del model_mapping (la fuente de
            # sesión es irrelevante para el plan).
            rows = [r for r in spend
                    if provider_for(r.get("model") or "", mapping) == provider
                    and _in_period(r.get("day") or "", period["start"], period["end"])]
        else:
            rows = [r for r in spend
                    if r.get("source") == period["source"]
                    and _in_period(r.get("day") or "", period["start"], period["end"])]
        cost = round(sum(r["cost_effective"] for r in rows
                         if r.get("cost_effective") is not None), 2)
        fee = period["monthly_fee"]
        # coffe-suvp: grant de créditos prepagados del ciclo (paridad 1:1,
        # expira al fin del ciclo → no cubre más que el costo del período;
        # no rollover). No reemplaza utilization/shadow-price base: agrega
        # net_cost y utilization_net al lado. Provenance config-only.
        grant = period.get("credit_grant")
        grant_out = None
        net_cost = None
        utilization_net = None
        if grant is not None:
            amount_usable = min(grant["amount"], cost)
            grant_out = dict(grant)
            net_cost = round(max(0.0, cost - amount_usable), 2)
        else:
            # coffe-bi07: razón explícita en vez de un '—' mudo — los grants
            # son regla nov-2026, no retroactiva.
            grant_reason = ("sin grant: reglas desde nov-2026"
                            if (period["start"] or "") < "2026-11-01"
                            else "sin grant configurado")
        period_out = {
            "source": period["source"],
            "label": period["label"],
            "start": period["start"],
            "end": period["end"],
            "monthly_fee": fee if isinstance(fee, (int, float)) and fee >= 0 else 0.0,
            "cost_imputed": cost,
            "utilization": None,
            "headroom_daily": None,
        }
        if grant_out is not None:
            period_out["credit_grant"] = grant_out
            period_out["grant_provenance"] = "assumed (config)"
            period_out["net_cost"] = net_cost
        else:
            period_out["grant_reason"] = grant_reason
        reasons = []
        if isinstance(fee, (int, float)) and fee > 0:
            period_out["utilization"] = round(cost / fee, 4)
            if net_cost is not None:
                # coffe-suvp: shadow price neto (costo post-grant / fee).
                utilization_net = round(net_cost / fee, 4)
                period_out["utilization_net"] = utilization_net
        else:
            reasons.append(NO_FEE_REASON)
        days = _days_in_period(period)
        if days:
            period_out["headroom_daily"] = round(max(0.0, fee - cost) / days, 2) \
                if isinstance(fee, (int, float)) and fee >= 0 else None
        else:
            reasons.append(NO_BOUNDS_REASON)
        if reasons:
            period_out["reason"] = "; ".join(reasons)
        out["periods"].append(period_out)

        spend_days = _spend_days(spend, period["source"])
        if days:
            covered = sum(1 for d in spend_days if _in_period(d, period["start"], period["end"]))
            pct = round(100.0 * covered / days, 1)
            out["coverage"].append({"source": f"{period['source']} {period['label']}",
                                    "coverage_pct": pct, "reason": None})
        else:
            out["coverage"].append({"source": f"{period['source']} {period['label']}",
                                    "coverage_pct": 0.0, "reason": NO_BOUNDS_REASON})

    # coffe-nk7a: filas de una fuente trackeada (tiene períodos en el
    # calendario) que NINGÚN período cubre — hoy caen silenciosamente fuera
    # de todo cost_imputed (y no aparecen en models_without_period porque el
    # source sí está configurado). Entrada explícita por (fuente, mes) con
    # unattributed: true + unattributed_reason, ADITIVA: períodos existentes,
    # utilization y credit_grant quedan intactos. Los días en la frontera
    # compartida de dos períodos siguen contando en ambos (semántica actual).
    def _row_covered(r):
        day = r.get("day") or ""
        fam = None
        for p in periods_cfg:
            if p.get("provider"):
                # coffe-9ev: los períodos provider-scoped cubren por familia
                # del model_mapping, fuente de sesión irrelevante.
                if fam is None:
                    fam = provider_for(r.get("model") or "", mapping)
                if fam == p["provider"] and _in_period(day, p["start"], p["end"]):
                    return True
            elif (p["source"] == r.get("source")
                  and _in_period(day, p["start"], p["end"])):
                return True
        return False

    uncovered = {}
    for r in spend:
        src = r.get("source")
        fam = provider_for(r.get("model") or "", mapping)
        if (src not in covered_sources and fam not in covered_families) \
                or _row_covered(r):
            continue
        uncovered.setdefault((src, (r.get("day") or "")[:7]), []).append(r)
    for (src, month), rows in sorted(uncovered.items()):
        cost = round(sum(r["cost_effective"] for r in rows
                         if r.get("cost_effective") is not None), 2)
        interactions = sum(int(r["n_interactions"]) for r in rows
                           if isinstance(r.get("n_interactions"), (int, float))
                           and not isinstance(r.get("n_interactions"), bool))
        if not cost and not interactions:
            continue  # sin volumen no hay nada que surfacear
        days = sorted({r["day"] for r in rows if r.get("day")})
        out["periods"].append({
            "source": src,
            "label": f"unattributed {month}" if month else "unattributed",
            "start": days[0] if days else None,
            "end": days[-1] if days else None,
            "monthly_fee": None,
            "cost_imputed": cost,
            "interactions": interactions,
            "utilization": None,
            "headroom_daily": None,
            "unattributed": True,
            "unattributed_reason": NO_PERIOD_REASON,
            # `reason` duplica la razón para el render (n/a: <reason>)
            "reason": NO_PERIOD_REASON,
        })
    return out


def compute(inputs):
    """Punto de entrada run_slice: carga fpa.json completo (run_slice entrega
    solo el bloque agent_behavior) y session_spend del usage report."""
    config = json.loads((inputs["root"] / "config" / "fpa.json").read_text(encoding="utf-8"))
    mapping = compile_mapping((config.get("model_mapping") or {}).get("entries"))
    report = json.loads((inputs["root"] / "data" / "usage_report_v3.json")
                        .read_text(encoding="utf-8"))
    return compute_subscription(report.get("session_spend") or [],
                                config, mapping)


def main():
    doc, sub = run_slice("subscription", compute)
    periods = sub["periods"]
    util_txt = ", ".join(
        f"{p['label'] or p['source']}: "
        + (f"{p['utilization'] * 100:.0f}%" if p.get("utilization") is not None
           else f"n/a ({p.get('reason', NO_FEE_REASON)})")
        for p in periods)
    print(f"ops.subscription: {len(periods)} períodos; utilización {util_txt or 'n/a (sin config)'}; "
          f"{len(sub['models_without_period'])} modelos sin período; "
          f"{sum(1 for p in periods if p.get('unattributed'))} tramos unattributed")
    return 0


# ----------------------------------------------------------------------
# Render (viz-agent.py): una <section class="block"> server-side, sin JS
# ----------------------------------------------------------------------

def _fmt_money(v):
    if v is None:
        return "—"
    return f"{v:,.2f}".replace(",", "@").replace(".", ",").replace("@", ".")


def _fmt_dates(p):
    if p.get("start") and p.get("end"):
        return f"{p['start']} → {p['end']}"
    if p.get("start") or p.get("end"):
        return f"desde {p.get('start') or p.get('end')}"
    return "sin límites"


def render_section(ops):
    sub = (ops or {}).get("subscription")
    if not sub:
        return ('<section class="block"><h2>Utilización de suscripción</h2>'
                '<p class="reason">n/a: bloque ops.subscription ausente '
                '(correr scripts/agent_metrics_ops_subscription.py).</p></section>')
    rows = []
    for p in sub.get("periods") or []:
        util = p.get("utilization")
        util_txt = (f"{util * 100:.1f}%".replace(".", ",") if util is not None
                    else f"n/a: {p.get('reason', NO_FEE_REASON)}")
        head = p.get("headroom_daily")
        # coffe-suvp: columnas de grant/net solo cuando hay períodos con
        # credit_grant; sin grants el render queda idéntico a antes.
        grant = p.get("credit_grant")
        if grant is not None:
            net_util = p.get("utilization_net")
            net_util_txt = (f"{net_util * 100:.1f}%".replace(".", ",")
                            if net_util is not None else "—")
            grant_txt = (f"${_fmt_money(grant['amount'])} ({grant['provider']}, "
                         f"{grant['period']})")
            net_txt = f"${_fmt_money(p.get('net_cost'))} / {net_util_txt}"
        else:
            grant_txt = "—"
            net_txt = "—"
        rows.append(
            f"<tr><td>{p['source']}</td><td>{p['label']} ({_fmt_dates(p)})</td>"
            f"<td>${_fmt_money(p.get('monthly_fee'))}</td>"
            f"<td>${_fmt_money(p.get('cost_imputed'))}</td>"
            f"<td>{util_txt}</td>"
            f"<td>{'—' if head is None else '$' + _fmt_money(head) + '/día'}</td>"
            f"<td>{grant_txt}</td><td>{net_txt}</td></tr>")
    if rows:
        table = ('<table><thead><tr><th>Fuente</th><th>Período</th><th>Cuota</th>'
                 '<th>Coste imputado</th><th>Utilización</th><th>Headroom/día</th>'
                 '<th>Créditos grant</th><th>Neto</th>'
                 '</tr></thead><tbody>\n' + "\n".join(rows) + "\n</tbody></table>")
    else:
        table = '<p class="reason">Sin períodos de suscripción configurados en config/fpa.json.</p>'
    without = sub.get("models_without_period") or []
    note = ""
    if without:
        models_txt = ", ".join(m["model"] for m in without)
        note = (f'<p class="reason">Modelos sin período de suscripción: {models_txt} '
                f'({without[0]["reason"]}).</p>')
    return ('<section class="block"><h2>Utilización de suscripción</h2>' + table + note
            + '<p class="reason">Coste notional imputado de session_spend '
            '(usage_report_v3, lane notional) contra la cuota mensual reportada '
            'en config; utilization = coste imputado / cuota. Headroom/día = '
            'sobrante no gastado por día del período. Las entradas '
            '"unattributed AAAA-MM" (coffe-nk7a) son gasto de una fuente con '
            'calendario que ningún período cubre: sin cuota ni utilización, '
            'con unattributed_reason.</p></section>')


if __name__ == "__main__":
    sys.exit(main())
