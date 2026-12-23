"""Exercise the actual SDK and WebGL pose renderers without saving pictures."""

import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

import preview
from pet import core, home, motion, rules
from playwright.sync_api import sync_playwright

ASSETS = Path(__file__).resolve().parents[1] / "assets/web"
MODULES = ("model.js", "three.core.js", "three.module.js")
ORIGIN = "https://pet.invalid"
FRACTIONS = (0.0, 0.25, 0.5, 0.75)
DRAW = """
async ({kind, poses, fractions, bake=false}) => {
  const {load, mount} = await import('./model.js');
  const model = await load(kind);
  const canvas = document.createElement('canvas');
  document.body.append(canvas);
  const small = document.createElement('canvas');
  small.width = small.height = 96;
  const ctx = small.getContext('2d', {willReadFrequently:true});
  const pose = [...poses[0]];
  const original = window.requestAnimationFrame;
  const callbacks = new Map();
  let id = 0, now = 0, lost = false;
  const cancel = window.cancelAnimationFrame;
  window.requestAnimationFrame = callback => {
    callbacks.set(++id, callback);
    return id;
  };
  window.cancelAnimationFrame = key => callbacks.delete(key);
  let release;
  try {
    release = mount(canvas,kind,0,true,()=>{lost=true;},pose,'成年',model);
    const gl = canvas.getContext('webgl2');
    const result = [];
    for(const row of poses) {
      pose.splice(0,pose.length,...row);
      const period = row[1], start = Math.ceil(now/period)+1;
      const samples = [];
      for(const fraction of fractions) {
        now = period*(start+fraction);
        const frame = [...callbacks.values()];
        callbacks.clear();
        for(const callback of frame) callback(now);
        if(!frame.length || lost || gl.isContextLost() ||
            gl.getError() !== gl.NO_ERROR) throw Error('missing frame');
        ctx.clearRect(0,0,96,96);
        ctx.drawImage(canvas,0,0,96,96);
        const data = ctx.getImageData(0,0,96,96).data;
        let visible = 0;
        for(let i=3;i<data.length;i+=4) visible += data[i]>100;
        if(visible < 250) throw Error('empty frame');
        if (bake) {
          samples.push(small.toDataURL().split(',')[1]);
          continue;
        }
        const hash = await crypto.subtle.digest('SHA-256',data);
        samples.push(Array.from(new Uint8Array(hash)).join('.'));
      }
      result.push(samples);
    }
    return result;
  } finally {
    if(release) release();
    window.requestAnimationFrame = original;
    window.cancelAnimationFrame = cancel;
  }
}
"""


def _route(route):
    url = route.request.url
    name = urlsplit(url).path[1:]
    if url == ORIGIN + "/":
        route.fulfill(content_type="text/html", body="<!doctype html><body>")
    elif name in MODULES and url == ORIGIN + "/" + name:
        route.fulfill(content_type="text/javascript", path=ASSETS / name)
    elif name in {f"models/{k}.glb" for k in rules.SPECIES}:
        route.fulfill(content_type="model/gltf-binary", path=ASSETS / name)
    else:
        route.abort()


def _summary(rows):
    if len(rows) != 48 or any(len(r) != 4 for r in rows):
        raise ValueError("动作采样缺失")
    return {
        "poses": len(rows),
        "animated": sum(len(set(row)) > 1 for row in rows),
        "distinct": len({tuple(row) for row in rows}),
    }


def touchscreen(kind: str, poses: list) -> dict:
    """Compare RGB565 actor and prop pixels, excluding labels and controls."""
    family = home.fresh()
    provider = core.selected()
    home.apply(family, "adopt", {"kind": kind}, 0, provider)
    pet = family["pets"][family["current"]]
    pet["policy"] = family["defaults"]
    rows = []
    with preview.simulator() as panel:
        panel.status = family | {"core": provider.name, "dataError": False}
        panel.goto("previewPose")
        for index, pose in enumerate(poses):
            panel.preview_pose = index
            samples = []
            for fraction in FRACTIONS:
                panel.motion_time = pose[1] * fraction / 1000
                panel.draw(0)
                panel.fb.flush()
                data = Path(panel.fb.device).read_bytes()[30 * 568 : 144 * 568]
                if len(set(data)) < 3:
                    raise ValueError("空白动作帧")
                samples.append(hashlib.sha256(data).digest())
            rows.append(samples)
    return _summary(rows)


def main() -> None:
    """Print non-identifying collision counts. Identity still needs review."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", required=True)
    args = parser.parse_args()
    with sync_playwright() as api:
        browser = api.chromium.launch(executable_path=args.browser)
        page = browser.new_page(reduced_motion="no-preference")
        page.route("**/*", _route)
        page.goto(ORIGIN + "/")
        results = {}
        for kind in rules.SPECIES:
            poses = [motion.pose(kind, i) for i in range(48)]
            frames = page.evaluate(
                DRAW, dict(kind=kind, poses=poses, fractions=FRACTIONS)
            )
            results[kind] = dict(
                webgl=_summary(frames), sdk=touchscreen(kind, poses)
            )
        browser.close()
    print(json.dumps(results, sort_keys=True))
    if any(
        row["animated"] != 48 or row["distinct"] != 48
        for pair in results.values()
        for row in pair.values()
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
