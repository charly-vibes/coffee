#!/usr/bin/env python3
"""agent_metrics_ops_costbead.py — sección dashboard de ops.cost_per_bead.

coffe-v7wn.5: coste por bead aceptada sobre la población completa (meses
con lane/model para el detalle de ruta). Render puro server-side: el
módulo solo expone render_section(ops) -> HTML (una <section class="block">).
Ausente con razón (FPA-008): bloque o campo ausente -> n/a + motivo,
nunca número inventado.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

TICKET = "coffe-v7wn.5"
H2 = f"Coste por bead aceptada (ops, población completa, {TICKET})"


def _na(reason=None):
    return f'n/a{": " + reason if reason else ""}'


def _money(v):
    return "n/a" if v is None else f"${v:,.2f}".replace(",", "@").replace(".", ",").replace("@", ".")


def _num(v):
    return "n/a" if v is None else f"{v:,}".replace(",", ".")


def _pct(v):
    return "n/a" if v is None else f"{v:.1f}".replace(".", ",") + "%"


def _esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _coverage_chips(coverage, prov):
    """Chips de cobertura con provenance CSS existente ([data-provenance])."""
    chips = []
    for c in coverage or []:
        src = _esc(c.get("source", "?"))
        pct = _pct(c.get("coverage_pct"))
        reason = c.get("reason")
        title = f' title="{_esc(reason)}"' if reason else ""
        chips.append(f'<span data-provenance="{_esc(prov)}"{title}>'
                     f"{src}: {pct}</span>")
    return " ".join(chips) or _na("sin_cobertura_declarada")


def _top_lane_model(lane_model):
    """Línea compacta lane→modelo dominante del mes (top por beads)."""
    lanes = (lane_model or {}).get("lanes") or {}
    if not lanes:
        return None
    def lane_beads(lane):
        return sum((m or {}).get("beads") or 0
                   for m in (lanes[lane].get("models") or {}).values())
    lane = max(lanes, key=lane_beads)
    entry = lanes[lane] or {}
    models = entry.get("models") or {}
    if not models:
        return f"{lane}: sin modelos con beads"
    model = max(models, key=lambda m: (models[m] or {}).get("beads") or 0)
    st = models[model] or {}
    route = entry.get("route")
    route_s = f", ruta {route}" if route else ""
    return (f"{lane}{route_s} → {model}: {_num(st.get('beads'))} beads, "
            f"{_money(st.get('cost_per_bead'))}/bead")


def render_section(ops):
    """Sección HTML server-side de ops.cost_per_bead (sin JS)."""
    block = (ops or {}).get("cost_per_bead")
    if not block:
        return (f'<section class="block"><h2>{H2}</h2>'
                '<p class="reason">n/a: bloque ops.cost_per_bead ausente '
                f'(slice no corrido, {TICKET}).</p></section>')
    prov = (block.get("provenance") or {})
    prov_key = prov.get("cost_per_bead", "derived")
    total = block.get("beads_accepted_total")
    if total is None:
        headline = _na("beads_accepted_total ausente")
    else:
        headline = (f"{_num(total)} beads aceptadas · método dominante: "
                    f"{_esc(block.get('dominant_method') or _na())} · "
                    f"exclusión temporal: {_pct(block.get('temporal_rows_excluded_pct'))}")
    chips = _coverage_chips(block.get("coverage"), prov_key)
    rows = []
    for m in block.get("months") or []:
        lm = m.get("lane_model")
        detail = _top_lane_model(lm) if lm else None
        if lm is not None and detail is None:
            detail = _na("lane_model sin lanes")
        rows.append(
            f"<tr><td>{_esc(m.get('month') or _na())}</td>"
            f"<td>{_num(m.get('beads_accepted'))}</td>"
            f"<td>{_money(m.get('cost'))}</td>"
            f"<td>{_money(m.get('cost_per_bead'))}</td>"
            f"<td>{_esc(m.get('dominant_method') or _na())}</td>"
            f"<td>{_esc(detail) if detail else _na('lane_model ausente')}</td></tr>")
    table = ""
    if rows:
        table = ('<table><thead><tr><th>Mes</th><th>Beads aceptadas</th>'
                 '<th>Coste</th><th>$/bead</th><th>Método dominante</th>'
                 '<th>Lane → modelo (top por beads)</th></tr></thead><tbody>'
                 + "\n".join(rows) + "</tbody></table>")
    else:
        table = '<p class="reason">n/a: sin meses en el bloque.</p>'
    return (f'<section class="block"><h2>{H2}</h2>'
            f'<p data-provenance="{_esc(prov_key)}">{headline}</p>'
            f'<p class="reason">Cobertura: {chips}</p>{table}</section>')


if __name__ == "__main__":
    print(render_section({}))
