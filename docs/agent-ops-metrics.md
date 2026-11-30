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
| Subscription utilization | `ops.subscription` | cost_imputed/monthly_fee — **solo claude-cli/codex hoy** |
| Cache share | `session_spend.cache_share` | ~98–99% para glm/deepseek |

## B. Faltantes para la decisión de plan (prioridad 1)

| Métrica | Definición | Fuente / cómo | Ticket |
|---|---|---|---|
| **Shadow price del plan** | cost_imputed (API-equivalente) / monthly_fee por ventana; comparar vs utilization target 0.65–0.85 del window más binding | `ops.subscription` extendido a GLM Coding Plan: período+fee en `config/fpa.json`, rutas z-ai/glm → carril notional | coffe (creado: wire GLM Coding Plan) |
| **Quota burn rate / runway** | tokens/min vs allowance restante de la ventana 5h ⇒ minutos hasta agotamiento; el lead predictor del sweep (claude: "quota runway") | derivable de turnos pi + fecha de reset; requiere mapear allowance del plan a créditos | (nuevo: ver ticket) |
| **Quota-exhaustion events por agent-hour** | conteo con firma (429/quota/limit) por hora de agente | `ops.quota_events` hoy vacío: faltan firmas pi para zai/deepseek/openrouter | coffe (creado: quota signatures) |
| **Queue wait por causa** | wait atribuido a (a) scheduler, (b) quota/capacidad, (c) dependencia; solo (b) es accionable por compra | hoy `queue_wait` null-con-razón (no hay TTFT en logs locales); documentar permanente o capturar ttft | (nuevo) |
| **Coste por accepted bead (v0 arreglado)** | $ sesión / bead cerrado, carriles real vs notional separados | `model-cost-estimate-v0.py` — hoy crashea (KeyError 'mixed') | coffe (creado: estimator crash) |

## C. Faltantes para trackear asignación de tareas (prioridad 2)

| Métrica | Definición | Fuente / cómo | Ticket |
|---|---|---|---|
| **Taxonomía glue vs judgment** | clase de tarea: exploración/docs/scaffold (glue) vs repair cross-file/diseño (judgment) | tags de beads o clasificador barato (Haiku 5.5) sobre el prompt inicial; habilita la descomposición glue/judgment del sweep (30–60% de ahorro si ≥40% glue) | (nuevo) |
| **First-pass acceptance + rework por modelo** | % aceptado sin revisión sustantiva; tickets reabiertos/aceptados, **por modelo** | cruza beads (reopen/rework) con agent_metrics.tasks vía sid; hoy no hay línea por modelo | (nuevo) |
| **Retry amplification** | intentos totales / requests lógicos; agente re-stalleado quema tokens doble | contador de reintentos por tarea (ya existe `retry` diario; falta por tarea×modelo) | (nuevo) |
| **Escalation rate (routing)** | % de tareas cheap-first que escalan a modelo fuerte por señal (test fallido, tool errors repetidos, planner loop) | requiere registrar la decisión de routing; kill rule del sweep: >40% ⇒ el router cuesta más que el modelo fuerte directo | (nuevo) |
| **Tokens per accepted ticket** | eficiencia; detector de prompt bloat / retry storms | agent_metrics.tasks.tokens hoy en 0 — conectar la señal de tokens por turno a la tarea | (nuevo) |

## D. Faltantes para aprovechar batch API + PAYG (prioridad 2)

| Métrica | Definición | Fuente / cómo | Ticket |
|---|---|---|---|
| **Off-peak capture rate** | share de tokens ejecutados en ventana descontada, por proveedor | hourly del reporte × ventana peak de cada proveedor (DeepSeek peak 22:00–01:00 + 03:00–07:00 ART ⇒ captura actual ~100%) | (nuevo) |
| **Batch-lane attribution** | tag por sesión: batch vs sync | señal en el runner (endpoint batch) o convención de slug; habilita medir el ahorro real de batch vs su latencia | (nuevo) |
| **Output-token share del coste** | out es 4–6× input y dominó las facturas (68% en K2); mide el efecto de caps de output/reasoning | derivable de session_spend (in/out × rates) | (nuevo) |
| **Coste por tier cliff** | penalización al pasar el umbral de contexto (Haiku 5.5 >100K = 5×, Grok 4.7 >200K = 2×, Qwen Coder >32K = 2×) | cruza context_metrics (pico por sesión) con rate card por tiers | (nuevo) |

## E. Correcciones de datos (bloquean honestidad de B)

1. **deepseek cache_read sobreestimado 10×**: config usa $0.03/M vs oficial
   $0.006 peak / $0.003 off-peak (coffe, creado).
2. **GLM family mapping sin verificar**: v4.8 dice z-ai/glm-5.3-flash →
   "other" ($3/$15 default) vs real $0.15–0.30/$0.50–1.20 (coffe, creado).
3. **Tarifas off-peak**: agregar variante off-peak/peak o tasa blended;
   con captura ~100% off-peak, la honesta es la off-peak (incluido en el
   ticket de rates).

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
