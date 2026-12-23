"""Verify the pinned SDK contract without opening real device nodes."""

import ast
import hashlib
import json
import pathlib
import re
import struct
import tempfile
import unittest
from unittest import mock

from _sdk import appbase
from _tools import privacy_rules

_ROOT = pathlib.Path(__file__).resolve().parents[2]
_DESIGN = (_ROOT / "docs/_sdk.md").read_text(encoding="utf-8")


def _example(language: str) -> str:
    """Reads one fenced example from the SDK design, without executing it."""
    pattern = rf"^```{language}\n(.*?)^```$"
    match = re.search(pattern, _DESIGN, re.MULTILINE | re.DOTALL)
    if not match:
        raise ValueError(f"Missing {language} example")
    return match.group(1)


class SdkTest(unittest.TestCase):
    """Checks provenance, public API, configuration and display orientation."""

    def test_pinned_files(self):
        for name in ("appbase.py", "appbase.pyi"):
            data = (_ROOT / "_sdk" / name).read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            self.assertIn(f"{digest}  _sdk/{name}", _DESIGN)
            compile(data, name, "exec")

    def test_stub_contract(self):
        data = (_ROOT / "_sdk/appbase.pyi").read_bytes()
        for item in ast.parse(data).body:
            if isinstance(item, (ast.FunctionDef, ast.ClassDef)):
                real = getattr(appbase, item.name)
                if isinstance(item, ast.ClassDef):
                    for member in item.body:
                        if isinstance(member, ast.FunctionDef):
                            self.assertTrue(hasattr(real, member.name))
            if isinstance(item, ast.AnnAssign):
                self.assertTrue(hasattr(appbase, item.target.id))

    def test_documented_entry_without_hardware(self):
        manifest = json.loads(_example("json"))
        compile(_example("python"), "main.py", "exec")

        def entry(ctx: appbase.AppContext) -> None:
            with self.assertRaises(TypeError):
                ctx.env["NEW"] = "immutable"

        with tempfile.TemporaryDirectory() as directory:
            folder = pathlib.Path(directory) / "example-app"
            folder.mkdir()
            manifest_file = folder / "app.json"
            manifest_file.write_text(json.dumps(manifest), encoding="utf-8")
            _, issues = privacy_rules.manifest_issues(
                manifest_file.read_bytes(), folder.name
            )
            self.assertFalse(issues)
            with (
                mock.patch.dict(entry.__globals__, __file__=folder / "main.py"),
                mock.patch.object(appbase, "FrameBuffer") as display,
                mock.patch.object(appbase, "TouchReader") as touch,
            ):
                run = appbase.app()(entry)
                self.assertEqual(run.__app_info__.app_id, manifest["app_id"])
                self.assertEqual(run.__app_info__.creator, manifest["creator"])
                display.assert_not_called()
                touch.assert_not_called()
                run()
                touch.return_value.close.assert_called_once()
                display.return_value.__exit__.assert_called_once()
                manifest["app_id"] = "io.github.jackzhoumh.other"
                manifest_file.write_text(json.dumps(manifest), encoding="utf-8")
                with self.assertRaises(ValueError):
                    appbase.app()(entry)

    def test_rotated_pixel_and_touch_coordinates(self):
        width, height = 284, 240
        color = appbase.rgb565(255, 0, 0)
        with tempfile.NamedTemporaryFile() as device:
            device.truncate(width * height * 2)
            for angle in (0, 90, 180, 270):
                with (
                    self.subTest(angle=angle),
                    appbase.FrameBuffer(device.name, angle) as fb,
                ):
                    shape = (height, width) if angle % 180 else (width, height)
                    self.assertEqual((fb.width, fb.height), shape)
                    fb.clear()
                    fb.put_pixel(20, 30, color)
                    fb.flush()
                    device.seek(0)
                    offset = device.read().index(struct.pack("<H", color))
                    y, x = divmod(offset // 2, width)
                    self.assertEqual(fb.touch_to_visual(x, y), (20, 30))


if __name__ == "__main__":
    unittest.main()
