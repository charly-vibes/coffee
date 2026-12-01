# Tasks: fix-fpa-view-navigation

## 1. Test primero

- [ ] 1.1 `tests/test_viz.py`: derivar la lista de vistas de los
      `a.tab[data-view]` renderizados (8 vistas) y assertar que la carga
      inicial muestra exactamente una.
- [ ] 1.2 Assertar que cada tab deja visible solo su vista (incluidas
      `gasto` y `energy`).
- [x] 1.3 Red: el test falla con el HTML actual (Gasto diario visible junto
      a Resumen/Hábitos).

## 2. Fix

- [x] 2.1 Agregar `#gasto` a la regla base de hide y a
      `body[data-view="gasto"] #gasto`.
- [x] 2.2 Verificar que el estado inicial (`summary`) no deja `gasto`
      visible.
- [x] 2.3 Regenerar `data/fpa-dashboard.html`.

## 3. Verificación

- [x] 3.1 `python3 -m pytest tests/test_viz.py` verde; altura de Hábitos
      < 2 viewports a 1280×900.
- [x] 3.2 Smoke de las 8 tabs en desktop y mobile (390×844).
- [x] 3.3 Actualizar README si la lista de vistas publicadas cambia.
> Housekeeping 2026-12-01: 1.1/1.2 quedan sin tildar — el smoke existe
> (test_viz_pages.py + test_fpa_f6_smoke.py, desktop+mobile) pero deriva las
> vistas de una constante, no de las tabs renderizadas, y no hay loop per-tab
> sobre las 9. Seguimiento en ticket bd (smoke derive views from tabs).
