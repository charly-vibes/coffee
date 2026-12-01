"""Módulo extraído de viz-ddl.py (decomposición, comportamiento idéntico):
las 6 vistas del dashboard y su dispatcher.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from viz_ddl_common import (VIEW_TITLES, _cell, _count_txt, _estimator_table,
                            _fmt, _monthly_rows, _na_cell, did_rows_html,
                            esc, fig, its_rows_html, metric_label, placeholder,
                            prov_tag, reason_label)


def view_adopcion(report):
    """Vista línea de adopción (coffe-het 5.2): timeline por repo, fechas
    null visibles como 'sin señal' (patrón FPA-008) — nunca fecha imputada."""
    repos = report.get("repos") or []
    if not repos:
        return (f'<h2>{esc(VIEW_TITLES["adopcion"])}</h2>'
                f'<p class="placeholder">Adopción: sin datos</p>')
    ordenados = sorted(
        repos,
        key=lambda r: (r.get("adoption", {}).get("first_ddl_commit") is None,
                       r.get("adoption", {}).get("first_ddl_commit") or ""))
    rows = []
    for r in ordenados:
        a = r.get("adoption", {})
        fecha = a.get("first_ddl_commit")
        badge = ""
        if r.get("is_outlier"):
            badge = ' <span class="badge">outlier</span>'
        elif r.get("is_control"):
            badge = ' <span class="badge">control</span>'
        dose = a.get("dose")
        dose_cell = (fig(_fmt(dose), "reported") if dose is not None
                     else fig("sin señal", "missing"))
        first = (esc(fecha) if fecha
                 else fig("sin señal", "missing"))
        rows.append(
            f'<tr data-repo="{esc(r.get("repo", "?"))}">'
            f'<td>{esc(r.get("repo", "?"))}{badge}</td>'
            f"<td>{first}</td>"
            f"<td>{dose_cell}</td></tr>")
    return (f'<h2>{esc(VIEW_TITLES["adopcion"])}</h2>'
            "<p>Primer commit de <code>.ddl/</code> por repo (fechas null "
            "visibles — sin imputación):</p>"
            f'<table><thead><tr><th>repo</th><th>primer commit .ddl/</th>'
            f'<th>dosis</th></tr></thead><tbody>{"".join(rows)}</tbody></table>')


def _scatter_svg(points, y_label="outcome"):
    """Scatter dosis × outcome en SVG inline, sin librerías. Ejes fijos:
    dosis 0–1 con ticks, outcome auto-escala al rango de los puntos.

    coffe-tmm.4 (CLAR-001): cada scatter lleva 2 ejes identificados con
    ticks numéricos y la unidad del outcome; cada punto es inspeccionable
    por teclado (tabindex + aria-label) y toque (<title>) con repo, dosis
    y outcome. Outcome constante → los puntos se alinean en la banda media
    y el eje lo declara (limitación, no eje inventado)."""
    W, H, PAD = 320, 190, 34
    outcomes = [p["outcome"] for p in points]
    if not outcomes:  # rho sin puntos: placeholder, nunca crash (regen real)
        return ('<p class="placeholder">Scatter sin puntos graficables'
                "(outcome/dose null)</p>")
    lo, hi = min(outcomes), max(outcomes)
    constante = lo == hi
    span = hi - lo
    X0, Y0, X1, Y1 = PAD, PAD, W - PAD, H - PAD
    dots = []
    for p in points:
        x = X0 + p["dose"] * (X1 - X0)
        y = (H - PAD - (p["outcome"] - lo) / span * (Y1 - Y0)) if span \
            else (Y0 + Y1) / 2
        label = (f'{p["repo"]}: dosis {p["dose"]:g} · '
                 f'outcome {p["outcome"]:.2f} {y_label}')
        dots.append(f'<circle class="scatter-pt" cx="{x:.1f}" '
                    f'cy="{y:.1f}" r="4" tabindex="0" role="img" '
                    f'aria-label="{esc(label)}">'
                    f'<title>{esc(label)}</title></circle>')
    # ejes (coffe-tmm.4: 2 ejes identificados, nunca puntos sueltos)
    axes = (f'<line class="ddl-axis" x1="{X0}" y1="{Y0}" x2="{X0}" y2="{Y1}"/>'
            f'<line class="ddl-axis" x1="{X0}" y1="{Y1}" x2="{X1}" y2="{Y1}"/>')
    # ticks de dosis: 0 / 0.5 / 1 (dosis 0–1 explícita)
    ticks = []
    for f in (0.0, 0.5, 1.0):
        x = X0 + f * (X1 - X0)
        ticks.append(f'<text class="ddl-tick" x="{x:.1f}" y="{Y1 + 12}" '
                     f'text-anchor="middle">{f:g}</text>')
    ticks.append(f'<text class="ddl-unit" x="{(X0 + X1) / 2:.1f}" '
                 f'y="{Y1 + 26}" text-anchor="middle">dosis (0–1)</text>')
    # ticks del outcome: rango leíble (constante → el valor único, centrado)
    if constante:
        ym = (Y0 + Y1) / 2
        ticks.append(f'<text class="ddl-tick" x="{X0 - 4}" y="{ym + 3:.1f}" '
                     f'text-anchor="end">{lo:.2f}</text>')
    else:
        for v in (lo, (lo + hi) / 2, hi):
            y = Y1 - (v - lo) / span * (Y1 - Y0)
            ticks.append(f'<text class="ddl-tick" x="{X0 - 4}" y="{y + 3:.1f}" '
                         f'text-anchor="end">{v:.2f}</text>')
    ylab = esc(y_label)
    ticks.append(f'<text class="ddl-unit" x="{X0}" y="12">{ylab}'
                 + (" (outcome constante)" if constante else "")
                 + "</text>")
    return (f'<svg class="ddl-chart" width="{W}" height="{H}" '
            f'role="img" aria-label="scatter dosis-respuesta">'
            f'{axes}{"".join(ticks)}{"".join(dots)}</svg>')


# coffe-tmm.4: unidad del outcome por métrica, en lenguaje llano; lo que no
# está acá usa el nombre de la métrica (nunca un eje sin unidad).
_DDL_OUTCOME_UNITS = {
    "ah_check_findings": "hallazgos AH por 100 inter",
    "ci_fail_rate": "fracción de runs con CI fallida",
    "revert_ratio": "fracción de commits revertidos",
    "fix_ratio": "fracción de tareas arregladas",
    "test_commit_ratio": "fracción de commits con tests",
    "errors_api_per_100": "errores de API por 100 inter",
    "recovery_p50_interactions": "interacciones hasta recuperar (p50)",
    "session_commit_latency_p50_h": "horas de sesión hasta commit (p50)",
}


def _dose_block(e):
    """Un bloque de dosis-respuesta: placeholder si n<3 o sin rho (regla dura
    anti-anécdota), scatter + rho visibles si se grafica.

    coffe-tmm.4: n, asociación y limitación causal en lenguaje llano; no se
    inventa significancia (el ρ se muestra sin p-valor)."""
    mid = e.get("metric", "?")
    # coffe-tmm.11: el heading muestra nombre + unidad; el id crudo queda
    # en data-metric (contrato de datos/export intacto).
    label = esc(metric_label(mid))
    rho = e.get("spearman_rho")
    if rho is None or (e.get("n") or 0) < 3:
        reason = e.get("reason", "n_insuficiente")
        # la razón cruda queda inspeccionable; lo visible es español
        return (f'<p class="placeholder" data-metric="{esc(mid)}" '
                f'data-raw-reason="{esc(reason)}">{label}: '
                f'no graficada ({esc(reason_label(reason))}), '
                f'n = {_count_txt(e.get("n"))}</p>')
    points = [p for p in (e.get("points") or [])
              if p.get("dose") is not None
              and p.get("outcome") is not None]
    y_label = _DDL_OUTCOME_UNITS.get(e.get("metric"), e.get("metric", "outcome"))
    if rho > 0:
        lectura = ("a mayor dosis, mayor outcome (correlación; no prueba "
                   "causalidad)")
    elif rho < 0:
        lectura = ("a mayor dosis, menor outcome (correlación; no prueba "
                   "causalidad)")
    else:
        lectura = "sin asociación monótona detectada con este n"
    return (f'<div class="scatter-block" data-metric="{esc(mid)}">'
            f"<h3>{label}</h3>"
            f"{fig(f'ρ = {rho:.2f} · n = {e["n"]} — {lectura}', 'reported')}"
            f"{_scatter_svg(points, y_label=y_label)}</div>")


def view_dosis_respuesta(report):
    """Vista dosis-respuesta (coffe-het 5.3): scatter con n por punto;
    regla dura — celdas con n < 3 o sin rho no se grafican, quedan marcadas
    (anti-anécdota, spec)."""
    entries = (report.get("analysis") or {}).get("dose_response") or []
    blocks = [_dose_block(e) for e in entries]
    if not blocks:
        blocks = ['<p class="placeholder">Dosis-respuesta: sin datos</p>']
    return (f'<h2>{esc(VIEW_TITLES["dosis-respuesta"])}</h2>'
            + "\n".join(blocks))


def view_pre_post(report):
    """Vista pre/post + DiD (coffe-470): ITS por repo (coffe-ktu) arriba,
    DiD por métrica con IC bootstrap abajo. Provenance derived en toda cifra."""
    analysis = report.get("analysis") or {}
    its = _estimator_table(
        ["repo · métrica", "delta", "IC bootstrap", "n"],
        its_rows_html(analysis.get("its") or []),
        "ITS: sin datos")
    did = _estimator_table(
        ["métrica", "DiD", "IC bootstrap", "deltas", "n"],
        did_rows_html(analysis.get("did") or []),
        "DiD: sin datos")
    return (f'<h2>{esc(VIEW_TITLES["pre-post"])}</h2>'
            f"<p>Serie interrumpida por repo (media móvil trimestral, "
            f"IC bootstrap seed fija):</p>{its}"
            f"<p>Diferencia-en-diferencias 2×2 contra control "
            f"(IC bootstrap sobre deltas por repo):</p>{did}")


def _recovery_cell(r):
    """Celda de recuperación: p50 con n y tasa de censura visibles; None
    delega a _cell (razón visible — nunca 0 fake, spec)."""
    p50 = r.get("recovery_p50_interactions")
    if p50 is None:
        return _cell(r, "recovery_p50_interactions")
    tag = (r.get("src") or {}).get("recovery_p50_interactions", "missing")
    n = r.get("recovery_n")
    cens = r.get("recovery_censored_rate")
    det = (" (n: " + (str(n) if n is not None else "?")
           + ", censura "
           + (f"{cens:.0%}" if cens is not None else "n/a") + ")")
    return fig(f"{p50:.2f} inter{esc(det)}", tag)


def _ci_cell(r):
    """Celda de CI fallida: la tasa con runs f/t entre paréntesis cuando hay
    denominador; None delega a _cell (razón visible)."""
    if r.get("ci_fail_rate") is None:
        return _cell(r, "ci_fail_rate")
    runs_t, runs_f = r.get("runs_total"), r.get("runs_failed")
    runs = (f" ({int(runs_f)}/{int(runs_t)})"
            if runs_t is not None and runs_f is not None else "")
    return fig(f"{r['ci_fail_rate']:.2f}{esc(runs)}",
               (r.get("src") or {}).get("ci_fail_rate", "missing"))


def view_lazo_feedback(report):
    """Vista lazo de feedback (coffe-46h 5.5): recovery (p50 con n y tasa de
    censura visibles — spec 'recuperación con censura visible'), latencia
    sesión→commit y CI fallida con runs; null con razón, nunca 0 fake."""
    rows = _monthly_rows(report)
    if not rows:
        return (f'<h2>{esc(VIEW_TITLES["lazo-feedback"])}</h2>'
                '<p class="placeholder">Lazo de feedback: sin datos'
                f'{prov_tag("missing")}</p>')
    trs = []
    for r in rows:
        trs.append(
            f'<tr data-repo="{esc(r.get("repo", "?"))}">'
            f'<td>{esc(r.get("repo", "?"))}</td><td>{esc(r.get("month", ""))}</td>'
            f"<td>{_recovery_cell(r)}</td>"
            f"<td>{_cell(r, 'session_commit_latency_p50_h', suffix=' h')}</td>"
            f"<td>{_ci_cell(r)}</td></tr>")
    return (f'<h2>{esc(VIEW_TITLES["lazo-feedback"])}</h2>'
            "<p>Ciclo error→recuperación, sesión→commit y CI por repo × mes "
            "(null con razón — nunca 0 fake):</p>"
            + _estimator_table(["repo", "mes", "recuperación (p50 inter)",
                            "sesión→commit", "CI fallida"],
                           trs, "Lazo de feedback: sin datos"))


def view_errores(report):
    """Vista errores (coffe-46h 5.5): tasas por 100 interacciones con el
    denominador en el mismo row (spec 'denominador siempre presente') y
    clases de terapia desglosadas."""
    rows = _monthly_rows(report)
    if not rows:
        return (f'<h2>{esc(VIEW_TITLES["errores"])}</h2>'
                '<p class="placeholder">Errores: sin datos'
                f'{prov_tag("missing")}</p>')
    trs = []
    for r in rows:
        # coffe-tmm.11: denominador None es n/a (con razón) — jamás el
        # literal None, un 0 fake ni una tasa inventada.
        inter = r.get("interactions")
        inter_cell = (esc(str(inter)) if inter is not None
                      else _na_cell((r.get("reasons") or {}).get("interactions")))
        trs.append(
            f'<tr data-repo="{esc(r.get("repo", "?"))}">'
            f'<td>{esc(r.get("repo", "?"))}</td><td>{esc(r.get("month", ""))}</td>'
            f"<td>{inter_cell}</td>"
            f"<td>{_cell(r, 'errors_api_per_100')}</td>"
            f"<td>{_cell(r, 'errors_terapia_per_100')}</td></tr>")
    return (f'<h2>{esc(VIEW_TITLES["errores"])}</h2>'
            "<p>Errores por 100 interacciones (el denominador va en el row):</p>"
            + _estimator_table(
                ["repo", "mes", "interacciones",
                 ("errors_api_per_100",
                  "errores de API por 100 interacciones"),
                 ("errors_terapia_per_100",
                  "errores de terapia por 100 interacciones")],
                trs, "Errores: sin datos"))


def view_calidad(report):
    """Vista calidad (coffe-46h 5.5): los 4 proxies lado a lado — revert,
    fix, test/commit y ah_check — sin score compuesto ponderado (spec
    'sin score inventado'). Cada bias está declarado en la guía."""
    rows = _monthly_rows(report)
    if not rows:
        return (f'<h2>{esc(VIEW_TITLES["calidad"])}</h2>'
                '<p class="placeholder">Calidad: sin datos'
                f'{prov_tag("missing")}</p>')
    trs = []
    for r in rows:
        trs.append(
            f'<tr data-repo="{esc(r.get("repo", "?"))}">'
            f'<td>{esc(r.get("repo", "?"))}</td><td>{esc(r.get("month", ""))}</td>'
            f"<td>{_cell(r, 'revert_ratio')}</td>"
            f"<td>{_cell(r, 'fix_ratio')}</td>"
            f"<td>{_cell(r, 'test_commit_ratio')}</td>"
            f"<td>{_cell(r, 'ah_check_findings', nd=0)}</td></tr>")
    return (f'<h2>{esc(VIEW_TITLES["calidad"])}</h2>'
            "<p>Cuatro proxies separados — <strong>sin score compuesto</strong> "
            "(combinarlos inventaría una métrica que no medimos):</p>"
            + _estimator_table(
                ["repo", "mes",
                 ("revert_ratio", "fracción de commits revertidos"),
                 ("fix_ratio", "fracción de tareas arregladas"),
                 ("test_commit_ratio", "fracción de commits con tests"),
                 ("ah_check_findings", "hallazgos de ah check")],
                trs, "Calidad: sin datos"))


def view_html(view, report):
    """Dispatcher de vistas: las implementadas renderizan su contenido, el
    resto cae al placeholder del esqueleto (los tickets het/46h/8yf van
    enchufando las suyas acá)."""
    if view == "pre-post":
        return view_pre_post(report)
    if view == "adopcion":
        return view_adopcion(report)
    if view == "dosis-respuesta":
        return view_dosis_respuesta(report)
    if view == "lazo-feedback":
        return view_lazo_feedback(report)
    if view == "errores":
        return view_errores(report)
    if view == "calidad":
        return view_calidad(report)
    return placeholder(view, report)


def sections_html(report):
    from viz_ddl_common import VIEWS
    out = []
    for i, v in enumerate(VIEWS):
        hidden = "" if i == 0 else " hidden"
        out.append(f'<section class="view" id="{v}" data-view="{v}"'
                   f'{hidden}>{view_html(v, report)}</section>')
    return "\n".join(out)
