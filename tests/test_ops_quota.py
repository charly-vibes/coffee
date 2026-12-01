"""Tests de ops.quota_events (scripts/agent_metrics_ops_quota.py) — coffe-t6e.

Sintéticos: sin dependencia de logs reales. Cubre match de firma,
case-insensitivity, sin-match, config ausente y el hilado de error_message
en agent_metrics_turns.
"""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import agent_metrics_ops_quota as q  # noqa: E402
from agent_metrics_turns import _pi_assistant_turn  # noqa: E402

SIGS = [{"provider": "anthropic", "patterns": ["credit balance is too low",
                                               "billing"]},
        {"provider": "openai", "patterns": ["insufficient_quota"]}]


def A(ts, err=None, model="m"):
    return _pi_assistant_turn({"errorMessage": err, "model": model}, ts,
                              "s", model)


def block(pi_turns, sigs=SIGS, claude_turns=None):
    return q.quota_block({"pi": pi_turns, "claude-cli": claude_turns or []},
                         sigs)


class TestQuotaEvents(unittest.TestCase):
    def test_signature_match_makes_event(self):
        b = block([A("2026-01-01T00:00:00Z",
                     "Error: Credit balance is too low to continue")])
        self.assertEqual(len(b["events"]), 1)
        ev = b["events"][0]
        self.assertEqual(ev["provider"], "anthropic")
        self.assertEqual(ev["signature"], "credit balance is too low")
        self.assertEqual(ev["source"], "pi")
        self.assertEqual(ev["ts"], "2026-01-01T00:00:00Z")
        self.assertEqual(b["counts"], {"anthropic": 1})

    def test_case_insensitive(self):
        b = block([A("t", "INSUFFICIENT_QUOTA: limit reached")])
        self.assertEqual([e["provider"] for e in b["events"]], ["openai"])

    def test_no_match_no_event(self):
        b = block([A("t", "some unrelated error"),
                   A("t2", None)])
        self.assertEqual(b["events"], [])
        self.assertEqual(b["counts"], {})

    def test_config_absent_lists_pi(self):
        b = block([A("t", "Credit balance is too low")], sigs=None)
        reasons = {s["source"]: s["reason"] for s in b["sources_without_signature"]}
        self.assertEqual(reasons["pi"], "no_quota_signatures_configured")
        self.assertEqual(b["events"], [])

    def test_claude_always_without_signature(self):
        b = block([], claude_turns=[{"ts": "t", "role": "assistant"}])
        reasons = {s["source"]: s["reason"] for s in b["sources_without_signature"]}
        self.assertEqual(reasons["claude-cli"], "no_quota_signatures_in_source")

    def test_provenance_and_coverage(self):
        b = block([A("t", "billing error"), A("t2", None)])
        self.assertEqual(b["provenance"], {"quota_events": "derived"})
        cov = {c["source"]: c for c in b["coverage"]}
        self.assertEqual(cov["pi"]["coverage_pct"], 50.0)
        self.assertIsNone(cov["pi"]["reason"])
        self.assertEqual(cov["claude-cli"]["coverage_pct"], 0.0)
        self.assertTrue(cov["claude-cli"]["reason"])

    def test_schema_shape(self):
        b = block([A("t", "billing")])
        from schema_validate import validate_against_schema
        from agent_metrics_ops import SCHEMA_PATH
        import json
        base = Path(__file__).resolve().parent.parent / "data" / "agent_metrics.json"
        doc = json.loads(base.read_text(encoding="utf-8"))
        doc.setdefault("ops", {})
        doc["ops"]["latency"] = {"sources": {}, "providers": {},
                                 "provenance": {"latency": "measured"},
                                 "coverage": []}
        doc["ops"]["quota_events"] = b
        self.assertEqual(validate_against_schema(
            doc, json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))), [])


class TestTurnsErrorMessage(unittest.TestCase):
    def test_pi_assistant_threads_error_message(self):
        t = _pi_assistant_turn({"errorMessage": "quota exceeded"}, "ts", "s", "m")
        self.assertEqual(t["error_message"], "quota exceeded")

    def test_absent_error_message_is_none(self):
        t = _pi_assistant_turn({}, "ts", "s", "m")
        self.assertIsNone(t["error_message"])


class TestRenderSection(unittest.TestCase):
    def test_missing_key_is_na(self):
        html = q.render_section({})
        self.assertIn("n/a", html)
        self.assertIn("quota_events", html)

    def test_present_key_renders_table(self):
        html = q.render_section({"quota_events": block([A("t", "billing")])})
        self.assertIn("<table>", html)
        self.assertIn("anthropic", html)
        self.assertIn("claude-cli", html)


class TestLaneQuotaSignatures(unittest.TestCase):
    """coffe-v7wn.2: quota_signatures por lane + headroom por ventana."""

    LANES = {
        "glm-plan": {
            "error_patterns": ["Weekly/Monthly Limit Exhausted"],
            "windows": {
                "5h": {"limit": 12000, "used": 173, "remaining": 11826,
                       "provenance": "reported",
                       "snapshot_at": "2026-11-30T19:12:18Z"},
                "week": {"limit": 60000, "used": 173, "remaining": 59826,
                         "provenance": "reported",
                         "snapshot_at": "2026-11-30T19:12:18Z"},
                "subscription": {"expires": "2026-12-02 21:02:04",
                                 "provenance": "reported",
                                 "snapshot_at": "2026-11-30T19:12:18Z"},
            },
        },
        "qwen-token-plan-individual": {
            "error_patterns": [],
            "windows": {
                "month": {"per1MonthPercentage": 1.0,
                          "observed_at": "2026-11-30",
                          "provenance": "reported",
                          "source": "QwenCloud RPC per1MonthPercentage"},
                "5h": {"value": None,
                       "reason": "QwenCloud RPC solo expone "
                                 "per1MonthPercentage; sin forma 5h/semana",
                       "provenance": None},
                "week": {"value": None,
                         "reason": "QwenCloud RPC solo expone "
                                   "per1MonthPercentage; sin forma 5h/semana",
                         "provenance": None},
            },
        },
    }

    def block(self, pi_turns=None):
        return q.quota_block({"pi": pi_turns or [], "claude-cli": []},
                             self.LANES)

    def test_429_limit_exhausted_attributed_to_glm_plan(self):
        ev = ("Error: 429 Weekly/Monthly Limit Exhausted. Your limit will "
              "reset at 2026-11-30 21:02:03")
        b = self.block([A("2026-11-29T20:00:00Z", ev)])
        self.assertEqual(len(b["events"]), 1)
        self.assertEqual(b["events"][0]["lane"], "glm-plan")
        self.assertEqual(b["counts"], {"glm-plan": 1})

    def test_headroom_per_window_with_provenance_glm_plan(self):
        b = self.block()
        h = b["headroom"]["glm-plan"]
        self.assertEqual(h["5h"]["remaining"], 11826)
        self.assertEqual(h["week"]["limit"], 60000)
        self.assertEqual(h["5h"]["provenance"], "reported")
        self.assertEqual(h["subscription"]["expires"], "2026-12-02 21:02:04")

    def test_qwen_5h_week_na_with_reason_month_present(self):
        b = self.block()
        h = b["headroom"]["qwen-token-plan-individual"]
        for win in ("5h", "week"):
            self.assertIsNone(h[win]["value"])
            self.assertTrue(h[win]["reason"])
            self.assertIsNone(h[win]["provenance"])
        self.assertEqual(h["month"]["per1MonthPercentage"], 1.0)
        self.assertEqual(h["month"]["provenance"], "reported")

    def test_no_loose_match_on_unrelated_error(self):
        b = self.block([A("t", "some unrelated error"),
                        A("t2", "weekly limit reached differently")])
        self.assertEqual(b["events"], [])
        self.assertEqual(b["counts"], {})

    def test_meta_keys_ignored_in_headroom(self):
        cfg = dict(self.LANES)
        cfg["$comment"] = "nota"
        b = q.quota_block({"pi": [], "claude-cli": []}, cfg)
        self.assertNotIn("$comment", b["headroom"])

    def test_lane_schema_shape(self):
        import json
        from schema_validate import validate_against_schema
        from agent_metrics_ops import SCHEMA_PATH
        base = Path(__file__).resolve().parent.parent / "data" / "agent_metrics.json"
        doc = json.loads(base.read_text(encoding="utf-8"))
        doc.setdefault("ops", {})
        doc["ops"]["quota_events"] = self.block(
            [A("t", "429 Weekly/Monthly Limit Exhausted. Your limit will "
                 "reset at 2026-11-30 21:02:03")])
        self.assertEqual(validate_against_schema(
            doc, json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))), [])

    def test_datetime_ts_normalized_to_iso_string(self):
        """coffe-v7wn.2: en el dataset real los turnos traen ts datetime
        (agent_metrics_turns._dt); el evento debe emitir string ISO, no el
        datetime crudo que rompe el schema en run_slice."""
        import json
        from schema_validate import validate_against_schema
        from agent_metrics_ops import SCHEMA_PATH
        ev = ("Error: 429 Weekly/Monthly Limit Exhausted. Your limit will "
              "reset at 2026-11-30 21:02:03")
        b = self.block([A(datetime(2026, 11, 5, 21, 49, 45, 572000,
                                   tzinfo=timezone.utc), ev)])
        self.assertEqual(len(b["events"]), 1)
        self.assertEqual(b["events"][0]["ts"],
                         "2026-11-05T21:49:45.572000+00:00")
        base = Path(__file__).resolve().parent.parent / "data" / "agent_metrics.json"
        doc = json.loads(base.read_text(encoding="utf-8"))
        doc.setdefault("ops", {})
        doc["ops"]["quota_events"] = b
        self.assertEqual(validate_against_schema(
            doc, json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))), [])


class TestComputeConfigSource(unittest.TestCase):
    """coffe-v7wn.2 fix: compute toma las firmas del fpa.json COMPLETO vía
    inputs['quota_signatures'] (o, si falta, leyéndolo de
    inputs['root'] / 'config' / 'fpa.json'), nunca del bloque agent_behavior
    que run_slice entrega como inputs['config']."""

    FPA = {
        "agent_behavior": {"model_mapping": {"entries": []}},
        "quota_signatures": {
            "glm-plan": {
                "error_patterns": ["Weekly/Monthly Limit Exhausted"],
                "windows": {"5h": {"limit": 12000, "used": 173,
                                   "remaining": 11826,
                                   "provenance": "reported"}},
            },
        },
    }

    def test_compute_reads_full_fpa_from_root(self):
        ev = ("Error: 429 Weekly/Monthly Limit Exhausted. Your limit will "
              "reset at 2026-11-30 21:02:03")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "fpa.json").write_text(
                json.dumps(self.FPA), encoding="utf-8")
            # 'config': {} imita el bloque agent_behavior de run_slice, que
            # no trae quota_signatures: las firmas no pueden salir de ahí.
            b = q.compute({"root": root, "config": {},
                           "turns": {"pi": [A("2026-11-29T20:00:00Z", ev)],
                                     "claude-cli": []}})
        self.assertEqual(b["counts"], {"glm-plan": 1})
        self.assertEqual(b["events"][0]["lane"], "glm-plan")
        self.assertTrue(b["headroom"])
        self.assertEqual(b["headroom"]["glm-plan"]["5h"]["remaining"], 11826)


if __name__ == "__main__":
    unittest.main()
