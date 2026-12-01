#!/usr/bin/env python3
"""Refresca los bloques CHECK-DOCS y CTX-DOCS del README con las cifras del
reporte actual y deriva del disco la columna Tamaño de la tabla de datos
generados (coffe-c15.11: match por ruta de archivo, formato humano tipo
6.8M — así los tamaños no vuelven a quedar stale tras una regeneración).

Reutiliza `expected_doc_figures()` de `scripts/viz-fpa.py` vía importlib —
misma función que valida `--check-docs` (FPA-143), así el bloque queda
siempre en sync con `data/usage_report_v3.json` sin edición manual.
CTX-DOCS (coffe-v5f): cifras de context_metrics desde
`expected_ctx_figures()` de `scripts/viz-ctx.py` — misma fuente que
`viz-ctx.py --check-docs`.

Lo usa el job nocturno (`scripts/nightly-update.sh`); también a mano tras
regenerar el reporte. Sin argumentos: escribe README.md in-place.
"""
import importlib.util
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
REPORT = ROOT / "data" / "usage_report_v3.json"


def load_viz_fpa():
    """Importa scripts/viz-fpa.py (nombre con guion, no importable directo)."""
    spec = importlib.util.spec_from_file_location(
        "viz_fpa", ROOT / "scripts" / "viz-fpa.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_viz_ctx():
    """Importa scripts/viz-ctx.py (coffe-v5f: bloque CTX-DOCS)."""
    spec = importlib.util.spec_from_file_location(
        "viz_ctx", ROOT / "scripts" / "viz-ctx.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _update_ctx_block(text: str, report) -> tuple[str, bool]:
    """Actualiza el bloque CTX-DOCS (coffe-v5f); devuelve (texto, cambió)."""
    viz_ctx = load_viz_ctx()
    ctx_expected = viz_ctx.expected_ctx_figures(report)
    ctx_block = "\n" + "".join(f"- {k}: {v}\n" for k, v in ctx_expected.items())
    if viz_ctx.CTX_DOC_BEGIN not in text or viz_ctx.CTX_DOC_END not in text:
        return text, False
    newer = re.sub(
        re.escape(viz_ctx.CTX_DOC_BEGIN) + r".*?" + re.escape(viz_ctx.CTX_DOC_END),
        lambda m: viz_ctx.CTX_DOC_BEGIN + ctx_block + viz_ctx.CTX_DOC_END,
        text, flags=re.S)
    if newer != text:
        print("README: bloque CTX-DOCS actualizado")
        return newer, True
    print("README: bloque CTX-DOCS ya estaba en sync")
    return text, False


DATA_ROW = re.compile(r"^\| `([^`]+)` \|([^|]*)\|")
SIZE_CELL = re.compile(r"[~≤≥]?\s*[\d.]+\s*[BKMG]?B?|—|-")

# coffe-fhwn: fila del README que describe la salida del estimador v0; el
# prefijo es estable, el resto de la fila no se toca.
ESTIMATOR_ROW_PREFIX = "`docs/model-cost-estimate-v0.md`"
ESTIMATOR_DATE_RE = re.compile(r"generada a mano el \d{4}-\d{2}-\d{2}")


def _refresh_estimator_date(text: str, json_path: Path) -> tuple[str, bool]:
    """Deriva la fecha de regeneración del estimador (coffe-fhwn): lee
    `.generated` (ISO datetime) de docs/model-cost-estimate-v0.json y
    reescribe 'generada a mano el YYYY-MM-DD' → 'regenerada el YYYY-MM-DD'
    en la fila del README. Idempotente; sin `.generated` válido, no toca.
    """
    try:
        generated = json.loads(json_path.read_text()).get("generated")
    except (OSError, ValueError):
        return text, False
    if not generated:
        return text, False
    day = str(generated)[:10]
    changed = False
    lines = []
    for line in text.split("\n"):
        if line.startswith(f"| {ESTIMATOR_ROW_PREFIX}"):
            new_line = ESTIMATOR_DATE_RE.sub(f"regenerada el {day}", line)
            changed = changed or new_line != line
            line = new_line
        lines.append(line)
    return "\n".join(lines), changed


def _human_size(n: int) -> str:
    """Bytes → formato humano tipo 6.8M (unidades binarias, 1 decimal en M
    y en K sub-10; sobre 10K se redondea a entero, como en el README)."""
    if n >= 1024 * 1024:
        return f"{n / (1024 * 1024):.1f}M"
    if n >= 10 * 1024:
        return f"{n / 1024:.0f}K"
    if n >= 1024:
        return f"{n / 1024:.1f}K"
    return f"{n}B"


def _refresh_data_table_sizes(text: str) -> tuple[str, bool]:
    """Reescribe la columna Tamaño de la tabla de datos generados
    (coffe-c15.11) matcheando cada fila por la ruta del archivo. Solo toca
    filas de 3 columnas (Archivo | Tamaño | Contenido) con ruta `data/`
    existente en disco: las tablas de 2 columnas (scripts, documentos — la
    celda 2 ahí es prosa, no Tamaño) y los archivos ausentes (checkout sin
    derivados) quedan como están. Idempotente: si nada cambió, no escribe.
    """
    lines = text.split("\n")
    changed = False
    for i, line in enumerate(lines):
        if line.count("|") < 4:
            continue  # tabla de 2 columnas (Archivo | Contenido): sin Tamaño
        m = DATA_ROW.match(line)
        if not m:
            continue
        rel = m.group(1)
        if not rel.startswith("data/"):
            continue  # tabla de scripts: la celda 2 es Propósito, no Tamaño
        path = ROOT / rel
        if not path.is_file():
            continue
        size = _human_size(path.stat().st_size)
        cells = line.split("|")
        if not SIZE_CELL.fullmatch(cells[2].strip()):
            continue  # celda 2 con prosa: no es una tabla con Tamaño
        if cells[2].strip() == size:
            continue  # ya estaba en sync
        cells[2] = f" {size} "
        lines[i] = "|".join(cells)
        changed = True
    return "\n".join(lines), changed


def main() -> int:
    report = json.loads(REPORT.read_text())
    viz_fpa = load_viz_fpa()
    expected = viz_fpa.expected_doc_figures(report)

    text = README.read_text()
    if viz_fpa.DOC_BEGIN not in text or viz_fpa.DOC_END not in text:
        print("README sin bloque CHECK-DOCS; no se toca", file=sys.stderr)
        return 1

    # Tamaños derivados del disco (coffe-c15.11), antes de los bloques.
    text, sizes_changed = _refresh_data_table_sizes(text)
    # Fecha del estimador derivada del .json (coffe-fhwn).
    text, est_changed = _refresh_estimator_date(
        text, ROOT / "docs" / "model-cost-estimate-v0.json")
    if est_changed:
        print("README: fecha del estimador regenerada desde .generated")

    block = "\n" + "".join(f"- {k}: {v}\n" for k, v in expected.items())
    new_text = re.sub(
        re.escape(viz_fpa.DOC_BEGIN) + r".*?" + re.escape(viz_fpa.DOC_END),
        lambda m: viz_fpa.DOC_BEGIN + block + viz_fpa.DOC_END,
        text, flags=re.S)
    changed = False
    if new_text != text:
        print("README: bloque CHECK-DOCS actualizado")
        text = new_text
        changed = True
    else:
        print("README: bloque CHECK-DOCS ya estaba en sync")
    # CTX-DOCS (coffe-v5f): cifras de contexto desde viz-ctx.py
    try:
        new_text, ctx_changed = _update_ctx_block(text, report)
        text = new_text
        changed = changed or ctx_changed
    except (OSError, ValueError) as e:
        print(f"aviso: CTX-DOCS no actualizado: {e}", file=sys.stderr)
    if sizes_changed or est_changed:
        print("README: tamaños de la tabla de datos actualizados"
              if sizes_changed else
              "README: fecha del estimador derivada del .json")
        changed = True
    if changed:
        README.write_text(text)
    else:
        print("README: ya estaba en sync")
    return 0


if __name__ == "__main__":
    sys.exit(main())