import ast
import re
import unittest
from pathlib import Path

from jftc_shinketsu_db import __version__
from jftc_shinketsu_db.corrections import load_provision_corrections, load_record_corrections
from jftc_shinketsu_db.list_parser import is_valid_document_key
from jftc_shinketsu_db.provisions_parser import load_instrument_catalog
from jftc_shinketsu_db.public_export import PUBLIC_SCHEMA_VERSION, PUBLIC_SOURCE_LICENSE_NOTE

REPO_ROOT = Path(__file__).resolve().parents[1]
DISALLOWED_IMPORTS = {"playwright", "jftc_shinketsu_db_ops"}

BILINGUAL_DOC_PAIRS = (
    ("README.md", "README.en.md", "README.en.md", "README.md"),
    ("docs/SPEC.md", "docs/SPEC.en.md", "SPEC.en.md", "SPEC.md"),
)


def _imported_roots(py_path: Path) -> set[str]:
    tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.update(alias.name.split("."))
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                found.update(node.module.split("."))
            for alias in node.names:
                found.add(alias.name)
    return found


def _markdown_heading_levels(text: str) -> list[int]:
    levels: list[int] = []
    in_code_block = False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_code_block = not in_code_block
            continue
        if in_code_block:
            continue
        m = re.match(r"^(#{1,6})\s+", line)
        if m:
            levels.append(len(m.group(1)))
    return levels


def _inline_code_tokens(text: str) -> set[str]:
    stripped = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
    tokens = set(re.findall(r"`([^`]+)`", stripped))
    return {t.replace(".en.md", ".md") for t in tokens}


def _fenced_code_blocks(text: str) -> list[str]:
    return [m.group(1).strip() for m in re.finditer(r"```[^\n]*\n(.*?)```", text, flags=re.DOTALL)]


def _relative_markdown_links(text: str) -> list[str]:
    stripped = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
    links: list[str] = []
    for target in re.findall(r"\[[^\]]+\]\(([^)]+)\)", stripped):
        if target.startswith(("http://", "https://", "mailto:", "#")):
            continue
        links.append(target.split("#", 1)[0])
    return links


class TestRepositoryContract(unittest.TestCase):
    def test_fixtures_are_synthetic_only(self):
        fixture_names = sorted(p.name for p in (REPO_ROOT / "tests" / "fixtures").glob("*.html"))
        self.assertEqual(
            fixture_names,
            ["synthetic_dc004_list_page1.html", "synthetic_dc005_detail.html"],
        )

    def test_code_and_tests_have_no_browser_automation_dependency(self):
        py_files = (
            sorted((REPO_ROOT / "src" / "jftc_shinketsu_db").glob("*.py"))
            + sorted((REPO_ROOT / "scripts").glob("*.py"))
            + sorted((REPO_ROOT / "tests").glob("*.py"))
        )
        self.assertGreaterEqual(len(py_files), 20)
        for py_path in py_files:
            imported = _imported_roots(py_path)
            self.assertEqual(
                imported & DISALLOWED_IMPORTS,
                set(),
                f"Disallowed import in {py_path.relative_to(REPO_ROOT)}",
            )

    def test_gitignore_and_pyproject_are_consistent(self):
        gi = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
        for required in ("data/raw/", "data/work/", "*.sqlite3", "/tools/"):
            self.assertIn(required, gi)

        pyproject_text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertNotIn("playwright", pyproject_text.lower())
        m = re.search(r'^version\s*=\s*"([^"]+)"', pyproject_text, re.MULTILINE)
        self.assertIsNotNone(m)
        assert m is not None
        self.assertEqual(m.group(1), "2.0.0")
        self.assertEqual(__version__, "2.0.0")
        self.assertEqual(PUBLIC_SCHEMA_VERSION, 4)

    def test_license_and_docs_are_consistent_for_v2_0_0(self):
        license_text = (REPO_ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("MIT License", license_text)
        self.assertIn("Copyright (c) 2026 piccoripico", license_text)

        self.assertEqual(
            PUBLIC_SOURCE_LICENSE_NOTE,
            "公共データ利用規約（第1.0版）（PDL 1.0）準拠・出典および加工表示付き",
        )
        self.assertNotIn("照会中", PUBLIC_SOURCE_LICENSE_NOTE)

        # Consolidated into README; docs/sources*.md must not exist
        self.assertFalse((REPO_ROOT / "docs" / "sources.md").exists())
        self.assertFalse((REPO_ROOT / "docs" / "sources.en.md").exists())

        for rel in ("README.md", "docs/SPEC.md"):
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            for forbidden in (
                "照会中",
                "ドラフト",
                "適用確認後",
                "v0.5.0",
                "v0.5.1",
                "v1.0.0",
                "想定する",
                "jftc-shinketsu-db-ops",
                "doc_id",
                "alternate_doc_ids",
                "3か月",
                "定期更新",
            ):
                self.assertNotIn(forbidden, text, f"Found {forbidden!r} in {rel}")

        # License table appears only in README.md (no duplicate table in docs/SPEC.md)
        spec_text = (REPO_ROOT / "docs/SPEC.md").read_text(encoding="utf-8")
        self.assertNotIn("| 区分 | 対象 |", spec_text)
        readme_text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("| 区分 | 対象 |", readme_text)

    def test_bilingual_docs_exist_are_equivalent_and_clean(self):
        forbidden_en = (
            "draft",
            "pending confirmation",
            "inquiry",
            "v0.5.0",
            "v0.5.1",
            "v1.0.0",
            "jftc-shinketsu-db-ops",
            "playwright",
            "crawler",
            "doc_id",
            "alternate_doc_ids",
            "quarterly",
            "periodic",
        )
        for ja_rel, en_rel, ja_to_en_link, en_to_ja_link in BILINGUAL_DOC_PAIRS:
            ja_path = REPO_ROOT / ja_rel
            en_path = REPO_ROOT / en_rel
            self.assertTrue(ja_path.is_file(), f"Missing {ja_rel}")
            self.assertTrue(en_path.is_file(), f"Missing {en_rel}")

            ja_text = ja_path.read_text(encoding="utf-8")
            en_text = en_path.read_text(encoding="utf-8")

            self.assertIn(f"日本語 | [English]({ja_to_en_link})", ja_text)
            self.assertIn(f"[日本語]({en_to_ja_link}) | English", en_text)

            self.assertEqual(
                _markdown_heading_levels(ja_text),
                _markdown_heading_levels(en_text),
                f"Heading outline mismatch between {ja_rel} and {en_rel}",
            )
            self.assertEqual(
                _fenced_code_blocks(ja_text),
                _fenced_code_blocks(en_text),
                f"Code block mismatch between {ja_rel} and {en_rel}",
            )
            self.assertEqual(
                _inline_code_tokens(ja_text),
                _inline_code_tokens(en_text),
                f"Inline code identifier mismatch between {ja_rel} and {en_rel}",
            )

            for doc_path, doc_text in ((ja_path, ja_text), (en_path, en_text)):
                for rel_target in _relative_markdown_links(doc_text):
                    resolved = (doc_path.parent / rel_target).resolve()
                    self.assertTrue(
                        resolved.is_file(),
                        f"Broken relative link {rel_target!r} in {doc_path.relative_to(REPO_ROOT)}",
                    )

            en_lower = en_text.lower()
            for term in forbidden_en:
                self.assertNotIn(term, en_lower, f"Found forbidden term {term!r} in {en_rel}")

        # License table appears only in README.en.md (no duplicate table in docs/SPEC.en.md)
        spec_en_text = (REPO_ROOT / "docs/SPEC.en.md").read_text(encoding="utf-8")
        self.assertNotIn("| Category | Scope |", spec_en_text)
        readme_en_text = (REPO_ROOT / "README.en.md").read_text(encoding="utf-8")
        self.assertIn("| Category | Scope |", readme_en_text)
        self.assertIn("MIT License", readme_en_text)
        self.assertIn("CC BY 4.0", readme_en_text)
        self.assertIn("PDL 1.0", readme_en_text)

    def test_repo_corrections_records_json_is_valid(self):
        rules = load_record_corrections(REPO_ROOT / "corrections" / "records.json")
        self.assertEqual(len(rules), 18)
        excludes = [r for r in rules.values() if r.action == "exclude"]
        corrects = [r for r in rules.values() if r.action == "correct"]
        self.assertEqual(len(excludes), 2)
        self.assertEqual(len(corrects), 16)
        for key in rules:
            self.assertTrue(is_valid_document_key(key), f"Invalid document_key in records.json: {key!r}")

    def test_repo_instruments_and_provision_corrections_are_valid(self):
        catalog = load_instrument_catalog(REPO_ROOT / "config" / "instruments.json")
        self.assertEqual(len(catalog), 54)
        prov_rules = load_provision_corrections(
            REPO_ROOT / "corrections" / "provisions.json",
            valid_law_keys=set(catalog.keys()),
        )
        self.assertEqual(len(prov_rules), 127)
        for key in prov_rules:
            self.assertTrue(is_valid_document_key(key), f"Invalid document_key in provisions.json: {key!r}")
        self.assertEqual(
            prov_rules["R040329R04G10000071K"].citations[0]["layer_3_provision"]["path"],
            [{"Article": {"Num": "7"}}, {"Paragraph": {"Num": "2"}}],
        )
        self.assertEqual(
            prov_rules["H140328H14J03000045_"].citations[0]["layer_3_provision"]["path"],
            [{"Article": {"Num": "7_2"}}],
        )
        self.assertEqual(
            prov_rules["S530421S53J10000008_"].citations[1]["layer_1_cited_law"]["law_key"],
            ["JFTC_NOTICE", "S44_8"],
        )


if __name__ == "__main__":
    unittest.main()
