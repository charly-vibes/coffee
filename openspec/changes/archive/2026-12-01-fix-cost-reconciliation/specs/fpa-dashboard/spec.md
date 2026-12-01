## MODIFIED Requirements

<!-- Housekeeping 2026-12-01: "economía de suscripción" ya está sincronizada
en el spec principal (la sentencia de cuota reportada se retiró: no
implementada, caso motivador resuelto vía coffe-a31). Se sincroniza solo
"vista Gasto diario" con el contrato de deep-link por query. -->

<!-- Housekeeping 2026-12-01: el MODIFIED de "alertas con evidencia" queda
FUERA: su mecanismo (`subscription_fee_reported` + evidencia de ambas cuotas)
no se implementó y el caso motivador se resolvió por otra vía (coffe-a31
corrigió el calendario; verify-plan usa `fee_month_total` con evidencia de una
cuota — coffe-c15.12). El spec principal ya documenta la reconciliación
vigente. -->

### Requirement: economía de suscripción

El Dashboard SHALL (debe) calcular utilización por plan (efectivo ÷ precio),
break-even mensual y headroom, comparar cash cost bajo 4 casos (actual, todo
pay-per-token, todo Pro, todo Max) y declarar que la equivalencia por coste
efectivo ignora usage limits del plan. La economía SHALL (debe) operar sobre
el calendario de suscripciones del config, corregido a las facturas
(coffe-a31), con provenance *assumed*: un panel por periodo del calendario.
Cuando el ledger tenga una cuota `subscription` para el mes, el panel SHALL
(debe) mostrar también la cuota reportada y su provenance.

#### Scenario: break-even visible

- **WHEN** se muestra el panel de un plan
- **THEN** aparecen utilización, break-even y headroom calculados del config

#### Scenario: sin suscripción activa al cierre

- **WHEN** el reporte termina después de la última factura de
  suscripción (p.ej. claude cancelado tras jun 2026)
- **THEN** el plan default del forecast es "sin suscripción" (fee $0) y
  los planes históricos del calendario siguen listables como escenarios

### Requirement: vista Gasto diario: total y desglose por proyecto

El Dashboard SHALL (debe) incluir una vista "Gasto diario" que, a partir de
`project_daily_spend` del reporte, muestre para el día (o rango) seleccionado
el gasto total con delta vs. media de los 7 días previos y el desglose por
proyecto en tabla (coste efectivo *assumed*, coste real tracker y tokens),
siguiendo las convenciones del dashboard: provenance, lenguaje llano,
deep-link, export CSV y pre-cálculo en Python. La serie `cost_real` de la
vista NO SHALL (debe) incluir fees de suscripción; el cash del ledger se
concilia a nivel mensual.

#### Scenario: gasto de un día por proyecto

- **WHEN** se selecciona un día con actividad en varios proyectos
- **THEN** la vista muestra el total del día y la tabla por proyecto, y la
  suma de la tabla cuadra con el bucket diario global del reporte

#### Scenario: deep-link de la vista

- **WHEN** se abre el dashboard con `?view=gasto&day=…` (query params,
  contrato vigente; hash solo legado — coffe-tmm.12)
- **THEN** la vista abre con ese día seleccionado

#### Scenario: día sin actividad

- **WHEN** se selecciona un día sin sesiones in-scope
- **THEN** la vista muestra el estado vacío con la razón (sin actividad o
  fuera del rango del reporte) en vez de un error o tabla vacía silenciosa

#### Scenario: total 0.0 con tokens positivos

- **WHEN** el día tiene tokens > 0 pero coste efectivo 0.0 (modelos sin
  pricing, FPA-008)
- **THEN** la vista muestra la razón junto al total, no un cero silencioso

#### Scenario: alcance del cash real

- **WHEN** se consulta la vista buscando el cash del ledger de cargos
- **THEN** la vista declara que el desglose diario usa la serie tracker
  (sin fees) y que el cash del ledger se concilia a nivel mensual (CRG-F1),
  sin mezclar ambas series en la misma columna

#### Scenario: coste real sin fees

- **WHEN** se suma el `cost_real` de la vista de un mes
- **THEN** coincide con `cost_real_total_tracker` (sin fees) y no con el
  `monthly[].cost_real` que incluye la cuota