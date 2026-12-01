#!/usr/bin/env python3
"""Tests unitarios del updater del README (coffe-c15.11).

Cubre: tamaños derivados de la tabla de datos generados (formato humano,
match por ruta, idempotencia), el blindaje de las tablas de 2 columnas
(scripts/documentos: la celda 2 es prosa, no Tamaño) y el wiring de main()
(bloques CHECK-DOCS/CTX-DOCS + tamaños) sobre un README fixture en tmpdir,
con viz-fpa/viz-ctx reemplazados por stubs — nada depende del dataset vivo.
"""
import contextlib
import importlib.util
import io
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "update-readme-docs.py"

DOC_BEGIN = "<!-- CHECK-DOCS:BEGIN -->"
DOC_END = "<!-- CHECK-DOCS:END -->"
CTX_BEGIN = "<!-- CTX-DOCS:BEGIN -->"
CTX_END = "<!-- CTX-DOCS:END -->"


class FakeFpa:
    """Stub de viz-fpa.py: mismo contrato que usa main() (FPA-143)."""

    DOC_BEGIN = DOC_BEGIN
    DOC_END = DOC_END

    @staticmethod
    def expected_doc_figures(report):
        return {"Interacciones": "42"}


class FakeCtx:
    """Stub de viz-ctx.py: mismo contrato que usa main() (coffe-v5f)."""

    CTX_DOC_BEGIN = CTX_BEGIN
    CTX_DOC_END = CTX_END

    @staticmethod
    def expected_ctx_figures(report):
        return {"Sesiones con contexto": "7"}


def load_updater(root: Path):
    """Importa el updater y redirige sus rutas al fixture tmpdir."""
    spec = importlib.util.spec_from_file_location("update_readme_docs", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.ROOT = root
    mod.README = root / "README.md"
    mod.REPORT = root / "data" / "usage_report_v3.json"
    mod.load_viz_fpa = lambda: FakeFpa
    mod.load_viz_ctx = lambda: FakeCtx
    return mod


class HumanSizeTest(unittest.TestCase):
    def setUp(self):
        with TemporaryDirectory() as tmp:
            self.mod = load_updater(Path(tmp))

    def test_formato_humano(self):
        cases = {
            88: "88B",
            1024: "1.0K",
            1585: "1.5K",
            33229: "32K",
            37786: "37K",
            11016429: "10.5M",
            2238244: "2.1M",
            1048576 * 10: "10.0M",
        }
        for n, esperado in cases.items():
            self.assertEqual(self.mod._human_size(n), esperado, f"{n} bytes")


class RefreshDataSizesTest(unittest.TestCase):
    def _fixture(self, root: Path):
        data = root / "data"
        data.mkdir()
        (data / "small.json").write_bytes(b"x" * 2048)  # 2.0K
        (data / "big.html").write_bytes(b"y" * (3 * 1024 * 1024 + 5))  # 3.0M
        (root / "README.md").write_text(
            "### Datos generados\n"
            "\n"
            "| Archivo | Tamaño | Contenido |\n"
            "|---------|--------|-----------|\n"
            "| `data/small.json` | 999K | Un archivo. |\n"
            "| `data/big.html` | ~7K | Otro archivo. |\n"
            "| `data/missing.json` | 12K | No existe en disco. |\n"
            "| `scripts/usage-tracker.py` | v4 | Tabla de scripts (2 col). |\n"
            "\n"
            "### Documentos\n"
            "\n"
            "| Archivo | Contenido |\n"
            "|---------|-----------|\n"
            "| `data/resumen.md` | Prosa larga de la celda Contenido. |\n"
        )

    def test_deriva_tamaños_y_respeta_tablas_de_2_columnas(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._fixture(root)
            mod = load_updater(root)
            text, changed = mod._refresh_data_table_sizes(
                (root / "README.md").read_text())
            self.assertTrue(changed)
            filas = {ln.split("`")[1]: ln.split("|")[2].strip()
                     for ln in text.splitlines() if ln.startswith("| `data/") and "Tamaño" not in ln}
            self.assertEqual(filas["data/small.json"], "2.0K")
            self.assertEqual(filas["data/big.html"], "3.0M")
            self.assertEqual(filas["data/missing.json"], "12K")  # ausente: intacto
            # tablas de 2 columnas: la celda 2 es prosa, nunca se toca
            self.assertIn("| `scripts/usage-tracker.py` | v4 | Tabla de scripts (2 col). |", text)
            self.assertIn(
                "| `data/resumen.md` | Prosa larga de la celda Contenido. |", text)

    def test_idempotente(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._fixture(root)
            mod = load_updater(root)
            text1, _ = mod._refresh_data_table_sizes(
                (root / "README.md").read_text())
            text2, changed = mod._refresh_data_table_sizes(text1)
            self.assertFalse(changed)
            self.assertEqual(text1, text2)


class MainWiringTest(unittest.TestCase):
    def _fixture_readme(self) -> str:
        return (
            "# coffee\n"
            "\n"
            "### Datos generados\n"
            "\n"
            "| Archivo | Tamaño | Contenido |\n"
            "|---------|--------|-----------|\n"
            "| `data/small.json` | 999K | Un archivo. |\n"
            "\n"
            f"{DOC_BEGIN}\n- Interacciones: stale\n{DOC_END}\n"
            "\n"
            "Nota.\n"
            "\n"
            f"{CTX_BEGIN}\n- Sesiones con contexto: stale\n{CTX_END}\n"
        )

    def test_main_actualiza_bloques_y_tamaños_segunda_corrida_en_sync(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            (root / "data" / "small.json").write_bytes(b"x" * 2048)
            (root / "data" / "usage_report_v3.json").write_text("{}")
            (root / "README.md").write_text(self._fixture_readme())
            mod = load_updater(root)

            self.assertEqual(mod.main(), 0)
            escrito = (root / "README.md").read_text()
            self.assertIn("- Interacciones: 42\n", escrito)
            self.assertIn("- Sesiones con contexto: 7\n", escrito)
            self.assertIn("| `data/small.json` | 2.0K | Un archivo. |", escrito)
            self.assertNotIn("stale", escrito)

            # segunda corrida: idempotente, "ya estaba en sync", sin reescritura
            antes = (root / "README.md").read_text()
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(mod.main(), 0)
            self.assertIn("ya estaba en sync", buf.getvalue())
            self.assertEqual((root / "README.md").read_text(), antes)

    def test_main_sin_bloque_check_docs_no_toca_nada(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            (root / "data" / "usage_report_v3.json").write_text("{}")
            readme = self._fixture_readme().replace(DOC_BEGIN, "").replace(DOC_END, "")
            (root / "README.md").write_text(readme)
            mod = load_updater(root)
            # main() devuelve 1 (sin SystemExit: ese lo agrega sys.exit en __main__)
            buf = io.StringIO()
            with contextlib.redirect_stderr(buf):
                self.assertEqual(mod.main(), 1)
            self.assertIn("sin bloque CHECK-DOCS", buf.getvalue())
            self.assertEqual((root / "README.md").read_text(), readme)


if __name__ == "__main__":
    unittest.main()
