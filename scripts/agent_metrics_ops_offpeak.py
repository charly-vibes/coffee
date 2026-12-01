"""Purpose: ops.offpeak — capture rate off-peak por provider (coffe-9gw),
share de la actividad de cada provider ejecutada dentro de su ventana con
descuento, computado desde los buckets hourly de data/usage_report_v3.json
cruzados contra una tabla fija de ventanas peak/off-peak por provider (tz
ART, UTC-3).

Responsibilities: función pura compute_offpeak(hourly) testeable sobre un
dict; main() mergea `ops.offpeak` en data/agent_metrics.json vía run_slice
(patrón agent_metrics_ops_runway.py), imprime un resumen y valida contra
specs/agent-metrics.schema.json.

Rationale (limitación declarada, coffe-9gw): el ticket pide share de TOKENS
ejecutados en ventana descontada, pero los buckets hourly exponen
`providers` como CONTEOS de interacciones por provider (coffe-c15.5) — los
tokens de la hora están a nivel bucket completo, sin split por provider —
así que la métrica honesta hoy es capture de INTERACCIONES, no de tokens
(unit=interactions, declarado en metadata.limitation; NO se inventa un
split de tokens). Providers time-independent (Gemini/OpenAI batch) y
'unknown' quedan n/a / excluidos con razón (FPA-008: nunca 0 silencioso).

Ventanas (tabla fija del slice, coffe-9gw / docs D):
- deepseek: PEAK 22:00-01:00 + 03:00-07:00 ART → off-peak el resto.
- qwen: night (off-peak, descontada) 21:00-11:00 ART (cruza medianoche).
- gemini/openai: batch time-independent → capture n/a con razón.

Corrida: scripts/nightly-update.sh (loop de ops slices).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from agent_metrics_ops import run_slice  # noqa: E402
from agent_metrics_common import ROOT  # noqa: E402

USAGE_REPORT = ROOT / "data" / "usage_report_v3.json"

TIMEZONE = "ART (UTC-3)"
UNIT = "interactions"
LIMITATION = (
    "capture de INTERACCIONES, no de tokens: los buckets hourly exponen "
    "providers como conteos de interacciones (coffe-c15.5); los tokens "
    "por hora no tienen split por provider en usage_report_v3.json "
    "(limitación declarada de coffe-9gw — no se inventa el split).")

# Razones n/a (null-con-razón, FPA-008)
NO_WINDOW = "no_discount_window_time_independent"
EXCLUDED_UNKNOWN = "unknown_provider"

_HOUR_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):00$")


def _hour_of(key):
    """Key hourly 'YYYY-MM-DD HH:00' → hora ART 0..23; None si no parsea."""
    m = _HOUR_RE.match(key or "")
    if not m:
        return None
    hour = int(m.group(4))
    return hour if 0 <= hour <= 23 else None


def _in_intervals(hour, intervals):
    """¿hour ∈ intervals? intervals = [(start, end)] con wrap permitido
    (end exclusive, 24≡0)."""
    for start, end in intervals:
        if start < end:
            if start <= hour < end:
                return True
        else:  # cruza medianoche
            if hour >= start or hour < end:
                return True
    return False


# Tabla de ventanas por provider (coffe-9gw). Para deepseek van los
# intervalos PEAK (off-peak = complemento); para qwen el NIGHT descontado
# (= off-peak directamente). sign indica la semántica del intervalo.
WINDOWS = {
    "deepseek": {
        "peak": [(22, 24), (0, 1), (3, 7)],
        "description": "peak 22:00-01:00 + 03:00-07:00 ART; "
                       "off-peak = complemento",
    },
    "qwen": {
        "peak": [],  # sin peak: la ventana descontada ES off-peak
        "offpeak": [(21, 24), (0, 11)],
        "description": "night 21:00-11:00 ART (off-peak, cruza medianoche)",
    },
    # gemini/openai: batch time-independent → n/a con razón (NO_WINDOW)
}


def _is_offpeak(provider, hour):
    """¿La hora ART cae en la ventana off-peak (descontada) del provider?
    None si el provider no tiene ventana en tiempo."""
    spec = WINDOWS.get(provider)
    if spec is None:
        return None
    if spec.get("offpeak"):
        return _in_intervals(hour, spec["offpeak"])
    return not _in_intervals(hour, spec.get("peak") or [])


def compute_offpeak(hourly):
    """ops.offpeak (función pura, coffe-9gw): hourly = dict de buckets
    {'YYYY-MM-DD HH:00': {'providers': {p: n}}} →
    {by_provider: {p: {capture, interactions_offpeak, interactions_total,
    window, reason}}, excluded, metadata}.
    Capture = share de interacciones en ventana off-peak; buckets con hora
    malformada se ignoran (contados en metadata.buckets_ignored); providers
    sin ventana → capture null con razón; 'unknown' → excluido con razón.
    """
    by_provider = {}
    excluded = {}
    ignored = 0
    totals = {}  # provider → [offpeak, total] (solo con ventana en tiempo)
    for key, bucket in (hourly or {}).items():
        hour = _hour_of(key)
        if hour is None:
            ignored += 1
            continue
        for provider, n in ((bucket or {}).get("providers") or {}).items():
            n = int(n or 0)
            if provider == "unknown":
                excluded["unknown"] = excluded.get("unknown", 0) + n
                continue
            off = _is_offpeak(provider, hour)
            if off is None:
                # provider time-independent: sin capture, con razón
                e = by_provider.setdefault(provider, {
                    "capture": None, "interactions_offpeak": 0,
                    "interactions_total": 0, "window": None,
                    "reason": NO_WINDOW})
                e["interactions_total"] += n
                continue
            t = totals.setdefault(provider, [0, 0])
            t[0] += n if off else 0
            t[1] += n
    for provider, (off, total) in sorted(totals.items()):
        spec = WINDOWS[provider]
        window = spec.get("description")
        reason = None
        if total == 0:
            reason = "no_interactions_in_window"
        by_provider[provider] = {
            "capture": round(off / total, 4) if total else None,
            "interactions_offpeak": off,
            "interactions_total": total,
            "window": window,
            "reason": reason,
        }
    return {
        "by_provider": by_provider,
        "excluded": excluded,
        "excluded_reason": {k: EXCLUDED_UNKNOWN for k in excluded} or None,
        "metadata": {
            "unit": UNIT,
            "tz": TIMEZONE,
            "limitation": LIMITATION,
            "windows": {p: s.get("description")
                        for p, s in WINDOWS.items()},
            "buckets_ignored": ignored,
        },
    }


def compute(inputs):
    """Contrato run_slice: hourly desde inputs_extra['hourly'] o releyendo
    data/usage_report_v3.json."""
    hourly = inputs.get("hourly")
    if hourly is None:
        root = inputs.get("root") or ROOT
        hourly = json.loads((Path(root) / "data" / "usage_report_v3.json")
                            .read_text(encoding="utf-8")).get("hourly") or {}
    return compute_offpeak(hourly)


def main(argv=None):
    _doc, block = run_slice("offpeak", compute,
                            inputs_extra={"hourly": _load_hourly()})
    parts = []
    for provider, e in sorted(block["by_provider"].items()):
        capture = e["capture"]
        capture_s = (f"{capture * 100:.1f}%" if capture is not None
                     else f"n/a ({e['reason']})")
        parts.append(f"{provider}: {capture_s} "
                     f"({e['interactions_offpeak']}/"
                     f"{e['interactions_total']})")
    if block["excluded"]:
        parts.append("excluded: " + ", ".join(
            f"{p}={n}" for p, n in sorted(block["excluded"].items())))
    print("ops.offpeak (" + UNIT + ", " + TIMEZONE + "): " + "; ".join(parts))
    return 0


def _load_hourly():
    return json.loads(USAGE_REPORT.read_text(
        encoding="utf-8")).get("hourly") or {}


def _esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _pct_es(v):
    return "n/a" if v is None else f"{100 * v:.1f}".replace(".", ",") + "%"


def render_section(ops):
    """Sección HTML server-side de ops.offpeak (coffe-9gw, sin JS)."""
    block = (ops or {}).get("offpeak")
    h2 = f"Captura off-peak por proveedor (ops, {UNIT}, coffe-9gw)"
    if not block:
        return (f'<section class="block"><h2>{h2}</h2>'
                '<p class="reason">n/a: bloque ops.offpeak ausente '
                '(slice no corrido, coffe-9gw).</p></section>')
    rows = []
    for provider, e in sorted((block.get("by_provider") or {}).items()):
        capture = e.get("capture")
        if capture is None:
            capture_cell = (f'n/a<span class="reason">'
                            f'{_esc(e.get("reason") or "sin_razón")}</span>')
        else:
            capture_cell = _pct_es(capture)
        window = e.get("window")
        rows.append(
            f"<tr><td>{_esc(provider)}</td>"
            f"<td>{_esc(window) if window else '<span class=\"na\">n/a</span>'}</td>"
            f"<td>{capture_cell}</td>"
            f"<td>{e.get('interactions_offpeak')}/{e.get('interactions_total')}</td></tr>")
    excluded = block.get("excluded") or {}
    excluded_s = ", ".join(f"{p}={n}" for p, n in sorted(excluded.items())) or "ninguno"
    reason = block.get("excluded_reason")
    footer = (f'<p class="reason">Excluidos: {excluded_s}'
              + (f' — {_esc(reason)}' if reason else "") + ".</p>")
    return (f'<section class="block"><h2>{h2}</h2>'
            '<table><thead><tr><th>Proveedor</th><th>Ventana</th>'
            '<th>Captura off-peak %</th><th>Interacciones off-peak/total</th>'
            '</tr></thead><tbody>' + "\n".join(rows) + "</tbody></table>"
            + footer + "</section>")


if __name__ == "__main__":
    sys.exit(main())
