"""Bundled asset locations and AutoIt discovery precedence."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from autoit_flow import assets
from autoit_flow import config as config_module
from autoit_flow.runtime import Runtime


class BundledAssetTests(unittest.TestCase):
    def test_bundled_paths_follow_package_resources(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            package = root / "autoit_flow"
            resources = package / "resources"
            skill_dir = resources / "skills" / "autoit-flow"
            model = resources / "models" / "yolo11n.onnx"
            autoit = resources / "autoit" / "AutoIt3.exe"
            for directory in (skill_dir, model.parent, autoit.parent):
                directory.mkdir(parents=True, exist_ok=True)
            (skill_dir / "SKILL.md").write_text("# skill\n", encoding="utf-8")
            model.write_bytes(b"model")
            autoit.write_bytes(b"exe")

            fake_module = str(package / "assets.py")
            with mock.patch.object(assets, "__file__", fake_module):
                self.assertEqual(assets.bundled_skill_dir(), skill_dir)
                self.assertEqual(assets.bundled_model_path("yolo11n"), model)
                self.assertIsNone(assets.bundled_model_path("missing"))
                self.assertEqual(assets.bundled_autoit_path(), autoit)

            autoit.unlink()
            with mock.patch.object(assets, "__file__", fake_module):
                self.assertIsNone(assets.bundled_autoit_path())


class AutoItDiscoveryTests(unittest.TestCase):
    def test_bundled_autoit_preferred_over_system_install(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            bundled = root / "bundled" / "AutoIt3.exe"
            system = root / "local" / "Programs" / "AutoIt3" / "AutoIt3.exe"
            bundled.parent.mkdir(parents=True)
            system.parent.mkdir(parents=True)
            bundled.write_bytes(b"bundled")
            system.write_bytes(b"system")

            env = {k: v for k, v in os.environ.items()
                   if k not in ("AF_AUTOIT", "AUTOIT_FLOW_AUTOIT")}
            env["LOCALAPPDATA"] = str(root / "local")
            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(config_module, "bundled_autoit_path", return_value=bundled):
                self.assertEqual(config_module.detect_autoit_path(), str(bundled))

    def test_env_override_beats_bundled_autoit(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            bundled = Path(tmp) / "AutoIt3.exe"
            override = Path(tmp) / "override.exe"
            bundled.write_bytes(b"bundled")
            override.write_bytes(b"override")
            env = dict(os.environ)
            env["AF_AUTOIT"] = str(override)
            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(config_module, "bundled_autoit_path", return_value=bundled):
                self.assertEqual(config_module.detect_autoit_path(), str(override))

    def test_runtime_skill_dir_reports_bundled_skill(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            skill = root / "skill"
            skill.mkdir()
            (skill / "SKILL.md").write_text("# skill\n", encoding="utf-8")
            rt = Runtime(data_dir=root / "data")
            try:
                with mock.patch("autoit_flow.runtime.bundled_skill_dir", return_value=skill):
                    self.assertEqual(rt.skill_dir(), str(skill))
            finally:
                rt.close()


if __name__ == "__main__":
    unittest.main()
