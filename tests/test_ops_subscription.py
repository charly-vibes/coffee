"""Tests de ops.subscription (scripts/agent_metrics_ops_subscription.py) —
epic coffe-a5v, hijo coffe-9fp: utilización de suscripción sobre insumos
sintéticos, sin logs reales.
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import agent_metrics_ops_subscription as sub  # noqa: E402

CONFIG = {
    "subscriptions": {
        "claude-cli": [
            {"start": "2026-04-01", "end": "2026-04-30",
             "label": "Max $100/mes", "monthly_fee": 100.0},
        ],
    },
}
MAPPING = sub.compile_mapping([
    {"priority": 10, "pattern": "claude", "family": "claude-cli", "version": "v"},
    {"priority": 20, "pattern": "gpt", "family": "codex", "version": "v"},
])


def row(source, day, model, cost):
    return {"source": source, "day": day, "model": model, "cost_effective": cost}


class TestUtilization(unittest.TestCase):
    def test_utilization_math(self):
        spend = [row("claude-cli", "2026-04-10", "claude-sonnet", 25.0),
                 row("claude-cli", "2026-04-20", "claude-sonnet", 50.0)]
        out = sub.compute_subscription(spend, CONFIG, MAPPING)
        p = out["periods"][0]
        self.assertEqual(p["cost_imputed"], 75.0)
        self.assertEqual(p["utilization"], 0.75)
        # headroom_daily = (100 - 75) / 30 días
        self.assertAlmostEqual(p["headroom_daily"], 25.0 / 30, places=2)
        self.assertNotIn("reason", p)

    def test_fee_zero_null_with_reason(self):
        cfg = {"subscriptions": {"codex": [
            {"start": "2026-10-06", "end": "2026-11-06", "label": "trial", "monthly_fee": 0}]}}
        spend = [row("codex", "2026-10-10", "gpt-5", 12.0)]
        out = sub.compute_subscription(spend, cfg, MAPPING)
        p = out["periods"][0]
        self.assertIsNone(p["utilization"])
        self.assertIn(sub.NO_FEE_REASON, p["reason"])
        self.assertEqual(p["cost_imputed"], 12.0)

    def test_absent_config_lists_all_models(self):
        spend = [row("claude-cli", "2026-04-10", "claude-sonnet", 5.0),
                 row("codex", "2026-04-11", "gpt-5", 3.0)]
        out = sub.compute_subscription(spend, {}, MAPPING)
        self.assertEqual(out["periods"], [])
        self.assertEqual(len(out["models_without_period"]), 2)
        self.assertTrue(all(m["reason"] == sub.NO_CONFIG_REASON
                            for m in out["models_without_period"]))

    def test_period_filter_respected(self):
        spend = [row("claude-cli", "2026-04-05", "claude-sonnet", 10.0),
                 row("claude-cli", "2026-05-05", "claude-sonnet", 99.0),
                 row("codex", "2026-04-05", "gpt-5", 7.0)]
        out = sub.compute_subscription(spend, CONFIG, MAPPING)
        self.assertEqual(out["periods"][0]["cost_imputed"], 10.0)

    def test_provider_scoped_period_filters_by_model_family(self):
        """coffe-9ev: entrada de suscripción con campo `provider` (familia del
        model_mapping) suma solo sesiones cuya familia matchea — fuente de
        sesión irrelevante (GLM llega vía pi, compartido con deepseek).
        RED-first: hoy compute_subscription filtra solo por source."""
        mapping = sub.compile_mapping([
            {"priority": 10, "pattern": "z-ai/glm|glm-", "family": "glm", "version": "v"},
            {"priority": 20, "pattern": "deepseek", "family": "deepseek", "version": "v"},
        ])
        cfg = {"subscriptions": [
            {"source": "glm-plan", "provider": "glm", "start": "2026-11-01",
             "end": "2026-11-30", "label": "GLM Coding Plan Pro $80/mes",
             "monthly_fee": 80.0},
        ]}
        spend = [row("pi", "2026-11-05", "z-ai/glm-5.3-flash", 30.0),
                 row("pi", "2026-11-10", "glm-5.3-flash", 20.0),
                 row("pi", "2026-11-12", "deepseek-v4.1-flash-1017", 99.0),
                 row("pi", "2026-12-01", "z-ai/glm-5.3-flash", 50.0)]
        out = sub.compute_subscription(spend, cfg, mapping)
        p = out["periods"][0]
        self.assertEqual(p["cost_imputed"], 50.0)  # solo glm dentro del período
        self.assertEqual(p["utilization"], 0.625)
        # deepseek queda sin período; los glm cubiertos
        wo = {m["model"] for m in out["models_without_period"]}
        self.assertIn("deepseek-v4.1-flash-1017", wo)
        self.assertNotIn("z-ai/glm-5.3-flash", wo)

    def test_models_without_period_populated(self):
        spend = [row("claude-cli", "2026-04-05", "claude-sonnet", 1.0),
                 row("amp", "2026-04-05", "amp", 2.0),
                 row("gemini-cli", "2026-04-05", "gemini", 3.0)]
        out = sub.compute_subscription(spend, CONFIG, MAPPING)
        unmapped = {m["model"] for m in out["models_without_period"]}
        self.assertIn("amp", unmapped)
        self.assertIn("gemini", unmapped)
        self.assertNotIn("claude-sonnet", unmapped)
        self.assertTrue(all(m["reason"] == sub.NO_MODEL_REASON
                            for m in out["models_without_period"]))

    def test_provenance_and_coverage_emitted(self):
        spend = [row("claude-cli", "2026-04-01", "claude-sonnet", 10.0),
                 row("claude-cli", "2026-04-02", "claude-sonnet", 10.0)]
        out = sub.compute_subscription(spend, CONFIG, MAPPING)
        self.assertEqual(out["provenance"], {"subscription": "derived"})
        cov = out["coverage"][0]
        # 2 días con gasto de 30 del período → 6.7%
        self.assertAlmostEqual(cov["coverage_pct"], 100.0 * 2 / 30, places=1)
        self.assertIsNone(cov["reason"])

    def test_headroom_null_without_bounds(self):
        cfg = {"subscriptions": {"claude-cli": [
            {"start": None, "end": None, "label": "sin fechas", "monthly_fee": 50.0}]}}
        out = sub.compute_subscription([], cfg, MAPPING)
        p = out["periods"][0]
        self.assertIsNone(p["headroom_daily"])
        self.assertIn(sub.NO_BOUNDS_REASON, p["reason"])


class TestCreditGrant(unittest.TestCase):
    """coffe-suvp: credit_grant opcional — fee + metered allowance + prepaid
    credit grant (ChatGPT Pro 100/200/500 → $100/$200/$500 créditos API/mes;
    Claude Max/Ultra $100/$200/mo). Paridad 1:1, expiran al fin del ciclo
    (no cubren más que el costo del período), no rollover, excluidos del uso
    de Codex/Claude Code agents (lane notional)."""

    def _cfg(self, grant):
        e = {"start": "2026-11-01", "end": "2026-11-30",
             "label": "Pro", "monthly_fee": 200.0}
        if grant is not None:
            e["credit_grant"] = grant
        return {"subscriptions": {"codex": [e]}}

    def test_sin_grant_output_identico(self):
        """Aceptación 3: shadow price SIN CAMBIO cuando credit_grant=0/ausente."""
        spend = [row("codex", "2026-11-10", "gpt-6", 150.0)]
        base = sub.compute_subscription(spend, self._cfg(None), MAPPING)
        zero = sub.compute_subscription(spend, self._cfg({"amount": 0}), MAPPING)
        for out in (base, zero):
            p = out["periods"][0]
            self.assertEqual(p["cost_imputed"], 150.0)
            self.assertEqual(p["utilization"], 0.75)
            self.assertNotIn("net_cost", p)
            self.assertNotIn("utilization_net", p)
            self.assertNotIn("credit_grant", p)

    def test_sin_grant_razon_post_nov2026(self):
        """coffe-bi07: período nov-2026 sin grant → 'sin grant configurado'
        (la regla ya aplica)."""
        spend = [row("codex", "2026-11-10", "gpt-6", 150.0)]
        p = sub.compute_subscription(spend, self._cfg(None), MAPPING)["periods"][0]
        self.assertEqual("sin grant configurado", p["grant_reason"])

    def test_sin_grant_razon_pre_nov2026_no_retroactivo(self):
        """coffe-bi07: período previo a nov-2026 → 'sin grant: reglas desde
        nov-2026' (los Max $100 de mar-may 2026 NO son retroactivos)."""
        cfg = {"subscriptions": {"claude-cli": [
            {"start": "2026-03-19", "end": "2026-04-19",
             "label": "Max $100/mes", "monthly_fee": 100.0}]}}
        spend = [row("claude-cli", "2026-04-01", "claude-sonnet", 75.0)]
        p = sub.compute_subscription(spend, cfg, MAPPING)["periods"][0]
        self.assertEqual("sin grant: reglas desde nov-2026", p["grant_reason"])
        self.assertNotIn("credit_grant", p)

    def test_con_grant_net_cost_y_utilization_net(self):
        spend = [row("codex", "2026-11-10", "gpt-6", 150.0)]
        p = sub.compute_subscription(spend, self._cfg(
            {"amount": 100, "provider": "openai", "period": "monthly"}),
            MAPPING)["periods"][0]
        # amount_usable = min(100, 150) = 100 → net_cost = 50.
        self.assertEqual(p["credit_grant"]["amount"], 100)
        self.assertEqual(p["grant_provenance"], "assumed (config)")
        self.assertEqual(p["net_cost"], 50.0)
        self.assertEqual(p["utilization"], 0.75)  # base intacta
        self.assertEqual(p["utilization_net"], 0.25)  # 50/200

    def test_grant_excede_costo_no_negativo(self):
        """Los créditos expiran: no cubren más que el costo del período."""
        spend = [row("codex", "2026-11-10", "gpt-6", 30.0)]
        p = sub.compute_subscription(spend, self._cfg(
            {"amount": 500, "provider": "openai", "period": "monthly"}),
            MAPPING)["periods"][0]
        self.assertEqual(p["net_cost"], 0.0)
        self.assertEqual(p["utilization_net"], 0.0)

    def test_grant_malformado_ignorado_con_warning(self):
        import contextlib
        import io
        spend = [row("codex", "2026-11-10", "gpt-6", 150.0)]
        for bad in ({"amount": -5}, {"amount": "x"}, {"provider": "openai"},
                    {"amount": 100, "provider": 3}, "nope"):
            err = io.StringIO()
            with self.subTest(bad=bad):
                with contextlib.redirect_stderr(err):
                    p = sub.compute_subscription(
                        spend, self._cfg(bad), MAPPING)["periods"][0]
                self.assertNotIn("net_cost", p)
                self.assertIn("credit_grant", err.getvalue())

    def test_normalize_entry_acepta_grant_valido(self):
        g = {"amount": 100, "provider": "openai", "period": "2026-11"}
        e = sub._normalize_entry("codex", {"credit_grant": g})
        self.assertEqual(e["credit_grant"], g)


class TestQwenCreditLane(unittest.TestCase):
    """coffe-9of8: lane notional de créditos qwen-token-plan-individual."""

    def _qwen_mapping(self):
        return sub.compile_mapping([
            {"priority": 10, "pattern": "qwen|deepseek",
             "family": "qwen-token-plan-individual", "version": "v"},
        ])

    def _qwen_cfg(self):
        return {"subscriptions": {"qwen-token-plan-individual": [
            {"start": "2026-11-01", "end": "2026-11-30",
             "label": "Token Plan Individual (notional, créditos)",
             "monthly_fee": None, "promo": True,
             "credits": {"night_window": {"start": "22:00", "end": "08:00",
                                          "tz": "UTC+8"},
                         "night_factors": {"qwen3.8-max": 0.4,
                                           "qwen3.8-flash": 0.4,
                                           "deepseek-v4.1-flash-1017": 0.5}}}]}}

    def test_qwen_period_present_and_normalized(self):
        # (a) la entrada existe en config/fpa.json real y normaliza completa
        config = json.loads((Path(__file__).resolve().parent.parent
                             / "config" / "fpa.json").read_text(encoding="utf-8"))
        periods = [p for p in sub.subscription_periods(config)
                   if p["source"] == "qwen-token-plan-individual"]
        self.assertEqual(len(periods), 1)
        p = periods[0]
        self.assertEqual((p["start"], p["end"]), ("2026-11-01", "2026-11-30"))
        self.assertIsNone(p["monthly_fee"])  # notional-unpriced: no se inventa
        self.assertTrue(p["promo"])  # limited-time, validez no publicada
        credits = p["credits"]
        self.assertEqual(credits["night_window"]["tz"], "UTC+8")
        self.assertEqual(credits["night_factors"]["qwen3.8-max"], 0.4)
        self.assertEqual(credits["night_factors"]["deepseek-v4.1-flash-1017"], 0.5)
        self.assertEqual(credits["night_factors"]["auto"], 1.0)
        # $comment vive en la entrada cruda de config (se pierde al normalizar)
        raw = config["subscriptions"]["qwen-token-plan-individual"][0]
        comment = raw.get("$comment", "")
        self.assertIn("notional", comment)

    def test_qwen_lane_never_dollar_imputed(self):
        # (b) utilization n/a con razón — NUNCA cost_effective/fee
        spend = [row("qwen-token-plan-individual", "2026-11-05",
                     "qwen3.8-max", 25.0)]
        out = sub.compute_subscription(spend, self._qwen_cfg(),
                                       self._qwen_mapping())
        p = out["periods"][0]
        self.assertIsNone(p["utilization"])
        self.assertIsNone(p["cost_imputed"])  # no proxy en dólares
        self.assertIsNone(p["headroom_daily"])
        self.assertIn(sub.NO_CREDIT_RATES_REASON, p["reason"])
        self.assertEqual(p["pricing"], "credits_notional")
        self.assertEqual(p["sessions_in_period"], 1)
        # el gasto del lane no contamina el resto ni models_without_period
        self.assertNotIn("qwen3.8-max",
                         {m["model"] for m in out["models_without_period"]})

    def test_night_factor_window_utc8(self):
        # (c) ventana 22:00–08:00 UTC+8, cruza medianoche
        lane = self._qwen_cfg()["subscriptions"]["qwen-token-plan-individual"][0]
        self.assertEqual(sub.night_factor("qwen3.8-max", 23, lane), 0.4)
        self.assertEqual(sub.night_factor("qwen3.8-max", 12, lane), 1.0)
        self.assertEqual(sub.night_factor("deepseek-v4.1-flash-1017", 23, lane), 0.5)
        self.assertEqual(sub.night_factor("auto", 23, lane), 1.0)
        # borde: 22:00 entra, 08:00 sale
        self.assertEqual(sub.night_factor("qwen3.8-flash", 22, lane), 0.4)
        self.assertEqual(sub.night_factor("qwen3.8-flash", 8, lane), 1.0)

    def test_night_factor_ventana_sin_cruce_de_medianoche(self):
        # ventana genérica 09:00–18:00 (w_start < w_end): dentro aplica el
        # factor del modelo, fuera 1.0. La ventana viene de config
        # (night_window), así que el guard del caso genérico es contrato.
        lane = {"credits": {"night_window": {"start": "09:00", "end": "18:00"},
                            "night_factors": {"qwen3.8-max": 0.4}}}
        self.assertEqual(sub.night_factor("qwen3.8-max", 12, lane), 0.4)
        self.assertEqual(sub.night_factor("qwen3.8-max", 9, lane), 0.4)
        self.assertEqual(sub.night_factor("qwen3.8-max", 17, lane), 0.4)
        self.assertEqual(sub.night_factor("qwen3.8-max", 8, lane), 1.0)
        self.assertEqual(sub.night_factor("qwen3.8-max", 18, lane), 1.0)
        self.assertEqual(sub.night_factor("qwen3.8-max", 5, lane), 1.0)


def irow(source, day, model, cost, interactions=0):
    r = row(source, day, model, cost)
    r["n_interactions"] = interactions
    return r


class TestUnattributed(unittest.TestCase):
    """coffe-nk7a: gasto de una fuente trackeada (tiene períodos en el
    calendario) que ningún período cubre → entrada explícita con
    unattributed: true + unattributed_reason en vez de drop silencioso.
    ADITIVO: no toca períodos existentes ni utilization/credit_grant."""

    def test_month_without_period_flagged(self):
        # calendario que termina 2026-05-19: junio entero sin período
        cfg = {"subscriptions": {"claude-cli": [
            {"start": "2026-03-19", "end": "2026-04-19",
             "label": "Max $100/mes", "monthly_fee": 100.0},
            {"start": "2026-04-19", "end": "2026-05-19",
             "label": "Max $100/mes", "monthly_fee": 100.0},
        ]}}
        spend = [irow("claude-cli", "2026-06-05", "claude-sonnet", 100.0, 1000),
                 irow("claude-cli", "2026-06-20", "claude-sonnet", 245.04, 6849)]
        out = sub.compute_subscription(spend, cfg, MAPPING)
        unatt = [p for p in out["periods"] if p.get("unattributed")]
        self.assertEqual(len(unatt), 1)
        u = unatt[0]
        self.assertEqual(u["source"], "claude-cli")
        self.assertEqual(u["label"], "unattributed 2026-06")
        self.assertTrue(u["unattributed"])
        self.assertEqual(u["unattributed_reason"], sub.NO_PERIOD_REASON)
        self.assertEqual(u["cost_imputed"], 345.04)
        self.assertEqual(u["interactions"], 7849)
        self.assertIsNone(u["monthly_fee"])
        self.assertIsNone(u["utilization"])
        self.assertIsNone(u["headroom_daily"])
        # los períodos reales no ganan el flag
        for p in out["periods"][:2]:
            self.assertNotIn("unattributed", p)

    def test_tranche_after_period_end_flagged_with_bounds(self):
        # calendario real: Pro $20 2026-05-19→06-19; junio 1–19 cubierto,
        # el tramo 06-20+ sin período queda explícito con sus límites
        cfg = {"subscriptions": {"claude-cli": [
            {"start": "2026-05-19", "end": "2026-06-19",
             "label": "Pro $20/mes", "monthly_fee": 20.0}]}}
        spend = [irow("claude-cli", "2026-06-10", "claude-sonnet", 200.0, 5000),
                 irow("claude-cli", "2026-06-19", "claude-sonnet", 100.0, 2000),
                 irow("claude-cli", "2026-06-25", "claude-sonnet", 45.04, 849)]
        out = sub.compute_subscription(spend, cfg, MAPPING)
        self.assertEqual(out["periods"][0]["cost_imputed"], 300.0)
        unatt = [x for x in out["periods"] if x.get("unattributed")]
        self.assertEqual(len(unatt), 1)
        self.assertEqual((unatt[0]["start"], unatt[0]["end"]),
                         ("2026-06-25", "2026-06-25"))
        self.assertEqual(unatt[0]["cost_imputed"], 45.04)
        self.assertEqual(unatt[0]["interactions"], 849)

    def test_fully_covered_month_not_flagged(self):
        # mayo completo cubierto por dos períodos (frontera 05-19 compartida,
        # hoy se cuenta en ambos — semántica existente, no se cambia)
        cfg = {"subscriptions": {"claude-cli": [
            {"start": "2026-04-19", "end": "2026-05-19",
             "label": "Max $100/mes", "monthly_fee": 100.0},
            {"start": "2026-05-19", "end": "2026-06-19",
             "label": "Pro $20/mes", "monthly_fee": 20.0}]}}
        spend = [irow("claude-cli", "2026-05-05", "claude-sonnet", 800.67, 900),
                 irow("claude-cli", "2026-05-19", "claude-sonnet", 10.0, 3),
                 irow("claude-cli", "2026-05-31", "claude-sonnet", 90.0, 200)]
        out = sub.compute_subscription(spend, cfg, MAPPING)
        self.assertFalse(any(p.get("unattributed") for p in out["periods"]))
        by_start = {p["start"]: p["cost_imputed"] for p in out["periods"]}
        self.assertEqual(by_start["2026-04-19"], 810.67)
        self.assertEqual(by_start["2026-05-19"], 100.0)

    def test_uncovered_rows_via_provider_family_covered(self):
        # coffe-9ev: período provider-scoped cubre por familia en cualquier
        # fuente; solo lo de fuera de la ventana queda unattributed
        mapping = sub.compile_mapping([
            {"priority": 10, "pattern": "glm", "family": "glm", "version": "v"}])
        cfg = {"subscriptions": [
            {"source": "glm-plan", "provider": "glm", "start": "2026-11-01",
             "end": "2026-11-30", "label": "GLM", "monthly_fee": 80.0}]}
        spend = [irow("pi", "2026-11-05", "glm-5.3-flash", 10.0, 5),
                 irow("pi", "2026-12-05", "glm-5.3-flash", 20.0, 7)]
        out = sub.compute_subscription(spend, cfg, mapping)
        unatt = [x for x in out["periods"] if x.get("unattributed")]
        self.assertEqual(len(unatt), 1)
        self.assertEqual(unatt[0]["source"], "pi")
        self.assertEqual(unatt[0]["cost_imputed"], 20.0)

    def test_untracked_source_not_duplicated(self):
        # fuente SIN períodos en config ya aparece en models_without_period;
        # no genera entradas unattributed (sin calendario no hay "tramo")
        spend = [irow("amp", "2026-06-05", "amp", 10.0, 5)]
        out = sub.compute_subscription(spend, CONFIG, MAPPING)
        self.assertFalse(any(p.get("unattributed") for p in out["periods"]))
        self.assertIn("amp", {m["model"] for m in out["models_without_period"]})

    def test_credit_lane_uncovered_rows_flagged(self):
        # coffe-9of8: filas del source del lane fuera de su ventana quedan
        # explícitas; el lane sigue sin imputar dólares (cost_imputed None),
        # la entrada unattributed reporta el PAYG no cubierto, otra cosa
        mapping = sub.compile_mapping([
            {"priority": 10, "pattern": "qwen", "family": "qwen", "version": "v"}])
        cfg = {"subscriptions": {"qwen-lane": [
            {"start": "2026-11-01", "end": "2026-11-30", "label": "lane",
             "monthly_fee": None,
             "credits": {"night_window": {"start": "22:00", "end": "08:00"}}}]}}
        spend = [irow("qwen-lane", "2026-12-05", "qwen3.8-max", 25.0, 9)]
        out = sub.compute_subscription(spend, cfg, mapping)
        unatt = [x for x in out["periods"] if x.get("unattributed")]
        self.assertEqual(len(unatt), 1)
        self.assertEqual(unatt[0]["cost_imputed"], 25.0)
        self.assertEqual(out["periods"][0]["cost_imputed"], None)

    def test_render_includes_unattributed_row(self):
        ops = {"subscription": {
            "periods": [{"source": "claude-cli", "label": "unattributed 2026-06",
                         "start": "2026-06-01", "end": "2026-06-30",
                         "monthly_fee": None, "cost_imputed": 345.04,
                         "interactions": 7849, "utilization": None,
                         "headroom_daily": None, "unattributed": True,
                         "unattributed_reason": sub.NO_PERIOD_REASON,
                         "reason": sub.NO_PERIOD_REASON}],
            "models_without_period": [], "provenance": {}, "coverage": []}}
        html = sub.render_section(ops)
        self.assertIn("unattributed 2026-06", html)
        self.assertIn(sub.NO_PERIOD_REASON, html)


class TestJuneReconciliation(unittest.TestCase):
    """coffe-nk7a: reconciliación mayo/junio contra charges_real_by_month.

    Fixture con los números del ticket y el ledger transcripto en
    data/charges.json (capture 2026-09-20): claude-cli $100 Max 2026-03-19,
    $100 Max 2026-04-19, $20 Pro 2026-05-19 — y NADA en 2026-06/07 (ni
    suscripción, ni api_cycle $0, ni créditos PAYG; último uso 2026-06-19).
    El cargo Pro se asienta por FECHA de factura (2026-05-19 → mes mayo,
    prepay) mientras su cobertura corre hasta 2026-06-19: por eso
    charges_real_by_month no tiene entrada 2026-06 para claude-cli. La
    investigación no encontró evidencia de un período real adicional para
    junio (sin tail de Pro, sin gracia, sin ciclo API facturado) → el
    calendario (config/fpa.json) NO se toca; el entregable es el estado
    unattributed para tramos sin cobertura."""

    # data/charges.json → providers.claude-cli agregado por mes de factura
    LEDGER_CLAUDE_BY_MONTH = {"2026-03": 100.0, "2026-04": 100.0,
                              "2026-05": 20.0}

    def _calendar(self):
        return {"subscriptions": {"claude-cli": [
            {"start": "2026-03-19", "end": "2026-04-19",
             "label": "Max $100/mes", "monthly_fee": 100.0},
            {"start": "2026-04-19", "end": "2026-05-19",
             "label": "Max $100/mes", "monthly_fee": 100.0},
            {"start": "2026-05-19", "end": "2026-06-19",
             "label": "Pro $20/mes", "monthly_fee": 20.0}]}}

    def test_ledger_has_no_june_charge_but_calendar_covers_june_head(self):
        # el dato del ticket: charges_real_by_month sin 2026-06 claude-cli
        self.assertNotIn("2026-06", self.LEDGER_CLAUDE_BY_MONTH)
        # el calendario real (config/fpa.json) SÍ cubre 06-01..06-19 con Pro
        config = json.loads((Path(__file__).resolve().parent.parent
                             / "config" / "fpa.json").read_text(encoding="utf-8"))
        pro = [p for p in sub.subscription_periods(config)
               if p["source"] == "claude-cli" and (p["start"] or "") == "2026-05-19"]
        self.assertEqual(len(pro), 1)
        self.assertEqual((pro[0]["start"], pro[0]["end"]),
                         ("2026-05-19", "2026-06-19"))

    def test_may_reconciles_june_head_covered_june_tail_flagged(self):
        # números del ticket: mayo 1,103 interacciones / $900.67 (con período
        # — solo reconciliar); junio 7,849 / $345.04. El uso real de junio
        # cae 06-15..06-19 (todo dentro del período Pro); el tramo post-
        # 06-19 modela el caso que el flag debe surfacear.
        spend = [irow("claude-cli", "2026-05-10", "claude-sonnet", 900.67, 1103),
                 irow("claude-cli", "2026-06-15", "claude-sonnet", 200.0, 5000),
                 irow("claude-cli", "2026-06-19", "claude-sonnet", 145.04, 2849),
                 irow("claude-cli", "2026-06-26", "claude-sonnet", 100.0, 1000)]
        out = sub.compute_subscription(spend, self._calendar(), MAPPING)
        by_start = {p["start"]: p for p in out["periods"]
                    if not p.get("unattributed")}
        # mayo: cubierto por Max, sin flag — el cash real de mayo es el Pro
        # $20 facturado el 05-19 (asiento por fecha, cobertura en jun)
        self.assertEqual(by_start["2026-04-19"]["cost_imputed"], 900.67)
        self.assertNotIn("unattributed", by_start["2026-04-19"])
        self.assertEqual(self.LEDGER_CLAUDE_BY_MONTH["2026-05"], 20.0)
        # junio dentro del período Pro (06-15 + 06-19): sin flag
        self.assertEqual(by_start["2026-05-19"]["cost_imputed"], 345.04)
        self.assertNotIn("unattributed", by_start["2026-05-19"])
        # tramo de junio sin período ni cargo: flag explícito
        unatt = [p for p in out["periods"] if p.get("unattributed")]
        self.assertEqual(len(unatt), 1)
        self.assertEqual(unatt[0]["cost_imputed"], 100.0)
        self.assertEqual(unatt[0]["interactions"], 1000)
        self.assertEqual(unatt[0]["unattributed_reason"], sub.NO_PERIOD_REASON)


def test_schema_acepta_periodo_unattributed():
    """coffe-nk7a fixup (hallazgo del nightly): JuneBackfill emite
    interactions/unattributed/unattributed_reason en el OUTPUT pero el
    schema (additionalProperties:false en periods) los rechazaba —
    ahora declarados como opcionales; se valida el doc real contra
    specs/agent-metrics.schema.json (schema_validate, igual que run_slice)."""
    from schema_validate import validate_against_schema  # noqa: PLC0415
    schema = json.loads((Path(__file__).resolve().parent.parent
                         / "specs" / "agent-metrics.schema.json").read_text(
                             encoding="utf-8"))
    periods = schema["properties"]["ops"]["properties"]["subscription"][
        "properties"]["periods"]
    period = {  # mismo contrato que el bloque unattributed del slice
        "source": "zai", "label": "unattributed 2026-06",
        "start": "2026-06-02", "end": "2026-06-30",
        "monthly_fee": None, "cost_imputed": 12.34, "interactions": 42,
        "utilization": None, "headroom_daily": None,
        "unattributed": True, "unattributed_reason": sub.NO_PERIOD_REASON,
        "reason": sub.NO_PERIOD_REASON,
    }
    errs = validate_against_schema(
        {"periods": [period]}, {"type": "object",
                                "properties": {"periods": periods},
                                "required": ["periods"]})
    assert errs == [], errs
    # y unattributed_reason acepta null también (opcional, string|null)
    null_errs = validate_against_schema(
        {"periods": [dict(period, unattributed_reason=None)]},
        {"type": "object", "properties": {"periods": periods},
         "required": ["periods"]})
    assert null_errs == [], null_errs


if __name__ == "__main__":
    unittest.main()
