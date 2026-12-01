"""Módulo extraído de agent-metrics-tracker.py (decomposición, comportamiento idéntico).

Purpose: atribución tarea↔bead (coffe-dnx.5) y coste por bead
(coffe-v7wn.5, métrica 11 del epic ops-continuity: unit economics
normalizadas a beads aceptadas — la única cifra de coste comparable entre
modelos, Grok 2026-11-30).

Responsibilities: atribuir cada tarea a beads con orden de resolución
explicit (id en el prompt) > git (rama o commit menciona el id) > temporal
(ventana [started_at, closed_at] del bead, mismo repo); confianza explicit
1.0, git 0.8, temporal 0.5 (techo). Las filas temporal NO suman coste.
Reparto del coste de una sesión entre sus beads por peso de confianza
(share = c(s)·w/Σw) y agregación de las figuras de aceptación.

Rationale: bead aceptada = cerrada (closed_at del ledger, convención
`closed` de agent_metrics_beads) Y con aceptación de la atribución (cohort
no ambigua de ops.completion: n_sessions >= 1, n_temporal == 0) — misma
convención, no reinvención. Día de las cifras = día de closed_at en la TZ
del reporte (task_day, igual que el resto del reporte); mes = mes UTC de
closed_at (el evento de aceptación); meses sin beads aceptadas → null con razón
(FPA-008: nunca 0). El join es muchos-a-muchos: una sesión puede tocar
varias beads (reparto ponderado, split: true) y una bead varias sesiones
(sumas completas).
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from agent_metrics_beads import TASK_BEADS_SCHEMA, _bead_in_scope
from agent_metrics_common import (
    ROOT, _bead_rel_name, _git, _dt, _iter_jsonl, _pctl, task_day,
)
from agent_metrics_aggregate import _sessions_from_tasks

TASK_BEAD_CONFIDENCE = {"explicit": 1.0, "git": 0.8, "temporal": 0.5}
# tokens con guión (coffe-abc, coffe-dnx.5); case-insensitive. Sin NLP: el
# matcheo es literal y solo atribuye si el token existe en el índice de
# beads (by_id), así que el patrón amplio no inventa atribuciones.
BEAD_ID_RE = re.compile(r"\b([a-z][a-z0-9]*(?:-[a-z0-9]+)+(?:\.\d+)?)\b",
                        re.IGNORECASE)
def load_bead_records(repo_paths, prefixes=None):
    """Repos → registros de bead {id, repo, path, started_at, closed_at}
    desde .beads/issues.jsonl (misma fuente y mismo filtro de scope que
    build_bead_index). started_at/closed_at parseados a datetime UTC."""
    beads = []
    for path in repo_paths:
        name = _bead_rel_name(path, prefixes)
        jsonl = Path(path) / ".beads" / "issues.jsonl"
        if not jsonl.exists() or not _bead_in_scope(name):
            continue
        for it in _iter_jsonl(jsonl):
            if not isinstance(it, dict) or not it.get("id"):
                continue
            beads.append({"id": str(it["id"]), "repo": name, "path": Path(path),
                          "started_at": _dt(it.get("started_at")),
                          "closed_at": _dt(it.get("closed_at"))})
    return beads


def _git_mentioned_beads(repo_path, run=_git):
    """Ids de beads mencionados en el git del repo: subjects de commits
    (--all, último año) y nombres de rama. Un solo par de llamadas por repo."""
    ids = set()
    for args in (["log", "--all", "--since=1.year", "--format=%s"],
                 ["branch", "--all", "--format=%(refname:short)"]):
        out = run(args, repo_path)
        for line in (out or "").splitlines():
            for m in BEAD_ID_RE.finditer(line):
                ids.add(m.group(1).lower())
    return ids


def _session_repo(session, beads):
    """Repo de la sesión: proyecto (última componente del cwd) matcheado
    contra `<org>/<repo>` de los beads. None si no hay match único."""
    project = (session or {}).get("project")
    if not project:
        return None
    repos = {b["repo"] for b in beads
             if b["repo"] == project or b["repo"].endswith("/" + project)}
    return next(iter(repos)) if len(repos) == 1 else None


def _explicit_beads(t, by_id):
    """explicit: ids del prompt presentes en el índice de beads."""
    found = []
    for m in BEAD_ID_RE.finditer(t.get("prompt") or ""):
        b = by_id.get(m.group(1).lower())
        if b:
            found.append((b, "explicit"))
    return found


def _git_bead_ids(beads, repo, git_cache, run):
    """Ids de beads que el git del repo menciona, con caché por repo."""
    if repo not in git_cache:
        git_cache[repo] = _git_mentioned_beads(
            next(b["path"] for b in beads if b["repo"] == repo), run=run)
    return git_cache[repo]


def _in_bead_window(b, start, end):
    """La ventana acota qué tareas del repo toca el bead: sin ella, cada
    tarea heredaría todos los ids del git (ruido)."""
    if not b["started_at"] or b["started_at"] > end:
        return False
    return not b["closed_at"] or start <= b["closed_at"]


def _git_beads(t, beads, repo, git_ids):
    """git: el git del repo de la sesión menciona el id (rama o commit) y la
    tarea cae dentro de la ventana del bead."""
    found = []
    start = t["_start"]
    end = start + timedelta(seconds=t.get("span_s") or 0.0)
    for b in beads:
        if b["repo"] != repo or b["id"].lower() not in git_ids:
            continue
        if _in_bead_window(b, start, end):
            found.append((b, "git"))
    return found


def _temporal_beads(t, beads, repo, ses):
    """temporal: sin id, mismo repo, y el inicio de la tarea cae dentro de
    [started_at, closed_at] del bead (closed_at null = abierto)."""
    found = []
    if not repo or not ses:
        return found
    start = t["_start"]
    for b in beads:
        if b["repo"] != repo or not b["started_at"] or b["started_at"] > start:
            continue
        if b["closed_at"] and start > b["closed_at"]:
            continue
        found.append((b, "temporal"))
    return found


def _dedupe_beads(found, i, t):
    """Una fila por (id, método); la temporal declara su ventana."""
    seen = {}
    for b, method in found:
        seen.setdefault((b["id"], method), (b, method))
    rows = []
    for (_bid, method), (b, _) in seen.items():
        row = {"task": i, "session": t.get("_sid"), "bead": b["id"],
               "method": method, "confidence": TASK_BEAD_CONFIDENCE[method]}
        if method == "temporal":
            row["window"] = {"started_at": b["started_at"].isoformat(),
                             "closed_at": (b["closed_at"].isoformat()
                                           if b["closed_at"] else None)}
        rows.append(row)
    return rows


def attribute_task_beads(tasks, beads, run=_git):
    """Tareas × beads → filas de atribución [{task, session, bead, method,
    confidence, ...}] en orden de resolución explicit > git > temporal.

    - explicit: el prompt de la tarea contiene el id del bead (conf 1.0).
    - git: el git del repo de la sesión menciona el id (rama o commit) y la
      tarea cae dentro de la ventana del bead (conf 0.8).
    - temporal: sin id, mismo repo, y el inicio de la tarea cae dentro de
      [started_at, closed_at] del bead (closed_at null = abierto); conf 0.5
      y ventana declarada en la fila.
    """
    by_id = {b["id"].lower(): b for b in beads}
    git_cache = {}
    rows = []
    sessions = _sessions_from_tasks(tasks)
    for i, t in enumerate(tasks):
        ses = sessions[t["_sid"]] if t.get("_sid") is not None else None
        repo = _session_repo(ses, beads)
        found = _explicit_beads(t, by_id)
        if not found and repo:
            found = _git_beads(t, beads, repo,
                               _git_bead_ids(beads, repo, git_cache, run))
        if not found:
            found = _temporal_beads(t, beads, repo, ses)
        rows.extend(_dedupe_beads(found, i, t))
    return rows, sessions


SESSION_UUID_RE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def _spend_index(session_spend):
    """{session_id: fila} y {uuid embutido: fila} del reporte."""
    spend, spend_uuid = {}, {}
    for r in session_spend or []:
        if not (isinstance(r, dict) and r.get("session_id")):
            continue
        spend.setdefault(r["session_id"], r)
        # pi: el tracker usa el uuid desnudo; el reporte lo trae embutido
        # en el nombre de archivo de la sesión (`..._uuid`)
        for m in SESSION_UUID_RE.finditer(str(r["session_id"])):
            spend_uuid.setdefault(m.group(0), r)
    return spend, spend_uuid


def _session_cost(sid, sessions, spend_maps):
    """c(s) = session_spend[s].cost_effective (0.0 si no hay fila o es null)."""
    s = sessions[sid] if isinstance(sid, int) and 0 <= sid < len(sessions) else {}
    sid = s.get("session_id")
    row = next((m[sid] for m in spend_maps if sid in m), None)
    c = (row or {}).get("cost_effective")
    return float(c) if isinstance(c, (int, float)) else 0.0


def _split_bead_costs(rows, sessions, spend_maps):
    """s_beads = sid → {bead: peso} (peso = mayor confianza de las filas con
    coste de esa sesión hacia el bead); s_temporal = sid → beads temporales
    (solo cuentan, fuera del reparto); bead_cost = coste repartido por bead
    con peso de confianza (coffe-v7wn.5): share = c(s)·w/Σw."""
    s_beads = defaultdict(dict)
    s_temporal = defaultdict(set)
    for row in rows:
        if row["method"] in ("explicit", "git"):
            cur = s_beads[row["session"]].get(row["bead"])
            if cur is None or row["confidence"] > cur:
                s_beads[row["session"]][row["bead"]] = row["confidence"]
        else:
            s_temporal[row["session"]].add(row["bead"])
    cost = {sid: _session_cost(sid, sessions, spend_maps)
            for sid in set(s_beads) | set(s_temporal)}
    bead_cost = defaultdict(float)
    for sid, weights in s_beads.items():
        total_w = sum(weights.values())
        if not total_w:
            continue
        unit = cost[sid] / total_w
        for b, w in weights.items():
            bead_cost[b] += unit * w
    return s_beads, s_temporal, bead_cost


def _mark_splits(rows, s_beads):
    """Sesión en k > 1 beads con coste: split: true en las filas afectadas."""
    for row in rows:
        k = len(s_beads.get(row["session"]) or ())
        if row["method"] in ("explicit", "git") and k > 1:
            row["split"] = True


def _per_bead(rows, s_beads, s_temporal, bead_cost):
    per_bead = {}
    for b in {r["bead"] for r in rows}:
        per_bead[b] = {
            "cost_per_bead": round(bead_cost.get(b, 0.0), 8),
            "n_sessions": sum(1 for s in s_beads if b in s_beads[s]),
            "n_temporal": sum(1 for s in s_temporal if b in s_temporal[s]),
        }
    return per_bead


def compute_bead_costs(rows, sessions, session_spend):
    """Fórmula CLRT-005 (peso por confianza, coffe-v7wn.5). S(b) = sesiones
    atribuidas a b con method ∈ {explicit, git} (temporal solo cuenta);
    c(s) = session_spend[s].cost_effective (0.0 si no hay fila o es null).
    Sesión en k beads: c(s) repartido por peso de confianza w (share =
    c(s)·w/Σw, w = mayor confianza de sus filas hacia el bead) con split:
    true en las filas afectadas. Devuelve
    {bead: {cost_per_bead, n_sessions, n_temporal}} y el mapa sesión→beads
    con coste."""
    spend_maps = _spend_index(session_spend)
    s_beads, s_temporal, bead_cost = _split_bead_costs(rows, sessions, spend_maps)
    _mark_splits(rows, s_beads)
    return _per_bead(rows, s_beads, s_temporal, bead_cost), s_beads


NO_ACCEPTED_IN_MONTH_REASON = "no_accepted_beads_in_month"
NO_ATTRIBUTION_ROWS_REASON = "no_attribution_rows"


def _accepted_bead_ids(per_bead, beads):
    """Beads aceptadas (coffe-v7wn.5): cerrada (closed_at del ledger,
    convención `closed` de agent_metrics_beads) Y con aceptación de la
    atribución — cohort no ambigua de ops.completion reusada tal cual:
    n_sessions >= 1 (alguna sesión con atribución de coste) y
    n_temporal == 0. Beads sin
    filas de atribución no son aceptadas (no hay evidencia; no se infla el
    conteo)."""
    accepted = set()
    for b in beads:
        v = per_bead.get(b["id"]) or {}
        if b["closed_at"] and (v.get("n_sessions") or 0) >= 1 \
                and not (v.get("n_temporal") or 0):
            accepted.add(b["id"])
    return accepted


def _dominant_method(rows):
    """Método dominante de una cifra: el que más filas con coste aporta;
    empate → mayor confianza primero (explicit > git). Sin filas → None."""
    if not rows:
        return None
    counts = {}
    for r in rows:
        counts[r["method"]] = counts.get(r["method"], 0) + 1
    return max(counts, key=lambda m: (counts[m], TASK_BEAD_CONFIDENCE[m]))


def accepted_beads_block(rows, beads, per_bead, months=None, tz=None):
    """Figuras de aceptación (coffe-v7wn.5, métrica 11 del epic
    ops-continuity). Día de cada cifra = día de closed_at del bead (el
    evento de aceptación) en la TZ del reporte (`tz`, tzinfo del offset del
    metadata — mismo bucketing que el resto del reporte vía task_day);
    mes = mes UTC de closed_at (los meses de entrada vienen en UTC). El
    coste por mes = Σ cost_per_bead de las
    beads aceptadas cerradas en el mes (join muchos-a-muchos ya resuelto en
    per_bead: sesión→k beads ponderado por confianza, bead←varias sesiones
    sumadas). cost_per_bead del mes = coste / beads, null con razón
    'no_accepted_beads_in_month' si el mes no tiene (FPA-008: nunca 0).
    dominant_method = método con más filas con coste de las beads aceptadas
    (por mes y para la población completa). Filas temporal excluidas del
    coste siempre: % sobre todas las filas de atribución."""
    by_id = {b["id"]: b for b in beads}
    accepted = _accepted_bead_ids(per_bead, beads)
    cost_rows = defaultdict(list)
    temporal_rows = 0
    for r in rows:
        if r["method"] == "temporal":
            temporal_rows += 1
        else:
            cost_rows[r["bead"]].append(r)
    by_day, by_month = defaultdict(int), defaultdict(int)
    for bid in accepted:
        closed = by_id[bid]["closed_at"]
        # by_day en la TZ del reporte (task_day, convención del repo —
        # agent_metrics_ops_concurrency lo usa igual); by_month sigue en
        # UTC, como los meses de entrada.
        by_day[task_day({"_start": closed}, tz)] += 1
        by_month[closed.strftime("%Y-%m")] += 1
    month_cells = {}
    for m in sorted(set(months or ()) | set(by_month)):
        bids = [b for b in accepted
                if by_id[b]["closed_at"].strftime("%Y-%m") == m]
        if bids:
            cost = round(sum(per_bead[b]["cost_per_bead"] for b in bids), 8)
            month_cells[m] = {
                "beads": len(bids), "cost": cost,
                "cost_per_bead": round(cost / len(bids), 8),
                "dominant_method": _dominant_method(
                    [r for b in bids for r in cost_rows[b]]),
            }
        else:
            month_cells[m] = {"beads": 0, "cost": None, "cost_per_bead": None,
                              "reason": NO_ACCEPTED_IN_MONTH_REASON}
    block = {
        "definition": (
            "bead aceptada = cerrada (closed_at del ledger) Y cohort no "
            "ambigua de la atribución (n_sessions >= 1, n_temporal == 0); "
            "día = closed_at en la TZ del reporte, mes = mes UTC de "
            "closed_at (evento de aceptación); cost del mes = Σ "
            "cost_per_bead de las beads aceptadas del mes (reparto por "
            "confianza: explicit 1.0 / git 0.8, temporal excluido); "
            "cost_per_bead = cost / beads; dominant_method = método con más "
            "filas con coste (empate → mayor confianza)."),
        "provenance": "derived",
        "beads_attributed": len(per_bead),
        "total": len(accepted),
        "by_day": {d: by_day[d] for d in sorted(by_day)},
        "by_month": month_cells,
        "dominant_method": _dominant_method(
            [r for b in accepted for r in cost_rows[b]]),
    }
    if rows:
        block["temporal_rows_excluded_pct"] = round(
            100.0 * temporal_rows / len(rows), 1)
    else:
        block["reason"] = NO_ATTRIBUTION_ROWS_REASON
    return block


def build_task_beads_doc(tasks, repo_paths, **opts):
    """Dataset data/task_beads.json: filas de atribución, coste por bead y
    figuras de aceptación (coffe-v7wn.5, métrica 11).

    Opciones por keyword: `prefixes`, `session_spend`, `run`, `now`, `tz`
    (tzinfo del offset del metadata.timezone; None = UTC)."""
    prefixes = opts.get("prefixes")
    session_spend = opts.get("session_spend")
    run = opts.get("run", _git)
    now = opts.get("now")
    tz = opts.get("tz")
    beads = load_bead_records(repo_paths, prefixes)
    rows, sessions = attribute_task_beads(tasks, beads, run=run)
    per_bead, s_beads = compute_bead_costs(rows, sessions, session_spend)
    with_cost = sorted(v["cost_per_bead"] for v in per_bead.values()
                       if v["n_sessions"] >= 1)
    months = sorted({t["_start"].strftime("%Y-%m") for t in tasks})
    return {
        "metadata": {
            "generated_at": (now or datetime.now(timezone.utc)).isoformat(),
            "repo_roots": prefixes or ["~/para/areas/dev/gh"],
            "confidence": dict(TASK_BEAD_CONFIDENCE),
            "n_beads": len(beads),
            "resolution": (
                "explicit (id en el prompt de la tarea) > git (rama o commit "
                "del repo menciona el id, tarea dentro de la ventana del "
                "bead) > temporal (inicio de la tarea dentro de "
                "[started_at, closed_at] del bead, closed_at null = abierto, "
                "mismo repo)."),
            "temporal_window": (
                "[started_at, closed_at] del bead; techo de confianza 0.5 y "
                "ventana declarada en cada fila temporal"),
            "formula": (
                "S(b) = sesiones atribuidas a b con method ∈ {explicit, "
                "git}; cost_per_bead(b) = Σ c(s) con c(s) = "
                "session_spend[s].cost_effective; las filas temporal NO "
                "suman coste (solo n_temporal). Sesión en k beads: c(s) "
                "repartido por peso de confianza w (share = c(s)·w/Σw, w = "
                "mayor confianza de sus filas hacia el bead; explicit 1.0, "
                "git 0.8) con split: true. cost_per_bead_p50 = p50 sobre "
                "beads con |S(b)| >= 1; n_beads_sin_coste = beads con "
                "S(b) = ∅. accepted_beads (coffe-v7wn.5, métrica 11): bead "
                "aceptada = cerrada (closed_at) Y cohort no ambigua "
                "(n_sessions >= 1, n_temporal == 0); día de las cifras = "
                "closed_at en la TZ del reporte (task_day), mes = mes UTC "
                "de closed_at; cost del mes = Σ cost_per_bead de las beads "
                "aceptadas del mes; cost_per_bead del mes = cost / beads, "
                "null con razón 'no_accepted_beads_in_month' si el mes no "
                "tiene (FPA-008: nunca 0); temporal_rows_excluded_pct = % "
                "de filas de atribución que son temporal (nunca suman "
                "coste)."),
            "task_index": (
                "índice en la lista de tareas del tracker (mismo orden que "
                "agent_metrics tasks); session = índice en sessions[]"),
        },
        "task_beads": rows,
        "beads": [{"bead": k, **v} for k, v in sorted(per_bead.items())],
        "cost_per_bead_p50": round(_pctl(with_cost, 0.5), 8) if with_cost else None,
        "n_beads_sin_coste": len(beads) - len(with_cost),
        "accepted_beads": accepted_beads_block(rows, beads, per_bead,
                                               months=months, tz=tz),
    }


def _task_beads_schema_errors(doc):
    sys.path.insert(0, str(ROOT / "scripts"))
    from schema_validate import validate_against_schema  # noqa: PLC0415
    return validate_against_schema(
        doc, json.loads(TASK_BEADS_SCHEMA.read_text(encoding="utf-8")))
