"""Módulo extraído de agent-metrics-tracker.py (decomposición, comportamiento idéntico).

Agregaciones puras: métricas por día, series compactas y sesiones.
"""
from __future__ import annotations

from collections import defaultdict

from agent_metrics_common import (  # coffe-93vb: flags de intervención
    FLAG_ABORTED, FLAG_RETRY, task_day,
)
from agent_metrics_tasks import task_flags, TASK_CLASSES


# ----------------------------------------------------------------------
# Agregaciones puras
# ----------------------------------------------------------------------

def daily_from_tasks(tasks, tz=None):
    """Tareas → métricas por día (día de la TZ del reporte)."""
    daily = {}
    for t in tasks:
        day = task_day(t, tz)
        d = daily.setdefault(day, {"prompts": 0, "tasks": 0, "turns": 0,
                                   "agent_s": 0.0, "aborted": 0, "errors": 0,
                                   "tool_errors": 0, "retry": 0})
        d["prompts"] += 1
        d["tasks"] += 1
        d["turns"] += t["turns"]
        d["agent_s"] += t["busy_s"]
        d["aborted"] += t["aborted"]
        d["errors"] += t["errors"]
        d["tool_errors"] += t["tool_errors"]
        d["retry"] += t["retry"]
    for d in daily.values():
        d["agent_s"] = round(d["agent_s"], 1)
    return daily


def _series_axes(days, sources, models):
    """Índices de día/fuente/modelo para las series compactas."""
    return {"day": {d: i for i, d in enumerate(days)},
            "src": {s: i for i, s in enumerate(sources)},
            "model": {m: i for i, m in enumerate(models)}}


def _series_row(out, t, ix, tz):
    day = task_day(t, tz)
    if day not in ix["day"]:
        return
    out["day"].append(ix["day"][day])
    out["s"].append(int(round(t["busy_s"])))
    out["sp"].append(int(round(t.get("span_s") or 0)))
    out["src"].append(ix["src"].get(t.get("source"), 0))
    out["model"].append(ix["model"].get(t.get("model") or "?", 0))
    out["f"].append(task_flags(t))
    out["sid"].append(t.get("_sid"))
    out["cost"].append(round(float(t.get("cost") or 0.0), 8))
    tok = t.get("tokens") or {}
    out["tokens"].append({k: int(tok.get(k) or 0)
                          for k in ("in", "out", "cache_read",
                                    "cache_write")})
    # coffe-wdr: intentos y peticiones lógicas de la tarea (arrays paralelos;
    # att ≥ log — la diferencia son reintentos)
    out["att"].append(int(t.get("att", 1)))
    out["log"].append(int(t.get("log", 1)))
    # coffe-d7b: clase de la tarea (glue/judgment/repair-only/unknown)
    out["cls"].append(t.get("class") or "unknown")
    # coffe-9j3: decisión de routing de la tarea (null = sin señal — el
    # runner omp todavía no escribe route_decision; array paralelo nullable).
    out["route_decision"].append(t.get("route_decision"))


def series(tasks, *axes, tz=None):
    """Series compactas para percentiles exactos por ventana en el viz.

    `day` = índice en `days` (día local), `s` = segundos ocupados (int),
    `sp` = segundos de reloj de la tarea (incluye esperas),
    `src`/`model` = índice, `f` = bitmask de flags.
    coffe-dnx.3: `sid` = índice en `sessions[]` (null si la tarea no conoce
    su sesión), `cost` = coste de los turnos assistant de la tarea, `tokens`
    = {in, out, cache_read, cache_write} acumulados.
    coffe-wdr: `att`/`log` = intentos y peticiones lógicas de la tarea
    (att − log = reintentos: agente estancado que reinicia quema tokens
    dos veces).

    `axes` = (days, sources, models), en ese orden.
    """
    days, sources, models = axes
    ix = _series_axes(days, sources, models)
    out = {"day": [], "s": [], "sp": [], "src": [], "model": [], "f": [],
           "sid": [], "cost": [], "tokens": [],
           "att": [], "log": [],  # coffe-wdr
           "cls": [],  # coffe-d7b: clase de la tarea
           "route_decision": []}  # coffe-9j3: decisión de routing (null = sin señal)
    for t in tasks:
        _series_row(out, t, ix, tz)
    return out


def models_from_tasks(tasks):
    """coffe-wdr: amplificación de reintentos por modelo.

    Agrega attempts/logical/retries/retry_rate por modelo usando la MISMA
    definición de retry del daily (`t["att"]`/`t["log"]` por tarea; att−log
    = reintentos). Waste-signal: retry_rate alto = un prompt lógico quemó
    tokens N veces (agente estancado que reinicia).

    coffe-d7b: `class_n`/`class_share` por modelo — distribución de tareas
    glue/judgment/repair-only/unknown de cada modelo (el input del routing
    glue→modelo barato / judgment→modelo fuerte)."""
    agg = {}
    for t in tasks:
        cell = agg.setdefault(t.get("model") or "?",
                              {"attempts": 0, "logical": 0, "retries": 0,
                               "class_n": {c: 0 for c in TASK_CLASSES}})
        att = int(t.get("att", 1))
        log = int(t.get("log", 1))
        cell["attempts"] += att
        cell["logical"] += log
        cell["retries"] += att - log
        cell["class_n"][t.get("class") or "unknown"] += 1
    for m, cell in agg.items():
        cell["retry_rate"] = (round(cell["retries"] / cell["attempts"], 4)
                              if cell["attempts"] else 0.0)
        total = sum(cell["class_n"].values())
        cell["class_share"] = {
            c: (round(n / total, 4) if total else 0.0)
            for c, n in cell["class_n"].items()}
    return dict(sorted(agg.items()))


# ----------------------------------------------------------------------
# Escalation rate del routing cheap-first (coffe-9j3)
# ----------------------------------------------------------------------

# Kill rule del sweep: >40% de tareas escaladas ⇒ el router cheap-first
# cuesta más que correr el strong model directo (colapso a single strong
# model).
KILL_RULE_ESCALATION = 0.40


def escalation_rate(tasks):
    """coffe-9j3: escalation rate del routing cheap-first como función pura.

    Cohorte = tareas CON decisión (`route_decision` no-null); mixed se
    cuenta aparte (no clasifica como escalada ni denomina — no se sabe qué
    decidió). rate = escalated / decided. > KILL_RULE_ESCALATION (40%) →
    `router_not_worth_it: true` (kill rule: el router cuesta más que el
    strong model directo). Sin ninguna decisión → rate/flag None con
    `reason` — estado actual esperado: el runner omp todavía no escribe
    route_decision (patrón coffe-q0l/lane: plumbing hoy, señal futura).
    """
    decided = escalated = mixed = 0
    for t in tasks:
        d = t.get("route_decision")
        if not d:
            continue
        if d == "mixed":
            mixed += 1
            continue
        decided += 1
        if d == "escalated":
            escalated += 1
    out = {"decided": decided, "escalated": escalated, "mixed": mixed,
           "escalation_rate": None, "router_not_worth_it": None,
           "reason": None}
    if not decided:
        out["reason"] = ("sin decisiones de routing: ninguna tarea trae "
                         "route_decision — el runner omp todavía no escribe "
                         "la señal (coffe-9j3)")
        return out
    rate = escalated / decided
    out["escalation_rate"] = round(rate, 4)
    out["router_not_worth_it"] = rate > KILL_RULE_ESCALATION
    return out


def _sessions_from_tasks(tasks):
    """coffe-dnx.3: sessions[] = sesiones con al menos una tarea, en orden de
    primera aparición; cada tarea lleva `_sid` = índice en esa lista. Una
    sesión sin tareas (p. ej. un prompt abortado antes de la respuesta) no
    aparece. `None` como session_id se desambigua por identidad del dict."""
    seen = {}
    sessions = []
    for t in tasks:
        ses = t.get("_ses")
        if not ses:
            continue
        key = ("__id__", id(ses)) if ses.get("session_id") is None else (
            ses.get("source"), ses.get("session_id"))
        if key not in seen:
            seen[key] = len(sessions)
            sessions.append({"source": ses.get("source"),
                             "project": ses.get("project"),
                             "session_id": ses.get("session_id")})
        t["_sid"] = seen[key]
    return sessions


# ----------------------------------------------------------------------
# First-pass acceptance + rework por modelo (coffe-x4k)
# ----------------------------------------------------------------------

NO_BEAD_REASON = "sin_bead_atribuido"


def acceptance_from_task_beads(tasks, rows, per_bead, beads,
                               key="model"):
    """coffe-x4k: first-pass acceptance y rework multiplier por modelo.

    Cruza `rows` (filas de atribución de task_beads, unidas por `task` =
    índice en la misma lista `tasks` que produce el tracker) con el modelo
    de cada tarea. Señal de rework disponible: el JSONL de beads es una foto
    de status SIN historial de transiciones (bead_index ya declara
    `reopened: null` con razón, CLRT-001), así que no existe evento de
    re-apertura que medir; la proxy honesta es tareas por bead.

    Definiciones fijadas:
    - denominador: tareas del modelo con AL MENOS una fila de atribución
      no temporal (explicit/git). Filas solo-temporal (conf 0.5) quedan
      fuera con razón — nunca inflan ni aceptación ni denominador.
    - first-pass accepted: tarea cuyas beads no-temporales son TODAS
      aceptadas en el sentido coffe-v7wn.5 (`_accepted_bead_ids`: bead
      cerrada en el ledger Y cohort no ambigua n_sessions >= 1,
      n_temporal == 0). Sin eventos de re-apertura en el ledger, "sin
      rework observable" = bead aceptada sin cohort ambigua.
    - rework_multiplier: tasks_with_bead / beads distintas del modelo
      (tareas por bead; >1 = varios intentos sobre el mismo bead).

    Gate del promotion (coffe-x4k): un modelo cheap se promueve solo si su
    acceptance_rate queda dentro de 10 pts del baseline Y su
    rework_multiplier < 2×. Devuelve {definition, tasks_with_bead,
    n_tasks, by_model} con n/a honesto (`acceptance_rate`/`rework_multiplier`
    None + `reason`) para modelos sin bead atribuida."""
    # import tardío: agent_metrics_attr importa ESTE módulo (_sessions_from_tasks)
    from agent_metrics_attr import _accepted_bead_ids  # noqa: PLC0415

    accepted = set(_accepted_bead_ids(per_bead, beads))
    rows_by_task = defaultdict(set)
    for r in rows:
        if r.get("method") == "temporal":
            continue
        rows_by_task[r["task"]].add(r["bead"])
    cells = {}
    for i, t in enumerate(tasks):
        model = t.get(key) or "?"
        cell = cells.setdefault(model, {"tasks_total": 0, "tasks_with_bead": 0,
                                        "accepted_first_pass": 0,
                                        "_beads": set()})
        cell["tasks_total"] += 1
        tbeads = rows_by_task.get(i)
        if not tbeads:
            continue
        cell["tasks_with_bead"] += 1
        cell["_beads"] |= tbeads
        if tbeads <= accepted:
            cell["accepted_first_pass"] += 1
    by_model = {}
    for model, c in sorted(cells.items()):
        twb = c["tasks_with_bead"]
        n_beads = len(c.pop("_beads"))
        by_model[model] = {
            "tasks_total": c["tasks_total"],
            "tasks_with_bead": twb,
            "beads": n_beads,
            "accepted_first_pass": c["accepted_first_pass"],
            "acceptance_rate": (round(c["accepted_first_pass"] / twb, 4)
                                if twb else None),
            "rework_multiplier": (round(twb / n_beads, 4)
                                  if n_beads else None),
            "reason": None if twb else NO_BEAD_REASON,
        }
    return {
        "definition": (
            "coffe-x4k: acceptance_rate = tareas con bead no-temporal "
            "atribuida cuyas beads son todas aceptadas (cerrada en el "
            "ledger Y cohort no ambigua, coffe-v7wn.5) / tareas con bead; "
            "rework_multiplier = tareas_con_bead / beads distintas (proxy "
            "honesto de rework: el ledger no guarda transiciones, "
            "CLRT-001). Filas solo-temporal fuera del denominador. Gate "
            "del promotion: acceptance dentro de 10 pts del baseline Y "
            "rework_multiplier < 2×."),
        "tasks_with_bead": sum(c["tasks_with_bead"]
                               for c in by_model.values()),
        "n_tasks": len(tasks),
        "by_model": by_model,
        "key": key,  # coffe-93vb: clave del split (model|lane)
    }


# ----------------------------------------------------------------------
# Coste por accepted ticket en moneda de atención (coffe-93vb)
# ----------------------------------------------------------------------

SIN_LANE_EN_TAREA = "sin_lane_en_tarea"
SIN_INTERVENCIONES = "sin_intervenciones"
SIN_ACCEPTED = "sin_accepted_beads"


def _interventions_by_key(tasks, key):
    """Intervenciones (aborts + recovery prompts) por celda `key`.

    MISMA definición que ops.intervention (coffe-af2): cuenta flags por
    tarea, abort = FLAG_ABORTED y recovery prompt = FLAG_RETRY. Un evento
    de intervención NO trae lane/model en su señal: la asignación sale de
    la tarea dueña del flag (model/lane si la tarea la trae)."""
    agg = defaultdict(int)
    for t in tasks:
        f = task_flags(t)
        if f & (FLAG_ABORTED | FLAG_RETRY):
            agg[t.get(key) or "?"] += 1
    return agg


def _attention_cell(interventions, accepted, window_days,
                    minutes_per_intervention, daily_budget_minutes,
                    accepted_reason=None):
    """Celda de atención: per_100, minutes/day vs budget y ratio accepted/
    human minute. n/a honesto con razón, nunca 0 inflado ni ∞ inventado."""
    cell = {"interventions": interventions,
            "accepted_first_pass": accepted,
            "accepted_reason": accepted_reason,
            "interventions_per_100_accepted": None,
            "attention_minutes": interventions * minutes_per_intervention,
            "attention_minutes_per_day": None,
            "budget_status": None,
            "budget_ratio": None,
            "accepted_per_human_minute": None,
            "reason": None}
    if not accepted:
        # accepted None o 0: n/a con la razón del cohort si existe
        # (p. ej. sin_bead_atribuido de coffe-x4k), nunca 0 inflado
        cell["reason"] = accepted_reason or SIN_ACCEPTED
    else:
        cell["interventions_per_100_accepted"] = round(
            100.0 * interventions / accepted, 2)
    if window_days > 0:
        mpd = round(cell["attention_minutes"] / window_days, 4)
        cell["attention_minutes_per_day"] = mpd
        cell["budget_ratio"] = (round(mpd / daily_budget_minutes, 4)
                                if daily_budget_minutes else None)
        cell["budget_status"] = ("over" if daily_budget_minutes
                                 and mpd > daily_budget_minutes
                                 else "within")
    if interventions > 0 and accepted:
        cell["accepted_per_human_minute"] = round(
            accepted / cell["attention_minutes"], 4)
    elif interventions == 0:
        cell["reason"] = cell["reason"] or SIN_INTERVENCIONES
    return cell


def _best_per_human_minute(by_key):
    """Celda con mejor accepted per human minute entre las computables.

    Lanes/modelos con ratio n/a (sin intervenciones o sin accepted) quedan
    fuera del máximo y se reportan con su razón — nunca ganan por defecto."""
    ranked = [(k, c) for k, c in by_key.items()
              if c["accepted_per_human_minute"] is not None]
    out = {"key": None, "accepted_per_human_minute": None,
           "reason": None, "excluded_na": {}}
    if not ranked:
        out["reason"] = ("sin_celdas_computables: "
                         + ", ".join(f"{k}={c['reason']}"
                                     for k, c in sorted(by_key.items()))
                         if by_key else "sin_celdas")
    else:
        k, c = max(ranked, key=lambda kv: (kv[1]["accepted_per_human_minute"],
                                           kv[0]))
        out["key"], out["accepted_per_human_minute"] = \
            k, c["accepted_per_human_minute"]
    out["excluded_na"] = {k: c["reason"] for k, c in by_key.items()
                          if c["accepted_per_human_minute"] is None}
    return out


def best_lane_per_human_minute(lanes, *, minutes_per_intervention,
                               daily_budget_minutes):
    """coffe-93vb: lane que maximiza accepted/(human minutes).

    `lanes` = {lane: {"accepted", "interventions", "window_days"}} con la
    asignación que el caller pueda justificar (la señal de tareas NO trae
    lane: si no hay asignación honesta, el caller pasa by_lane=None y el
    bloque lo declara con razón, NUNCA una distribución inventada).
    Human minutes = interventions × minutes_per_intervention."""
    by_lane = {lane: _attention_cell(c["interventions"], c["accepted"],
                                     c["window_days"],
                                     minutes_per_intervention,
                                     daily_budget_minutes)
               for lane, c in lanes.items()}
    best = _best_per_human_minute(by_lane)
    return {"definition": (
                "coffe-93vb: accepted_per_human_minute = accepted_first_pass "
                "/ (interventions × minutes_per_intervention); human minutes "
                "es la restricción binding (budget diario de atención), no "
                "el costo en tokens. Ratio n/a con razón si el lane no tiene "
                "intervenciones o accepted computable."),
            "by_lane": by_lane,
            "best_lane": best["key"],
            "best_lane_reason": best["reason"],
            "excluded_na": best["excluded_na"]}


def models_attention(tasks, acceptance, *, window_days,
                     minutes_per_intervention, daily_budget_minutes,
                     rows=None, per_bead=None, beads=None):
    """coffe-93vb: bloque `models_attention`, hermano de models_acceptance.

    Intervenciones por modelo vía flags de tarea (misma definición que
    ops.intervention), cruzadas con la acceptance first-pass de coffe-x4k
    (denominador: tareas con bead no-temporal aceptadas). Devuelve:
    - by_model: interventions_per_100_accepted, attention_minutes_per_day,
      budget_status y accepted_per_human_minute por modelo.
    - Con rows/per_bead/beads: el split por lane usa la MISMA lógica x4k
      (key="lane") para accepted_first_pass.
    - attention_minutes_per_day global vs daily_budget_minutes (ratio y
      estado within/over).
    - best_model_per_human_minute.
    - by_lane: SOLO si las tareas traen `lane`; si no, n/a con razón
      `sin_lane_en_tarea` (los eventos de intervención no traen lane ni
      model: la asignación disponible es la tarea dueña del flag).

    Cohort declarada: ventana `window_days` días y denominador
    accepted_first_pass (coffe-x4k), NO el cohort unambiguous de
    ops.intervention (accepted_beads=started) — los dos denominadores no
    se mezclan."""
    inter = _interventions_by_key(tasks, "model")
    acc_by = acceptance.get("by_model") or {}
    keys = set(inter) | set(acc_by)
    by_model = {}
    for k in sorted(keys):
        cell = acc_by.get(k) or {}
        by_model[k] = _attention_cell(
            inter.get(k, 0), cell.get("accepted_first_pass"), window_days,
            minutes_per_intervention, daily_budget_minutes,
            accepted_reason=cell.get("reason"))
    total_interv = sum(c["interventions"] for c in by_model.values())
    total = _attention_cell(total_interv, None, window_days,
                            minutes_per_intervention,
                            daily_budget_minutes)
    # global: minutos/día y budget del total de intervenciones (el bloque
    # global NO reusa la celda per-model: accepted global viene de la
    # acceptance completa, no de la suma de celdas)
    total_acc = acceptance.get("tasks_with_bead")
    if "tasks_with_bead" in acceptance:
        acc_global = _attention_cell(
            total_interv, acceptance.get("accepted_first_pass",
                                         acceptance["tasks_with_bead"]),
            window_days, minutes_per_intervention, daily_budget_minutes)
        total.update(attention_minutes_per_day=acc_global[
            "attention_minutes_per_day"],
            budget_status=acc_global["budget_status"],
            budget_ratio=acc_global["budget_ratio"],
            interventions_per_100_accepted=acc_global[
                "interventions_per_100_accepted"])
    if any(t.get("lane") for t in tasks):
        lane_acc = defaultdict(int)
        for t in tasks:
            if t.get("lane"):
                lane_acc[t["lane"]] += 0  # placeholder para claves
        inter_lane = _interventions_by_key(tasks, "lane")
        # accepted por lane: misma lógica x4k con key="lane" si el caller
        # pasó el insumo de beads; si no, n/a con razón (nunca inventado).
        if rows is not None and per_bead is not None and beads is not None:
            acc_lane = acceptance_from_task_beads(
                tasks, rows, per_bead, beads, key="lane")["by_model"]
        else:
            acc_lane = {}
        by_lane = {}
        lane_keys = set(inter_lane) | set(acc_lane)
        for lane in sorted(lane_keys):
            cell = acc_lane.get(lane) or {}
            by_lane[lane] = _attention_cell(
                inter_lane.get(lane, 0), cell.get("accepted_first_pass"),
                window_days, minutes_per_intervention, daily_budget_minutes,
                accepted_reason=cell.get("reason")
                or "acceptance_por_lane_no_disponible")
        lane_best = _best_per_human_minute(by_lane)
        lane_block = {"reason": None, "by_lane": by_lane,
                      "best_lane": lane_best["key"],
                      "best_lane_reason": lane_best["reason"],
                      "excluded_na": lane_best["excluded_na"]}
    else:
        lane_block = {"reason": SIN_LANE_EN_TAREA, "by_lane": None,
                      "best_lane": None, "best_lane_reason": None,
                      "excluded_na": {}}
    return {
        "definition": (
            "coffe-93vb: interventions_per_100_accepted = 100 × (aborts + "
            "recovery prompts) / accepted_first_pass por modelo; "
            "attention_minutes_per_day = interventions × "
            "minutes_per_intervention / window_days, comparado contra "
            "daily_budget_minutes (la atención humana es la restricción "
            "binding: una lane cheap que duplica tool errors puede ser MÁS "
            "cara por accepted ticket). best = modelo con mayor accepted/"
            "human minute. Constantes en config/fpa.json attention."),
        "cohort": {"window_days": window_days,
                   "denominator": "accepted_first_pass",
                   "source": "coffe-x4k acceptance_from_task_beads"},
        "minutes_per_intervention": minutes_per_intervention,
        "daily_budget_minutes": daily_budget_minutes,
        "by_model": by_model,
        "attention_minutes_per_day": total["attention_minutes_per_day"],
        "budget_status": total["budget_status"],
        "budget_ratio": total["budget_ratio"],
        "best_model_per_human_minute": _best_per_human_minute(by_model),
        "by_lane": lane_block,
    }
