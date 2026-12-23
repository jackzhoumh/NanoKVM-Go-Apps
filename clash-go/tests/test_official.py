"""Official release transport, protected references and font approvals."""

import hashlib
import json
import os
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_integration
from modules import codec, engine, release, store, system, transfer


def _response(arch="armhf"):
    url = release.official(arch)
    base = release.baseline(arch)
    return {
        "tag_name": release.VERSION,
        "draft": False,
        "prerelease": False,
        "assets": [
            {
                "name": url.rsplit("/", 1)[1],
                "state": "uploaded",
                "browser_download_url": url,
                "size": base["bytes"],
                "digest": "sha256:" + base["sha256"],
            }
        ],
    }


class OfficialTest(unittest.TestCase):
    """Uses a fixed published baseline and no external network."""

    def test_ambiguous_or_unofficial(self):
        response = _response()
        item = response["assets"][0]
        for change in (
            {"assets": []},
            {"assets": [item, item]},
            {"draft": True},
            {"prerelease": True},
            {"tag_name": "v2.0.0-alpha"},
            {"tag_name": "v1.19.35/other"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                release.asset(dict(response, **change), "armhf")
        for change in (
            {"digest": None},
            {"digest": "sha256:" + "a" * 63},
            {"digest": item["digest"][7:]},
            {"state": "new"},
            {"size": True},
            {"size": release.MAX_ARCHIVE + 1},
            {"browser_download_url": "https://invalid.example/"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                release.asset(
                    dict(response, assets=[dict(item, **change)]), "armhf"
                )
        with self.assertRaises(ValueError):
            release.asset(response, "arm64")

    def test_lookup_budget_and_failures(self):
        data = codec.encode(dict(_response(), body="a" * 225000))
        with (
            mock.patch.object(release, "architecture", return_value="armhf"),
            mock.patch.object(transfer, "request") as req,
        ):
            req.return_value = (200, {}, data)
            self.assertEqual(
                release.latest(), release.asset(_response(), "armhf")
            )
            self.assertEqual(req.call_args.args, (release.LATEST, 1 << 20))
            self.assertTrue(req.call_args.kwargs["single"])
            for code, raw in (
                (302, data),
                (403, data),
                (429, data),
                (200, b" " * (1 << 20) + data),
                (200, b'{"draft":false,"draft":true}'),
            ):
                req.return_value = code, {}, raw
                with self.assertRaises(ValueError):
                    release.latest()
            req.side_effect = TimeoutError
            with self.assertRaises(TimeoutError):
                release.latest()

    def test_only_isolated_helper_can_register(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rot = release.Rotation(root, root, "armhf", system._write)
            result = release.asset(_response(), "armhf")
            with (
                mock.patch.object(system, "_rotation", return_value=rot),
                mock.patch.object(
                    system, "_exec", return_value=json.dumps(result)
                ) as run,
            ):
                self.assertEqual(
                    system._query_release()["sha256"], result["sha256"]
                )
                self.assertIn("--property=DynamicUser=yes", run.call_args.args)
                self.assertIn("--property=ProtectHome=yes", run.call_args.args)
                self.assertIn("modules.release", run.call_args.args)
                run.return_value = json.dumps(release.baseline("armhf"))
                with self.assertRaises(ValueError):
                    system._query_release()

    @unittest.skipUnless(os.getenv("CLASH_TEST_DATA"), "需要两种官方 gzip")
    def test_official_abi_over_test_https(self):
        fixture = test_integration.TransportTest(methodName="test_curl")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        data = Path(os.environ["CLASH_TEST_DATA"])
        for arch, name in (("armhf", "armv7"), ("arm64", "arm64")):
            raw = (data / (name + ".gz")).read_bytes()
            fixture.server.objects["/fixture/latest"] = codec.encode(
                _response(arch)
            )
            fixture.server.objects["/fixture/release"] = raw
            real = transfer.request

            def fetch(url, limit, arch=arch, real=real, **kwargs):
                if url == release.LATEST:
                    return real(fixture.url + "/latest", limit, **kwargs)
                self.assertEqual(url, release.official(arch))
                self.assertTrue(kwargs.pop("release"))
                return real(fixture.url + "/release", limit, **kwargs)

            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                rot = release.Rotation(
                    root / "cores", root, arch, system._write
                )
                rot.root.mkdir()
                vault = store.Store(root, secrets.token_bytes(32))

                def ops(verb, rot=rot, **args):
                    if verb == "upgrade-status":
                        return rot.status()
                    if verb == "upgrade-check":
                        return rot.remember(release.latest())
                    if verb == "upgrade":
                        doc = rot.prepare(args["version"], args["binary"])
                        rot.switch()
                        return doc
                    self.assertEqual(verb, "upgrade-finish")
                    rot.finish(args["commit"])
                    return {}

                instance = engine.Engine(vault, ops=ops)
                with (
                    fixture.local("curl" if arch == "armhf" else "PycURL"),
                    mock.patch.object(transfer, "request", side_effect=fetch),
                    mock.patch.object(
                        release, "architecture", return_value=arch
                    ),
                ):
                    with self.assertRaises(ValueError):
                        instance.action(
                            "cores/stage", {"official": True, "baseRevision": 0}, "web"
                        )
                    checked = instance.action(
                        "updates/check", {"baseRevision": 0}, "web"
                    )
                    self.assertFalse(rot.info("active"))
                    result = instance.action(
                        "updates/apply",
                        {"offer": checked["offer"], "baseRevision": 0},
                        "web",
                    )
                self.assertTrue(result["verified"])
                self.assertEqual(rot.info("active"), release.baseline(arch))
                self.assertFalse(rot.pending.exists())
                offline = release.Rotation(
                    root / "offline", root / "record", arch, system._write
                )
                offline.root.mkdir()
                offline.pending.parent.mkdir(mode=0o700)
                with mock.patch.object(transfer, "request") as blocked:
                    offline.prepare(release.VERSION, raw)
                    offline.switch()
                    offline.finish(True)
                    self.assertEqual(
                        offline.info("active"), release.baseline(arch)
                    )
                blocked.assert_not_called()


class FontTest(unittest.TestCase):
    """Checks the whole pack before parsing and before committing."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.font = (
            Path(__file__).parents[1] / "assets/fonts/base.otf"
        ).read_bytes()
        self.app = engine.Engine(
            store.Store(self.root, secrets.token_bytes(32)), ops=self._install
        )

    def _install(self, action, **args):
        self.assertEqual(action, "install-font")
        return release.install_font(
            self.root, args["expected"], args["binary"], system._write
        )

    def _pack(self, **changes):
        doc = {
            "mappingVersion": 1,
            "unicode": "16.0.0",
            "face": 0,
            "digest": hashlib.sha256(self.font).hexdigest(),
            "license": "lab",
            "mapping": {"a": 1},
            **changes,
        }
        meta = codec.encode(doc)
        return len(meta).to_bytes(4, "big") + meta + self.font

    def _action(self, route, **args):
        return self.app.action(route, {"baseRevision": 0, **args}, "web")

    def test_confirmed_font_sources_and_fallback(self):
        raw = self._pack()
        digest = hashlib.sha256(raw).hexdigest()
        offer = self._action(
            "resources/font", expected=digest.upper(), size=len(raw)
        )
        self._action("fonts/file", offer=offer["offer"], binary=bytearray(raw))
        online = self._pack(license="second")
        url = "https://fonts.example/extra.font"
        new_hash = hashlib.sha256(online).hexdigest()
        offer = self._action("resources/font", expected=new_hash, url=url)
        with mock.patch.object(
            transfer, "request", return_value=(200, {}, online)
        ) as get:
            self._action("fonts/install", offer=offer["offer"])
        get.assert_called_once_with(url, release.MAX_FONT)
        self.assertEqual(release.load_font(self.root)[0]["license"], "second")
        folder = self.root / "resources/fonts"
        self.assertNotIn(url.encode(), (folder / "current.json").read_bytes())
        (folder / (new_hash + ".font")).write_bytes(b"altered")
        self.assertEqual(release.load_font(self.root)[0]["license"], "lab")

    def test_missing_glyph_rejected_by_manager(self):
        raw = self._pack(mapping={"a": 65535})
        offer = self._action(
            "resources/font",
            expected=hashlib.sha256(raw).hexdigest(),
            size=len(raw),
        )
        with self.assertRaises(codec.Rejected):
            self._action(
                "fonts/file", offer=offer["offer"], binary=bytearray(raw)
            )
        self.assertFalse((self.root / "resources").exists())

    def test_wrong_digest_format_and_license(self):
        raw = self._pack()
        for value in ("", "x" * 64):
            with self.assertRaises(ValueError):
                self._action("resources/font", expected=value, size=len(raw))
        with self.assertRaises(ValueError):
            self._action("resources/font", manifest={})
        offer = self._action("resources/font", expected="0" * 64, size=len(raw))
        with self.assertRaises(ValueError):
            self._action(
                "fonts/file", offer=offer["offer"], binary=bytearray(raw)
            )
        for bad in (
            self._pack(license=""),
            self._pack(unicode="bad"),
            self._pack(mapping={"a": 0}),
            raw + b"changed",
        ):
            with self.assertRaises(ValueError):
                release.install_font(
                    self.root,
                    hashlib.sha256(bad).hexdigest(),
                    bad,
                    system._write,
                )
        self.assertFalse((self.root / "resources").exists())
