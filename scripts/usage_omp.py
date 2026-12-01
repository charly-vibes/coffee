#!/usr/bin/env python3
"""usage_omp.py — extractor de sesiones omp: turnos y llamadas facturadas.

Purpose: 1 fila por llamada facturada de ~/.omp/agent/sessions, con las
tres dimensiones de ruta (coffe-v7wn.1): `route` = provider CRUDO del
record, `provider` = canónico, `plan` = lane de suscripción.
Responsibilities: parsear el jsonl de sesión (turnos assistant con usage,
model_usage auxiliares, prompts, tools), capturar el campo provider
(`.message.provider` en assistant, `.provider` top-level en model_usage)
y deduplicar llamadas espejo de subagentes.
Rationale: el raw provider es un alias de config con scope de período;
cada alias probado mapea 1:1 a una lane facturada ('zai' = GLM Coding
Pro de z.ai — créditos de consola ≠ 0 exactamente 11-20..26 y 0 el
11-27..30 con ~857 llamadas glm a zen el 11-30, y 429 "Weekly/Monthly
Limit Exhausted"; 'opencode-go' = zen go-plus, zen log
ak/ryan/archive/catitas/data/raw/subscription-subsidies/
opencode_zen_request_logs_2026-11-30.json 4/4 match token+coste;
'openrouter' = agregador PAYG). Solo las filas legacy sin provider caen
al prefijo del model id (default opencode-zen) y no reclaman plan.

Parte de la descomposición de scripts/usage-tracker.py (coffe-kav.1):
los nombres compartidos viajan por _link() (mismo patrón que
viz_fpa_common) y el estado mutable por usage_state.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import usage_state

class _OmpScan:
    """Estado del scan de 1 archivo de sesión omp (formato verificado
    2026-11-11, runtime 18.18.8).

    - record "session": {id, timestamp, cwd} — cwd REAL, no mungeado
    - turno principal: "message" role=assistant con message.usage
      {input, output, cacheRead, cacheWrite, cost{total}} (costo *reported*)
      y message.provider = ruta CRUDA (coffe-v7wn.1)
    - llamadas auxiliares del harness: record "model_usage" (purpose
      title/job-caption/find/…) con provider TOP-LEVEL — también facturan
      tokens → fila propia con kind "aux_model_call"
    - prompts: "message" role=user (los inyectados del harness viajan como
      records "custom", no como user messages)
    - tools: "custom" customType=tool_execution_start (data.toolName)

    Las llamadas facturadas son 5-tuplas (ts, model, usage, kind, provider):
    provider None = record legacy sin campo provider (coffe-v7wn.1).

    Malformed lines best-effort (una línea rota no tira la sesión), como
    codex (coffe-2sy). Devuelve (None, []) si el archivo no trae session
    record ni actividad.
    """

    def __init__(self):
        self.cwd = None
        self.parent_session = None  # coffe-c15.1: subagente → archivo padre
        self.lane = None  # coffe-q0l: lane batch/sync del record "session"
        self.route_decision = None  # coffe-9j3: routing cheap-first del runner
        self.session_ts = None
        self.first_ts = None
        self.last_ts = None
        self.first_raw = None
        self.last_raw = None
        self.user_ts = []
        self.n_errors = 0
        self.tools = set()
        self.calls = []  # (ts, model, usage, kind, provider)

    def feed(self, entry):
        typ = entry.get("type")
        ts = parse_ts(entry.get("timestamp"))
        self._dispatch(typ, entry, ts)
        if ts:
            if self.first_ts is None:
                self.first_ts, self.first_raw = ts, entry.get("timestamp")
            self.last_ts, self.last_raw = ts, entry.get("timestamp")
        return self

    def _dispatch(self, typ, entry, ts):
        if typ == "session":
            self.cwd = entry.get("cwd") or self.cwd
            self.session_ts = ts or self.session_ts
            self.parent_session = entry.get("parentSession") or self.parent_session
            # coffe-q0l: primera señal no-null gana (un archivo con varios
            # records "session" no mezcla lanes)
            self.lane = _omp_lane(entry) or self.lane
            # coffe-9j3: primera señal no-null gana (misma convención que lane)
            self.route_decision = (_omp_route_decision(entry)
                                   or self.route_decision)
        elif typ == "message":
            self.message(entry, ts)
        elif typ == "model_usage":
            self.aux_call(entry, ts)
        elif typ == "custom" and entry.get("customType") == "tool_execution_start":
            name = (entry.get("data") or {}).get("toolName")
            if name:
                self.tools.add(str(name))
        return self

    def message(self, entry, ts):
        msg = entry.get("message", {}) or {}
        if msg.get("role") == "user":
            if ts:
                self.user_ts.append(ts)
        elif msg.get("role") == "assistant":
            usage = msg.get("usage") or {}
            if not usage:
                return  # sin telemetría: nada facturable
            if msg.get("errorId"):
                self.n_errors += 1
            if ts:
                self.calls.append((ts, msg.get("model", "unknown"), usage,
                                   "assistant_turn", msg.get("provider")))
        return self

    def aux_call(self, entry, ts):
        usage = entry.get("usage") or {}
        if ts and usage:
            self.calls.append((ts, entry.get("model", "unknown"), usage,
                               "aux_model_call", entry.get("provider")))
        return self

    def is_empty(self):
        return self.cwd is None and not self.calls and not self.user_ts

    def meta(self):
        return {
            "cwd": self.cwd, "session_ts": self.session_ts,
            "parent_session": self.parent_session,
            "first_ts": self.first_ts, "last_ts": self.last_ts,
            "first_raw": self.first_raw, "last_raw": self.last_raw,
            "user_ts": self.user_ts, "n_errors": self.n_errors,
            "tools": self.tools, "lane": self.lane,
            "route_decision": self.route_decision,  # coffe-9j3 (None hoy)
        }


def _omp_lane(rec):
    """coffe-q0l: lane (batch/sync) desde el record "session" — lectura
    DEFENSIVA: el runner omp todavía NO escribe esta señal (formato
    verificado 2026-11-11: ni batch/lane/endpoint), así que hoy devuelve
    None. Convención si algún día aparece: key "lane" explícita gana
    ("batch"/"sync", case-insensitive), luego "batch" (bool: false =
    sync), luego "endpoint" (URL con sabor "batch" → batch; un endpoint
    neutro NO permite inferir sync). Un valor no interpretable no se
    inventa: lane queda ausente (None)."""
    for key in ("lane", "batch", "endpoint"):
        v = rec.get(key)
        if key == "batch" and isinstance(v, bool):
            return "batch" if v else "sync"
        s = v.strip().lower() if isinstance(v, str) else ""
        if "batch" in s:
            return "batch"
        if key in ("lane", "batch") and s == "sync":
            return "sync"
    return None


def _omp_route_decision(rec):
    """coffe-9j3: decisión de routing cheap-first desde el record "session"
    — lectura DEFENSIVA, patrón _omp_lane (coffe-q0l: plumbing hoy, señal
    futura). El runner omp todavía NO escribe la señal, así que hoy
    devuelve None. Convención si algún día aparece: key "route_decision"
    o "routing" con valor en {cheap_first, escalated, direct_strong}
    (case-insensitive, espacios tolerados); un string crudo no matcheado
    se PRESERVA tal cual (no se inventa ni se descarta — el vocabulario
    del runner puede crecer antes que este parser); key "escalated" solo
    acepta bool True → "escalated" (False NO permite inferir
    cheap_first). Sin señal o valor vacío/no-string → None."""
    for key in ("route_decision", "routing"):
        v = rec.get(key)
        if not isinstance(v, str):
            continue
        s = v.strip().lower()
        if s in ("cheap_first", "escalated", "direct_strong"):
            return s
        if s:
            return v.strip()  # crudo no matcheado: se preserva
    if rec.get("escalated") is True:
        return "escalated"
    return None


def _omp_scan(f):
    """1 archivo de sesión omp → (meta, calls)."""
    scan = _OmpScan()
    with open(f) as fh:
        for line in fh:
            entry = _json_line(line)
            if entry is not None:
                scan.feed(entry)
    if scan.is_empty():
        return None, []
    return scan.meta(), scan.calls


def _omp_skip(f, e, skipped):
    if skipped is not None:
        key = f"omp:{f.name}"
        skipped[key] = skipped.get(key, 0) + 1
    elif os.environ.get("TRACKER_DEBUG"):
        print(f"  [skipped omp] {f.name}: {e}", file=sys.stderr)
    return skipped


def _omp_excluded_row(cwd, sd_name, calls):
    # FPA-141: registrar lo excluido, no descartarlo en silencio.
    # coffe-c15.6: interactions ya son llamadas facturadas reales del scan
    # (nunca archivos); files=1 porque la fila es por archivo de sesión.
    # cost_effective queda None con razón en filtered_out.cost_reason
    # (FPA-008): _omp_scan no calcula costo por llamada.
    return {
        "project": amp_proj_from_uri(cwd) or clean_proj_name(sd_name),
        "tool": "omp",
        "files": 1,
        "interactions": len(calls),
        "cost_effective": None,
        "timestamp": None,
    }


def _omp_user_kinds(user_ts, kinds):
    # FPA-140: user prompts se cuentan aparte (no generan fila)
    for ts_u in user_ts:
        if in_window(ts_u):
            kinds.setdefault(ts_u.strftime("%Y-%m"), Counter())["user_prompt"] += 1
    return kinds


def _omp_row_usage(usage):
    return (usage.get("input") or 0, usage.get("output") or 0,
            usage.get("cacheRead") or 0, usage.get("cacheWrite") or 0)


def _omp_row_cost(usage, ts, fam_ver, toks, host=None):
    """Coffe-c15.2: cost.total presente (aun 0) es *reported* — la ruta
    OpenRouter factura ~0 por llamada agregadora; estimarlo a precio de
    lista inventa gasto. Estimación coffe-8t8 solo si el costo falta.
    coffe-98w: la estimación es HOST-AWARE (estimate_row_cost) — GLM vía
    OpenRouter no se imputa (cost 0, provenance missing; el canal lo
    reporta el export) y deepseek-v4.1-flash-1017 vía QwenCloud no toma
    tarifas deepseek direct."""
    cost_info = usage.get("cost")
    if isinstance(cost_info, dict):
        if "total" in cost_info:
            return cost_info["total"] or 0, "reported"
    elif cost_info:
        return cost_info or 0, "reported"  # numérico crudo
    return estimate_row_cost(toks, fam_ver, ts, host=host)


def _omp_row_tokens(model, usage, ts, host=None):
    fam_ver = model_details(model, host=host)
    toks = _omp_row_usage(usage)
    cost, prov = _omp_row_cost(usage, ts, fam_ver, toks, host=host)
    return (*fam_ver, *toks, cost, prov)


def _omp_call_row(ts, call, proj, fname, lane=None, route_decision=None):
    """call = (model, usage, kind, provider); lane = batch/sync del record
    "session" (coffe-q0l, None hoy — el runner no la escribe); coffe-9j3:
    route_decision = decisión de routing cheap-first del record "session"
    (None hoy — el runner tampoco la escribe). coffe-v7wn.1:
    el provider
    crudo del record es la RUTA; provider canónico y plan siguen la ruta
    cuando existe. Solo filas legacy sin provider caen al prefijo del
    model id (default zen) y no reclaman plan.
    coffe-98w: el host (provider canónico) se resuelve ANTES del mapeo
    familia/rates — el pricing es host-aware, no solo por model id."""
    model, usage, kind, route = call
    if route:
        host = taxonomy_provider(route)
        plan = taxonomy_plan(route, "omp")
    else:
        host = taxonomy_provider_for_model(model, "opencode-zen")
        plan = None
    fam, ver, inp, out, cache_r, cache_w, cost, prov = _omp_row_tokens(
        model, usage, ts, host=host)
    return {
        "source": "omp",
        "tool": "omp",
        "provider": host,  # coffe-c15.5
        "route": route or None,  # coffe-v7wn.1: provider crudo del record
        "plan": plan,
        "model_raw": model,
        "model_family": fam,
        "model_version": ver,
        "project": proj,
        "timestamp": ts.isoformat(),
        "hour": hour_key(ts),
        "input_tokens": inp,
        "output_tokens": out,
        "cache_read_tokens": cache_r,
        "cache_write_tokens": cache_w,
        "cost_effective": cost,
        "cost_provenance": prov,  # coffe-c15.3
        "kind": kind,
        "session_file": fname,  # add-session-spend-report
        "lane": lane,  # coffe-q0l: batch/sync del endpoint usado (None hoy)
        "route_decision": route_decision,  # coffe-9j3: routing cheap-first (None hoy)
    }


def _omp_session_rows(sd, ctx):
    """ctx = (skipped, kinds, excluded_rows, rows). Coffe-c15.1: además del
    archivo directo (<sd>/<ts>_<uuid>.jsonl) camina el nivel anidado
    (<sd>/<ts>_<uuid>/<Subagente>.jsonl). Dedupe (ts, model, provider) dentro del
    sd: si el padre espejara una llamada del hijo, entra una sola vez
    (medido 2026-11-30: 0 colisiones exactas en 177k llamadas, el espejo
    por segundo es coincidencia, no doble facturación)."""
    skipped, kinds, excluded_rows, rows = ctx
    seen = set()
    # coffe-0158: rglob — subagentes anidados a CUALQUIER profundidad
    # (<sess>/<Subagente>.jsonl y <sess>/<Subdir>/<file>.jsonl), no solo un
    # nivel (el corpus real tiene 112 archivos a profundidad 3).
    for f in sorted(sd.rglob("*.jsonl")):
        try:
            meta, calls = _omp_scan(f)
        except OSError as e:
            _omp_skip(f, e, skipped)
            continue
        if meta is None:
            continue
        cwd = meta["cwd"] or sd.name
        if not is_charly(cwd):
            excluded_rows.append(_omp_excluded_row(cwd, sd.name, calls))
            continue
        if kinds is not None:
            _omp_user_kinds(meta["user_ts"], kinds)
        proj = amp_proj_from_uri(cwd) or "omp-unknown"
        lane = meta.get("lane")  # coffe-q0l: batch/sync del record session
        route_decision = meta.get("route_decision")  # coffe-9j3 (None hoy)
        for ts, model, usage, kind, provider in calls:
            if not in_window(ts):
                continue  # coffe-snj: ventana
            # dedupe incluye el provider crudo (v7wn.1): dos aliases en el
            # mismo ts+model son rutas distintas, no espejo
            key = (ts.isoformat(), model, provider or "")
            if key in seen:
                continue  # coffe-c15.1: una sola vez
            seen.add(key)
            rows.append(_omp_call_row(ts, (model, usage, kind, provider),
                                      proj, f.name, lane=lane,
                                      route_decision=route_decision))
    return rows


def extract_omp(skipped=None, kinds=None, excluded=None, sessions_dir=None):
    """Extrae sesiones omp (~/.omp/agent/sessions). kinds/excluded como
    extract_pi/extract_claude (FPA-140/141). sessions_dir permite tests
    con tmpdir.

    Una fila por llamada facturada: turnos principales (assistant con
    usage) + llamadas auxiliares del harness (model_usage). El costo de
    usage.cost.total es *reported* por el harness; sin costo → estimación
    pay-per-token como pi (coffe-8t8). omp paga por token vía OpenRouter:
    no está en SUBSCRIPTIONS → cost_real = cost_effective.
    """
    rows = []
    excluded_rows = []
    sessions_dir = sessions_dir or OMP_DIR
    if not sessions_dir.exists():
        return rows, excluded_rows
    for sd in sorted(sessions_dir.iterdir()):
        if not sd.is_dir():
            continue
        _omp_session_rows(sd, (skipped, kinds, excluded_rows, rows))
    return rows, excluded_rows

usage_state._link(globals())
