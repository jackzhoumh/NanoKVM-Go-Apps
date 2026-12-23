"""End-to-end runtime whitelist, reproducibility and SDK boundary checks."""

import io
import json
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from modules import release

from _tools import app_archive, build_clash


class ReleaseTest(unittest.TestCase):
    """Audits the actual application, independently of any existing ZIP."""

    def test_deterministic_archive(self):
        name, raw, expanded = build_clash.build()
        self.assertEqual(build_clash.build()[1], raw)
        self.assertEqual(name, "clash-go-1.0.0.zip")
        self.assertFalse(app_archive.check(io.BytesIO(raw), name))
        self.assertLessEqual(expanded, build_clash.LIMIT)
        with zipfile.ZipFile(io.BytesIO(raw)) as package:
            self.assertIsNone(package.testzip())
            self.assertFalse(any("/trust/" in p for p in package.namelist()))
            for leaf in (
                "modules/release.py",
                "modules/packages.py",
                "assets/web/app.js",
                "modules/screen.py",
            ):
                data = package.read(f"clash-go/{leaf}")
                self.assertNotIn(b"Ed25519", data)
                self.assertNotIn("签名".encode(), data)

            self.assertEqual(
                set(package.namelist()),
                {"clash-go/" + leaf for leaf in build_clash.FILES},
            )
            self.assertEqual(
                {p.name for p in (build_clash.APP / "modules").glob("*.py")},
                {
                    Path(p).name
                    for p in build_clash.FILES
                    if p.startswith("modules/")
                },
            )
            self.assertFalse(any("/cores/" in p for p in package.namelist()))

    def test_app_version_and_only_one_frontend(self):
        app = build_clash.APP
        version = json.loads((app / "app.json").read_bytes())["version"]
        self.assertEqual(release.APP_VERSION, version)
        web = app / "assets/web"
        self.assertIn(
            "NanoKVM Go · " + version, (web / "index.html").read_text()
        )
        self.assertFalse((web / "panel").exists())
        self.assertFalse(any("web/panel" in p for p in build_clash.FILES))
        self.assertNotIn("panel-link", (web / "index.html").read_text())
        self.assertEqual(len(build_clash.CHECKS), 9)

    def test_standalone_import(self):
        _, raw, _ = build_clash.build()
        with tempfile.TemporaryDirectory() as directory:
            with zipfile.ZipFile(io.BytesIO(raw)) as package:
                package.extractall(directory)
            app = Path(directory) / "clash-go"
            result = subprocess.run(
                [
                    "/usr/bin/python3",
                    "-B",
                    "-c",
                    (
                        "import main; from modules import screen; "
                        "print(main.main.__app_info__.name)"
                    ),
                ],
                cwd=app,
                env={"PYTHONPATH": str(build_clash.ROOT / "_sdk")},
                timeout=5,
                check=True,
                capture_output=True,
            )
            self.assertEqual(result.stdout.strip(), b"Clash")
            self.assertFalse((app / "__pycache__").exists())
