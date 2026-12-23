"""Offline checks of shared dependency review, receipt and metadata rules."""

import importlib.metadata
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _shared import apt, dependencies, setup, storage


class AptTest(unittest.TestCase):
    """Uses synthetic candidate data without calling a package manager."""

    def setUp(self):
        self.enterContext(mock.patch.object(Path, "glob", return_value=["idx"]))
        self.commands = []
        self.policy = "Candidate: 1"
        self.rows = "Inst sample (1 repo)"
        self.body = (
            "Architecture: armhf\nVersion: 1\nSize: 23\nInstalled-Size: 7\n"
            "SHA256: " + "b" * 64
        )

    def execute(self, *args):
        self.commands.append(args)
        for key, value in (
            ("--audit", ""),
            ("--print-architecture", "armhf"),
            ("policy", self.policy),
            ("show", self.body),
            ("-s", self.rows),
        ):
            if key in args:
                return value
        self.fail("unexpected command")

    def plan(self):
        return apt.plan(
            {"installed": {}, "abi": "abi"},
            ["sample"],
            {"sample": ("sample", "sample")},
            (),
            self.execute,
            "demo",
        )

    def test_queries_are_local_to_each_review(self):
        first = self.plan()
        self.assertEqual(first["download"], 23)
        self.policy += "\nupdated index"
        second = self.plan()
        self.assertEqual(sum("policy" in cmd for cmd in self.commands), 2)
        with self.assertRaisesRegex(apt.Blocked, "changed"):
            apt.apply(second, apt.fingerprint(first), self.execute, mock.Mock())

    def test_invalid_simulations(self):
        for rows in (
            "Inst sample (1 )",
            "Inst sample (1 [armhf])",
            "Inst sample:arm64 (1 repo)",
            "Inst sample (1 repo)\nInst sample:armhf (1 repo)",
            "Inst sample (1 repo)\nPurg other",
        ):
            self.rows = rows
            with self.subTest(rows=rows), self.assertRaises(apt.Blocked):
                self.plan()

    def test_invalid_metadata(self):
        original = self.body
        for key, replacement in (
            ("23", "invalid"),
            ("23", "-1"),
            ("23", "0"),
            ("23", "23\nSize: 23"),
            ("armhf", "arm64"),
            ("SHA256", "SHA1"),
        ):
            self.body = original.replace(key, replacement)
            with (
                self.subTest(value=replacement),
                self.assertRaisesRegex(apt.Blocked, "unknown"),
            ):
                self.plan()

    def test_single_distribution_lookup_and_shadow(self):
        provider = mock.Mock(version="1")
        provider.locate_file.return_value = Path("/usr/lib")
        with (
            mock.patch.object(
                importlib.metadata,
                "distribution",
                return_value=provider,
            ) as lookup,
            mock.patch.object(
                dependencies.importlib.util,
                "find_spec",
                return_value=mock.Mock(origin=str(Path.cwd() / "sample.py")),
            ),
        ):
            found = dependencies.inventory({"sample": ("dist", "pkg")})
        lookup.assert_called_once_with("dist")
        self.assertEqual(found["sample"]["problem"], "shadow")
        self.assertNotIn(str(Path.cwd()), json.dumps(found))


class ReceiptTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "receipt"
        self.old = {"appId": "demo", "stage": "review", "approval": "a" * 64}
        storage.write(self.path, self.old)

    def test_private_receipt_only(self):
        link = self.path.with_name("link")
        os.link(self.path, link)
        with self.assertRaisesRegex(apt.Blocked, "unavailable"):
            setup.read(self.path, "demo")
        link.unlink()
        self.path.chmod(0o644)
        with self.assertRaises(apt.Blocked):
            setup.read(self.path, "demo")
        for raw in (b"null", b"[]", b"{", b'{"appId":"other"}'):
            storage.write(self.path, raw)
            with self.assertRaisesRegex(apt.Blocked, "unavailable"):
                setup.read(self.path, "demo")

    def test_migration_discards_only_the_old_grant(self):
        self.old["lastInstall"] = {"digest": "b" * 64}
        storage.write(self.path, self.old)
        result = json.loads(setup.migrated(self.path, "demo"))
        self.assertEqual(result["lastInstall"], self.old["lastInstall"])
        self.assertEqual(result["stage"], "waiting")
        self.assertNotIn("approval", result)

    def test_changed_application_cannot_apply(self):
        snap = {"abi": "abi"}
        plan = {"appId": "other", "snapshot": apt.fingerprint(snap)}
        self.old.update(
            plan=plan, digest=apt.fingerprint(plan), snapshot=plan["snapshot"]
        )
        storage.write(self.path, self.old)
        job = setup.Receipt(
            self.path, "demo", ("apply",), lambda: snap, mock.Mock()
        )
        with (
            mock.patch.object(job, "_finish", return_value=False),
            mock.patch.object(job, "_install") as install,
        ):
            job.run("apply", self.old["approval"])
        install.assert_not_called()
        self.assertEqual(setup.read(self.path, "demo")["reason"], "changed")
