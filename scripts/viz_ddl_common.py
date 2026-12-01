"""Módulo extraído de viz-ddl.py (decomposición, comportamiento idéntico):
constantes compartidas (vistas, títulos, esqueleto) y helpers de render.
"""
import html
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

DDL_SCHEMA = (Path(__file__).resolve().parent.parent / "specs"
              / "ddl-effect.schema.json")

# deep-link por hash (spec: '6 vistas ... deep-link por hash'); la default es
# la primera — hash inválido ignorado, nunca 404 blanco (patrón FPA-171).
VIEWS = ("adopcion", "dosis-respuesta", "pre-post", "lazo-feedback",
         "errores", "calidad")

VIEW_TITLES = {
    "adopcion": "Línea de adopción",
    "dosis-respuesta": "Dosis-respuesta",
    "pre-post": "Pre/post + DiD",
    "lazo-feedback": "Lazo de feedback",
    "errores": "Errores",
    "calidad": "Calidad",
}

# Reporte vacío (forma del schema v1): lo usa build_html cuando el análisis
# aún no tiene datos y es la base del esqueleto del tracker.
SKELETON_REPORT = {
    "metadata": {"generated_at": None, "seed_bootstrap": 42,
                 "managed_tools": [],
                 "fleet_definition": "repos charly-vibes con actividad en "
                                     "sesiones in-scope"},
    "repos": [],
    "monthly": [],
    "analysis": {"its": [], "did": [], "dose_response": []},
}


def esc(s):
    return html.escape(str(s), quote=True)


def prov_tag(tag):
    """Tag visible de procedencia (reported/derived/cached/missing)."""
    return (f'<span class="prov-tag" title="procedencia: {esc(tag)}">'
            f'{esc(tag)}</span>')


def fig(value_html, tag):
    """Envoltorio de cifra con provenance (patrón FPA-003)."""
    return f'<span class="fig" data-provenance="{esc(tag)}">{value_html}</span>'


def placeholder(view, report):
    """Vista sin implementar todavía (esqueleto coffe-31l)."""
    tiene_datos = bool(report.get("monthly") or report.get("repos"))
    msg = ("datos cargados — la vista llega en un ticket posterior"
           if tiene_datos else "sin datos")
    return (f'<p class="placeholder">Vista “{VIEW_TITLES[view]}": {msg}.'
            f'{prov_tag("missing")}</p>')


def _fmt(x, nd=2):
    return "n/a" if x is None else f"{x:.{nd}f}"


def _count_txt(v):
    """n None → '?': jamás el literal 'None' impreso como valor
    (coffe-tmm.11)."""
    return "?" if v is None else v


# coffe-tmm.11: los ids crudos del schema (métricas y razones) son contrato
# de datos/export; lo visible se humaniza (nombre + unidad en español) y el
# id crudo viaja en atributos data-* (data-metric / data-raw-reason). Lo
# desconocido pasa tal cual — nunca una traducción inventada.
_DDL_METRIC_LABELS = {
    "errors_api_per_100": "errores de API por 100 interacciones",
    "errors_terapia_per_100": "errores de terapia por 100 interacciones",
    "recovery_p50_interactions": "recuperación (p50 de interacciones)",
    "session_commit_latency_p50_h": "sesión→commit (horas, p50)",
    "revert_ratio": "fracción de commits revertidos",
    "fix_ratio": "fracción de tareas arregladas",
    "test_commit_ratio": "fracción de commits con tests",
    "ah_check_findings": "hallazgos de ah check",
    "ci_fail_rate": "fracción de runs de CI fallidos",
}

_DDL_REASON_LABELS = {
    "missing": "sin datos en el reporte",
    "n_insuficiente": "muestra insuficiente",
    "sin_varianza": "sin varianza en la muestra",
    "ventana_pre_insuficiente": "ventana pre-adopción insuficiente",
    "sin_meses_post": "sin meses post-adopción",
    "ventana_ma_trimestral_insuficiente":
        "media móvil trimestral sin ventana suficiente",
    "repo_gone": "repo eliminado (404)",
    "rate_limit": "la API devolvió límite de tasa",
}


def metric_label(mid):
    """Id crudo de métrica → rótulo humano con unidad (coffe-tmm.11)."""
    return _DDL_METRIC_LABELS.get(mid, mid)


def reason_label(rid):
    """Id crudo de razón → razón en español (coffe-tmm.11)."""
    return _DDL_REASON_LABELS.get(rid, rid)


def _na_cell(raw_reason=None):
    """Celda de ausencia (coffe-tmm.11, patrón FPA-008 _na_cell de
    viz_fpa_*): n/a con la razón en español — nunca un 0 ni una tasa
    inventada. La razón cruda del JSON queda inspeccionable en
    data-raw-reason (contrato de datos/export intacto)."""
    if raw_reason:
        return (f'<span class="fig" data-provenance="missing" '
                f'data-raw-reason="{esc(raw_reason)}">n/a '
                f'({esc(reason_label(raw_reason))})</span>')
    return '<span class="fig" data-provenance="missing">n/a</span>'


def _omitido_cell(raw_reason):
    """Celda de estimador omitido (ITS/DiD, coffe-tmm.11): la razón se
    lee en español y la cruda queda en data-raw-reason — nunca un delta
    0 disfrazado."""
    return (f'<span data-raw-reason="{esc(raw_reason)}">'
            f'omitido: {esc(reason_label(raw_reason))}</span>')


def _estimator_table(headers, rows_html, empty_msg):
    """Tabla de estimadores. Los headers son strings (se escapan) o
    tuplas (id_crudo, rótulo_humano) — coffe-tmm.11: el id viaja en
    data-metric y lo visible es nombre + unidad en español."""
    if not rows_html:
        return f'<p class="placeholder">{esc(empty_msg)}</p>'
    head = "".join(
        f'<th data-metric="{esc(h[0])}">{esc(h[1])}</th>'
        if isinstance(h, tuple) else f"<th>{esc(h)}</th>"
        for h in headers)
    body = "".join(rows_html)
    return (f'<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody>'
            f'</table>')


def _monthly_rows(report):
    """Filas de monthly[] ordenadas por (repo, mes) — reproducible."""
    return sorted(report.get("monthly") or [],
                  key=lambda r: (r.get("repo", ""), r.get("month", "")))


def _cell(row, field, nd=2, suffix=""):
    """Celda de panel con provenance (patrón FPA-003): valor con tag de src,
    None con su razón visible — distinto de un 0 real (spec). Dicts (clases
    de error de terapia) se desglosan clave a clave."""
    val = row.get(field)
    tag = (row.get("src") or {}).get(field) or "missing"
    if val is None:
        return _na_cell((row.get("reasons") or {}).get(field))
    if isinstance(val, dict):
        if not val:
            return fig("—", tag)  # {} = sin clases, distinto de missing
        inner = ", ".join(f"{esc(k)} {v:.{nd}f}"
                          for k, v in sorted(val.items()))
        return fig(inner, tag)
    return fig(f"{val:.{nd}f}{suffix}", tag)


def its_rows_html(its):
    """Filas ITS (coffe-ktu): delta con IC bootstrap y n visibles; omitidos
    con reason explícito — nunca delta 0 disfrazado (spec)."""
    rows = []
    for e in its:
        mid = e.get("metric", "?")
        label = (f"{esc(e.get('repo', '?'))} · "
                 f'<span data-metric="{esc(mid)}">'
                 f"{esc(metric_label(mid))}</span>")
        if e.get("delta") is None:
            rows.append(
                f"<tr><td>{label}</td>"
                f"<td colspan='3'>"
                f"{_omitido_cell(e.get('reason', 'sin razón'))}</td>"
                f"</tr>")
            continue
        rows.append(
            f"<tr><td>{label}</td>"
            f"<td>{fig(_fmt(e['delta']), 'derived')}</td>"
            f"<td>IC 95%: {_fmt(e.get('ci_low'))} … {_fmt(e.get('ci_high'))}</td>"
            f"<td>n_pre {_count_txt(e.get('n_pre'))} · "
            f"n_post {_count_txt(e.get('n_post'))}</td>"
            f"</tr>")
    return rows


def did_rows_html(did_rows):
    """Filas DiD (coffe-470): punto + IC bootstrap, n de cada celda visible;
    regla dura n<3 → omitido con reason, el punto no se grafica (anti-anécdota)."""
    rows = []
    for e in did_rows:
        mid = e.get("metric", "?")
        label = (f'<span data-metric="{esc(mid)}">'
                 f"{esc(metric_label(mid))}</span>")
        if e.get("did") is None:
            rows.append(
                f"<tr><td>{label}</td>"
                f"<td colspan='3'>"
                f"{_omitido_cell(e.get('reason', 'sin razón'))}</td>"
                f"</tr>")
            continue
        rows.append(
            f"<tr><td>{label}</td>"
            f"<td>{fig(_fmt(e['did']), 'derived')}</td>"
            f"<td>IC 95%: {_fmt(e.get('ci_low'))} … {_fmt(e.get('ci_high'))}</td>"
            f"<td>Δ trat {_fmt(e.get('delta_treatment'))} · "
            f"Δ ctrl {_fmt(e.get('delta_control'))}</td>"
            f"<td>n_treatment: {_count_txt(e.get('n_treatment'))} · "
            f"n_control: {_count_txt(e.get('n_control'))}</td>"
            f"</tr>")
    return rows
