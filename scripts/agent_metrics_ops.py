"""Purpose: métricas de continuidad operativa (bloque `ops`) para
data/agent_metrics.json — epic coffe-a5v, hijo coffe-9ia.

Responsibilities: calcular p50/p90/p95 de latencia por fuente/proveedor/modelo
sobre TODA la población de turnos con duración (sin sampling, reemplaza el
muestreo CORR-005 para ops), derivar proveedor con el bloque `model_mapping`
de config/fpa.json (misma convención que usage-report, no un segundo mapeo),
exponer la métrica 11 del epic (ops.cost_per_bead, coffe-v7wn.5: coste por
bead aceptada por mes, con método dominante y % de filas temporales
excluidas del coste) y fusionar el bloque `ops` en el dataset del tracker
validando contra el schema.

Rationale: la decisión de compra necesita p95 real; el sampling existente cubre
11.8%. Reusar los loaders de agent_metrics_turns evita un segundo parser; el
bloque `ops` se mergea (no se pisa) para que los hijos siguientes del epic
agreguen sus claves sin reescribir este módulo. ops.cost_per_bead es
visibilidad, no recálculo: las cifras las calcula agent_metrics_attr
(accepted_beads en data/task_beads.json, bead aceptada = cerrada Y cohort no
ambigua de la atribución) y acá se exponen con provenance derived y coverage
por fuente; sin beads aceptadas → null con razón, nunca 0 (FPA-008).

Corrida: después de agent-metrics-tracker.py (el tracker escribe el dataset sin
`ops`; este script lo agrega). El wiring al nightly es del hijo coffe-izd.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from agent_metrics_common import OUT, ROOT, SCHEMA, load_config  # noqa: E402
from agent_metrics_turns import load_claude_turns, load_pi_turns  # noqa: E402
from agent_metrics_beads import TASK_BEADS_OUT  # noqa: E402

NO_DURATION_REASON = "no_duration_signal"
NO_ACCEPTED_REASON = "no_accepted_beads"
LATENCY_PCTLS = (0.50, 0.90, 0.95)


# ----------------------------------------------------------------------
# Utilidades puras
# ----------------------------------------------------------------------

def percentile(sorted_vals, q):
    """Percentil q (0..1) con interpolación lineal; [] → None."""
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = (len(sorted_vals) - 1) * q
    lo = int(pos)
    frac = pos - lo
    if lo + 1 >= len(sorted_vals):
        return float(sorted_vals[-1])
    return float(sorted_vals[lo]) + frac * float(sorted_vals[lo + 1] - sorted_vals[lo])


def latency_stats(durs_ms, turns_total):
    """Stats de latencia para una celda (fuente×modelo o proveedor).

    durs_ms: duraciones en ms de los turnos CON señal; turns_total: todos los
    turnos assistant de la celda (con y sin señal) → coverage_pct.
    Sin señal en absoluto → null con razón (nunca 0 fake).
    """
    base = {"n": len(durs_ms),
            **{f"p{int(q * 100)}_ms": percentile(sorted(durs_ms), q) for q in LATENCY_PCTLS},
            "turns_total": turns_total,
            "coverage_pct": round(100.0 * len(durs_ms) / turns_total, 1) if turns_total else 0.0}
    if not durs_ms:
        base["reason"] = NO_DURATION_REASON
    return base


def compile_mapping(entries):
    """Compila el bloque model_mapping (config o fallback) → [(regex, family,
    version)] ordenado por priority. Fail loud ante entradas malformadas:
    un mapeo roto clasificaría todo a 'other' en silencio."""
    import usage_state  # noqa: PLC0415 — misma fuente que usage-report

    if entries is None:
        return list(usage_state._MODEL_MAPPING)
    return usage_state._compile_model_mapping(entries)


def provider_for(model_id, mapping):
    """Familia (proveedor) del model_id: primera entrada por priority ascendente
    cuyo pattern matchea; sin match → 'other' (convención del model_mapping)."""
    for pat, family, _ver in mapping:
        if pat.search(model_id or ""):
            return family
    return "other"


def merge_ops(doc, ops_slice):
    """Fusiona un slice (ej. {'latency': ...}) en doc['ops'] sin pisar las
    claves que otros hijos del epic ya escribieron."""
    doc.setdefault("ops", {}).update(ops_slice)
    return doc


SCHEMA_PATH = ROOT / "specs" / "agent-metrics.schema.json"


def load_fpa_inputs(path=None):
    """Fix-up del orquestador (tras coffe-2h7/93vb): config de
    agent_metrics_common SOLO lee el bloque `agent_behavior` de fpa.json, así
    que las claves top-level nuevas (tier_cliffs, attention) no llegaban a
    los slices. Los slices las leen de inputs["fpa"]. Archivo ausente o
    inválido → {} con warning loud (no silencioso)."""
    try:
        import fpa_config  # noqa: PLC0415 — igual que schema_validate
        return fpa_config.load_fpa_config(path) if path \
            else fpa_config.load_fpa_config()
    except (OSError, ValueError) as exc:
        print("warning: fpa.json no disponible (" + str(exc) + ")"
              " — inputs['fpa']={}", file=sys.stderr)
        return {}


def run_slice(slice_name, compute, inputs_extra=None):
    """Contrato uniforme de slice (epic coffe-a5v): carga el dataset y el
    model_mapping, computa el slice con compute(inputs), hace merge, valida
    contra el schema y escribe. Devuelve (doc, slice) o levanta.

    compute(inputs) recibe {'doc', 'mapping', 'config', 'root', 'fpa'} y el
    contenido de inputs_extra (paths, loaders propios del slice). `config` es
    el bloque agent_behavior (agent_metrics_common.load_config); `fpa` es el
    config fpa.json completo (tier_cliffs, attention, ...). El slice devuelto
    va bajo ops[slice_name]."""
    doc = json.loads(OUT.read_text(encoding="utf-8"))
    cfg = load_config()
    mapping = compile_mapping((cfg.get("model_mapping") or {}).get("entries"))
    inputs = {"doc": doc, "mapping": mapping, "config": cfg, "root": ROOT,
              "fpa": load_fpa_inputs()}
    if inputs_extra:
        inputs.update(inputs_extra)
    slice_data = compute(inputs)
    merge_ops(doc, {slice_name: slice_data})
    from schema_validate import validate_against_schema  # noqa: PLC0415
    errors = validate_against_schema(doc, json.loads(SCHEMA.read_text(encoding="utf-8")))
    if errors:
        for e in errors[:5]:
            print(f"schema: {e}", file=sys.stderr)
        raise SystemExit(1)
    write_doc(doc)
    return doc, slice_data


def write_doc(doc):
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")


# ----------------------------------------------------------------------
# Bloque ops.latency
# ----------------------------------------------------------------------

def _assistant_turns(turns):
    return [t for t in turns if t.get("role") == "assistant"]


def latency_block(pi_turns, claude_turns, mapping):
    """ops.latency completo: por fuente (pi, claude-cli) y roll-up por
    proveedor (familia del model_mapping) sobre TODA la población."""
    sources = {}
    provider_durs = {}
    provider_totals = {}

    for source, turns in (("pi", pi_turns), ("claude-cli", claude_turns)):
        assistants = _assistant_turns(turns)
        by_model = {}
        durs_all = []
        for t in assistants:
            model = t.get("model") or "unknown"
            cell = by_model.setdefault(model, {"durs": [], "total": 0})
            cell["total"] += 1
            dur_s = t.get("dur_s")
            if isinstance(dur_s, (int, float)) and dur_s >= 0:
                cell["durs"].append(float(dur_s) * 1000.0)
        models_out = {}
        for model, cell in sorted(by_model.items()):
            stats = latency_stats(cell["durs"], cell["total"])
            models_out[model] = stats
            if stats["n"]:
                durs_all.extend(cell["durs"])
                family = provider_for(model, mapping)
                provider_durs.setdefault(family, []).extend(cell["durs"])
                provider_totals[family] = provider_totals.get(family, 0) + cell["total"]
        entry = {
            "turns_total": len(assistants),
            "turns_with_duration": len(durs_all),
            "coverage_pct": round(100.0 * len(durs_all) / len(assistants), 1) if assistants else 0.0,
            "models": models_out,
        }
        if assistants and not durs_all:
            entry["reason"] = NO_DURATION_REASON
        sources[source] = entry

    providers = {}
    for family in sorted(provider_durs):
        stats = latency_stats(provider_durs[family], 0)
        # coverage del proveedor: sobre los turnos assistant de ese proveedor
        stats["coverage_pct"] = round(
            100.0 * len(provider_durs[family]) / provider_totals[family], 1
        ) if provider_totals[family] else 0.0
        stats.pop("reason", None)
        stats["turns_total"] = provider_totals[family]
        providers[family] = stats

    return {
        "sources": sources,
        "providers": providers,
        "provenance": {"latency": "measured"},
        "coverage": [{"source": s, "coverage_pct": v["coverage_pct"],
                      "reason": v.get("reason")} for s, v in sources.items()],
    }


# ----------------------------------------------------------------------
# Bloque ops.cost_per_bead (métrica 11, coffe-v7wn.5)
# ----------------------------------------------------------------------

def _load_task_beads_doc():
    """data/task_beads.json; {} si no se puede leer (block null-con-razón)."""
    try:
        return json.loads(TASK_BEADS_OUT.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def bead_cost_block(tb):
    """ops.cost_per_bead — métrica 11 del epic (coffe-v7wn.5): coste por
    bead aceptada por mes de cierre, con método de atribución dominante y %
    de filas temporales excluidas del coste. Las cifras vienen calculadas
    por agent_metrics_attr (bloque accepted_beads de data/task_beads.json);
    acá solo se exponen en el reporte con provenance derived y coverage por
    fuente. Sin beads aceptadas (o sin dataset) → meses n/a y razón, nunca
    0 fake (FPA-008)."""
    acc = (tb or {}).get("accepted_beads") or {}
    months_out = []
    for m, v in sorted((acc.get("by_month") or {}).items()):
        cell = {"month": m,
                "beads_accepted": v.get("beads") or 0,
                "cost": v.get("cost"),
                "cost_per_bead": v.get("cost_per_bead"),
                "dominant_method": v.get("dominant_method")}
        if v.get("reason"):
            cell["reason"] = v["reason"]
        # coffe-v7wn.5.2: desglose mes × lane × model del dataset,
        # passthrough additivo (ausente en artefactos anteriores).
        lm = (acc.get("by_month_lane_model") or {}).get(m)
        if lm:
            cell["lane_model"] = lm
        months_out.append(cell)
    with_value = [c for c in months_out if c["cost_per_bead"] is not None]
    block = {
        "months": months_out,
        "beads_accepted_total": acc.get("total") or 0,
        "beads_accepted_by_day": acc.get("by_day") or {},
        "dominant_method": acc.get("dominant_method"),
        "temporal_rows_excluded_pct": acc.get("temporal_rows_excluded_pct"),
        "provenance": {"cost_per_bead": "derived"},
        "coverage": [{
            "source": "task_beads",
            "coverage_pct": (round(100.0 * len(with_value) / len(months_out), 1)
                             if months_out else 0.0),
            "reason": None if with_value else NO_ACCEPTED_REASON,
        }],
    }
    reason = acc.get("reason") or (NO_ACCEPTED_REASON if not with_value else None)
    if reason:
        block["reason"] = reason
    return block


# ----------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------

def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    out = Path(argv[argv.index("--output") + 1]) if "--output" in argv else OUT
    cfg = load_config()
    mapping = compile_mapping((cfg.get("model_mapping") or {}).get("entries"))
    pi_turns, _pi_meta = load_pi_turns()
    claude_turns, _cl_meta = load_claude_turns()

    doc = json.loads(out.read_text(encoding="utf-8"))
    merge_ops(doc, {"latency": latency_block(pi_turns, claude_turns, mapping),
                    "cost_per_bead": bead_cost_block(_load_task_beads_doc())})

    from schema_validate import validate_against_schema  # noqa: PLC0415
    errors = validate_against_schema(doc, json.loads(SCHEMA.read_text(encoding="utf-8")))
    if errors:
        for e in errors[:10]:
            print(f"schema: {e}", file=sys.stderr)
        return 1
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    lat = doc["ops"]["latency"]
    print(f"ops.latency: fuentes={len(lat['sources'])} proveedores={len(lat['providers'])} "
          f"· cobertura: " + ", ".join(f"{c['source']}={c['coverage_pct']}%"
                                       for c in lat["coverage"]))
    bead = doc["ops"]["cost_per_bead"]
    bead_per = bead["months"][-1]["cost_per_bead"] if bead["months"] else None
    bead_per = f"{bead_per:.2f}" if isinstance(bead_per, (int, float)) else "n/a"
    print(f"ops.cost_per_bead: beads_aceptadas={bead['beads_accepted_total']} "
          f"meses={len(bead['months'])} coste/última={bead_per} "
          f"temporal_excluido={bead['temporal_rows_excluded_pct']}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
