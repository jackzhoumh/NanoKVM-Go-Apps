"""Isolated SDK, deployment, shortcut and dependency checks."""

import base64
import hashlib
import importlib
import json
import math
import os
import secrets
import shutil
import statistics
import tempfile
import unittest
import io
import zipfile
from pathlib import Path
from unittest import mock

import appbase
from pet import frames, install, probe, rules, screen, setup, store
from preview import cards, read_menu
from shared import apt, cleanup
from test_family import command

from _tools import build_pet


class DeviceTest(unittest.TestCase):
    def test_every_pose_has_eight_bounded_frames(self):
        folder = screen.ASSETS / "web/models"
        for species in rules.SPECIES:
            motion = set()
            for pose in range(48):
                sequence = frames.read(folder, species, pose)
                self.assertEqual(len(sequence), 8)
                phases = []
                for rows, colors in sequence:
                    self.assertEqual(len(rows), 96)
                    self.assertTrue(all(len(row) == 96 for row in rows))
                    self.assertNotIn(chr(0), colors)
                    phases.append(hashlib.sha256(
                        "".join(rows).encode("latin1")
                    ).digest())
                self.assertGreater(len(set(phases)), 1)
                motion.add(tuple(phases))
            self.assertEqual(len(motion), 48)

    def test_bad_frame_bank_never_replaces_a_sprite(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / "fox.frames"
            original = (screen.ASSETS / "web/models/fox.frames").read_bytes()
            for data in (b"", original[:-2], b"0" * 16 + original[16:]):
                path.write_bytes(data)
                with self.assertRaises(ValueError):
                    frames.read(folder, "fox", 0)
            with self.assertRaises(ValueError):
                frames.read(folder, "../fox", 0)

    def test_launcher(self):
        with mock.patch.object(appbase, "FrameBuffer") as fb:
            entry = importlib.import_module("main")
            fb.assert_not_called()
        self.assertEqual(entry.main.__app_info__.app_id, install.PACKAGE)
        self.assertEqual(entry.main.__app_info__.name, "Pet")

    def test_rotations(self):
        for angle in (0, 90, 180, 270):
            with self.subTest(angle=angle), tempfile.NamedTemporaryFile() as f:
                f.truncate(284 * 240 * 2)
                with mock.patch.object(
                    appbase,
                    "_probe_screeninfo",
                    return_value=(284, 240, 16, 568),
                ):
                    display = appbase.FrameBuffer(f.name, angle)
                ui = screen.Panel(appbase.AppContext(display, None, {}))
                with tempfile.TemporaryDirectory() as folder:
                    root = Path(folder)
                    (root / "data").mkdir()
                    (root / "history").mkdir()
                    board = store.Board(root / "data", root / "history")
                    board.command(command(board, "adopt", kind="fox"))
                    ui.status = board.state() | {
                        "webClients": 0,
                        "job": {},
                        "companion": {},
                    }

                def click(act, ui=ui):
                    box = next(
                        box for box, target in ui.buttons if target == act
                    )
                    ui.tap(box.cx, box.cy)
                    ui.draw(0)

                try:
                    with mock.patch.object(ui, "_poll"):
                        ui.draw(0)
                        ui.tap(0, 160)
                        self.assertEqual(ui.view, "home")
                        ui.goto("pets")
                        ui.draw(0)
                        click("rename")
                        self.assertEqual(ui.hitmap.audit(ui.vp), [])
                        click("nav:prev")
                        self.assertEqual(ui.hitmap.audit(ui.vp), [])
                        self.assertEqual(ui.page, ui.pages - 1)
                        click("nav:next")
                        click("key:clr")
                        click("key:小")
                        click("key:星")
                        click("kb:done")
                        self.assertEqual(ui.queued["op"], "rename")
                        self.assertEqual(ui.queued["args"], {"name": "小星"})
                        ui.busy = False
                        ui.queued = None
                        click("rename")
                        ui.status["revision"] += 1
                        click("kb:done")
                        self.assertIsNone(ui.queued)
                        self.assertEqual(ui.view, "pets")
                        ui.goto("home")
                        ui.draw(0)
                        click("settings")
                        click("set:runtime")
                        click("ask:backgroundEnabled")
                        self.assertIsNone(ui.queued)
                        click("confirm")
                        self.assertEqual(ui.queued["op"], "runtime")
                        self.assertTrue(ui.queued["enabled"])
                        ui.busy = False
                        ui.queued = None
                        ui.status["webAccess"] = {
                            "preferredPort": 19376,
                            "defaultPort": 19376,
                            "ready": True,
                            "revision": 1,
                        }
                        ui.goto("web")
                        ui.draw(0)
                        for key in ("open", "9", "0", "1", "2", "存"):
                            click("port:" + key)
                        self.assertEqual(
                            ui.queued,
                            {
                                "op": "webport",
                                "port": 9012,
                                "portRevision": 1,
                            },
                        )
                        ui.queued = None
                        ui.busy = False
                        for name in (
                            "home",
                            "menu",
                            "settings",
                            "web",
                            "setup",
                            "adopt",
                            "policy",
                            "items",
                            "games",
                            "growth",
                            "chat",
                            "storage",
                            "uninstall",
                        ):
                            ui.goto(name)
                            ui.draw(0)
                            for rect, _ in ui.buttons:
                                self.assertGreaterEqual(rect.x, ui.area.x + 40)
                                self.assertLessEqual(
                                    rect.x + rect.w, ui.area.x + ui.area.w - 40
                                )
                                self.assertGreaterEqual(rect.y, ui.area.y)
                                self.assertLessEqual(
                                    rect.y + rect.h, ui.area.y + ui.area.h
                                )
                        click("purge")
                        click("confirm")
                        self.assertIsNone(ui.queued)
                        click("confirm")
                        self.assertTrue(ui.queued["purge"])
                        ui.queued = None
                        display.flush()
                finally:
                    ui.close()
                    display.close()

    def test_gallery_and_sprites(self):
        from _tools.gallery import pixels

        _, gallery, _ = read_menu(
            build_pet.ROOT / "docs/screenshots/touchscreen-menus.html"
        )
        actual = cards()
        self.assertEqual(
            set(actual), {k for k in gallery if k.startswith("pet-")}
        )
        for name, card in actual.items():
            # A shared PNG may be encoded by another app's renderer.
            # Compare every decoded pixel and all navigation metadata.
            archived = gallery[name].copy()
            self.assertEqual(
                pixels(base64.b64decode(archived.pop("img"))),
                pixels(base64.b64decode(card.pop("img"))),
                name,
            )
            self.assertEqual(archived, card, name)
        atlas = json.loads((build_pet.APP / "assets/sprites.json").read_bytes())
        self.assertEqual(set(atlas["sprites"]), set(rules.SPECIES))
        for rows in atlas["sprites"].values():
            self.assertEqual(len(rows), 48)
            self.assertEqual({len(row) for row in rows}, {48})
            self.assertTrue("".join(rows).strip())

    def test_initial_app_evidence(self):
        docs = build_pet.ROOT / "docs/pet-go"
        design = (docs / "pet-go.md").read_text()
        samples = json.loads((docs / "performance-app.json").read_bytes())
        self.assertEqual(samples["scope"], "developmentWithNoCareProvider")
        self.assertEqual(set(samples["touch"]), {"0", "90", "180", "270"})
        self.assertEqual(len(samples["sqlite"]), 3)
        groups = {
            f"初版 {angle}°": values
            for angle, values in samples["touch"].items()
        }
        for i, values in enumerate(samples["sqlite"], 1):
            groups[f"换装 {i}"] = values
        for title, values in groups.items():
            times = sorted(values["wallMs"])
            self.assertEqual(len(times), 90 if title.startswith("初版") else 30)
            self.assertGreater(times[0], 0)
            high = times[math.ceil(len(times) * 0.95) - 1]
            self.assertIn(
                f"| {title} | {statistics.median(times):.3f} / {high:.3f} | "
                f"{values['cpuMs']:.3f} | {values['peakRssKiB']} |",
                design,
            )

    def test_probe_and_policy(self):
        with mock.patch.object(
            probe.dependencies, "inventory", return_value={}
        ):
            report = probe._snapshot()
        self.assertEqual(report["problem"], "missing")
        with tempfile.TemporaryDirectory() as temp:
            deploy = mock.Mock(root=Path(temp))
            job = setup.Job(deploy)
            with mock.patch.object(apt, "plan", return_value={}) as plan:
                job._resolve(report, False)
                self.assertEqual(
                    set(plan.call_args.args[1]), set(probe.PROVIDERS)
                )
                self.assertIn("--no-upgrade", plan.call_args.args[3])
            with self.assertRaises(apt.Blocked):
                job._resolve(dict(report, missing=["unknown"]), True)


class DeployTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runtime = build_pet.runtime()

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

    def test_upgrade_migrates_only_excluded_ports(self):
        from shared import ownership, storage, webport

        d = self.deploy
        d.install()
        record = ownership.record(d.receipt, install.PACKAGE)
        helper = install.PRIVATE / "shared/port_policy.py"
        record["files"].pop("/" + str(helper))
        (d.root / helper).unlink()
        storage.write(d.receipt, record)
        storage.write(
            d.layout.admin / webport.FILE,
            {
                "appId": install.PACKAGE,
                "preferredPort": 8080,
                "revision": 4,
            },
        )
        d.install()
        expected = {
            "preferredPort": webport.DEFAULTS[d.layout.name],
            "revision": 5,
            "previousPort": 8080,
        }
        self.assertEqual(webport.preference(d.layout), expected)
        d.install()
        self.assertEqual(webport.preference(d.layout), expected)
        d.remove()
        d.install()
        self.assertEqual(webport.preference(d.layout), expected)
        d.remove(purge=True)

    def test_port_upgrade_retention_and_purge(self):
        from shared import ownership, storage, webport

        d = self.deploy
        d.install()
        old = ownership.record(d.receipt, install.PACKAGE)
        extra = {install.UNITS / k for k in webport.units(d.layout.name)}
        extra.add(install.PRIVATE / "shared/webport.py")
        extra.add(install.PRIVATE / "shared/port_policy.py")
        for path in extra:
            old["files"].pop("/" + str(path))
            (d.root / path).unlink()
        storage.write(d.receipt, old)
        d.install()
        d.verify()
        self.assertTrue(all((d.root / p).is_file() for p in extra))
        result = webport.request(
            d.layout,
            d.receipt,
            d._journal(),
            {"op": "save", "port": 9543, "revision": 0},
            0,
        )
        self.assertEqual(result["preferredPort"], 9543)
        d.remove()
        d.install()
        self.assertEqual(webport.preference(d.layout), result)
        d.remove(purge=True)
        self.assertFalse((d.layout.admin / webport.FILE).exists())
        self.assertTrue(all(not (d.root / p).exists() for p in extra))

    def test_package_single_approved_provider(self):
        name, data = build_pet.build()
        self.assertEqual(name, "pet-go-1.0.0.zip")
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertIn("pet-go/assets/licenses/epet", archive.namelist())
            self.assertEqual(
                [f for f in archive.namelist() if f.endswith(".so")],
                ["pet-go/assets/bin/epet-armv7.so"],
            )
        with mock.patch.dict(build_pet.LOCK, {"assets/bin/epet-armv7.so": "-"}):
            with self.assertRaises(ValueError):
                build_pet.build()
        self.assertNotIn("shared/appbase.py", self.runtime)
        self.assertIn("shared/shortcut.py", self.runtime)
        self.assertIn("assets/web/storage.js", self.runtime)

    def test_round_trip(self):
        d = self.deploy
        d.install()
        d.verify()
        script = d.shortcut.folder / "redirect.js"
        self.assertIn(b"19376", script.read_bytes())
        old = script.stat().st_ino
        d.install()
        self.assertEqual(script.stat().st_ino, old)
        key = (d.root / install.MEMORY).read_bytes()
        board = store.Board(d.layout.data, d.output.data, memory_key=key)
        board.command(command(board, "adopt", kind="rabbit"))
        uid = board.family["current"]
        board.command(command(board, "remember", text="喜欢跳跃"))
        board.command(
            {
                "op": "runtime",
                "field": "backgroundEnabled",
                "enabled": True,
                "runRevision": "0",
                "requestId": secrets.token_hex(16),
            }
        )
        board.budget.flush()
        d.remove(purge=True)
        self.assertFalse(board.settings.exists())
        self.assertTrue(board.file.exists())
        self.assertFalse(script.exists())
        self.assertFalse((d.layout.data / "logs").exists())
        d.install()
        again = store.Board(
            d.layout.data,
            d.output.data,
            memory_key=(d.root / install.MEMORY).read_bytes(),
        )
        self.assertFalse(again.background)
        self.assertEqual(again.memories(uid), ["喜欢跳跃"])
        self.assertEqual(self.index.read_bytes(), b"stock")

    def test_direct_removal_conflict(self):
        d = self.deploy
        d.install()
        shutil.rmtree(d.app)
        foreign = d.shortcut.folder / "other"
        foreign.touch()
        with mock.patch("shared.cleanup.time.sleep"):
            with self.assertRaises(cleanup.Conflict):
                d.check()
            self.assertTrue(foreign.exists())
            foreign.unlink()
            d.check()
        self.assertFalse(d.layout.base.exists())
        self.assertFalse(d.shortcut.folder.exists())

    def test_foreign_shortcut(self):
        d = self.deploy
        d.shortcut.folder.mkdir()
        (d.shortcut.folder / "index.html").write_bytes(b"foreign")
        d.install()
        self.assertFalse(d.shortcut.available(d.receipt, install.PACKAGE))
        d.remove()
        self.assertEqual(
            (d.shortcut.folder / "index.html").read_bytes(), b"foreign"
        )

    def test_failed_activation(self):
        d = self.deploy

        def fail(*args):
            if args == ("start", install.WATCH):
                raise OSError()

        d.system = fail
        with self.assertRaises(OSError):
            d.install()
        self.assertFalse(d.shortcut.folder.exists())
        self.assertFalse(d.layout.base.exists())
        self.assertFalse(d.receipt.exists())

    def test_boot_and_manual_start(self):
        d = self.deploy
        d.install()
        d.install()
        d.check()
        d.start(boot=True)
        self.assertEqual(os.readlink(d.link), "../pet-go-boot.service")
        self.assertFalse(os.path.lexists(self.root / install.MAIN_LINK))
        self.assertTrue(
            all(
                install.NAME not in call.args
                and install.AUTHORITY not in call.args
                for call in d.system.call_args_list
            )
        )
        start = mock.call("--no-block", "start", install.NAME)
        d.start(boot=False)
        self.assertEqual(d.system.call_args_list[-1], start)
        board = store.Board(d.layout.data, d.output.data)
        for background, auto in (
            (True, False),
            (True, True),
            (False, True),
            (False, False),
        ):
            for field, enabled in (
                ("backgroundEnabled", background),
                ("autoStartEnabled", auto),
            ):
                board.command(
                    {
                        "op": "runtime",
                        "field": field,
                        "requestId": secrets.token_hex(16),
                        "runRevision": board.preferences["runRevision"],
                        "enabled": enabled,
                    }
                )
            self.assertEqual(board.background, background)
            d.system.reset_mock()
            d.check()
            self.assertNotIn(start, d.system.call_args_list)
            d.start(boot=True)
            self.assertEqual(start in d.system.call_args_list, auto)
        d.remove()
        self.assertFalse(os.path.lexists(d.link))
        self.assertFalse((self.root / install.UNITS / install.BOOT).exists())
        d.install()
        self.assertFalse(store.Board(d.layout.data, d.output.data).background)
