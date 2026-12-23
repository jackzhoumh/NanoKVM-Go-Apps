"""Run the unmodified Monitor reporter with no direct device network access."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import socket
from contextlib import suppress
from pathlib import Path

from _tools import pair_device

LOOP = socket.inet_ntoa(bytes((127, 0, 0, 1)))
ROOT = Path(__file__).resolve().parents[1]

# Synthetic mode supplies fixed browser readings. Check each outgoing value
# before the unmodified reporter sends it to the isolated application.
_SYNTHETIC = """
(() => {
  const set = (obj, fields) => {
    for (const [name, value] of Object.entries(fields)) {
      Object.defineProperty(obj, name, {value, configurable: false});
    }
  };
  set(navigator, {hardwareConcurrency: 2, deviceMemory: 4, platform: 'lab',
    userAgent: 'fixture-browser', connection: undefined, getBattery: undefined});
  set(screen, {width: 800, height: 600, orientation: undefined});
  set(window, {innerWidth: 800, innerHeight: 600, devicePixelRatio: 1});
  set(document, {visibilityState: 'visible'});
  const send = WebSocket.prototype.send;
  WebSocket.prototype.send = function (raw) {
    const msg = JSON.parse(raw);
    if (!msg.proof) {
      const expected = {screenWidth:800, screenHeight:600, viewportWidth:800,
        viewportHeight:600, scale:1, browser:'fixture-browser', platform:'lab',
        visibility:'visible', cores:2, ramHintGiB:4};
      if (JSON.stringify(msg.values) !== JSON.stringify(expected))
        throw new Error('unexpected browser values');
    }
    send.call(this,raw);
  };
  window.fixtureReady = true;
})();
"""


class _Channel:
    """Carry TLS records unchanged between the browser and test process."""

    def __init__(self, proc):
        self.proc = proc
        self.writers = {}
        self.replies = asyncio.Queue()
        self.private = False

    async def send(self, **frame):
        self.proc.stdin.write(json.dumps(frame).encode() + b"\n")
        await self.proc.stdin.drain()

    async def accept(self, reader, writer):
        number = len(self.writers)
        if number >= 32:
            writer.close()
            return
        self.writers[number] = writer
        try:
            await self.send(channel=number, open=True)
            while chunk := await reader.read(8192):
                encoded = base64.b64encode(chunk).decode()
                await self.send(channel=number, data=encoded)
            await self.send(channel=number, data="")
        except (ConnectionError, RuntimeError):
            pass
        finally:
            writer.close()

    async def receive(self):
        try:
            while line := await self.proc.stdout.readline():
                frame = json.loads(line)
                if "isolation" in frame:
                    self.private = frame["isolation"]["loopback"] is True
                elif "pin" in frame:
                    await self.replies.put(("pin", frame["pin"]))
                elif "action" in frame:
                    await self.replies.put((frame["action"], frame["value"]))
                elif "channel" in frame:
                    writer = self.writers[frame["channel"]]
                    if not frame["data"]:
                        writer.close()
                    elif not writer.is_closing():
                        writer.write(
                            base64.b64decode(frame["data"], validate=True)
                        )
                        with suppress(ConnectionError):
                            await writer.drain()
                else:
                    break
        finally:
            await self.replies.put(("closed", None))

    async def call(self, action):
        if action != "pin":
            await self.send(action=action)
        name, result = await asyncio.wait_for(self.replies.get(), 35)
        if action != name or not result:
            raise RuntimeError("incomplete " + action)
        return result


async def _page(channel, port, pin, real):
    from playwright.async_api import async_playwright

    if len(base64.b64decode(pin, validate=True)) != 32:
        raise ValueError("certificate")
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            executable_path=os.getenv("MONITOR_CHROMIUM"),
            headless=True,
            args=[
                "--no-proxy-server",
                "--ignore-certificate-errors-spki-list=" + pin,
            ],
        )
        try:
            page = await browser.new_page(
                **({} if real else {"user_agent": "fixture-browser"})
            )
            if not real:
                await page.add_init_script(_SYNTHETIC)
            page.set_default_timeout(9500)
            response = await page.goto(f"https://{LOOP}:{port}/report")
            await page.wait_for_load_state("networkidle")
            if response.status != 200 or (
                not real and not await page.evaluate("window.fixtureReady")
            ):
                raise RuntimeError("page")

            async def connect():
                await page.fill("input", await channel.call("invite"))
                await page.click("form button")
                await (
                    page.locator("output").filter(has_text="已配对").wait_for()
                )
                await channel.call("sample")
                await (
                    page.locator("output")
                    .filter(has_text="上次上报")
                    .wait_for()
                )

            await connect()
            await page.reload()
            await page.locator("output").filter(has_text="已配对").wait_for()
            await channel.call("sample")
            await channel.call("revoke")
            await (
                page.locator("output").filter(has_text="请重新配对").wait_for()
            )
            await connect()
            await channel.call("start")
            await asyncio.sleep(18)
            result = await channel.call("finish")
            await page.click("#stop")
            await page.locator("form").wait_for(state="visible")
            await asyncio.sleep(0.5)
            await channel.call("stopped")
            await channel.call("revoke")
            browser_rows = result["samples"]["browser"]
            if (
                not result["consistent"]
                or not browser_rows["valid"]
                or result["played"] != browser_rows["count"]
            ):
                raise RuntimeError("browser archive")
            return dict(
                result,
                synthetic=not real,
                paired=True,
                refreshed=True,
                revoked=True,
                reconnected=True,
                stopped=True,
                countdownSeconds=16,
            )
        finally:
            await browser.close()


async def _run(args):
    listener = socket.socket()
    listener.bind((LOOP, 0))
    port = listener.getsockname()[1]
    cmd, source, env = [], b"", None
    real = args is not None and args.real_browser
    mode = "browser" if real else "synthetic"
    if args is not None:
        data, pin, _ = pair_device.payload(ROOT / "dist", reporter=True)
        cmd, program = pair_device._command(
            args, "report", pin, extra=[str(port), mode]
        )
        source = program + data
    else:
        import sys

        app = ROOT / "monitor-go"
        env = dict(
            os.environ,
            PYTHONPATH=os.pathsep.join(
                [
                    str(app),
                    str(app / "tests"),
                    str(ROOT),
                    os.getenv("PYTHONPATH", ""),
                ]
            ),
        )
        cmd = [
            sys.executable,
            "-B",
            "-u",
            "-m",
            "field_report",
            str(port),
            mode,
        ]
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env=env,
    )
    channel = _Channel(proc)
    reader = asyncio.create_task(channel.receive())
    try:
        proc.stdin.write(source)
        await proc.stdin.drain()
        spki = await channel.call("pin")
        if args is not None and not channel.private:
            raise RuntimeError("isolation")
        async with await asyncio.start_server(channel.accept, sock=listener):
            result = await _page(channel, port, spki, real)
        await channel.send(action="close")
        if await asyncio.wait_for(proc.wait(), 15):
            raise RuntimeError("cleanup")
        return result
    finally:
        listener.close()
        for w in channel.writers.values():
            w.close()
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        reader.cancel()
        await asyncio.gather(reader, return_exceptions=True)


def collect(args=None) -> dict:
    """Verify a real browser. The default exercises only the development host."""
    if args is None:
        return asyncio.run(asyncio.wait_for(_run(None), 110))
    before = pair_device.snapshot(args)
    if before["workers"] or before["tier"] != "Go+":
        raise RuntimeError("device")
    try:
        result = asyncio.run(asyncio.wait_for(_run(args), 150))
    except Exception as exc:
        # Never propagate a browser exception containing an invitation.
        result = {"aborted": type(exc).__name__}
    finally:
        after = pair_device.snapshot(args)
    changed = [key for key in before if before[key] != after.get(key)]
    return dict(
        result,
        changed=changed,
        complete=not changed and "aborted" not in result,
    )


if __name__ == "__main__":
    print(json.dumps(collect(), sort_keys=True))
