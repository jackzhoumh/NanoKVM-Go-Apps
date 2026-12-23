"""Offline SDK, systemd, recovery and firmware boundary checks."""

import importlib
import ipaddress
import os
import secrets
import shutil
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import appbase
import main
from modules import (
    geodata,
    glyphs,
    network,
    packages,
    screen,
    store,
    system,
    units,
    wireless,
)


class DeviceTest(unittest.TestCase):
    """No real device nodes or user settings are used here."""

    def test_entry(self):
        with mock.patch.object(appbase, "FrameBuffer") as hardware:
            self.assertEqual(
                importlib.reload(main).main.__app_info__.name, "Clash"
            )
            hardware.assert_not_called()

    def test_delayed_status_after_manual_approval_returns_home(self):
        ctx = mock.Mock(
            width=284, height=240, fb=mock.Mock(phys_w=284, rotate=0)
        )
        with (
            mock.patch.object(screen, "_worker"),
            mock.patch.object(glyphs, "Text"),
        ):
            ui = screen.Screen(ctx)
            self.addCleanup(ui.close)
            ui.tasks.get_nowait()
            ui._receive("status", {})
            ui._request("inspect")
            ui.tasks.get_nowait()
            ui._receive("inspect", {"caps": {}, "links": []})
            ui._enter("confirm")
            ui._request("start")
            ui.tasks.get_nowait()
            ui._receive("start", {})
            self.assertEqual(ui.screen, "home")
            self.assertEqual(ui.tasks.get_nowait()[0], "status")
            ui._receive("status", None)
            ui.tick(0.35)
            self.assertEqual(ui.tasks.get_nowait()[0], "status")
            ui._receive("status", {"storage": {}, "activeRevision": 3})
            self.assertFalse(ui.starting)
            self.assertEqual(ui.screen, "home")

    def test_fresh_panel_waits_then_reuses_approved_scope(self):
        ctx = mock.Mock(
            width=284, height=240, fb=mock.Mock(phys_w=284, rotate=0)
        )
        client, peer = socket.socketpair()
        with (
            client, peer,
            mock.patch.object(glyphs, "Text"),
            mock.patch.object(screen.lifecycle, "PanelGuard") as guard,
            mock.patch.object(
                screen.lifecycle, "service_phase",
                side_effect=["deactivating", "inactive"],
            ),
            mock.patch.object(
                screen.lifecycle, "hold", side_effect=[OSError()] * 6 + [client],
            ),
            mock.patch.object(screen, "_fetch") as fetch,
        ):
            guard.return_value.service = "clash-go"
            guard.return_value.attached = False
            fetch.side_effect = [
                {"starting": True}, {"storage": {}, "activeRevision": 1},
            ]
            ui = screen.Screen(ctx)
            try:
                action, result = ui.results.get(timeout=4)
                self.assertEqual(action, "status")
                ui._receive(action, result)
                self.assertEqual(ui.state["activeRevision"], 1)
                self.assertEqual(
                    [c.args[0] for c in fetch.call_args_list],
                    ["reopen", "status"],
                )
                peer.sendall(screen.lifecycle.QUIT_FRAME)
                ui._receive(*ui.results.get(timeout=2))
                self.assertTrue(ui.done)
                self.assertEqual(fetch.call_count, 2)
            finally:
                ui.close()

    def test_dependency_check_queued_once_during_home_refresh(self):
        from shared import touch_ui

        for action in ("status", "storage"):
            with self.subTest(action=action):
                ui = screen.Screen.__new__(screen.Screen)
                ui.state = {}
                ui.usage = {}
                ui.busy = True
                ui.active_request = action
                ui.inspect_pending = False
                ui.tasks = mock.Mock()
                ui.nav = touch_ui.NavStack("home")
                ui.hitmap = touch_ui.HitMap()
                ui.review_gate = touch_ui.ReviewGate()
                ui.buttons = []
                ui.rows = []
                ui.dirty = True
                ui.info_title = ""
                ui.info_lines = []
                ui.info_actions = []
                ui.confirm_spec = None
                ui.inspect_data = {}
                ui.optional_data = {}
                ui.setup_job = {}
                ui.setup_wait = False
                ui.starting = False
                ui._home()
                ui._request("inspect")
                self.assertTrue(ui.inspect_pending)
                self.assertEqual(ui.screen, "checking")
                ui._receive(action, {})
                ui.tasks.put_nowait.assert_called_once_with(("inspect", {}))
                self.assertFalse(ui.inspect_pending)
                self.assertTrue(ui.busy)
                ui._receive("inspect", {"caps": {"missing": []}, "links": []})
                self.assertEqual(ui.screen, "inspect")

    def test_explicit_timeout_for_privileged_checks(self):
        table = units.definitions()
        for name in (
            units.MANAGER,
            "clash-go-core@.service",
            "clash-go-core@" + "tun.service",
        ):
            self.assertIn("TimeoutStartSec=45\n", table[name])

    def test_controller_access_restored_after_unit_start(self):
        for restart in (False, True):
            calls = mock.Mock()
            with (
                mock.patch.object(system, "_ctl", calls.unit),
                mock.patch.object(system, "_allow_controller", calls.grant),
            ):
                system._start_core("port", restart=restart)
            self.assertEqual(
                calls.mock_calls,
                [
                    mock.call.unit(
                        "restart" if restart else "start",
                        "clash-go-core@" + "port.service",
                    ),
                    mock.call.grant(),
                ],
            )

    def test_controller_grant_requires_distinct_users_and_same_directory(self):
        manager = mock.Mock(st_uid=701, st_gid=701, st_mode=0o40700)
        active = mock.Mock(
            st_uid=702, st_gid=702, st_mode=0o40700, st_dev=7, st_ino=499
        )
        checked = mock.Mock(
            st_uid=702, st_gid=701, st_mode=0o40710, st_dev=7, st_ino=499
        )
        with (
            mock.patch.object(Path, "lstat", return_value=manager),
            mock.patch.object(system, "CORE") as folder,
            mock.patch.object(os, "open", return_value=40),
            mock.patch.object(os, "close") as close,
            mock.patch.object(os, "fstat", return_value=active),
            mock.patch.object(os, "fchown") as chown,
            mock.patch.object(os, "fchmod") as chmod,
        ):
            folder.lstat.return_value = checked
            system._allow_controller()
            chown.assert_called_once_with(40, -1, 701)
            chmod.assert_called_once_with(40, 0o710)
            checked.st_ino += 1
            with self.assertRaises(ValueError):
                system._allow_controller()
            chown.reset_mock()
            for uid in (0, 701):
                active.st_uid = uid
                with self.assertRaises(ValueError):
                    system._allow_controller()
            chown.assert_not_called()
            self.assertEqual(close.call_count, 4)

    def test_graphemes(self):
        self.assertEqual(
            glyphs.clusters("A\u0301🇨🇳👩🏽‍💻#️⃣"),
            ["A\u0301", "🇨🇳", "👩🏽‍💻", "#️⃣"],
        )
        self.assertEqual(
            glyphs._blend(bytes([0, 0, 127, 127]), 0, 4, (0, 0, 0), (0, 0, 0)),
            appbase.rgb565(127, 0, 0),
        )

    def test_hit_and_release(self):
        for rotate in (0, 90, 180, 270):
            with (
                self.subTest(rotate=rotate),
                tempfile.NamedTemporaryFile() as fb,
            ):
                fb.truncate(284 * 240 * 2)
                with mock.patch.object(
                    appbase,
                    "_probe_screeninfo",
                    return_value=(284, 240, 16, 568),
                ):
                    display = appbase.FrameBuffer(fb.name, rotate)
                try:
                    ctx = appbase.AppContext(display, None, {})
                    with mock.patch.object(screen, "_fetch", return_value={}):
                        ui = screen.Screen(ctx)
                        try:
                            ui.thread.name = "touch"
                            ui._receive("status", {})
                            ui.text.faces.clear()
                            ui._draw()
                            display.flush()
                            rect = ui.buttons[0][0]
                            self.assertTrue(rect.contains(rect.cx, rect.cy))
                            for button, _ in ui.buttons:
                                for x, y in (
                                    (button.x, button.y),
                                    (
                                        button.x + button.w - 1,
                                        button.y + button.h - 1,
                                    ),
                                ):
                                    px, py = display._phys(x, y)
                                    self.assertGreaterEqual(px, 14)
                                    self.assertEqual(
                                        display.touch_to_visual(px, py), (x, y)
                                    )
                            with mock.patch.object(ui, "_request") as request:
                                ui.tap(rect.cx, rect.cy)
                                request.assert_called_once_with("inspect")
                            ui.usage = {
                                "programBytes": 129 << 20,
                                "warning": True,
                            }
                            ui._enter("set_storage")
                            ui._draw()
                            self.assertEqual(ui.screen, "set_storage")
                            self.assertTrue(
                                any(t.label == "清空日志" for t in ui.hitmap.targets)
                            )
                            self._exercise_usage(ui, display)
                            self._exercise_web(ui)
                            self._exercise_accounts(ui)
                            digest = secrets.token_hex(32)
                            ui._receive(
                                "updates/check",
                                {
                                    "available": True,
                                    "candidate": "v1.19.36",
                                    "arch": "armhf",
                                    "size": 23308791,
                                    "digest": digest,
                                    "offer": "preview",
                                },
                            )
                            ui._draw()
                            self.assertEqual(
                                "".join(ui.confirm_spec["lines"][3:7]),
                                digest,
                            )
                            self.assertGreater(ui.text.size, 0)
                            self.assertLessEqual(ui.text.size, 512 * 1024)
                        finally:
                            ui.close()
                        self.assertFalse(ui.thread.is_alive())
                        self.assertEqual(ui.text.size, 0)
                finally:
                    display.close()

    def _exercise_web(self, ui):
        host = str(ipaddress.IPv4Address(0xC0000201))
        origin = "https://" + host
        ui.state["address"] = origin + ":19372"
        ui.state["fingerprint"] = "A" * 64
        ui.state["webAccess"] = {
            "activePort": 19372,
            "preferredPort": 19372,
            "defaultPort": 19372,
            "ready": True,
            "revision": 0,
        }
        ui.state["activeRevision"] = 2
        ui._receive("web", "/clash/")
        ui._draw()
        self.assertEqual(ui.screen, "web")
        port_btn = next(t for t in ui.hitmap.targets if "端口" in t.label)
        ui.tap(port_btn.rect.cx, port_btn.rect.cy)
        ui._draw()
        self.assertEqual(ui.screen, "webport")
        with mock.patch.object(ui, "_request") as request:
            for lbl in ("8", "8", "8", "8", "保存"):
                ui._draw()
                btn = next(t for t in ui.hitmap.targets if t.label == lbl)
                ui.tap(btn.rect.cx, btn.rect.cy)
            request.assert_called_once_with(
                "webport", baseRevision=2, port=8888, portRevision=0
            )
        ui._receive("web", "")
        ui._draw()
        addr_btn = next(t for t in ui.hitmap.targets if t.label == "查看地址")
        ui.tap(addr_btn.rect.cx, addr_btn.rect.cy)
        ui._draw()
        self.assertIn("入口不可用", "".join(ui.info_lines))
        origin = f"https://[{ipaddress.IPv6Address(2**128 - 1)}]"
        ui.state["address"] = origin + ":19372"
        ui._receive("web", "/clash/")
        ui._draw()
        addr_btn = next(t for t in ui.hitmap.targets if t.label == "查看地址")
        ui.tap(addr_btn.rect.cx, addr_btn.rect.cy)
        ui._draw()
        self.assertEqual(
            "".join(ui.info_lines), origin + ":19372" + origin + "/clash/"
        )

    def _exercise_accounts(self, ui):
        """Use the real navigation, keyboard and approval hit regions."""

        def tap(label):
            ui._draw()
            self.assertFalse(ui.hitmap.audit(ui.vp))
            item = next(t for t in ui.hitmap.targets if t.label == label)
            ui.tap(item.rect.cx, item.rect.cy)
            ui._draw()
            self.assertFalse(ui.hitmap.audit(ui.vp))

        ui._reset_home()
        ui._receive("web", "/clash/")
        tap("下页")
        sample = dict(
            name="测试终端",
            id="a" * 32,
            state="实时",
            visible=2,
            live=2,
            session=dict(idleMs=10000, absoluteMs=30000, ref="fixture"),
        )
        data = dict(
            items=[sample],
            total=1,
            offset=0,
            version="one",
            logins=1,
            connections=1,
            hours=1,
        )
        with mock.patch.object(ui, "_request") as call:
            tap("配对管理")
            call.assert_called_with("pairings", offset=0)
            ui._receive("pairings", data)
            tap(sample["name"])
            tap("改名")
            tap("清空")
            tap("下页")
            tap("上页")
            tap("返回")
            tap("登出")
            tap("确认执行")
            call.assert_called_with("pairings/end", ref="fixture", confirm=True)
            ui._receive("pairings/end", dict(message="登录已结束"))
            tap("返回")
            tap("登录有效期")
            ui._receive("pairings", data)
            tap("2")
            tap("完成")
            tap("保存")
            call.assert_called_with("pairings/hours", hours=12, before=1)
            ui._receive("pairings/hours", dict(message="已保存"))
            tap("返回")
            tap("接管与撤销")
            request = dict(
                kind="takeover",
                id="case",
                target="原终端",
                source="新终端",
                sourceRef="abcdef",
                targetRef="ghijkl",
                seconds=120,
            )
            ui._receive("pairings/review", dict(items=[request]))
            tap("接管 def")
            self.assertFalse(any(t.label == "批准" for t in ui.hitmap.targets))
            tap("下页")
            tap("批准")
            call.assert_called_with(
                "pairings/decision", id="case", approve=True
            )
            ui._receive("pairings/decision", dict(message="审批已处理"))
            ui._reset_home()

    def _exercise_usage(self, ui, display):
        """Checks actual menu hit boxes, stable IDs and refreshing in place."""
        state = {
            "coreState": "stopped",
            "appliedScopes": {},
            "sources": [
                {
                    "sourceId": str(i),
                    "name": "demo",
                    "usageDisplay": {"used": f"{i} GB", "percent": 25},
                    "usage": {"resetDay": 23},
                    "usageOrigin": "jms",
                    "usageApi": {"error": "失败"},
                }
                for i in range(6)
            ],
        }
        ui._receive("status", state)

        def tap_lbl(label):
            ui._draw()
            target = next(t for t in ui.hitmap.targets if t.label == label)
            px, py = display._phys(target.rect.cx, target.rect.cy)
            self.assertGreaterEqual(px, 14)
            ui.tap(*display.touch_to_visual(px, py))

        with mock.patch.object(ui, "_request") as request:
            ui._enter("subscriptions")
            tap_lbl("6.demo")
            self.assertEqual(ui.subscription_id, "5")
            ui._draw()
            self.assertEqual(ui.screen, "subscription")
            state["sources"].reverse()
            ui._receive("status", state)
            self.assertEqual(ui.subscription_id, "5")
            tap_lbl("返回")
            self.assertEqual(ui.screen, "subscriptions")
            ui._receive("status", {**state, "sources": []})
            ui._draw()
            self.assertEqual(ui.screen, "subscriptions")
            request.assert_not_called()

    def test_firmware_rejects_ambiguous_targets(self):
        for name in ("", "-d", "--debug", "bad\nname", " " * 5):
            self.assertFalse(wireless._safe(name))

    def test_wifi_rollback(self):
        a, b, c = (secrets.token_hex(4) for _ in range(3))
        trial = {"old": b, "target": c, "new": False, "saved": [a, b, c]}
        with (
            mock.patch.object(wireless, "_safe_path"),
            mock.patch.object(
                wireless,
                "status",
                return_value={"current": c, "saved": [a, b, c]},
            ),
            mock.patch.object(wireless, "verify") as verify,
            mock.patch.object(wireless, "_call") as invoke,
        ):
            wireless.rollback(trial)
            invoke.assert_called_once_with("connect", b)
            verify.assert_called_once_with(b)

    def test_confirmation_edges(self):
        for angle in (0, 90, 180, 270):
            with (
                tempfile.NamedTemporaryFile() as f,
                mock.patch.object(screen, "_fetch", return_value={}),
            ):
                f.truncate(284 * 240 * 2)
                with appbase.FrameBuffer(f.name, angle) as fb:
                    ui = screen.Screen(appbase.AppContext(fb, None, {}))
                    try:
                        ui._receive("status", {})
                        ui._enter("uninstall")
                        ui._draw()
                        purge_btn = next(
                            t for t in ui.hitmap.targets if t.label == "删除配置卸载"
                        )
                        ui.tap(purge_btn.rect.cx, purge_btn.rect.cy)
                        ui._draw()
                        cont_btn = next(
                            t for t in ui.hitmap.targets if t.label == "继续"
                        )
                        ui.tap(cont_btn.rect.cx, cont_btn.rect.cy)
                        ui._draw()
                        btn = next(
                            t for t in ui.hitmap.targets if t.label == "永久删除"
                        ).rect
                        with mock.patch.object(ui, "_request") as action:
                            for x in (30, 39, fb.width - 40):
                                ui.tap(x, btn.cy)
                            action.assert_not_called()
                            ui.tap(btn.cx, btn.cy)
                            action.assert_called_once_with(
                                "uninstall", purge=True
                            )
                    finally:
                        ui.close()

    def test_dns_and_probe_audit(self):
        addr = socket.inet_ntoa(bytes([192, 0, 2, 33]))
        dns = socket.inet_aton(addr)[::-1].hex().upper() + ":041D"
        tables = {
            "tcp": "header\n0: " + dns + " - 0A - - - - - 10\n"
            "1: 0100007F:6357 - 0A - - - - - 11\n",
            "tcp6": "header\n",
            "udp": "header\n0: " + dns + " - 07 - - - - - 12\n",
        }
        data = {
            "layout": {
                "dns": {"address": addr, "dnsPort": 1053},
                "listeners": [],
            },
            "mode": "port",
            "probePort": 25431,
        }
        with (
            mock.patch.object(system, "_ctl", return_value="999"),
            mock.patch.object(Path, "resolve", return_value=system.BINARY),
            mock.patch.object(Path, "iterdir", return_value=[10, 11, 12]),
            mock.patch.object(
                os, "readlink", side_effect=lambda x: f"socket:[{x}]"
            ),
            mock.patch.object(Path, "read_text", lambda x: tables[x.name]),
            mock.patch.object(Path, "exists", return_value=True),
            mock.patch.object(system, "_lib", return_value=network),
        ):
            system._audit_listeners(data)
            tables["udp"] = "header\n"
            with self.assertRaises(ValueError):
                system._audit_listeners(data)

    def test_apt_reject(self):
        with mock.patch.object(packages.apt, "run") as apt:
            with self.assertRaises(packages.apt.Blocked):
                packages.review({"problems": {}}, "unknown")
            apt.assert_not_called()

    def test_apt_drift(self):
        with mock.patch.object(packages.apt, "run") as execute:
            with self.assertRaisesRegex(packages.apt.Blocked, "changed"):
                packages.apt.apply(
                    {"digest": "new"}, "old", execute, mock.Mock()
                )
            execute.assert_not_called()

    def test_broken_is_not_missing(self):
        from modules import codec

        with mock.patch.object(codec, "mapping", side_effect=ValueError()):
            report = packages.probe()
        self.assertNotIn("python3-yaml", report["missing"])
        self.assertEqual(report["problems"]["yaml"], "selfTest")


class RulesTest(unittest.TestCase):
    """Network planner, commit order and recovery interruption checks."""

    def test_no_changes(self):
        layout = network.build({}, [])
        self.assertEqual(network.operations(layout, "test"), ([], []))

    def test_separate_ports(self):
        layout = network.build(
            {"local": {"ports": {"http": 7891, "socks": 7892}}}, []
        )
        self.assertEqual(len(layout["listeners"]), 2)
        self.assertFalse(layout["tun"])
        for spec in (
            {"path": "direct"},
            {"ports": {"mixed": 7890, "socks": 7892}},
            {"ports": {"http": 7891, "socks": 7891}},
            {"ports": {"mixed": 19372}},
            {"path": "tun", "uid": 0},
        ):
            with self.assertRaises(ValueError):
                network.build({"local": spec}, [])

    def test_web_ports_protect_preference_and_fallback(self):
        protected = {9443, 9444}
        for port in protected:
            with self.assertRaises(ValueError):
                network.build(
                    {"local": {"ports": {"mixed": port}}}, [], protected
                )
        layout = network.build(
            {"local": {"ports": {"mixed": 19372}}}, [], protected
        )
        self.assertEqual(layout["listeners"][0]["port"], 19372)

    def test_deny_precedes_forwarding(self):
        subnet = ipaddress.IPv4Network((0xC0000200, 24))
        hosts = list(subnet.hosts())
        iface = {
            "device": "ncm3",
            "index": 7,
            "network": str(subnet),
            "address": str(hosts[0]),
            "usb": True,
        }
        upstream = {**iface, "device": "wan0", "index": 9, "usb": False}
        entry = {k: iface[k] for k in ("device", "index", "address")}
        entry.update(
            path="direct",
            gatewayAllow=[str(subnet)],
            gatewayDeny=[str(hosts[1])],
            uplink=upstream["device"],
        )
        plan = network.build({"usb": entry}, [iface, upstream])
        before, after = network.operations(plan, "test")
        self.assertFalse(before)
        self.assertTrue(after)
        for rule in after:
            index = rule.index("-s" if "-s" in rule else "-d")
            self.assertNotIn(hosts[1], ipaddress.IPv4Network(rule[index + 1]))
        with self.assertRaises(ValueError):
            network.build({"usb": entry}, [upstream])

    def test_occupied_port(self):
        with socket.socket() as current:
            current.bind((network.LOCAL, 0))
            current.listen(1)
            layout = network.build(
                {"local": {"ports": {"mixed": current.getsockname()[1]}}}, []
            )
            with self.assertRaises(OSError):
                network.check_ports(layout)
            network.check_ports(layout, layout)

    def test_tun_guard(self):
        layout = network.build({"local": {"path": "tun", "uid": 1234}}, [])
        before, after = network.operations(layout, "test")
        self.assertEqual(before[0], ["fallback"])
        self.assertEqual(after[-1], ["route"])
        self.assertTrue(any(network.V6 == r[0] for r in before))
        with self.assertRaises(ValueError):
            network.configure({}, layout, "unused")

    def test_write_ahead_recovery(self):
        pending = {
            "entries": [],
            "boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        }
        phases = []

        def persist():
            phases.append([r["phase"] for r in pending["entries"]])

        with (
            mock.patch.object(network, "present", side_effect=[False, True]),
            mock.patch.object(
                network, "_change", side_effect=[OSError(), None]
            ) as change,
        ):
            with self.assertRaises(OSError):
                network.apply([["policy"]], pending, persist)
            network.undo(pending, persist)
            network.undo(pending, persist)
            self.assertEqual(phases, [["prepared"], []])
            self.assertEqual(
                change.call_args_list,
                [mock.call(["policy"], True), mock.call(["policy"], False)],
            )

    def test_do_not_claim_existing(self):
        with (
            mock.patch.object(network, "present", return_value=True),
            mock.patch.object(network, "_change") as change,
        ):
            with self.assertRaises(ValueError):
                network.apply([["route"]], {"entries": []}, mock.Mock())
            change.assert_not_called()


class InstallTest(unittest.TestCase):
    """Exercises the real installer against disposable paths and a fake PID 1."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        app = root / "clash-go"
        shutil.copytree(
            Path(main.__file__).parent,
            app,
            ignore=shutil.ignore_patterns("tests", "__pycache__"),
        )
        (root / "home").mkdir(mode=0o755)
        (root / "var/lib").mkdir(parents=True, mode=0o755)
        (root / "etc").mkdir(mode=0o755)
        layout = system.home.Layout("clash-go", root)
        rec = layout.admin
        unit_dir = root / "units"
        (unit_dir / "multi-user.target.wants").mkdir(parents=True)
        paths = {
            "APP": app,
            "LAYOUT": layout,
            "ADMIN": layout.admin,
            "OLD_ADMIN": root / "etc/clash-go",
            "OLD_REC": root / "var/lib/clash-go-recovery",
            "TOOLS": root / "tools",
            "UNITS": unit_dir,
            "RUN": root / "run",
            "CORE": root / "core",
            "RECORD": rec / "install.json",
            "LOCK": root / "run/transaction.lock",
            "PENDING": rec / "pending",
            "MANUAL": root / "run/manual-start",
            "REBIND": rec / "review-required",
            "PRESERVED": layout.admin / "retained.json",
        }
        self.commands = []

        def execute(*argv, **kwargs):
            self.commands.append(argv)
            if "show" in argv and "ControlPID" in argv:
                return (
                    "ActiveState=inactive\nSubState=dead\nMainPID=0\n"
                    "ControlPID=0\nResult=success\nLoadState=loaded\n"
                    "ControlGroup=\nExecMainCode=0\nExecMainStatus=0"
                )
            return ""

        patch = mock.patch.multiple(
            system,
            **paths,
            _trusted=lambda *a: None,
            _exec=execute,
            _lib=lambda n: importlib.import_module("modules." + n),
        )
        patch.start()
        self.addCleanup(patch.stop)

    def _stock_web(self):
        web = system.LAYOUT.root / "kvmapp/server/web"
        for parent in (web.parent.parent, web.parent, web):
            parent.mkdir(mode=0o755)
        system._write(web / "index.html", b"stock", 0o644)
        return web / "clash"

    def test_web_port_policy_upgrade(self):
        folder = self._stock_web()
        system._install()
        record = system._owned()
        helper = system.TOOLS / "shared/port_policy.py"
        record["files"].pop(str(helper))
        helper.unlink()
        system._write(system.RECORD, record)
        system._write(
            system.ADMIN / system.webport.FILE,
            {
                "appId": system.ID,
                "preferredPort": 8443,
                "revision": 2,
            },
        )
        with mock.patch.object(system, "_ctl", return_value="0"):
            system._install()
        self.assertEqual(
            system.webport.preference(system.LAYOUT),
            {
                "preferredPort": 19372,
                "previousPort": 8443,
                "revision": 3,
            },
        )
        self.assertIn(b"19372", (folder / "redirect.js").read_bytes())
        system._uninstall(True)

    def test_web_port_retention_and_purge(self):
        system._install()
        system._write(system.ADMIN / "device.key", os.urandom(32))
        before = system.webport.request(
            system.LAYOUT,
            system.RECORD,
            system._deployment(),
            {"op": "save", "port": 9544, "revision": 0},
            0,
        )
        system._uninstall(False)
        system._install()
        self.assertEqual(system.webport.preference(system.LAYOUT), before)
        system._uninstall(True)
        self.assertFalse(system.LAYOUT.base.exists())

    def test_shortcut_upgrade_and_boot_repair(self):
        system._install()
        entry = system._owned()
        entry.pop("webShortcut")
        old = system.TOOLS / "shared/shortcut.py"
        old.unlink()
        entry["files"].pop(str(old))
        system._write(system.RECORD, entry)
        folder = self._stock_web()
        with mock.patch.object(system, "_ctl", return_value="0"):
            system._install()
        self.assertEqual(screen._fetch("web", {}), "/clash/")
        page = folder / "index.html"
        page.unlink()
        self.assertEqual(screen._fetch("web", {}), "")
        system._check()
        self.assertEqual(screen._fetch("web", {}), "/clash/")
        page.write_bytes(b"conflict")
        system._check()
        self.assertEqual(screen._fetch("web", {}), "")
        with self.assertRaises(system.cleanup.Conflict):
            system._uninstall(False)
        self.assertEqual(page.read_bytes(), b"conflict")
        self.assertTrue(system.RECORD.exists())
        page.unlink()
        system._uninstall(False)
        self.assertFalse(folder.exists())

    def test_install_reinstall_uninstall(self):
        folder = self._stock_web()
        system._install()
        self.assertTrue((folder / "redirect.js").exists())
        system._install()
        self.assertTrue(system._link(system.RECOVER).is_symlink())
        self.assertFalse(system._link(system.SERVICE).is_symlink())
        self.assertFalse(system.PENDING.exists())
        self.assertEqual(
            {argv[-1] for argv in self.commands if "start" in argv},
            {system.WATCH},
        )
        for unit in system.MONITORS:
            self.assertTrue(system._link(unit).is_symlink())
        system._uninstall(False)
        self.assertFalse(folder.exists())
        self.assertFalse(system.ADMIN.exists())
        self.assertFalse(system.TOOLS.exists())
        self.assertTrue(system.APP.exists())

    def _encrypted(self, folder, admin):
        material = secrets.token_bytes(32)
        system._write(admin / "device.key", material)
        state = store.empty()
        state.update(revision=1, manual="test")
        store.Store(folder, material).save(state)
        return material

    def test_preserving_reinstall_and_independent_purge(self):
        system._install()
        layout = system.LAYOUT
        self.assertEqual(layout.base.name, "clash-go")
        key = self._encrypted(layout.data, system.ADMIN)
        system._write(system.ADMIN / "policy.json", {})
        registrations=layout.data/"pairings"
        registrations.mkdir(mode=0o700)
        store.atomic(registrations/("a"*32+".enc"),secrets.token_bytes(256))
        store.atomic(layout.data/"login.enc",secrets.token_bytes(128))
        other = layout.base.parent / "voice-record"
        other.mkdir(mode=0o700)
        system._uninstall(False)
        self.assertFalse(layout.entry.is_symlink())
        self.assertFalse(layout.mount.exists())
        self.assertFalse(system.LAYOUT.recovery.exists())
        self.assertEqual(
            {p.name for p in system.ADMIN.iterdir()},
            {"device.key"},
        )
        system._install()
        system._identity()
        self.assertTrue(system.REBIND.exists())
        self.assertFalse(registrations.exists())
        self.assertFalse((layout.data/"login.enc").exists())
        self.assertEqual(store.Store(layout.data, key).load()["manual"], "test")
        extra = layout.data / "unowned"
        extra.touch()
        with self.assertRaises(ValueError):
            system._uninstall(True)
        self.assertTrue(extra.is_file())
        extra.unlink()
        system._uninstall(True)
        self.assertFalse(layout.base.exists())
        self.assertTrue(other.exists())

    def _legacy(self):
        layout = system.LAYOUT
        layout.mount.mkdir(mode=0o700, parents=True)
        layout.mount.parent.chmod(0o700)
        layout.entry.symlink_to(layout.mount)
        system.OLD_ADMIN.mkdir(mode=0o700)
        material = self._encrypted(layout.mount, system.OLD_ADMIN)
        system._write(
            system.OLD_ADMIN / "retained.json", system._retention(True)
        )
        return material

    def test_watch_retains_only_active_private_configuration(self):
        folder = self._stock_web()
        system._install()
        self.assertTrue(folder.exists())
        data = system.LAYOUT.data
        key = self._encrypted(data, system.ADMIN)
        vault = store.Store(data, key)
        state = vault.load()
        state.update(
            revision=2,
            checks=["test"],
            scopes={"local": {}},
            bootProfile={"revision": 1},
            dav={"interval": 60},
            sources=[
                {
                    "sourceId": "a",
                    "name": "n",
                    "body": "rules",
                    "headers": {"User-Agent": "test"},
                    "enabled": True,
                    "etag": "obsolete",
                    "interval": 3600,
                }
            ],
        )
        geodata.stage(
            state, {"format": "geoip", "binary": b"\x0a\x04\x0a\x02US"}, vault
        )
        geo = state["geo"]["GEOIP"]
        geo["interval"] = 3600
        vault.save(state)
        vault.budget.event("start")
        vault.budget.flush()
        stale = data / "objects" / (secrets.token_hex(32) + ".enc")
        system._write(stale, b"stale")
        for name in ("tls.key", "tls.crt", "policy.json", "packages.json"):
            system._write(system.ADMIN / name, b"test")
        system._check()
        self.assertTrue(stale.exists())
        system.APP.rename(system.APP.with_name("removed"))
        with mock.patch.object(system.cleanup.time, "sleep"):
            system._check()
        self.assertFalse(folder.exists())
        self.assertFalse(system.TOOLS.exists())
        self.assertFalse(any(system.UNITS.glob("*.service")))
        self.assertFalse(stale.exists())
        self.assertFalse((data / "logs").exists())
        self.assertEqual(
            [p.name for p in system.ADMIN.iterdir()], ["device.key"]
        )
        self.assertEqual([p.name for p in vault.directory.iterdir()], ["1.enc"])
        draft = vault.load()
        self.assertEqual(geodata.content(vault, geo), b"\x0a\x04\x0a\x02US")
        self.assertEqual(draft["sources"][0]["body"], "rules")
        self.assertEqual(draft["sources"][0]["headers"], {"User-Agent": "test"})
        self.assertFalse(draft["sources"][0]["enabled"])
        self.assertNotIn("etag", draft["sources"][0])
        self.assertEqual(draft["geo"]["GEOIP"]["interval"], 0)
        for field in ("scopes", "bootProfile", "checks", "dav"):
            self.assertFalse(draft[field])

    def test_unknown_runtime_and_corrupt_snapshot_block_success(self):
        system._install()
        system._runtime()
        unknown = system.RUN / "unknown"
        unknown.touch()
        with self.assertRaises(ValueError):
            system._uninstall(False)
        self.assertTrue(unknown.exists())
        self.assertTrue(system.RECORD.exists())
        unknown.unlink()
        self._encrypted(system.LAYOUT.data, system.ADMIN)
        path = system.LAYOUT.data / "revisions/1.enc"
        path.write_bytes(b"damaged")
        with self.assertRaises(ValueError):
            system._uninstall(False)
        self.assertEqual(path.read_bytes(), b"damaged")
        self.assertTrue(system._link(system.WATCH).is_symlink())
        system._identity()
        system._uninstall(True)
        self.assertFalse(system.LAYOUT.base.exists())

    def test_interrupted_large_object_recovery_keeps_original(self):
        system._install()
        data = system.LAYOUT.data
        key = self._encrypted(data, system.ADMIN)
        vault = store.Store(data, key)
        state = vault.load()
        blob = bytes.fromhex("28b52ffd") + bytes(4 << 20)
        geodata.stage(
            state,
            {
                "format": "mrs",
                "url": "https://resource.example/rules",
                "binary": blob,
            },
            vault,
        )
        item = next(iter(state["geo"].values()))
        state["revision"] = 2
        vault.save(state)
        with (
            mock.patch.object(
                system, "_validate_retained", side_effect=SystemExit
            ),
            self.assertRaises(SystemExit),
        ):
            system._uninstall(False)
        self.assertTrue(system._deployment().path.is_file())
        system._resume_install()
        system._identity()
        self.assertEqual(vault.load()["revision"], 2)
        self.assertEqual(geodata.content(vault, item), blob)
        system._uninstall(False)
        self.assertEqual(geodata.content(vault, item), blob)

    def test_retention_write_failure_rolls_back_without_sensitive_journal(self):
        system._install()
        data = system.LAYOUT.data
        key = self._encrypted(data, system.ADMIN)
        with (
            mock.patch.object(
                system, "_validate_retained", side_effect=OSError
            ),
            self.assertRaises(OSError),
        ):
            system._uninstall(False)
        system._identity()
        self.assertEqual(store.Store(data, key).load()["manual"], "test")
        self.assertFalse(system._deployment().path.exists())
        self.assertFalse((data.parent.parent / ".clash-go.retiring").exists())

    def test_network_recovery_must_finish_before_removal(self):
        system._install()
        self._encrypted(system.LAYOUT.data, system.ADMIN)
        system._seal({"mode": "port", "wifi": {"trial": True}, "entries": []})
        with (
            mock.patch.object(wireless, "rollback") as rollback,
            mock.patch.object(system, "_halt", return_value=()) as halt,
            mock.patch.object(network, "undo", side_effect=OSError) as undo,
        ):
            with self.assertRaises(OSError):
                system._uninstall(True)
            self.assertTrue(system.RECORD.is_file())
            self.assertTrue(system.PENDING.is_file())
            self.assertTrue((system.TOOLS / "recover").is_file())
            rollback.assert_called_once_with({"trial": True})
            halt.assert_called_once_with("port")
            undo.side_effect = None
            system._uninstall(True)
        self.assertFalse(system.LAYOUT.base.exists())
        self.assertFalse(system.TOOLS.exists())

    def test_previous_retained_installation(self):
        layout = system.LAYOUT
        key = self._legacy()
        with mock.patch.object(system.relocate, "_crosses", return_value=True):
            system._install()
        self.assertFalse(system.OLD_ADMIN.exists())
        self.assertEqual((system.ADMIN / "device.key").read_bytes(), key)
        self.assertEqual(store.Store(layout.data, key).load()["manual"], "test")
        self.assertTrue(system.REBIND.exists())
        self.assertFalse(any(layout.mount.iterdir()))
        system._uninstall(True)

    def test_legacy_key_conflict_and_rollback(self):
        key = self._legacy()
        path = system.OLD_ADMIN / "device.key"
        system._write(path, secrets.token_bytes(32))
        with self.assertRaises(ValueError):
            system._install()
        self.assertFalse(system.LAYOUT.base.exists())
        system._write(path, key)
        with (
            mock.patch.object(system.LAYOUT, "attach", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            system._install()
        self.assertEqual(path.read_bytes(), key)
        self.assertTrue((system.LAYOUT.mount / "current.json").exists())
        self.assertFalse(system.LAYOUT.base.exists())

    def _old_receipt(self):
        entry = system._owned()
        entry.pop("appsParent")
        entry.pop("webShortcut")
        for unit in system.MONITORS:
            link = system._link(unit)
            entry["links"].pop(str(link))
            link.unlink()
        for leaf in (
            "shared/cleanup.py",
            "shared/shortcut.py",
            "shared/webport.py",
            "shared/port_policy.py",
            "store.py",
            "codec.py",
        ):
            path = system.TOOLS / leaf
            entry["files"].pop(str(path))
            path.unlink()
        key = system.ADMIN / "release.pub"
        content = os.urandom(32)
        system._write(key, content)
        entry["files"][str(key)] = system._digest(content)
        entry["instances"].remove(system.QUERY_UNIT)
        system._write(system.RECORD, entry)
        return entry

    def test_retire_old_references(self):
        system._install()
        self._old_receipt()
        old = system.ADMIN / "sequence.json"
        system._write(old, {"sequence": 3})
        with mock.patch.object(system, "_ctl", return_value="0"):
            system._install()
        self.assertFalse(old.exists())
        self.assertFalse((system.ADMIN / "release.pub").exists())
        system._identity()
        system._write(system.ADMIN / "releases.json", b"[]")
        system._uninstall(True)

    def test_missing_old_reference_no_longer_required(self):
        system._install()
        self._old_receipt()
        (system.ADMIN / "release.pub").unlink()
        with mock.patch.object(system, "_ctl", return_value="0"):
            system._install()
        system._identity()
        system._uninstall(True)

    def test_changed_reference_blocks_migration(self):
        system._install()
        self._old_receipt()
        key = system.ADMIN / "release.pub"
        key.write_bytes(b"foreign")
        with self.assertRaises(ValueError):
            system._install()
        self.assertEqual(key.read_bytes(), b"foreign")

    def test_legacy_installed_upgrade(self):
        system._install()
        layout = system.LAYOUT
        key = self._encrypted(layout.data, system.ADMIN)
        entry = self._old_receipt()
        entry.pop("storage")
        entry["directories"] = list(
            map(
                str,
                (
                    system.OLD_ADMIN,
                    system.OLD_REC,
                    layout.entry,
                    layout.mount,
                ),
            )
        )
        entry["units"].remove(layout.unit)
        files = entry["files"]
        for path in (
            system.UNITS / layout.unit,
            system.TOOLS / "shared/home.py",
            system.TOOLS / "shared/relocate.py",
            system.TOOLS / "shared/quota.py",
        ):
            path.unlink()
            files.pop(str(path))
        files[str(system.OLD_ADMIN / "release.pub")] = files.pop(
            str(system.ADMIN / "release.pub")
        )
        system._write(system.RECORD, entry)
        layout.mount.rmdir()
        layout.data.rename(layout.mount)
        system.OLD_REC.mkdir(mode=0o700)
        system.RECORD.rename(system.OLD_REC / "install.json")
        system.ADMIN.rename(system.OLD_ADMIN)
        layout.base.rmdir()
        with mock.patch.object(system, "_ctl", return_value="0"):
            system._install()
        self.assertEqual(system._owned()["storage"], layout.record())
        self.assertTrue(system.REBIND.exists())
        self.assertEqual(store.Store(layout.data, key).load()["revision"], 1)
        self.assertFalse(system.OLD_ADMIN.exists())
        self.assertFalse(system.OLD_REC.exists())
        system._uninstall(True)

    def _previous_home(self):
        system._install()
        layout = system.LAYOUT
        entry = self._old_receipt()
        entry["storage"] = layout.record(previous=True)
        entry["directories"] = system._directories(True)
        helper = system.TOOLS / "shared/quota.py"
        helper.unlink()
        entry["files"].pop(str(helper))
        old = layout.recovery
        old.mkdir(mode=0o700)
        system.RECORD.unlink()
        system._write(old / "install.json", entry)
        system._write(old / "sequence.json", {"sequence": 3})
        system._write(old / "transaction.lock", b"")
        system._write(old / "manual-start", b"manual")
        system._write(old / "last-result.json", {"remaining": 0})
        system._write(
            old / "packages.json",
            {"appId": system.ID, "stage": "review", "approval": "-"},
        )
        return old

    def test_runtime_lock_created_before_socket(self):
        previous = os.umask(0o077)
        try:
            with system._locked():
                self.assertEqual(system.RUN.stat().st_mode & 0o777, 0o711)
                self.assertEqual(system.LOCK.stat().st_mode & 0o777, 0o600)
        finally:
            os.umask(previous)

    def test_interrupted_record_merge_is_reversible(self):
        old = self._previous_home()
        before = {p.name: p.read_bytes() for p in old.iterdir()}
        with (
            mock.patch.object(system, "_ctl", return_value="0"),
            mock.patch.object(system, "_identity", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            system._install()
        self.assertEqual(
            before, {p.name: p.read_bytes() for p in old.iterdir()}
        )
        self.assertFalse(system.RECORD.exists())

    def test_merge_stopped_home_records_and_restart(self):
        old = self._previous_home()
        with mock.patch.object(system, "_ctl", return_value="0"):
            system._install()
        self.assertFalse(old.exists())
        self.assertFalse((system.ADMIN / "last-result.json").exists())
        self.assertFalse((system.ADMIN / "transaction.lock").exists())
        self.assertFalse((system.ADMIN / "manual-start").exists())
        self.assertFalse((system.ADMIN / "sequence.json").exists())
        self.assertFalse((system.ADMIN / "release.pub").exists())
        self.assertTrue(system.REBIND.is_file())
        self.assertNotIn(
            "approval",
            system.setup.read(system.ADMIN / "packages.json", system.ID),
        )
        system._identity()
        system._uninstall(True)

    def test_unexpected_or_unfinished_recovery_keeps_old_tree(self):
        old = self._previous_home()
        for name in ("pending", "rotation.json", "foreign"):
            marker = old / name
            system._write(marker, b"unknown")
            with (
                mock.patch.object(system, "_ctl", return_value="0"),
                self.assertRaises(ValueError),
            ):
                system._install()
            self.assertTrue((old / "install.json").exists())
            self.assertTrue(marker.exists())
            self.assertFalse(system.RECORD.exists())
            marker.unlink()

    def test_interrupted_first_unit_is_recoverable(self):
        child = os.fork()
        if child == 0:
            write = system._write

            def interrupt(path, *args, **kwargs):
                write(path, *args, **kwargs)
                if path.parent == system.UNITS:
                    os._exit(33)

            with mock.patch.object(system, "_write", interrupt):
                system._install()
            os._exit(1)
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]), 33)
        system._install()
        system._identity()
        system._uninstall(False)

    def test_previous_direct_link_is_migrated(self):
        system._install()
        old = system._owned()
        old["units"].remove(system.BOOT)
        path = system.UNITS / system.BOOT
        path.unlink()
        old["files"].pop(str(path))
        old["links"].pop(str(system._link(system.BOOT)))
        system._link(system.BOOT).unlink()
        old["links"][str(system._link(system.SERVICE))] = str(
            system.UNITS / system.SERVICE
        )
        system._link(system.SERVICE).symlink_to(system.UNITS / system.SERVICE)
        system._write(system.RECORD, old)
        with mock.patch.object(system, "_ctl", return_value="0"):
            system._install()
        system._identity()
        self.assertTrue(system._link(system.BOOT).is_symlink())
        self.assertFalse(system._link(system.SERVICE).exists())

    def test_manual_reopen_reuses_only_exact_management_policy(self):
        system._install()
        link = {"usb": True, "network": "test/24"}
        entry = system._identity()
        caps = dict(
            appDigest=system.apt.fingerprint(entry["inventory"]),
            problems={},
            missing=[],
        )
        with (
            mock.patch.object(system, "_dispatch", return_value={"caps": caps}),
            mock.patch.object(system, "_bootstrap") as start,
            mock.patch.object(system.setup, "active", return_value=False),
            mock.patch.object(
                network, "valid_management", return_value=False
            ) as valid,
            mock.patch.object(
                system,
                "_ctl",
                side_effect=lambda *args: (
                    "inactive" if "ActiveState" in args else "0"
                ),
            ),
        ):
            self.assertIn("caps", system._reopen())
            system._write(system.ADMIN / "policy.json", link)
            self.assertIn("caps", system._reopen())
            start.assert_not_called()
            valid.return_value = True
            self.assertTrue(system._reopen()["starting"])
            start.assert_called_once_with(link)

    def test_clean_exit_grant_is_sealed_bound_and_one_shot(self):
        system._install()
        system._runtime()
        self._encrypted(system.LAYOUT.data, system.ADMIN)
        policy = system.ADMIN / "policy.json"
        system._write(policy, {"usb": True})
        scopes = {"local": {"ports": {"mixed": 7890}}}
        live = {"layout": {"sides": scopes}, "baseline": "test"}
        call = {"scopes": scopes, "revision": 2}
        token = secrets.token_hex(16)
        grant = system.RUN / "reopen.enc"

        def stage():
            with (
                mock.patch.object(system, "_journal", return_value=live),
                mock.patch.object(system, "_ctl", return_value=token),
                mock.patch.object(system.setup, "active", return_value=False),
            ):
                self.assertTrue(system._prepare_quit(call)["staged"])
            self.assertNotIn(b"mixed", grant.read_bytes())

        with (
            mock.patch.dict(
                os.environ, SERVICE_RESULT="success", INVOCATION_ID=token
            ),
            mock.patch.object(system, "CONFIG", system.RUN / "config.json"),
            mock.patch.object(system, "AUTO", system.RUN / "approved-boot"),
        ):
            stage()
            with self.assertRaises(ValueError):
                system._take_reopen()
            stage()
            with mock.patch.dict(os.environ, SERVICE_RESULT="signal"):
                system._finish_exit()
            self.assertFalse(grant.exists())
            stage()
            system._finish_exit()
            self.assertEqual(system._take_reopen()["revision"], 2)
            self.assertEqual(system._take_reopen(), {})
            stage()
            system._finish_exit()
            system._write(policy, {"usb": False})
            with self.assertRaises(ValueError):
                system._take_reopen()
            stage()
            system._finish_exit()
            system._uninstall(False)
            self.assertFalse(grant.exists())

    def test_boot_unique_usb_and_runtime(self):
        system._install()
        net = mock.Mock()
        net.management.return_value = [
            {"usb": False},
            {"usb": True, "network": "peer/32"},
        ]
        self.assertIsNone(system._boot_link(net))
        usb = {"usb": True, "network": "test/24"}
        net.management.return_value.append(usb)
        self.assertEqual(system._boot_link(net), usb)
        net.management.return_value.append(dict(usb))
        self.assertIsNone(system._boot_link(net))
        key = self._encrypted(system.LAYOUT.data, system.ADMIN)
        vault = store.Store(system.LAYOUT.data, key)
        pkg = __import__("modules.packages", fromlist=["service_probe"])
        for auto in (True, False):
            for background in (True, False):
                vault.save_runtime(
                    dict(
                        autoStartEnabled=auto,
                        backgroundEnabled=background,
                        runRevision=1,
                    )
                )
                with (
                    mock.patch.object(system, "_ctl", return_value="0"),
                    mock.patch.object(
                        pkg, "service_probe", return_value={"problems": {}}
                    ),
                    mock.patch.object(system, "_boot_link", return_value=usb),
                    mock.patch.object(system, "_bootstrap") as start,
                ):
                    system._autostart()
                    self.assertEqual(start.called, auto)
        system._uninstall(False)
        self.assertFalse(
            store.runtime(system.LAYOUT.data, key)["autoStartEnabled"]
        )

    def test_upgrade_keeps_existing_resources(self):
        system._install()
        external = [Path(name) for name in system._owned()["files"]]
        before = [p.stat().st_ino for p in external]
        self.assertTrue(system._link(system.BOOT).is_symlink())
        (system.APP / "main.py").write_text("# revised entry")
        with mock.patch.object(system, "_ctl", return_value="0"):
            system._install()
        system._identity()
        self.assertEqual(before, [p.stat().st_ino for p in external])
        self.assertTrue(system.REBIND.is_file())
        self.assertFalse(system._link(system.SERVICE).exists())
        system._uninstall(False)

    def test_damaged_rotation_does_not_block_network_recovery(self):
        system._install()
        self.assertFalse((system.ADMIN / "release.pub").exists())
        data = {"entries": []}
        system.PENDING.write_bytes(b"simulated")
        (system.ADMIN / "rotation.json").write_bytes(b"{}")
        with (
            mock.patch.object(system, "_journal", return_value=data),
            mock.patch.object(network, "undo") as undo,
            mock.patch.object(system, "CONFIG", system.RUN / "config"),
            self.assertRaises((OSError, ValueError)),
        ):
            system._recover()
        undo.assert_called_once()
        self.assertFalse(system.PENDING.exists())
        self.assertTrue((system.ADMIN / "rotation.json").exists())

    def test_independent_rotation_after_removal(self):
        system._install()
        self.assertFalse((system.ADMIN / "release.pub").exists())
        (system.ADMIN / "rotation.json").write_bytes(b"{}")
        system.APP.rename(system.APP.with_name("removed"))
        system._recover()
        self.assertFalse((system.ADMIN / "rotation.json").exists())
        self.assertFalse(system.APP.exists())
        system._uninstall(False)
        self.assertFalse(system.RECORD.exists())

    def test_conflict(self):
        foreign = system.UNITS / system.SERVICE
        foreign.write_bytes(b"foreign")
        with self.assertRaises(ValueError):
            system._install()
        self.assertEqual(foreign.read_bytes(), b"foreign")
        self.assertFalse(system.RECORD.exists())

    def test_fault_cleanup(self):
        with (
            mock.patch.object(system, "_exec", side_effect=["", OSError(), ""]),
            self.assertRaises(OSError),
        ):
            system._install()
        self.assertFalse(system.ADMIN.exists())
        self.assertFalse(system.TOOLS.exists())
        self.assertFalse((system.UNITS / system.SERVICE).exists())

    def test_foreign_replacement(self):
        system._install()
        unrelated = system.UNITS / "clash-go-extra.service"
        unrelated.write_bytes(b"other")
        (system.UNITS / system.SERVICE).write_bytes(b"foreign")
        with self.assertRaises(ValueError):
            system._uninstall(True)
        self.assertTrue(unrelated.exists())
        self.assertTrue(system.RECORD.exists())

    @unittest.skipUnless(shutil.which("systemd-analyze"), "缺少静态单元检查")
    def test_unit_syntax(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = []
            for name, body in units.definitions().items():
                path = Path(tmp) / name
                path.write_text(body.replace(units.OPS, "/usr/bin/true"))
                files.append(path)
            result = subprocess.run(
                ["systemd-analyze", "verify", *files],
                capture_output=True,
                timeout=15,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)


class PackageReviewTest(unittest.TestCase):
    """Simulates the same pinned candidate set and APT metadata on both passes."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.snap = {
            "abi": "abi",
            "installed": {},
            "problems": {"jq": "missing"},
        }
        self.size = 500
        self.writes = []
        self.enterContext(mock.patch.object(packages.apt, "run", self.command))
        self.enterContext(
            mock.patch.object(Path, "glob", return_value=["index"])
        )
        self.enterContext(mock.patch.object(packages, "_space"))

    def command(self, *args, **kwargs):
        """Provides a complete mock APT transaction with one dependency."""
        if kwargs.get("write"):
            self.writes.append(args)
        if "--print-architecture" in args:
            return "armhf"
        if "policy" in args:
            return "Candidate: 1"
        if "-s" in args:
            self.simulation = args
            return "Inst jq (1 repo)\nInst libjq1 (1 repo)"
        if "show" in args:
            return (
                "Architecture: armhf\nVersion: 1\nInstalled-Size: 10\n"
                f"Size: {self.size}\nSHA256: " + "a" * 64
            )
        if "dpkg-query" in args[0]:
            return "installed 1"
        return ""

    def perform(self, action, proof="-"):
        packages.Job(self.folder, lambda: self.snap).run(action, proof)
        return packages.setup.read(
            self.folder / "packages.json", packages.APP_ID
        )

    def test_shared_apt_impact(self):
        first = self.perform("review")
        plan = first["plan"]
        self.assertEqual(plan["download"], 1000)
        self.assertEqual(plan["expanded"], 20480)
        self.assertEqual([r["direct"] for r in plan["packages"]], [True, False])
        self.assertFalse(self.writes)
        self.assertEqual(
            self.perform("apply", first["approval"])["stage"], "checked"
        )
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.simulation[-2:], self.writes[0][-2:])
        self.assertNotIn("--no-install-recommends", self.writes[0])
        self.assertEqual(
            self.perform("apply", first["approval"])["reason"], "changed"
        )
        self.assertEqual(len(self.writes), 1)

    def test_changed_sizes_and_cancel(self):
        approved = self.perform("review")["approval"]
        self.size *= 10
        self.assertEqual(self.perform("apply", approved)["reason"], "changed")
        newer = self.perform("review")["approval"]
        self.assertEqual(self.perform("cancel", newer)["stage"], "cancelled")
        self.assertEqual(self.perform("apply", newer)["reason"], "changed")
        self.assertFalse(self.writes)

    def test_recheck_and_healthy_skip(self):
        self.snap["problems"] = {}
        with mock.patch.object(packages.apt, "run") as command:
            self.assertEqual(self.perform("review")["stage"], "checked")
            self.assertEqual(self.perform("recheck")["stage"], "checked")
            command.assert_not_called()
