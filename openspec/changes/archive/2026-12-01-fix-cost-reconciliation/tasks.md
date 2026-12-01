# Tasks: fix-cost-reconciliation

## 1. Reconciliación diaria/mensual

- [x] 1.1 Test: suma de `daily[].cost_real` = `cost_real_total_tracker`
      (sin fees) y `monthly[].cost_real` = tracker + fee.
- [x] 1.2 Test abril/mayo: daily ya no incluye `fee/30`; monthly conserva el
      fee una vez.
- [x] 1.3 Implementar: quitar el prorrateo de fees de los buckets diarios;
      documentar la asimetría.

## 2. Fee asumido vs reportado

- [ ] 2.1 Test mayo 2026: ledger $100 vs config $20 ⇒
      `subscription_fee_reported=100`, `subscription_fee_source="ledger"`,
      `cost_real` usa 100.
- [ ] 2.2 Test sin ledger: source=`config`, fee asumido, provenance assumed.
- [ ] 2.3 Emitir los tres campos por mes y actualizar schema/goldens.

## 3. Alertas y economía

- [ ] 3.1 Test `verify-plan`: sin ledger ⇒ n/a con razón; con ledger ⇒
      múltiplo 9.0× y evidencia de ambas cuotas.
- [x] 3.2 Implementar la selección ledger/config en `viz-fpa.py`.
- [ ] 3.3 Economía de suscripción: distinguir fee reportado vs asumido.

## 4. Gasto diario y alcance del cash

- [x] 4.1 Test: la vista declara que `cost_real` no incluye fees y que el
      cash se concilia a nivel mensual.
- [ ] 4.2 Actualizar `docs/fpa-analyses-guide.md` (cash vs real, fees
      diarios/mensuales).
- [ ] 4.3 Emitir `charges_total_real_period`; documentar ambos totales.
- [x] 4.4 Actualizar README y regenerar dashboards.

## 5. Verificación

- [x] 5.1 Suite de tracker, fpa, charges y viz.
- [x] 5.2 Regenerar `data/usage_report_v3.json`, `data/fpa-dashboard.html`
      y `data/fpa-guide.html`; `--check-docs` verde.
> Housekeeping 2026-12-01: sin tildar lo no implementado — 2.1/2.2/2.3 y 3.3
> (campos `subscription_fee_*` y cuota reportada en paneles) y 4.3
> (`charges_total_real_period`): el caso motivador se resolvió por otra vía
> (coffe-a31 corrigió el calendario; coffe-c15.12 verify-plan con
> `fee_month_total`; coffe-c15.11 documentó el alcance del total). Diseño no
> tomado, registrado en el delta archivado. 3.1 sin tildar: la evidencia de
> verify-plan muestra una sola cuota, no ambas. 4.2 parcial (cash vs real en
> la guía ✓; falta vista Gasto y asimetría de fees — ticket bd de docs).
