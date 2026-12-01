# Estado: núcleo supersedido por otra ruta (2026-12-01)

El cambio pedía renombrar la dimensión `tools` → `sources` (breaking) y
agregar `providers`/`plans`. Lo que shipped (coffe-c15.5..c15.11, coffe-wy4b —
cerrado 2026-12-01) resolvió la SEMÁNTICA sin los renombres: `tools` queda
como dimensión harness (decisión documentada en `scripts/viz_fpa_kpis.py:26` y
README taxonomía), y se agregan `providers` + `plans_detail` en
monthly/hourly/session_spend/buckets. Los delta specs de `usage-report` y
`fpa-dashboard` de este cambio describen el diseño NO tomado y no se
sincronizan. Lo único implementado según spec y sincronizado: los labels de
proyecto normalizados en el dashboard de contexto (coffe-c15.8).
