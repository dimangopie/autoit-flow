"""Tests for the automation-project README validator and skill builder."""

from __future__ import annotations

import os
import sys
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "docs" / "skills" / "autoit-flow" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import build_skill  # noqa: E402
import validate_skill  # noqa: E402


README_TEMPLATE = """---
name: demo-automation
version: 1.2.3
description: "Demo automation for packaging tests"
entry: scripts/main.py
---
# Demo Automation

## Features
Collects demo data from a test application.

## Environment and Dependencies
- Python 3.10+
- autoit-flow

## Script List
- `scripts/main.py` — run the demo task.
- `automation/helper.py` — shared helper.

## Usage Example
```powershell
python scripts/main.py
```

## Input and Output
Input: a window handle. Output: `result.json`.

## Safety and Permissions
Read-only observation; no elevated actions.

## Limitations
Demo project only.
"""


class SkillPackagingTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.project = self.root / "demo-project"
        for relative in ("automation", "scripts", "templates", "docs/apps",
                         "docs/scripts", "tests", "release"):
            (self.project / relative).mkdir(parents=True, exist_ok=True)
        (self.project / "README.md").write_text(README_TEMPLATE, encoding="utf-8")
        (self.project / "scripts" / "main.py").write_text("print('demo')\n", encoding="utf-8")
        (self.project / "automation" / "helper.py").write_text("VALUE = 1\n", encoding="utf-8")
        (self.project / "templates" / "anchor.txt").write_text("anchor\n", encoding="utf-8")
        (self.project / "docs" / "apps" / "ui.md").write_text("ui notes\n", encoding="utf-8")
        (self.project / "docs" / "scripts" / "run.md").write_text("run notes\n", encoding="utf-8")
        (self.project / "tests" / "test_demo.py").write_text("pass\n", encoding="utf-8")
        (self.project / "release" / "keep-out.zip").write_bytes(b"old")

    def tearDown(self):
        self._tmp.cleanup()

    def _write_readme(self, text: str) -> None:
        (self.project / "README.md").write_text(text, encoding="utf-8")

    def test_valid_project_passes(self):
        result = validate_skill.validate_project(self.project)
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(result.name, "demo-automation")
        self.assertEqual(result.version, "1.2.3")
        self.assertEqual(result.entry, "scripts/main.py")
        self.assertEqual(result.warnings, [])
        self.assertIn("## Features", result.body)

    def test_missing_version_fails(self):
        self._write_readme(README_TEMPLATE.replace("version: 1.2.3\n", ""))
        result = validate_skill.validate_project(self.project)
        self.assertFalse(result.ok)
        self.assertTrue(any("version" in error for error in result.errors), result.errors)

    def test_missing_required_section_fails(self):
        self._write_readme(README_TEMPLATE.replace(
            "\n## Limitations\nDemo project only.\n", "\n"))
        result = validate_skill.validate_project(self.project)
        self.assertFalse(result.ok)
        self.assertTrue(any("Limitations" in error for error in result.errors), result.errors)

    def test_required_sections_must_be_in_order(self):
        swapped = README_TEMPLATE.replace(
            "## Features\nCollects demo data from a test application.\n\n"
            "## Environment and Dependencies\n- Python 3.10+\n- autoit-flow\n",
            "## Environment and Dependencies\n- Python 3.10+\n- autoit-flow\n\n"
            "## Features\nCollects demo data from a test application.\n",
        )
        self._write_readme(swapped)
        result = validate_skill.validate_project(self.project)
        self.assertFalse(result.ok)
        self.assertTrue(any("appear in this order" in error for error in result.errors), result.errors)

    def test_missing_directory_fails(self):
        shutil.rmtree(self.project / "tests")
        result = validate_skill.validate_project(self.project)
        self.assertFalse(result.ok)
        self.assertTrue(any("tests/" in error for error in result.errors), result.errors)

    def test_entry_must_exist(self):
        self._write_readme(README_TEMPLATE.replace(
            "entry: scripts/main.py", "entry: scripts/missing.py"))
        result = validate_skill.validate_project(self.project)
        self.assertFalse(result.ok)
        self.assertTrue(any("entry file does not exist" in error for error in result.errors),
                        result.errors)

    def test_entry_must_be_under_scripts(self):
        (self.project / "run.py").write_text("print('run')\n", encoding="utf-8")
        self._write_readme(README_TEMPLATE.replace(
            "entry: scripts/main.py", "entry: run.py"))
        result = validate_skill.validate_project(self.project)
        self.assertFalse(result.ok)
        self.assertTrue(any("entry must be under scripts/" in error for error in result.errors),
                        result.errors)

    def test_build_creates_dsh_skill_zip(self):
        result = validate_skill.validate_project(self.project)
        self.assertTrue(result.ok, result.errors)
        output = build_skill.build_skill(self.project)
        self.assertEqual(output, self.project / "release" / "skill-demo-automation-1.2.3.zip")
        self.assertTrue(output.is_file())

        with zipfile.ZipFile(output) as archive:
            names = set(archive.namelist())
            self.assertIn("SKILL.md", names)
            self.assertIn("README.md", names)
            self.assertIn("automation/helper.py", names)
            self.assertIn("scripts/main.py", names)
            self.assertIn("templates/anchor.txt", names)
            self.assertIn("docs/apps/ui.md", names)
            self.assertIn("docs/scripts/run.md", names)
            for required in ("automation/", "scripts/", "templates/", "docs/",
                             "docs/apps/", "docs/scripts/"):
                self.assertIn(required, names)
            self.assertFalse(any(name.startswith(("tests/", "release/")) for name in names))
            self.assertIn("version: 1.2.3", archive.read("README.md").decode("utf-8"))
            skill_md = archive.read("SKILL.md").decode("utf-8")
            fields, skill_body = validate_skill.parse_front_matter(skill_md)
            self.assertEqual(fields["name"], "demo-automation")
            self.assertEqual(fields["description"], "Demo automation for packaging tests")
            self.assertIn("## Features", skill_body)
            self.assertIn("## Limitations", skill_body)

    def test_build_rejects_invalid_project(self):
        self._write_readme(README_TEMPLATE.replace("version: 1.2.3\n", ""))
        with self.assertRaises(ValueError) as context:
            build_skill.build_skill(self.project)
        self.assertIn("validation failed", str(context.exception))
        self.assertFalse((self.project / "release" / "skill-demo-automation-1.2.3.zip").exists())

    def test_scripts_run_as_cli(self):
        validator = subprocess.run(
            [sys.executable, str(SCRIPTS / "validate_skill.py"), str(self.project)],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        self.assertEqual(validator.returncode, 0, validator.stderr or validator.stdout)
        self.assertIn("OK: demo-automation 1.2.3", validator.stdout)

        builder = subprocess.run(
            [sys.executable, str(SCRIPTS / "build_skill.py"), str(self.project)],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        self.assertEqual(builder.returncode, 0, builder.stderr or builder.stdout)
        output = self.project / "release" / "skill-demo-automation-1.2.3.zip"
        self.assertIn(f"BUILT: {output}", builder.stdout)
        self.assertTrue(output.is_file())


if __name__ == "__main__":
    unittest.main()
