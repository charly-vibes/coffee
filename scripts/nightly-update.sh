#!/usr/bin/env bash
# coffee — job nocturno: regenera el reporte y los dashboards desde los logs
# locales y, si hay cambios, commitea y pushea (el deploy a Pages sale del
# push vía GitHub Actions). Se corre vía systemd user timer `coffee-nightly`.
#
# Uso:
#   scripts/nightly-update.sh             # regen + commit + push si hay diffs
#   scripts/nightly-update.sh --no-push   # solo regen, sin tocar git (test)
set -euo pipefail

cd "$(dirname "$0")/.."

log() { echo "[coffee-nightly $(date '+%F %T')] $*"; }

NO_PUSH=0
[ "${1:-}" = "--no-push" ] && NO_PUSH=1

log "regenerando reporte + dashboards"

# coffe-0c8 (antecedente coffe-jg3): snapshot diario del cache frágil ANTES
# de regenerar. dashboard-cache.json es fuente única de claude-cli para
# sesiones cuyo jsonl ya no existe, y Claude Code lo reescribe truncando
# turns viejos sin aviso. Destino fuera del repo (~50MB/día no va a git);
# rotación de 14 días. Si no hay cache, seguir sin romper el timer.
CACHE="$HOME/.claude/dashboard-cache.json"
SNAP_DIR="$HOME/.claude/cache-snapshots"
if [ -f "$CACHE" ]; then
    mkdir -p "$SNAP_DIR"
    cp -f "$CACHE" "$SNAP_DIR/cache-$(date +%Y-%m-%d).json"
    # Rotación: conservar los 14 más recientes
    ls -1t "$SNAP_DIR"/cache-*.json 2>/dev/null | tail -n +15 | xargs -r rm -f
    log "snapshot del cache: $SNAP_DIR/cache-$(date +%Y-%m-%d).json"
fi

# coffe-0c8: el guard aborta si un mes de claude-cli cae vs el reporte
# vigente. Una caída confirmada (pérdida de fuente verificada — cache
# truncado + jsonl podados, sin copia pre-recorte que restaurar) se acepta
# UNA vez con TRACKER_FORCE=1: el reporte nuevo pasa a ser el baseline.
FORCE_FLAG=""
[ "${TRACKER_FORCE:-0}" = "1" ] && FORCE_FLAG="--force"
python3 scripts/usage-tracker.py $FORCE_FLAG
# agent-metrics: métricas del talk (tareas desde turnos con timestamp, repos
# desde git local) tras el usage-tracker (usa su date_range y el volumen de
# API del reporte). viz-agent es derivado, nunca fuente. La validación del
# schema NO aborta el resto del sitio: un drift del dataset nuevo no debe
# congelar Gantt/ctx/DDL/FPA (aviso loud, se sigue).
if ! python3 scripts/agent-metrics-tracker.py --validate; then
    log "AVISO: agent_metrics no valida contra el schema — se sigue con el resto"
fi
# coffe-dnx.4: bead_index (agregados repo×mes desde .beads/issues.jsonl, sin
# texto de issues) sale del mismo proceso que agent_metrics, así que
# data/bead_index.json ya quedó escrito; se valida aparte, sin abortar.
if [ -f data/bead_index.json ]; then
    if ! python3 scripts/agent-metrics-tracker.py --validate-bead data/bead_index.json; then
        log "AVISO: bead_index no valida — se sigue con el resto"
    fi
fi
# coffe-a5v/izd: bloque ops (continuidad operativa) tras el tracker — cada
# slice mergea su clave en data/agent_metrics.json validando contra el
# schema (latency, fallback, quota, completion+intervention, subscription,
# concurrency+stall+queue_wait). Igual que el tracker: un slice que falla
# avisa loud pero no congela el resto del sitio.
for ops_slice in agent_metrics_ops agent_metrics_ops_fallback \
                 agent_metrics_ops_quota agent_metrics_ops_completion \
                 agent_metrics_ops_subscription agent_metrics_ops_concurrency \
                 agent_metrics_ops_runway agent_metrics_ops_offpeak \
                 agent_metrics_ops_costshape agent_metrics_ops_nightlane \
                 agent_metrics_ops_escalation; do
    if ! python3 "scripts/$ops_slice.py"; then
        log "AVISO: ops slice $ops_slice falló — dashboard ops incompleto"
    fi
done
python3 scripts/viz-agent.py
python3 scripts/viz-agent.py --update-docs
python3 scripts/viz-agent.py --check-docs
# ddl-effect: tracker tras usage-tracker (consume usage_report_v3.json),
# viz tras tracker (el dashboard es derivado, nunca fuente). Sin gh/terapia
# cache degrada a provenance missing — el nightly no requiere red.
python3 scripts/ddl-effect-tracker.py
# ctx-tracker (epic add-context-dashboard, coffe-v5f): dashboard de
# contexto tras ddl (consume context_metrics del reporte). El walk extra
# (~12s de 40s de corrida total, medido en coffe-kup) cabe sin --since.
python3 scripts/viz-ctx.py
python3 scripts/viz-gantt.py
python3 scripts/viz-fpa.py
python3 scripts/viz-ddl.py
python3 scripts/viz_fpa_guide.py
python3 scripts/viz-index.py

# Sincroniza el bloque CHECK-DOCS del README (FPA-143) con el reporte nuevo
# y verifica consistencia — si algo desincroniza, aborta antes de pushear.
python3 scripts/update-readme-docs.py
python3 scripts/viz-fpa.py --check-docs
python3 scripts/viz-ctx.py --check-docs

if [ "$NO_PUSH" -eq 1 ]; then
    log "modo --no-push: listo, sin tocar git"
    exit 0
fi

# Cambios en datos generados, README e index (paths explícitos, nunca -A).
STAGED="data README.md index.html"
if git status --porcelain -- $STAGED | grep -q .; then
    git add $STAGED
    git commit -m "nightly: regenera reporte y dashboards $(date +%F)"
    git pull --rebase
    git push
    log "pusheado"
else
    log "sin cambios, nada que pushear"
fi