# Agent-ops metrics — estado y faltantes (2026-11-30)

Derivado del sweep multi-provider `agent-ops-provider-capacity` +
`cheap-coding-model-sweep` (pinky, destilado 2026-11-30) cruzado contra lo
que coffee ya mide. Propósito: instrumentar la decisión de qué coding plan
comprar, cómo trackear la asignación de tareas, y cómo aprovechar batch API
+ DeepSeek PAYG. Fuente de consenso del sweep: no existe estándar público
para esta capa — la literatura (DORA/SPACE, METR, AWS cost-to-serve,
OpenTelemetry GenAI) mide adoption, delivery y request-telemetry, pero
concurrency saturation / quota stalls / fallback / subscription utilization
quedan en manos del operador.

## A. Ya medido (no agregar)

| Métrica | Dónde en coffee | Nota |
|---|---|---|
| Coste por tarea aceptada | `model_scorecard` + `model_decision_rule` (coffe-dnx.8) | veredicto keep\|change\|datos_insuficientes; proxy de "aceptada" = no abortada y sin error |
| Autonomous completion rate | `ops.completion` | 84.1% cohort unambiguous |
| Human intervention | `ops.intervention` | 44/100 accepted |
| Fallback rate | `ops.fallback` | omp reported 0.55%, pi proxy 0.09% |
| Latencia p50/p95 por modelo | `ops.latency` | cobertura pi 18.2% de turnos, 100% para zai/minimax/qwen/kimi |
| Concurrency (agents/requests p95) | `ops.concurrency` | diario |
| Stall minutes | `ops.stall` | idle + error-adjacent |
| Subscription utilization | `ops.subscription` | cost_imputed/monthly_fee — **solo claude-cli/codex hoy**; períodos con `credit_grant` en config también exponen `net_cost` y `utilization_net` (coffe-suvp: grant prepagado de créditos API, paridad 1:1, expira al fin del ciclo sin rollover; `amount_usable = min(amount, cost_imputed)`; provenance `assumed (config)`). Tramos de una fuente con calendario que ningún período cubre → entrada explícita `unattributed: true` + `unattributed_reason: no_period_in_calendar` (coffe-nk7a), con `cost_imputed`/`interactions` del tramo y sin fee ni utilization — antes caían silenciosamente fuera de todo período |
| Cache share | `session_spend.cache_share` | ~98–99% para glm/deepseek |

## B. Faltantes para la decisión de plan (prioridad 1)

| Métrica | Definición | Fuente / cómo | Ticket |
|---|---|---|---|
| **Shadow price del plan** | cost_imputed (API-equivalente) / monthly_fee por ventana; comparar vs utilization target 0.65–0.85 del window más binding | **implementado**: período+fee de GLM Coding Plan en `config/fpa.json`, rutas z-ai/glm → carril notional; utilización GLM medida en el nightly (30%) | coffe (creado: wire GLM Coding Plan) |
| **Quota burn rate / runway** | tokens/min vs allowance restante de la ventana 5h ⇒ minutos hasta agotamiento; el lead predictor del sweep (claude: "quota runway") | derivable de turnos pi + fecha de reset; requiere mapear allowance del plan a créditos | **implementado: `ops.runway`** (`scripts/agent_metrics_ops_runway.py`, coffe-z31; consume `quota_signatures` + `credit_formula` del config) |
| **Quota-exhaustion events por agent-hour** | conteo con firma (429/quota/limit) por hora de agente | `ops.quota_events` hoy vacío: faltan firmas pi para zai/deepseek/openrouter | coffe (creado: quota signatures) |
| **Queue wait por causa** | wait atribuido a (a) scheduler, (b) quota/capacidad, (c) dependencia; solo (b) es accionable por compra | hoy `queue_wait` null-con-razón (no hay TTFT en logs locales); documentar permanente o capturar ttft | (nuevo) |
| **Coste por accepted bead (v0)** | $ sesión / bead cerrado, carriles real vs notional separados | `model-cost-estimate-v0.py` — el crash histórico (KeyError 'mixed') está resuelto: `EXCLUDED_MODELS` excluye el modelo agregado con razón (model_cost_core.py) | coffe (creado: estimator crash) |

## C. Faltantes para trackear asignación de tareas (prioridad 2)

| Métrica | Definición | Fuente / cómo | Ticket |
|---|---|---|---|
| **Taxonomía glue vs judgment** | clase de tarea: exploración/docs/scaffold (glue) vs repair cross-file/diseño (judgment) | tags de beads o clasificador barato (Haiku 5.5) sobre el prompt inicial; habilita la descomposición glue/judgment del sweep (30–60% de ahorro si ≥40% glue) | coffe-d7b |
| **First-pass acceptance + rework por modelo** | acceptance: tareas con bead no-temporal cuyas beads quedan aceptadas (cerrada + cohort no ambigua); rework: tareas/bead (proxy — el ledger no guarda transiciones, CLRT-001) | `models_acceptance` (coffe-x4k, `acceptance_from_task_beads` en agent_metrics_aggregate.py): join task_beads↔tasks por índice de tarea (la fila trae task+session, sid incluido) | coffe-x4k |
| **Retry amplification** | intentos totales / requests lógicos; agente re-stalleado quema tokens doble | contador de reintentos por tarea (ya existe `retry` diario; falta por tarea×modelo) | (nuevo) |
| **Escalation rate (routing)** | % de tareas cheap-first que escalan a modelo fuerte por señal (test fallido, tool errors repetidos, planner loop — nunca por task type) | plumbing listo (coffe-9j3): filas omp aceptan `route_decision` (`_omp_route_decision`), tareas la llevan (`unique_route_decision`, convención lane) y `escalation_rate` en agent_metrics_aggregate.py la computa; kill rule del sweep: >40% ⇒ `router_not_worth_it` (el router cuesta más que el modelo fuerte directo). **Vacío hoy**: el runner omp no escribe la señal → rate n/a con razón | coffe-9j3 |
| **Tokens per accepted ticket** | eficiencia; detector de prompt bloat / retry storms | agent_metrics.tasks.tokens hoy en 0 — conectar la señal de tokens por turno a la tarea | (nuevo) |

**coffe-d7b (implementado):** cada tarea lleva `class` ∈ {glue, judgment,
repair-only, unknown} y `class_reason`, clasificada de forma determinista
sobre el opening prompt (sin llamadas a modelos). Heurística
(case-insensitive, `classify_task` en agent_metrics_tasks.py):

- `glue` — exploración/lectura/docs/scaffold: `explor*`, `investig*`,
  `lee`, `entiend*`, `document*`, `write docs`, `docs`, `test scaffold`,
  `skeleton`, `spike`, `cómo funciona`.
- `judgment` — diseño cross-file / reparación final: `refactor*`, `migra*`,
  `redise*`, `cross-file`, `arquitectur*`, `fix final`,
  `cierra el bug/issue`, `decide*`.
- `repair-only` — `fix*`, `bug*`, `repara*`, `corrige*`, `arregla*` sin
  señales de diseño cross-file.

Precedencia: judgment > glue > repair-only (un prompt con diseño cross-file
y fix cuenta judgment); sin match → `unknown` con razón (prompt
conversacional tipo "continue"/"commit" cae ahí honestamente). El tag del
bead atribuida gana sobre la heurística (`classify_task(prompt,
bead_labels)`, map de labels docs/exploration/spike→glue,
architecture/refactor/design→judgment, bug/fix/repair→repair-only); hoy el
join no está cableado en el reporte porque `load_bead_records` no carga
`labels` de issues.jsonl — pendiente si se quiere subir la cobertura.

Series: array paralelo `cls` en `.tasks` (patrón day/s/model/cost);
`models_from_tasks` agrega `class_n`/`class_share` por modelo (el input del
routing glue→Haiku-5.5-class / judgment→modelo fuerte). Limitación vs LLM:
la heurística solo captura prompts con keywords explícitas; sobre las
~7.361 tareas reales clasifica 14.6% (glue 7.9%, repair-only 4.8%,
judgment 1.8%) y deja 85.4% unknown — el gate del sweep (≥40% glue) NO se
alcanza con la heurística sola; un clasificador barato (Haiku 5.5) sobre
el prompt subiría la cobertura, a costa de dependencia de API en el
tracker (decisión de coffe-d7b: no).

**coffe-9j3 (plumbing implementado, señal vacía hoy):** escalation rate del
routing cheap-first — función pura `escalation_rate(tasks)` en
agent_metrics_aggregate.py (re-exportada por el tracker), kill rule
`KILL_RULE_ESCALATION = 0.40`: >40% de tareas escaladas ⇒
`router_not_worth_it: true` (el router cuesta más que correr el strong
model directo → colapso a single strong model). Escalar SOLO por señal
(suite fallida, tool errors repetidos, planner loop) — nunca por task type.

- **Contrato de la señal que el runner omp debe escribir** (en el record
  `"session"` del JSONL, donde ya lee `lane`): key `route_decision` (o
  `routing`) con valor `cheap_first` | `escalated` | `direct_strong`
  (case-insensitive; un string crudo no matcheado se preserva tal cual);
  alternativa bool `escalated: true` (False NO infiere cheap_first). Sin
  la key, filas y tareas no declaran nada (None — nunca inventado).
  Parseo defensivo: `_omp_route_decision` en usage_omp.py; la decisión
  viaja a las filas omp (`route_decision`) y a la tarea que abre el
  prompt (`unique_route_decision`, convención `_unique_lane`: único valor
  no-null gana, distintos → `mixed` + `route_reason`).
- **Estado actual (esperado):** el runner no escribe la señal → ninguna
  fila ni tarea la trae y `escalation_rate` devuelve
  `escalation_rate: null` + `router_not_worth_it: null` con `reason`
  ("sin decisiones de routing…"). Cohorte: solo tareas con decisión
  (`escalated / decided`); `mixed` se cuenta aparte y no denomina.

**coffe-x4k (implementado):** first-pass acceptance + rework multiplier por
modelo — bloque hermano `models_acceptance` (función pura
`acceptance_from_task_beads` en agent_metrics_aggregate.py, re-exportada
por el tracker). Cruza las filas de atribución de `data/task_beads.json`
(unión por índice de tarea, mismo orden de la lista `tasks` del tracker)
con el modelo de cada tarea.

- **Señal de rework (fijada con evidencia):** el JSONL de beads es una foto
  de status SIN historial de transiciones (bead_index ya declara
  `reopened: null` con razón, CLRT-001) — no existe evento de re-apertura
  que medir. La proxy honesta es tareas por bead: varios intentos del
  agente sobre el mismo bead = rework.
- **acceptance_rate** = tareas con ≥1 fila de atribución no temporal
  (explicit/git) cuyas beads son TODAS aceptadas en el sentido
  coffe-v7wn.5 (`_accepted_bead_ids`: cerrada en el ledger Y cohort no
  ambigua, n_sessions ≥ 1 / n_temporal = 0) / tareas con bead. Filas
  solo-temporal (conf 0.5) quedan fuera del denominador con razón.
- **rework_multiplier** = tasks_with_bead / beads distintas del modelo.
- **Gate del promotion:** un modelo cheap se promueve solo si su
  acceptance_rate queda dentro de 10 pts del baseline Y su
  rework_multiplier < 2×. Modelos sin bead atribuida → n/a honesto
  (`acceptance_rate`/`rework_multiplier` null, `reason:
  sin_bead_atribuido`), nunca 0 inflado.
- **Cohorte (2026-12-01, data/task_beads.json):** 7.354 tareas,
  1.606 con bead (21.8%). Baseline GLM (z-ai/glm-5.3-flash, 954 tareas con
  bead): acceptance 79.35%, rework 2.10×. Cheap bajo el gate (acceptance
  ≥ 69.35% y rework < 2×): deepseek/deepseek-v4-flash (82.0%, 2.07×),
  MiniMax-M2.7 (72.7%, 1.1×), claude-opus-4-7 y devstral (100%, 1.0×,
  cohort mínima). Fuera del gate por rework pese a acceptance alta:
  gpt-5.4 (100%, 21.8×), gemini-3-pro-preview (100%, 25.5×),
  openrouter/free (93.3%, 6.7×) — acceptance sin rework bajo no promueve.
  Fuera por acceptance: glm-5.3-flash secundario (53.3%), qwen3.8-flash
  (0%, cohort 9).

**coffe-93vb (implementado):** coste por accepted ticket en moneda de
atención — bloque hermano `models_attention` (función pura
`models_attention` + `best_lane_per_human_minute` en
agent_metrics_aggregate.py, re-exportadas por el tracker; las constantes
viven en config/fpa.json `attention` con $comment: 6 min/intervención y
budget 150 min/día, ajustables por el dossier sin tocar código).

- **Definición:** interventions_per_100_accepted = 100 × (aborts +
  recovery prompts) / accepted_first_pass, misma señal de intervención que
  ops.intervention (flags FLAG_ABORTED/FLAG_RETRY por tarea), denominador
  de coffe-x4k (accepted first-pass) — NO el cohort unambiguous de
  ops.intervention; los dos denominadores no se mezclan.
- **attention_minutes_per_day** = intervenciones × 6 / window_days,
  comparado contra el budget 150 (ratio + estado within/over). La
  restricción binding es la atención humana: una lane cheap que duplica
  tool errors puede ser MÁS cara por accepted ticket aunque su token cost
  sea menor.
- **best lane/model per human minute** = mayor accepted /
  (intervenciones × 6 min). Celdas n/a (sin intervenciones o sin accepted
  computable) quedan fuera del máximo y se reportan con su razón — nunca
  ganan por defecto ni infinito inventado.
- **Limitación lane:** los eventos de intervención NO traen lane ni model;
  la asignación disponible es la tarea dueña del flag. El split por lane
  se computa solo si las tareas traen `lane` (y rows/beads para la
  acceptance con `key="lane"`); si no, `by_lane` queda n/a con razón
  `sin_lane_en_tarea` — nunca una distribución inventada.
- **Hook de emisión:** cableado — `agent_metrics_report.py` importa `models_attention` y lo emite en `build_report` (hermano de `models_acceptance`), con `window_days` derivado del rango de `days` y constantes de `config/fpa.json → attention` (coffe-93vb).

## D. Faltantes para aprovechar batch API + PAYG (prioridad 2)

| Métrica | Definición | Fuente / cómo | Ticket |
|---|---|---|---|
| **Off-peak capture rate** | share de tokens ejecutados en ventana descontada, por proveedor | `ops.offpeak` (coffe-9gw): hourly del reporte × tabla de ventanas por provider — deepseek peak 22:00–01:00 + 03:00–07:00 ART (capture real ~95% off-peak), qwen night 21:00–11:00 ART (~28%), gemini/openai time-independent n/a con razón. **Limitación declarada**: los buckets hourly no traen tokens por provider (solo interacciones, coffe-c15.5) — hoy es capture de INTERACCIONES (`metadata.unit=interactions`, `metadata.limitation`), no de tokens | coffe-9gw |
| **Night-lane headroom + stall cost** | cuánto headroom de cuota del plan GLM alcanza en la ventana nocturna fija 23:00–07:00 ART por lane (lógica runway: credits_5h del tier × cobertura de ventana, `credits_effective` con off_peak_factor) y cuánto cuesta NO mover volumen nocturno: cada evento de `ops.quota_events` dentro de la ventana = agente bloqueado → ~6 min humanos estimados (convención del dossier, NO medidos) | `ops.nightlane` (coffe-pv1k, slice `scripts/agent_metrics_ops_nightlane.py`, wired en nightly-update): headroom `derived` desde `quota_signatures[*].credit_formula` (nada hardcode), stall `estimated` filtrando eventos a la ventana. **Fuera de alcance declarado**: (1) la regla de routing nocturno del runner vive en el orquestador de la flota omp, EXTERNO al repo (blocked-external para el orquestador); (4) la comparación before/after de accepted-per-human-minute exige night runs reales post-deploy — el comparador queda como función pura testeada (`accepted_per_human_minute`, fixtures only, sin claim sobre data) | coffe-pv1k |
| **Batch-lane attribution** | tag por sesión: batch vs sync | señal en el runner (endpoint batch) o convención de slug; habilita medir el ahorro real de batch vs su latencia | (nuevo) |
| **Output-token share del coste** | out es 4–6× input y dominó las facturas (68% en K2); mide el efecto de caps de output/reasoning | derivable de session_spend (in/out × rates) | (nuevo) |
| **Coste por tier cliff** | penalización al pasar el umbral de contexto (Haiku 5.5 >100K = 5×, Grok 4.7 >200K = 2×, Qwen Coder >32K = 2×) | cruza context_metrics (pico por sesión) con rate card por tiers | (nuevo) |

Ambas ya medidas en `ops.costshape` (coffe-2h7, slice `scripts/agent_metrics_ops_costshape.py`):

- **Output-token share por mes × modelo**: `share_out` *reported* desde `tokens_by_model` del export (out/(in+out+cr+cw)); `est_share_cost_out` *assumed* SOLO para modelos con tarifa en la pricing table vigente del mes (`rates_for`, FPA-016) — el export no trae desglose in/out del coste por modelo, así que imputarlo sería inventarlo: sin tarifa → null con razón (`no_pricing_for_model_version`). Fórmula assumed: `(out*po)/((in+cw*f)*pi + cr*pcr + out*po)` con el `cache_write_factor` del config.
- **Tier-cliff exposure**: sesiones de `context_metrics.sessions` cuyo pico de contexto YA estimado (`peak_ctx_est`, el slice NO re-estima chars/token) cruza el threshold de su modelo según la clave `tier_cliffs` de config/fpa.json (nada hardcode). Cuenta sesiones expuestas por cliff + `tokens_reported` asociado; modelos sin cliff quedan en `totals.sessions_no_cliff`, sesiones sin modelo en `sessions_no_model`. Limitación declarada: el pico es estimación chars/cpt (cpt *assumed*, ver ratio de validación en context_metrics.meta), y el coste asociado por sesión no está en el export — se cuenta tokens, no $.

## E. Correcciones de datos (bloquean honestidad de B)

1. **deepseek cache_read sobreestimado 10×**: config usa $0.03/M vs oficial
   $0.006 peak / $0.003 off-peak (coffe, creado).
2. **GLM family mapping sin verificar**: v4.8 dice z-ai/glm-5.3-flash →
   "other" ($3/$15 default) vs real $0.15–0.30/$0.50–1.20 (coffe, creado).
3. **Tarifas off-peak**: agregar variante off-peak/peak o tasa blended;
   con captura ~100% off-peak, la honesta es la off-peak (incluido en el
   ticket de rates).
4. **Junio 2026 claude-cli "sin cargo y sin período" (coffe-nk7a, resuelto
   sin backfill)**: el ticket reportaba 7,849 interacciones / $345.04
   imputados en junio con `charges_real_by_month` sin entrada 2026-06.
   Investigación (data/charges.json capture 2026-09-20; calendario
   config/fpa.json; dossier `subscription-subsidies.org` 2026-11-30): el
   último cargo claude-cli es Pro $20 del 2026-05-19 y NO hay cargos
   claude en 2026-06/07 (ni suscripción, ni api_cycle $0, ni créditos
   PAYG — últimos créditos feb); el uso real de junio termina el
   2026-06-19 (usage_report_v3), i.e. todo cae DENTRO del período Pro
   2026-05-19→06-19. El cargo se asienta por FECHA de factura (mayo,
   prepay) mientras la cobertura corre hasta 06-19 — el "mes sin cargo"
   es un artefacto de fecha de asiento, no un cargo perdido. Después del
   06-19 no hay uso claude-cli en el reporte y no hay evidencia de tail
   de Pro, gracia ni ciclo API facturado: NO se fabrica período en
   config (el calendario queda intacto) y el entregable es el estado
   `unattributed` para tramos realmente sin cobertura — que hoy surfacea
   la sesión huérfana de claude-cli 2026-10-20 (1 interacción, $0) y el
   tráfico GLM pre-plan de pi/omp (ago–nov) que ningún período cubre.

## Decision rules (del sweep, para el dashboard)

- **Promover modelo barato**: ≥100 tickets, aceptación dentro de 10pts del
  baseline, ≥30% más barato por accepted ticket, rework <2×.
- **Matar lane barata**: aceptación <60–70% del baseline, rework ≥2×, o
  cost-per-accepted ≥80% de correr el modelo fuerte directo.
- **Upgrade de plan**: 5h-window p95 >85–90% o ≥2–3 exhaustion events/semana
  Y overflow spend > tier delta.
- **Downgrade**: todas las ventanas <40–50% y overflow ≈ $0.
- **Add-provider**: fallback >10–15% — 429-triggered = problema de sizing
  (headroom), 5xx-triggered = problema de reliability (diversificar).
- **Cache discipline**: hit rate <50% ⇒ arreglar prompts antes de culpar al
  modelo (90%→70% hit = +70% coste de sesión).
