# Estimador v0 — coste por unidad aceptada (spike coffe-dnx.10)

Ventana: inicio del reporte → fin del reporte (tz -3) · unidad: `bead` · sesiones: 3311 · gasto real: $1498.57

Cobertura: 65/116 proyectos, 87.9% del gasto. Créditos: 3877/5700 eventos (3877 unidades distintas). Regla: uno-a-uno: cada evento a la sesión de inicio más cercano. Base: cost = cost_real; cost_imputed = cost_effective (solo notional).

Carril `real` = pay-per-token (dinero del ledger). Carril `notional` = suscripción: `cost` es el dinero real desembolsado, `imputado` el valor equivalente por token. **No se comparan entre sí.**

## Veredicto (solo filas comparables)

- **z-ai/glm-5.3-flash** (unknown): $0.09/unidad (estricto $0.06, n=461; IC90 0.08–0.11), yield LB95 44%, n=1530.

## Tabla completa (n ≥ 10; el resto queda en el JSON)

| modelo | carril | n | yield (LB95) | p50 $/unidad | estricto (n) | IC90 | n prod | p99/p50 | ambigua (unidades) | ¿comparable? |
|---|---|---|---|---|---|---|---|---|---|---|
| `gpt-6-luna` | notional | 17 | 41% | 1.08 | 0.72 (6) | 0.70–5.55 | 11 | 15.7× | 8 (52% de las u.) | ci_ancho(2.24) |
| `gpt-6.1-sol` | notional | 43 | 30% | 0.94 | 0.79 (11) | 0.51–1.76 | 19 | 5.6× | 19 (63% de las u.) | ci_ancho(0.66) |
| `gpt-5.4` | notional | 22 | 10% | 0.00 | 0.00 (5) | 0.00–0.00 | 5 | n/a | 8 (0% de las u.) | n_productivas<10 |
| `claude-sonnet-4-6` | notional | 73 | 22% | 0.00 | 0.00 (13) | 0.00–0.00 | 23 | n/a | 22 (67% de las u.) | ci_indefinido |
| `glm-5.3-flash` | real | 201 | 27% | 0.04 | 0.02 (43) | 0.03–0.07 | 66 | 88.1× | 49 (38% de las u.) | ci_ancho(0.65) |
| `kimi-for-coding` | unknown | 10 | 17% | 1.41 | 0.80 (2) | 1.03–3.06 | 4 | 4.9× | 2 (67% de las u.) | n_productivas<10 |
| `MiniMax-M2.7` | unknown | 12 | 25% | 0.68 | 0.81 (5) | 0.61–0.92 | 6 | 2.2× | 3 (25% de las u.) | n_productivas<10 |
| `MiniMax-M3.1-Flash` | unknown | 12 | 19% | 0.19 | 0.18 (3) | 0.11–0.53 | 5 | 2.0× | 7 (40% de las u.) | n_productivas<10 |
| `deepseek/deepseek-v4-flash` | unknown | 225 | 35% | 0.14 | 0.07 (38) | 0.09–0.18 | 92 | 5.6× | 122 (62% de las u.) | ci_ancho(0.34) |
| `z-ai/glm-5.2` | unknown | 10 | 17% | 0.13 | 0.01 (2) | 0.00–0.39 | 4 | 2.4× | 6 (79% de las u.) | n_productivas<10 |
| `z-ai/glm-5.3-flash` | unknown | 1530 | 44% | 0.09 | 0.06 (461) | 0.08–0.11 | 706 | 13.9× | 540 (40% de las u.) | sí |
| `glm-5.3-flash` | unknown | 30 | 22% | 0.06 | 0.06 (7) | 0.00–0.11 | 11 | 5.2× | 14 (44% de las u.) | ci_ancho(0.80) |
| `moonshotai/kimi-k2.5` | unknown | 12 | 32% | 0.01 | 0.01 (7) | 0.01–0.02 | 7 | 2.5× | 0 (0% de las u.) | n_productivas<10 |
| `mistralai/mistral-small-3.2-24b-instruct` | unknown | 10 | 11% | 0.00 | 0.00 (3) | 0.00–0.01 | 3 | 69.0× | 0 (0% de las u.) | n_productivas<10 |
| `gpt-5.4` | unknown | 86 | 42% | 0.00 | 0.00 (30) | 0.00–0.00 | 45 | n/a | 26 (51% de las u.) | ci_indefinido |
| `gpt-5.5` | unknown | 30 | 46% | 0.00 | 0.00 (10) | 0.00–0.00 | 19 | n/a | 12 (43% de las u.) | ci_indefinido |

15 modelos con n<10 omitidos de la tabla (ver JSON).

Sin atribuir (proyecto sin repo local): 267 sesiones, $161.09.
Excluido `mixed` (sesiones con varios modelos): 671 sesiones, $208.50.

Repos con export de beads no fiable (excluidos): `sk-titi` (stale), `sk-poco` (stale)

Umbrales provisionales: `{"provisional": true, "min_productive": 10, "max_ci_halfwidth_rel": 0.25, "stale_export_days": 30, "max_window_s": 3600, "slack_s": 600, "bootstrap_B": 2000, "bootstrap_seed": 7}`
