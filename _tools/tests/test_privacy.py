"""Regression tests using transient files, synthetic values and ZIPs."""

import datetime
import hashlib
import io
import json
import os
import pathlib
import secrets
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

from _tools import app_archive, guidance, privacy_rules

_ROOT = pathlib.Path(__file__).resolve().parents[2]
_APP = "example-app"
_ARCHIVE = f"{_APP}-1.0.0.zip"
_TEMPLATE = (_ROOT / "_template/app.json").read_text(encoding="utf-8")
_MANIFEST = json.loads(
    _TEMPLATE.replace("<app_name>", _APP.replace("-", "_")).replace(
        "<display_name>", "Example"
    )
)


def _home_path(*parts: str) -> str:
    """Builds sample paths at runtime so this source can be scanned too."""
    return pathlib.PurePosixPath("/home", *parts).as_posix()


def _package(
    entries: dict[str, bytes] | None = None,
    manifest: dict | None = None,
    comment: bytes = b"",
) -> bytes:
    """Produces a deterministic upload package entirely in memory."""
    files = {
        f"{_APP}/main.py": b"import appbase\n",
        f"{_APP}/app.json": json.dumps(manifest or _MANIFEST).encode(),
    }
    files.update(entries or {})
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.comment = comment
        for name, content in files.items():
            archive.writestr(zipfile.ZipInfo(name), content)
    return stream.getvalue()


class ContentTest(unittest.TestCase):
    """Checks text, escaped configuration, binary strings and image metadata."""

    def test_private_data(self):
        value = secrets.token_hex(12)
        stamp = datetime.datetime.now().replace(microsecond=0)
        ipv6_prefix = "2001:db8"
        host = 1
        samples = (
            _home_path(value, "work"),
            chr(68) + ":\\" + "Users\\" + value,
            "\\" * 2 + value + "\\" + "share",
            value + "@" + "example.invalid",
            stamp.isoformat(),
            stamp.strftime("%H:%M"),
            stamp.strftime("%Y%m%d_%H%M%S"),
            f"192.0.2.{host}",
            f"{ipv6_prefix}::{host}",
            f"::{host}",
            ":".join(["ab"] * 6),
            "username" + "=" + value,
            "user_name" + "=" + value,
            "api_key" + "=" + value,
            "accessToken" + "=" + value,
            "clientSecret" + "=" + value,
            "MCP_KEY" + "=" + value,
            "-----BEGIN " + "PRIVATE KEY-----",
            "ghp_" + value,
            "Authorization" + ": Bearer " + value,
            "https://" + value + "@example.invalid",
        )
        for number, sample in enumerate(samples):
            with self.subTest(number=number):
                issues = privacy_rules.text_issues(sample)
                self.assertTrue(issues)
                self.assertNotIn(value, str(issues))

    def test_public_contract(self):
        for sample in (
            "/home/ai-dashboard/",
            "/home/ai-dashboard/admin/",
            "/home/ai-dashboard/data",
            "/home/ai-dashboard/data/logs/",
            "/home/ai-dashboard/history/",
            "/home/dice-go/history/rolls.sqlite",
            "/home/pet-go/",
            "/home/pet-go/data/logs/",
            "/home/pet-go/admin/",
            "/home/pet-go/history/home.sqlite",
            "/home/monitor-go/history/sample.idx",
            "/home/monitor-go/data/logs/",
            "/home/monitor-go/admin/owner.json",
            "/home/dice-go/data/logs/",
            "/home/dice-go/admin/owner.json",
            "/home/voice-record/recordings/",
            "/home/voice-record/data/logs/",
            "/home/clash-go/admin/sequence.json",
            "/home/voice-record/admin/dependencies.json",
            "/home/clash-go/data/revisions/",
            "/home/clash-go/admin/device.key",
            "/home/clash-go/recovery/install.json",
            "https://github.com/sipeed/NanoKVM-Go-Apps/tree/base",
            "assets/icon.png",
            "/kvmcomm/apps",
            "/dev/input/event0",
            "api_key = ctx.env.get('API_KEY')",
            'access_token = ctx.env["TOKEN"]',
            "def configure(token: str) -> None:",
            "https://example.invalid" + _home_path("demo"),
            "time.monotonic()",
            r"\\:\\0",
            "v1.0.0",
            json.dumps(_MANIFEST),
        ):
            self.assertFalse(privacy_rules.text_issues(sample))

    def test_device_homes_are_exact_and_confined(self):
        for app, leaf in (
            ("ai-dashboard", "history/../data"),
            ("ai-dashboard", "data/logs/private"),
            ("ai-dashboard", "admin/secret"),
            ("ai-dashboard", "data-copy"),
            ("ai-dashboard-old", "data"),
            ("AI-dashboard", "admin"),
            ("pet-go", "history/../other"),
            ("pet-go", "recordings"),
            ("pet-go", "recovery"),
            ("pet-go", "history-copy"),
            ("pet-go-old", "data"),
            ("Pet-go", "admin"),
        ):
            with self.subTest(app=app, leaf=leaf):
                self.assertTrue(
                    privacy_rules.text_issues(_home_path(app, leaf))
                )
        base = "/home/clash-go"
        for suffix in (
            "-copy",
            "/../other",
            "/.ssh",
            "/data/../../private",
            "/admin/./file",
            "/admin/%2e%2e/file",
            "/desktop",
            "/data//file",
        ):
            self.assertTrue(privacy_rules.text_issues(base + suffix))
        self.assertTrue(privacy_rules.text_issues(base.upper()))
        self.assertTrue(privacy_rules.text_issues(base.replace("home", "HOME")))
        self.assertTrue(
            privacy_rules.text_issues(_home_path("voice-record", "recovery"))
        )
        self.assertTrue(privacy_rules.text_issues(base + " " + base + "-tmp"))

    def test_reviewed_components_require_exact_path_and_digest(self):
        for name in privacy_rules._REVIEWED:
            raw = (_ROOT / name).read_bytes()
            self.assertFalse(
                privacy_rules.content_issues(io.BytesIO(raw), name)
            )
            self.assertTrue(
                privacy_rules.content_issues(io.BytesIO(raw), name + "x")
            )
            self.assertTrue(
                privacy_rules.content_issues(io.BytesIO(raw + b"x"), name)
            )
        for part in ("../", "recordings", "admin/../foreign"):
            self.assertTrue(
                privacy_rules.text_issues(_home_path("dice-go", part))
            )

    def test_previous_license_is_only_valid_in_the_index(self):
        name = "dice-go/assets/licenses/d3"
        data = b"old license fixture"
        digest = hashlib.sha256(data).hexdigest()
        scan = privacy_rules.content_issues
        with mock.patch.dict(privacy_rules._INDEX_PINS, {name: digest}):
            self.assertTrue(scan(io.BytesIO(data), name))
            self.assertFalse(scan(io.BytesIO(data), name, indexed=True))
            self.assertTrue(scan(io.BytesIO(data + b"!"), name, indexed=True))

    def test_upstream_license_is_not_a_filename_exclusion(self):
        name = "clash-go/assets/licenses/diff"
        raw = (_ROOT / name).read_bytes()
        scan = privacy_rules.content_issues
        self.assertFalse(scan(io.BytesIO(raw), name))
        self.assertTrue(scan(io.BytesIO(raw), "extra/LICENSE"))
        self.assertTrue(scan(io.BytesIO(raw + b"x"), name))
        self.assertTrue(scan(io.BytesIO(b"changed"), name))
        for path in privacy_rules._LICENSES:
            with self.subTest(path=path), (_ROOT / path).open("rb") as src:
                self.assertFalse(scan(src, path))

    def test_gallery_scans_decoded_images(self):
        import base64

        blob = b"\x89PNG\r\n\x1a\ntEXtIEND\xaeB\x60\x82"
        card = {"test": {"img": base64.b64encode(blob).decode()}}

        def scan():
            stream = io.BytesIO(("const data=" + json.dumps(card)).encode())
            result = privacy_rules.content_issues(
                stream, "docs/screenshots/web-menus.html"
            )
            stream.seek(0)
            self.assertEqual(
                result,
                privacy_rules.content_issues(
                    stream, "docs/screenshots/touchscreen-menus.html"
                ),
            )
            return result

        self.assertTrue(any("元数据" in s for s in scan()))
        card["test"]["img"] = "@unknown"
        self.assertTrue(scan())
        card["test"] = []
        self.assertTrue(scan())

    def test_binary_strings_and_block_boundary(self):
        value = "api_key" + "=" + secrets.token_hex(12)
        for data in (
            b"\xff\0" + value.encode("utf-16le"),
            b" " * (128 * 1024 - 4) + value.encode(),
            b"\x89PNG\r\n\x1a\n" + b"tIME",
            b"\xff\xd8" + b"Exif\0\0",
        ):
            self.assertTrue(privacy_rules.content_issues(io.BytesIO(data)))

    def test_private_env_defaults(self):
        for key, spec in (
            ("API_KEY", {"default": secrets.token_hex(8)}),
            ("MCP_KEY", {"value": secrets.token_hex(8)}),
            ("OTHER", {"secret": True, "value": secrets.token_hex(8)}),
        ):
            manifest = dict(_MANIFEST, env={key: spec})
            _, issues = privacy_rules.manifest_issues(
                json.dumps(manifest).encode(), _APP
            )
            self.assertTrue(issues)
        clean = dict(_MANIFEST, env={"API_KEY": {"secret": True}})
        _, issues = privacy_rules.manifest_issues(
            json.dumps(clean).encode(), _APP
        )
        self.assertFalse(issues)

    def test_metadata_and_invalid_manifests(self):
        for changes in (
            {"creator": secrets.token_hex(8)},
            {"create_time": datetime.date.today().isoformat()},
            {"app_id": "org.example.other"},
            {"name": ""},
            {"name": "<display_name>"},
            {"version": None},
            {"env": []},
        ):
            data = json.dumps(_MANIFEST | changes).encode()
            self.assertTrue(privacy_rules.manifest_issues(data, _APP)[1])
        for data in (b"\xff", b"[]", b'{"env": {}, "env": {}}'):
            self.assertTrue(privacy_rules.manifest_issues(data, _APP)[1])

    def test_project_publisher_and_directory_mapping(self):
        data = _TEMPLATE.replace("<app_name>", "multi_word_2").replace(
            "<display_name>", "Display name"
        )
        manifest, issues = privacy_rules.manifest_issues(
            data.encode(), "multi-word-2"
        )
        self.assertFalse(issues)
        self.assertEqual(manifest["creator"], "Zhou Minghao")
        self.assertEqual(
            manifest["app_id"], "io.github.jackzhoumh.multi_word_2"
        )
        self.assertTrue(privacy_rules.manifest_issues(data.encode(), _APP)[1])


class ArchiveTest(unittest.TestCase):
    """Audits runtime-only packages and both copies of ZIP metadata."""

    def test_valid(self):
        manifest = dict(
            _MANIFEST, icon="assets/icon.png", pre_script="scripts/setup.sh"
        )
        data = _package(
            {
                f"{_APP}/": b"",
                f"{_APP}/assets/icon.png": b"icon",
                f"{_APP}/lib/helpers.py": b"",
                f"{_APP}/scripts/setup.sh": b"exit 0",
            },
            manifest,
        )
        self.assertFalse(app_archive.check(io.BytesIO(data), _ARCHIVE))

    def test_invalid_layout(self):
        for path in (
            "main.py",
            "second/main.py",
            "/absolute.py",
            "../other.py",
            f"{_APP}/../escape.py",
            f"{_APP}/assets/.env",
            f"{_APP}/tests/test_app.py",
            f"{_APP}/appbase.py",
            f"{_APP}/README.md",
            f"{_APP}/scripts/unlisted.sh",
            f"{_APP}/scripts/unlisted.py",
            f"{_APP}/assets/cache.zip",
            f"{_APP}/assets/config.local.json",
            f"{_APP}/assets/log.tmp",
        ):
            with self.subTest(path=path):
                data = _package({path: b""})
                self.assertTrue(app_archive.check(io.BytesIO(data), _ARCHIVE))
        missing = _package(manifest=dict(_MANIFEST, icon="assets/icon.png"))
        self.assertTrue(app_archive.check(io.BytesIO(missing), _ARCHIVE))
        self.assertTrue(app_archive.check(io.BytesIO(_package()), "wrong.zip"))

    def test_package_requires_exact_project_identity(self):
        for changes in (
            {"app_id": "org.example.example_app"},
            {"app_id": "io.github.jackzhoumh.extra.example_app"},
            {"app_id": "io.github.jackzhoumh.other"},
            {"app_id": json.loads(_TEMPLATE)["app_id"]},
            {"creator": _MANIFEST["creator"].lower()},
        ):
            data = _package(manifest=_MANIFEST | changes)
            self.assertTrue(app_archive.check(io.BytesIO(data), _ARCHIVE))

    def test_private_content_and_metadata(self):
        private = secrets.token_hex(16).encode()
        data = _package({f"{_APP}/assets/data": b"password=" + private})
        for raw in (data, _package(comment=private), b"not a ZIP"):
            issues = app_archive.check(io.BytesIO(raw), _ARCHIVE)
            self.assertTrue(issues)
            self.assertNotIn(private.decode(), str(issues))

    def test_local_header_only(self):
        for field in (10, 28):
            data = bytearray(_package())
            struct.pack_into("<H", data, field, 1)
            self.assertTrue(app_archive.check(io.BytesIO(data), _ARCHIVE))

    def test_disguised_and_appended_content(self):
        payload = secrets.token_bytes(18)
        archive = _package()
        for data in (
            payload + archive,
            archive + payload,
            _package({f"{_APP}/assets/picture.png": archive}),
        ):
            self.assertTrue(app_archive.check(io.BytesIO(data), _ARCHIVE))

    def test_damaged_member(self):
        archive = _package().replace(b"import appbase", b"import invalid")
        self.assertTrue(app_archive.check(io.BytesIO(archive), _ARCHIVE))

    def test_special_entries(self):
        for kind in ("link", "extra", "time", "comment"):
            with self.subTest(kind=kind):
                stream = io.BytesIO(_package())
                item = zipfile.ZipInfo(f"{_APP}/assets/image")
                if kind == "link":
                    item.external_attr = stat.S_IFLNK << 16
                elif kind == "extra":
                    item.extra = struct.pack("<HH", 1, 0)
                elif kind == "time":
                    item.date_time = datetime.datetime.now().timetuple()[:6]
                else:
                    item.comment = secrets.token_bytes(8)
                with zipfile.ZipFile(stream, "a") as archive:
                    archive.writestr(item, b"data")
                self.assertTrue(app_archive.check(stream, _ARCHIVE))


class ProjectTest(unittest.TestCase):
    """Checks the command against disposable projects, with and without Git."""

    def setUp(self):
        super().setUp()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = pathlib.Path(temp.name)
        self.write(".gitignore", (_ROOT / ".gitignore").read_bytes())
        template = (_ROOT / "_template/.gitignore").read_bytes()
        self.write(f"{_APP}/.gitignore", template)
        self.write(f"{_APP}/main.py", b"import appbase")
        self.write(f"{_APP}/app.json", json.dumps(_MANIFEST).encode())

    def write(self, name: str, data: bytes) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def run_command(self, *args: str) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env["GIT_CONFIG_GLOBAL"] = os.devnull
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        return subprocess.run(
            args,
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def check(self, expected: int = 0) -> str:
        result = self.run_command(
            sys.executable,
            "-B",
            str(_ROOT / "_tools/check_privacy.py"),
            "--root",
            ".",
        )
        self.assertEqual(result.returncode, expected, result.stderr)
        self.assertNotIn(str(self.root), result.stderr + result.stdout)
        return result.stderr + result.stdout

    def test_dist_is_ignored_but_checked_locally(self):
        self.write(f"dist/{_ARCHIVE}", _package())
        self.assertIn("仅检查工作区", self.check())
        self.run_command("git", "init", "-q").check_returncode()
        for path in (
            "dist/",
            f"dist/{_ARCHIVE}",
            "dist/output.log",
            "dist/unpacked/file",
            "dist/archive.zip/file",
            "_sdk/other.py",
            "_sdk/__pycache__/appbase.pyc",
            "dist/.hidden.zip",
            "dist/app.tmp.zip",
            "dist/app.part.zip",
            "dist/nested/app.zip",
            "dist/app.zip.sha256",
            "backup.zip",
            "tmp/app.py",
            ".env",
            ".venv/bin/tool",
            f"{_APP}/dist/{_ARCHIVE}",
            f"{_APP}/runtime/data.json",
            f"{_APP}/test.pyc",
            f"{_APP}/tests/output/result.json",
            "screenshots/temporary.png",
            "docs/screenshots/frame.png",
            "docs/screenshots/other.html",
            "docs/screenshots/pet-go/frame.png",
            "docs/screenshots/ai-dashboard/preview.zip",
        ):
            result = self.run_command("git", "check-ignore", "--no-index", path)
            self.assertEqual(result.returncode, 0, path)
        for path in (
            f"{_APP}/.gitignore",
            f"{_APP}/app.json",
            f"{_APP}/main.py",
            f"{_APP}/assets/icon.png",
            "_sdk/appbase.py",
            "_sdk/appbase.pyi",
            "_template/.gitignore",
            "docs/AGENTS.md",
            "docs/screenshots/touchscreen-menus.html",
            "docs/screenshots/web-menus.html",
            "docs/screenshots/pet-go/touchscreen-menus.html",
            "docs/screenshots/ai-dashboard/touchscreen-menus.html",
        ):
            result = self.run_command("git", "check-ignore", "--no-index", path)
            self.assertEqual(result.returncode, 1, path)
        self.run_command("git", "add", ".").check_returncode()
        tracked = self.run_command("git", "ls-files", "--", "dist")
        tracked.check_returncode()
        self.assertEqual(tracked.stdout, "")
        self.assertIn("Git 索引", self.check())
        self.write(f"dist/{_ARCHIVE}", b"invalid")
        self.assertIn(f"[工作区] dist/{_ARCHIVE}", self.check(1))

    def test_credential_files_are_ignored_but_scanned(self) -> None:
        self.run_command("git", "init", "-q").check_returncode()
        names = (
            "credentials",
            "secrets",
            ".git-credentials",
            ".netrc",
            "_netrc",
            ".npmrc",
            ".pypirc",
        )
        paths = [path for name in names for path in (name, f"{_APP}/{name}")]
        for path in paths:
            self.write(path, b"")
        result = self.run_command("git", "check-ignore", "--no-index", *paths)
        result.check_returncode()
        self.assertEqual(set(result.stdout.splitlines()), set(paths))
        output = self.check(1)
        self.assertEqual(output.count("敏感配置文件"), len(paths))
        for name in names:
            self.assertNotIn(name, output)

    def test_forced_credential_is_reported_from_index(self) -> None:
        self.run_command("git", "init", "-q").check_returncode()
        path = f"{_APP}/.netrc"
        self.write(path, b"")
        self.run_command("git", "add", "-f", path).check_returncode()
        (self.root / path).unlink()
        output = self.check(1)
        self.assertIn("[Git 索引]", output)
        self.assertIn("移出索引", output)
        self.assertIn("敏感配置文件", output)
        self.assertNotIn(path, output)

    def test_app_state_is_excluded_without_hiding_resources(self) -> None:
        self.run_command("git", "init", "-q").check_returncode()
        apps = (
            "ai-dashboard",
            "clash-go",
            "dice-go",
            "monitor-go",
            "pet-go",
            "voice-record",
        )
        for app in apps:
            rules = f"{app}/.gitignore"
            self.write(rules, (_ROOT / rules).read_bytes())

        ignored = {
            ".agents/skills/local/SKILL.md",
            ".agents/skills/nanokvm-other/SKILL.md",
            ".agents/skills/nanokvm-review-ui/scripts/local.py",
            ".agents/skills/nanokvm-verify-release/config.json",
            ".agents/session.json",
            ".claude/settings.json",
            ".codex/config.toml",
            "node_modules/tool/index.js",
            "dice-go/tests/playwright-report/index.html",
            "ai-dashboard/native/ai-dashboard",
            "ai-dashboard/native/ai-dashboard.test",
            "ai-dashboard/native/host",
            "ai-dashboard/native/bin/host",
            "ai-dashboard/history/task.json",
            "clash-go/recovery/install.json",
            "dice-go/history/roll.json",
            "monitor-go/history/block.idx",
            "monitor-go/native/target/output",
            "pet-go/history/state.json",
        }
        tracked = {
            *guidance.SKILLS.values(),
            guidance.OVERRIDE,
            "docs/AGENTS.md",
            "ai-dashboard/native/main.go",
            "ai-dashboard/native/go.mod",
            "ai-dashboard/native/go.sum",
            "ai-dashboard/assets/bin/relay-armv7",
            "monitor-go/native/src/main.rs",
            "monitor-go/native/Cargo.lock",
            "monitor-go/assets/bin/ios-armv7",
            "monitor-go/assets/bin/ios-aarch64",
            "pet-go/assets/bin/epet-armv7.so",
            "pet-go/native/epet-x86_64.so",
            "voice-record/recovery/restore.py",
        }
        for app in (_APP, *apps):
            ignored.add(f"{app}/data/settings.json")
            ignored.add(f"{app}/admin/owner.json")
            tracked.add(f"{app}/assets/data/icon.png")
            tracked.add(f"{app}/tests/admin/test_ui.py")
        for path in ignored | tracked:
            self.write(path, b"")

        self.run_command("git", "add", ".").check_returncode()
        result = self.run_command("git", "ls-files")
        result.check_returncode()
        indexed = set(result.stdout.splitlines())
        self.assertEqual(ignored & indexed, set())
        self.assertEqual(tracked - indexed, set())

    def test_missing_app_rules(self):
        self.write(f"{_APP}/.gitignore", b"# No rules\n")
        self.assertIn(".gitignore", self.check(1))

    def test_unreadable_index(self):
        self.write(".git/HEAD", b"invalid")
        self.assertIn("检查未完成", self.check(2))

    def test_private_names_and_content_are_redacted(self):
        value = secrets.token_hex(12)
        self.write("notes.txt", ("password=" + value).encode())
        self.write(value + "@example.invalid", b"")
        self.write(".env", b"")
        output = self.check(1)
        self.assertIn("已隐藏路径", output)
        self.assertNotIn(value, output)

    def test_staged_only_content(self):
        self.run_command("git", "init", "-q").check_returncode()
        value = secrets.token_hex(12)
        self.write("notes.txt", ("api_key=" + value).encode())
        self.run_command("git", "add", ".").check_returncode()
        self.write("notes.txt", b"clean")
        output = self.check(1)
        self.assertIn("[Git 索引] notes.txt", output)
        self.assertNotIn(value, output)

    def test_forced_package_is_rejected_and_still_scanned(self):
        self.run_command("git", "init", "-q").check_returncode()
        value = secrets.token_hex(12)
        data = _package({f"{_APP}/assets/data": ("api_key=" + value).encode()})
        path = f"dist/{_ARCHIVE}"
        self.write(path, data)
        self.run_command("git", "add", "-f", path).check_returncode()
        self.write(path, _package())
        output = self.check(1)
        self.assertIn(f"[Git 索引] {path}", output)
        self.assertIn("移出索引", output)
        self.assertIn("身份或凭据", output)
        self.assertNotIn(value, output)

    def test_forced_ignored_file(self):
        self.run_command("git", "init", "-q").check_returncode()
        self.write("output.log", b"")
        self.run_command("git", "add", "-f", "output.log").check_returncode()
        self.assertIn("移出索引", self.check(1))

    def test_illegal_release_files(self):
        self.write("dist/nested/example.zip", _package())
        self.write("dist/debug.txt", b"")
        self.assertIn("正式应用 ZIP", self.check(1))

    def test_agent_link(self):
        self.write("docs/AGENTS.md", b"# Rules")
        (self.root / "AGENTS.md").symlink_to("docs/AGENTS.md")
        self.check()

    def test_only_registered_app_links(self):
        self.run_command("git", "init", "-q").check_returncode()
        for name, target in guidance.LINKS.items():
            self.write(guidance.TARGETS[name], b"# Rules")
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.symlink_to(target)
        self.run_command("git", "add", ".").check_returncode()
        self.check()
        link = self.root / "dice-go/AGENTS.md"
        for bad in ("../docs/pet-go/AGENTS.md", "../docs/dice-go",
                    "../docs/./dice-go/AGENTS.md", "../docs/AGENTS.md",
                    "../docs/../docs/dice-go/AGENTS.md",
                    str(self.root / "docs/dice-go/AGENTS.md")):
            with self.subTest(target=bad):
                link.unlink()
                os.symlink(bad, link)
                self.assertIn("[工作区]", self.check(1))
        link.unlink()
        link.symlink_to(guidance.LINKS["dice-go/AGENTS.md"])
        leaf = self.root / "docs/dice-go/AGENTS.md"
        leaf.unlink()
        self.assertIn("[工作区]", self.check(1))
        leaf.symlink_to("dice-go.md")
        self.write("docs/dice-go/dice-go.md", b"# Rules")
        self.assertIn("[工作区]", self.check(1))
        self.run_command("git", "add", ".").check_returncode()
        leaf.unlink()
        leaf.write_bytes(b"# Restored")
        report = self.check(1)
        self.assertIn("[Git 索引]", report)
        self.assertNotIn("[工作区]", report)

    def test_index_does_not_borrow_worktree_target(self):
        self.run_command("git", "init", "-q").check_returncode()
        self.write("docs/dice-go/AGENTS.md", b"# Rules")
        (self.root / "dice-go").mkdir()
        link = self.root / "dice-go/AGENTS.md"
        link.symlink_to("../docs/dice-go/AGENTS.md")
        self.run_command("git", "add", "dice-go/AGENTS.md").check_returncode()
        self.assertIn("[Git 索引]", self.check(1))
        self.run_command("git", "add", ".").check_returncode()
        self.check()
        extra = self.root / "extra.md"
        extra.symlink_to("../docs/dice-go/AGENTS.md")
        self.assertIn("[工作区]", self.check(1))

    def test_project_skill_privacy_both_snapshots(self):
        self.run_command("git", "init", "-q").check_returncode()
        path = guidance.SKILLS["nanokvm-review-ui"]
        value = secrets.token_hex(12)
        self.write(path, ("password=" + value).encode())
        self.run_command("git", "add", ".").check_returncode()
        self.write(path, b"public")
        report = self.check(1)
        self.assertIn("[Git 索引]", report)
        self.assertNotIn(value, report)
        self.run_command("git", "add", ".").check_returncode()
        self.write(".agents/skills/local/SKILL.md",
                   ("password=" + value).encode())
        self.assertIn("[工作区]", self.check(1))


if __name__ == "__main__":
    unittest.main()
