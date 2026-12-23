"""Synthetic Linux snapshots for read-only, per-application uninstall checks."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _shared import storage
from _tools import uninstall_audit as audit


class AuditTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def process(self, number, app):
        task = self.root / "proc" / str(number)
        (task / "fd").mkdir(parents=True)
        (task / "stat").write_text("123 (worker name) S " + "0 " * 18 + "678 0")
        (task / "maps").touch()
        (task / "cmdline").write_bytes(b"python3\0-B\0main.py\0")
        (task / "cgroup").write_text("0" + "::/system.slice/kvmcomm.service\n")
        (task / "cwd").symlink_to("/kvmcomm/apps/" + app + " (deleted)")
        (task / "fd/1").symlink_to("/dev/fb0")
        return task

    def test_launcher_cwd_deleted_font_and_devices(self):
        task = self.process(11, "clash-go")
        self.process(12, "clash-go-extra")
        (task / "maps").write_text(
            f"1-2 r-xp 01 {0:02d}:{0:02d} 0 /kvmcomm/apps/clash-go/font (deleted)\n"
        )
        (task / "fd/2").symlink_to("/dev/input/event0")
        (task / "fd/3").symlink_to("socket:[101]")
        (task / "fd/4").symlink_to("/kvmcomm/apps/clash-go/main.py (deleted)")
        refs, ids, sockets = audit.processes("clash-go", self.root / "proc")
        self.assertEqual(ids, {("11", "678")})
        self.assertEqual(sockets, {"101"})
        self.assertEqual(
            refs,
            dict(
                appProcesses=1,
                framebuffer=1,
                input=1,
                openFiles=1,
                mappings=1,
                cwd=1,
            ),
        )
        other, _, _ = audit.processes("monitor-go", self.root / "proc")
        self.assertEqual(other, {"appProcesses": 0})

    def test_cgroup_instances_and_absolute_script_only(self):
        task = self.process(1, "other")
        (task / "cgroup").write_text(
            f"{0}::/system.slice/clash-go-ops@{7}.service\n"
        )
        (task / "cmdline").write_bytes(
            b"python3\0-B\0/kvmcomm/apps/voice-record/main.py\0"
        )
        (task / "fd/8").symlink_to("/dev/snd/pcm")
        with self.subTest("instance"):
            self.assertEqual(
                audit.processes("clash-go", self.root / "proc")[0]["cgroups"], 1
            )
        refs, _, _ = audit.processes("voice-record", self.root / "proc")
        self.assertEqual(refs["entry"], 1)
        self.assertEqual(refs["snd"], 1)
        self.assertFalse(
            audit._unit_match("dice-go-other.service", audit._units("dice-go"))
        )

    def test_unreadable_process_is_not_zero(self):
        task = self.process(1, "other")
        (task / "maps").unlink()
        _, _, missing = audit._sample("voice-record", lambda *a: "", self.root)
        self.assertIn("processesAndSockets", missing)

    def test_implicit_template_slices_without_tasks_or_unit_files(self):
        name = r"system-dice\x2dgo\x2dweb\x2dport.slice"
        self.assertIn(name, audit._units("dice-go"))
        self.assertNotIn(name, audit._units("monitor-go"))
        for stem in ("ops", "core"):
            self.assertIn(
                rf"system-clash\x2dgo\x2d{stem}.slice",
                audit._units("clash-go"),
            )
        unrelated = r"system-dice\x2dgo\x2dweb\x2dport\x2dother.slice"
        rows = "".join(
            f"{n} loaded active active\n"
            for n in (name, unrelated, "system.slice")
        )
        self.assertEqual(
            audit._loaded("dice-go", lambda *args: rows),
            {"loadedUnits": 1, "loadedSlices": 1},
        )
        parent = self.root / "sys/fs/cgroup/system.slice"
        (parent / unrelated).mkdir(parents=True)
        (self.root / "proc/self").mkdir(parents=True)
        (self.root / "proc/self/mountinfo").touch()
        self.assertFalse(+audit._files("dice-go", self.root))
        (parent / name).mkdir()
        self.assertEqual(
            +audit._files("dice-go", self.root), {"sliceCgroups": 1}
        )
        task = self.process(1, "other")
        (task / "cgroup").write_text(f"{0}::/system.slice/{name}\n")
        self.assertEqual(
            audit.processes("dice-go", self.root / "proc")[0]["cgroups"], 1
        )

    def test_hidden_directories_aliases_failed_units_and_mounts(self):
        folder = self.root / "etc/systemd/system"
        folder.mkdir(parents=True)
        (folder / "alias.service").symlink_to("../dice-go.service")
        (folder / "dice-go-extra.service").touch()
        (self.root / "home/.dice-go.retiring").mkdir(parents=True)
        (self.root / "proc/self").mkdir(parents=True)
        (self.root / "proc/self/mountinfo").write_text(
            "1 2 3:4 / /var/lib/private/dice-go rw\n"
        )
        data = audit._files("dice-go", self.root)
        self.assertEqual(data["parked"], 1)
        self.assertEqual(data["mounts"], 1)
        self.assertEqual(data["aliases"], 1)
        self.assertEqual(data["unitFiles"], 0)
        refs = audit._loaded(
            "dice-go",
            lambda *a: f"dice-go-web-port@{1}.service loaded failed failed\n",
        )
        self.assertEqual(refs["failedUnits"], 1)

    def test_explicit_retention_and_unknown_objects(self):
        base = self.root / "home/pet-go"
        base.mkdir(mode=0o700, parents=True)
        (base / "history").mkdir(mode=0o700)
        (base / "admin").mkdir(mode=0o700)
        os.setxattr(base, "user.nanokvm.appId", b"io.github.jackzhoumh.pet_go")
        storage.write(base / "history/home.sqlite", b"synthetic")
        self.assertFalse(audit._retained("pet-go", base, True)["allowed"])
        storage.write(base / "admin/memory.key", os.urandom(32))
        result = audit._retained("pet-go", base, True)
        self.assertTrue(result["allowed"])
        self.assertNotIn("synthetic", json.dumps(result))
        storage.write(base / "history/unlisted", b"foreign")
        self.assertFalse(audit._retained("pet-go", base, True)["allowed"])
        self.assertEqual((base / "history/unlisted").read_bytes(), b"foreign")

    def snapshot(self):
        return {
            "system": {
                "iptables": "a",
                "iptablesPolicy": "b",
                "listeners-udp": "c",
            },
            "apps": {
                "monitor-go": {
                    "unverified": [],
                    "warningCounts": {},
                    "stableProcesses": 0,
                    "remainingResources": {},
                    "retained": {
                        "present": False,
                        "allowed": True,
                        "products": "",
                        "config": False,
                    },
                }
            },
        }

    def test_counter_only_and_independent_decisions(self):
        from _tools import clash_acceptance

        before = self.snapshot()
        expected = {k: "old" for k, _ in clash_acceptance._observations()}
        expected.update(iptablesPolicy="v4", ip6tablesPolicy="v6")
        before["system"] = expected
        after = self.snapshot()
        after["system"] = dict(expected, iptables="new", ip6tables="new")
        report = audit.compare(after, before, before, False)
        self.assertTrue(audit.passed(report))
        self.assertEqual(report["apps"]["monitor-go"]["status"], "unverified")
        self.assertEqual(
            report["systemPolicy"]["counterOnly"], ["ip6tables", "iptables"]
        )
        for key in (
            "iptablesPolicy",
            "ip6tablesPolicy",
            "listeners-udp",
            "packages",
            "routes",
            "systemFile0",
        ):
            bad = dict(after, system=after["system"] | {key: "different"})
            self.assertFalse(
                audit.passed(audit.compare(bad, before, before, False))
            )
        after["apps"]["monitor-go"]["remainingResources"]["mapping"] = 1
        self.assertFalse(
            audit.passed(audit.compare(after, before, before, False))
        )
        self.assertEqual(
            audit.policy_result({"iptables": "same"})["status"], "unverified"
        )

    def test_no_inference_from_software_absence(self):
        after = self.snapshot()
        base = self.snapshot()
        prior = self.snapshot()
        row = after["apps"]["monitor-go"]

        def report():
            return audit.compare(after, base, prior, False)["apps"][
                "monitor-go"
            ]

        self.assertEqual(report()["status"], "clean")
        row["warningCounts"]["timeout"] = 1
        self.assertEqual(report()["status"], "warning")
        after["system"]["iptables"] = "changed"
        result = audit.compare(after, base, prior, False)
        self.assertTrue(report()["softwareRemoved"])
        self.assertEqual(report()["status"], "unverified")
        self.assertEqual(result["systemComparison"]["iptablesPolicy"], "same")
        self.assertEqual(result["systemComparison"]["iptables"], "changed")
        prior["apps"]["monitor-go"]["retained"]["products"] = "missing"
        self.assertEqual(report()["status"], "retentionConflict")
        row["remainingResources"] = {"cwd": 1}
        self.assertFalse(report()["softwareRemoved"])
        self.assertEqual(report()["status"], "residue")
        self.assertNotIn("missing", json.dumps(report()))

    def test_missing_preserved_settings_and_rotation_of_warning_log(self):
        prior = self.snapshot()
        after = self.snapshot()
        base = self.snapshot()
        prior["apps"]["monitor-go"]["retained"]["configItems"] = [
            "schedule",
            "port",
        ]

        def check(purge):
            return audit.compare(after, base, prior, purge)["apps"][
                "monitor-go"
            ]

        self.assertFalse(check(False)["retentionVerified"])
        self.assertTrue(check(True)["retentionVerified"])
        base["apps"]["monitor-go"]["warningCounts"] = {"timeout": 1}
        self.assertIn("stopHistory", check(True)["unverified"])

    def test_retired_web_port_job_is_still_reported(self):
        lines = [
            json.dumps({"UNIT": unit, "UNIT_RESULT": "exit-code"})
            for unit in (
                f"voice-record-web-port@{1}.service",
                f"voice-record-extra-web-port@{2}.service",
                f"monitor-go-web-port@{3}.service",
                "voice-record.service",
                "voice-record-web-port@.service",
            )
        ]
        with mock.patch.object(audit.subprocess, "run") as run:
            run.return_value = mock.Mock(
                returncode=0, stdout="\n".join(lines).encode(), stderr=b""
            )
            result = audit._instance_failures("voice-record")
            self.assertEqual(result, {"webPortExitCode": 1})
            self.assertIn("_PID=1", run.call_args.args[0])
            self.assertNotIn("@", json.dumps(result))

    def test_failed_history_query_cannot_be_a_clean_stop(self):
        with mock.patch.object(audit.subprocess, "run") as run:
            run.return_value = mock.Mock(
                returncode=1, stdout=b"", stderr=b"error"
            )
            with self.assertRaises(ValueError):
                audit._instance_failures("voice-record")

    def test_pid_reuse_requires_another_scan(self):
        with (
            mock.patch.object(
                audit,
                "_sample",
                side_effect=[
                    (audit.Counter(), {("8", "1")}, []),
                    (audit.Counter(), {("8", "2")}, []),
                ],
            ),
            mock.patch.object(audit.time, "sleep") as sleep,
            mock.patch.object(audit, "_observations", return_value=({}, {})),
            mock.patch.object(audit, "_warning_counts", return_value={}),
            mock.patch.object(audit, "_retained", return_value={}),
        ):
            row = audit.collect(["dice-go"], mock.Mock(), False)["apps"][
                "dice-go"
            ]
            sleep.assert_called_once_with(2)
            self.assertEqual(row["stableProcesses"], 0)
            self.assertIn("unstable", row["unverified"])
