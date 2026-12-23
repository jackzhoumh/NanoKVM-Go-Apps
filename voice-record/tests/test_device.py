"""Offline tests of SDK, simulated systemd resources and installation safety."""

import importlib.util
import ipaddress
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from concurrent import futures
from pathlib import Path
from unittest import mock

import appbase
from voice import audio, install, routing, screen

APP = Path(__file__).resolve().parents[1]


class DeviceTest(unittest.TestCase):
    def test_panel_recovers_from_cold_start_refusal(self):
        with tempfile.NamedTemporaryFile() as tmp:
            tmp.truncate(284 * 240 * 2)
            for angle in (0, 90, 180, 270):
                with (
                    self.subTest(angle=angle),
                    appbase.FrameBuffer(device=tmp.name, rotate=angle) as fb,
                ):
                    panel = screen.Panel(appbase.AppContext(fb, mock.Mock()))
                    self.addCleanup(panel.close)
                    panel.refresh = panel.scan = 90
                    panel.page = "channels"
                    panel.queued = {"op": "start"}
                    panel.pending = futures.Future()
                    panel.pending.set_result({"error": "refused"})
                    panel.draw(0.1)
                    self.assertEqual(panel.page, "home")
                    self.assertIsNone(panel.queued)
                    self.assertEqual(panel.status["mcp"], "missing")
                    self.assertIn("retry", [k for _, k in panel.targets])
                    self.assertNotIn("start", [k for _, k in panel.targets])
                    with mock.patch.object(
                        panel,
                        "_request",
                        return_value={"mcp": "disabled", "id": ""},
                    ) as request:
                        panel.draw(0.6)
                        panel.pending.result(timeout=2)
                        panel.draw(0.1)
                        request.assert_called_once_with({"op": "status"})
                        self.assertEqual(panel.status["mcp"], "disabled")

    def test_import(self):
        spec = importlib.util.spec_from_file_location("entry", APP / "main.py")
        module = importlib.util.module_from_spec(spec)
        with mock.patch.object(appbase, "FrameBuffer") as fb:
            spec.loader.exec_module(module)
            self.assertFalse(fb.called)
        info = module.main.__app_info__
        self.assertEqual(info.app_id, install.PACKAGE)
        self.assertEqual((info.name, info.category), ("Voice Record", "tools"))
        self.assertEqual(info.creator, "Zhou Minghao")
        self.assertEqual(info.version, "1.0.0")
        self.assertEqual(info.create_time, "unspecified")
        manifest = json.loads((APP / "app.json").read_bytes())
        self.assertNotIn("env", manifest)
        self.assertTrue((APP / manifest["post_script"]).is_file())

    def test_channel_setup_and_plan_touch(self):
        cfg = routing.settings(audio.DEFAULTS)
        plan = routing.plan(
            cfg, {}, {"m4a": {1: "mono", 2: "stereo", 3: "3.0"}}
        )
        for angle in (0, 90, 180, 270):
            with tempfile.NamedTemporaryFile() as tmp:
                tmp.truncate(284 * 240 * 2)
                with appbase.FrameBuffer(device=tmp.name, rotate=angle) as fb:
                    panel = screen.Panel(appbase.AppContext(fb, mock.Mock()))
                    self.addCleanup(panel.close)
                    panel.scan = panel.refresh = 100
                    panel.status = {
                        "mcp": "ready",
                        "settings": cfg,
                        "id": "",
                        "plan": plan,
                        "secondsLeft": 3600,
                        "formats": list(audio.FORMATS),
                        "inputs": {"mic1": {"actual": 1}},
                    }

                    def click(action, panel=panel, fb=fb):
                        panel.draw(0.1)
                        boxes = {op: box for box, op in panel.targets}
                        for box in boxes.values():
                            self.assertGreaterEqual(box.x, 40)
                            self.assertLessEqual(box.x + box.w, fb.width - 40)
                            self.assertTrue(panel.area.contains(box.x, box.y))
                        box = boxes[action]
                        panel.tap(box.cx, box.cy)

                    click("open:settings")
                    click("set:features")
                    click("open:options")
                    click("sampleRateHz")
                    self.assertEqual(
                        panel.queued["settings"]["sampleRateHz"], 8000
                    )
                    panel.queued = None
                    click("secondary")
                    self.assertEqual(
                        panel.queued["settings"]["secondary"], "wav"
                    )
                    panel.queued = None
                    click("nav:back")
                    click("open:channels")
                    click("count")
                    self.assertEqual(len(panel.queued["settings"]["mics"]), 2)
                    panel.queued = None
                    click("width")
                    self.assertEqual(
                        panel.queued["settings"]["mics"][0]["channels"], 1
                    )
                    panel.queued = None
                    click("open:preview")
                    if len(plan["outputs"]) > 1:
                        click("nav:next")
                    else:
                        panel.draw(0.1)
                        self.assertNotIn("nav:next", [op for _, op in panel.targets])
                    click("nav:back")
                    click("nav:back")
                    click("open:options")
                    panel.status["id"] = "locked"
                    panel.draw(0.1)
                    self.assertNotIn(
                        "sampleRateHz", [op for _, op in panel.targets]
                    )
                    click("nav:back")
                    click("open:channels")
                    panel.draw(0.1)
                    self.assertEqual(
                        {op for box, op in panel.targets},
                        {"open:preview", "nav:back"},
                    )
                    panel.close()

    def test_home_reuses_static_pixels_and_clears_old_peaks(self):
        with tempfile.NamedTemporaryFile() as tmp:
            tmp.truncate(284 * 240 * 2)
            with appbase.FrameBuffer(device=tmp.name, rotate=0) as fb:
                panel = screen.Panel(appbase.AppContext(fb, mock.Mock()))
                self.addCleanup(panel.close)
                panel.refresh = panel.scan = 100
                panel.status = {
                    "id": "active",
                    "phase": "recording",
                    "mcp": "ready",
                    "plan": {"sources": [{"id": "speaker", "width": 2}]},
                    "inputs": {"speaker": {"levels": [30, 60]}},
                }
                panel.draw(0.1)
                with mock.patch.object(fb, "clear", wraps=fb.clear) as clear:
                    panel.status["ticks"] = 51
                    panel.status["inputs"]["speaker"]["levels"] = []
                    panel.draw(0.1)
                    clear.assert_not_called()
                    fb.flush()
                    tmp.seek(0)
                    partial = tmp.read()
                    panel.targets = []
                    panel.draw(0.1)
                    fb.flush()
                    tmp.seek(0)
                    self.assertEqual(partial, tmp.read())
                    clear.assert_called_once()

    def test_screen_layout_and_exit(self):
        control = {
            "mcp": "ready",
            "id": "",
            "phase": "idle",
            "settings": audio.DEFAULTS,
            "formats": list(audio.FORMATS),
            "inputs": {"speaker": {"levels": [65, 0]}},
            "ticks": 123,
        }
        with tempfile.NamedTemporaryFile() as file:
            file.truncate(284 * 240 * 2)
            for angle in (0, 90, 180, 270):
                with (
                    self.subTest(angle=angle),
                    appbase.FrameBuffer(
                        device=file.name,
                        rotate=angle,
                    ) as fb,
                ):
                    ctx = appbase.AppContext(fb, mock.Mock())
                    panel = screen.Panel(ctx)
                    self.addCleanup(panel.close)
                    panel.scan = panel.refresh = 99
                    panel.status = control.copy()
                    for page in ("home", "settings", "web", "storage", "clear"):
                        panel.page = page
                        panel.draw(0.1)
                        for rect, action in panel.targets:
                            self.assertTrue(panel.area.contains(rect.x, rect.y))
                            self.assertTrue(
                                panel.area.contains(
                                    rect.x + rect.w - 1, rect.y + rect.h - 1
                                )
                            )
                            self.assertGreaterEqual(rect.x, 40)
                            self.assertLessEqual(
                                rect.x + rect.w, ctx.width - 40
                            )
                            self.assertTrue(action)
                        fb.flush()
                    host = str(ipaddress.IPv4Address(0xC0000201))
                    base = "https://" + host
                    panel.status["urls"] = [base + ":19375"]
                    panel.web_task = mock.Mock()
                    panel.web_task.result.return_value = "/record/"
                    panel.page = "web"
                    with mock.patch.object(panel, "_text") as text:
                        panel.draw(0.1)
                        labels = [call.args[2] for call in text.call_args_list]
                        self.assertIn(base + ":19375", labels)
                        self.assertIn(base + "/record/", labels)
                        panel.web_task.result.return_value = ""
                        panel.draw(0.1)
                        self.assertIn(
                            "入口不可用 请用端口直连",
                            [c.args[2] for c in text.call_args_list],
                        )
                    panel.web_task.result.return_value = "/record/"
                    panel.draw(0.1)
                    panel.status["webAccess"] = {
                        "activePort": 19375,
                        "preferredPort": 19375,
                        "defaultPort": 19375,
                        "revision": 2,
                        "ready": True,
                    }
                    for key in ("open", "9", "0", "1", "2", "存"):
                        panel.draw(0.1)
                        target = next(
                            box
                            for box, action in panel.targets
                            if action == "port:" + key
                        )
                        panel.tap(target.cx, target.cy)
                    self.assertEqual(
                        panel.queued,
                        {
                            "op": "webport",
                            "port": 9012,
                            "portRevision": 2,
                        },
                    )
                    panel.queued = None
                    panel.page = "home"
                    panel.draw(0.1)
                    button = panel.targets[0][0]
                    panel.tap(5, button.cy)
                    self.assertIsNone(panel.queued)
                    panel.tap(button.cx, button.cy)
                    self.assertEqual(panel.queued["op"], "start")
                    panel.queued = None
                    panel.status.update({"phase": "recording", "id": "taking"})
                    panel.draw(0.1)
                    self.assertEqual(panel.targets[0][1], "stop")
                    with mock.patch.object(screen, "_request") as request:
                        panel.close()
                        request.assert_not_called()

    def test_local_enable_only_mcp(self):
        with (
            mock.patch.object(
                screen.firmware,
                "native",
                side_effect=[{"enabled": False}, {"enabled": True}],
            ) as state,
            mock.patch.object(screen.firmware, "dispatch") as call,
        ):
            screen._request({"op": "enable"})
            self.assertEqual(
                state.call_args_list, [mock.call(), mock.call(enable=True)]
            )
            self.assertEqual(call.call_args.args[1], {"op": "retry"})

    def test_removal_never_uses_recorder_or_web_rpc(self):
        with (
            mock.patch.object(screen.firmware, "dispatch") as rpc,
            mock.patch.object(subprocess, "run") as run,
        ):
            run.return_value.returncode = 0
            for purge, flag in ((False, "--keep"), (True, "--purge-confirmed")):
                self.assertTrue(screen._remove(purge))
                self.assertEqual(
                    run.call_args.args[0][-3:],
                    ["/etc/voice-record/remove.py", "remove", flag],
                )
            rpc.assert_not_called()

    def test_timeout_does_not_report_recorder_as_finalized(self):
        with (
            mock.patch.object(subprocess, "run"),
            mock.patch.object(
                subprocess, "check_output", return_value="timeout"
            ),
            self.assertRaises(ValueError),
        ):
            install._system("stop", install.NAME, install.AUTHORITY)

    def test_uninstall_requires_two_confirmations_on_all_rotations(self):
        for angle in (0, 90, 180, 270):
            with tempfile.NamedTemporaryFile() as file:
                file.truncate(284 * 240 * 2)
                with appbase.FrameBuffer(file.name, angle) as fb:
                    panel = screen.Panel(appbase.AppContext(fb, mock.Mock()))
                    self.addCleanup(panel.close)
                    panel.scan = panel.refresh = 100
                    panel.page = "set_maintenance"

                    def click(op, panel=panel, fb=fb):
                        panel.draw(0.1)
                        box = next(
                            rect for rect, key in panel.targets if key == op
                        )
                        self.assertGreaterEqual(box.x, 40)
                        self.assertLessEqual(box.x + box.w, fb.width - 40)
                        panel.tap(5, box.cy)
                        panel.tap(box.cx, box.cy)

                    with mock.patch.object(panel.pool, "submit") as submit:
                        click("open:remove")
                        click("remove-purge")
                        click("remove-ok")
                        self.assertEqual(panel.page, "remove-again")
                        submit.assert_not_called()
                        click("remove-ok")
                        submit.assert_called_once_with(
                            panel._uninstall_task, True
                        )
                        submit.return_value.done.return_value = True
                        submit.return_value.result.return_value = True
                        self.assertIs(panel.draw(0.1), False)
                        submit.assert_called_once()

    def test_sections_and_budget(self):
        docs = APP.parent / "docs"
        agent = docs / APP.name / "AGENTS.md"
        design = docs / APP.name / "voice-record.md"

        def headings(p):
            return [
                line
                for line in p.read_text().splitlines()
                if line.startswith("## ")
            ]

        self.assertEqual(headings(agent), headings(design))
        self.assertEqual(len(headings(agent)), 12)
        self.assertLess(
            agent.stat().st_size + (docs / "AGENTS.md").stat().st_size, 32 << 10
        )


class DeploymentTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "home").mkdir(mode=0o755)
        (self.root / "var/lib").mkdir(parents=True, mode=0o755)
        (self.root / install.WANTS.parent).mkdir(parents=True)
        for rel in (
            install.PRIVATE.parent,
            install.UNITS,
            install.WANTS.parent,
        ):
            (self.root / rel).chmod(0o755)
        self.system = mock.Mock()
        self.deploy = install.Deployment(self.root, self.system)
        app = self.deploy.app
        (app / "voice").mkdir(parents=True)
        for path in (app.parent, app, app / "voice"):
            path.chmod(0o755)
        (app / "app.json").write_bytes((APP / "app.json").read_bytes())
        (app / "main.py").write_bytes((APP / "main.py").read_bytes())
        (app / "main.py").chmod(0o644)

    def _stock_web(self):
        web = self.root / "kvmapp/server/web"
        for parent in (web.parent.parent, web.parent, web):
            parent.mkdir(mode=0o755)
        install.storage.write(web / "index.html", b"stock", 0o644)
        return web / "record"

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

    def test_shortcut_upgrade_and_repair(self):
        self.deploy.install()
        old = json.loads(self.deploy.receipt.read_bytes())
        old.pop("webShortcut")
        path = install.PRIVATE / "shared/shortcut.py"
        (self.root / path).unlink()
        old["files"].pop("/" + str(path))
        install.storage.write(self.deploy.receipt, old)
        folder = self._stock_web()
        self.deploy.install()
        script = folder / "redirect.js"
        with mock.patch.multiple(
            install, LAYOUT=self.deploy.layout, RECEIPT=self.deploy.receipt
        ):
            self.assertEqual(screen._web_route(), "/record/")
            script.unlink()
            self.assertEqual(screen._web_route(), "")
            self.deploy.check()
            self.assertEqual(screen._web_route(), "/record/")
        script.write_bytes(b"foreign")
        with self.assertRaises(install.cleanup.Conflict):
            self.deploy.remove()
        self.assertEqual(script.read_bytes(), b"foreign")
        self.assertTrue(self.deploy.receipt.exists())
        script.unlink()
        self.deploy.remove()
        self.assertFalse(folder.exists())

    def test_upgrade_skips_unchanged_external_files(self):
        self.deploy.install()
        paths = [self.root / p for p in self.deploy.files]
        before = [p.stat().st_ino for p in paths]
        (self.deploy.app / "main.py").write_text("# updated")
        self.deploy.install()
        self.deploy.verify()
        self.assertEqual(before, [p.stat().st_ino for p in paths])

    def test_replaced_program_refuses_restart(self):
        self.deploy.install()
        self.deploy.verify()
        (self.deploy.app / "main.py").write_text("changed")
        with self.assertRaises(ValueError):
            self.deploy.verify()
        self.deploy.remove()

    def _legacy_data(self):
        folder = self.root / install.PRIVATE
        folder.mkdir(mode=0o700)
        old = install._paths(True) | {"setup": install._setup_paths(True)}
        install.storage.write(self.root / install.OLD_RECEIPT, old)
        install.storage.write(
            self.root / install.OLD_JOURNAL,
            {"appId": install.PACKAGE, "stage": "review", "approval": "-"},
        )
        data = self.root / install.PROTECTED
        data.parent.mkdir(mode=0o700)
        data.mkdir(mode=0o700)
        (self.root / install.STATE).symlink_to(data)
        session = data / "recordings" / os.urandom(8).hex()
        session.parent.mkdir(mode=0o700)
        session.mkdir(mode=0o700)
        for path in (
            data / "web.pem",
            session / "index.json",
            session / "events-00000000.json",
            session / "000001-mix.wav.partial",
        ):
            install.storage.write(path, os.urandom(32))
        install.storage.write(data / "settings.json", audio.DEFAULTS)
        return data

    def test_legacy_retained_data_and_missing_mount(self):
        data = self._legacy_data()
        original = {
            p.relative_to(data): p.read_bytes()
            for p in data.rglob("*")
            if p.is_file()
        }
        self.deploy.install()
        self.assertFalse((self.root / install.OLD_RECEIPT).exists())
        self.assertFalse((self.root / install.OLD_JOURNAL).exists())
        self.assertFalse(any(data.iterdir()))
        self.assertNotIn(
            "approval", json.loads((self.root / install.JOURNAL).read_bytes())
        )
        self.assertEqual(
            os.readlink(self.root / install.STATE), "private/voice-record"
        )
        with self.assertRaises(ValueError):
            self.deploy.verify(mounted=True)
        self.deploy.remove()
        self.deploy.install()
        for rel, raw in original.items():
            if rel.name == "web.pem":
                self.assertFalse((self.deploy.layout.data / rel).exists())
                continue
            base = (
                self.deploy.layout.base
                if rel.parts[0] == "recordings"
                else self.deploy.layout.data
            )
            self.assertEqual((base / rel).read_bytes(), raw)

    def test_legacy_migration_interrupted_and_rolled_back(self):
        data = self._legacy_data()
        secret = (data / "web.pem").read_bytes()
        with (
            mock.patch.object(
                self.deploy.layout, "attach", side_effect=OSError
            ),
            self.assertRaises(OSError),
        ):
            self.deploy.install()
        self.assertEqual((data / "web.pem").read_bytes(), secret)
        self.assertTrue((self.root / install.OLD_RECEIPT).is_file())
        self.assertFalse(self.deploy.layout.base.exists())
        self.deploy.install()

    def test_home_recordings_migrate_without_overwrite(self):
        layout = self.deploy.layout
        layout.base.mkdir(mode=0o700)
        layout.data.mkdir(mode=0o700)
        layout.admin.mkdir(mode=0o700)
        old = layout.data / "recordings"
        old.mkdir(mode=0o700)
        sample = old / "unpublished.partial"
        sample.write_bytes(os.urandom(24))
        sample.chmod(0o600)
        raw = sample.read_bytes()
        receipt = install._paths(previous=True) | {
            "setup": install._setup_paths()
        }
        install.storage.write(self.deploy.receipt, receipt)
        self.deploy.output.data.mkdir(mode=0o700)
        with self.assertRaises(ValueError):
            self.deploy.install()
        self.assertEqual(sample.read_bytes(), raw)
        self.deploy.output.data.rmdir()
        with (
            mock.patch.object(
                self.deploy.output, "attach", side_effect=OSError
            ),
            self.assertRaises(OSError),
        ):
            self.deploy.install()
        self.assertEqual(sample.read_bytes(), raw)
        self.deploy.install()
        self.assertFalse(old.exists())
        self.assertEqual(
            (self.deploy.output.data / sample.name).read_bytes(), raw
        )
        self.assertEqual(
            os.readlink(self.deploy.output.entry),
            "private/voice-record-recordings",
        )
        self.deploy.remove()
        self.assertTrue((self.deploy.output.data / sample.name).exists())

    def test_foreign_home_or_mounted_state_refused(self):
        self.deploy.layout.base.mkdir(mode=0o700)
        with self.assertRaises(ValueError):
            self.deploy.install()
        self.system.assert_not_called()
        self.deploy.layout.base.rmdir()
        self.deploy.install()
        (self.deploy.layout.mount / "unknown").touch()
        self.system.reset_mock()
        with self.assertRaises(ValueError):
            self.deploy.remove()
        self.system.assert_not_called()

    @unittest.skipUnless(shutil.which("systemd-analyze"), "缺少静态单元检查")
    def test_service_mount_units(self):
        self.deploy.install()
        paths = [
            self.root / install.UNITS / name
            for name in (
                install.NAME,
                install.AUTHORITY,
                install.LAYOUT.unit,
                install.OUTPUT.unit,
            )
        ]
        result = subprocess.run(
            ["systemd-analyze", "verify", *paths],
            timeout=15,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("BindsTo=" + install.LAYOUT.unit, install.SERVICE)
        self.assertIn("What=/home/voice-record/data", paths[-2].read_text())
        self.assertIn(
            "What=/home/voice-record/recordings", paths[-1].read_text()
        )

    def test_upgrade_from_previous_receipt_and_cleanup(self):
        self.deploy.install()
        record = json.loads(self.deploy.receipt.read_bytes())
        record.pop("setup")
        self.deploy.receipt.write_text(json.dumps(record))
        self.deploy.install()
        self.deploy.verify()
        cache = self.root / install.STAGING
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.parent.chmod(0o755)
        with self.assertRaises(RuntimeError), self.deploy.staging() as folder:
            (folder / "work").write_bytes(b"partial")
            raise RuntimeError("simulated interruption")
        self.assertFalse(cache.exists())
        cache.mkdir(mode=0o700)
        (cache / "foreign").write_bytes(b"")
        with self.assertRaises(ValueError):
            self.deploy.remove()
        self.assertTrue((cache / "foreign").exists())

    def test_opt_in_start_and_upgrade_from_direct_link(self):
        d = self.deploy
        d.install()
        start = mock.call("--no-block", "start", install.NAME)
        self.assertNotIn(
            mock.call("start", install.NAME), self.system.call_args_list
        )
        d.start(boot=True)
        self.assertNotIn(start, self.system.call_args_list)
        d.start(boot=False)
        self.assertIn(start, self.system.call_args_list)
        # Make an exact pre-split receipt with a verified direct link.
        old = json.loads(d.receipt.read_bytes())
        d.link.unlink()
        direct = self.root / install.LEGACY
        direct.symlink_to("../" + install.NAME)
        old.update(link="/" + str(install.LEGACY), target="../" + install.NAME)
        p = install.UNITS / install.BOOT
        old["files"].pop("/" + str(p))
        (self.root / p).unlink()
        install.storage.write(d.receipt, old)
        d.install()
        self.assertFalse(os.path.lexists(direct))
        for auto in (False, True):
            for background in (False, True):
                settings = audio.DEFAULTS | dict(
                    autoStartEnabled=auto, backgroundEnabled=background
                )
                install.storage.write(d.layout.data / "settings.json", settings)
                self.system.reset_mock()
                d.start(boot=True)
                self.assertEqual(start in self.system.call_args_list, auto)

    def test_calendar_survives_keep_and_is_purged_by_choice(self):
        import asyncio
        import datetime as dt

        from shared import quota, schedule

        d = self.deploy
        d.install()
        at = dt.datetime(2100, 1, 1, 12)
        cal = schedule.Schedule(budget=quota.Budget(d.layout.data))
        asyncio.run(
            cal.edit(
                dict(
                    scheduleRevision=cal.revision,
                    repeat="weekly",
                    start=at.strftime(schedule.FORMAT),
                    end=(at + dt.timedelta(hours=1)).strftime(schedule.FORMAT),
                )
            )
        )
        before = schedule.read_file(d.layout.data)
        d.remove()
        self.assertEqual(schedule.read_file(d.layout.data), before)
        d.install()
        self.assertEqual(schedule.read_file(d.layout.data), before)
        d.remove(purge=True)
        self.assertFalse((d.layout.data / schedule.FILE).exists())

    def test_add_calendar_helper_on_upgrade(self):
        import json

        from shared import storage

        d = self.deploy
        d.install()
        file = install.PRIVATE / "shared/schedule.py"
        old = json.loads(d.receipt.read_bytes())
        old["files"].pop("/" + str(file))
        storage.write(d.receipt, old)
        (self.root / file).unlink()
        d.install()
        self.assertTrue((self.root / file).is_file())
        d.verify()
        d.remove()

    def test_install_repeat_and_remove(self):
        folder = self._stock_web()
        self.deploy.install()
        self.assertTrue((folder / "redirect.js").is_file())
        before = self.deploy.receipt.read_bytes()
        self.deploy.install()
        self.assertEqual(before, self.deploy.receipt.read_bytes())
        self.assertEqual(os.readlink(self.deploy.link), install.LINK)
        state = self.root / "home/voice-record/data"
        self.assertTrue((self.root / install.STATE).is_symlink())
        data = state.parent / "recordings"
        self.assertFalse((state / "recordings").exists())
        self.deploy.remove()
        self.assertFalse(folder.exists())
        self.assertFalse(self.deploy.link.is_symlink())
        self.assertFalse((self.root / install.STATE).is_symlink())
        self.assertFalse((self.root / install.PROTECTED).exists())
        self.assertFalse((self.root / install.PRIVATE).exists())
        self.assertFalse(self.deploy.layout.base.exists())
        self.deploy.install()
        self.assertTrue(data.is_dir())

    def test_conflict_or_foreign_unit(self):
        path = self.root / install.UNITS / install.NAME
        path.write_text("other")
        with self.assertRaises(ValueError):
            self.deploy.install()
        path.unlink()
        self.deploy.install()
        path.write_text("changed elsewhere")
        self.system.reset_mock()
        with self.assertRaises(ValueError):
            self.deploy.remove()
        self.system.assert_not_called()
        self.assertTrue(path.exists())

    def test_direct_removal_and_purge_preserve_recording_bytes(self):
        shortcut = self._stock_web()
        self.deploy.install()
        self.assertTrue(shortcut.exists())
        layout = self.deploy.layout
        settings = layout.data / "settings.json"
        install.storage.write(settings, audio.DEFAULTS)
        original = settings.read_bytes()
        install.storage.write(layout.data / "web.pem", os.urandom(32))
        logs = layout.data / "logs"
        logs.mkdir(mode=0o700)
        install.storage.write(logs / "events.0.jsonl", b"{}")
        install.storage.write(
            self.root / install.JOURNAL, {"appId": install.PACKAGE}
        )
        folder = self.deploy.output.data / os.urandom(8).hex()
        folder.mkdir(mode=0o700)
        products = {}
        for name in (
            "index.json",
            "events-00000000.json",
            "000001-mix.wav",
            "000002-mix.wav.partial",
        ):
            file = folder / name
            install.storage.write(file, os.urandom(32))
            products[file] = (file.stat().st_ino, file.read_bytes())
        self.deploy.check()
        self.assertTrue(self.deploy.receipt.exists())
        other = self.deploy.app.with_name("removed")
        self.deploy.app.rename(other)
        with mock.patch.object(install.cleanup.time, "sleep"):
            self.deploy.check()
        self.assertFalse(shortcut.exists())
        self.assertFalse(layout.admin.exists())
        self.assertEqual(list(layout.data.iterdir()), [settings])
        self.assertEqual(settings.read_bytes(), original)
        for link in install.LINKS:
            self.assertFalse((self.root / link).is_symlink())
        other.rename(self.deploy.app)
        self.deploy.install()
        self.deploy.remove(purge=True)
        self.assertEqual(list(layout.base.iterdir()), [folder.parent])
        self.deploy.install()
        self.assertFalse(settings.exists())
        for path, (inode, raw) in products.items():
            self.assertEqual(path.stat().st_ino, inode)
            self.assertEqual(path.read_bytes(), raw)

    def test_invalid_settings_and_unknown_data_are_protected(self):
        self.deploy.install()
        layout = self.deploy.layout
        config = layout.data / "settings.json"
        install.storage.write(config, b"broken")
        with self.assertRaises(ValueError):
            self.deploy.remove()
        self.deploy.verify()
        unknown = layout.data / "other"
        unknown.touch()
        with self.assertRaises(ValueError):
            self.deploy.remove(purge=True)
        self.assertTrue(unknown.exists())
        unknown.unlink()
        self.deploy.remove(purge=True)
        self.assertFalse(layout.base.exists())

    def test_active_writer_and_unknown_product_abort_without_data_loss(self):
        self.deploy.install()
        output = self.deploy.output.data
        with (
            install.quota.product_writer(output),
            self.assertRaises(BlockingIOError),
        ):
            self.deploy.remove(purge=True)
        self.deploy.verify()
        take = output / os.urandom(8).hex()
        take.mkdir(mode=0o700)
        other = take / "other"
        install.storage.write(other, b"foreign")
        with self.assertRaises(install.cleanup.Conflict):
            self.deploy.remove()
        self.assertEqual(other.read_bytes(), b"foreign")
        self.deploy.verify()

    def test_commit_interruption_resumes_without_deleting_settings(self):
        self.deploy.install()
        layout = self.deploy.layout
        config = layout.data / "settings.json"
        install.storage.write(config, audio.DEFAULTS)
        with (
            mock.patch.object(
                self.deploy, "_finish_removal", side_effect=OSError
            ),
            self.assertRaises(OSError),
        ):
            self.deploy.remove()
        self.assertTrue((self.root / install.REMOVE).is_file())
        self.assertFalse(self.deploy.receipt.exists())
        self.deploy.check()
        self.assertFalse((self.root / install.PRIVATE).exists())
        self.assertFalse(self.deploy._journal().path.exists())
        self.assertTrue(config.is_file())

    def test_settings_only_and_unmarked_reinstall(self):
        self.deploy.install()
        layout = self.deploy.layout
        settings = layout.data / "settings.json"
        install.storage.write(settings, audio.DEFAULTS)
        self.deploy.remove()
        self.assertEqual(list(layout.base.iterdir()), [layout.data])
        self.assertEqual(list(layout.data.iterdir()), [settings])
        self.deploy.remove()
        os.removexattr(layout.base, "user.nanokvm.appId")
        with self.assertRaises(ValueError):
            self.deploy.install()
        self.assertEqual(json.loads(settings.read_bytes()), audio.DEFAULTS)

    def test_new_monitor_link_conflict_protects_installed_objects(self):
        self.deploy.install()
        path = self.root / next(iter(install.LINKS))
        path.unlink()
        path.symlink_to("foreign")
        self.system.reset_mock()
        with self.assertRaises(ValueError):
            self.deploy.remove()
        self.system.assert_not_called()

    def test_foreign_enable_link(self):
        self.deploy.install()
        self.deploy.link.unlink()
        self.deploy.link.symlink_to("unexpected")
        with self.assertRaises(ValueError):
            self.deploy.remove()

    def test_interrupted_first_unit(self):
        child = os.fork()
        if child == 0:
            write = install._write

            def interrupt(path, *args):
                write(path, *args)
                if path.suffix == ".service":
                    os._exit(33)

            with mock.patch.object(install, "_write", interrupt):
                self.deploy.install()
            os._exit(1)
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]), 33)
        self.deploy.install()
        self.deploy.verify()
        self.deploy.remove()

    def test_rollback(self):
        def fail(action, *unused):
            if action == "start":
                raise RuntimeError("synthetic failure")

        self.system.side_effect = fail
        with self.assertRaises(RuntimeError):
            self.deploy.install()
        self.assertFalse(self.deploy.link.is_symlink())
        self.assertFalse(self.deploy.receipt.exists())
        for path in self.deploy.files:
            self.assertFalse((self.root / path).exists())
