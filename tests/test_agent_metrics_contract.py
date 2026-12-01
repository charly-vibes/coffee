#!/usr/bin/env python3
"""test_agent_metrics_contract.py — config, scan de repos, schema del dataset y CLI.

Archivo derivado de test_agent_metrics.py (split por tema, coffe-kav.4).
Cada archivo del split es autocontenido: importa el guion como módulo y
define sus propios fixtures.
"""

import importlib.util
import json
import tempfile

import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "agent-metrics-tracker.py"
SCHEMA = REPO / "specs" / "agent-metrics.schema.json"

spec = importlib.util.spec_from_file_location("agent_tracker", SCRIPT)
am = importlib.util.module_from_spec(spec)
spec.loader.exec_module(am)

class ReposScanTest(unittest.TestCase):
    def test_raiz_inexistente_se_reporta(self):
        paths, missing = am.find_git_repos(["/no/existe", str(REPO)])
        self.assertEqual(missing, ["/no/existe"])
        self.assertIsInstance(paths, list)


class ReposTest(unittest.TestCase):
    def test_repo_metrics_agrega_dias_y_commits_por_mes(self):
        def run(args, cwd):
            self.assertEqual(args[0], "log")
            return "2026-01-05\n2026-01-05\n2026-02-10\n"

        out = am.repo_metrics([Path("/tmp/x/uno")], run=run, prefixes=["/tmp/x"])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["name"], "uno")
        self.assertEqual(out[0]["first_commit"], "2026-01-05")
        self.assertEqual(out[0]["days_by_month"], {"2026-01": 1, "2026-02": 1})

    def test_repo_sin_commits_se_omite(self):
        out = am.repo_metrics([Path("/tmp/x/vacio")], run=lambda a, c: "",
                              prefixes=["/tmp/x"])
        self.assertEqual(out, [])

    def test_git_roto_se_omite(self):
        self.assertEqual(am.repo_metrics([Path("/tmp/x/y")],
                                        run=lambda a, c: None,
                                        prefixes=["/tmp/x"]), [])


class ConfigTest(unittest.TestCase):
    def test_config_tiene_defaults_y_bloque_del_sitio(self):
        cfg = am.load_config(REPO / "config" / "fpa.json")
        for key in ("gap_cap_minutes", "retry_window_minutes", "repo_roots",
                    "min_commit_days", "min_returning_months"):
            self.assertIn(key, cfg)
        self.assertEqual(cfg["config_source"], "config/fpa.json")

    def test_config_ausente_usa_defaults(self):
        cfg = am.load_config(REPO / "config" / "no-existe.json")
        self.assertEqual(cfg["gap_cap_minutes"], am.DEFAULTS["gap_cap_minutes"])
        self.assertIsNone(cfg["config_source"])


class SchemaTest(unittest.TestCase):
    def test_schema_declara_las_claves_del_dataset(self):
        schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
        for key in ("metadata", "days", "sources", "models", "daily", "tasks",
                    "repos", "months"):
            self.assertIn(key, schema["required"])
        self.assertNotIn("monthly_tasks", schema["required"])
        self.assertIn("sp", schema["properties"]["tasks"]["required"])

    def test_dataset_real_valida_contra_schema(self):
        import sys
        sys.path.insert(0, str(REPO / "scripts"))
        from schema_validate import validate_against_schema
        data = REPO / "data" / "agent_metrics.json"
        if not data.exists():
            self.skipTest("dataset no generado")
        errors = validate_against_schema(
            json.loads(data.read_text(encoding="utf-8")),
            json.loads(SCHEMA.read_text(encoding="utf-8")))
        self.assertEqual(errors, [])


class ValidateCliTest(unittest.TestCase):
    """Escenario del spec: dataset inválido → --validate sale ≠ 0 (EDGE-003)."""

    def test_dataset_invalido_sale_con_error(self):
        import subprocess
        import tempfile
        data = json.loads((REPO / "data" / "agent_metrics.json").read_text(
            encoding="utf-8"))
        del data["daily"]
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump(data, fh)
            path = fh.name
        try:
            proc = subprocess.run(
                ["python3", str(SCRIPT), "--validate-only", path],
                capture_output=True, text=True, timeout=120)
        finally:
            Path(path).unlink(missing_ok=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("schema:", proc.stderr)


class SchemaBumpTest(unittest.TestCase):
    """Schema bump coffe-dnx.3: sid/cost/tokens en tasks, sessions[] arriba y
    el alcance del gate en coverage.cost_parity. Opcionales: datasets
    anteriores al cambio no los traen (regen pendiente)."""

    def test_schema_declara_las_claves_nuevas(self):
        schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
        tasks_props = schema["properties"]["tasks"]["properties"]
        for key in ("sid", "cost", "tokens"):
            self.assertIn(key, tasks_props)
        sessions = schema["properties"]["sessions"]
        self.assertEqual(sessions["type"], "array")
        self.assertEqual(sessions["items"]["required"],
                         ["source", "project", "session_id"])
        cov = schema["properties"]["metadata"]["properties"]["coverage"]["items"]
        self.assertIn("cost_parity", cov["properties"])


class SchemaModelsStatsTest(unittest.TestCase):
    """coffe-d7b: el schema declara models_stats (por modelo),
    tasks.att/log/cls (series paralelas) y models_acceptance.key
    (constante 'model'). Opcionales: datasets previos al cambio no los
    traen. El doc real debe validar con estas claves presentes."""

    def _real_doc(self):
        data = REPO / "data" / "agent_metrics.json"
        if not data.exists():
            self.skipTest("dataset no generado")
        return json.loads(data.read_text(encoding="utf-8"))

    def test_schema_declara_las_claves(self):
        schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
        self.assertIn("models_stats", schema["properties"])
        ms = schema["properties"]["models_stats"]["additionalProperties"]
        for key in ("attempts", "logical", "retries", "retry_rate",
                    "class_n", "class_share"):
            self.assertIn(key, ms["required"])
        tasks_props = schema["properties"]["tasks"]["properties"]
        for key in ("att", "log", "cls"):
            self.assertIn(key, tasks_props)
        self.assertEqual(tasks_props["cls"]["items"]["enum"],
                         ["glue", "judgment", "repair-only", "unknown"])
        self.assertEqual(schema["properties"]["models_acceptance"]
                         ["properties"]["key"]["const"], "model")

    def test_doc_real_trae_y_valida_las_claves(self):
        import sys
        sys.path.insert(0, str(REPO / "scripts"))
        from schema_validate import validate_against_schema
        doc = self._real_doc()
        self.assertIn("models_stats", doc)
        row = next(iter(doc["models_stats"].values()))
        for key in ("attempts", "logical", "retries", "retry_rate",
                    "class_n", "class_share"):
            self.assertIn(key, row)
        for key in ("att", "log", "cls"):
            self.assertIn(key, doc["tasks"])
        schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
        self.assertEqual(validate_against_schema(doc, schema), [])


class SchemaEscalationTest(unittest.TestCase):
    """coffe-9j3: el schema declara tasks.route_decision (array paralelo
    nullable) y ops.escalation (salida de escalation_rate() + provenance/
    coverage). Opcionales: datasets previos al cambio no los traen."""

    def test_schema_declara_las_claves(self):
        schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
        tasks_props = schema["properties"]["tasks"]["properties"]
        self.assertIn("route_decision", tasks_props)
        self.assertIn("null", tasks_props["route_decision"]["items"]["type"])
        esc = schema["properties"]["ops"]["properties"]["escalation"]
        self.assertFalse(esc.get("additionalProperties", True))
        for key in ("decided", "escalated", "mixed", "escalation_rate",
                    "router_not_worth_it", "reason", "provenance",
                    "coverage"):
            self.assertIn(key, esc["properties"])
            self.assertIn(key, esc["required"])

    def test_doc_real_sin_escalation_aun_valida(self):
        # El slice escribe ops.escalation en el nightly; el dataset base del
        # tracker (sin ops.escalation) debe seguir validando — claves
        # opcionales del schema.
        import sys
        sys.path.insert(0, str(REPO / "scripts"))
        from schema_validate import validate_against_schema
        data = REPO / "data" / "agent_metrics.json"
        if not data.exists():
            self.skipTest("dataset no generado")
        doc = json.loads(data.read_text(encoding="utf-8"))
        self.assertEqual(
            validate_against_schema(doc,
                                    json.loads(SCHEMA.read_text(
                                        encoding="utf-8"))), [])


class TaskBeadsIntegrationTest(unittest.TestCase):
    """coffe-x4k + coffe-d7b: el dataset del reporte lleva
    `models_acceptance` (acceptance_from_task_beads sobre el join de
    task_beads) y `models_stats.class_share` calculada DESPUÉS del override
    de clase por bead labels (attribute_task_beads →
    _apply_bead_label_classes muta tasks antes de build_report)."""

    def _fixture(self, tmp):
        from datetime import datetime, timezone
        root = Path(tmp)
        repo = root / "charly" / "demo"
        (repo / ".beads").mkdir(parents=True)
        (repo / ".beads" / "issues.jsonl").write_text(json.dumps({
            "id": "gl-1", "labels": ["glue"],
            "started_at": "2026-05-01T08:00:00Z",
            "closed_at": "2026-05-02T08:00:00Z"}) + "\n", encoding="utf-8")
        tasks = [{
            "source": "pi",
            "_start": datetime(2026, 5, 1, 10, 0, tzinfo=timezone.utc),
            "model": "m1", "att": 1, "log": 1,
            "turns": 1, "busy_s": 0.0, "aborted": 0, "errors": 0,
            "tool_errors": 0, "retry": 0, "clipped": False,
            "cost": 0.0, "tokens": {},
            # heurística del prompt diría repair-only ("fix"); el label glue
            # de la bead gl-1 debe ganar (coffe-d7b)
            "prompt": "trabajo en gl-1: fix bug del parser",
            "_ses": {"source": "pi", "project": "demo", "session_id": "s1"},
        }]
        cfg = {"repo_roots": [str(root)], "gap_cap_minutes": 30,
               "retry_window_minutes": 5}
        return tasks, cfg, repo

    def test_acceptance_y_class_share_reflejan_override(self):
        tasks, cfg, repo = self._fixture(tempfile.mkdtemp())
        tb, rows, per_bead, beads, errors = am._build_task_beads(
            tasks, [repo], cfg, tz=None)
        self.assertEqual(errors, [])
        # coffe-d7b: el label glue ganó sobre la heurística del prompt
        self.assertEqual((tasks[0]["class"], tasks[0]["class_reason"]),
                         ("glue", "bead:glue"))
        merged = am.build_report(tasks, cfg, coverage=[], repos=[],
                                 report_meta={"date_range": {"start": None,
                                                             "end": None}},
                                 tz=None,
                                 task_beads=(rows, per_bead, beads))
        # coffe-d7b: class_share del reporte ya incorpora el override
        # (sin override la heurística daría repair-only)
        share = merged["models_stats"]["m1"]["class_share"]
        self.assertEqual(share["glue"], 1.0)
        self.assertEqual(share["repair-only"], 0.0)
        # coffe-x4k: acceptance por modelo en el dataset final; gl-1 cerrada
        # con cohort no ambigua → accepted first-pass, rework 1.0
        m1 = merged["models_acceptance"]["by_model"]["m1"]
        self.assertEqual(m1["tasks_with_bead"], 1)
        self.assertEqual(m1["accepted_first_pass"], 1)
        self.assertEqual(m1["acceptance_rate"], 1.0)
        self.assertEqual(m1["rework_multiplier"], 1.0)

    def test_models_attention_en_doc_final(self):
        """coffe-93vb: el dataset del reporte lleva `models_attention`
        (hermano de models_acceptance) cuando hay task_beads; window_days
        derivado del rango de `days`, constantes de config con defaults."""
        tasks, cfg, repo = self._fixture(tempfile.mkdtemp())
        tb, rows, per_bead, beads, errors = am._build_task_beads(
            tasks, [repo], cfg, tz=None)
        self.assertEqual(errors, [])
        merged = am.build_report(tasks, cfg, coverage=[], repos=[],
                                 report_meta={"date_range": {"start": None,
                                                             "end": None}},
                                 tz=None,
                                 task_beads=(rows, per_bead, beads))
        att = merged["models_attention"]
        # una sola tarea en un solo día → ventana de 1 día
        self.assertEqual(att["cohort"]["window_days"], 1)
        self.assertEqual(att["minutes_per_intervention"], 6)
        self.assertEqual(att["daily_budget_minutes"], 150)
        m1 = att["by_model"]["m1"]
        self.assertEqual(m1["interventions"], 0)  # aborted=0, retry=0
        self.assertEqual(m1["attention_minutes"], 0)
        self.assertEqual(m1["attention_minutes_per_day"], 0.0)
        self.assertEqual(m1["budget_status"], "within")
        self.assertEqual(m1["reason"], "sin_intervenciones")
        # global: 0 intervenciones → 0 min/día, within budget
        self.assertEqual(att["attention_minutes_per_day"], 0.0)
        self.assertEqual(att["budget_status"], "within")
        # accepted_per_human_minute n/a honesto (sin intervenciones)
        self.assertIsNone(att["best_model_per_human_minute"]["key"])
        self.assertEqual(
            att["best_model_per_human_minute"]["excluded_na"]["m1"],
            m1["reason"])

    def test_models_attention_defaults_sin_clave_config(self):
        """coffe-93vb: config sin clave `attention` → defaults seguros
        (6 min/intervención, 150 min/día budget), bloque igual, sin crash."""
        tasks, cfg, repo = self._fixture(tempfile.mkdtemp())
        cfg = dict(cfg)  # sin "attention"
        self.assertNotIn("attention", cfg)
        tb, rows, per_bead, beads, errors = am._build_task_beads(
            tasks, [repo], cfg, tz=None)
        merged = am.build_report(tasks, cfg, coverage=[], repos=[],
                                 report_meta={"date_range": {"start": None,
                                                             "end": None}},
                                 tz=None,
                                 task_beads=(rows, per_bead, beads))
        att = merged["models_attention"]
        self.assertEqual(att["minutes_per_intervention"], 6)
        self.assertEqual(att["daily_budget_minutes"], 150)
        # ventana derivada del doc: rangos multi-día (fixture de 2 días)
        self.assertEqual(att["cohort"]["window_days"], 1)


if __name__ == "__main__":
    unittest.main()


class RunSliceFpaInputTest(unittest.TestCase):
    """Fix-up orquestador: run_slice debe inyectar inputs['fpa']
    (fpa_config.load_fpa_config) además de config (solo agent_behavior); las
    claves top-level nuevas de fpa.json (tier_cliffs, attention) llegan así a
    los slices en producción."""

    def _fpa_fixture(self, tmp):
        fpa = {"tier_cliffs": {"haiku-5.5": {"threshold_prompt_tokens": 100000,
                                             "multiplier": 5}},
               "attention": {"minutes_per_intervention": 12,
                             "daily_budget_minutes": 150}}
        path = Path(tmp) / "fpa.json"
        path.write_text(json.dumps(fpa), encoding="utf-8")
        return path, fpa

    def test_run_slice_inyecta_fpa_con_claves_del_fixture(self):
        import sys
        sys.path.insert(0, str(REPO / "scripts"))
        import agent_metrics_ops as ops
        with tempfile.TemporaryDirectory() as tmp:
            path, fpa = self._fpa_fixture(tmp)
            captured = {}
            doc = {"metadata": {}, "days": [], "sources": [], "models": [],
                   "daily": [], "tasks": [], "repos": [], "months": [],
                   "ops": {}}
            ops_path = Path(tmp) / "doc.json"
            ops_path.write_text(json.dumps(doc), encoding="utf-8")
            real_schema = ops.SCHEMA
            real_out = ops.OUT
            ops.OUT = ops_path
            ops.SCHEMA = Path(tmp) / "schema.json"
            ops.SCHEMA.write_text(json.dumps(
                {"required": ["metadata", "days", "sources", "models",
                              "daily", "tasks", "repos", "months"]}),
                encoding="utf-8")
            real_loader = ops.load_fpa_inputs
            ops.load_fpa_inputs = lambda p=None: json.loads(path.read_text())
            try:
                ops.run_slice("probe", lambda inputs: captured.update(
                    fpa=inputs.get("fpa")) or {})
            finally:
                ops.OUT = real_out
                ops.SCHEMA = real_schema
                ops.load_fpa_inputs = real_loader
            self.assertEqual(captured["fpa"]["tier_cliffs"],
                             fpa["tier_cliffs"])
            self.assertEqual(captured["fpa"]["attention"],
                             fpa["attention"])

    def test_fpa_ausente_da_dict_vacio_sin_crash(self):
        import sys
        sys.path.insert(0, str(REPO / "scripts"))
        import agent_metrics_ops as ops
        self.assertEqual(
            ops.load_fpa_inputs(REPO / "config" / "no-existe.json"), {})


class AttentionDesdeFpaTest(unittest.TestCase):
    """coffe-93vb fix-up: `attention` se lee de config/fpa.json (vía
    fpa_config.load_fpa_config), no del bloque agent_behavior de
    load_config() — el dossier puede ajustar fpa.json sin tocar código."""

    def test_attention_de_fpa_fluye_al_bloque(self):
        import sys
        sys.path.insert(0, str(REPO / "scripts"))
        import fpa_config
        real = fpa_config.load_fpa_config
        fpa_config.load_fpa_config = lambda *a, **k: {
            "attention": {"minutes_per_intervention": 12,
                          "daily_budget_minutes": 150}}
        try:
            tasks, cfg, repo = TaskBeadsIntegrationTest._fixture(
                self, tempfile.mkdtemp())
            tb, rows, per_bead, beads, errors = am._build_task_beads(
                tasks, [repo], cfg, tz=None)
            merged = am.build_report(
                tasks, cfg, coverage=[], repos=[],
                report_meta={"date_range": {"start": None, "end": None}},
                tz=None, task_beads=(rows, per_bead, beads))
        finally:
            fpa_config.load_fpa_config = real
        att = merged["models_attention"]
        self.assertEqual(att["minutes_per_intervention"], 12)
        self.assertEqual(att["daily_budget_minutes"], 150)
