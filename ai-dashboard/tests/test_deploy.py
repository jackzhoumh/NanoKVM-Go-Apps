"""Deployment gate and independent filesystem ownership regressions."""

import os
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dashboard import install, store
from shared import cleanup, webport
from test_dashboard import change, populate

from _tools import build_ai_dashboard


class DeployTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runtime = build_ai_dashboard.runtime()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.addCleanup(os.umask, os.umask(0o022))
        for name in (
            "home",
            "var/lib",
            "etc/systemd/system/multi-user.target.wants",
            "kvmapp/server/web",
            "kvmcomm/apps",
        ):
            (self.root / name).mkdir(parents=True)
        self.web = self.root / "kvmapp/server/web"
        self.index = self.web / "index.html"
        self.index.write_bytes(b"stock")
        self.deploy = install.Deployment(self.root, mock.Mock())
        for leaf, raw in self.runtime.items():
            path = self.deploy.app / leaf
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)

    def test_no_shortcut_and_credentials_retained(self):
        d = self.deploy
        d.install()
        d.verify()
        d.install()
        self.assertEqual(list(self.web.iterdir()), [self.index])
        self.assertNotIn("ai-dashboard", webport.ROUTES)
        self.assertEqual(webport.identity("ai-dashboard"), install.PACKAGE)
        self.assertEqual(webport.preference(d.layout)["preferredPort"], 19373)
        material = (d.root / install.MEMORY).read_bytes()
        board = store.Board(d.layout.data, d.output.data, material)
        populate(board)
        d.remove()
        d.install()
        d.verify()
        self.assertEqual((d.root / install.MEMORY).read_bytes(), material)
        restored = store.Board(d.layout.data, d.output.data, material)
        self.assertEqual(len(restored.config["accounts"]), 3)
        self.assertFalse(restored.config["priceAutoUpdate"])
        self.assertFalse(restored.config["priceSlots"])
        self.assertFalse(restored.config["grants"])
        self.assertFalse(restored.config["externalEnabled"])
        d.remove(purge=True)
        self.assertFalse(d.layout.base.exists())
        self.assertEqual(self.index.read_bytes(), b"stock")

    def test_full_account_retention_uses_same_limit(self):
        d = self.deploy
        d.install()
        key = (d.root / install.MEMORY).read_bytes()
        b = store.Board(d.layout.data, d.output.data, key)
        for i in range(64):
            change(
                b,
                "account",
                name=str(i),
                model="o3",
                target="responses",
                scope=str(i),
                call=secrets.token_hex(128),
                billing=secrets.token_hex(128),
                project=secrets.token_hex(10),
            )
        self.assertGreater(b.path.stat().st_size, 65536)
        d.remove()
        d.install()
        restored = store.Board(d.layout.data, d.output.data, key)
        self.assertEqual(len(restored.config["accounts"]), 64)
        self.assertFalse(restored.config["externalEnabled"])
        self.assertEqual(restored.config["accounts"], b.config["accounts"])

    def test_upgrade_retires_only_known_legacy_components(self):
        d = self.deploy
        d.install()
        folder = d.layout.data / "components"
        folder.mkdir(mode=0o700)
        slot = folder / "a"
        slot.mkdir(mode=0o700)
        legacy = slot / "relay"
        legacy.write_bytes(b"unused")
        legacy.chmod(0o700)
        foreign = folder / "foreign"
        foreign.touch()
        (d.app / "main.py").write_bytes(b"# simulated update")
        with self.assertRaises((ValueError, cleanup.Conflict)):
            d.install()
        self.assertTrue(foreign.exists())
        self.assertTrue(legacy.exists())
        foreign.unlink()
        d.install()
        self.assertFalse(folder.exists())
        d.verify()
        prices = d.layout.data / "prices"
        prices.mkdir(mode=0o700)
        path = prices / "a.json"
        path.write_bytes(b"[]")
        path.chmod(0o600)
        d.remove()
        self.assertFalse(prices.exists())

    def test_unrecognized_data_blocks_removal(self):
        d = self.deploy
        d.install()
        item = d.layout.data / "foreign"
        item.touch()
        with self.assertRaises(cleanup.Conflict):
            d.remove()
        self.assertTrue(item.exists())

    def test_no_archive_without_valid_device_evidence(self):
        with mock.patch("zipfile.ZipFile") as archive:
            for rows in (
                [],
                [{"device": "Go"}],
                [{"device": "Go", "run": "a"}, {"device": "Go+", "run": "b"}],
            ):
                with self.assertRaises(ValueError):
                    build_ai_dashboard.build(self.runtime, rows)
            archive.assert_not_called()

    def test_failed_activation(self):
        d = self.deploy

        def fail(*args):
            if args == ("start", install.WATCH):
                raise OSError()

        d.system = fail
        with self.assertRaises(OSError):
            d.install()
        self.assertEqual(list(self.web.iterdir()), [self.index])
        self.assertFalse(d.layout.base.exists())
        self.assertFalse(d.receipt.exists())
