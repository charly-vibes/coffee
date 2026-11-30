#!/usr/bin/env python3
"""Extractor de sesiones omp: resumen por sesión (extraído de usage-tracker.py).

Parte de la descomposición de scripts/usage-tracker.py (coffe-kav.1):
cada módulo conserva el código original verbatim; los nombres compartidos
viajan por _link() (mismo patrón que viz_fpa_common) y el estado mutable
por usage_state.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import usage_state

def _omp_session_ts(meta, first):
    last = meta["last_ts"] or first
    return {
        "first_ts_full": meta["first_raw"] or first.isoformat(),
        "last_ts_full": meta["last_raw"] or (last or first).isoformat(),
    }


def _omp_session_dict(meta, calls, cwd, first, session_file=None):
    n_turns = sum(1 for c in calls if c[3] == "assistant_turn")
    out = {
        "tool": "omp",
        "source": "omp_session_files",
        "project": amp_proj_from_uri(cwd) or "omp-unknown",
        "first_ts": first.isoformat()[:10],
        "duration_msgs": len(meta["user_ts"]),
        "n_turns": n_turns,
        "n_tools": len(meta["tools"]),
        "has_agent": False,
        "n_skills": None,
        "n_errors": meta["n_errors"],
        "n_compactions": None,
        "session_file": session_file,  # coffe-c15.1
    }
    out.update(_omp_session_ts(meta, first))
    return out


def _omp_session_row(meta, calls, sd_name, session_file=None, subagent=False):
    """Sesiones omp — 1 archivo JSONL = 1 sesión (misma semántica de reset
    que pi: cada sesión abre archivo nuevo, el archivo ES la señal).

    n_turns = llamadas principales (assistant con usage); las auxiliares
    (model_usage) facturan tokens pero no son turnos de conversación.
    n_errors es señal real del log (errorId en la llamada); skills y
    compactions sin señal en el formato omp (None — _session_stats las
    excluye de los totales, no las cuenta como 0). Coffe-c15.1: los
    archivos de subagente anidados (<sess>/<Subagente>.jsonl) son
    sesiones reales (has_agent=True); un padre con subagentes también
    se marca has_agent=True (ver extract_omp_sessions). La ventana
    --since/--until se aplica en extract_sessions() (filter_sessions).
    sessions_dir permite tests.
    """
    cwd = meta["cwd"] or sd_name
    if not is_charly(cwd):
        return None
    first = meta["first_ts"] or meta["session_ts"]
    n_turns = sum(1 for c in calls if c[3] == "assistant_turn")
    if not n_turns and not meta["user_ts"] and first is None:
        return None  # archivo sin actividad
    out = _omp_session_dict(meta, calls, cwd, first, session_file)
    if subagent:
        out["has_agent"] = True
        if meta.get("parent_session"):
            out["parent_file"] = meta["parent_session"]
    return out


def _omp_session_file(f, sessions, by_file=None, subagent=False):
    try:
        meta, calls = _omp_scan(f)
    except OSError:
        return
    if meta is None:
        return
    row = _omp_session_row(meta, calls, f.parent.name,
                           session_file=f.name, subagent=subagent)
    if row is not None:
        sessions.append(row)
        if by_file is not None:
            by_file[f.name] = row
    return sessions


# coffe-c15.1: alcance de la señal de subagentes en omp, declarada en
# sessions.agent_semantics.
OMP_AGENT_SEMANTICS = ("1 archivo JSONL = 1 sesión; los archivos de subagente "
                       "anidados (<sess>/<Subagente>.jsonl) cuentan como "
                       "sesiones has_agent=True y marcan a su padre")


def extract_omp_sessions(sessions_dir=None):
    sessions = []
    sessions_dir = sessions_dir or OMP_DIR
    if not sessions_dir.exists():
        return sessions
    by_file = {}
    for sd in sorted(sessions_dir.iterdir()):
        if not sd.is_dir():
            continue
        for f in sorted(sd.glob("*.jsonl")):
            _omp_session_file(f, sessions, by_file)
        # coffe-0158: subagentes a cualquier profundidad (rglob)
        for f in sorted(sd.rglob("*/*.jsonl")):
            _omp_session_file(f, sessions, by_file, subagent=True)
    # un padre con subagentes también es has_agent
    for s in sessions:
        parent_file = s.pop("parent_file", None)
        if parent_file:
            parent = by_file.get(Path(parent_file).name)
            if parent is not None:
                parent["has_agent"] = True
    return sessions

usage_state._link(globals())
