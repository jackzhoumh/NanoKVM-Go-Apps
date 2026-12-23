"""Browser and two-way delivery measurements, using only the loopback lab."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import secrets
import time
from pathlib import Path

from browser import lab
from dice import info, web
from playwright.async_api import async_playwright
from preview import sample_record

SIZES = {"desktop": (1280, 890), "mobile": (375, 812)}

# For the 3D phase, use the same target mapping, constructor and result checks
# as the product. The public dice array exposes first entry to frame precision.
_GRAPHICS = """async ([mode, record]) => {
  const tray=await import('/tray.js');
  tray.release();
  const flat=document.querySelector('#flat'),solid=document.querySelector('#solid');
  const notice=document.querySelector('#notice');
  const next=()=>new Promise(r=>requestAnimationFrame(r));
  const marks=[];
  let running=true, roller, spawn=null;
  await next();
  const start=performance.now();
  const stamp=()=>{
    if (!running) return;
    marks.push(performance.now());
    if(roller && roller.dice.length && spawn===null) spawn=performance.now();
    requestAnimationFrame(stamp);
  };
  requestAnimationFrame(stamp);
  let status='matched',submitted=start,ready=start;
  let deadline;
  try {
    const config=tray.targets(record);
    if (mode==='2d') {
      await tray.show(record,'web2d',true,notice);
      const faces=Array.from(flat.querySelectorAll('svg > g > g'));
      if(!faces.length) throw Error('missing SVG');
      await next();
      await next();
      while(faces.some(node=>d3.active(node)) ||
          faces.some(node=>!node.getAttribute('transform'))) {
        if (performance.now()-start>2500) throw Error('D3 timeout');
        await next();
      }
    } else if (!config) {
      status=await tray.show(record,'web3d',true,notice);
      if(!flat.querySelector('svg')) throw Error('missing fallback');
    } else {
      flat.hidden=true;solid.hidden=false;
      const {DiceRoller}=await import('/open-dice-dnd.es.js');
      ready=performance.now();
      roller=new DiceRoller({container:solid,sounds:[],powerPreference:'low-power'});
      roller.setPixelRatio(Math.min(devicePixelRatio,1.5));
      submitted=performance.now();
      const value=await Promise.race([roller.roll(config),
        new Promise(r=>{deadline=setTimeout(()=>r(null),Math.max(0,8500-(performance.now()-start)))})]);
      if(value===null) status='timeout';
      else if(!tray.agrees(config,roller.getCurrentResults())) status='variance';
    }
  } finally { running=false;clearTimeout(deadline); }
  const ended=performance.now();
  if(roller)roller.destroy();
  tray.release();
  const round=x=>Math.round(x*100)/100;
  const gaps=marks.slice(1).map((t,i)=>round(t-marks[i]));
  return {status,elapsedMs:round(ended-start),moduleMs:round(ready-start),
          constructorMs:round(submitted-ready),
          firstBodyMs:spawn===null ? null : round(spawn-submitted),
          rafGapsMs:gaps};
}"""


async def authorize(context, base: str, key: str) -> None:
    """Installs the test-only OEM session on the loopback host."""
    await context.add_cookies(
        [
            {
                "name": web.SESSION_FIELD,
                "value": key,
                "url": base,
                "secure": True,
                "httpOnly": True,
            }
        ]
    )


async def _await_turn(page, old, total):
    await page.evaluate(
        """([old,total])=>new Promise((resolve,reject)=>{
       const end=performance.now()+5000;
       function check() {
          if (window.turnCount>old &&
             document.getElementById('total').textContent===String(total) &&
             !document.getElementById('roll').disabled) resolve();
          else if (performance.now()>=end) reject(Error('sync timeout'));
          else requestAnimationFrame(check);
       }
       check();
    })""",
        [old, total],
    )


async def _viewport(browser, width, height):
    async with lab() as (base, origin, key, ctl, address):
        report = {"viewport": [width, height], "load": [], "graphics": {}}
        for i in range(3):
            context = await browser.new_context(
                ignore_https_errors=True,
                viewport={"width": width, "height": height},
                service_workers="block",
            )
            await authorize(context, base, key)
            page = await context.new_page()
            page.set_default_timeout(15000)
            await page.goto(origin + "/", wait_until="load")
            await page.wait_for_selector("#link.live")
            report["load"].append(
                await page.evaluate("""()=>{
              const entries=performance.getEntriesByType('resource')
                .filter(x=>['link','script'].includes(x.initiatorType));
              return {interactiveMs:Math.round(performance.now()*100)/100,
                assetBytes:entries.reduce((n,x)=>n+x.decodedBodySize,0)};
            }""")
            )
            if i < 2:
                await context.close()
        try:
            for mode, counts in (
                ("2d", [1, 6, 10, 20, 100]),
                ("3d", [1, 6, 10, 20, 21]),
            ):
                for count in counts:
                    case = f"{mode}-{count}"
                    record = sample_record(
                        f"{count}d6", [i % 6 for i in range(count)]
                    )
                    batch = []
                    for _ in range(3):
                        sample = await page.evaluate(_GRAPHICS, [mode, record])
                        batch.append(sample)
                    report["graphics"][case] = batch
                    print(
                        width,
                        case,
                        [(r["elapsedMs"], r["status"]) for r in batch],
                        flush=True,
                    )

            async def send(command):
                response = await asyncio.to_thread(
                    info.dispatch, address, command
                )
                if "error" in response:
                    raise RuntimeError("local request failed")
                return response

            # All sync times end at a specific application-visible signal.
            await page.evaluate("""()=> {
              const total=document.getElementById('total');
              window.turnCount=0;
              new MutationObserver(()=>{window.turnCount++})
                .observe(total,{childList:true});
            }""")
            report["deviceToWebMs"] = []
            report["webToDeviceMs"] = []
            for _ in range(10):
                command = {
                    "op": "roll",
                    "requestId": secrets.token_hex(16),
                    "revision": ctl.board.revision,
                    "generation": ctl.board.generation,
                }
                old = await page.evaluate("window.turnCount")
                start = time.perf_counter()
                item = await send(command)
                await _await_turn(page, old, item["total"])
                report["deviceToWebMs"].append(
                    round((time.perf_counter() - start) * 1000, 2)
                )
                old = await page.evaluate("window.turnCount")
                start = time.perf_counter()
                await page.evaluate("document.getElementById('roll').click()")
                for _ in range(100):
                    latest = (await send({"op": "state"}))["latest"]
                    if latest["roundId"] != item["roundId"]:
                        break
                    await asyncio.sleep(0.01)
                else:
                    raise TimeoutError("missing web roll")
                report["webToDeviceMs"].append(
                    round((time.perf_counter() - start) * 1000, 2)
                )
                await _await_turn(page, old, latest["total"])
            # Two genuine clients submit against the same base revision.
            old = ctl.board.revision
            conflicts = []
            for _ in range(3):
                cmd = {
                    "op": "config",
                    "requestId": secrets.token_hex(16),
                    "revision": old,
                    "config": ctl.board.config,
                }
                start = time.perf_counter()
                panel, remote = await asyncio.gather(
                    asyncio.to_thread(info.dispatch, address, cmd),
                    context.request.put(
                        origin + "/api/v1/config",
                        headers={"Origin": origin, "X-Dice": "1"},
                        data=cmd | {"requestId": secrets.token_hex(16)},
                    ),
                )
                assert (panel.get("error") and remote.status == 200) or (
                    "error" not in panel and remote.status == 409
                )
                conflicts.append(round((time.perf_counter() - start) * 1000, 2))
                old = ctl.board.revision
            report["conflictMs"] = conflicts
            return report
        finally:
            await context.close()


async def profile(executable: str | None) -> dict:
    """Uses separate HTTPS boards and fresh browser contexts per viewport."""
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            executable_path=executable,
            headless=True,
            args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
        )
        async with browser:
            result = {"chromium": browser.version, "renderer": "SwiftShader"}
            for name, size in SIZES.items():
                result[name] = await _viewport(browser, *size)
            return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    args.output.write_text(
        json.dumps(
            asyncio.run(profile(args.browser)), ensure_ascii=False, indent=2
        )
        + "\n",
        encoding="utf-8",
    )
