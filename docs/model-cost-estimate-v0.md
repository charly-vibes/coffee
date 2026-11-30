# Estimador v0 — coste por unidad aceptada (spike coffe-dnx.10)

Ventana: 2026-09-01 → fin del reporte (tz -3) · unidad: `bead` · sesiones: 2503 · gasto real: $1093.33

Cobertura: 51/102 proyectos, 94.2% del gasto. Créditos: 2473/4516 eventos (2473 unidades distintas). Regla: uno-a-uno: cada evento a la sesión de inicio más cercano. Base: cost = cost_real; cost_imputed = cost_effective (solo notional).

Carril `real` = pay-per-token (dinero del ledger). Carril `notional` = suscripción: `cost` es el dinero real desembolsado, `imputado` el valor equivalente por token. **No se comparan entre sí.**

## Veredicto (solo filas comparables)

- **z-ai/glm-5.3-flash** (unknown): $0.09/unidad (estricto $0.06, n=460; IC90 0.08–0.11), yield LB95 44%, n=1524.

## Tabla completa (n ≥ 10; el resto queda en el JSON)

| modelo | carril | n | yield (LB95) | p50 $/unidad | estricto (n) | IC90 | n prod | p99/p50 | ambigua (unidades) | ¿comparable? |
|---|---|---|---|---|---|---|---|---|---|---|
| `gpt-6-luna` | notional | 17 | 41% | 1.08 | 0.72 (6) | 0.70–5.55 | 11 | 15.7× | 8 (52% de las u.) | ci_ancho(2.24) |
| `gpt-6.1-sol` | notional | 43 | 30% | 0.94 | 0.79 (11) | 0.51–1.76 | 19 | 5.6× | 19 (63% de las u.) | ci_ancho(0.66) |
| `glm-5.3-flash` | real | 148 | 29% | 0.04 | 0.03 (37) | 0.03–0.07 | 54 | 112.3× | 41 (38% de las u.) | ci_ancho(0.66) |
| `kimi-for-coding` | unknown | 10 | 17% | 1.41 | 0.80 (2) | 1.03–3.06 | 4 | 4.9× | 2 (67% de las u.) | n_productivas<10 |
| `MiniMax-M2.7` | unknown | 12 | 25% | 0.68 | 0.81 (5) | 0.61–0.92 | 6 | 2.2× | 3 (25% de las u.) | n_productivas<10 |
| `MiniMax-M3.1-Flash` | unknown | 12 | 19% | 0.19 | 0.18 (3) | 0.11–0.53 | 5 | 2.0× | 7 (40% de las u.) | n_productivas<10 |
| `z-ai/glm-5.3-flash` | unknown | 1524 | 44% | 0.09 | 0.06 (460) | 0.08–0.11 | 704 | 14.0× | 536 (40% de las u.) | sí |
| `glm-5.3-flash` | unknown | 22 | 20% | 0.08 | 0.07 (5) | 0.02–0.15 | 8 | 2.5× | 10 (45% de las u.) | n_productivas<10 |
| `moonshotai/kimi-k2.5` | unknown | 12 | 32% | 0.01 | 0.01 (7) | 0.01–0.02 | 7 | 2.5× | 0 (0% de las u.) | n_productivas<10 |
| `mistralai/mistral-small-3.2-24b-instruct` | unknown | 10 | 11% | 0.00 | 0.00 (3) | 0.00–0.01 | 3 | 69.0× | 0 (0% de las u.) | n_productivas<10 |

13 modelos con n<10 omitidos de la tabla (ver JSON).

Sin atribuir (proyecto sin repo local): 122 sesiones, $58.59.
Excluido `mixed` (sesiones con varios modelos): 520 sesiones, $126.40.

Repos con export de beads no fiable (excluidos): `sk-poco` (stale), `sk-titi` (stale)

Umbrales provisionales: `{"provisional": true, "min_productive": 10, "max_ci_halfwidth_rel": 0.25, "stale_export_days": 30, "max_window_s": 3600, "slack_s": 600, "bootstrap_B": 2000, "bootstrap_seed": 7}`
