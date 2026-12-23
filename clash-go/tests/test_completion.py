"""Isolated recovery, device tier and delayed completion regressions."""

import copy
import json
import secrets
import shlex
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import lab
from modules import codec, core, engine, network, system
from test_policy import source


class RuleLedgerTest(unittest.TestCase):
    """Exercise the real journal protocol against a disposable simulated chain."""

    def setUp(self):
        tag = "clash-go-" + secrets.token_hex(8)
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        self.journal = dict(entries=[], boot=boot, tag=tag)
        self.rows = []
        self.ops = [
            [
                network.FILTER,
                "filter",
                "INPUT",
                "-p",
                "tcp",
                "--dport",
                str(port),
                "-m",
                "comment",
                "--comment",
                tag,
                "-j",
                "DROP",
            ]
            for port in (18081, 18082)
        ]
        self.enterContext(
            mock.patch.object(network, "_run", side_effect=self.read)
        )
        self.enterContext(
            mock.patch.object(
                network, "present", side_effect=lambda op: op in self.rows
            )
        )
        self.enterContext(
            mock.patch.object(network, "_change", side_effect=self.change)
        )
        self.saved = []

    def read(self, *args):
        return "\n".join(shlex.join(["-A", *op[2:]]) for op in self.rows)

    def change(self, op, add):
        if add:
            self.rows.insert(0, op)
        else:
            self.rows.remove(op)

    def sync(self):
        self.saved.append(copy.deepcopy(self.journal))

    def test_duplicate_reorder_mismatch_and_foreign_prefix(self):
        network.apply(self.ops, self.journal, self.sync)
        self.assertEqual(
            [r["sequence"] for r in self.journal["entries"]], [1, 2]
        )
        owned = self.rows.copy()
        foreign = self.ops[0].copy()
        foreign[foreign.index("--comment") + 1] = "other"
        for bad in (
            list(reversed(owned)),
            owned * 2,
            [foreign, *owned],
            owned[:1],
        ):
            self.rows = bad.copy()
            with self.assertRaises(ValueError):
                network.undo(self.journal, self.sync)
            self.assertEqual(self.rows, bad)
            self.assertEqual(len(self.journal["entries"]), 2)
        self.rows = owned + [foreign]
        network.retain(self.journal, self.ops[:1], self.sync)
        self.assertEqual(self.rows, [self.ops[0], foreign])
        network.undo(self.journal, self.sync)
        self.assertEqual(self.rows, [foreign])

    def test_interrupted_writes_and_legacy(self):
        network.apply(self.ops, self.journal, self.sync)
        prepared = self.saved[-2]
        self.assertEqual(prepared["entries"][-1]["phase"], "prepared")
        for installed in (1, 2):
            self.rows = list(reversed(self.ops[:installed]))
            network.undo(copy.deepcopy(prepared), self.sync)
            self.assertEqual(self.rows, [])
        self.rows = list(reversed(self.ops))
        legacy = copy.deepcopy(self.journal)
        for record in legacy["entries"]:
            del record["owner"], record["sequence"]
        network.audit_rules(legacy)
        network.undo(self.journal, self.sync)
        retiring = next(
            j
            for j in self.saved
            if j["entries"] and j["entries"][-1]["phase"] == "retiring"
        )
        self.rows = self.ops[:1]
        network.undo(retiring, self.sync)
        self.assertFalse(self.rows)
        network.undo(legacy, self.sync)
        self.assertFalse(legacy["entries"])

    def test_foreign_tag_and_reboot_stop_removal(self):
        network.apply(self.ops, self.journal, self.sync)
        for key in ("boot", "tag"):
            with self.assertRaises(ValueError):
                network.undo(self.journal | {key: "changed"}, self.sync)
        self.assertEqual(len(self.rows), 2)
        self.rows.clear()
        network.undo(self.journal | {"boot": "changed"}, self.sync)
        self.assertFalse(self.journal["entries"])


class TrialTest(unittest.TestCase):
    def test_all_probe_captions_have_offline_glyphs(self):
        from modules import glyphs

        text = glyphs.Text()
        self.addCleanup(text.close)
        text.faces.clear()
        labels = (
            "探测 0/1 增强版待验",
            "有新版 v1.19.36",
            "暂停定时检查",
            "确认下载并安装",
            "v1.19.36 armhf",
            "基础版串行",
            "内存不足暂停",
            "机型待核实",
            "已核验网络项 8",
            "暂停自动选线 10 分钟",
        )
        for label in labels:
            with self.subTest(label=label):
                self.assertTrue(all(text._get(c) for c in label))

    def test_trial_reads_only_its_own_timer_identity(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        directory = Path(root.name)
        (directory / "policy.json").write_text(json.dumps({}))
        wifi = mock.Mock()
        wifi.prepare.return_value = {"old": "original", "id": "test"}
        wifi.verify.return_value = {}
        wifi.connect.return_value = {}
        ctl = mock.Mock(return_value=secrets.token_hex(16))
        with (
            mock.patch.object(system, "_ctl", ctl),
            mock.patch.object(system, "ADMIN", directory),
            mock.patch.object(system, "PENDING", directory / "pending"),
            mock.patch.object(system, "_seal"),
            mock.patch.object(system, "_lib", return_value=wifi),
            mock.patch.object(system, "_control_return"),
            mock.patch.object(system, "_arm_rollback"),
        ):
            result = system._wifi("trial", {"target": {}})
        self.assertEqual(result["remaining"], 60)
        ctl.assert_called_once_with(
            "show",
            "clash-go-wifi-rollback.timer",
            "-p",
            "InvocationID",
            "--value",
        )

    def test_resource_profile_is_not_a_release_approval(self):
        for model, memory, checked, expected in (
            (b"NanoKVM-Go", 349436, False, (1, "unverified")),
            (b"NanoKVM-Go", 349436, True, (2, "")),
            (b"NanoKVM-Go", 230000, True, (1, "base")),
            (b"test", 349436, True, (1, "unknown")),
        ):
            with (
                mock.patch.object(Path, "read_bytes", return_value=model),
                mock.patch.object(
                    Path, "read_text", return_value=f"MemTotal: {memory} kB"
                ),
                mock.patch.object(core, "PARALLEL_VERIFIED", checked),
            ):
                self.assertEqual(core.probe_profile(), expected)


class ProbeTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from modules import server

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        fixture = lab.Lab(Path(folder.name))
        self.addCleanup(fixture.close)
        self.enterContext(
            mock.patch.object(core, "pressure", return_value=False)
        )
        self.ctrl = mock.Mock()
        self.app = engine.Engine(fixture.vault, self.ctrl, fixture.operations)
        args = dict(name="lab", body=source()["body"], baseRevision=0)
        proposal = self.app.action("sources/import", args, "lab")
        self.app.apply(proposal["planId"], proposal, "lab")
        self.group = self.app.groups()["items"][0]["id"]
        self.members = self.app.groups()["items"][0]["members"]
        self.app.policy["schedules"][self.group] = {
            "budget": 2,
            "interval": 300,
            "kind": "url-test",
            "tolerance": 0,
            "target": "https://example.invalid/",
        }
        self.app.live = {
            self.group: dict(now=self.members[0], members=self.members.copy())
        }
        self.ctrl.current.return_value = self.members[0]
        self.manager = server.Manager(
            self.app, dict(address=network.LOCAL), "lab"
        )
        self.addCleanup(self.manager.pool.shutdown)

    async def test_parallel_order_budget_and_two_rounds(self):
        self.app.probes.limit = 2
        barrier = threading.Barrier(2, timeout=4)

        def delay(node, target):
            barrier.wait()
            return 20 if node == self.members[0] else 10

        self.ctrl.delay.side_effect = delay
        for _ in range(2):
            job = await self.manager.call(self.app.maintain, 1)
            self.assertIsNone(await self.manager.call(self.app.maintain, 2))
            await self.manager.measure_delays(job)
            self.app.hold.clear()
        self.ctrl.select.assert_called_once_with(self.group, self.members[1])
        self.assertEqual(self.ctrl.delay.call_count, 4)
        state = self.app.status()["delayProbes"]
        self.assertEqual((state["active"], state["peak"]), (0, 2))

    async def test_cancel_and_stale_do_not_commit(self):
        self.app.probes.limit = 2
        job = self.app.reserve_delays()
        self.app.action(
            "probes/cancel", {"baseRevision": self.app.state["revision"]}, "lab"
        )
        self.app.finish_delays(job, [10, 20])
        self.assertFalse(self.app.cache)
        job = self.app.reserve_delays()
        self.app.state["revision"] += 1
        self.app.finish_delays(job, [10, 20])
        self.assertFalse(self.app.cache)
        self.ctrl.select.assert_not_called()
        with mock.patch.object(core, "pressure", return_value=True):
            self.assertIsNone(self.app.maintain(1))
            self.assertEqual(self.app.status()["delayProbes"]["limit"], 0)
            with self.assertRaises(codec.Rejected):
                self.app.action(
                    "probes/run",
                    {"baseRevision": self.app.state["revision"]},
                    "lab",
                )

    async def test_serial_failure_and_changed_members(self):
        self.app.probes.limit = 1
        self.ctrl.delay.side_effect = OSError()
        for _ in range(2):
            await self.manager.measure_delays(self.app.reserve_delays())
        self.assertEqual(self.app.probes.state()["peak"], 1)
        self.assertFalse(self.app.cache)
        self.app.hold.clear()
        self.app.live[self.group]["members"].reverse()
        self.assertIsNone(self.app.reserve_delays())
        self.ctrl.select.assert_not_called()

    async def test_operator_wins_against_late_batch(self):
        app = self.app
        app.probes.limit = 2
        job = app.reserve_delays()
        args = {
            "baseRevision": app.state["revision"],
            "member": self.members[1],
        }
        with self.assertRaises(codec.Rejected):
            app.select(self.group, args)
        app.action("groups/" + self.group + "/select", args, "screen")
        app.finish_delays(job, [20, 100])
        self.assertFalse(app.cache)
        self.assertIsNone(app.reserve_delays())
        self.ctrl.select.assert_called_once_with(self.group, self.members[1])
        self.assertTrue(app.hold[self.group] > 0)
