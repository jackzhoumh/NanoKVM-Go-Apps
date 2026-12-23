"""Verify pre-ZIP admission checks. No release or live SSH occurs here."""

from __future__ import annotations

import copy
import secrets
import unittest
from types import SimpleNamespace
from unittest import mock

from _tools import ai_dashboard_product as product
from _tools import build_ai_dashboard as build
from _tools import privacy_rules
from _tools.ai_gateway import contracts


def sample(files: dict, device: str) -> dict:
    """Construct only in-memory inputs to the pure receipt validator."""
    cases = {
        f"{a}-{b}-{kind}": 30
        for a in contracts.FORMATS
        for b in contracts.FORMATS
        for kind in ("plain", "stream")
    }
    cases.update(
        dict.fromkeys(
            [
                "refresh4",
                "refresh12",
                "refresh33",
                "refresh64",
                "direct4096",
                "direct65536",
                "relay4096",
                "relay65536",
                "reject",
                "cut",
                "denied",
                "unknown",
                "timeout",
                "cancel",
                "xai-plain",
                "xai-stream",
            ],
            30,
        )
    )

    cases.update(
        {
            name + "-" + cap: 30
            for name in cases
            if name.endswith(("-plain", "-stream"))
            for cap in ("tools", "image")
        }
    )

    def period(k, s):
        width = int(k[-1]) if k.startswith(("load", "overlap")) else 1
        return dict(
            duration=s,
            samples=2 * s,
            minFreeKiB=70000,
            video=True,
            peakRssKiB=30,
            peakPssKiB=21,
            cpuSeconds=0.2,
            maxGap=0.5,
            trend=[[n * 60, 30, 21, 70000] for n in range(s // 60)],
            errors=0,
            concurrency=width,
            batches=[s // width if n == width else 0 for n in range(1, 5)],
            completed=s,
            observations=s,
            closest=[
                dict(
                    start=-4,
                    writerStart=-3,
                    reserved=-2,
                    dispatch=-1,
                    upstream=0,
                    read=1,
                    flushed=3,
                    client=2,
                    last=5,
                )
                for _ in range(4)
            ],
        )

    return dict(
        device=device,
        run=secrets.token_hex(12),
        schema=2,
        scope="campaign",
        videoPreflight={"vinFrames": 100, "encodedFrames": 90},
        entryVerified=True,
        environment="device",
        arch="armv7l",
        manifest=build.fingerprint(files),
        recovered=True,
        videoActive=True,
        failures=[],
        cases=cases,
        timings={
            k: ([1] * 30 if k.startswith("refresh") else [[2, 1]] * 30)
            for k in cases
        },
        windows={
            k: [period(k, s) for _ in range(1 if k == "soak" else 3)]
            for k, s in build.WINDOWS.items()
        },
    )


class DeviceGate(unittest.TestCase):
    def test_short_long_identity_and_missing_evidence(self):
        self.assertEqual(build.WINDOWS["soak"], 14_400)
        files = {"main.py": b"sample"}
        pair = [sample(files, n) for n in ("Go", "Go+")]
        build.qualify(files, [pair[1]])
        for report in pair:
            build.verify_device(files, report)
        for rows in ([], pair, [pair[0]], [pair[1], pair[1]]):
            with self.assertRaises(ValueError):
                build.qualify(files, rows)
        with self.assertRaises(ValueError):
            build.qualify({"main.py": b"changed"}, [pair[1]])
        for bad in (
            {"environment": "qemu"},
            {"entryVerified": False},
            {"schema": 1},
            {"manifest": "mismatch"},
            {"recovered": False},
            {"run": ""},
            {"scope": "functional"},
            {"videoPreflight": {"vinFrames": 100, "encodedFrames": 0}},
            {"device": "Go"},
            {"cases": {}},
            {"timings": {}},
            {"videoActive": False},
            {"failures": ["interrupted"]},
        ):
            with self.subTest(fields=tuple(bad)), self.assertRaises(ValueError):
                build.qualify(files, [pair[1] | bad])
        for key, value in (
            ("closest", []),
            ("observations", 1),
            ("duration", 14_399),
            ("errors", 1),
            ("samples", 2),
            ("minFreeKiB", 65535),
            ("trend", []),
            ("maxGap", 8),
        ):
            broken = copy.deepcopy([pair[1]])
            broken[0]["windows"]["soak"][0][key] = value
            with self.assertRaises(ValueError):
                build.qualify(files, broken)

    def test_application_and_lab_boundaries(self):
        files = build.runtime()
        self.assertNotIn("assets/source.json", files)
        self.assertEqual(
            [k for k in files if k.startswith("assets/bin/")],
            ["assets/bin/relay-armv7"],
        )
        self.assertEqual(
            list((build.APP / "native").rglob("go.mod")),
            [build.APP / "native/go.mod"],
        )
        for value in files.values():
            self.assertNotIn(b"theupdateframework/", value)
        self.assertTrue(set(build.NATIVE) <= set(files))
        for leaf in build.NATIVE:
            key = "ai-dashboard/" + leaf
            self.assertEqual(build.LOCK[leaf], privacy_rules._REVIEWED[key][0])
            self.assertEqual(build.mode(leaf), 0o755)
        items, blocks = product.inputs(files)
        names = {k for k, _, _, _ in items}
        self.assertNotIn("app/appbase.py", names)
        self.assertNotIn("app/tests", names)
        self.assertIn("lab/ai_gateway/device_load.py", names)
        self.assertEqual(len(names), len(blocks))
        with mock.patch.object(
            product.legacy, "_ssh", side_effect=lambda _, cmd: cmd
        ):
            cmd, script = product._command(
                SimpleNamespace(), "campaign", "digest"
            )
        self.assertEqual(cmd[0], "unshare")
        for flag in ("--pid", "--net", "--mount", "--ipc", "--uts"):
            self.assertIn(flag, cmd)
        self.assertNotIn(b"apt-get install", script)
        self.assertIn(b"--no-new-privs", script)
        self.assertIn(b"--bounding-set=-all", script)

    def test_real_overlap_independent_of_short_stream_peak(self):
        files = {"main.py": b"sample"}
        pair = [sample(files, "Go+")]
        windows = pair[0]["windows"]
        windows["load4"][0].update(concurrency=3, batches=[0, 6, 9, 0])
        build.qualify(files, pair)
        windows["overlap4"][2].update(concurrency=3, batches=[0, 6, 9, 0])
        with self.assertRaises(ValueError):
            build.qualify(files, pair)
        windows["overlap4"][2]["concurrency"] = 4
        with self.assertRaises(ValueError):
            build.qualify(files, pair)
        del windows["load4"]
        with self.assertRaises(ValueError):
            build.qualify(files, pair)

    def test_go_sources_remain_pinned(self):
        root = build.APP / "native"
        for name, required in (
            ("go.mod", ("relaykit v0.3.9", "packages/go v0.4.0")),
        ):
            content = (root / name).read_text()
            self.assertNotIn("replace ", content)
            for dependency in required:
                self.assertIn(dependency, content)
        self.assertNotIn("vendor", {p.name for p in root.rglob("*")})

    def test_product_samples_are_not_board_approval(self):
        import json
        from _tools.ai_gateway import host_report

        record = json.loads(host_report.DEST.read_bytes())
        summary = host_report.summarize(record)
        for arch in ("amd64", "armv7"):
            self.assertEqual(summary[arch]["matrix"]["checked"], 3240)
            self.assertEqual(
                summary[arch]["matrix"]["rejectedBeforeSend"], 1230
            )
            self.assertEqual(summary[arch]["http"]["count"], 1140)
            self.assertEqual(summary[arch]["standard"]["count"], 1140)
            for width in ("1", "2", "4"):
                self.assertGreater(
                    summary[arch]["resources"][width]["completed"], 0
                )
        with self.assertRaises(ValueError):
            build.qualify(build.runtime(), list(record["runs"].values()))
        record["runs"]["armv7"]["core"]["groups"][0]["rows"][0]["attempts"] = 2
        with self.assertRaises(ValueError):
            host_report.summarize(record)

    def test_extended_protocol_and_missing_samples(self):
        import json
        from _tools.ai_gateway import host_report

        path = host_report.DEST.with_name("protocol-v2.json")
        record = json.loads(path.read_bytes())
        result = host_report.summarize(record)
        for arch in ("amd64", "armv7"):
            self.assertEqual(
                result[arch]["matrix"],
                dict(checked=4290, rejectedBeforeSend=510),
            )
            self.assertEqual(result[arch]["http"]["count"], 3180)
            self.assertNotIn("resources", result[arch])
        rows = record["runs"]["amd64"]["core"]["groups"]
        feature = next(
            g
            for g in rows
            if g.get("case") == "tools-stream" and g["source"] != g["target"]
        )
        feature["rows"][0].update(status=422, attempts=0)
        with self.assertRaises(ValueError):
            host_report.summarize(record)
        with self.assertRaises(ValueError):
            build.qualify(build.runtime(), list(record["runs"].values()))

    def test_incomplete_extended_receipts(self):
        files = {"main.py": b"fixture"}
        for missing in (
            "refresh33",
            "refresh64",
            "chat-gemini-stream-tools",
            "xai-plain-image",
        ):
            info = sample(files, "Go")
            for field in ("cases", "timings"):
                del info[field][missing]
            with self.assertRaises(ValueError):
                build.verify_device(files, info)
        info = sample(files, "Go")
        row = info["windows"]["load4"][0]["closest"][0]
        row["client"] = row["last"]
        with self.assertRaises(ValueError):
            build.verify_device(files, info)


class DeviceTransportTest(unittest.TestCase):
    """Keep real transfer failures distinct from idle TLS shutdown."""

    def test_idle_read_after_success(self):
        import threading

        from _tools.ai_gateway import device_load, traffic

        handler = object.__new__(device_load.ModelHandler)
        lab = SimpleNamespace(lock=threading.Lock())
        handler.server = SimpleNamespace(lab=lab)

        def completed():
            handler.raw_requestline = b"POST / HTTP/1.1"
            handler.close_connection = False

        def interrupted():
            completed()
            raise BrokenPipeError()

        with mock.patch.object(
            traffic.Handler, "handle_one_request", side_effect=BrokenPipeError
        ):
            with self.assertRaises(BrokenPipeError):
                handler.handle_one_request()
        with mock.patch.object(
            traffic.Handler, "handle_one_request", side_effect=completed
        ):
            handler.handle_one_request()
        with mock.patch.object(
            traffic.Handler, "handle_one_request", side_effect=interrupted
        ):
            with self.assertRaises(BrokenPipeError):
                handler.handle_one_request()
        with mock.patch.object(
            traffic.Handler, "handle_one_request", side_effect=BrokenPipeError
        ):
            handler.handle_one_request()
        self.assertTrue(handler.close_connection)
        self.assertEqual(lab.idle_closes, 1)

    def test_only_device_soak_uses_four_hours(self):
        import asyncio

        from _tools.ai_gateway import device_load

        async def invoke():
            load = device_load.Mixed()
            ctl = SimpleNamespace(
                board=SimpleNamespace(
                    config={"revision": 0},
                    state={"health": {}, "gaps": 0},
                    command=None,
                ),
                work=mock.AsyncMock(),
                calls=set(),
                attach=mock.Mock(),
                detach=mock.Mock(),
                call=mock.AsyncMock(
                    side_effect=lambda cmd, device: (
                        {"batchId": len(cmd["names"])}
                        if cmd["op"] == "refresh"
                        else {
                            "waiting": 0,
                            "running": 0,
                            "total": cmd["batchId"],
                            "ok": cmd["batchId"],
                        }
                    )
                ),
            )
            lab = SimpleNamespace(
                fleet=SimpleNamespace(keys=list(range(8))), errors={}
            )
            windows = []

            async def observe(kind, duration, work):
                windows.append((kind, duration))
                if kind.startswith(("load", "overlap")):
                    load.peak = int(kind[-1])

            load.window = observe
            with (
                mock.patch.object(device_load, "report"),
                mock.patch.object(
                    device_load.asyncio, "to_thread", new=mock.AsyncMock()
                ),
            ):
                await load(lab, ctl, {})
            return windows

        expected = [(f"load{n}", 60) for n in (1, 2, 4) for _ in range(3)]
        expected.extend([("overlap4", 60)] * 3)
        self.assertEqual(asyncio.run(invoke()), expected + [("soak", 14400)])

    def test_client_time_and_vendor_witness_must_agree(self):
        from _tools.ai_gateway import product_lab, traffic

        call = traffic.Attempt("messages", 0, "load", 0, incremental=True)
        call.upstream.append((1, True))
        call.closed.set()
        call.sent = 2.0
        result = {"start": 1.0, "first": 1.9, "done": True, "issues": []}
        with mock.patch.object(product_lab.time, "monotonic", return_value=2.1):
            self.assertEqual(
                product_lab.verdict(result, call, True, "load"), [1100, 900]
            )
        for first in (None, 2.0, 2.018552):
            with self.assertRaisesRegex(ValueError, "late first content"):
                product_lab.verdict(
                    result | {"first": first}, call, True, "load"
                )
        for change in ({"issues": ["usage"]}, {"error": "EOFError"}):
            with self.assertRaises(ValueError):
                product_lab.verdict(result | change, call, True, "overlap")
        call.upstream.append((1, True))
        with self.assertRaisesRegex(ValueError, "incorrect upstream"):
            product_lab.verdict(result, call, True, "load")

    def test_separate_client_in_private_lab_only(self):
        items, _ = product.inputs({"main.py": b"sample"})
        paths = {row[0] for row in items}
        self.assertIn("lab/ai_gateway/device_client.py", paths)
        self.assertNotIn("app/ai_gateway/device_client.py", paths)
        self.assertFalse(
            any("device_client.py" in row for row in build.SOURCES)
        )
