"""Purpose: ops.escalation — escalation rate del routing cheap-first
(coffe-9j3, hijo del epic de routing). El runner omp marca cada tarea con
route_decision (cheap_first/escalated/direct_strong, o mixed si las filas
de la tarea traen decisiones en conflicto — unique_route_decision de
agent_metrics_tasks.py); escalation_rate() de agent_metrics_aggregate.py
es la función pura: rate = escalated/decided sobre la cohorte CON decisión
(mixed no clasifica ni denomina) y kill rule >40% escaladas →
router_not_worth_it (el router cuesta más que el strong model directo).

Responsibilities: leer el array paralelo tasks.route_decision del dataset
(vía run_slice, convención del epic coffe-a5v), mapear índice → tarea y
llamar escalation_rate; reportar coverage (hoy 0% — el runner omp todavía
NO escribe la señal: plumbing listo, arrays todo-null) + provenance y
renderizar la sección HTML server-side del dashboard con los conteos, el
rate % y la razón n/a-con-razón (FPA-008: nunca número inventado).

Alcance declarado (coffe-9j3, NO cubierto acá): la ESCRITURA de
route_decision es del runner omp, externo al repo — cuando el runner
empiece a emitirla, este slice computa y renderiza sin cambios (los task
dicts ya llevan la clave y series() ya emite el array paralelo).

Rationale: decidir si el router cheap-first sobrevive exige medir cuántas
tareas terminan escaladas antes de apagarlo; el kill rule (40%) es la
línea de corte del sweep — encima, colapsar a single strong model es más
barato que router + escaladas.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from agent_metrics_aggregate import KILL_RULE_ESCALATION, escalation_rate  # noqa: E402
from agent_metrics_ops import run_slice  # noqa: E402

# La señal route_decision llega por los registros de sesión que lee el
# runner omp (scripts/usage_omp.py) — fuente de coverage del slice.
COVERAGE_SOURCE = "omp"
NO_SIGNAL_REASON = "runner sin señal — route_decision no escrito"


def tasks_from_arrays(route_arr):
    """Reconstruye las tareas mínimas para escalation_rate desde el array
    paralelo: índice → {"route_decision": valor|null}. Los null son tareas
    sin señal (no votan — escalation_rate las ignora)."""
    return [{"route_decision": d} for d in (route_arr or [])]


def compute_block(route_arr):
    """Bloque ops.escalation: escalation_rate sobre las tareas del array +
    coverage (source omp; arrays todo-null o ausentes → coverage_pct 0 con
    razón NO_SIGNAL_REASON) + provenance."""
    arr = route_arr if isinstance(route_arr, list) else []
    stats = escalation_rate(tasks_from_arrays(arr))
    has_signal = any(arr)
    if has_signal:
        coverage_pct, coverage_reason = 100.0, None
    else:
        coverage_pct, coverage_reason = 0.0, NO_SIGNAL_REASON
    stats["provenance"] = {"escalation": "derived"}
    stats["coverage"] = [{"source": COVERAGE_SOURCE,
                          "coverage_pct": coverage_pct,
                          "reason": coverage_reason}]
    return stats


def compute(inputs):
    """Contrato run_slice: el array paralelo tasks.route_decision del
    dataset (agent-metrics-tracker → agent_metrics_report)."""
    doc = inputs.get("doc") or {}
    return compute_block((doc.get("tasks") or {}).get("route_decision"))


def main(argv=None):
    _doc, block = run_slice("escalation", compute)
    rate = block["escalation_rate"]
    rate_s = ("—" if rate is None
              else f"{rate * 100:.1f}".replace(".", ",") + "%")
    print(f"ops.escalation: decided={block['decided']} "
          f"escalated={block['escalated']} mixed={block['mixed']} "
          f"rate={rate_s} ({block['reason'] or 'ok'})")
    return 0


def render_section(ops):
    """Sección HTML server-side del dashboard (sin JS)."""
    block = (ops or {}).get("escalation")
    if not block:
        return ('<section class="block"><h2>ops: escalation</h2>'
                '<p class="reason">n/a: bloque ops.escalation ausente '
                '(slice no corrido).</p></section>')
    rate = block["escalation_rate"]
    kill = block["router_not_worth_it"]
    lines = [
        f'<section class="block"><h2>ops: escalation — routing cheap-first '
        f'(coffe-9j3)</h2>',
        f'<p>Decisiones: {block["decided"]} con señal · '
        f'{block["escalated"]} escaladas · {block["mixed"]} mixed '
        f'(no clasifican ni denominan).</p>']
    if rate is not None:
        rate_s = f"{rate * 100:.1f}".replace(".", ",") + "%"
        lines.append(f'<p>Escalation rate: {rate_s}</p>')
    lines.append('<p class="reason">kill rule >40% escaladas: '
                 'router_not_worth_it — '
                 + ('<strong>SÍ: colapsar a strong model directo</strong>'
                    if kill else 'no disparado'
                    if kill is not None else 'n/a (sin cohorte)')
                 + f' (umbral {KILL_RULE_ESCALATION:.0%}).</p>')
    if block.get("reason"):
        lines.append(f'<p class="reason">n/a-con-razón: {block["reason"]}'
                     '</p>')
    lines.append('</section>')
    return "".join(lines)


if __name__ == "__main__":
    sys.exit(main())
