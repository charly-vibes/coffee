#!/usr/bin/env python3
"""Purpose: slice coffe-2h7 del bloque `ops` — "cost shape": la FORMA del
coste por modelo (cuánto pesa el output, que factura 4–6× el input) y la
exposición a tier cliffs (saltos de tarifa al cruzar umbrales de contexto).

Responsibilities: (1) por mes × modelo con tokens en usage_report_v3.json,
output-token share REPORTADO (out/(in+out+cr+cw) sobre tokens_by_model) más
un share de coste ASSUMED solo para modelos con tarifa en la pricing table
vigente del mes (fórmula (out*po)/((in+cw*f)*pi + cr*pcr + out*po), con el
cache_write_factor del config); (2) sesiones de context_metrics cuyo pico de
contexto YA ESTIMADO (peak_ctx_est, no se re-estima) cruza el threshold de
su modelo según la clave `tier_cliffs` de config/fpa.json (nada hardcode).

Rationale: el export NO trae desglose in/out del coste por modelo, así que
el share de coste sería inventarlo — se emite separado con provenance
assumed y razón honesta (no_pricing) para modelos sin tarifa. Los cliffs se
leen del config para que un cambio de rate card no toque código.

Corrida: `python3 scripts/agent_metrics_ops_costshape.py` en el nightly
(loop de ops slices de scripts/nightly-update.sh).
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from agent_metrics_ops import compile_mapping, run_slice  # noqa: E402
from fpa_config import rates_for  # noqa: E402

NO_PRICING = "no_pricing_for_model_version"
NO_TOKENS = "no_tokens_for_model_month"
NO_MONTH = "no_month_for_pricing_version"
# coffe-2h7 fixup: fpa sin model_pricing → est null con esta razón (KeyError
# real del nightly al llamar rates_for con el config chico de agent_behavior)
NO_PRICING_CFG = "no_model_pricing_in_fpa"
CTX_UNAVAILABLE = "context_metrics_unavailable"


# ----------------------------------------------------------------------
# Utilidades puras
# ----------------------------------------------------------------------

def _resolve_model_rates(model_id, mapping, rates_table):
    """(rates | None, family, version): greedy como el tracker — primera
    entrada del mapping cuyo pattern matchea; rates de la tabla del mes.
    Sin match o sin tarifa → (None, family|'other', version|None)."""
    for pat, family, ver in mapping:
        if pat.search(model_id or ""):
            return (rates_table or {}).get(family, {}).get(ver), family, ver
    return None, "other", None


def output_share_entry(model_id, tokens, rates_table, mapping, cw_factor):
    """Un (mes, modelo) → entry con share_out reported y est_share_cost_out
    assumed (None con razón si no hay tarifa o no hay tokens). coffe-2h7."""
    total = (tokens.get("in", 0) + tokens.get("out", 0)
             + tokens.get("cache_read", 0) + tokens.get("cache_write", 0))
    entry = {
        "share_out": (tokens.get("out", 0) / total) if total else None,
        "est_share_cost_out": None,
        "est_reason": None if total else NO_TOKENS,
        "pricing_family": None,
        "pricing_version": None,
    }
    if not total:
        return entry
    rates, family, ver = _resolve_model_rates(model_id, mapping, rates_table)
    entry["pricing_family"], entry["pricing_version"] = family, ver
    if rates is None:
        entry["est_reason"] = NO_PRICING
        return entry
    # (out*po) / ((in + cw*f)*pi + cr*pcr + out*po) — Anthropic factura los
    # cache writes a cache_write_factor × input rate (igual que el tracker).
    cost_out = tokens.get("out", 0) * rates["output"]
    cost_rest = ((tokens.get("in", 0) + tokens.get("cache_write", 0) * cw_factor)
                 * rates["input"]
                 + tokens.get("cache_read", 0)
                 * rates.get("cache_read", rates["input"] * 0.1))
    entry["est_share_cost_out"] = cost_out / (cost_out + cost_rest)
    return entry


def output_share_by_model(monthly, pricing_cfg, mapping):
    """{mes: {modelo: entry}} + provenance — shares desde tokens_by_model;
    pricing table vigente por mes vía rates_for (FPA-016). coffe-2h7.

    Fix-up coffe-2h7 (nightly): run_slice inyecta `config` solo con el bloque
    agent_behavior, así que el pricing va por `inputs['fpa']` (fpa.json
    completo); si ese config no trae model_pricing → est_share_cost_out
    null con razón honesta, nada crash (el KeyError 'model_pricing' real
    del nightly venía de llamar rates_for con el config chico)."""
    pricing_cfg = pricing_cfg or {}
    has_pricing = bool(pricing_cfg.get("model_pricing"))
    out = {}
    for month, mdata in sorted((monthly or {}).items()):
        table = None
        if month and has_pricing:
            try:
                y, m = month.split("-")[:2]
                table = rates_for(pricing_cfg, date(int(y), int(m), 1))
            except ValueError:
                table = None
        models = {}
        for model, tokens in sorted((mdata.get("tokens_by_model") or {}).items()):
            entry = output_share_entry(
                model, tokens or {}, table, mapping,
                pricing_cfg.get("model_pricing", {}).get("cache_write_factor",
                                                         1.25))
            if table is None:
                entry["est_share_cost_out"] = None
                entry["est_reason"] = (NO_PRICING_CFG if not has_pricing
                                       else entry.get("est_reason") or NO_MONTH)
            models[model] = entry
        out[month] = models
    out["provenance"] = {"share_out": "reported", "est_share_cost_out": "assumed"}
    return out


def tier_cliff_exposure(sessions, tier_cliffs):
    """Sesiones cuyo peak_ctx_est (YA estimado por context_metrics con su
    chars_per_token — el slice NO re-estima, coffe-2h7) cruza el threshold
    del cliff cuyo model_substring matchea el modelo dominante de la sesión.
    cliffs vacíos → todo el conteo cae en sessions_no_cliff. coffe-2h7."""
    per_cliff = {sub: {
        "threshold_prompt_tokens": spec["threshold_prompt_tokens"],
        "multiplier": spec["multiplier"],
        "sessions_total": 0, "sessions_exposed": 0,
        "exposed_tokens_reported": 0,
    } for sub, spec in sorted((tier_cliffs or {}).items())
        if not sub.startswith("$")}  # $comment y anotaciones fuera
    totals = {"sessions_total": 0, "sessions_exposed": 0,
              "sessions_no_cliff": 0, "sessions_no_model": 0}
    for ses in sessions or []:
        totals["sessions_total"] += 1
        model = ses.get("model")
        if not model:
            totals["sessions_no_model"] += 1
            continue
        low = model.lower()
        hit = next((sub for sub in per_cliff if sub.lower() in low), None)
        if hit is None:
            totals["sessions_no_cliff"] += 1
            continue
        blk = per_cliff[hit]
        blk["sessions_total"] += 1
        if (ses.get("peak_ctx_est") or 0) > blk["threshold_prompt_tokens"]:
            blk["sessions_exposed"] += 1
            blk["exposed_tokens_reported"] += ses.get("tokens_reported") or 0
            totals["sessions_exposed"] += 1
    return {"per_cliff": per_cliff, "totals": totals}


# ----------------------------------------------------------------------
# Contrato run_slice
# ----------------------------------------------------------------------

def compute(inputs):
    """coffe-2h7: report (usage_report_v3) + fpa/config (tier_cliffs,
    pricing) + mapping → bloque ops.costshape completo.

    Fix-up del orquestador: tier_cliffs se lee de inputs['fpa']
    (fpa_config.load_fpa_config — run_slice lo inyecta); config queda como
    fallback porque agent_metrics_common.load_config solo trae el bloque
    agent_behavior y las claves top-level nuevas no llegaban por ahí."""
    config = inputs["config"]
    mapping = inputs["mapping"]
    report = inputs["report"]
    fpa = inputs.get("fpa") or {}
    cm = report.get("context_metrics") or {}
    # fuente primaria: fpa.json; fallback a config (tests que inyectan ahí)
    cliffs = (fpa.get("tier_cliffs") or config.get("tier_cliffs") or {})
    if not cliffs:
        # sin cliffs en config el slice es honesto: bloque vacío con razón
        # (no hay rate card de tiers declarada — no se inventa).
        tier_blk = {"available": False,
                    "reason": "no_tier_cliffs_in_fpa_config",
                    "per_cliff": {},
                    "totals": {"sessions_total": 0, "sessions_exposed": 0,
                               "sessions_no_cliff": 0, "sessions_no_model": 0}}
    elif not cm.get("available"):
        tier_blk = {"available": False, "reason": CTX_UNAVAILABLE,
                    "per_cliff": {},
                    "totals": {"sessions_total": 0, "sessions_exposed": 0,
                               "sessions_no_cliff": 0, "sessions_no_model": 0}}
    else:
        tier_blk = tier_cliff_exposure(cm.get("sessions"), cliffs)
        tier_blk["available"] = True
        tier_blk["reason"] = None
    return {
        "output_share_by_model": output_share_by_model(
            report.get("monthly"), fpa, mapping),
        "tier_cliffs": tier_blk,
        "provenance": {"share_out": "reported",
                       "est_share_cost_out": "assumed",
                       "tier_cliffs": "derived"},
        "coverage": [{
            "source": "pi",
            "coverage_pct": 100.0 if tier_blk["available"] else 0.0,
            "reason": tier_blk["reason"],
        }],
    }


def main(argv=None):
    from agent_metrics_common import ROOT  # noqa: PLC0415 — igual que subscription
    report = json.loads((ROOT / "data" / "usage_report_v3.json").read_text(
        encoding="utf-8"))
    _doc, blk = run_slice(
        "costshape", compute,
        inputs_extra={"report": report})
    shares = blk["output_share_by_model"]
    months = [k for k in shares if k != "provenance"]
    tier = blk["tier_cliffs"]["totals"]
    print(f"ops.costshape: output share en {len(months)} meses, "
          f"{sum(len(shares[m]) for m in months)} (mes, modelo) | "
          f"tier cliffs: {tier['sessions_exposed']}/{tier['sessions_total']} "
          f"sesiones expuestas (sin cliff: {tier['sessions_no_cliff']}, "
          f"sin modelo: {tier['sessions_no_model']})")
    return 0


def _esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _pct_es(v):
    return "n/a" if v is None else f"{100 * v:.2f}".replace(".", ",") + "%"


def render_section(ops):
    """Sección HTML server-side de ops.costshape (coffe-2h7, sin JS):
    tabla del ÚLTIMO mes con datos + tier cliffs con su razón."""
    h2 = "Forma del coste por salida (ops, coffe-2h7)"
    block = (ops or {}).get("costshape")
    if not block:
        return (f'<section class="block"><h2>{h2}</h2>'
                '<p class="reason">n/a: bloque ops.costshape ausente '
                '(slice no corrido, coffe-2h7).</p></section>')
    shares = block.get("output_share_by_model") or {}
    months = sorted(k for k in shares if k != "provenance")
    if not months:
        return (f'<section class="block"><h2>{h2}</h2>'
                '<p class="reason">n/a: sin meses en output_share_by_model '
                '(coffe-2h7).</p></section>')
    latest = months[-1]
    prov = (block.get("provenance") or {})
    rows = []
    for model, e in sorted((shares.get(latest) or {}).items(),
                           key=lambda kv: (kv[1].get("share_out") is None,
                                           -(kv[1].get("share_out") or 0))):
        est = e.get("est_share_cost_out")
        if est is None:
            est_cell = (f'n/a<span class="reason">'
                        f'{_esc(e.get("est_reason") or "sin_razón")}</span>')
        else:
            est_cell = _pct_es(est)
        pricing = " · ".join(
            x for x in (e.get("pricing_family"), e.get("pricing_version")) if x)
        rows.append(
            f"<tr><td>{_esc(model)}</td><td data-provenance=\"{_esc(prov.get('share_out', 'reported'))}\">"
            f"{_pct_es(e.get('share_out'))}</td>"
            f"<td data-provenance=\"{_esc(prov.get('est_share_cost_out', 'assumed'))}\">{est_cell}</td>"
            f"<td>{_esc(pricing) if pricing else '<span class=\"na\">n/a</span>'}</td></tr>")
    cliffs = block.get("tier_cliffs") or {}
    if not cliffs.get("available"):
        cliff_html = ('<p class="reason">Tier cliffs n/a: '
                      f'{_esc(cliffs.get("reason") or "no_available")}.</p>')
    else:
        items = []
        for model, c in sorted((cliffs.get("per_cliff") or {}).items()):
            items.append(
                f"<li><strong>{_esc(model)}</strong>: ≥{_esc(c.get('threshold_prompt_tokens'))} "
                f"tokens de prompt → ×{_esc(c.get('multiplier'))} — "
                f"{c.get('sessions_exposed')}/{c.get('sessions_total')} sesiones expuestas.</li>")
        totals = cliffs.get("totals") or {}
        cliff_html = ("<p>Exposición a tier cliffs: "
                      f"{totals.get('sessions_exposed')}/{totals.get('sessions_total')} sesiones "
                      f"(sin cliff: {totals.get('sessions_no_cliff')}, sin modelo: "
                      f"{totals.get('sessions_no_model')}).</p><ul class=\"notes\">"
                      + "\n".join(items) + "</ul>")
        if cliffs.get("reason"):
            cliff_html += f'<p class="reason">{_esc(cliffs["reason"])}</p>'
    return (f'<section class="block"><h2>{h2}</h2>'
            f'<p>Output-token share por modelo, mes {latest} (share de coste '
            'estimado SOLO con tarifa vigente — assumed, nunca inventado).</p>'
            '<table><thead><tr><th>Modelo</th><th>Share out %</th>'
            '<th>Share coste out est. %</th><th>Pricing</th></tr></thead><tbody>'
            + "\n".join(rows) + "</tbody></table>" + cliff_html + "</section>")


if __name__ == "__main__":
    sys.exit(main())
