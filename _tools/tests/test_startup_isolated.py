"""Keep synthetic startup evidence separate from formal device acceptance."""

import io
import json
from pathlib import Path
import stat
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock
import zipfile

from _tools import ai_dashboard_device
from _tools import startup_isolated as tool
from _tools import startup_timing


class IsolatedTest(unittest.TestCase):
    def test_only_trusted_loader_index_is_mounted_read_only(self):
        with mock.patch.dict(
            sys.modules, {"ai_dashboard_device": ai_dashboard_device}
        ):
            from _tools import ai_dashboard_product_worker as worker

        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(worker, "Path") as path,
            mock.patch.object(worker, "mount") as mount,
        ):
            root = Path(tmp)
            (root / "etc").mkdir()
            source = path.return_value
            source.resolve.return_value = source
            meta = source.lstat.return_value
            for mode, uid in (
                (stat.S_IFLNK | 0o644, 0),
                (stat.S_IFREG | 0o666, 0),
                (stat.S_IFREG | 0o644, 1),
            ):
                meta.st_mode, meta.st_uid = mode, uid
                with self.assertRaises(RuntimeError):
                    worker.mount_loader_index(root)
                mount.assert_not_called()
            meta.st_mode, meta.st_uid = stat.S_IFREG | 0o644, 0
            worker.mount_loader_index(root)
            target = root / "etc/ld.so.cache"
            self.assertEqual(
                mount.call_args_list,
                [
                    mock.call("--bind", source, target),
                    mock.call(
                        "-o", "remount,bind,ro,nosuid,nodev,noexec", target
                    ),
                ],
            )

    def test_all_zip_startup_payloads_only_include_checked_members(self):
        for app, builder in tool.BUILDERS.items():
            with self.subTest(app=app):
                raw = io.BytesIO()
                with zipfile.ZipFile(raw, "w") as package:
                    package.writestr(app + "/main.py", b"pass")
                blob = raw.getvalue()
                name = app + "-1.0.0.zip"
                read = Path.read_bytes

                def contents(path):
                    if path == tool.HERE.parent / "dist" / name:
                        return blob
                    return read(path)

                with (
                    mock.patch.object(Path, "read_bytes", contents),
                    mock.patch.object(
                        builder, "build", return_value=(name, blob)
                    ) as build,
                ):
                    _, data = tool.payload(app)
                    headers = json.loads(data.split(b"\n", 1)[0])
                    self.assertEqual(
                        {row[0] for row in headers},
                        {
                            "app/main.py",
                            "lab/startup_lab.py",
                            "lab/startup_panel.py",
                        },
                    )
                    build.return_value = name, blob + b"changed"
                    with self.assertRaises(ValueError):
                        tool.payload(app)

    def test_collect_requires_the_exact_app_and_video_group(self):
        args = SimpleNamespace(app="dice-go", video="off")
        row = dict(
            manifest="pin", application="dice-go", group="off",
            trials=[{"mode": "first"}, {"mode": "restart"}],
        )
        with (
            mock.patch.object(tool, "payload", return_value=("pin", b"")),
            mock.patch.object(tool.legacy, "_ssh", return_value=[]),
            mock.patch.object(tool.subprocess, "run") as run,
        ):
            for changed in ({}, {"application": "pet-go"}, {"group": "on"}):
                run.return_value = SimpleNamespace(
                    stdout=json.dumps(row | changed).encode(), returncode=0
                )
                rows = tool.collect(args)
                self.assertEqual(
                    bool(rows[-1].get("incomplete")), bool(changed)
                )

    def test_each_new_app_needs_first_and_restart_in_order(self):
        for app in ("clash-go", "monitor-go", "dice-go", "pet-go"):
            items = dict.fromkeys(startup_timing.REQUIRED[app], "verified")
            items.update(
                dict.fromkeys(startup_timing.OPTIONAL.get(app, ()), "deferred")
            )
            first = dict(
                app=app,
                mode="first",
                tapMs=12,
                ms=dict(core=300, web=1300, checks=1400, business=1401),
                checks=dict(phase="done", items=items),
                selectedChecks=[],
            )
            restart = first | {"mode": "restart"}
            row = dict(
                application=app,
                exit=0,
                group="off",
                resources=dict(
                    active=False, samples=7, minFreeKiB=90000, vin=91, lost=0, encoded=0
                ),
                trials=[first, restart],
            )
            with self.subTest(app=app):
                self.assertTrue(tool.passed([row]))
                slow = dict(restart, ms=dict(restart["ms"], core=3500))
                streaming = dict(
                    row, group="on", trials=[first, slow],
                    resources=dict(row["resources"], active=True, encoded=77),
                )
                self.assertTrue(tool.passed([streaming]))
                for fault in ({"tapMs": 501}, {"checks": {}}, {"ms": {}}):
                    damaged = dict(streaming, trials=[first, slow | fault])
                    self.assertFalse(tool.passed([damaged]))
                for wrong in (
                    [first],
                    [restart, first],
                    [first, restart | {"app": "other"}],
                    [first, restart | {"ms": first["ms"] | {"core": 3001}}],
                ):
                    self.assertFalse(tool.passed([row | {"trials": wrong}]))

    def test_only_checked_application_files_enter_the_pin(self):
        data = {"app.json": b"{}", "main.py": b"pass"}
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as z:
            for leaf, raw in data.items():
                info = zipfile.ZipInfo("ai-dashboard/" + leaf)
                info.external_attr = 0o100644 << 16
                z.writestr(info, raw)
        blob = archive.getvalue()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            tool.dashboard, "build", return_value=(tool.dashboard.NAME, blob)
        ), mock.patch.object(tool, "HERE", Path(tmp) / "_tools"):
            (Path(tmp) / "dist").mkdir()
            (Path(tmp) / "dist" / tool.dashboard.NAME).write_bytes(blob)
            tool.HERE.mkdir()
            for name in ("startup_lab.py", "startup_panel.py"):
                (tool.HERE / name).write_bytes(b"test")

            pin, raw = tool.payload("ai-dashboard")
        self.assertEqual(pin, tool.dashboard.fingerprint(data))
        head, body = raw.split(b"\n", 1)
        manifest = json.loads(head)
        self.assertEqual(
            {row[0] for row in manifest},
            {
                "app/main.py",
                "app/app.json",
                "lab/startup_lab.py",
                "lab/startup_panel.py",
            },
        )
        for _, _, length, digest in manifest:
            self.assertEqual(tool.dashboard.sha(body[:length]), digest)
            body = body[length:]
        self.assertFalse(body)
        with self.assertRaises(ValueError):
            tool.payload("other")

    def test_three_runtime_windows_do_not_substitute_for_startup(self):
        trial = {
            "app": "ai-dashboard",
            "count": 600,
            "seconds": 60,
            "cpuUs": 2,
            "p95Us": 3,
            "peakPssKiB": 70,
            "peakRssKiB": 90,
        }
        data = {
            "exit": 0,
            "group": "off",
            "application": "ai-dashboard",
            "resources": {
                "active": False,
                "samples": 900,
                "minFreeKiB": 89000,
                "vin": 95,
                "encoded": 0,
                "lost": 0,
            },
            "trials": [trial] * 3,
        }
        self.assertTrue(tool.passed([data], runtime=True))
        self.assertFalse(tool.passed([data]))
        for bad in ({"seconds": 59}, {"count": 599}, {"peakPssKiB": 0}):
            self.assertFalse(
                tool.passed(
                    [dict(data, trials=[trial, trial, trial | bad])],
                    runtime=True,
                )
            )

    def test_timeout_and_resource_failure_are_not_successes(self):
        trial = {
            "mode": "first",
            "app": "ai-dashboard",
            "ms": {"core": 1000, "web": 2000, "checks": 2900, "business": 3100},
            "checks": {
                "phase": "done",
                "late": [],
                "items": {"web": "verified", "relay": "verified"},
            },
            "tapMs": 10,
        }
        trial2 = dict(trial, mode="restart")
        stats = {
            "active": False,
            "samples": 20,
            "minFreeKiB": 100000,
            "vin": 90,
            "lost": 0,
            "encoded": 0,
        }
        row = {
            "application": "ai-dashboard",
            "exit": 0,
            "group": "off",
            "resources": stats,
            "trials": [
                trial,
                trial2,
                dict(trial2, mode="boot", waiting=True, tapMs=None),
                dict(trial2, mode="hot", sameService=True),
            ],
        }
        self.assertTrue(tool.passed([row]))
        for invalid in (
            {"incomplete": True},
            {"exit": 1},
            {"group": "on"},
            {"application": "voice-record"},
            {"resources": dict(stats, lost=1)},
            {"resources": dict(stats, minFreeKiB=65535)},
            {"trials": [trial2, trial]},
            {"trials": [trial, trial2]},
            {
                "trials": [
                    *row["trials"][:3],
                    dict(row["trials"][3], sameService=False),
                ]
            },
            {
                "trials": [
                    trial,
                    trial2,
                    dict(row["trials"][2], waiting=False),
                    row["trials"][3],
                ]
            },
            {
                "trials": [
                    trial,
                    dict(trial2, ms=dict(trial2["ms"], web=4001)),
                    *row["trials"][2:],
                ]
            },
            {
                "trials": [
                    trial,
                    dict(trial2, checks={"phase": "timeout"}),
                    *row["trials"][2:],
                ]
            },
        ):
            self.assertFalse(tool.passed([row | invalid]))
