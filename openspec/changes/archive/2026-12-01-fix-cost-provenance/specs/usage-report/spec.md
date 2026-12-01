## ADDED Requirements

<!-- Housekeeping 2026-12-01: ajustado al implementar — semántica host-aware
(coffe-98w) y eslabón más débil (coffe-c15.3) en vez de `mixed`. Quedan fuera
del delta, como deuda en ticket bd: `cost_effective_provenance` en
`projects` y `session_spend` (hoy solo metadata/monthly), la declaración del
campo en specs/usage-report-v3.schema.json y la definición de los cuatro tags
en la guía. -->

### Requirement: coste reportado cero no es coste ausente

El tracker SHALL (debe) modelar el coste como `float | None`: `None` es
desconocido y `0` es reportado. Un `usage.cost.total == 0` SHALL (debe)
conservarse como 0 y NO SHALL (debe) disparar estimación. La estimación SHALL
(debe) aplicarse solo con coste ausente/`totalFromProvider:false` y pricing
conocido; si no hay pricing, el coste es `null` con razón. Modelos `:free` y
planes SHALL (debe)N tener `cost_real=0`.

#### Scenario: modelo free con coste 0

- **WHEN** un turno de `openrouter/free` reporta `{"cost": {"total": 0}}`
- **THEN** `cost_effective` y `cost_real` son 0, sin estimación

#### Scenario: plan con coste 0 y tokens

- **WHEN** un turno de un plan (p. ej. `qwen-token-plan-individual`) reporta
  `totalFromProvider: false` con tokens
- **THEN** `cost_real` y `cost_effective` son 0 reportados con provenance
  `missing` — el plan no se estima a precio de lista (semántica host-aware,
  coffe-98w)

#### Scenario: coste desconocido

- **WHEN** un turno no trae `usage.cost` y el modelo no tiene pricing
- **THEN** el coste es `null` con razón, nunca `default_rates` silencioso

### Requirement: provenance del coste efectivo

El agregado de coste efectivo SHALL (debe) llevar `cost_effective_provenance`
∈ `reported|derived|assumed|missing` con semántica de eslabón más débil
(coffe-c15.3): un solo componente estimado degrada el agregado completo y un
agregado con estimaciones NO SHALL (debe) etiquetarse `reported`. `metadata`
SHALL (debe) incluir el desglose por provenance (`cost_provenance` con las
sumas por tag). El tag `mixed` queda restringido al vocabulario legacy de
`session_spend[].cost_provenance` (coffe-dnx.2).

#### Scenario: agregado con mezcla

- **WHEN** un mes suma llamadas reportadas y estimadas
- **THEN** su `cost_effective_provenance` es el eslabón más débil de su
  composición (p. ej. `assumed`) y la metadata muestra cuánto aporta cada
  tag

#### Scenario: todo reportado

- **WHEN** todas las filas del agregado traen coste del proveedor
- **THEN** la provenance es `reported`

#### Scenario: estimación de suscripción

- **WHEN** un plan no factura por token y se estima su API-equivalente
- **THEN** la provenance es `assumed` y `cost_real` sigue separado