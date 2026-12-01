## 1. Config y schema

- [x] 1.1 Agregar bloque `ops_behavior` a `config/fpa.json` con SOLO claves nuevas: `quota_signatures` por proveedor y umbrales de alerta. Los topes `gap_cap_minutes` (30) y `retry_window_minutes` (5) se leen del bloque `agent_behavior` existente — no duplicarlos
- [x] 1.2 Extender `specs/agent-metrics.schema.json` con el bloque `ops` (latency, concurrency, stall, quota_events, fallback, completion, intervention, queue_wait, provenance, coverage). Cada hijo del epic extiende solo sus claves

## 2. Extracción (scripts/agent_metrics_ops.py — archivo nuevo con header
## Purpose/Responsibilities/Rationale; reusa agent_metrics_common/turns)

- [x] 2.1 Latencia: p50/p90/p95 por proveedor/modelo sobre TODA la población de turnos con `durationMs` (elimina el sampling CORR-005 para ops); emitir `n` y `coverage_pct` por fuente (D4)
- [x] 2.2 Concurrencia: interval-union de spans de turnos y de tareas por minuto de reloj; spans cortados en medianoche local, minuto atribuido a su día; `requests_p95` y `agents_p95` diarios; desglose por `purpose` para los `model_usage` auxiliares de OMP (D2)
- [x] 2.3 Stall: `span_wall_task - suma(durationMs)` solo sobre turnos con duración; clasificación error-adjacent (<= retry_window tras turno con error/abort) vs idle; tope gap_cap (D2)
- [x] 2.4 Fallback: parsear `model_change.resolvedModelIsFallback` de JSONL de OMP como evento `reported`; proxy mid-task-switch para pi/claude-cli con discriminador de prompt intermedio; excluir sesiones fork; etiquetar `method` (D1)
- [x] 2.5 Eventos de cuota: parsear solo turnos `stopReason:"error"` (campo `errorMessage` / `providerPayload`) contra `ops_behavior.quota_signatures`; proveedor sin firma -> `null` con razón (D3)
- [x] 2.6 Completion autónoma: join con la atribución del estimador restringido a cohorte no-ambigua; publicar `ambiguous_share`; si `generated` del estimador es anterior a la regeneración del reporte -> `null` con razón `estimator_stale` (D5)
- [x] 2.7 Intervención humana: aborts + prompts de usuario en retry_window tras error, por cada 100 beads aceptados
- [x] 2.8 Utilización de suscripción: `cost_imputed(notional) / monthly_fee` por período de `config/fpa.json`; `n/a` con razón si no hay período para el modelo; headroom diario `1 - p95(utilización diaria)` (D6)
- [x] 2.9 Queue wait: emitir `null` con razón `"no_ttft_in_local_logs"` (D7)
- [x] 2.10 Provenance y coverage por cifra en `ops.provenance` / `ops.coverage`, mismos valores del léxico existente (reported/derived/measured/assumed)

## 3. Orquestación y visualización

- [x] 3.1 Integrar `agent_metrics_ops.py` en `scripts/nightly-update.sh` después del tracker de agente (y después de regenerar el reporte que consume)
- [x] 3.2 Vista "Ops/Continuidad" en `scripts/viz-agent.py`: tarjetas p95, concurrencia, stall, fallback, cuota, completion; reusar selector de período y tabla de cobertura; SVG inline sin dependencias
- [x] 3.3 Actualizar bloque AGENT-DOCS del README vía `--update-docs` y verificar con `--check-docs`

## 4. Tests

- [x] 4.1 Tests de funciones puras con filas sintéticas (`tests/test_ops_metrics.py`): stall con turnos sin durationMs, fallback flag true/false, firmas de cuota, cohorte ambigua, spans que cruzan medianoche
- [ ] 4.2 Snapshot dorado del bloque `ops` y revisión de diff (`REGEN_GOLDEN=1`)
- [ ] 4.3 Smoke test Chromium de la vista nueva (0 pageerrors, charts renderizan) en `tests/test_viz.py`
- [x] 4.4 Paridad de coste: `ops` no altera `sum(tasks.cost) == session_spend` por modelo

## 5. Validación

- [ ] 5.1 `openspec validate add-ops-continuity-metrics --strict`
- [x] 5.2 Regenerar y verificar contra datos reales: cobertura de fallback en OMP > 0, `ambiguous_share` publicado, `queue_wait` null con razón

## Descomposición en bd (coffe-a5v epic; ver children)

El epic se ejecuta como 7 tracer bullets verticales (cada uno: extracción +
schema-slice + viz-slice + test), NO por fases. Ver children de `coffe-a5v`.

> Housekeeping 2026-12-01: sin tildar 4.2 (golden del bloque `ops`),
> 4.3 (smoke Chromium de agent-dashboard) y 5.1 (validate --strict, proceso).
> Los dos primeros van a ticket bd. Desvíos implementados (1.1 como
> `quota_signatures` + `alert_thresholds` top-level; 2.2 sin corte de
> medianoche ni `purpose`; 2.3 fórmula idle-entre-turnos; 2.4 proxy sin
> exclusión de prompt intermedio; 2.8 headroom diario fee−coste) quedan
> documentados en el delta ajustado.
