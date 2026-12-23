"""Synthetic endpoint, configuration, lifecycle and storage regressions."""

import asyncio
import csv
import errno
import gzip
import importlib.util
import io
import json
import os
import sqlite3
import tempfile
import time
import unittest
import zipfile
from collections import deque, namedtuple
from pathlib import Path
from unittest import mock

import field_exports
import preview
from monitor import collect, mobile, records, remote, rules, server, store
from shared import quota, schedule


def make_board(test):
    root = tempfile.TemporaryDirectory()
    test.addCleanup(root.cleanup)
    paths = [Path(root.name) / x for x in ("data", "history")]
    for path in paths:
        path.mkdir()
    return store.Board(*paths, key=os.urandom(32))


def item(ts, kind="sample"):
    obj = {
        "device": "local",
        "name": "本机",
        "timeMs": ts,
        "source": "local",
        "kind": kind,
    }
    if kind == "sample":
        obj["metrics"] = {"cpuPct": 42.75, "diskPct": None, "rxBytes": 2**55}
    return obj


class DataTests(unittest.TestCase):
    def setUp(self):
        self.b = make_board(self)
        self.arc = self.b.archive

    def test_field_export_comparison(self):
        archive = self.arc
        archive.start()
        sid = archive.session
        for src, key in (("local", "ramPct"), ("browser", "cores")):
            archive.add(
                item(4)
                | {
                    "name": "=test",
                    "metrics": {key: 2, "rxBytes": 2**55},
                    "source": src,
                    "quality": "ok",
                    "missedSamples": 0,
                }
            )
        archive.stop()
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for fmt in ("jsonl", "csv", "sqlite"):
                path = archive.export({"sid": sid}, fmt)
                try:
                    copy = Path(tmp) / fmt
                    copy.write_bytes(path.read_bytes())
                    paths.append(copy)
                finally:
                    archive.release(path)
            report = field_exports.compare(*paths)
            self.assertEqual(report["samples"]["local"]["valid"], 1)
            self.assertEqual(report["samples"]["browser"]["valid"], 1)
            with sqlite3.connect(paths[2]) as db:
                db.execute("UPDATE sample SET name = 'different'")
            db.close()
            with self.assertRaises(ValueError):
                field_exports.compare(*paths)

    def write_sample(self):
        a = self.arc
        a.start()
        sid = a.session
        a.add(item(10, "inventory") | {"hardware": {"usb": ["a\nb", None]}})
        a.add(item(11))
        a.add(item(12, "event") | {"event": "online"})
        a.add(
            item(13, "process")
            | {"rows": [{"pid": i, "name": "task"} for i in range(12000)]}
        )
        a.flush()
        a.add(item(14))
        a.stop()
        return sid

    def test_lossless_exports(self):
        sid = self.write_sample()
        a = self.arc
        expected = list(a.read(sid))
        self.assertEqual(
            len(next(x["rows"] for x in expected if x["kind"] == "process")),
            12000,
        )
        for fmt in ("jsonl", "csv", "sqlite"):
            with self.subTest(fmt=fmt):
                out = a.export({"sid": sid}, fmt)
                try:
                    if fmt == "jsonl":
                        with gzip.open(out) as f:
                            self.assertEqual(
                                [json.loads(line) for line in f], expected
                            )
                        continue
                    if fmt == "csv":
                        with zipfile.ZipFile(out) as z:
                            csv.field_size_limit(16 << 20)
                            got = [
                                r
                                for table in records.TABLES
                                for r in list(
                                    csv.reader(
                                        io.StringIO(
                                            z.read(table + ".csv").decode(
                                                "utf-8-sig"
                                            )
                                        )
                                    )
                                )[1:]
                            ]
                    else:
                        db = sqlite3.connect(out)
                        try:
                            got = [
                                r
                                for t in records.TABLES
                                for r in db.execute("select * from " + t)
                            ]
                        finally:
                            db.close()
                    want = [
                        [str(x) for x in records.flat(r, False)]
                        for r in expected
                    ]
                    self.assertCountEqual(
                        [[str(x) for x in row[:6]] for row in got], want
                    )
                finally:
                    a.release(out)
        self.assertFalse(list(a.root.glob("*-export.*")))

    def test_window_includes_hardware(self):
        rows = list(self.arc.read(self.write_sample(), "local", 11, 11))
        data = [r for r in rows if r["kind"] != "schema"]
        self.assertEqual([r["timeMs"] for r in data], [10, 11])
        self.assertEqual(data[1]["metrics"], item(11)["metrics"])

    def test_partial_frame_and_tamper(self):
        a = self.arc
        sid = self.write_sample()
        old = list(a.read(sid))
        file = next(a.root.glob("*.jsonl.*"))
        with file.open("ab") as f:
            f.write(b"partial")
        recovered = records.Archive(self.b.budget)
        self.assertTrue(recovered.error)
        self.assertEqual(list(recovered.read(sid)), old)
        with file.open("r+b") as f:
            f.write(b"bad")
        with self.assertRaises(rules.Invalid):
            list(recovered.read(sid))

    def test_quota_does_not_remove_history(self):
        a = self.arc
        sid = self.write_sample()
        with mock.patch.object(quota, "PRODUCT", 32):
            with self.assertRaises(OSError):
                a.start()
            with self.assertRaises(OSError):
                a.export({"sid": sid}, "csv")
        self.assertTrue(list(a.read(sid)))
        self.assertFalse(a.convert.locked())
        self.b.budget.clear()
        self.assertTrue(a.catalog())
        a.delete(sid)
        self.assertFalse(a.catalog())

    def test_selective_delete_and_rotation(self):
        with (
            mock.patch.object(records, "LIMIT", 1),
            mock.patch.object(records, "zstandard", None),
            mock.patch.dict("sys.modules", {"zstandard": None}),
        ):
            sid = self.write_sample()
        self.assertGreater(len(self.arc._paths(sid)), 1)
        self.assertTrue(list(self.arc.read(sid)))
        self.arc.start()
        with self.assertRaises(rules.Invalid):
            self.arc.delete(self.arc.session)
        with self.assertRaises(rules.Invalid):
            list(self.arc.read("../"))
        self.arc.stop()

    def test_config_and_key_binding(self):
        cfg = {
            "platform": "linux",
            "mode": "ssh",
            "name": "lab",
            "user": os.urandom(6).hex(),
            "port": 22,
            "host": str(rules.ipaddress.IPv4Address(0x0A000003)),
            "hostKey": store.Board.identity()["public"],
        }
        private = os.urandom(28).hex()
        cmd = {"op": "device", "device": cfg, "revision": 0}
        cmd["password"] = private
        key = self.b.update(cmd)["id"]
        self.assertNotIn(private.encode(), self.b.path.read_bytes())
        self.assertNotIn(private, json.dumps(self.b.state()))
        self.assertEqual(self.b.secret(key)["password"], private)
        with self.assertRaises(store.Conflict):
            self.b.update(cmd)
        self.b._key = os.urandom(32)
        from cryptography.exceptions import InvalidTag

        with self.assertRaises(InvalidTag):
            self.b.secret(key)

    def test_reject_endpoint_and_intervals(self):
        for ip in (0, 0x7F000001, 0x08080808, 0xA9FEA9FE):
            with self.assertRaises(rules.Invalid):
                rules.address(str(rules.ipaddress.IPv4Address(ip)))
        for v in (False, 199, 3600001):
            with self.assertRaises(rules.Invalid):
                rules.device(rules.DEFAULT | {"intervalMs": v}, True)

    def test_foreign_export_name_retained(self):
        path = self.arc.root / ("a" * 32 + "-export.gz")
        path.write_bytes(b"unknown")
        check = records.Archive(self.b.budget)
        self.assertTrue(check.error)
        self.assertEqual(path.read_bytes(), b"unknown")

    def test_private_exports_without_xattrs(self):
        with mock.patch.object(
            os, "setxattr", side_effect=OSError(errno.ENOTSUP, "fixture")
        ):
            self.test_lossless_exports()
        self.assertIsNone(self.arc._lease)
        self.assertFalse(self.arc.convert.locked())

    def test_export_replacement_and_permission_failure(self):
        sid = self.write_sample()
        with mock.patch.object(os, "setxattr", side_effect=PermissionError()):
            with self.assertRaises(PermissionError):
                self.arc.export({"sid": sid}, "jsonl")
        path = self.arc.export({"sid": sid}, "jsonl")
        with self.arc.download(path) as stream:
            self.assertTrue(stream.read(1))
        path.unlink()
        path.write_bytes(b"other")
        path.chmod(0o600)
        with self.assertRaises(rules.Invalid):
            self.arc.download(path)
        with self.assertRaises(rules.Invalid):
            self.arc.release(path)
        self.assertEqual(path.read_bytes(), b"other")
        self.assertFalse(self.arc.convert.locked())

    def test_capacity_and_physical(self):
        for rev in range(10):
            self.b.update(
                {
                    "op": "device",
                    "revision": rev,
                    "device": {
                        "platform": "ios",
                        "name": "test",
                        "mode": "browser",
                    },
                }
            )
        with self.assertRaises(rules.Invalid):
            self.b.update(
                {
                    "op": "device",
                    "revision": 10,
                    "device": {
                        "platform": "ios",
                        "name": "test",
                        "mode": "browser",
                    },
                }
            )
        self.assertEqual(len(self.b.config["devices"]), 11)

    def test_rotations(self):
        for angle in (0, 90, 180, 270):
            with self.subTest(angle=angle), preview.simulator(angle) as panel:
                panel.status = self.b.state() | {"running": True}
                panel.draw(0.1)
                for r, _ in panel.buttons:
                    self.assertGreaterEqual(r.x, panel.area.x + 40)
                    self.assertLessEqual(
                        r.x + r.w, panel.area.x + panel.area.w - 40
                    )
                panel.tap(panel.area.x + 1, panel.area.cy)
                self.assertEqual(panel.view, "home")
                for act in (
                    "settings",
                    "set:features",
                    "timing",
                    "nav:back",
                    "nav:back",
                    "set:runtime",
                    "ask:backgroundEnabled",
                    "confirm",
                ):
                    r = next(r for r, a in panel.buttons if a == act)
                    panel.tap(r.cx, r.cy)
                    panel.draw(0.1)
                self.assertFalse(panel.queued["backgroundEnabled"])
                self.assertNotIn("autoStartEnabled", panel.queued)
                panel.queued = None


class ProviderTests(unittest.TestCase):
    def test_cpu_gap_and_disappearing_core(self):
        prior = {}
        remote.system("@cpu\ncpu 30 0 0 30\ncpu1 2 0 0 4", prior)
        remote.system("@cpu\ncpu 40 0 0 40", prior)
        self.assertNotIn("cpu1", prior)
        remote.system("@disk\nvolume 40%", prior)
        self.assertFalse(prior)
        self.assertNotIn("cpuPct", remote.system("@cpu\ncpu 60 0 0 60", prior))

    def test_reused_pid_does_not_inherit_cpu(self):
        local = collect.Local()
        proc = mock.MagicMock(pid=42)
        proc.create_time.side_effect = [1, 1, 2]
        ticks = namedtuple("Ticks", "user system")
        proc.cpu_times.side_effect = [ticks(n, 0) for n in (1, 2, 3)]
        module = mock.Mock()
        module.Error = OSError
        module.process_iter.return_value = [proc]
        with mock.patch.object(
            collect.importlib, "import_module", return_value=module
        ):
            self.assertNotIn("cpuPct", local.processes()[0])
            self.assertIn("cpuPct", local.processes()[0])
            self.assertNotIn("cpuPct", local.processes()[0])

    def test_tick_deltas_and_resets(self):
        prior = {}
        first = remote.system("@cpu\ncpu 10 0 2 30\n", prior)
        self.assertNotIn("cpuPct", first)
        second = remote.system(
            "@cpu\ncpu 20 0 2 60\n@disk\nx 30% /\n@mem\nMemTotal: 1024 kB\nMemAvailable: 512 kB",
            prior,
        )
        self.assertEqual(
            second,
            {
                "cpuPct": 25,
                "diskPct": 30,
                "volume": "x 30% /",
                "ramBytes": 1048576,
                "availableBytes": 524288,
                "ramPct": 50,
            },
        )
        self.assertNotIn("cpuPct", remote.system("@cpu\ncpu 1 1 1 8\n", prior))
        rates = collect.Rates()
        for sec, count, source, expected in (
            (0, 0, "a", None),
            (2, 10, "a", 5),
            (3, 1, "a", None),
            (4, 100, "b", None),
        ):
            row = {"net.main.rxBytes": count}
            rates.calculate(row, source, sec)
            self.assertEqual(row.get("rxBps"), expected)

    def test_npu_units_and_io_latency(self):
        rates = collect.Rates()
        first = {"engine.busyUs": 10000, "disk.a.reads": 2, "disk.a.readMs": 5}
        rates.calculate(first, "local", 1)
        other = {
            "engine.busyUs": 510000,
            "disk.a.reads": 12,
            "disk.a.readMs": 35,
        }
        rates.calculate(other, "local", 3)
        self.assertEqual(other["npuPct"], 25)
        self.assertEqual(other["disk.a.readLatencyMs"], 3)

    def test_mac_android(self):
        m = remote.system(
            "@cpu\nCPU usage: 1% user, 7% sys, 92% idle\n@mem\n10240\npage size of 1024 bytes\nPages free: 3.\n",
            {},
        )
        self.assertEqual(m["cpuPct"], 8)
        self.assertEqual(m["ramPct"], 70)
        self.assertEqual(remote.system("@cpu\n25% TOTAL: x", {})["cpuPct"], 25)
        self.assertEqual(
            remote.process_rows("17 12.0 35 S 07 demo")[0]["rssBytes"], 35840
        )

    @unittest.skipUnless(
        importlib.util.find_spec("prometheus_client"),
        "requires Prometheus client",
    )
    def test_prometheus(self):
        from prometheus_client.parser import text_string_to_metric_families

        body = "node_memory_MemTotal_bytes 1024\nnode_memory_MemAvailable_bytes 768\nload 21\n"
        m = remote.parse_prom(
            body, {"npuPct": "load"}, text_string_to_metric_families
        )
        self.assertEqual(m["ramPct"], 25)
        self.assertEqual(m["npuPct"], 21)

    def test_linux_hotplug(self):
        self.assertIsInstance(collect.topology(), tuple)
        self.assertIn("ramBytes", collect.fallback())


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.b = make_board(self)
        self.c = server.Control(self.b)
        self.addAsyncCleanup(self.c.shutdown)

    async def test_hardware_projection_never_traverses_series(self):
        class Unreadable:
            def __iter__(self):
                raise AssertionError("unrequested series")

        self.b.series["local"] = Unreadable()
        reply = await self.c.call({"op": "detail", "view": "hardware"})
        self.assertEqual(set(reply), {"inventory", "latest"})

    async def test_tail_projection_preserves_order_and_source_breaks(self):
        points = [(ts, ts % 53) for ts in range(625)]
        values = deque(points, maxlen=600)
        self.b.series["local"] = values
        self.b.breaks["local"] = deque((41, 600, 615))
        panel = await self.c.call({"op": "detail"}, device=True)
        self.assertEqual(panel["series"], points[-48:])
        self.assertEqual(panel["breaks"], [41, 600, 615])
        self.assertEqual(self.b.detail("local", 0)["series"], [])
        panel["series"].clear()
        page = await self.c.call({"op": "detail", "view": "series"})
        self.assertEqual(page["series"], points[-600:])
        self.assertEqual(list(values), page["series"])

    async def test_ownership_and_deadline(self):
        await self.c.call({"op": "start"})
        self.c.life.attach(self, "web")
        self.c.life.detach(self)
        self.assertIsNone(self.c.life.remaining(self.c.running))
        await self.c.call({"op": "record", "duration": 1, "revision": 0})
        await asyncio.sleep(1.7)
        self.assertTrue(self.c.running)
        self.assertFalse(self.b.archive.session)
        self.assertTrue(self.b.archive.catalog())
        self.assertFalse(self.b.config["storeDataEnabled"])
        await self.c.call({"op": "stop"})
        self.assertFalse(self.c.running)

    async def test_auto_fallback_and_switchback(self):
        key = self.b.update(
            {
                "op": "device",
                "revision": 0,
                "device": {
                    "name": "Phone",
                    "platform": "android",
                    "host": str(rules.ipaddress.IPv4Address(0xC0A80111)),
                    "port": 44123,
                },
            }
        )["id"]
        agent = server.Agent(self.c, key)
        self.c.browsers.live[key] = mock.Mock()
        self.c.browsers.request = mock.AsyncMock(return_value={"cores": 4})
        agent.fetch = mock.AsyncMock(
            side_effect=[ConnectionError(), {"cpuPct": 5}]
        )
        await agent.poll(0, time.monotonic())
        self.assertEqual(self.b.status[key]["source"], "browser")
        agent.retry = 0
        await agent.poll(0, time.monotonic())
        self.assertEqual(self.b.status[key]["source"], "adb")
        self.assertEqual(len(self.b.series[key]), 2)
        self.assertTrue(agent.refresh.is_set())
        self.assertIsNotNone(self.b.status[key]["recoveredAtMs"])
        self.assertTrue(self.b.status[key]["gapBefore"])
        self.assertNotIn("primaryError", self.b.status[key])

    async def test_ios_empty_frame_does_not_reuse_previous_values(self):
        queue = asyncio.Queue()

        async def frames(request):
            self.assertEqual(request["interval"], 5000)
            while True:
                yield await queue.get()

        with mock.patch.object(mobile, "native", frames):
            ios = mobile.IOS(
                dict(
                    host="fixture",
                    intervalMs=12000,
                    processes=True,
                    processSeconds=5,
                ),
                {"iosPair": {"pair": {}}},
            )
            self.addAsyncCleanup(ios.close)
            queue.put_nowait(
                dict(
                    cpu={"CPU_TotalLoad": 0.4},
                    processes=[dict(pid=42, values={})],
                )
            )
            self.assertEqual((await ios.get(0))["cpuPct"], 40)
            self.assertEqual((await ios.get(2))[0]["pid"], 42)
            queue.put_nowait(dict(cpu={}, system={"cores": 2}, processes=[]))
            self.assertNotIn("cpuPct", await ios.get(0))
            self.assertEqual(await ios.get(2), [])
            queue.put_nowait(dict(cpu={"CPU_TotalLoad": 0}, processes=None))
            self.assertEqual((await ios.get(0))["cpuPct"], 0)
            with self.assertRaises(PermissionError):
                await ios.get(2)
            queue.put_nowait(dict(cpu=None))
            with self.assertRaises(ConnectionError):
                await ios.get(0)
            with self.assertRaises(NotImplementedError):
                await ios.get(2)

    async def test_sample_loss_and_recovery_clear_rates(self):
        a = server.Agent(self.c, "local")
        a.fetch = mock.AsyncMock(
            side_effect=[
                {"net.eth.rxBytes": 10},
                TimeoutError(),
                {"net.eth.rxBytes": 100},
                {"net.eth.rxBytes": 109},
                {"net.eth.rxBytes": 209},
            ]
        )
        for n in (1, 2, 6):
            await a.poll(0, n)
        current = self.b.status["local"]
        self.assertNotIn("rxBps", current["metrics"])
        self.assertEqual(current["failedSamples"], 1)
        self.assertEqual(current["lastSuccessMs"], current["recoveredAtMs"])
        await a.poll(0, 7)
        self.assertEqual(self.b.status["local"]["metrics"]["rxBps"], 9)
        a.gap = True
        await a.poll(0, 10)
        self.assertNotIn("rxBps", self.b.status["local"]["metrics"])
        self.assertTrue(self.b.status["local"]["gapBefore"])

    async def test_slow_peer_is_independent(self):
        others = {}
        for k in range(10):
            key = f"{k:012x}"
            self.b.config["devices"][key] = rules.DEFAULT | {
                "platform": "linux",
                "mode": "browser",
            }
            others[key] = server.Agent(self.c, key)
        slow, *fast = others.values()
        wait = asyncio.Event()
        slow.fetch = lambda _: wait.wait()
        task = asyncio.create_task(slow.poll(0, 1))
        for a in fast:
            a.fetch = mock.AsyncMock(return_value={"cores": 4})
        await asyncio.gather(*(a.poll(0, 1) for a in fast))
        self.assertEqual(len(self.b.status), 9)
        self.assertFalse(task.done())
        wait.set()
        await task
        self.assertEqual(self.b.status[slow.key]["quality"], "invalid")

    async def test_browser_replacement_cancels_only_old_request(self):
        b = self.c.browsers
        peer, replacement = mock.Mock(), mock.Mock()
        peer.write_message = replacement.write_message = mock.AsyncMock()
        key, proof = b.attach(b.invite("one"), peer)
        old = asyncio.create_task(b.request(key))
        await asyncio.sleep(0)
        b.attach(proof, replacement)
        new = asyncio.create_task(b.request(key))
        with self.assertRaises(ConnectionError):
            await old
        await asyncio.sleep(0)
        b.detach(key, peer)
        b.submit(
            key, replacement, {"sequence": b.sequence, "values": {"cores": 3}}
        )
        self.assertEqual(await new, {"cores": 3})
        b.revoke(key)
        self.assertFalse(b.pending)

    async def test_explicit_browser_and_hidden_sample(self):
        key = self.b.update(
            {
                "op": "device",
                "revision": 0,
                "device": {
                    "name": "Phone",
                    "platform": "android",
                    "mode": "browser",
                },
            }
        )["id"]
        b = self.c.browsers
        peer = mock.Mock()
        peer.write_message = mock.AsyncMock()
        b.attach(b.invite(key), peer)
        task = asyncio.create_task(
            server.Agent(self.c, key).poll(0, time.monotonic())
        )
        await asyncio.sleep(0)
        number = peer.write_message.call_args.args[0]["sample"]
        b.submit(key, peer, {"sequence": number - 1, "values": {"cores": 999}})
        self.assertFalse(task.done())
        b.submit(
            key,
            peer,
            {
                "sequence": number,
                "values": {
                    "cores": 6,
                    "visibility": "hidden",
                    "unknown": "ignored",
                },
            },
        )
        await task
        out = self.b.status[key]
        self.assertEqual(out["metrics"], {"cores": 6, "visibility": "hidden"})
        self.assertEqual(out["source"], "browser")

    async def test_pair_replay_expiry(self):
        b = mobile.Browsers()
        peer = mock.Mock()
        code = b.invite("one")
        key, proof = b.attach(code, peer)
        with self.assertRaises(rules.Invalid):
            b.attach(code, peer)
        self.assertEqual(key, "one")
        b.revoke(key)
        with self.assertRaises(rules.Invalid):
            b.attach(proof, peer)
        with mock.patch("monitor.mobile.time.monotonic", return_value=-300):
            code = b.invite("two")
        with self.assertRaises(rules.Invalid):
            b.attach(code, peer)

    async def test_storage_isolation_duration_and_legacy(self):
        self.assertTrue(self.b.background)
        self.assertFalse(self.b.config["autoStartEnabled"])
        self.assertFalse(self.b.config["storeDataEnabled"])
        for i in range(605):
            await self.c.save(item(i))
        self.assertEqual(len(self.b.series["local"]), 600)
        self.assertFalse(list(self.b.archive.root.iterdir()))
        self.c.running = True
        await self.c.call({"op": "record", "revision": 0})
        sid = self.b.archive.session
        await self.c.save(item(605), 0)
        await self.c.save(item(606))
        await self.c.call({"op": "finish", "revision": 1})
        self.assertTrue(self.c.running)
        await self.c.save(item(607))
        self.assertEqual(
            [
                r["timeMs"]
                for r in self.b.archive.read(sid)
                if r["kind"] == "sample"
            ],
            [606],
        )
        self.assertFalse(self.b.config["storeDataEnabled"])
        legacy = {
            k: self.b.config[k]
            for k in (
                "devices",
                "physical",
                "revision",
                "vault",
                "backgroundEnabled",
            )
        }
        cfg = rules.preferences(
            json.dumps(legacy | {"bootRecord": True}).encode()
        )
        self.assertTrue(cfg["autoStartEnabled"] and cfg["storageReview"])
        self.assertFalse(cfg["storeDataEnabled"])

    async def test_scheduled_recording_never_persists_authority(self):
        cal = self.c.schedule
        current = int(time.time()) + 2
        await cal.edit(
            dict(
                scheduleRevision=cal.revision,
                repeat="once",
                start=schedule._stamp(current),
                end=schedule._stamp(current + 5),
            )
        )
        cal.clock = lambda: current
        await cal._claim(next(iter(cal.windows)))
        await self.c.scheduled_start(cal.timer.limit)
        self.assertTrue(self.b.archive.session)
        self.assertFalse(self.b.config["storeDataEnabled"])
        with self.assertRaises(ValueError):
            await self.c.scheduled_start(time.time() + 8)
        cal.timer.clock = lambda: current + 5
        await self.c.expire()
        self.assertTrue(self.c.running)
        self.assertFalse(self.b.archive.session)
        self.assertFalse(self.b.config["storeDataEnabled"])

    async def test_countdown_without_samples_reports_failure(self):
        self.c.running = True
        await self.c.call({"op": "record", "duration": 2, "revision": 0})
        await self.c.save(item(1, "inventory") | {"hardware": {}})
        self.c.timed.limit = time.monotonic() - 1
        await self.c.save(item(2))
        await self.c.expire()
        report = self.c.schedule.state(True)
        self.assertEqual(report["unreadFailures"], 1)
        self.assertEqual(report["scheduleHistory"][0]["reason"], "empty")
        self.assertFalse(report["temporaryBackground"])

    async def test_countdown_closes_only_after_end_and_keeps_live_view(self):
        self.b.config["backgroundEnabled"] = False
        self.c.life.attach(self, "panel")
        await self.c.call({"op": "record", "revision": 0, "duration": 60})
        self.c.life.detach(self)
        self.assertTrue(self.c.keep_running)
        self.assertFalse(self.b.config["storeDataEnabled"])
        self.assertEqual(self.b.config["storeUntilMs"], 0)
        self.assertEqual(self.c.state(True)["timerMode"], "countdown")
        await self.c.save(item(2))
        with mock.patch("monitor.records.now", return_value=2**52):
            await self.c.expire()
            self.assertTrue(self.b.archive.session)
        self.c.timed.limit = time.monotonic() - 1
        await self.c.expire()
        self.assertFalse(self.c.keep_running)
        self.assertTrue(self.c.running)
        self.assertFalse(self.b.archive.session)
        self.assertEqual(
            self.c.schedule.state(True)["scheduleHistory"][0]["state"],
            "completed",
        )

    async def test_stopped_timer_and_upgrade_do_not_restart_archive(self):
        await self.c.call({"op": "record", "duration": 30, "revision": 0})
        await self.c.shutdown()
        other = server.Control(self.b)
        self.addAsyncCleanup(other.shutdown)
        await other.start()
        self.assertFalse(self.b.archive.session)
        self.assertEqual(other.schedule.state()["unreadFailures"], 1)
        await other.stop()
        self.b.config.update(
            storeUntilMs=records.now() + 60000, storeDataEnabled=True
        )
        migrated = server.Control(self.b)
        self.addAsyncCleanup(migrated.shutdown)
        await migrated.start()
        self.assertFalse(self.b.archive.session)
        self.assertEqual(self.b.config["storeUntilMs"], 0)
        self.assertEqual(migrated.schedule.state()["unreadFailures"], 2)

    async def test_lifecycle_and_dangerous_commands(self):
        for cmd in (
            {"op": "setup"},
            {"op": "clearLogs"},
            {"op": "remove"},
            {"op": "recheck"},
        ):
            with self.assertRaises(rules.Invalid):
                await self.c.call(cmd)
        await self.c.call(
            {
                "op": "settings",
                "backgroundEnabled": True,
                "autoStartEnabled": True,
                "revision": 0,
            }
        )
        await self.c.start()
        self.assertFalse(self.b.archive.session)
        await self.c.call({"op": "record", "duration": 0, "revision": 1})
        self.assertTrue(self.b.archive.session)
        await self.c.call(
            {
                "op": "settings",
                "backgroundEnabled": False,
                "autoStartEnabled": False,
                "revision": 2,
            }
        )
        self.assertTrue(self.c.running)
        self.assertTrue(self.b.archive.session)
        await self.c.call({"op": "stop"})
        self.assertFalse(self.b.archive.session)
