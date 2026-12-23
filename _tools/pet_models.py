"""Export the twelve built-in Pet rigs with Blender 4.5 and its glTF exporter."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "pet-go/assets/web"


def geometry(shape: str):
    """Use explicit triangle diagonals to avoid ambiguous symmetric quads."""
    segments = 16 if shape == "tip" else 20
    rings = 1 if shape == "tip" else 11
    vertices = [(0, 0, 1)]
    faces = []
    for ring in range(rings):
        angle = math.pi * (ring + 1) / (rings + 1)
        radius = math.sin(angle)
        z = -1 if shape == "tip" else math.cos(angle)
        for i in range(segments):
            a = math.tau * i / segments
            vertices.append((radius * math.cos(a), radius * math.sin(a), z))
            left = 1 + ring * segments + i
            right = 1 + ring * segments + (i + 1) % segments
            if not ring:
                faces.append((0, left, right))
            else:
                faces.append((left - segments, left, right))
                faces.append((left - segments, right, right - segments))
    bottom = len(vertices)
    vertices.append((0, 0, -1))
    start = bottom - segments
    for i in range(segments):
        faces.append((bottom, start + (i + 1) % segments, start + i))
    return vertices, faces


def describe(browser: str) -> dict:
    """Read authored parts using the exact offline Three.js runtime."""
    from playwright.sync_api import sync_playwright

    def serve(route):
        name = urlsplit(route.request.url).path.lstrip("/")
        if not name:
            route.fulfill(content_type="text/html", body="<!doctype html>")
        elif name in ("three.module.js", "three.core.js", "parts.js"):
            source = (
                ROOT / "_tools/pet_model_source.js"
                if name == "parts.js" else WEB / name
            )
            route.fulfill(content_type="text/javascript", path=source)
        else:
            route.abort()

    with sync_playwright() as pw:
        handle = pw.chromium.launch(executable_path=browser)
        page = handle.new_page()
        page.route("**/*", serve)
        page.goto("https://pet.invalid/")
        rows = page.evaluate("async () => (await import('./parts.js')).parts()")
        handle.close()
    if len(rows) != 12:
        raise ValueError("物种数量错误")
    return rows


def export(source: Path, target: Path) -> None:
    """Build mesh instances with named parent pivots and animation channels."""
    import bpy
    from mathutils import Euler

    if bpy.app.version[:2] != (4, 5):
        raise ValueError("需要 Blender 4.5 LTS")

    def attach(name, parent, xyz, data=None):
        obj = bpy.data.objects.new(name, data)
        bpy.context.collection.objects.link(obj)
        obj.parent = parent
        x, y, z = xyz
        obj.location = x, -z, y
        return obj

    for kind, spec in json.loads(source.read_text()).items():
        bpy.ops.wm.read_factory_settings(use_empty=True)
        actor = attach("body", None, (0, 0, 0))
        actor["species"] = kind
        actor["aquatic"] = spec["aquatic"]
        parents = {"body": actor, "head": attach("head", actor, spec["head"])}
        meshes = {}
        for i, part in enumerate(spec["nodes"]):
            shape, tone = part["shape"], part["color"]
            key = shape, tone
            if key not in meshes:
                mesh = bpy.data.meshes.new(shape + "-" + tone)
                vertices, faces = geometry(shape)
                mesh.from_pydata(vertices, [], faces)
                mesh.update()
                for poly in mesh.polygons:
                    poly.use_smooth = shape == "round" or 0 in poly.vertices
                paint = bpy.data.materials.new(tone)
                paint.roughness = 0.76
                rgb = bytes.fromhex("57b8ad" if tone == "scarf" else tone)
                paint.diffuse_color = [((v / 255 + 0.055) / 1.055)**2.4 for v in rgb] + [1]
                mesh.materials.append(paint)
                meshes[key] = mesh
            obj = attach(
                f"{part['channel']}-{i}", parents[part["parent"]],
                part["at"], meshes[key],
            )
            x, y, z = part["scale"]
            obj.scale = x, z, y
            obj.rotation_euler = Euler((0, -part["roll"], 0))
            obj["tint"] = tone
            obj["channel"] = part["channel"]
        result = bpy.ops.export_scene.gltf(
            filepath=str(target / (kind + ".glb")), export_format="GLB",
            export_texcoords=False, export_extras=True, export_yup=True,
            export_animations=False, export_apply=False,
        )
        if result != {"FINISHED"}:
            raise RuntimeError("模型导出失败")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(mode=0o700, exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "parts.json"
        parts = describe(args.browser)
        source.write_text(json.dumps(parts))
        subprocess.run(
            ["blender", "-b", "-t", "1", "--factory-startup", "--disable-autoexec",
             "--python-exit-code", "1", "--python", str(Path(__file__).resolve()),
             "--", str(source), str(args.output.resolve())],
            check=True,
        )
        for kind in parts:
            path = args.output / (kind + ".glb")
            if not 0 < path.stat().st_size <= 1 << 20:
                raise ValueError("模型过大或缺失")


if __name__ == "__main__":
    if "--" in sys.argv:
        export(Path(sys.argv[-2]), Path(sys.argv[-1]))
    else:
        main()
