"""Monitor iOS dependency and candidate checks, without invoking device services."""

import hashlib
import io
import json
import tarfile
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from _tools import build_monitor
from _tools import monitor_rsa as native

MANIFEST = b"""[package]
name = "idevice"
version = "0.1.69"
readme = "README.md"

[lib]
path = "src/lib.rs"

[features]
pair = ["dep:rsa", "dep:chrono"]
remote_pairing = ["dep:rsa", "dep:uuid"]

[dependencies.rsa]
version = "0.9"
features = ["sha2"]
optional = true

[dependencies.uuid]
version = "1"
optional = true
"""


REVIEWED = (
    MANIFEST.replace(b'"0.9"', b'"0.10.0"')
    .replace(b'features = ["sha2"]\n', b"")
    .replace(b'"src/lib.rs"', b'"../../build/idevice-0.1.69/src/lib.rs"')
    .replace(b'"README.md"', b'"../../build/idevice-0.1.69/README.md"')
)


def fixture_crate(leaf="Cargo.toml", *, symlink=False):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as archive:
        for name, payload in (
            (leaf, MANIFEST),
            ("src/lib.rs", b"pub fn test() {}"),
            ("README.md", b"Test"),
        ):
            entry = tarfile.TarInfo(native.PATCH_DIR + "/" + name)
            if symlink and name == leaf:
                entry.type = tarfile.SYMTYPE
                entry.linkname = "../outside"
            entry.size = len(payload)
            archive.addfile(entry, io.BytesIO(payload))
    return buf.getvalue()


class NativeTest(unittest.TestCase):
    def setUp(self):
        self.lab = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_package_rejects_unreviewed_native_inputs(self):
        with mock.patch.object(
            build_monitor, "native_fingerprint", return_value="0" * 64
        ):
            with self.assertRaisesRegex(ValueError, "一起复核"):
                build_monitor.build()
        self.assertEqual(
            build_monitor.native_fingerprint(build_monitor.APP),
            build_monitor.NATIVE_REVIEW,
        )

    def test_manifest_only_and_reject_drift(self):
        native.verify_manifest(MANIFEST, REVIEWED)
        for before, after in (
            (b'"0.9"', b'"0.10"'),
            (b"sha2", b"another"),
            (b"dep:rsa", b"other"),
        ):
            with self.assertRaises(ValueError):
                native.verify_manifest(
                    MANIFEST.replace(before, after), REVIEWED
                )
        for before, after in (
            (b'"0.10.0"', b'"0.9"'),
            (b"dep:uuid", b"dep:another"),
            (b"lib.rs", b"other.rs"),
        ):
            with self.assertRaises(ValueError):
                native.verify_manifest(
                    MANIFEST, REVIEWED.replace(before, after)
                )

    def test_stage_keeps_approved_features(self):
        original = (native.NATIVE / "Cargo.toml").read_text()
        native.check_project(original)
        for before, after in (
            ("remote_pairing", "pair"),
            ("false", "true"),
            ('path = "idevice"', 'path = "other"'),
        ):
            with self.assertRaises(ValueError):
                native.check_project(original.replace(before, after))

    def test_published_dependency_chain(self):
        lock = native.NATIVE / "Cargo.lock"
        self.assertEqual(native.check_lock(lock), ["0.10.0"])
        packages = tomllib.loads(lock.read_text())["package"]
        parents = [p for p in packages if p["name"] == "idevice"]
        self.assertEqual(len(parents), 1)
        self.assertEqual(parents[0]["version"], "0.1.69")
        self.assertNotIn("source", parents[0])
        self.assertIn("rsa", parents[0]["dependencies"])
        upstream = native.NATIVE / "idevice/Cargo.toml"
        manifest = tomllib.loads(upstream.read_text())
        self.assertIn("dep:rsa", manifest["features"]["remote_pairing"])
        self.assertEqual(
            manifest["dependencies"]["rsa"],
            {"optional": True, "version": "0.10.0"},
        )

    def test_unsafe_archives(self):
        for raw in (
            fixture_crate("../outside"),
            fixture_crate(symlink=True),
            fixture_crate("src/lib.rs"),
        ):
            with self.assertRaises(ValueError):
                native._sources(raw, REVIEWED)

    def test_prepare_refuses_to_overwrite_existing_sources(self):
        project = self.lab / "native"
        (project / "idevice").mkdir(parents=True)
        for leaf in ("Cargo.toml", "Cargo.lock"):
            (project / leaf).write_bytes((native.NATIVE / leaf).read_bytes())
        (project / "idevice/Cargo.toml").write_bytes(REVIEWED)
        raw = fixture_crate()
        cache = self.lab / "cache" / "index.crates.io-fixture"
        cache.mkdir(parents=True)
        leaf = native.PATCH_DIR + ".crate"
        (cache / leaf).write_bytes(raw)
        with mock.patch.dict(
            native.CRATES, {leaf: hashlib.sha256(raw).hexdigest()}
        ):
            native.prepare(project, cache.parent)
            folder = self.lab / "build" / native.PATCH_DIR
            self.assertFalse((folder / "Cargo.toml").exists())
            source = folder / "src/lib.rs"
            self.assertEqual(source.read_bytes(), b"pub fn test() {}")
            source.write_bytes(b"altered")
            with self.assertRaises(FileExistsError):
                native.prepare(project, cache.parent)
            self.assertEqual(source.read_bytes(), b"altered")
            folder.rename(self.lab / "preserved")
            folder.symlink_to(self.lab / "preserved", target_is_directory=True)
            with self.assertRaises(ValueError):
                native.prepare(project, cache.parent)

    def test_verify_checks_each_binary_and_license_inventory(self):
        files = self.lab / "monitor-go/assets"
        assets = self.lab / "shipped"
        for location in (files, assets):
            (location / "bin").mkdir(parents=True)
            for arch in ("armv7", "aarch64"):
                (location / "bin" / ("ios-" + arch)).write_text(arch)
        packages = [
            dict(name="rsa", version="0.10.0", license="MIT OR Apache-2.0")
        ]
        (self.lab / "candidate.json").write_text(
            json.dumps(dict(packages=packages))
        )
        notice = assets / "NOTICES"
        notice.write_text("inventory\n\nrsa 0.10.0  MIT OR Apache-2.0\n\nterms")
        native.verify_candidate(self.lab, assets)
        for arch in ("armv7", "aarch64"):
            binary = assets / "bin" / ("ios-" + arch)
            binary.write_text("previous")
            with self.assertRaisesRegex(ValueError, arch):
                native.verify_candidate(self.lab, assets)
            binary.write_text(arch)
        notice.write_text("inventory\n\nrsa 0.9.10  MIT OR Apache-2.0\n\nterms")
        with self.assertRaisesRegex(ValueError, "许可"):
            native.verify_candidate(self.lab, assets)

    def test_lock_requires_fixed_release_and_checksum(self):
        path = self.lab / "Cargo.lock"

        def package(v):
            return (
                '[[package]]\nname = "rsa"\nversion = "' + v + '"\n'
                'source = "registry+https://github.com/rust-lang/crates.io-index"\n'
                'checksum = "' + native.CRATES["rsa-0.10.0.crate"] + '"\n'
            )

        good = package("0.10.0")
        path.write_text(good)
        self.assertEqual(native.check_lock(path), ["0.10.0"])
        for invalid in (
            "package=[]",
            package("0.10.0-rc.1"),
            package("0.9.10"),
            good + package("0.9.10"),
            good + good,
            good.replace(native.CRATES["rsa-0.10.0.crate"], "0" * 64),
            good.replace("registry+", "git+"),
            good.replace("checksum", "wrong"),
        ):
            path.write_text(invalid)
            with self.assertRaises(ValueError):
                native.check_lock(path)

    def test_cargo_tree_rejects_a_second_unfixed_copy(self):
        with mock.patch.object(
            native, "_run", return_value="rsa v0.10.0\nrsa v0.9.10\n"
        ) as run:
            with self.assertRaises(ValueError):
                native._tree(self.lab, native.TARGETS[0])
            self.assertIn("--frozen", run.call_args.args[0])

    def test_missing_or_changed_cache_never_publishes_candidate(self):
        path = self.lab / "cache" / "index.crates.io-fixture"
        path.mkdir(parents=True)
        for leaf in native.CRATES:
            (path / leaf).write_bytes(fixture_crate())
        with (
            mock.patch.object(native, "_run", side_effect=FileNotFoundError),
            mock.patch.object(
                native.subprocess, "run", side_effect=AssertionError
            ),
        ):
            with self.assertRaisesRegex(ValueError, "摘要不符"):
                native.stage(self.lab / "candidate", path.parent)
            self.assertFalse((self.lab / "candidate").exists())
