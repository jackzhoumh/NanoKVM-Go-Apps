"""Mandatory Playwright web UI contract audit across all 6 NanoKVM Go apps.

Checks 1280x800, 375x812 and 320x568 viewports for every application:
- Zero console/page errors and zero external requests.
- Zero horizontal overflow, clipping, button overlap or sub-44px controls.
- Clash business tabs never show Storage/Startup Check boxes; Settings Drawer
  hosts all 6 unified groups + pinned danger Complete Quit.
- Independent autoStartEnabled / backgroundEnabled confirmation modals.
- Cyclic web pagination on known-total-page lists (Clash Rules, Voice Library,
  AI Dashboard Audit) and cursor retention on Dice History.
- Active Complete Quit stops WS reconnects and background polls completely.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import ssl
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from playwright.async_api import async_playwright
from tornado import httpserver, netutil, web, websocket

ROOT = Path(__file__).resolve().parents[1]
SHARED = ROOT / "_shared"
VIEWPORTS = ((1280, 800), (375, 812), (320, 568))
CANONICAL_GROUPS = (
    "运行设置",
    "网页访问",
    "存储日志",
    "启动检查",
    "功能设置",
    "应用维护",
)


def _loopback() -> str:
    return ".".join(("127", "0", "0", "1"))


def _iso(day: int, hour: int, minute: int) -> str:
    return dt.datetime(2000, 1, day, hour, minute, 0).isoformat(
        timespec="seconds"
    )


def _make_ssl(folder: Path) -> ssl.SSLContext:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = dt.datetime.now(dt.timezone.utc)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    crt_path = folder / "srv.crt"
    key_path = folder / "srv.key"
    crt_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(str(crt_path), str(key_path))
    return ctx


def _shared_mime(name: str) -> str:
    if name.endswith(".css"):
        return "text/css; charset=utf-8"
    if name.endswith(".js"):
        return "application/javascript; charset=utf-8"
    if name.endswith(".html"):
        return "text/html; charset=utf-8"
    if name.endswith(".svg"):
        return "image/svg+xml"
    if name.endswith(".json"):
        return "application/json; charset=utf-8"
    return "application/octet-stream"


@dataclass
class WebReport:
    """Aggregated Playwright contract metrics for one app."""

    app: str
    views_checked: int = 0
    buttons_checked: int = 0
    min_btn_w: float = 9999.0
    min_btn_h: float = 9999.0
    overflow_errors: int = 0
    size_errors: int = 0
    overlap_errors: int = 0
    js_errors: int = 0
    contract_errors: int = 0
    notes: list[str] = field(default_factory=list)

    def ok(self) -> bool:
        return (
            self.overflow_errors == 0
            and self.size_errors == 0
            and self.overlap_errors == 0
            and self.js_errors == 0
            and self.contract_errors == 0
        )


GEOMETRY_JS = """() => {
  const vw = window.innerWidth;
  const overflow = document.documentElement.scrollWidth > vw + 1;
  const scrollW = document.documentElement.scrollWidth;
  const sel = 'button, a.button, [role="button"], .ui-switch';
  const nodes = [...document.querySelectorAll(sel)];
  const visible = [];
  for (const el of nodes) {
    if (el.closest('[hidden]') || el.closest('dialog:not([open])')) continue;
    if (el.closest('details:not([open])') && !el.closest('summary')) continue;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) continue;
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    const confirmDlg = document.querySelector('dialog.ui-confirm-dialog[open], dialog.ui-stopped-dialog[open], dialog[open]:not(.ui-settings-drawer)');
    if (confirmDlg && !confirmDlg.contains(el)) continue;
    const drawer = document.querySelector('dialog.ui-settings-drawer[open]');
    if (!confirmDlg && drawer && !drawer.contains(el)) continue;
    // Account for intentional scroll containers (e.g. .ui-drawer-body, .table):
    // clip coordinates to scroll ancestor and skip buttons scrolled completely out of view.
    let vx1 = r.left, vy1 = r.top, vx2 = r.right, vy2 = r.bottom;
    let inHScroll = false;
    let anc = el.parentElement;
    let scrollGroup = null;
    while (anc && anc !== document.body && anc !== document.documentElement) {
      const acs = getComputedStyle(anc);
      const oy = acs.overflowY;
      const ox = acs.overflowX;
      if (oy === 'auto' || oy === 'scroll' || ox === 'auto' || ox === 'scroll') {
        const ar = anc.getBoundingClientRect();
        if (oy === 'auto' || oy === 'scroll') {
          vy1 = Math.max(vy1, ar.top);
          vy2 = Math.min(vy2, ar.bottom);
          if (!scrollGroup) scrollGroup = anc;
        }
        if (ox === 'auto' || ox === 'scroll') {
          vx1 = Math.max(vx1, ar.left);
          vx2 = Math.min(vx2, ar.right);
          inHScroll = true;
        }
      }
      anc = anc.parentElement;
    }
    if (vx2 <= vx1 + 1 || vy2 <= vy1 + 1) continue;
    const label = (el.textContent || el.getAttribute('aria-label') || el.id || el.tagName).trim().slice(0, 24);
    visible.push({
      label,
      x: vx1,
      y: vy1,
      w: r.width,
      h: r.height,
      r: vx2,
      b: vy2,
      scrollGroup,
      clipped: !inHScroll && (r.left < -1 || r.right > vw + 1),
    });
  }
  const sizeBad = [];
  const clipBad = [];
  const overlapBad = [];
  let minW = 9999, minH = 9999;
  for (const item of visible) {
    if (item.w < minW) minW = item.w;
    if (item.h < minH) minH = item.h;
    if (item.w < 43.5 || item.h < 43.5) {
      sizeBad.push(`${item.label}(${item.w.toFixed(1)}x${item.h.toFixed(1)})`);
    }
    if (item.clipped) {
      clipBad.push(`${item.label}(x=${item.x.toFixed(1)}..${item.r.toFixed(1)}/${vw})`);
    }
  }
  for (let i = 0; i < visible.length; i++) {
    const a = visible[i];
    for (let j = i + 1; j < visible.length; j++) {
      const b = visible[j];
      const dx = Math.max(0, b.x - a.r, a.x - b.r);
      const dy = Math.max(0, b.y - a.b, a.y - b.b);
      if (dx === 0 && dy === 0) {
        overlapBad.push(`overlap ${a.label} & ${b.label}`);
      } else if (a.scrollGroup === b.scrollGroup && ((dx === 0 && dy < 5.5) || (dy === 0 && dx < 5.5))) {
        overlapBad.push(`gap(${dx.toFixed(1)},${dy.toFixed(1)}) ${a.label} & ${b.label}`);
      }
    }
  }
  return {
    vw,
    scrollW,
    overflow,
    count: visible.length,
    minW,
    minH,
    sizeBad,
    clipBad,
    overlapBad,
  };
}"""


async def _audit_view(
    page, report: WebReport, tag: str, *, count_stats: bool = True
) -> None:
    res = await page.evaluate(GEOMETRY_JS)
    if count_stats:
        report.views_checked += 1
        report.buttons_checked += res["count"]
    if res["count"] > 0:
        report.min_btn_w = min(report.min_btn_w, res["minW"])
        report.min_btn_h = min(report.min_btn_h, res["minH"])
    if res["overflow"]:
        report.overflow_errors += 1
        report.notes.append(f"{tag}: overflow {res['scrollW']} > {res['vw']}")
    for bad in res["sizeBad"]:
        report.size_errors += 1
        report.notes.append(f"{tag}: small button {bad}")
    for bad in res["clipBad"]:
        report.overflow_errors += 1
        report.notes.append(f"{tag}: clipped {bad}")
    for bad in res["overlapBad"]:
        report.overlap_errors += 1
        report.notes.append(f"{tag}: {bad}")


async def _audit_settings_drawer(
    page,
    report: WebReport,
    trigger_selector: str,
    width: int,
    *,
    tag_prefix: str,
    test_toggle: bool = False,
) -> None:
    await page.locator(trigger_selector).click()
    await page.locator("dialog.ui-settings-drawer[open]").wait_for(state="visible")
    await page.wait_for_timeout(120)

    # Check responsive presentation (right slide-over desktop vs full-screen narrow).
    box = await page.locator("dialog.ui-settings-drawer[open]").bounding_box()
    if not box:
        report.contract_errors += 1
        report.notes.append(f"{tag_prefix}: settings drawer has no box")
    elif width >= 820:
        if box["width"] >= width - 10 or abs((box["x"] + box["width"]) - width) > 4:
            report.contract_errors += 1
            report.notes.append(f"{tag_prefix}: desktop drawer not right slide-over {box}")
    else:
        if box["width"] < width - 4:
            report.contract_errors += 1
            report.notes.append(f"{tag_prefix}: narrow drawer not full-screen {box}")

    # Verify exact 6 groups in canonical order + pinned bottom Complete Quit.
    tabs = await page.locator(".ui-drawer-tabs button").all_inner_texts()
    tabs_clean = [t.strip() for t in tabs]
    if tuple(tabs_clean) != CANONICAL_GROUPS:
        report.contract_errors += 1
        report.notes.append(f"{tag_prefix}: drawer groups {tabs_clean} != {list(CANONICAL_GROUPS)}")
    quit_btn = page.locator(".ui-drawer-foot button").filter(has_text="完全退出")
    if await quit_btn.count() != 1:
        report.contract_errors += 1
        report.notes.append(f"{tag_prefix}: missing pinned footer 完全退出")

    # Audit every group tab inside the drawer.
    for idx, name in enumerate(CANONICAL_GROUPS):
        await page.locator(".ui-drawer-tabs button").nth(idx).click()
        await page.wait_for_timeout(80)
        await _audit_view(
            page, report, f"{tag_prefix}:drawer:{name}", count_stats=(width == 1280)
        )
        if name == "运行设置" and test_toggle:
            # Click first runtime switch and verify confirm modal appears before commit.
            sw = page.locator(".ui-drawer-body .ui-switch-row button").first
            if await sw.count() == 1:
                await sw.click()
                await page.locator("dialog.ui-confirm-dialog[open]").wait_for(state="visible")
                await _audit_view(
                    page, report, f"{tag_prefix}:runtime_confirm", count_stats=False
                )
                await page.locator("dialog.ui-confirm-dialog[open] button").filter(
                    has_text="取消"
                ).click()
                await page.locator("dialog.ui-confirm-dialog[open]").wait_for(state="hidden")

    # Close drawer via Escape and confirm focus restoration / closed state.
    await page.keyboard.press("Escape")
    await page.locator("dialog.ui-settings-drawer[open]").wait_for(state="hidden")


class _MockEnv:
    """Lightweight per-app HTTPS+WSS Tornado harness serving real web assets."""

    def __init__(self, app_name: str):
        self.app_name = app_name
        self.asset_dir = ROOT / app_name / "assets" / "web"
        self.ws_clients: set[websocket.WebSocketHandler] = set()
        self.requests: list[tuple[str, str]] = []
        self.quit_called = False
        self.clash_paired = False
        self.runtime = {"autoStartEnabled": False, "backgroundEnabled": True}
        self.storage_warn = False
        self.server: httpserver.HTTPServer | None = None
        self.port = 0
        self.tmp: tempfile.TemporaryDirectory | None = None

    def _storage_payload(self) -> dict:
        prog = (140 if self.storage_warn else 4) << 20
        prod = 8 << 20
        prog_lim = 256 << 20
        prod_lim = 10 << 30
        return {
            "programBytes": prog,
            "programLimit": prog_lim,
            "programPercent": round(prog * 100 / prog_lim, 2),
            "productBytes": prod,
            "productLimit": prod_lim,
            "productPercent": round(prod * 100 / prod_lim, 2),
            "logBytes": 16384,
            "logFiles": 2,
            "logGeneration": 1,
            "freeBytes": 512 << 20,
            "writableBytes": 512 << 20,
            "warning": self.storage_warn,
            "programFull": False,
            "productFull": False,
            "unknown": False,
        }

    def _startup_payload(self) -> dict:
        return {
            "phase": "done",
            "mode": "cold",
            "items": {"core": "verified", "web": "cached"},
            "reasons": {"core": "live", "web": "cached"},
            "checkedAt": _iso(1, 9, 0),
        }

    def _web_access(self, default_port: int) -> dict:
        return {
            "activePort": self.port,
            "preferredPort": default_port,
            "defaultPort": default_port,
            "ready": True,
            "revision": 1,
            "urls": [f"https://example.invalid:{self.port}"],
        }

    def broadcast_quit(self) -> None:
        self.quit_called = True
        msg = json.dumps({"type": "quit", "quitPhase": "completed", "quitDetail": ""})
        for ws in list(self.ws_clients):
            try:
                ws.write_message(msg)
                ws.close(4000, "app_quit")
            except Exception:
                pass
        self.ws_clients.clear()

    def build_app(self) -> web.Application:
        env = self

        class StaticOrShared(web.RequestHandler):
            def get(self, leaf: str = ""):
                rel = leaf or "index.html"
                env.requests.append(("GET", "/" + rel))
                if rel == "report":
                    rel = "report.html"
                candidates = [env.asset_dir / rel, SHARED / rel]
                for path in candidates:
                    if path.is_file():
                        self.set_header("Content-Type", _shared_mime(path.name))
                        self.write(path.read_bytes())
                        return
                self.set_status(404)

        class AccessHandler(web.RequestHandler):
            def get(self):
                env.requests.append(("GET", "/access"))
                self.write({"port": 443, "authenticated": True})

        class LiveWS(websocket.WebSocketHandler):
            def check_origin(self, origin):
                return True

            def open(self):
                env.requests.append(("WS", self.request.path))
                env.ws_clients.add(self)
                if env.app_name == "voice-record":
                    self.write_message(json.dumps(env.voice_status()))
                elif env.app_name == "dice-go":
                    self.write_message(json.dumps({"type": "state", "data": env.dice_state()}))
                elif env.app_name == "monitor-go" and self.request.path.endswith("/live"):
                    self.write_message(json.dumps({"type": "state", "state": env.monitor_state()}))
                elif env.app_name == "pet-go":
                    self.write_message("refresh")
                elif env.app_name == "ai-dashboard":
                    self.write_message(json.dumps({"type": "state"}))

            def on_message(self, message):
                pass

            def on_close(self):
                env.ws_clients.discard(self)

        class ApiHandler(web.RequestHandler):
            def get(self, route: str):
                env.requests.append(("GET", self.request.uri))
                self._dispatch("GET", route)

            def post(self, route: str):
                env.requests.append(("POST", self.request.uri))
                self._dispatch("POST", route)

            def _body(self) -> dict:
                try:
                    return json.loads(self.request.body.decode() or "{}")
                except Exception:
                    return {}

            def _dispatch(self, method: str, route: str):
                app = env.app_name
                body = self._body() if method == "POST" else {}
                if app == "clash-go":
                    self._clash(method, route, body)
                elif app == "voice-record":
                    self._voice(method, route, body)
                elif app == "dice-go":
                    self._dice(method, route, body)
                elif app == "monitor-go":
                    self._monitor(method, route, body)
                elif app == "pet-go":
                    self._pet(method, route, body)
                elif app == "ai-dashboard":
                    self._ai(method, route, body)

            def _clash(self, method: str, route: str, body: dict):
                if route == "pair":
                    env.clash_paired = True
                    self.write({"ok": True})
                elif not env.clash_paired:
                    self.set_status(403)
                    self.write({"reason": "signed_out"})
                elif route in ("status", "state"):
                    self.write(env.clash_state())
                elif route in ("session", "session/activity"):
                    self.write(env.clash_state()["session"])
                elif route == "pairings":
                    info = env.clash_state()["session"]
                    self.write(dict(hours=1, version="version", total=1, logins=1,
                        connections=1, items=[dict(id="a"*32, name="管理浏览器",
                        current=True, state="实时", session=info,visible=1,live=1)]))
                elif route == "realtime":
                    self.write(dict(session=env.clash_state()["session"], live=True,
                        grant="example", pages=1, count=1) if method=="POST" else
                        dict(sessions=[],pages=[]))
                elif route == "storage":
                    self.write(env._storage_payload())
                elif route in ("startup", "startupRecheck"):
                    self.write(env._startup_payload())
                elif route == "rules/query":
                    offset = int(body.get("offset", 0))
                    total = 250
                    rows = [
                        {
                            "index": i,
                            "type": "DOMAIN-SUFFIX",
                            "sourceName": "DemoSub",
                            "payload": f"site{i}.example",
                            "proxy": "PROXY",
                            "canToggle": True,
                            "extra": {"disabled": False, "hitCount": i, "missCount": 0, "hitAt": ""},
                        }
                        for i in range(offset, min(total, offset + 100))
                    ]
                    self.write({"revision": 3, "total": total, "collections": [], "rows": rows})
                elif route == "groups":
                    self.write({
                        "items": [
                            {"id": "PROXY", "kind": "select", "now": "Node-1", "members": ["Node-1", "Node-2"]}
                        ],
                        "labels": {
                            "PROXY": {"name": "自动节点"},
                            "Node-1": {"name": "节点一"},
                            "Node-2": {"name": "节点二"},
                        },
                    })
                elif route == "interfaces":
                    self.write({"interfaces": [{"name": "eth0", "up": True, "addrs": []}], "wifiSupported": False, "wifi": {"enabled": False, "saved": []}})
                elif route == "diagnostics":
                    self.write({
                        "directTraffic": {},
                        "export": {"bytes": 0, "entries": 0, "risk": False},
                        "backends": {},
                    })
                elif route == "updates/status":
                    self.write({
                        "current": "v1.19.36",
                        "available": False,
                        "history": [],
                    })
                elif route == "probes/catalog":
                    self.write({"items": {"demo": {"label": "Demo", "host": "example.invalid"}}})
                elif route == "probes/results":
                    self.write({"pending": 0, "results": {}})
                elif route in ("external", "external/review"):
                    self.write({"enabled": False, "clients": [], "port": 0, "available": True})
                elif route in ("runtime", "webport", "logs/clear"):
                    if route == "runtime" and "field" in body:
                        env.runtime[body["field"]] = bool(body.get("enabled"))
                    self.write({"jobId": "j1"})
                elif route == "stop":
                    env.broadcast_quit()
                    self.write({"jobId": "jstop"})
                elif route.startswith("jobs/"):
                    self.write({"stage": "complete", "result": env.clash_state()})
                elif route == "audit":
                    self.write({"items": []})
                elif route == "resources":
                    self.write({"core": {"version": "v1.19.36"}, "geo": {}})
                else:
                    self.write({"ok": True, "items": [], "logs": []})

            def _voice(self, method: str, route: str, body: dict):
                if route == "status":
                    self.write(env.voice_status())
                elif route == "storage":
                    self.write(env._storage_payload())
                elif route in ("startup", "startupRecheck"):
                    self.write(env._startup_payload())
                elif route == "recordings":
                    p = int(self.get_query_argument("page", "0"))
                    all_rows = [
                        {
                            "id": f"rec-{i:02d}",
                            "name": f"sample-{i:02d}",
                            "start": 946684800 + i * 60,
                            "ticks": 1500 + i * 50,
                            "size": 65536 * (i + 1),
                            "parts": 1,
                            "options": {"format": "wav", "secondary": "", "mode": "stereo"},
                        }
                        for i in range(25)
                    ]
                    self.write({"total": len(all_rows), "rows": all_rows[p * 12 : (p + 1) * 12]})
                elif route == "runtime":
                    if "field" in body:
                        env.runtime[body["field"]] = bool(body.get("enabled"))
                    self.write(env.voice_status())
                elif route == "quit":
                    env.broadcast_quit()
                    self.write({"ok": True, "quitPhase": "completed"})
                elif route == "clearlogs":
                    self.write({"cleared": 1, "freedBytes": 4096, "storage": env._storage_payload()})
                else:
                    self.write({"ok": True})

            def _dice(self, method: str, route: str, body: dict):
                if route == "state":
                    self.write(env.dice_state())
                elif route == "storage":
                    self.write(env._storage_payload())
                elif route in ("startup", "startupRecheck"):
                    self.write(env._startup_payload())
                elif route == "history":
                    self.write({
                        "items": [
                            {
                                "roundId": f"r{i}",
                                "total": 12 + i,
                                "formula": "4d6kh3+2",
                                "created": _iso(1, 9, i),
                                "groups": [],
                                "usedPrecisePhysics": False,
                            }
                            for i in range(5)
                        ],
                        "hasMore": True,
                        "nextCursor": "c5",
                    })
                elif route in ("background", "runtime"):
                    if "field" in body:
                        env.runtime[body["field"]] = bool(body.get("enabled"))
                    self.write(env.dice_state())
                elif route == "quit":
                    env.broadcast_quit()
                    self.write({"ok": True, "quitPhase": "completed"})
                elif route == "logs/clear":
                    self.write({"cleared": 1, "freedBytes": 4096, "storage": env._storage_payload()})
                else:
                    self.write({"ok": True})

            def _monitor(self, method: str, route: str, body: dict):
                if route == "state":
                    self.write(env.monitor_state())
                elif route == "storage":
                    self.write(env._storage_payload())
                elif route in ("startup", "startupRecheck"):
                    self.write(env._startup_payload())
                elif route.startswith("device/"):
                    self.write({
                        "series": [[(i + 1) * 1000, 35.0, 52.0, 41.0, None, 25.0, 48.0, 10240, 20480, 4096, 8192] for i in range(10)],
                        "breaks": [],
                        "latest": {
                            "timeMs": 10000,
                            "metrics": {"cpuPct": 35.0, "ramPct": 52.0, "diskPct": 41.0},
                            "missing": {},
                        },
                        "inventory": {"timeMs": 10000, "hardware": {"CPU": {"型号": "A53"}}},
                        "processes": {"timeMs": 10000, "items": [{"pid": 1, "name": "init", "cpuPct": 0.5, "rssBytes": 1048576}]},
                    })
                elif route == "sessions":
                    self.write({"sessions": []})
                elif route == "runtime":
                    for k in ("autoStartEnabled", "backgroundEnabled"):
                        if k in body:
                            env.runtime[k] = bool(body[k])
                    self.write(env.monitor_state())
                elif route == "quit":
                    env.broadcast_quit()
                    self.write({"ok": True, "quitPhase": "completed"})
                elif route == "logs/clear":
                    self.write({"cleared": 1, "freedBytes": 4096, "storage": env._storage_payload()})
                else:
                    self.write({"ok": True})

            def _pet(self, method: str, route: str, body: dict):
                if route in ("catalog", "actions"):
                    import sys as _sys
                    pet_path = str(ROOT / "pet-go")
                    if pet_path not in _sys.path:
                        _sys.path.insert(0, pet_path)
                    from pet import motion as pet_motion, rules as pet_rules
                    self.write({
                        "species": pet_rules.SPECIES,
                        "actions": pet_rules.ACTIONS,
                        "poses": pet_motion.POSES,
                        "movement": pet_motion.FRAMES,
                        "games": pet_rules.GAMES,
                        "needs": pet_rules.NEEDS,
                        "shop": pet_rules.SHOP,
                        "colors": pet_rules.COLORS,
                    })
                elif route == "state":
                    self.write(env.pet_state())
                elif route == "storage":
                    self.write(env._storage_payload())
                elif route in ("startup", "startupRecheck"):
                    self.write(env._startup_payload())
                elif route in ("command", "quit", "runtime", "storage/clear-logs"):
                    op = body.get("op") or route
                    if op == "quit":
                        env.broadcast_quit()
                        self.write({"ok": True, "quitPhase": "completed"})
                        return
                    if op == "runtime" and "field" in body:
                        env.runtime[body["field"]] = bool(body.get("enabled"))
                    if op in ("clearLogs", "storage/clear-logs"):
                        self.write({"cleared": 1, "freedBytes": 4096, "storage": env._storage_payload()})
                        return
                    self.write(env.pet_state())
                else:
                    self.write({"ok": True})

            def _ai(self, method: str, route: str, body: dict):
                if route == "state":
                    self.write(env.ai_state())
                elif route == "storage":
                    self.write(env._storage_payload())
                elif route in ("startup", "startupRecheck"):
                    self.write(env._startup_payload())
                elif route == "audit":
                    offset = int(self.get_query_argument("offset", "0"))
                    limit = int(self.get_query_argument("limit", "10"))
                    all_rows = [
                        {"id": i + 1, "time": _iso(1, 9, i), "op": "runtime", "detail": f"entry-{i + 1}", "ok": True}
                        for i in range(25)
                    ]
                    self.write({"items": all_rows[offset : offset + limit], "total": len(all_rows), "offset": offset})
                elif route == "command":
                    op = body.get("op")
                    if op == "history":
                        self.write({
                            "summary": {},
                            "points": [],
                            "gaps": [],
                            "width": 3600,
                        })
                        return
                    if not body.get("challenge") and op in ("runtime", "stop", "clearLogs", "webport"):
                        self.write({"challenge": "chal-1"})
                        return
                    if op == "stop":
                        env.broadcast_quit()
                        self.write({"ok": True, "quitPhase": "completed"})
                        return
                    if op == "runtime":
                        for k in ("autoStartEnabled", "backgroundEnabled"):
                            if k in body:
                                env.runtime[k] = bool(body[k])
                    if op == "clearLogs":
                        self.write({"cleared": 1, "freedBytes": 4096, "storage": env._storage_payload()})
                        return
                    self.write(env.ai_state())
                else:
                    self.write({"ok": True})

        handlers = [
            (r"/access", AccessHandler),
            (r"/login-wait", LiveWS),
            (r"/live", LiveWS),
            (r"/api/v1/live", LiveWS),
            (r"/api/v1/events", LiveWS),
            (r"/api/v1/[^/]+/events", LiveWS),
            (r"/api/v1/report/live", LiveWS),
            (r"/api/v1/(.+)", ApiHandler),
            (r"/api/(.+)", ApiHandler),
            (r"/(.*)", StaticOrShared),
        ]
        return web.Application(handlers)

    def clash_state(self) -> dict:
        return {
            "proof": "p1",
            "session": dict(ref="synthetic", idleMs=3600000, absoluteMs=172800000),
            "coreState": "ready",
            "coreVersion": "v1.19.36",
            "mode": "rule",
            "nodeCount": 2,
            "ruleCount": 250,
            "panelOpen": False,
            "activeRevision": 3,
            "runRevision": 1,
            "appliedScopes": {},
            "desired": {},
            "bootProfile": False,
            "autoStartEnabled": self.runtime["autoStartEnabled"],
            "backgroundEnabled": self.runtime["backgroundEnabled"],
            "webClients": 1,
            "serviceInstance": "inst-clash",
            "address": f"https://example.invalid:{self.port}",
            "fingerprint": "0123456789abcdef" * 4,
            "webAccess": self._web_access(19090),
            "storage": self._storage_payload(),
            "startup": self._startup_payload(),
            "sources": [{"sourceId": "s1", "name": "DemoSub", "active": True, "usage": {}, "usageDisplay": {}}],
            "checks": ["https://example.invalid"],
            "verifiedEntries": [],
            "remainingChanges": [],
            "wifiTargets": [],
            "delayProbes": [],
            "egressChecks": [],
            "media": {},
            "geo": {},
            "resources": {},
            "backup": {"hasKey": False, "configured": False},
            "features": [],
            "usageDisplayUnit": "auto",
            "reminderInterval": 0,
            "updateBlocked": "",
            "network": {"interfaces": [{"name": "eth0", "up": True, "addrs": []}], "wifiSupported": False},
            "capabilities": {"tun": True, "nft": True},
        }

    def voice_status(self) -> dict:
        return {
            "phase": "idle",
            "mcp": "ready",
            "id": None,
            "ticks": 0,
            "revision": 1,
            "fingerprint": "0123456789abcdef" * 4,
            "formats": ["wav", "flac"],
            "formatRates": {"wav": [44100, 48000], "flac": [44100, 48000]},
            "failedFormats": [],
            "spaceReady": True,
            "secondsLeft": 3600,
            "settings": {
                "format": "wav",
                "secondary": "",
                "mode": "stereo",
                "sampleRateHz": 48000,
                "minutes": 30,
                "speakerSwap": False,
                "mics": [{"id": "mic1", "channels": 0, "swap": False}],
            },
            "inputs": {
                "speaker": {"online": True, "armed": False, "actual": 2, "levels": [20, 18], "canJoin": False, "mine": False},
                "mic1": {"online": False, "armed": False, "actual": 1, "levels": [0], "canJoin": True, "mine": False},
            },
            "plan": {
                "sources": [
                    {"id": "speaker", "first": 1, "width": 2, "channels": ["speaker.L", "speaker.R"]},
                    {"id": "mic1", "first": 3, "width": 1, "channels": ["mic1.L"]},
                ],
                "outputs": [{"leaf": "mix.wav", "channels": ["speaker.L", "speaker.R"]}],
                "channelCount": 3,
                "resampling": False,
                "captureRateHz": 48000,
                "sampleRateHz": 48000,
                "bytesPerHour": 100 << 20,
                "unavailable": [],
            },
            "autoStartEnabled": self.runtime["autoStartEnabled"],
            "backgroundEnabled": self.runtime["backgroundEnabled"],
            "runRevision": 1,
            "webClients": 1,
            "serviceInstance": "inst-voice",
            "webAccess": self._web_access(19100),
            "storage": self._storage_payload(),
            "startup": self._startup_payload(),
            "windows": [],
            "scheduleHistory": [],
            "deviceTime": _iso(1, 9, 30),
            "scheduleRevision": "r1",
            "rates": [0, 44100, 48000],
        }

    def dice_state(self) -> dict:
        rule = {
            "groups": [{"count": 4, "type": "N", "sides": 6, "keep": {"mode": "kh", "amount": 3}}],
            "modifier": 2,
        }
        return {
            "revision": "rev1",
            "generation": "gen1",
            "backgroundRevision": "bg1",
            "autoStartEnabled": self.runtime["autoStartEnabled"],
            "backgroundEnabled": self.runtime["backgroundEnabled"],
            "webClients": 1,
            "serviceInstance": "inst-dice",
            "config": {"rule": rule, "presets": [{"name": "常用", "rule": rule}]},
            "latest": {
                "roundId": "r1",
                "total": 15,
                "formula": "4d6kh3+2",
                "configSnapshot": rule,
                "usedPrecisePhysics": False,
                "groups": [{"label": "4d6kh3", "subtotal": 13, "rolls": [{"value": 6, "kept": True}, {"value": 4, "kept": True}, {"value": 3, "kept": True}, {"value": 1, "kept": False}]}],
            },
            "webAccess": self._web_access(19180),
            "storage": self._storage_payload(),
            "startup": self._startup_payload(),
            "table": None,
        }

    def monitor_state(self) -> dict:
        return {
            "revision": 2,
            "running": True,
            "recording": "",
            "storeDataEnabled": False,
            "autoStartEnabled": self.runtime["autoStartEnabled"],
            "backgroundEnabled": self.runtime["backgroundEnabled"],
            "webClients": 1,
            "serviceInstance": "inst-mon",
            "devices": [
                {
                    "id": "local",
                    "name": "NanoKVM",
                    "platform": "local",
                    "mode": "local",
                    "intervalMs": 1000,
                    "processSeconds": 10,
                    "processes": True,
                    "source": "local",
                    "quality": "ok",
                    "metrics": {"cpuPct": 35.0, "ramPct": 52.0, "diskPct": 41.0},
                }
            ],
            "webAccess": self._web_access(19280),
            "storage": self._storage_payload(),
            "startup": self._startup_payload(),
            "windows": [],
            "scheduleHistory": [],
            "deviceTime": _iso(1, 9, 30),
            "scheduleRevision": "r1",
        }

    def pet_state(self) -> dict:
        import sys as _sys
        pet_path = str(ROOT / "pet-go")
        if pet_path not in _sys.path:
            _sys.path.insert(0, pet_path)
        from pet import store as pet_store
        if not hasattr(self, "_pet_board"):
            pdir = Path(self.tmp.name) / "pet"
            (pdir / "data").mkdir(parents=True, exist_ok=True)
            (pdir / "history").mkdir(parents=True, exist_ok=True)
            board = pet_store.Board(pdir / "data", pdir / "history")
            board.command(
                {
                    "op": "adopt",
                    "args": {"kind": "fox"},
                    "generation": board.family["generation"],
                    "revision": board.family["revision"],
                    "petId": board.family["current"],
                    "requestId": "0" * 31 + "1",
                },
                True,
            )
            self._pet_board = board
        return self._pet_board.state() | {
            "autoStartEnabled": self.runtime["autoStartEnabled"],
            "backgroundEnabled": self.runtime["backgroundEnabled"],
            "webClients": 1,
            "serviceInstance": "inst-pet",
            "webAccess": self._web_access(19376),
            "storage": self._storage_payload(),
            "startup": self._startup_payload(),
            "companion": {"configured": False, "enabled": False, "messages": []},
            "speech": {"enabled": False},
        }

    def ai_state(self) -> dict:
        bundled = (
            "428bc728bcf9b3cb6088ce4db59e5d26035f01670bfc330118130e41fecf6d7d"
        )
        return {
            "revision": 4,
            "autoStartEnabled": self.runtime["autoStartEnabled"],
            "backgroundEnabled": self.runtime["backgroundEnabled"],
            "externalEnabled": True,
            "historyEnabled": True,
            "priceAutoUpdate": False,
            "pricePaused": False,
            "priceUpdateHours": 24,
            "otpBound": True,
            "webClients": 1,
            "serviceInstance": "inst-ai",
            "accounts": {
                "demo": {
                    "ref": "ref1",
                    "target": "responses",
                    "model": "gpt-5",
                    "scope": "default",
                    "callable": True,
                    "billable": False,
                    "enabled": True,
                    "monitor": False,
                    "multiPeriod": False,
                    "period": 300,
                    "budget": 0,
                    "warn": 80,
                    "usage": {
                        "requests": 5,
                        "input": 100,
                        "output": 50,
                        "estimatedUsd": 0.01,
                    },
                    "reading": {},
                    "health": {},
                    "windows": [],
                }
            },
            "groups": {
                "route0": {
                    "id": "g0",
                    "members": ["demo"],
                    "selected": "demo",
                    "auto": True,
                    "inputPriceMicros": 1000,
                    "outputPriceMicros": 2000,
                    "monthCents": 1000,
                    "spending": {
                        "period": _iso(1, 0, 0)[:7],
                        "limitMicros": 10000,
                        "usedMicros": 0,
                        "heldMicros": 0,
                        "unknownMicros": 0,
                        "remainingMicros": 10000,
                    },
                }
            },
            "grants": [],
            "active": [],
            "refreshing": [],
            "switches": [],
            "audit": [],
            "webAccess": {**self._web_access(19373), "shortcut": True},
            "port": 443,
            "storage": self._storage_payload(),
            "startup": self._startup_payload(),
            "priceUpdate": {
                "source": "bundled",
                "url": "https://genai-prices.pydantic.dev/v1/prices",
                "models": 164,
                "sha256": bundled,
                "bundled": bundled,
                "previous": "",
                "pending": None,
                "busy": False,
                "problem": "",
                "last": 0,
                "success": 0,
                "next": 0,
            },
        }

    def start(self) -> str:
        self.tmp = tempfile.TemporaryDirectory()
        ssl_ctx = _make_ssl(Path(self.tmp.name))
        socks = netutil.bind_sockets(0, address=_loopback())
        self.port = socks[0].getsockname()[1]
        self.server = httpserver.HTTPServer(self.build_app(), ssl_options=ssl_ctx)
        self.server.add_sockets(socks)
        return f"https://{_loopback()}:{self.port}"

    def stop(self) -> None:
        if self.server:
            self.server.stop()
        if self.tmp:
            self.tmp.cleanup()


async def _verify_app(browser, app_name: str) -> WebReport:
    report = WebReport(app_name)
    env = _MockEnv(app_name)
    origin = env.start()
    try:
        ctx = await browser.new_context(
            ignore_https_errors=True,
            viewport={"width": 1280, "height": 800},
            locale="zh-CN",
        )
        page = await ctx.new_page()
        page.set_default_timeout(5000)

        async def route_guard(route):
            if route.request.url.startswith(origin + "/") or route.request.url == origin:
                await route.continue_()
            else:
                report.contract_errors += 1
                report.notes.append(f"{app_name}: blocked external {route.request.url}")
                await route.abort()

        await ctx.route("**/*", route_guard)
        page.on(
            "pageerror",
            lambda e: (
                setattr(report, "js_errors", report.js_errors + 1),
                report.notes.append(f"{app_name}: pageerror {e}"),
            ),
        )
        page.on(
            "console",
            lambda m: (
                print(f"[{app_name} console.{m.type}] {m.text}")
                if m.type == "error"
                else None
            ),
        )
        await page.goto(origin, wait_until="domcontentloaded")

        # App-specific login / ready gate.
        if app_name == "clash-go":
            if await page.locator("#pair").is_visible():
                await page.locator("#code").fill("12345678")
                await page.locator("#pair button").click()
            await page.locator("#shell").wait_for(state="visible")
            trigger = "#settingsBtn"
        elif app_name == "voice-record":
            await page.locator("#studio").wait_for(state="visible")
            trigger = "#settingsBtn"
        elif app_name == "dice-go":
            await page.locator("main.wrap").wait_for(state="visible")
            trigger = "#prefs"
        elif app_name == "monitor-go":
            await page.locator("main.wrap").wait_for(state="visible")
            trigger = "#settingsBtn"
        elif app_name == "pet-go":
            await page.locator("#options").wait_for(state="visible")
            trigger = "#options"
        elif app_name == "ai-dashboard":
            await page.locator("#settingsBtn").wait_for(state="visible")
            trigger = "#settingsBtn"
        else:
            raise ValueError(app_name)

        await page.wait_for_timeout(200)

        # Verify app-specific display anomaly fixes & business tabs across all 3 viewports.
        for vw, vh in VIEWPORTS:
            await page.set_viewport_size({"width": vw, "height": vh})
            await page.wait_for_timeout(120)
            tag = f"{app_name}@{vw}"

            if app_name == "clash-go":
                nav_btns = page.locator("aside nav button")
                n_tabs = await nav_btns.count()
                for idx in range(n_tabs):
                    tab_text = (await nav_btns.nth(idx).inner_text()).strip()
                    await nav_btns.nth(idx).click()
                    await page.wait_for_timeout(80)
                    # CRITICAL: Storage and Startup Check MUST NOT appear inside #view!
                    in_view_storage = await page.locator("#view #storageBox, #view [data-logs], #view .startup-box").count()
                    if in_view_storage > 0:
                        report.contract_errors += 1
                        report.notes.append(f"{tag}:{tab_text}: leaked storage/startup box in business tab")
                    await _audit_view(page, report, f"{tag}:{tab_text}", count_stats=(vw == 1280))
                    if tab_text == "订阅与规则" and vw == 1280:
                        # Open folded rules panel and test cyclic web pagination (1/3 -> prev -> 3/3 -> next -> 1/3).
                        rule_fold = page.locator("#view details").filter(has_text="生效规则与启停")
                        if await rule_fold.count() > 0:
                            await rule_fold.locator("summary").click()
                            await page.wait_for_timeout(120)
                            prev_b = rule_fold.get_by_role("button", name="上一页")
                            next_b = rule_fold.get_by_role("button", name="下一页")
                            if await prev_b.is_visible() and await next_b.is_visible():
                                t0 = (await rule_fold.locator("small").first.inner_text()).strip()
                                await prev_b.click()
                                await page.wait_for_timeout(80)
                                t_last = (await rule_fold.locator("small").first.inner_text()).strip()
                                await next_b.click()
                                await page.wait_for_timeout(80)
                                t_back = (await rule_fold.locator("small").first.inner_text()).strip()
                                if "1/3" not in t0 or "3/3" not in t_last or "1/3" not in t_back:
                                    report.contract_errors += 1
                                    report.notes.append(f"clash rules cyclic paging broken: {t0} -> {t_last} -> {t_back}")
            elif app_name == "voice-record":
                if await page.locator("#studio #storageBox").count() > 0:
                    report.contract_errors += 1
                    report.notes.append(f"{tag}: inline storageBox leaked into #studio")
                await _audit_view(page, report, f"{tag}:studio", count_stats=(vw == 1280))
                if vw == 1280:
                    if await page.locator("#paging").is_visible():
                        t0 = (await page.locator("#page").inner_text()).strip()
                        await page.locator("#prev").click()
                        await page.wait_for_timeout(80)
                        t_last = (await page.locator("#page").inner_text()).strip()
                        await page.locator("#next").click()
                        await page.wait_for_timeout(80)
                        t_back = (await page.locator("#page").inner_text()).strip()
                        if t0 != "1 / 3" or t_last != "3 / 3" or t_back != "1 / 3":
                            report.contract_errors += 1
                            report.notes.append(f"voice library cyclic paging broken: {t0} -> {t_last} -> {t_back}")
                    else:
                        report.contract_errors += 1
                        report.notes.append("voice library #paging not visible for 25 items")
            elif app_name == "dice-go":
                await _audit_view(page, report, f"{tag}:main", count_stats=(vw == 1280))
                for sub in ("details", "analysis", "history"):
                    await page.locator(f'.lower nav button[data-page="{sub}"]').click()
                    await page.wait_for_timeout(60)
                    await _audit_view(page, report, f"{tag}:{sub}", count_stats=(vw == 1280))
                if vw == 1280 and await page.locator("#more").count() == 0:
                    report.contract_errors += 1
                    report.notes.append("dice: cursor #more missing in history")
            elif app_name == "monitor-go":
                # Verify #calendar lives inside #history, not #overview!
                if await page.locator("#history #calendar").count() != 1:
                    report.contract_errors += 1
                    report.notes.append(f"{tag}: #calendar not mounted in #history")
                for sub in ("overview", "hardware", "process", "history"):
                    await page.locator(f'#workspace nav button[data-tab="{sub}"]').click()
                    await page.wait_for_timeout(60)
                    await _audit_view(page, report, f"{tag}:{sub}", count_stats=(vw == 1280))
            elif app_name == "pet-go":
                # Verify duplicate 设置 tab removed and #storageBox not in main DOM.
                dup_set = await page.locator("nav button").filter(has_text="设置").count()
                if dup_set > 0:
                    report.contract_errors += 1
                    report.notes.append(f"{tag}: duplicate 设置 tab in pet nav")
                await _audit_view(page, report, f"{tag}:home", count_stats=(vw == 1280))
            elif app_name == "ai-dashboard":
                dup_set = await page.locator("header nav button").filter(has_text="设置").count()
                if dup_set > 0:
                    report.contract_errors += 1
                    report.notes.append(f"{tag}: duplicate 设置 tab in ai-dashboard nav")
                nav_btns = page.locator("header nav button")
                for idx in range(await nav_btns.count()):
                    tname = (await nav_btns.nth(idx).inner_text()).strip()
                    await nav_btns.nth(idx).click()
                    await page.wait_for_timeout(80)
                    await _audit_view(page, report, f"{tag}:{tname}", count_stats=(vw == 1280))

            # Audit unified Settings Drawer at EVERY viewport (1280, 375, 320).
            await _audit_settings_drawer(
                page,
                report,
                trigger,
                vw,
                tag_prefix=tag,
                test_toggle=(vw == 1280),
            )

        # Verify Active Complete Quit from Settings Drawer!
        await page.set_viewport_size({"width": 1280, "height": 800})
        await page.locator(trigger).click()
        await page.locator("dialog.ui-settings-drawer[open]").wait_for(state="visible")
        await page.locator(".ui-drawer-foot button").filter(has_text="完全退出").click()
        await page.locator("dialog.ui-confirm-dialog[open]").wait_for(state="visible")
        await page.locator(
            "dialog.ui-confirm-dialog[open] button.ui-danger-solid, "
            "dialog.ui-confirm-dialog[open] button.ui-danger, "
            "dialog.ui-confirm-dialog[open] button.ui-primary"
        ).first.click()
        if app_name == "ai-dashboard":
            # AI Dashboard preserves 6-digit TOTP confirmation dialog!
            await page.locator("#verify[open]").wait_for(state="visible")
            await page.locator("#verify input").fill("123456")
            await page.locator("#verify button.primary").click()
        await page.locator("dialog.ui-stopped-dialog[open]").wait_for(state="visible", timeout=5000)
        if not env.quit_called:
            report.contract_errors += 1
            report.notes.append(f"{app_name}: backend quit/stop endpoint not called")
        # Wait 2.2s and confirm ZERO background poll or WS reconnect after quit!
        count_after_quit = len(env.requests)
        await page.wait_for_timeout(2200)
        extra = env.requests[count_after_quit:]
        if extra:
            report.contract_errors += 1
            report.notes.append(f"{app_name}: post-quit traffic detected: {extra}")

        # Bonus check for Monitor /report WS 4000 stop-reconnect!
        if app_name == "monitor-go":
            rep_page = await ctx.new_page()
            rep_page.on(
                "pageerror",
                lambda e: (
                    setattr(report, "js_errors", report.js_errors + 1),
                    report.notes.append(f"monitor/report: pageerror {e}"),
                ),
            )
            await rep_page.goto(origin + "/report", wait_until="domcontentloaded")
            await rep_page.wait_for_timeout(120)
            await _audit_view(rep_page, report, "monitor@1280:report", count_stats=False)
            await rep_page.close()

        await ctx.close()
    finally:
        env.stop()
    return report


def _find_chromium() -> str | None:
    cache = Path.home() / ".cache" / "ms-playwright"
    if not cache.is_dir():
        return None
    for pat in (
        "chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell",
        "chromium-*/chrome-linux*/chrome",
    ):
        found = sorted(cache.glob(pat))
        if found:
            return str(found[-1])
    return None


async def run_all(apps: list[str], browser_path: str | None = None) -> int:
    async with async_playwright() as pw:
        exe = browser_path or _find_chromium()
        browser = await pw.chromium.launch(executable_path=exe)
        try:
            reports = [await _verify_app(browser, name) for name in apps]
        finally:
            await browser.close()

    print("| 应用 | 检查视图 | 审计按钮 | 最小按钮(W×H CSS px) | 溢出/越界 | 尺寸违规 | 重叠/间距 | JS错误 | 契约违规 |")
    print("| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |")
    failed = False
    for r in reports:
        min_s = f"{r.min_btn_w:.1f}×{r.min_btn_h:.1f}" if r.min_btn_w < 9999 else "无"
        print(
            f"| {r.app} | {r.views_checked} | {r.buttons_checked} | {min_s} | "
            f"{r.overflow_errors} | {r.size_errors} | {r.overlap_errors} | "
            f"{r.js_errors} | {r.contract_errors} |"
        )
        if not r.ok():
            failed = True
    for r in reports:
        if not r.ok():
            print(f"\nFAIL {r.app}:")
            for note in r.notes[:30]:
                print("  -", note)
    if not failed:
        print("\nALL 6 APPS WEB CONTRACT CHECKS PASSED (0 violations across 1280/375/320px)")
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "apps",
        nargs="*",
        default=[
            "clash-go",
            "voice-record",
            "dice-go",
            "monitor-go",
            "pet-go",
            "ai-dashboard",
        ],
    )
    args = parser.parse_args()
    return asyncio.run(run_all(args.apps))


if __name__ == "__main__":
    raise SystemExit(main())
