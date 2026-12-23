"""Check the developer-only OEM handoff without contacting any device."""

import argparse
import io
import json
import socket
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from _tools import dashboard_evidence as evidence
from _tools import build_ai_dashboard as build
from _tools import dashboard_field as field
from _tools.tests.test_dashboard_product import sample


def _functional(files, tier="Go+"):
    data = sample(files, tier)
    data["scope"] = "functional"
    data["cases"] = dict.fromkeys(data["cases"], 1)
    data["timings"] = {k: v[:1] for k, v in data["timings"].items()}
    for name in ("baseline", "soak"):
        del data["windows"][name]
    for periods in data["windows"].values():
        for row in periods:
            row.update(duration=0.1, samples=2, trend=row["trend"][:1])
    return data


class FieldTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.args = argparse.Namespace(
            socket=self.root / "control",
            target="fixture",
            output=self.root / "new",
        )
        sock = self.enterContext(socket.socket(socket.AF_UNIX))
        sock.bind(str(self.args.socket))
        self.files = {"app.json": b"{}", "main.py": b"fixture"}
        for name in ("runtime", "candidate"):
            self.enterContext(
                mock.patch.object(build, name, return_value=self.files)
            )
        self.enterContext(mock.patch.object(field.acceptance, "preflight"))
        self.collect = self.enterContext(
            mock.patch.object(field.product, "collect")
        )
        # Tests use a dummy byte string and never encode a functional ZIP.
        self.archive = self.enterContext(
            mock.patch.object(build, "checked_archive", return_value=b"fixture")
        )

    def test_no_release_and_no_stale_receipts(self):
        first, second = _functional(self.files), _functional(self.files)
        with self.assertRaises(TypeError):
            build.build(self.files, [first])
        self.archive.assert_not_called()
        self.collect.side_effect = [first, second]
        result = dict(complete=True, archive=build.sha(b"fixture"))
        with (
            mock.patch.object(
                field.acceptance, "inspect_members", return_value=result
            ),
            mock.patch.object(field, "_readback", return_value=self.files),
            field.temporary_install(self.args) as (path, digest),
        ):
            self.assertEqual(path.name, build.NAME)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(digest, build.sha(path.read_bytes()))
        self.assertFalse(path.exists())
        self.assertEqual(self.collect.call_count, 2)
        for call in self.collect.call_args_list:
            self.assertTrue(call.args[0].functional_only)
        record = json.loads((self.args.output / "replay.json").read_bytes())
        self.assertFalse(record["release"])
        with self.assertRaises(ValueError):
            evidence.verify_legacy(self.files, [record])
        with self.assertRaises(FileExistsError):
            with field.temporary_install(self.args):
                self.fail()

    def test_bad_device_or_missing_case_never_encodes(self):
        for i, update in enumerate(
            ({"device": "Go"}, {"cases": {}}, {"environment": "host"})
        ):
            self.args.output = self.root / str(i)
            self.collect.return_value = _functional(self.files) | update
            with self.assertRaises(ValueError):
                with field.temporary_install(self.args):
                    self.fail()
        self.archive.assert_not_called()

    def test_interrupt_or_changed_archive_always_cleans_up(self):
        self.collect.return_value = _functional(self.files)
        with self.assertRaises(KeyboardInterrupt):
            with field.temporary_install(self.args) as (path, _):
                raise KeyboardInterrupt
        self.assertFalse(path.exists())
        self.args.output = self.root / "next"
        with self.assertRaises(ValueError):
            with field.temporary_install(self.args) as (path, _):
                path.write_bytes(b"changed")
        self.assertFalse(path.exists())
        self.assertFalse((self.args.output / "replay.json").exists())

    def test_refuse_repo_output_or_replaced_socket(self):
        self.args.output = build.ROOT / "dist"
        with self.assertRaises(ValueError):
            with field.temporary_install(self.args):
                self.fail()
        self.collect.assert_not_called()
        self.args.output = self.root / "private"
        self.collect.return_value = _functional(self.files)
        with mock.patch.object(field, "_connection", side_effect=[1, 2]):
            with self.assertRaises(ValueError):
                with field.temporary_install(self.args):
                    self.fail()
        self.archive.assert_not_called()

    def test_device_stream_only_contains_whitelisted_programs(self):
        app = self.root / "kvmcomm/apps/ai-dashboard"
        app.mkdir(parents=True)
        manifest = app / "app.json"
        source = app / "main.py"
        manifest.write_bytes(b"{ }")
        source.write_bytes(self.files["main.py"])
        rows = []
        for leaf, data in self.files.items():
            (app / leaf).chmod(0o644)
            rows.append([leaf, 0o644, len(data), build.sha(data)])
        stdout = SimpleNamespace(buffer=io.BytesIO())
        with mock.patch.object(field.device.sys, "stdout", stdout):
            field.device.dashboard_readback(rows, {}, self.root)
            self.assertEqual(stdout.buffer.getvalue(), b"fixture")
            for raw in (b'{"n":1,"n":1}', b'{"extra":true}'):
                manifest.write_bytes(raw)
                with self.assertRaises(ValueError):
                    field.device.dashboard_readback(rows, {}, self.root)
            manifest.write_bytes(b"{}")
            source.write_bytes(b"corrupt")
            with self.assertRaises(ValueError):
                field.device.dashboard_readback(rows, {}, self.root)
            source.unlink()
            source.symlink_to(manifest)
            with self.assertRaises(ValueError):
                field.device.dashboard_readback(rows, {}, self.root)

    def test_readback_rejects_missing_modified_or_extra_output(self):
        with mock.patch.object(field.subprocess, "check_output") as read:
            read.return_value = b"fixture"
            self.assertEqual(field._readback(self.args, self.files), self.files)
            for read.return_value in (b"", b"changed", b"fixture!"):
                with self.assertRaises(ValueError):
                    field._readback(self.args, self.files)


class RecoveryTest(unittest.TestCase):
    def test_changed_snapshot_records_categories_only(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        args = argparse.Namespace(
            output=directory / "run.json", device="Go+", functional_only=False, section="soak"
        )
        self.enterContext(mock.patch.object(build, "checked_archive", return_value=b"z"))
        product = field.product
        before = {"arch": "armv7l", "codec": ["h264"], "listeners": "old"}
        after = before | {"listeners": "new", "unknown": "private"}
        process = mock.MagicMock()
        process.__enter__.return_value = process
        process.stdout = [b'{"aborted":"original service lost"}\n']
        with (
            mock.patch.object(product, "_probe", side_effect=[before, after]),
            mock.patch.object(product, "_command", return_value=([], b"")),
            mock.patch.object(product, "inputs", return_value=([], [])),
            mock.patch.object(product.subprocess, "Popen", return_value=process),
            self.assertRaisesRegex(RuntimeError, "设备前后快照不一致"),
        ):
            product.collect(args, {"main.py": b"fixture"})
        self.assertFalse(args.output.exists())
        lines = args.output.with_suffix(".jsonl").read_text().splitlines()
        self.assertEqual(
            json.loads(lines[-1]),
            {"recovery": "changed", "fields": ["listeners"]},
        )

    def test_lost_master_preserves_interruption_without_a_receipt(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        args = argparse.Namespace(
            output=root / "result.json", device="Go+", functional_only=True
        )
        self.enterContext(mock.patch.object(build, "checked_archive", return_value=b"z"))
        product = field.product
        process = mock.MagicMock()
        process.__enter__.return_value = process
        process.stdout = [b'{"verified":"fixture"}\n']
        process.wait.return_value = 255
        with (
            mock.patch.object(
                product,
                "_probe",
                side_effect=[
                    {"arch": "armv7l", "codec": ["h264", 1280, 720]},
                    FileNotFoundError(),
                ],
            ),
            mock.patch.object(product, "_command", return_value=([], b"")),
            mock.patch.object(product, "inputs", return_value=([], [])),
            mock.patch.object(
                product.subprocess, "Popen", return_value=process
            ),
            self.assertRaisesRegex(RuntimeError, "恢复状态待复核"),
        ):
            product.collect(args, {"main.py": b"fixture"})
        self.assertFalse(args.output.exists())
        events = args.output.with_suffix(".jsonl").read_text().splitlines()
        self.assertEqual(json.loads(events[-1]), {"recovery": "unverified"})
