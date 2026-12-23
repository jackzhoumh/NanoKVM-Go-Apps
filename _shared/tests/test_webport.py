"""Loopback listeners, reservations and deployment transactions."""

import asyncio
import errno
import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _shared import (
    deployment,
    home,
    ownership,
    port_editor,
    port_policy,
    shortcut,
    storage,
    web_access,
    webport,
)


class Listener:
    """Actual TCP server without Tornado or a device."""

    def __init__(self):
        self.sock = socket.socket()

    def listen(self, port, address):
        self.sock.bind((address, port))
        self.sock.listen()

    def stop(self):
        self.sock.close()


class PortTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ip = socket.inet_ntoa(socket.INADDR_LOOPBACK.to_bytes(4, "big"))
        self.name = "clash-go"
        self.layout = home.Layout(self.name, self.root)
        self.receipt = self.layout.admin / "install.json"
        self.entry = shortcut.Shortcut(self.layout)
        self.entry.web.mkdir(mode=0o755, parents=True)
        for folder in (self.entry.web.parent, self.entry.web.parent.parent):
            folder.chmod(0o755)
        (self.entry.web / "index.html").write_bytes(b"stock")
        (self.entry.web / "index.html").chmod(0o644)
        for name in webport.ROUTES:
            if name == "ai-dashboard":  # Installed separately by its test.
                continue
            layout = home.Layout(name, self.root)
            layout.base.mkdir(mode=0o700, parents=True)
            layout.data.mkdir(mode=0o700)
            layout.admin.mkdir(mode=0o700)
            receipt = layout.admin / (
                "install.json" if name == self.name else "owner.json"
            )
            record = {
                "appId": webport.identity(name),
                "storage": layout.record(),
            }
            if name == self.name:
                tx = self.journal()
                tx.begin("install")
                record["webShortcut"] = self.entry.install(tx, None)
                tx.commit()
            storage.write(receipt, record)

    def journal(self):
        return deployment.Journal(
            self.root / "tx",
            webport.identity(self.name),
            {self.receipt, self.layout.admin / webport.FILE}
            | self.entry.resources(),
        )

    def rpc(self, msg):
        return webport.request(
            self.layout, self.receipt, self.journal(), msg, os.getpid()
        )

    def access(self):
        service = web_access.Access(self.name, self.rpc)
        self.addCleanup(service.close)
        return service

    def test_defaults_validation_and_stopped_peers(self):
        self.assertEqual(
            webport.DEFAULTS,
            {
                "clash-go": 19372,
                "ai-dashboard": 19373,
                "monitor-go": 19374,
                "voice-record": 19375,
                "pet-go": 19376,
                "dice-go": 19377,
            },
        )
        self.assertEqual(
            self.rpc({"op": "load"})["reserved"], list(range(19374, 19378))
        )
        for value in (True, 0, "8443", 1023, 6000, 6667, 65536, 65535.0, None):
            self.assertFalse(webport.valid(value))
        for value in (1024, 65535):
            self.assertTrue(webport.valid(value))
        req = {"op": "save", "port": 19375, "revision": 0}
        self.assertEqual(self.rpc(req)["owner"], "voice-record")
        self.assertEqual(
            self.rpc(req | {"revision": False})["problem"], "stale"
        )
        other = home.Layout("voice-record", self.root)
        (other.admin / "owner.json").unlink()
        self.assertEqual(self.rpc(req)["preferredPort"], 19375)
        self.assertEqual(self.rpc(req)["problem"], "stale")
        self.assertEqual(self.rpc(req | {"revision": 1})["revision"], 1)

    def test_dashboard_reserves_only_when_installed(self):
        layout = home.Layout("ai-dashboard", self.root)
        self.assertNotIn(19373, webport.reservations(self.layout))
        for parent in (layout.base, layout.admin, layout.data):
            parent.mkdir(mode=0o700)
        receipt = layout.admin / "owner.json"
        app_id = webport.identity(layout.name)
        entry = shortcut.Shortcut(layout)
        tx = deployment.Journal(
            self.root / "ai-install", app_id, entry.resources() | {receipt}
        )
        tx.begin("install")
        saved = webport.install_entry(layout, tx, None)
        storage.write(
            receipt,
            {
                "appId": app_id,
                "storage": layout.record(),
                "webShortcut": saved,
            },
        )
        tx.commit()
        self.assertEqual(webport.reservations(self.layout)[19373], layout.name)
        with socket.socket() as server:
            port = webport.Selection({}, set()).next_free(51000)
            server.bind((self.ip, port))
            server.listen()
            msg = {"op": "publish", "port": port}
            result = webport.request(layout, receipt, tx, msg, os.getpid())
            self.assertEqual(result, {"shortcut": True})
            self.assertTrue(
                shortcut.Shortcut(layout, port).available(receipt, app_id)
            )

    async def test_shift_pending_restart_and_shortcut(self):
        with socket.socket() as busy:
            # Simulate a previously saved value that becomes occupied.
            busy.bind((self.ip, webport.Selection({}, set()).next_free(50050)))
            first = busy.getsockname()[1]
            storage.write(
                self.layout.admin / webport.FILE,
                {
                    "appId": webport.identity(self.name),
                    "preferredPort": first,
                    "revision": 1,
                },
            )
            busy.listen()
            ctl = self.access()
            opened = await ctl.listen([self.ip], Listener)
            self.addCleanup(opened[self.ip].stop)
            picked = ctl.active
            self.assertGreater(picked, first)
            self.assertTrue(ctl.state()["shifted"])
            self.assertFalse(ctl.state()["pending"])
            self.assertTrue(ctl.state()["shortcut"])
            entry = shortcut.Shortcut(self.layout, picked)
            self.assertTrue(
                entry.available(self.receipt, webport.identity(self.name))
            )
            self.assertIn(
                str(picked), (entry.folder / "redirect.js").read_text()
            )
            record = ownership.record(self.receipt, webport.identity(self.name))
            self.entry.refresh(self.journal(), self.receipt, record, boot=True)
            self.assertTrue(
                entry.available(self.receipt, webport.identity(self.name))
            )
            self.assertEqual(
                webport.preference(self.layout)["preferredPort"], first
            )
            ctl.save({"port": 8643, "portRevision": 1})
            self.assertTrue(ctl.state()["pending"])
            self.assertEqual(ctl.active, picked)
            self.assertTrue(
                entry.available(self.receipt, webport.identity(self.name))
            )
            opened[self.ip].stop()
            again = await ctl.listen([self.ip], Listener)
            self.assertEqual(ctl.active, picked)
            again[self.ip].stop()
            ctl.close()
        next_launch = self.access()
        await next_launch.load()
        self.assertEqual(next_launch.startup, 8643)
        next_launch.save({"port": first, "portRevision": 2})
        restored = self.access()
        listeners = await restored.listen([self.ip], Listener)
        self.addCleanup(listeners[self.ip].stop)
        self.assertEqual(restored.active, first)
        self.assertFalse(restored.state()["shifted"])

    async def test_multiple_interfaces_rollback_and_limit(self):
        service = self.access()
        attempts = []
        stopped = []

        class Server:
            def listen(self, port, address):
                attempts.append((port, address))
                if port in (19372, 19373) and address == "second":
                    raise OSError(errno.EADDRINUSE, "busy")

            def stop(self):
                stopped.append(self)

        with mock.patch.object(
            port_policy, "sockets", return_value=(bytearray(65536), {19378})
        ):
            await service.listen(["first", "second"], Server)
        self.assertEqual(
            attempts,
            [
                (19372, "first"),
                (19372, "second"),
                (19373, "first"),
                (19373, "second"),
                (19378, "first"),
                (19378, "second"),
            ],
        )
        self.assertEqual(len(stopped), 4)
        service.close()
        self.rpc({"op": "save", "port": 65535, "revision": 0})
        last = self.access()
        server = mock.Mock()
        server.listen.side_effect = OSError(errno.EADDRINUSE, "busy")
        self.assertEqual(await last.listen(["first"], lambda: server), {})
        self.assertIsNone(last.active)
        server.listen.assert_called_once_with(65535, address="first")
        server.listen.side_effect = PermissionError()
        with self.assertRaises(PermissionError):
            await last.listen(["first"], lambda: server)

    async def test_save_race_failure_and_conflict(self):
        ctl = self.access()
        await ctl.load()
        notify = mock.Mock()
        changes = await asyncio.gather(
            *(
                ctl.edit({"port": p, "portRevision": 0}, notify)
                for p in (8550, 8551)
            )
        )
        self.assertEqual(changes[1]["portProblem"], "stale")
        notify.assert_called_once()
        before = webport.preference(self.layout)
        with mock.patch.object(deployment.Journal, "file", side_effect=OSError):
            with self.assertRaises(OSError):
                ctl.save({"port": 8552, "portRevision": 1})
        self.assertEqual(webport.preference(self.layout), before)
        self.assertFalse(self.journal().path.exists())
        (self.entry.folder / "redirect.js").write_bytes(b"foreign")
        opened = await ctl.listen([self.ip], Listener)
        self.addCleanup(opened[self.ip].stop)
        self.assertFalse(ctl.state()["shortcut"])
        self.assertEqual(
            (self.entry.folder / "redirect.js").read_bytes(), b"foreign"
        )
        with self.assertRaises(ValueError):
            self.rpc({"op": "publish", "port": 8655})
        path = self.layout.admin / webport.FILE
        path.chmod(0o644)
        with self.assertRaises(ValueError):
            webport.preference(self.layout)

    async def test_parallel_apps_and_damaged_neighbour(self):
        other = home.Layout("dice-go", self.root)
        receipt = other.admin / "owner.json"
        tx = deployment.Journal(
            self.root / "second-tx",
            webport.identity(other.name),
            {other.admin / webport.FILE},
        )
        msg = {"op": "save", "port": 19395, "revision": 0}
        both = await asyncio.gather(
            asyncio.to_thread(self.rpc, msg),
            asyncio.to_thread(webport.request, other, receipt, tx, msg, 0),
        )
        self.assertEqual(sum("preferredPort" in r for r in both), 1)
        self.assertEqual(sum(r.get("problem") == "reserved" for r in both), 1)
        receipt.write_bytes(b"invalid")
        self.assertIn(19377, self.rpc({"op": "load"})["reserved"])
        self.assertEqual(receipt.read_bytes(), b"invalid")

    async def test_interrupted_save_and_private_port_conflict(self):
        ctl = self.access()
        await ctl.load()
        args = {"port": 9550, "portRevision": 0}
        self.assertEqual(ctl.save(args, {9550})["portProblem"], "business")
        self.assertFalse((self.layout.admin / webport.FILE).exists())
        with mock.patch.object(
            deployment.Journal, "commit", side_effect=InterruptedError
        ):
            with self.assertRaises(InterruptedError):
                ctl.save(args)
        self.assertTrue(self.journal().recover())
        self.assertEqual(
            webport.preference(self.layout)["preferredPort"], 19372
        )
        self.assertFalse(ctl.state()["pending"])

    async def test_keypad(self):
        ctl = self.access()
        await ctl.load()
        editor = port_editor.Editor({"webAccess": ctl.state()})
        for digit in "6000":
            editor.act(digit)
        refused = ctl.save(editor.act("存"))
        self.assertEqual(refused["portProblem"], "invalid")
        editor.result(refused)
        self.assertIn("建议", editor.hint)
        self.assertIsNone(editor.act("选"))
        self.assertEqual(editor.act("存")["port"], refused["suggestedPort"])
        self.assertFalse((self.layout.admin / webport.FILE).exists())
        editor.act("清")
        for digit in "8509删1":
            editor.act(digit)
        self.assertEqual(editor.act("存")["port"], 8501)
        editor.act("默")
        self.assertEqual(editor.act("存")["port"], 19372)

    def test_save_suggests_and_rechecks_service_database(self):
        (self.root / "etc").mkdir()
        services = self.root / "etc/services"
        services.write_text("demo 19378/tcp\nalias 19379/udp # example\n")
        sysctl = self.root / "proc/sys/net/ipv4"
        sysctl.mkdir(parents=True)
        (sysctl / "ip_local_reserved_ports").write_text("19380,19381-19383")
        (sysctl / "ip_unprivileged_port_start").write_text("2000")
        for p, problem in (
            (1080, "system"),
            (8444, "registered"),
            (7891, "common"),
            (19374, "reserved"),
            (19379, "common"),
            (19382, "system"),
        ):
            result = self.rpc({"op": "save", "port": p, "revision": 0})
            self.assertEqual(result["problem"], problem)
            if p >= 19374:
                self.assertEqual(result["suggestedPort"], 19384)
        services.write_text("new 19384/tcp\n")
        cmd = {"op": "save", "port": 19384, "revision": 0}
        self.assertEqual(self.rpc(cmd)["suggestedPort"], 19385)
        self.assertFalse((self.layout.admin / webport.FILE).exists())
        self.assertEqual(self.rpc(cmd | {"port": 19385})["revision"], 1)
        self.assertEqual(self.rpc(cmd)["problem"], "stale")

    async def test_global_occupancy_and_only_own_web_exemption(self):
        ctl = self.access()
        await ctl.load()
        with (
            socket.socket() as tcp,
            socket.socket(type=socket.SOCK_DGRAM) as udp,
        ):
            policy = webport.Selection({}, set(), self.root)
            tcp.bind((self.ip, policy.next_free(50000)))
            tcp.listen()
            port = tcp.getsockname()[1]
            cmd = {"port": port, "portRevision": 0}
            self.assertEqual(ctl.save(cmd)["portProblem"], "inUse")
            udp.bind((self.ip, port))
            ctl.active = port
            self.assertEqual(ctl.save(cmd)["portProblem"], "inUse")
            udp.close()
            self.assertEqual(ctl.save(cmd)["webAccess"]["preferredPort"], port)
        with socket.socket(type=socket.SOCK_DGRAM) as busy:
            busy.bind((self.ip, 0))
            p = busy.getsockname()[1]
            self.assertEqual(
                self.rpc(
                    {"op": "save", "port": p, "revision": ctl.prefs["revision"]}
                )["problem"],
                "inUse",
            )

    async def test_automatic_skips_udp_and_common_software(self):
        with socket.socket(type=socket.SOCK_DGRAM) as busy:
            busy.bind((self.ip, webport.Selection({}, set()).next_free(50080)))
            port = busy.getsockname()[1]
            if port == 65535:
                self.skipTest("no higher test port")
            storage.write(
                self.layout.admin / webport.FILE,
                {
                    "appId": webport.identity(self.name),
                    "preferredPort": port,
                    "revision": 1,
                },
            )
            ctl = self.access()
            servers = await ctl.listen([self.ip], Listener)
            self.addCleanup(servers[self.ip].stop)
            self.assertGreater(ctl.active, port)
            self.assertEqual(ctl.prefs["preferredPort"], port)
            self.assertTrue(ctl.state()["shifted"])
        policy = webport.Selection({19374: "monitor"}, {19373}, self.root)
        self.assertEqual(policy.next_free(19373), 19375)
        self.assertGreater(policy.next_free(7890), 7899)
        self.assertGreaterEqual(policy.next_free(8443), 8446)
        policy.used[65535] = 1
        self.assertIsNone(policy.next_free(65535))

    async def test_udp_competitor_between_bind_and_publish(self):
        ctl = self.access()
        chosen = webport.Selection({}, set()).next_free(50100)
        self.rpc({"op": "save", "revision": 0, "port": chosen})
        with socket.socket(type=socket.SOCK_DGRAM) as contender:

            class Race(Listener):
                def listen(self, port, address):
                    super().listen(port, address)
                    if port == chosen:
                        contender.bind((address, port))

            servers = await ctl.listen([self.ip], Race)
            self.addCleanup(servers[self.ip].stop)
            self.assertGreater(ctl.active, chosen)
            self.assertTrue(ctl.shortcut)
            self.assertEqual(ctl.prefs["preferredPort"], chosen)
            self.assertNotIn(chosen, webport.listening(os.getpid()))
            self.assertIn(
                str(ctl.active), (self.entry.folder / "redirect.js").read_text()
            )

    async def test_control_lock_contention_does_not_shift_port(self):
        ctl = self.access()
        await ctl.load()
        ctl.rpc = mock.Mock(side_effect=OSError(errno.EADDRINUSE, "lock"))
        server = mock.Mock()
        with self.assertRaises(OSError):
            await ctl.listen([self.ip], lambda: server)
        self.assertEqual(ctl.rpc.call_count, 1)
        server.stop.assert_called_once()
        self.assertIsNone(ctl.active)

    def test_policy_migration_rollback_and_shortcut(self):
        path = self.layout.admin / webport.FILE
        old = {
            "appId": webport.identity(self.name),
            "revision": 7,
            "preferredPort": 8443,
        }
        storage.write(path, old)
        tx = self.journal()
        record = ownership.record(self.receipt, tx.app_id)
        legacy = shortcut.Shortcut(self.layout, 8443)
        tx.begin("install")
        record["webShortcut"] = legacy.install(tx, record["webShortcut"])
        tx.file(self.receipt, storage.encode(record), replace=True)
        tx.commit()
        self.assertTrue(legacy.available(self.receipt, tx.app_id))
        tx.begin("upgrade")
        new = webport.install_entry(self.layout, tx, record["webShortcut"])
        self.assertEqual(new["port"], 19372)
        self.assertEqual(
            webport.preference(self.layout),
            {
                "previousPort": 8443,
                "preferredPort": 19372,
                "revision": 8,
            },
        )
        self.assertTrue(tx.recover())
        self.assertEqual(ownership.record(path, tx.app_id), old)
        self.assertTrue(legacy.available(self.receipt, tx.app_id))
        storage.write(path, old | {"preferredPort": 19393})
        tx.begin("upgrade")
        new = webport.install_entry(self.layout, tx, record["webShortcut"])
        self.assertEqual(new["port"], 19393)
        self.assertEqual(webport.preference(self.layout)["revision"], 7)
        tx.recover()

    def test_ipv4_and_ipv6_tables_ignore_connections(self):
        proc = self.root / "tables"
        proc.mkdir()
        for family, port, status in (
            ("tcp", 19382, "0A"),
            ("tcp6", 19383, "0A"),
            ("udp", 19384, "07"),
            ("udp6", 19385, "01"),
        ):
            rows = "sl local_address remote_address st\n"
            rows += f"0: 0000:{port:04X} 0000:0000 {status} 0 0 0 0 0 12\n"
            if family.startswith("tcp"):
                rows += "1: 0000:4F26 0000:0000 01 0 0 0 0 0 13\n"
            (proc / family).write_text(rows)
        with mock.patch.object(port_policy, "Path", return_value=self.root):
            (self.root / "self").mkdir()
            proc.rename(self.root / "self/net")
            used, _ = port_policy.sockets(0)
        self.assertEqual(sum(used), 4)
        self.assertEqual(used[19382:19386], b"\1" * 4)
