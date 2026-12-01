<!-- Housekeeping 2026-12-01: los dos ADDED (`reconciliación de cuota de
suscripción con el ledger` y `alcance del total del ledger`) NO se
implementaron y su caso motivador se resolvió por otra vía (coffe-a31
corrigió el calendario para igualar el ledger; coffe-c15.11 documentó el
alcance del total en el README). Quedan registrados como diseño no tomado en
este archivo archivado; no se sincronizan. -->

## MODIFIED Requirements

### Requirement: granularidad proyecto × día con coste y tokens

El tracker SHALL (debe) emitir en `project_daily_spend[proj][day]` el coste
efectivo, el coste real tracker (sin fees de suscripción) y los tokens
`in`/`out`/`cache_read`/`cache_write` por proyecto y día, con agregación pura
e inyectable y emisión sparse igual que `project_daily`. La suma de
`cost_real` sobre todos los proyectos/días de un mes SHALL (debe) coincidir con
`cost_real_total_tracker`; los fees SHALL (debe)n vivir solo en
`monthly[].cost_real`.

#### Scenario: proyecto con gasto en un día

- **WHEN** una sesión del proyecto registra turnos con telemetría en un día
- **THEN** `project_daily_spend[proj][day]` suma el coste y los tokens de
  esas interacciones, y la suma sobre todos los proyectos del día cuadra con
  el bucket diario global (`daily[day].cost_effective`)

#### Scenario: día sin actividad en un proyecto

- **WHEN** un proyecto no tiene interacciones en un día
- **THEN** no existe la entrada `project_daily_spend[proj][day]`

#### Scenario: rollup mensual cuadra con project_monthly

- **WHEN** se suman los días de `project_daily_spend[proj]` de un mes
- **THEN** los tokens y el coste efectivo del mes cuadran con
  `project_monthly[proj]` (FPA-012) para ese proyecto

#### Scenario: suma diaria de coste real sin fees

- **WHEN** se suman `daily[].cost_real` de todos los días del reporte
- **THEN** coincide con `metadata.cost_real_total_tracker`; el fee mensual
  aparece una sola vez en `monthly[].cost_real`