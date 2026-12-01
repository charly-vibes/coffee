# coffee — Tracking de uso de IA

> *Do you feel like a chain store /
> Practically floored /
> One of many zeroes /
> Kicked around bored*
>
> — Blur, "Coffee & TV"

Extractado de `microdancing` (branch `data/datos-uso-ia`, tip `09c063e`) para poder
reutilizar y extender el tracker independientemente de la serie de posts.
Propósito: recolectar, procesar y documentar el uso de IA (Claude CLI, Pi, Amp, Gemini)
de los últimos meses.

## Archivos

### Scripts

| Archivo | Propósito |
|---------|-----------|
| `scripts/usage-tracker.py` | Extractor de uso de IA v4.5. Lee datos de Claude, Pi (incluye Gemini vía google-gemini-cli), Amp, Codex CLI standalone (~/.codex/sessions, coffe-2sy) y omp (~/.omp/agent/sessions: 1 archivo = 1 sesión, cwd real en el record `session`; turnos = assistant con usage, llamadas auxiliares del harness vía `model_usage`, costo *reported* (el 0 reportado se respeta: no se estima tráfico free/agregador/plan a precio de lista — coffe-c15.2; cada fila declara `cost_provenance` reported/derived/assumed/missing y los agregados llevan el eslabón más débil — coffe-c15.3); los archivos de subagente anidados `<sess>/<Subagente>.jsonl` también cuentan — coffe-c15.1, dedupe por timestamp+modelo dentro del directorio de sesión). Filtra solo proyectos charly. Produce reporte JSON con hourly/daily/monthly/projects/sessions/skills/commands/multitasking/project_daily. Flags: `--output RUTA`, `--force`, `--filter {charly,all}` (default charly), `--since/--until YYYY-MM-DD` (ventana inclusive, coffe-snj), `--config RUTA` (ver "Uso"). SUBSCRIPTIONS/MODEL_PRICING se cargan de `config/fpa.json` (coffe-mbz). |
| `scripts/viz-gantt.py` | Genera `data/gantt-multitasking.html`: Gantt de actividad proyecto × día con concurrencia diaria. Autocontenido, sin dependencias. |
| `scripts/viz-fpa.py` | Genera `data/fpa-dashboard.html`: dashboard principal "Uso y costos de IA" (nombre llano del `site_name` del config; presupuestos, bridge PVM, forecast, alertas, economía de suscripción). Un solo HTML autocontenido, **SVG inline, sin librería de charts externa** (FPA-145); las matemáticas se pre-calculan en Python y el JS solo re-escala. Tema compartido del sitio en `scripts/site_theme.py` (coffe-gen.2). Config en `config/fpa.json`. Flags: `--check-docs` (consistencia README↔JSON FPA-143 + grounding de la guía, coffe-gen.3). |
| `scripts/viz_fpa_guide.py` | Parser de `docs/fpa-analyses-guide.md` (guía de análisis a 4 niveles, en español) → `data/fpa-guide.html` + marginalia con chips expandibles en el dashboard y el Gantt (coffe-gen.3/4). `--check` valida el grounding (mapeo + umbrales vs config). |
| `scripts/site_theme.py` | Tokens del tema compartido del sitio ("Corporate Infographics™ 1996"): única fuente de la paleta/tipografía para viz-fpa, viz-index y viz-gantt. También emite `back_link()`: chip "← Volver al índice" que todos los dashboards/guía insertan al inicio (absolute, sin desplazar el primer viewport) y cuyo guard vive en `tests/test_site_nav.py`. |
| `scripts/viz-index.py` | Genera `index.html`: entrada del sitio en Pages (estética 90s-corporate). Enlaza TODOS los dashboards publicados (fpa, guía, Gantt, contexto, ddl — guard anti-huérfanos en `tests/test_site_nav.py`). Deriva las cifras del marquee y la fecha de actualización del reporte, así el índice nunca queda stale. Se regenera en el deploy de CI. |
| `scripts/viz-ctx.py` | Genera `data/context-dashboard.html`: dashboard de contexto de sesiones Pi (epic add-context-dashboard). Vistas: Distribución (histograma del pico + banda p50-p99 sobre el set limpio), Composición (share por fuente global y en sesiones >100k), Tiempo (mes×modelo, meses parciales con días FPA-041), Coste (split in/out/cache; claude-cli aparte con provenance *subscription*, sin suma combinada), Ley de crecimiento (scatter pico vs turnos con pendiente OLS) y Patologías (outliers con razón, FPA-008). SVG inline sin librerías, tabs + deep-link por hash, export CSV/SVG; `--check-docs` verifica el bloque CTX-DOCS del README. |
| `scripts/update-readme-docs.py` | Refresca los bloques CHECK-DOCS y CTX-DOCS del README con las cifras del reporte actual y deriva del disco la columna Tamaño de la tabla de datos generados (coffe-c15.11: match por ruta, formato humano tipo 6.8M). Reutiliza `expected_doc_figures()` de `viz-fpa.py` (FPA-143) vía importlib — misma fuente que `--check-docs`, así el bloque nunca diverge. Lo usa el nightly; también a mano tras regenerar el reporte. |
| `scripts/agent-metrics-tracker.py` | **Tracker de comportamiento del agente.** Lee turnos con timestamp de `~/.pi/agent/sessions` y `~/.claude/projects`, reconstruye *tareas* (un prompt abre tarea, el siguiente la cierra) y emite `data/agent_metrics.json` (schema `specs/agent-metrics.schema.json`): serie diaria (prompts, turnos, segundos de agente, abortos, errores, reintentos), series compactas por tarea para percentiles exactos por ventana, y panel de repos git (primer commit + días/commits por mes). Escanea `agent_behavior.repo_roots` del config (local, sin GITHUB_TOKEN). `--validate` valida contra el schema. |
| `scripts/viz-agent.py` | Genera `data/agent-dashboard.html`: **Comportamiento del agente** (flags: `--update-docs` refresca el bloque AGENT-DOCS del README, `--check-docs` lo verifica), las métricas del talk de Ronacher con el mismo selector de período del dashboard FPA (todo/YTD/año/trimestre/mes/rango contiguo pre-calculados en Python; el JS solo elige). Muestra prompts/día, duración de tarea P50/P90/P99, tiempo activo del agente (y horas de reloj), abortos/errores/reintentos, por modelo, repos creados/mantenidos y escala de automatización, con provenance por cifra y cobertura por fuente. |
| `scripts/nightly-update.sh` | **Job nocturno**: regenera reporte + Gantt + dashboard de contexto + dashboard FPA + guía + índice, sincroniza el CHECK-DOCS del README y, si hay cambios, commitea y pushea (deploy a Pages sale del push vía CI). Corre vía systemd user timer `coffee-nightly.timer` (03:30, `Persistent=true`). `--no-push` para probar sin tocar git. |
| `scripts/model-cost-estimate-v0.py` | **Estimador v0 de coste por unidad aceptada** (spike coffe-dnx.10, fuera del nightly). Cruza `session_spend` (ventana + proyecto + modelo) con señales locales de resultado (`git log` y `.beads/issues.jsonl` por repo) para estimar `$` por bead cerrado **sin** depender de la cohorte de `coffe-dnx.7/.9`. Separación estricta de carriles de coste (`real` pay-per-token vs `notional` de suscripción, nunca rankeados entre sí), asignación uno-a-uno de cada cierre a una sola sesión, ventanas acotadas a 1 h con cohorte ambigua declarada, bootstrap por cluster (proyecto × día) y umbrales de comparabilidad derivados (`provisional: true`). Flags: `--since/--until`, `--unit {bead,commit}` (commit es diagnóstico, no decide), `--markdown/--json`. Declara lo que no puede medir: proyectos sin repo local (`unattributed`), `mixed`, repos con export de beads stale y el carril notional, donde el coste marginal de un plan plano es 0. |

### Datos generados

Jerarquía del sitio (coffe-gen.5): el dashboard principal es **Uso y
costos de IA** (`data/fpa-dashboard.html`); el dashboard de insights
(`data/dashboard.html`, antes generado por `scripts/viz-dashboard.py`)
fue **eliminado** del repo y del deploy — todo su contenido está cubierto
por el dashboard principal (sin visitas registradas; histórico en git).
El Gantt se conserva como visualización única de su tipo. El índice
enlaza todos los dashboards publicados y cada página publicada lleva el
chip "← Volver al índice" (`site_theme.back_link()`); ambos invariantes
los cuida `tests/test_site_nav.py`.

| Archivo | Tamaño | Contenido |
|---------|--------|-----------|
| `data/usage_report_v3.json` | 10.7M | **Reporte principal.** Interacciones del scope in-scope (charly/sk/ak, coffe-vp8). Incluye hourly, daily, monthly, projects, sessions, skills, commands, multitasking, project_daily (matriz para el Gantt), energía estimada por modelo (coffe-7mj, *assumed*) y context_metrics por sesión de Pi (epic add-context-dashboard: pico por segmento de compactación, atribución de chars por fuente, models_turns, coste por sesión con null con razón; estimación chars/chars_per_token — *assumed*, default 4, subestima ~25% el contexto real: español/código ~3 chars/token; ver ratio de validación en context_metrics.meta). Última regeneración: ver CHECK-DOCS. |
| `data/fpa-dashboard.html` | 11.9M | **Dashboard principal — Uso y costos de IA.** Resumen ejecutivo, KPIs, presupuestos, bridge precio-volumen-mix (con selector de mes), forecast, alertas, economía de suscripción, patrones de uso. 7 vistas (una a la vez a todo ancho, tabs + deep-link por hash; Resumen, Costo, Desglose, Modelos — scorecard de cohorte con veredicto de la regla de decisión, coffe-dnx.6/8) + selector de periodo; export CSV/SVG; share-URL; disclosure por defecto solo en la sección primaria de cada vista; marginalia con guía a 4 niveles. En <https://charly-vibes.github.io/coffee/data/fpa-dashboard.html>. |
| `data/context-dashboard.html` | 350K | **Dashboard de contexto** (Pi-only): distribución del pico por sesión, composición por fuente, tiempo mes×modelo, coste, ley de crecimiento y patologías. En <https://charly-vibes.github.io/coffee/data/context-dashboard.html>. |
| `data/fpa-guide.html` | 38K | **Guía de análisis.** Los 22 análisis del dashboard explicados a 4 niveles (ELI5 → experto), en español, con grounding verificado por `--check-docs`. En <https://charly-vibes.github.io/coffee/data/fpa-guide.html>. |
| `data/gantt-multitasking.html` | 155K | **Visualización Gantt.** Actividad por proyecto/día, fila de concurrencia diaria, toggle interacciones/presencia, tooltips. Abrir en navegador (o en <https://charly-vibes.github.io/coffee/data/gantt-multitasking.html>). |
| `data/usage_report_v2.json` | 285K | Reporte v2 sin filtrar. 94,115 interacciones (incluye proyectos no-charly). |
| `data/usage_hourly.json` | 398K | Datos hora a hora de v2 (sin filtrar). |
| `data/daily_summary.json` | 32K | Resumen diario v2. |
| `data/tool_timeline.json` | 1.5K | Timeline de herramientas (primera/última vez). |
| `data/agent_metrics.json` | 2.5M | **Dataset del comportamiento del agente.** `daily` (prompts/turnos/segundos/abortos/errores/reintentos), `tasks` (series paralelas `day`/`s`/`sp`/`src`/`model`/`f` más `att`/`log` de reintentos (coffe-wdr), `cls` de taxonomía glue/judgment/repair (coffe-d7b) y `tokens` por tarea (coffe-o50) para percentiles exactos), `models_stats` (retry y shares por clase), `models_acceptance` (first-pass acceptance y rework por modelo, coffe-x4k), `models_attention` (minutos humanos por accepted ticket vs budget, coffe-93vb), `repos` (días con commit por mes), `ops` (10 slices: latency, completion+intervention, fallback, quota, subscription, concurrency, runway, offpeak, costshape, nightlane) y `metadata.coverage` por fuente (pi, claude-cli con y sin señal de aborto; amp/omp/codex fuera con razón). |
| `data/agent-dashboard.html` | 583K | **Dashboard Comportamiento del agente.** Métricas del talk de Ronacher por período (prompts/día, P90 de tarea, horas de agente, abortos/reintentos, repos creados/mantenidos, escala) + detalle mensual, tabla por modelo y cobertura de fuentes. En <https://charly-vibes.github.io/coffee/data/agent-dashboard.html>. |
| `data/ddl_effect.json` | 148K | **Efecto del toolset ddl.** Panel repo × mes (adopción, dosis, recovery, latencia, CI, proxies git, ah findings) + ITS/DiD/dosis-respuesta con provenance por cifra (coffe-q9z). |
| `data/task_beads.json` | 699K | **Join tareas ↔ beads** (coffe-v7wn.5): cada tarea con su bead atribuida (explicit/git/temporal con confianza), coste por bead y accepted_beads del ledger. Lo leen ops.cost_per_bead, ops.completion y el estimador v0. |
| `data/bead_index.json` | 57K | Agregados repo × mes desde `.beads/issues.jsonl` sin texto de issues (coffe-dnx.4); lo valida el nightly con `--validate-bead`. |
| `data/model_eval.json` | 88B | Esqueleto de corridas del evaluador de modelos (`scripts/model-eval.py`, coffe-dnx.7/.9): vacío hasta la primera corrida. |
| `data/ddl-dashboard.html` | 132K | **Dashboard ddl.** 6 vistas (adopción, dosis-respuesta, pre/post+DiD, lazo de feedback, errores, calidad) + disclosure de confusores (coffe-31l..46h). En <https://charly-vibes.github.io/coffee/data/ddl-dashboard.html>. |

### Documentos

| Archivo | Contenido |
|---------|-----------|
| `data/resumen-datos-v3.md` | **Resumen final.** Datos filtrados solo charly, con tablas mensuales, sesiones, skills, comandos, proyectos top. Refleja el snapshot de 2026-06-10; el JSON actual ya lo supera (ver nota abajo). |
| `data/resumen-datos-2026-06-10.md` | Resumen preliminar v2 (sin filtrar). |
| `docs/model-cost-estimate-v0.md` (+ `.json`) | Salida del estimador v0 (`scripts/model-cost-estimate-v0.py`), generada a mano el 2026-11-26 para la ventana 2026-09-01 → fin del reporte. Trae la metodología, la cobertura (proyectos resueltos, eventos acreditados) y lo excluido con razón; el `.json` es la evidencia regenerable. **No** la refresca el nightly: si el reporte cambia, hay que re-correr el script. |
| `docs/agent-ops-metrics.md` | **Catálogo de métricas del comportamiento del agente** (secciones A–E): qué mide cada slice `agent_metrics_ops_*`, definiciones, provenance y los faltantes por prioridad. Referenciado por los propios slices como fuente de la convención (p.ej. ops.runway, ops.nightlane). |
| `docs/model-eval-protocol.md` | **Protocolo del evaluador de modelos** (coffe-dnx): esquema de `config/model_eval.json`, reglas de corrida y validación del runner (`scripts/model-eval.py`). |

> **Nota:** el boceto de la serie vive en `microdancing/drafts/serie-aprendizaje-6-meses-boceto.md`, no en este repo.

> **Nota de vigencia (2026-09-20):** `usage_report_v3.json` fue regenerado el 2026-09-20 con el periodo hasta septiembre (140,564 interacciones, 40 proyectos; coffe-6i8 arregló el schema: `tokens_by_model` a 2 niveles y `concurrency.reason` nullable). Las cifras de `resumen-datos-v3.md` y del apartado "Snapshot histórico
(2026-06-10)" reflejan ese snapshot (81,887 interacciones); son históricas,
no están actualizadas.

Los JSON en `data/` son **derivados**: la fuente son los logs locales de cada herramienta (`~/.claude`, `~/.pi/agent`, `~/.amp`), que no están versionados. En una máquina sin esos logs el tracker no produce datos reales (ver guard en `main()`).

### Taxonomía: fuente × proveedor × plan (coffe-c15.5)

Tres dimensiones separadas en cada fila de interacción y en los agregados:

| Dimensión | Campo | Valores | Pregunta que responde |
|-----------|-------|---------|----------------------|
| **fuente** (harness) | `source` / `tool` | `pi`, `claude-cli`, `amp`, `codex`, `omp` | ¿qué extractor produjo la fila? |
| **proveedor** | `provider` | `openrouter`, `z.ai`, `anthropic`, `openai`, `google`, `github-copilot`, `minimax`, `qwen`, `kimi`, `mistral`, `deepseek`, `opencode-zen`, `ampcode` | ¿quién sirvió/facturó los tokens? |
| **plan** | `plan` | ids de `config/fpa.json subscriptions` (`glm-plan`, `qwen-token-plan-individual`, `kimi-coding`, `minimax-token-plan`, `codex`, `claude-cli`, `gemini-cli`) o `null` | ¿qué lane de suscripción paga esto? |

Reglas (evidencia de rutas en `ak/ryan archive/catitas/data/raw/subscription-subsidies/provider-lanes-2026-11-30.md`):

- El campo `tool` es SOLO el harness — pi ya no filtra `openrouter`/`copilot`/etc. dentro de `tool`; el router va en `provider`.
- Un agregador (openrouter, opencode-zen) o una API PAYG (anthropic directa desde pi) **nunca declara plan** (`plan: null`) — un plan solo reclama su propio canal (coffe-fj6i).
- omp no registra provider: el proveedor se deriva del prefijo del model id (`z-ai/` → `z.ai`), y los model ids pelados (`glm-5.3-flash`) van al gateway del harness (`opencode-zen` — evidencia 2026-11-30). omp no declara plan todavía: decidirlo exige la dimensión route de coffe-fj6i.
- Emisión: buckets (`hourly`/`daily`/`projects`) llevan `providers` + `plans` como contadores `{nombre: n}`; en `monthly` ambos adoptan la forma rica `{interactions, cost_effective, cost_real}` (misma asimetría que ya tenía `tools`); `session_spend` lleva `providers` (dict) y `plan` (único, `null` si mezcla plan+PAYG). Los hourly además llevan `plans_detail` (coffe-wy4b): mismo formato rico que `tools` (`{req,in,out,cache_read,cache_write,cost_eff,cost_real}`) pero por plan; filas sin plan (PAYG/agregador) no emiten.
- **Coste real por lane (review CORR-001)**: la atribución de fee de suscripción usa `plan`, no `tool` — una sesión pi con ruta `google-gemini-cli` sigue cubierta por la sub gemini-cli y una pi con ruta `anthropic` es PAYG (real=efectivo) aunque ambas tengan `tool='pi'`.

## Uso / Reproducibilidad

Requisitos: Python ≥ 3.9 — solo stdlib, sin dependencias que instalar.

### Tests

```bash
python3 tests/test_tracker.py   # funciones puras + golden de aggregate() (24 tests)
python3 tests/test_viz.py       # smoke de los HTML en Chromium real (opcional: playwright)
REGEN_GOLDEN=1 python3 tests/test_tracker.py  # regenerar golden (revisar diff antes de aceptar)
```

El contrato del reporte está spec'd en `specs/usage-report-v3.schema.json`;
los viz scripts lo validan con `--validate` (requiere `jsonschema`, opcional).

**Fuente de verdad:** `data/charges.json` (ledger) y `data/usage_report_v3.json`
(dataset, regenerado por `scripts/nightly-update.sh`). Los goldens de tests
(`tests/golden/`) son snapshots de regresión derivados: cuando el ledger o el
dataset cambian de forma intencional, regenerarlos con `REGEN_GOLDEN=1` y
revisar el diff antes de aceptar (coffe-9w0).

El golden de las agregaciones del dashboard
(`tests/golden/fpa-summary-snapshot.json`, `tests/test_fpa.py`) corre contra
un **dataset congelado** (`tests/fixtures/usage-report-frozen.json`), no
contra el dataset vivo — así el regen diario del nightly no amanece la suite
roja (coffe-xvt). Se regenera solo ante cambios de lógica/schema:
`REGEN_GOLDEN=1 python3 tests/test_fpa.py` (y refrescar el fixture si el
regen es intencional).

```bash
python3 scripts/usage-tracker.py   # regenera data/usage_report_v3.json (requiere los logs locales)
python3 scripts/usage-tracker.py --since 2026-01-01 --until 2026-06-30 --output data/usage_report_v2.json
                                   # subconjunto reproducible: ventana temporal (extremos inclusive, fechas UTC; coffe-snj)
python3 scripts/viz-gantt.py       # regenera data/gantt-multitasking.html desde el JSON
python3 scripts/viz-fpa.py         # regenera data/fpa-dashboard.html desde el JSON
python3 scripts/viz_fpa_guide.py   # regenera data/fpa-guide.html desde la guía en docs/
python3 scripts/viz-fpa.py --check-docs  # verificar cifras del README (FPA-143)
python3 scripts/viz-gantt.py [reporte.json] [salida.html]  # rutas alternativas
```

Notas de reproducibilidad entre máquinas:

- El tracker **no sobreescribe** el reporte si extrae < 1,000 interacciones (máquina sin logs); usa `--force` para forzar.
- Con `--since/--until` (ventana temporal, extremos inclusive) la extracción es un subconjunto: el umbral de 1,000 no aplica (una ventana angosta legítimamente extrae poco), se registra la ventana pedida en `metadata.window`, y **es obligatorio `--output`** (o `--force`) para no pisar el dataset principal de `data/` con un subconjunto.
- Los buckets hourly/daily usan la **TZ local** de la máquina que extrae (`LOCAL_TZ` en el script): dos máquinas con TZ distinta producen agregaciones horarias distintas.
- Las cuotas de suscripción y los precios por modelo ya NO están hardcoded: el tracker los carga de **`config/fpa.json`** (`subscriptions` y `model_pricing` versionado por fecha efectiva, coffe-mbz). Para cambiar precios/planes editá el config. Si no hay config disponible, usa constantes hardcodeadas como fallback con un warning; `--config RUTA` (o env `TRACKER_CONFIG`) apunta a otro config — una ruta explícita inexistente aborta con error. El reporte lo documenta: `metadata.config_source` y `model_pricing_config` reflejan lo cargado.

### Regeneración nocturna (coffe-nly1)

`scripts/nightly-update.sh` corre el pipeline completo de regeneración (usage-tracker → agent-metrics-tracker (`--validate`) + los 10 slices `agent_metrics_ops_*` → ddl-effect-tracker → viz-agent (+`--update-docs`/`--check-docs`) → viz-ctx → Gantt → viz-fpa (+guía) → viz-ddl → viz-index → update-readme-docs → `--check-docs` ×2) y pushea a `main` si hay cambios; `scripts/update-readme-docs.py` refresca los bloques CHECK-DOCS/CTX-DOCS del README reutilizando `expected_doc_figures()` de `viz-fpa.py` (única fuente del formato) y deriva del disco la columna Tamaño de la tabla de datos generados. Corre vía timer de systemd user (`coffee-nightly.timer`, diario 03:30, `Persistent=true`), instalado en `~/.config/systemd/user/`. Logs: `journalctl --user -u coffee-nightly.service`. Flag `--no-push` para correr sin commit/push.

### GitHub Pages

El deploy es vía **GitHub Actions** (no hay branch `gh-pages`): `.github/workflows/deploy-pages.yml` publica un índice (`index.html`), el Gantt (regenerado en CI) y los JSON de `data/` en cada push a `main`. Único requisito manual: Settings → Pages → Source: *GitHub Actions*.

## Estado de los datos

<!-- CHECK-DOCS:BEGIN -->
- Interacciones: 386,981
- Proyectos: 125
- Costo efectivo: $2,510.91
- Costo real: $1,540.20
- Cash real (ledger): $1,516.72
- Sesiones: 4,523
- Periodo: 2025-12-23 → 2026-12-01
<!-- CHECK-DOCS:END -->

Nota: `Costo real` es la suma mensual del tracker (fees implícitos del
calendario + p2p tracker, *assumed*); `Cash real (ledger)` es el cash
real pagado según el ledger `data/charges.json` (*reported*, FPA-003;
coffe-a31.2/3). Ambos números no se suman entre sí (FPA-002): efectivo
es la estimación del tracker, cash es la factura real de los proveedores
y difieren porque las cuotas implícitas son un calendario, no un gasto.

Alcance de `metadata.charges_total_real` (coffe-c15.11): es el **total
acumulado del ledger** `data/charges.json` desde su primer asiento
($1,716.72 — incluye ~$200 de cargas anteriores al inicio del reporte,
2025-12-23); el cash del **período del reporte** es el `Cash real (ledger)`
del bloque CHECK-DOCS ($1,516.72). Mismo ledger, ventanas distintas: no
son la misma cifra ni se recalculan una desde la otra.

### Energía estimada (coffe-7mj)

El reporte incluye `monthly[].energy_kwh_by_model` y `energy_kwh`:
kWh **estimados** por modelo, calculados como
`(input + output + cache_write + cache_read × 0.10) × J/token del tier / 3.6e6`.
Los coeficientes (flash 0.03 / mid 0.1 / frontier 0.2 J/token entregado)
vienen del config `energy_coefficients` versionado por fecha y son
estimaciones de laboratorio — Luccioni et al. ("Power Hungry
Processing"), Hugging Face AI Energy Score — nunca mediciones: la
metadata registra `energy_provenance: "assumed"` siempre. Los modelos
con interacciones pero sin telemetría de tokens (amp, `<synthetic>`)
emiten `null` con razón. Referencia de contexto: Google reportó 0.24 Wh
por prompt mediano de Gemini Apps (0.03 gCO2e), que NO calibra uso CLI
agéntico (contextos 10–100× mayores). El multiplicador de cache_read es
el parámetro dominante: con 0% / 10% / 100% la banda total es
~18 / ~33 / ~175 kWh. El dashboard publica esta banda en la vista
"Energía" (coffe-5ng): `monthly[].energy_kwh_band` {low, high} — el
mismo método recomputado con cache factor 0.0 y 1.0 — y el total del
periodo con banda (33.5 kWh nominal, 17.7–175.2 en el dataset
congelado).

### Comportamiento del agente (add-agent-behavior-dashboard)

Métricas del talk *Build the Workshop Before the Software Factory* (Armin
Ronacher) sobre los logs locales, con selector de período pre-calculado:

- **Tarea** = un prompt de usuario y los turnos que dispara hasta el prompt
  siguiente. El tiempo del agente suma los turnos (`durationMs` del log, o el
  gap desde el evento previo, con tope `gap_cap_minutes` = 30 para no contar
  inactividad humana). Se emite además el tiempo de reloj de la tarea
  (`sp`, tope `max_task_minutes`). El día se atribuye en la **TZ del reporte**
  (`metadata.timezone`), igual que los buckets del resto del sitio: un prompt
  de las 22:30 locales cuenta en su día local, no en el UTC siguiente.
- **Pushback**: abortos (`stopReason: aborted`) y errores (`stopReason:
  error`) por cada 100 tareas, más **reintentos** por cada 100 prompts: el
  prompt que llega dentro de `retry_window_minutes` **desde el último turno**
  de una tarea que terminó en fallo (una tarea sin actividad no genera
  reintento). claude-cli no escribe stopReason: sus abortos son *missing* con
  razón, nunca 0; sus preámbulos de reanudación (mensaje `user` inyectado por
  el harness) se excluyen del conteo de prompts, igual que en el tracker
  principal (FPA-140).
- **Prompts/día**: prompts de usuario (no interacciones de API, que incluyen
  tool calls) por día activo y por día calendario.
- **Repos**: creados = primer commit dentro de la ventana; mantenidos = >5
  días con commit en la ventana (`min_commit_days`); "vuelven" = además
  commits en ≥2 meses distintos (`min_returning_months`). Fuente: `git log`
  local de `agent_behavior.repo_roots` — no requiere GITHUB_TOKEN.
- **Cobertura declarada**: pi (turnos + abortos, sesiones on-disk desde
  2026-04), claude-cli (turnos, sin señal de aborto), amp/omp/codex fuera del
  cálculo de tareas con la razón en `metadata.coverage`. Los forks de pi se
  deduplican por id de sesión (se toma el archivo más largo). Los turnos
  previos al primer prompt (sesiones retomadas) y los prompts inyectados
  excluidos se cuentan en `metadata.orphan_turns` /
  `metadata.preamble_prompts_skipped`, y las raíces de repos inexistentes en
  `metadata.repo_roots_missing` (nunca se ignoran en silencio).

Las ventanas (todo, YTD, año, trimestre, mes y todo rango contiguo ≥2 meses)
se calculan en Python con percentiles exactos sobre las tareas de la ventana
— nunca promediando P90 mensuales. Esquema en
`specs/agent-metrics.schema.json`; tests en `tests/test_agent_metrics_{contract,tasks,beads,sessions,task_beads}.py`
y `tests/test_viz_agent.py` (el JS se ejecuta en node con stub de DOM, incluida
la ventana vacía y el deep-link por hash). Las cifras headline del README las
escribe `scripts/viz-agent.py --update-docs` y las verifica `--check-docs`
(bloque `AGENT-DOCS`, mismo patrón que FPA-143/CTX-DOCS).

Cifras headline (guard `--check-docs`; bloque generado por `viz-agent.py
--update-docs`):

<!-- AGENT-DOCS:BEGIN -->
- Prompts por día activo: 41,3
- Duración de tarea P90: 2,6 min
- Horas de agente por día activo: 0,83
- Repos creados en el período: 97
- Repos mantenidos: 81
- Ventanas de período: 99
- Tope de gap (min): 30
- Ventana de reintento (min): 5
- Días con commit para mantenido: 5
<!-- AGENT-DOCS:END -->

### Efecto del toolset ddl (add-ddl-effectiveness-analysis, coffe-zx5)

`scripts/ddl-effect-tracker.py` produce `data/ddl_effect.json` (schema:
`specs/ddl-effect.schema.json`, validado con `--validate`; sin
`jsonschema` en el runtime — stdlib-only vía `scripts/schema_validate.py`).
Evalúa si el toolset de dulce-de-leche mejora outcomes: panel repo × mes
(`monthly[]`, repos sin señal afuera del array, nunca celdas imputadas),
con `analysis.its` (pre/post con IC bootstrap), `analysis.did` (DiD 2×2
contra control) y `analysis.dose_response` (Spearman). **Toda cifra lleva
tag de provenance** (`reported` / `derived` / `cached` / `missing`, mismo
estándar que fpa-dashboard) y los gaps son explícitos: `null` con razón,
nunca `0` fake; celdas con `n < 3` no se grafican ni correlacionan;
fechas de adopción faltantes se muestran vacías, sin imputar. En esta
familia **no hay score compuesto**: los 4 proxies de calidad van lado a
lado, cada uno con su bias declarado (D8).

Parámetros y caches (se leen de `config/fpa.json` → `ddl_effect.*`; el
wiring de lectura aterriza con coffe-q9z):

- **`ddl_effect.repo_aliases`:** mapeo explícito de cwd crudo de sesiones a repo
canónico — match exacto, sin fuzzy (el cwd de pi es un path mungeado,
no un nombre de repo GitHub).
- **Cache gh (`gh_runs_incremental`, TTL 7 días):** runs de GitHub
Actions por repo, incremental — dentro del TTL no hay red
(provenance `cached`); stale → refetch de runs posteriores a
`fetched_until` con merge dedupe por `id`; red muerta conserva el cache
stale con `provenance: missing`. Dependabot excluido del fail-rate.
- **Cache terapia (`data/cache/terapia_errors.json`, TTL semanal):**
errores por clase de terapia, mismo patrón incremental que gh.
- **Umbrales y determinismo:** `min_n = 3` en Spearman y DiD
(`n_insuficiente` → `null` con razón, nunca correlación fake); dosis sin
varianza (toda la flota ~1) → `sin_varianza` declarada; bootstrap con
`seed_bootstrap: 42` fija (IC 95%, 10k resamples).

Primera regeneración con datos reales (coffe-q9z, 2026-10-19): 15 repos,
54 filas de panel, 42 ITS, 7 DiD. Gaps honestos visibles: `errors_api` y
`terapia` no se desglosan por repo-mes (missing con razón — terapia es
query global); `sessions` cuenta sólo sesiones pi (las demás fuentes no
exponen cwd por sesión); `openspec` sin CI upstream (mirror local sin
remote, 404 → missing). Cache en `data/cache/` (gh_runs, gh_topics,
terapia_errors, ah_findings) — TTL 7 días.

### Snapshot histórico (2026-06-10)

Cifras del primer análisis cerrado (enero–junio 2026); el dataset vivo ya
las supera — ver CHECK-DOCS y la nota de vigencia más abajo.

- **81,887 interacciones** de enero 11 a junio 10 (solo charly)
- **5 fuentes:** Claude CLI, Pi (Codex + Gemini CLI + OpenRouter), Amp, Codex CLI standalone (coffe-2sy), omp (`~/.omp/agent/sessions`, agregada el 2026-11-11)
- **Filtro in-scope (coffe-vp8):** incluye repos de los tres orgs — charly, sk- y ak- (excluye phorma, ~/Downloads, etc.)
- **Mensual:** enero (929 Amp), febrero (719), marzo (263), abril (20,671), mayo (57,647), junio (1,658)
- **Modelos:** Sonnet 4.6 (~55K), Opus 4.6/4.7 (~12K), GPT-5.4 (~9K), GPT-5.5 (~3K), Gemini 3 Pro (~500), DeepSeek V4 (~400)
- **Herramientas (extractores actuales, coffe-c15.11):** claude-cli, pi, amp, codex standalone, omp
- **Costo efectivo:** $3,160.94
- **Costo real (estimado):** $65.58 (con suscripciones)
- **1,884 sesiones:** 48% cortas (1-10 turns), 18% autónomas (con Agent)
- **Skills:** 29, lidera rule-of-5-universal (115 usos)
- **Comandos:** 49, /clear domina (307), /rule-of-5-universal (62)
- **Multitasking (nuevo):** 54.6% de horas activas con ≥2 proyectos simultáneos, promedio 2.31 proyectos/hora, máximo 10 proyectos en una misma hora (2026-07-27 22:00). 51% de días con ≥2 proyectos.
- **38 proyectos charly** (tras normalizar nombres duplicados entre fuentes; antes contaban 59)
- **38 proyectos:** miblioteca ($870), atril ($471), dont ($403) top 3

### ⚠️ Alcance de las métricas de sesión (sesgo conocido, coffe-i31)

- **Las métricas de sesión son solo de Claude Code.** `extract_session_stats()`
  lee `~/.claude/dashboard-cache.json` (fuente histórica superior: Claude Code
  rota/borra los JSONL viejos del disco) — las ~557 sesiones Pi charly/sk desde
  enero 2026 no están en `sessions`, buckets FPA-116, `/clear` per 100
  (FPA-117/118) ni concurrencia (FPA-120). El dashboard las presenta como
  globales sin nota de provenance: subestimadas ~30%.
- **`/clear` es de Claude Code; Pi usa `/new`** ("Start a new session") y el
  TUI lo intercepta — nunca aparece como user message en el JSONL de Pi. El
  contador de `commands` (solo `~/.claude/history.jsonl`) no ve comandos de Pi.
- **Semántica distinta:** en Claude Code `/clear` resetea contexto *dentro* del
  mismo archivo de sesión; en Pi cada `/new` abre archivo nuevo — la señal de
  reset correcta para Pi es el conteo de archivos por proyecto.
- **`path-cli` (crate [toolpath](https://github.com/empathic/toolpath)):**
  evaluado como fuente de sesiones Pi (spike 2026-09-20). SÍ sirve:
  `path p cache sync` → `~/.toolpath/documents/*.json` con `token_usage`
  por paso, modelo, timestamps, `working_dir` y el árbol de sesiones Pi
  preservado (semántica correcta para FPA-116/120). NO reemplaza al tracker:
  solo ve 107 sesiones Claude (las on-disk) vs 1,884 del dashboard-cache, no
  soporta Amp, y el schema (`agent-coding-session/v1.x`) evoluciona rápido —
  cualquier uso requiere preflight (binario, versión de kind, frescura del
  cache). Plan: híbrido — Pi vía cache toolpath (o conteo de archivos como v1),
  Claude vía dashboard-cache, Amp hand-rolled, provenance por fuente.
- **El dashboard-cache es frágil y el tracker lo protege (coffe-0c8,
  antecedente coffe-jg3).** Claude Code reescribe
  `~/.claude/dashboard-cache.json` truncando turns de sesiones viejas sin
  aviso — el 2026-10-21 una reescritura v9 borró ~49k interacciones
  históricas (abril–mayo) en silencio. Mitigación en dos capas: (1) el
  nightly snapshottea el cache a `~/.claude/cache-snapshots/`
  (`cache-YYYY-MM-DD.json`, rotación 14 días) antes de regenerar; (2) el
  tracker aborta la regen (fail-loud) si las interacciones claude-cli de un
  mes caen >20% (`TRACKER_MONTHLY_DROP_PCT`) respecto al reporte vigente —
  recuperar el snapshot más reciente y reintentar; solo con `--force`
  explícito se acepta una caída conocida (el nightly la acepta con
  `TRACKER_FORCE=1`, una vez y documentada). La corrección estructural
  (claude-cache-only → fuente estable) queda abierta como decisión futura:
  mientras los jsonl vivos no cubran el histórico, el cache sigue siendo la
  única fuente para abril–mayo 2026.
- **Pérdida confirmada e irrecuperable (2026-11-11).** El detalle
  interaction-level de claude-cli de mar–may 2026 se perdió en la fuente:
  el cache truncó esos turns y los jsonl fueron podados después del nightly
  de 2026-10-21. Verificación por checksum: el cache vivo, el backup manual
  de `~/.claude/backups/` (POST-recorte, pese a su nombre) y los 14
  snapshots sobrevivientes son byte-idénticos entre sí — no existe copia
  pre-recorte que restaurar. El dataset vigente hasta esa fecha
  (287,950 interacciones, periodo → 2026-10-21) conserva los agregados
  mensuales de esos meses y sigue consultable en la historia de git; los
  dashboards vivos muestran la caída como es (sin rellenar con los
  agregados viejos — misma política FPA-008: nunca datos fake). El
  regen con `--force` del 2026-11-11 (que además agrega omp como quinta
  fuente) tomó el dataset nuevo como baseline del guard.

## Gasto por proyecto × día y por sesión (add-session-spend-report)

El reporte emite dos secciones nuevas (schema `usage-report-v3.schema.json`,
ambas requeridas):

- **`project_daily_spend[proyecto][día]`** — coste efectivo, coste real
  sub_cost y tokens (`in`/`out`/`cache_read`/`cache_write`) por proyecto y
  día. Sparse: solo días con actividad. El rollup mensual cuadra con
  `project_monthly` (testeado); la suma del día cuadra con el bucket
  `daily` global (coffe-c15.10: `daily[].cost_real` es **tracker-only**,
  sin fees de suscripción — el coste del día no incluye el calendario de
  cuotas y la invariante mensual es
  `monthly.cost_real == sum(daily.cost_real) + subscription_fees`,
  testeada; diario y mensual no cuadran sin sumar los fees).
- **`session_spend[]`** — una fila por sesión nativa in-scope (coffe-c15.9:
  no se parte ni se fusiona): `session_id` (stem del archivo — el archivo
  ES la sesión en pi/claude/codex; el hilo en amp), `day`, `start`/`end`,
  `source`, `model` (o `mixed`), `n_interactions`, costes y tokens. Un
  hilo que tocó varios repos lleva `project: "mixed"` y un desglose
  `projects` por repo (interacciones/costes/tokens) — no se inventan filas
  por repo. Coste ausente → `null` +
  `cost_reason` (misma cadena canónica de context_metrics), nunca 0 fake.
  `session_id_fallback: true` cuando el log no trae identificador nativo
  (claude_cache_only: hash de reserva). `lane` (coffe-q0l): `batch`/`sync`
  del endpoint que usó el runner — el único lane no-null de sus filas,
  `mixed` + `lane_reason` si difieren; clave ausente hoy (ningún runner
  escribe la señal todavía: el dato queda vacío hasta entonces).

**Asimetría documentada (sesiones que cruzan medianoche):** la fila de
`session_spend` se atribuye al día local de su primera interacción
(`LOCAL_TZ`, misma TZ que los buckets — cambiar de máquina de extracción
desplaza los límites de día), mientras que los buckets diarios reparten
por interacción. Una sesión que cruza medianoche suma su coste completo
en un solo día: la suma `session_spend` del día difiere de
`project_daily_spend` exactamente en esas sesiones (flag
`crosses_midnight`). El dashboard las marca en el drill-down.

**Placeholders {} / [] en `data/` y en el fixture congelado:** los logs
de claude-cli de ~mayo 2026 fueron podados localmente después del nightly
de 2026-10-21 (ver issue beads coffe-jg3) — una regen local produciría un
dataset parcial. Hasta que el nightly regenere con las secciones reales,
ambos archivos llevan las claves vacías (honestas: no afirman datos) y la
vista "Gasto diario" del dashboard muestra n/a con razón.

## Lo único que sigue sin resolver

- **Enero 1-10.** Información no disponible. Los primeros commits (jams, fabbro) son del 6-7 de enero pero no hay logs de qué herramienta se usó. Amp arranca recién el 11. Posiblemente Claude Code sin persistencia de sesiones en ese entonces.
- **Fechas exactas de suscripción.** En el script uso estimaciones (Pro $20 → Max $100 → Pro $20). Pendiente confirmar fechas exactas.

### 📊 Posibles visualizaciones

Con los datos actuales podemos generar:

1. **Gráfica mensual:** interacciones + costo, con línea de creación de repos superpuesta
2. **Timeline de herramientas:** cuándo entró y salió cada herramienta/modelo
3. **Distribución de sesiones:** histograma de largos de sesión (1-10, 11-50, 51-100, 100+)
4. **Autonomía en el tiempo:** % de sesiones con Agent por mes
5. **Costo real vs efectivo:** barras apiladas mostrando suscripción vs pay-per-token
6. **Heatmap hora a día:** qué horas del día se usaba más la IA (los datos ya están en usage_report_v3.json)

## Próximos pasos

1. [x] ~~Confirmar fechas exactas de suscripción Claude (Pro→Max→Pro)~~ ✅ **Mar 19 Pro → Abr 19 Max → Jun 19 Pro**
2. [ ] Investigar gap de enero 1-10 (¿Claude web? ¿Cursor?)
3. [x] ~~Generar dashboard HTML con Chart.js~~ ✅ **Descartado: `scripts/viz-fpa.py` genera `data/fpa-dashboard.html` con SVG inline, stdlib-only (FPA-145)**
4. [ ] Empezar a escribir post principal con datos reales
5. [ ] Interpretar el Gantt: los gaps sin actividad (vacaciones?) y los bloques densos de julio-agosto (¿migración masiva? ¿agentes paralelos?)

<!-- CTX-DOCS:BEGIN -->
- Sesiones con contexto: 2663
- Excluidas (patológicas): 34
- Stubs: 0
- Pico p50 (tok): 72342
- Ratio validación: 1.28
- Factor chars/token: 4
<!-- CTX-DOCS:END -->
