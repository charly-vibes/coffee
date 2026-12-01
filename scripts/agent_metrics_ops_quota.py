"""Purpose: ops.quota_events — eventos de agotamiento de cuota + headroom por
ventana (coffe-t6e; coffe-v7wn.2 añade lanes y headroom).
Responsibilities: detectar por firmas de error configuradas en el fpa.json
COMPLETO (input `quota_signatures` que main pasa desde
root/config/fpa.json — no del bloque agent_behavior que run_slice entrega
como inputs['config']) en los turnos assistant de pi
(campo `error_message`, hilado desde errorMessage crudo),
atribuir cada evento a su lane (glm-plan, qwen-token-plan-individual, ...)
y exponer el bloque ops.quota_events — events/counts/headroom/coverage —
validado contra el schema del epic coffe-a5v, más render_section(ops).
Rationale: claude-cli no expone señal de cuota; la detección es por firmas
configuradas (config/fpa.json `quota_signatures`, forma dict por lane o
lista legacy {provider, patterns}) con provenance `derived` y
null-con-razón para fuentes sin señal. El headroom NO se mide aquí: se
transcribe desde config/fpa.json (fuentes point-in-time, nunca leídas en
runtime) — glm-plan 5h/semana en créditos + expiración de suscripción,
desde la consola z.ai del 2026-11-30 (ak/ryan/archive/catitas/data/raw/
subscription-subsidies/zai_glm_coding_plan_console_2026-11-30.json:
GLM Coding Pro #1081820, exp 2026-12-02 21:02:04; ventana 5h 173/12000
créditos, semana 173/60000); qwen 5h/semana n/a con razón porque QwenCloud
RPC solo expone per1MonthPercentage (1.0 al 2026-11-30) — ausente con
razón (FPA-008), nunca 0 fake. Firmas mínimas según evidencia: la firma
glm-plan es el 429 "Weekly/Monthly Limit Exhausted. Your limit will reset
at ..." emitido por la propia lane z.ai (omp raw 2026-11-29, coffe-v7wn.1
etiqueta route zai → lane glm-plan); no se afloja más allá de lo que las
lanes emiten.
"""
from __future__ import annotations

import json
import re
import sys
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from agent_metrics_common import ROOT  # noqa: E402
from agent_metrics_ops import run_slice  # noqa: E402
from agent_metrics_turns import load_claude_turns, load_pi_turns  # noqa: E402

NO_QUOTA_SIGNATURES_CONFIGURED = "no_quota_signatures_configured"
NO_QUOTA_SIGNAL_IN_SOURCE = "no_quota_signatures_in_source"
NO_ERROR_MESSAGE_SIGNAL = "no_error_message_signal"

PI_SOURCE = "pi"
CLAUDE_SOURCE = "claude-cli"


def _signature_matchers(entries):
    """Config quota_signatures → [(lane, compiled_regex, pattern_str)].

    Acepta la forma por lane (dict {lane: {error_patterns, windows}}) y la
    legacy (lista de {provider, patterns}; el lane es el provider).
    """
    matchers = []
    if isinstance(entries, dict):
        for lane, spec in entries.items():
            if lane.startswith("$") or not isinstance(spec, dict):
                continue
            for pattern in spec.get("error_patterns") or []:
                matchers.append((lane, re.compile(pattern, re.IGNORECASE),
                                 pattern))
    else:
        for entry in entries or []:
            lane = str(entry.get("provider") or "")
            for pattern in entry.get("patterns") or []:
                matchers.append((lane, re.compile(pattern, re.IGNORECASE),
                                 pattern))
    return matchers


def _headroom_from_config(entries):
    """Ventanas de cuota por lane, transcritas desde config tal cual
    (provenance/razones ya calificados en el config; claves $* excluidas)."""
    if not isinstance(entries, dict):
        return {}
    headroom = {}
    for lane, spec in entries.items():
        if lane.startswith("$") or not isinstance(spec, dict):
            continue
        windows = spec.get("windows")
        if isinstance(windows, dict) and windows:
            headroom[lane] = windows
    return headroom


def _assistant_turns(turns):
    return [t for t in turns if t.get("role") == "assistant"]


def _events_for_source(source, turns, matchers):
    """Eventos de cuota y cobertura (señal de error) para una fuente."""
    events = []
    examined = 0
    with_signal = 0
    for t in _assistant_turns(turns):
        msg = t.get("error_message")
        examined += 1
        if not isinstance(msg, str) or not msg:
            continue
        with_signal += 1
        for lane, rx, pattern in matchers:
            if rx.search(msg):
                raw_ts = t.get("ts")
                # Turnos reales cargan ts como datetime (agent_metrics_turns
                # _dt); el schema exige string → ISO-8601 como en attr
                # (b["started_at"].isoformat()); los strings pasan tal cual.
                events.append({"ts": raw_ts.isoformat()
                               if hasattr(raw_ts, "isoformat") else raw_ts or "",
                               "provider": lane,
                               "lane": lane,
                               "signature": pattern, "source": source})
                break
    coverage_pct = round(100.0 * with_signal / examined, 1) if examined else 0.0
    return events, coverage_pct


def quota_block(turns_by_source, quota_signatures):
    """ops.quota_events: events/counts/sources_without_signature/provenance/
    coverage. `turns_by_source` es {'pi': [...], 'claude-cli': [...]}."""
    matchers = _signature_matchers(quota_signatures)
    headroom = _headroom_from_config(quota_signatures)
    events = []
    counts = {}
    coverage = []
    pi_unmatched_errors = False
    for source in (PI_SOURCE, CLAUDE_SOURCE):
        src_events, coverage_pct = _events_for_source(
            source, turns_by_source.get(source) or [], matchers)
        events.extend(src_events)
        for ev in src_events:
            counts[ev["provider"]] = counts.get(ev["provider"], 0) + 1
        coverage.append({"source": source, "coverage_pct": coverage_pct,
                         "reason": None if coverage_pct else NO_ERROR_MESSAGE_SIGNAL})
        if source == PI_SOURCE:
            pi_unmatched_errors = bool(coverage_pct) and not src_events

    sources_without = [{"source": CLAUDE_SOURCE,
                        "reason": NO_QUOTA_SIGNAL_IN_SOURCE}]
    if not matchers or pi_unmatched_errors:
        sources_without.append({"source": PI_SOURCE,
                                "reason": NO_QUOTA_SIGNATURES_CONFIGURED})
    return {
        "events": events,
        "counts": counts,
        "headroom": headroom,
        "sources_without_signature": sources_without,
        "provenance": {"quota_events": "derived"},
        "coverage": coverage,
    }


def compute(inputs):
    """Contrato run_slice: turnos por fuente (inputs_extra['turns'] o loaders
    propios del slice); firmas de error desde inputs['quota_signatures'] —
    que main pasa explícita desde el fpa.json COMPLETO
    (inputs['root'] / 'config' / 'fpa.json', convención de
    agent_metrics_ops_subscription). Nunca de inputs['config']: run_slice
    entrega ahí el bloque agent_behavior, que no trae quota_signatures."""
    turns_by_source = inputs.get("turns")
    if turns_by_source is None:
        pi_turns, _ = load_pi_turns()
        claude_turns, _ = load_claude_turns()
        turns_by_source = {PI_SOURCE: pi_turns, CLAUDE_SOURCE: claude_turns}
    sigs = inputs.get("quota_signatures")
    if sigs is None:
        root = inputs.get("root")
        if root is None:
            return quota_block(turns_by_source, None)
        config = json.loads((Path(root) / "config" / "fpa.json")
                            .read_text(encoding="utf-8"))
        sigs = config.get("quota_signatures")
    return quota_block(turns_by_source, sigs)


def main(argv=None):
    pi_turns, _ = load_pi_turns()
    claude_turns, _ = load_claude_turns()
    config = json.loads((ROOT / "config" / "fpa.json").read_text(encoding="utf-8"))
    _doc, block = run_slice("quota_events", compute, inputs_extra={
        "turns": {PI_SOURCE: pi_turns, CLAUDE_SOURCE: claude_turns},
        "quota_signatures": config.get("quota_signatures")})
    counts = ", ".join(f"{k}={v}" for k, v in sorted(block["counts"].items()))
    print(f"ops.quota_events: eventos={len(block['events'])} "
          f"proveedores=[{counts or 'sin eventos'}] "
          f"headroom=[{', '.join(sorted(block['headroom'])) or 'sin config'}]")
    return 0


def render_section(ops):
    """Sección HTML server-side del dashboard (sin JS)."""
    block = (ops or {}).get("quota_events")
    if block is None:
        return ('<section class="block"><h2>ops: quota_events</h2>'
                '<p class="reason">n/a: bloque ops.quota_events ausente '
                '(correr scripts/agent_metrics_ops_quota.py).</p></section>')
    events = block.get("events") or []
    rows = []
    for provider, n in sorted((block.get("counts") or {}).items(),
                              key=lambda kv: -kv[1]):
        rows.append(f"<tr><td>{escape(provider)}</td><td>{n}</td></tr>")
    body = "\n".join(rows)
    without = "\n".join(
        f"<li><strong>{escape(s['source'])}:</strong> {escape(s['reason'])}</li>"
        for s in block.get("sources_without_signature") or [])
    hr_rows = []
    for lane, windows in sorted((block.get("headroom") or {}).items()):
        for win, spec in sorted(windows.items()):
            if not isinstance(spec, dict):
                continue
            if spec.get("provenance") is None:
                cell = f"n/a: {escape(spec.get('reason') or 'sin señal')}"
            elif "remaining" in spec:
                cell = (f"{spec['used']}/{spec['limit']} usados, "
                        f"restan {spec['remaining']} "
                        f"({escape(spec.get('provenance') or '')})")
            elif "per1MonthPercentage" in spec:
                cell = (f"mensual {100.0 * spec['per1MonthPercentage']:.0f}% "
                        f"({escape(spec.get('provenance') or '')})")
            elif "expires" in spec:
                cell = f"expira {escape(spec['expires'])}"
            else:
                cell = escape(str(spec))
            hr_rows.append(f"<tr><td>{escape(lane)}</td>"
                           f"<td>{escape(win)}</td><td>{cell}</td></tr>")
    headroom_html = "\n".join(hr_rows)
    headroom_table = (
        '<p class="reason">Headroom restante por ventana '
        '(transcrito de config/fpa.json, fuentes point-in-time):</p>'
        '<table><thead><tr><th>Lane</th><th>Ventana</th>'
        '<th>Headroom</th></tr></thead>'
        f"<tbody>\n{headroom_html or '<tr><td colspan=\"3\">—</td></tr>'}"
        "\n    </tbody></table>") if hr_rows else ""
    return ('<section class="block"><h2>Agotamiento de cuota (ops.quota_events)</h2>'
            f"<p>{len(events)} evento(s) detectado(s) por firmas de error de proveedor.</p>"
            '<table><thead><tr><th>Proveedor</th><th>n</th></tr></thead>'
            f"<tbody>\n{body or '<tr><td colspan=\"2\">—</td></tr>'}\n    </tbody></table>"
            '<p class="reason">Fuentes sin señal de cuota:</p><ul>'
            f"\n{without}\n</ul>{headroom_table}"
            '<p class="reason">Detección derivada: firmas configuradas en '
            'config/fpa.json (quota_signatures) contra errorMessage crudo de '
            'pi; claude-cli no expone señal de cuota.</p></section>')


if __name__ == "__main__":
    sys.exit(main())
