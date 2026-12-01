"""Módulo extraído de agent-metrics-tracker.py (decomposición, comportamiento idéntico).

Tareas (funciones puras): turnos → tareas, con flags, tiempo ocupado y
sesión de origen.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


# ----------------------------------------------------------------------
# Tareas (funciones puras: testeables sin disco)
# ----------------------------------------------------------------------

# ----------------------------------------------------------------------
# Clase de tarea (coffe-d7b): glue / judgment / repair-only
# ----------------------------------------------------------------------

# Heurística determinista sobre el opening prompt (regex case-insensitive,
# sin NLP ni llamadas a modelos — ver docs/agent-ops-metrics.md §C).
# Precedencia: judgment > glue > repair-only (un prompt con diseño
# cross-file y fix cuenta judgment). Sin match → unknown con razón.
_CLASS_JUDGMENT_RE = re.compile(
    r"\b(refactor\w*|migra\w*|redise\w*|cross[- ]?file|arquitectur\w*"
    r"|fix[- ]final|cierr\w+ (el|la) (bug|issue|tarea)|decid\w+)\b")
_CLASS_GLUE_RE = re.compile(
    r"\b(explor\w*|investig\w*|le[eé](r|n)?\b|entiend\w*|document\w*"
    r"|write docs|\bdocs?\b|test scaffold|skeleton|spike|c[oó]mo funciona)\b")
_CLASS_REPAIR_RE = re.compile(
    r"\b(fix\w*|bug\w*|repar\w*|corrig\w*|corrige\w*|arregl\w*)\b")

# Tag de bead (labels de .beads/issues.jsonl) → clase. El tag del bead gana
# sobre la heurística del prompt cuando el join task↔bead existe.
_BEAD_LABEL_CLASS = {
    "glue": "glue", "doc": "glue", "docs": "glue",
    "documentation": "glue", "exploration": "glue", "spike": "glue",
    "test-scaffold": "glue", "scaffold": "glue",
    "judgment": "judgment", "architecture": "judgment",
    "refactor": "judgment", "design": "judgment",
    "bug": "repair-only", "fix": "repair-only", "repair": "repair-only",
}

TASK_CLASSES = ("glue", "judgment", "repair-only", "unknown")


def classify_task(prompt, bead_labels=None):
    """(clase, razón) del opening prompt. `bead_labels` = labels del bead
    atribuido a la tarea (si el join existe): un tag mapeable gana sobre la
    heurística; labels sin mapeo caen a la heurística."""
    if bead_labels:
        for lab in bead_labels:
            cls = _BEAD_LABEL_CLASS.get(str(lab).lower())
            if cls:
                return cls, f"bead:{lab}"
    text = (prompt or "").lower()
    for cls, rx in (("judgment", _CLASS_JUDGMENT_RE),
                    ("glue", _CLASS_GLUE_RE),
                    ("repair-only", _CLASS_REPAIR_RE)):
        m = rx.search(text)
        if m:
            return cls, f"keyword:{m.group(0)}"
    return "unknown", "sin señales en el prompt"


# coffe-9j3: vocabulario interpretado de la decisión de routing cheap-first.
# Escalar SOLO por señal (suite fallida, tool errors repetidos, planner
# loop) — NUNCA por task type (la taxonomía de coffe-d7b clasifica, no
# decide routing).
ROUTE_DECISIONS = ("cheap_first", "escalated", "direct_strong")


def unique_route_decision(decisions):
    """coffe-9j3: decisión de routing de la tarea — (decisión, razón),
    convención _unique_lane/_unique_plan (coffe-q0l). El ÚNICO valor
    no-null de las filas/turnos gana (los sin señal no votan); valores
    distintos → ("mixed", razón con los valores en conflicto); sin señal →
    (None, None). Nunca se inventa un valor."""
    vals = {d for d in decisions if d}
    if len(vals) == 1:
        return next(iter(vals)), None
    if len(vals) > 1:
        return ("mixed", "decisiones de routing mezcladas en la tarea: "
                + "+".join(sorted(vals)))
    return None, None


@dataclass
class TaskWindows:
    """Topes de tiempo de build_tasks (segundos)."""
    gap_cap_s: float = 1800
    retry_window_s: float = 300
    max_task_s: float = 14400


def _new_task(t):
    task = {"_start": t["ts"], "busy_s": 0.0, "turns": 0,
            "aborted": 0, "errors": 0, "tool_errors": 0, "retry": 0,
            "model": None, "clipped": False, "cost": 0.0,
            "tokens": {"in": 0, "out": 0, "cache_read": 0, "cache_write": 0},
            "prompt": t.get("text"), "_ses": t.get("ses"),
            # coffe-wdr: intentos y peticiones lógicas por tarea. Reusa la
            # definición de retry del daily (`t["retry"]`): cada tarea es un
            # intento; las que abren como retry no son peticiones nuevas.
            "att": 1, "log": 1}
    # coffe-d7b: clase determinista del opening prompt (glue/judgment/
    # repair-only/unknown) + razón; el tag del bead, si hay join, sobrescribe
    # vía classify_task(prompt, bead_labels) en quien tenga la atribución.
    cls, why = classify_task(t.get("text"))
    task["class"], task["class_reason"] = cls, why
    # coffe-9j3: decisión de routing cheap-first del turno que abre la
    # tarea (señal futura — hoy None, claves ausentes). Si el runner
    # empieza a escribirla, la tarea la lleva para computar escalation
    # rate; razón solo si mixed (convención lane_reason).
    dec, dec_why = unique_route_decision([t.get("route_decision")])
    if dec is not None:
        task["route_decision"] = dec
        if dec_why is not None:
            task["route_reason"] = dec_why
    return task


def _close_task(task, end_ts, tasks, max_task_s):
    """Cierra una tarea: span (con tope), busy ≤ span, y solo con actividad."""
    if task is None:
        return
    end = task.pop("_last", end_ts) or end_ts
    task["span_s"] = max(0.0, (end - task["_start"]).total_seconds())
    if task["span_s"] > max_task_s:
        task["span_s"] = max_task_s
        task["clipped"] = True
    # el durationMs reportado puede exceder el span (mensaje con timestamp
    # de inicio de respuesta): el tiempo ocupado nunca supera al de reloj
    task["busy_s"] = min(task["busy_s"], task["span_s"])
    if task["busy_s"] > 0:
        tasks.append(task)


def _turn_gap(t, prev_ts):
    """Gap desde el evento previo; un gap negativo (reordenado) cuenta 0."""
    if prev_ts is None:
        return None
    return max((t["ts"] - prev_ts).total_seconds(), 0)


def _crosses_session(cur, t):
    """coffe-dnx.3: la tarea no cruza sesiones — el primer turno de otra
    sesión cierra la tarea abierta."""
    return (cur is not None and t.get("ses") is not None
            and cur["_ses"] is not None and t["ses"] is not cur["_ses"])


def _retry_context(cur):
    """(terminó_en_fallo, fin) de la tarea anterior: la ventana de reintento
    se mide desde el último turno de la tarea anterior — usar el prompt nuevo
    daría 0 s siempre (dead knob)."""
    if cur is None:
        return False, None
    ended_error = bool((cur["aborted"] or cur["errors"]) and cur["busy_s"] > 0)
    return ended_error, cur.get("_last") or cur["_start"]


def _is_retry(t, prev, retry_window_s):
    """El prompt que abre tarea llega ≤ retry_window_s después del último
    turno de una tarea anterior que terminó en fallo y tuvo actividad."""
    prev_ended_error, prev_end_ts = prev
    return (prev_ended_error and prev_end_ts is not None
            and (t["ts"] - prev_end_ts).total_seconds() <= retry_window_s)


def _apply_assistant_turn(cur, t, gap_cap_s):
    """Turno assistant: turnos, modelo, stop, coste y tokens de la tarea.
    Devuelve el tiempo ocupado (dur_s con tope, o None)."""
    cur["turns"] += 1
    cur["model"] = cur["model"] or t.get("model")
    if t.get("stop") == "aborted":
        cur["aborted"] = 1
    elif t.get("stop") == "error":
        cur["errors"] = 1
    busy = None
    if t.get("dur_s") is not None:
        busy = min(float(t["dur_s"]), gap_cap_s)
    # coffe-dnx.3: coste y tokens de los turnos assistant de la tarea
    # coffe-o50: si esto acumula 0 tokens con coste > 0, el feed llegó sin
    # usage — verificar el loader (agent_metrics_turns._usage_tokens), no
    # este acumulador (verificado sobre logs reales: el feed trae usage).
    cur["cost"] += float(t.get("cost") or 0.0)
    usage = t.get("usage") or {}
    for k in ("in", "out", "cache_read", "cache_write"):
        cur["tokens"][k] += usage.get(k) or 0
    return busy


def _apply_turn(cur, t, gap, gap_cap_s):
    """Actualiza `cur` con un turno no-prompt; devuelve el tiempo ocupado
    (dur_s si lo trae, si no el gap, con tope gap_cap_s)."""
    if t["role"] == "assistant":
        busy = _apply_assistant_turn(cur, t, gap_cap_s)
        if busy is not None:
            return busy
    elif t["role"] == "tool" and t.get("is_error"):
        cur["tool_errors"] += 1
    return min(gap, gap_cap_s) if gap is not None else None


def _open_prompt_task(cur, t, tasks, windows):
    """Rama `user_prompt`: cierra la tarea abierta, abre otra y marca retry
    si el prompt llegó dentro de la ventana tras un fallo. Devuelve la
    tarea nueva."""
    prev = _retry_context(cur)
    _close_task(cur, t["ts"], tasks, windows.max_task_s)
    new = _new_task(t)
    if _is_retry(t, prev, windows.retry_window_s):
        new["retry"] = 1
        # coffe-wdr: un reintento no es una petición lógica nueva (waste
        # signal: amplificación = attempts/logical)
        new["log"] = 0
    return new


def build_tasks(turns, stats=None, **windows_kw):
    """Turnos → tareas. Un `user_prompt` abre tarea; el siguiente la cierra.

    Tiempo ocupado del agente: por turno, `dur_s` si el log lo trae, si no el
    gap desde el evento previo, ambos con tope `gap_cap_s` (un gap mayor es
    inactividad humana o máquina dormida, no trabajo).

    Flags: aborted (stopReason aborted), error (stopReason error), tool_error
    (algún toolResult con isError), retry (el prompt que abrió la tarea llegó
    ≤ retry_window_s después del ÚLTIMO turno de una tarea anterior que
    terminó en fallo y tuvo actividad). `stats` acumula `orphan_turns`
    (turnos previos al primer prompt de una sesión retomada).

    coffe-dnx.3: una tarea no cruza sesiones — si el siguiente turno (prompt
    o respuesta) viene de otra sesión (`t["ses"]`), la tarea abierta se
    cierra y el prompt de la nueva sesión abre otra. Cada tarea suma `cost`
    y `tokens` de sus turnos assistant (`t["cost"]`, `t["usage"]`) y lleva
    `_ses` = sesión de origen, que series/build_report convierten en sid.

    Topes (segundos) por keyword: `gap_cap_s`, `retry_window_s`,
    `max_task_s` (ver TaskWindows).
    """
    windows = TaskWindows(**windows_kw)
    ordered = sorted(turns, key=lambda t: t["ts"])
    tasks = []
    cur = None
    prev_ts = None
    for t in ordered:
        gap = _turn_gap(t, prev_ts)
        if _crosses_session(cur, t):
            # coffe-dnx.3: el gap se considera inactividad, no se suma a la
            # tarea cerrada
            _close_task(cur, t["ts"], tasks, windows.max_task_s)
            cur, prev_ts = None, t["ts"]
            continue
        if t["role"] == "user_prompt":
            cur = _open_prompt_task(cur, t, tasks, windows)
            prev_ts = t["ts"]
            continue
        if cur is None:
            if stats is not None:
                stats["orphan_turns"] = stats.get("orphan_turns", 0) + 1
            prev_ts = t["ts"]
            continue
        busy = _apply_turn(cur, t, gap, windows.gap_cap_s)
        if busy:
            cur["busy_s"] += busy
        cur["_last"] = t["ts"]
        prev_ts = t["ts"]
    if ordered:
        _close_task(cur, ordered[-1]["ts"], tasks, windows.max_task_s)
    return tasks


def task_flags(task):
    bits = 0
    if task.get("aborted"):
        bits |= 1
    if task.get("errors"):
        bits |= 2
    if task.get("tool_errors"):
        bits |= 4
    if task.get("retry"):
        bits |= 8
    return bits
