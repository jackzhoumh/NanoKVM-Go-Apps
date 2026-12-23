"""Transactional installer and retained, ownership-checked service remover."""

from __future__ import annotations

import argparse
import json
import os
import pwd
import shutil
import stat
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

if __name__ == "__main__" and sys.flags.isolated:
    # The external remover and the ZIP each carry their own trusted package.
    here = Path(__file__).resolve()
    base = here.parent if here.name == "remove.py" else here.parents[1]
    sys.dont_write_bytecode = True
    package = base / "shared"
    for item in (base, package, *package.glob("*.py")):
        info = item.lstat()
        if item.resolve() != item or info.st_uid != 0 or info.st_mode & 0o022:
            sys.exit("公共部署文件归属不符")
    if not (package / "__init__.py").is_file():
        sys.exit("缺少公共部署文件")
    sys.path.insert(0, str(base))

from shared import (
    cleanup,
    deployment,
    home,
    ownership,
    quota,
    relocate,
    schedule,
    setup,
    shortcut,
    storage,
    webport,
)

APP = Path("/kvmcomm/apps/voice-record")
PACKAGE = "io.github.jackzhoumh.voice_record"
NAME = "voice-record.service"
AUTHORITY = "voice-record-mcp.service"
SETUP = "voice-record-setup.service"
UNITS = Path("etc/systemd/system")
BOOT = "voice-record-boot.service"
WANTS = UNITS / "multi-user.target.wants" / BOOT
LINK = "../" + BOOT
LEGACY = WANTS.parent / NAME
PRIVATE = Path("etc/voice-record")
LAYOUT = home.Layout(APP.name)
OUTPUT = home.Layout(APP.name, recordings=True)
ADMIN = LAYOUT.admin.relative_to("/")
RECEIPT = ADMIN / "owner.json"
REMOVE = PRIVATE / "remove.py"
ROUTING = PRIVATE / "routing.py"
WATCH = "voice-record-watch.path"
CHECK = "voice-record-check.service"
MONITORS = cleanup.units(
    APP, "/usr/bin/python3 -I -B /etc/voice-record/remove.py"
)
LINKS = {WANTS.parent / unit: "../" + unit for unit in MONITORS}
JOURNAL = ADMIN / "dependencies.json"
OLD_RECEIPT = PRIVATE / RECEIPT.name
OLD_JOURNAL = PRIVATE / JOURNAL.name
STAGING = Path("var/cache/voice-record")
STATE = Path("var/lib/voice-record")
PROTECTED = Path("var/lib/private/voice-record")
RUNTIME = (Path("run/voice-record"), Path("run/voice-record-mcp"))
BOOT_UNIT = """[Unit]
Description=Check Voice Record startup preference
RequiresMountsFor=/kvmcomm/apps /home
After=local-fs.target voice-record-check.service
ConditionPathExists=/kvmcomm/apps/voice-record/main.py
ConditionPathExists=/etc/voice-record/remove.py

[Service]
Type=oneshot
RuntimeDirectory=voice-record-boot
RuntimeDirectoryMode=0700
ExecStart=/usr/bin/python3 -I -B /etc/voice-record/remove.py boot
UMask=0077
LimitCORE=0
TimeoutStartSec=180
"""
SERVICE = f"""[Unit]
Description=Voice Record background recorder
BindsTo={LAYOUT.unit} {OUTPUT.unit}
Requires={APP.name}-web-port.socket
After=network.target {LAYOUT.unit} {OUTPUT.unit} {APP.name}-web-port.socket
Wants=voice-record-mcp.service
ConditionPathExists=/kvmcomm/apps/voice-record/main.py

[Service]
Type=exec
EnvironmentFile=-/run/voice-record-boot/launch
DynamicUser=yes
RuntimeDirectory=voice-record
RuntimeDirectoryMode=0700
StateDirectory=voice-record voice-record-recordings
StateDirectoryMode=0700
WorkingDirectory=/kvmcomm/apps/voice-record
ExecStart=/usr/bin/python3 -B -s -m voice.bootstrap
PrivateDevices=yes
CapabilityBoundingSet=
Restart=on-failure
RestartSec=5
KillMode=mixed
TimeoutStopSec=45
"""
ASSISTANT = """[Unit]
Description=Voice Record local media authorization
After=voice-record.service
BindsTo=voice-record.service
PartOf=voice-record.service
ConditionPathExists=/kvmcomm/apps/voice-record/voice/firmware.py

[Service]
Type=exec
RuntimeDirectory=voice-record-mcp
BindReadOnlyPaths=/home/voice-record:/run/voice-record-mcp/usage:norbind
InaccessiblePaths=/run/voice-record-mcp/usage/data /run/voice-record-mcp/usage/recordings
RuntimeDirectoryMode=0755
ExecStart=/usr/bin/python3 -I -B /kvmcomm/apps/voice-record/voice/firmware.py
PrivateDevices=yes
CapabilityBoundingSet=CAP_CHOWN
Restart=on-failure
RestartSec=5
"""
HARDEN = """NoNewPrivileges=yes
TimeoutStartSec=45
ExecCondition=+/usr/bin/python3 -I -B /etc/voice-record/remove.py verify
ProtectSystem=strict
ProtectHome=yes
ProtectControlGroups=yes
ProtectKernelTunables=yes
PrivateTmp=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK
UMask=0077
LimitCORE=0
StandardOutput=null
StandardError=null
"""


def _runtime_files(*, paths_only: bool = False) -> dict[Path, bytes]:
    return {
        UNITS / OUTPUT.unit: OUTPUT.definition().encode(),
        UNITS / LAYOUT.unit: LAYOUT.definition().encode(),
        UNITS / BOOT: BOOT_UNIT.encode(),
        UNITS / NAME: (SERVICE + HARDEN).encode(),
        UNITS / AUTHORITY: (ASSISTANT + HARDEN).encode(),
        REMOVE: b"" if paths_only else Path(__file__).read_bytes(),
        PRIVATE
        / "shared/schedule.py": (
            b"" if paths_only else Path(schedule.__file__).read_bytes()
        ),
        ROUTING: (
            b""
            if paths_only
            else Path(__file__).with_name("routing.py").read_bytes()
        ),
        **{UNITS / k: v.encode() for k, v in MONITORS.items()},
        **{UNITS / k: v.encode() for k, v in webport.units(APP.name).items()},
        **{
            PRIVATE / "shared" / name: raw
            for name, raw in deployment.helpers(paths_only=paths_only).items()
        },
    }


def _require(condition: bool) -> None:
    if not condition:
        raise ValueError("resource conflict")


def _exists(path: Path) -> bool:
    return os.path.lexists(path)


_write = storage.write


def _mode(path: Path) -> int:
    return 0o644 if path.parent.name == "system" else 0o600


def _system(*args: str) -> None:
    if args == ("stop", NAME, AUTHORITY):
        warnings = cleanup.stop_services(NAME, AUTHORITY)
        if warnings:
            cleanup.verify_products(APP.name, OUTPUT.data)
            cleanup.settle_failures(warnings)
        webport.wait_for_requests(APP.name)
        return
    subprocess.run(
        ["/usr/bin/systemctl", *args],
        check=True,
        timeout=70,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _paths(legacy: bool = False, previous: bool = False) -> dict:
    paths = {
        "appId": PACKAGE,
        "appRoot": str(APP),
        "link": "/" + str(WANTS),
        "target": LINK,
        "data": ["/" + str(p) for p in (STATE, PROTECTED, *RUNTIME)],
    }
    if not legacy:
        paths["storage"] = LAYOUT.record(previous=previous)
    return paths


def _guard(parent: Path) -> None:
    ownership.trusted(parent, True)


def _code(app: Path) -> dict:
    """Binds the runtime to the installed application and its programs."""
    for parent in (app.parent, app, app / "voice"):
        _guard(parent)
    index = app / "app.json"
    _require(not index.is_symlink() and index.is_file())
    _require(json.loads(index.read_bytes())["app_id"] == PACKAGE)
    programs = [app / "main.py", *sorted((app / "voice").glob("*.py"))]
    if (app / "shared").exists():
        _guard(app / "shared")
        programs.extend(sorted((app / "shared").glob("*.py")))
    return ownership.inventory(app, programs)


def _setup_paths(legacy: bool = False) -> dict:
    return {
        "appId": PACKAGE,
        "task": SETUP,
        "cache": "/" + str(STAGING),
        "journal": "/" + str(OLD_JOURNAL if legacy else JOURNAL),
    }


def _rules():
    if Path(__file__).name == REMOVE.name:
        import routing
    else:
        from voice import routing
    return routing


class Deployment:
    """Accounts for the storage mount, services, link and external remover."""

    def __init__(self, root: Path, system=_system, *, check_job=False) -> None:
        self.check_job = check_job
        self.root = root
        self.system = system
        # Only installation needs replacement bytes. Other paths independently
        # hash the deployed objects against the protected installation receipt.
        self.files = _runtime_files(
            paths_only=Path(__file__).name == "remove.py"
        )
        self.layout = home.Layout(APP.name, root)
        self.shortcut = shortcut.Shortcut(self.layout)
        self.output = home.Layout(APP.name, root, recordings=True)
        self.receipt = root / RECEIPT
        self.link = root / WANTS
        self.app = root / APP.relative_to("/")

    def _journal(self) -> deployment.Journal:
        journal = deployment.Journal(
            self.root / "etc/voice-record-deployment.json",
            PACKAGE,
            {
                self.root / p
                for p in (
                    *self.files,
                    PRIVATE,
                    PRIVATE / "shared",
                    WANTS,
                    LEGACY,
                    *LINKS,
                    STAGING,
                    RECEIPT,
                    JOURNAL,
                    OLD_RECEIPT,
                    OLD_JOURNAL,
                )
            }
            | self.layout.resources()
            | self.shortcut.resources()
            | self.output.resources()
            | {
                self.layout.data / "recordings",
                self.layout.admin / webport.FILE,
                self.layout.data / "settings.json",
                self.layout.data / schedule.FILE,
            },
        )
        journal.before_finish = self._finish_removal
        if not self.check_job:
            journal.after_finish = lambda: self.system("daemon-reload")
        return journal

    def _finish_removal(self) -> None:
        # Retained data checks still need the standalone routing module.
        cleanup.expect_absent(
            {
                self.link,
                self.root / LEGACY,
                self.layout.entry,
                self.output.entry,
                self.layout.mount,
                self.output.mount,
                self.receipt,
                *(self.root / path for path in (*RUNTIME, STAGING)),
                *(
                    self.root / path
                    for path in self.files
                    if path.parent == UNITS and path.name not in MONITORS
                ),
            }
        )
        if _exists(self.layout.base):
            self._retained()
        if _exists(self.root / UNITS / WATCH):
            self.system("stop", WATCH)
        if self.check_job:
            cleanup.queue_reload(APP.name)

    def _resume(self, rollback: bool = False) -> None:
        journal = self._journal()
        if not journal.load():
            return
        if journal.data.get("committed"):
            journal.commit()
        elif not rollback and journal.data.get("activating"):
            # systemd may already have created StateDirectory. The complete
            # receipt owns this state. A retry must not discard that evidence.
            if _exists(self.app):
                self.verify()
            else:
                current = self._inspect()
                _require(bool(current and "watchLinks" in current))
            self.system("daemon-reload")
            journal.commit()
        elif journal.recover():
            self.system("daemon-reload")

    def clear_cache(self, legacy: bool = False, *, journal=None) -> None:
        """Clears only the registered root-owned transient wheel directory."""
        path = self.root / STAGING
        if not _exists(path):
            return
        _guard(path)
        _require(not path.stat().st_mode & 0o077)
        _require(not any(p.is_relative_to(path) for p in relocate.mounts()))
        source = self.root / OLD_RECEIPT if legacy else self.receipt
        receipt = json.loads(source.read_bytes())
        _require(receipt.get("setup") == _setup_paths(legacy))
        marker = path / "owner.json"
        if not _exists(marker):
            raise cleanup.Conflict(path)
        _require(ownership.record(marker, PACKAGE) == _setup_paths(legacy))
        _require({p.name for p in path.iterdir()} <= {"owner.json", "job"})
        job = path / "job"
        if _exists(job):
            _guard(job)
        if journal is not None:
            relocate.move(journal, path, None)
            return
        if _exists(job):
            shutil.rmtree(job)
        marker.unlink()
        path.rmdir()

    @contextmanager
    def staging(self):
        """Returns a private directory on disk, releasing it on every exit."""
        self.clear_cache()
        path = self.root / STAGING
        _guard(path.parent)
        path.mkdir(mode=0o700)
        _write(path / "owner.json", json.dumps(_setup_paths()).encode())
        try:
            job = path / "job"
            job.mkdir(mode=0o700)
            yield job
        finally:
            self.clear_cache()

    def verify(self, *, mounted: bool = False) -> None:
        """Checks the deployed code and, at service start, the active mount."""
        record = self._inspect()
        _require(bool(record) and record.get("programs") == _code(self.app))
        _require(record.get("storage") == LAYOUT.record())
        if mounted:
            self.layout.check(mounted=True)
            self.output.check(mounted=True)

    def start(self, *, boot: bool) -> None:
        """Starts a verified instance on demand or by explicit boot preference."""
        _require(not _exists(self._journal().path))
        self.verify()
        if boot:
            if not _exists(self.layout.data / "settings.json"):
                return
            _, prefs = _rules().preferences(json.loads(self._settings()))
            if not prefs["autoStartEnabled"]:
                return
        if self.root == Path("/"):
            _check_units()
        deployment.launch_service(self.system, NAME, boot, self.root)

    def _inspect(self) -> dict | None:
        for p in (PRIVATE.parent, UNITS, WANTS.parent):
            _guard(self.root / p)
        tools = self.root / PRIVATE
        if _exists(tools):
            home.trusted(tools)
        old = _exists(self.root / OLD_RECEIPT)
        if old:
            _require(not _exists(self.layout.base))
        elif _exists(self.layout.base):
            if _exists(self.receipt):
                self.layout.check_home()
            else:
                self._retained()
        path = self.root / OLD_RECEIPT if old else self.receipt
        record = None
        unconditional = False
        previous = False
        if _exists(path):
            record = ownership.record(path, PACKAGE)
            _require(("storage" in record) != old)
            previous = record.get("storage") == LAYOUT.record(previous=True)
            paths = _paths(old, previous)
            unconditional = record.get("link") == "/" + str(LEGACY)
            if unconditional:
                paths.update(link="/" + str(LEGACY), target="../" + NAME)
            _require(all(record[k] == v for k, v in paths.items()))
        if record and "setup" in record:
            _require(record["setup"] == _setup_paths(old))
        else:
            _require(not _exists(self.root / STAGING))
            _require(not _exists(self.root / (OLD_JOURNAL if old else JOURNAL)))
        installed = bool(record and "files" in record)
        expected = set(self.files) if installed else set()
        helper = PRIVATE / "shared/port_policy.py"
        if installed and "/" + str(helper) not in record["files"]:
            expected.discard(helper)
            cleanup.expect_absent({self.root / helper})
        if (
            installed
            and "/" + str(PRIVATE / "shared/webport.py") not in record["files"]
        ):
            additions = {UNITS / key for key in webport.units(APP.name)}
            additions.add(PRIVATE / "shared/webport.py")
            cleanup.expect_absent({self.root / key for key in additions})
            expected -= additions
        if (
            installed
            and "/" + str(PRIVATE / "shared/schedule.py") not in record["files"]
        ):
            expected.discard(PRIVATE / "shared/schedule.py")
        if unconditional:
            expected.discard(UNITS / BOOT)
        if installed and "webShortcut" not in record:
            expected.discard(PRIVATE / "shared/shortcut.py")
        watched = installed and "watchLinks" in record
        if watched:
            _require(
                record["watchLinks"]
                == {"/" + str(k): v for k, v in LINKS.items()}
            )
            _require(type(record["appsParent"]) is int)
        else:
            expected -= {UNITS / name for name in MONITORS}
            expected -= {ROUTING, PRIVATE / "shared/cleanup.py"}
        for rel, target in LINKS.items():
            link = self.root / rel
            if watched:
                _require(link.is_symlink() and os.readlink(link) == target)
            else:
                _require(not _exists(link))
        ext = tools / "shared"
        if old or previous or not installed:
            _require(
                not _exists(self.output.entry)
                and not _exists(self.output.mount)
            )
        if old or previous:
            _require(not _exists(self.output.data))
            expected.discard(UNITS / OUTPUT.unit)
            expected = {
                p
                for p in expected
                if p.parent != PRIVATE / "shared"
                or p.stem in deployment.HOME_HELPERS
            }
        elif record:
            self.output.check_home()
            _require(not _exists(self.layout.data / "recordings"))
            if installed:
                self.output.check()
        if old:
            expected.discard(UNITS / LAYOUT.unit)
            helpers = (
                deployment.OLD_HELPERS
                if installed
                and any(
                    key.startswith("/etc/voice-record/shared/")
                    for key in record["files"]
                )
                else ()
            )
            expected = {
                rel
                for rel in expected
                if rel.parent != PRIVATE / "shared" or rel.stem in helpers
            }
        else:
            _require(not _exists(self.root / OLD_JOURNAL))
            if installed:
                self.layout.check()
            else:
                _require(not _exists(tools))
                for rel in (STATE, PROTECTED):
                    _require(not _exists(self.root / rel))
        if installed:
            _require(set(record["files"]) == {"/" + str(r) for r in expected})
            link = self.root / LEGACY if unconditional else self.link
            _require(
                link.is_symlink() and os.readlink(link) == record["target"]
            )
            _require(
                not _exists(self.link if unconditional else self.root / LEGACY)
            )
        else:
            cleanup.expect_absent({self.link, self.root / LEGACY})
            for rel in RUNTIME:
                _require(not _exists(self.root / rel))
        names = {r.name for r in expected if r.parent == PRIVATE / "shared"}
        if names:
            home.trusted(ext)
            _require({p.name for p in ext.iterdir()} == names)
        else:
            _require(not _exists(ext))
        table = relocate.mounts()
        for rel in self.files:
            path = self.root / rel
            if rel in expected:
                _require(
                    ownership.observe(path, table=table)
                    == {
                        "kind": "file",
                        "mode": _mode(path),
                        "sha256": record["files"]["/" + str(rel)],
                    }
                )
            else:
                _require(not _exists(path))
        return record

    def _migrate(self, tx: deployment.Journal) -> None:
        old = self.root / OLD_JOURNAL
        self.clear_cache(legacy=True)
        self.layout.prepare(tx, legacy=True)
        if _exists(old):
            tx.file(self.root / JOURNAL, setup.migrated(old, PACKAGE))
            tx.remove(old)
        tx.remove(self.root / OLD_RECEIPT)

    def install(self) -> None:
        """Checks ownership and restores files on activation error."""
        self._resume()
        old = self._inspect()
        info = _paths() | {
            "webShortcut": (old or {}).get("webShortcut"),
            "setup": _setup_paths(),
            "appsParent": self.app.parent.stat().st_ino,
            "watchLinks": {"/" + str(k): v for k, v in LINKS.items()},
            "programs": _code(self.app),
            "files": {
                "/" + str(p): ownership.digest(data)
                for p, data in self.files.items()
            },
        }
        if old == info:
            self.shortcut.refresh(self._journal(), self.receipt, old)
            self.system("start", WATCH)
            self.system("is-active", WATCH)
            return
        prior = bool(old and "files" in old)
        legacy = bool(old and "storage" not in old)
        previous = bool(
            old and old.get("storage") == LAYOUT.record(previous=True)
        )
        journal = self._journal()
        journal.begin("upgrade" if prior else "install")
        try:
            if prior:
                self.system("stop", NAME, AUTHORITY)
                if not legacy:
                    if not previous:
                        self.system("stop", self.output.unit)
                        _require(not self.output.check())
                    self.system("stop", self.layout.unit)
                    _require(not self.layout.check())
            if legacy:
                self._migrate(journal)
            elif not old:
                if _exists(self.layout.base):
                    self._retained()
                    if not _exists(self.layout.admin):
                        journal.mkdir(self.layout.admin)
                    if not _exists(self.layout.data):
                        journal.mkdir(self.layout.data)
                else:
                    self.layout.prepare(journal)
            if (
                (not old and not _exists(self.output.data))
                or previous
                or legacy
            ):
                source = self.layout.data / "recordings"
                if _exists(source):
                    _require(source.is_dir() and not source.is_symlink())
                    relocate.move(journal, source, self.output.data)
                else:
                    journal.mkdir(self.output.data)
                self.output.check_home()
            if not prior or legacy:
                self.layout.attach(journal)
            if not prior or legacy or previous:
                self.output.attach(journal)
            for directory in (PRIVATE, PRIVATE / "shared"):
                if not _exists(self.root / directory):
                    journal.mkdir(self.root / directory)
            journal.install_files(
                {
                    self.root / rel: (raw, _mode(rel))
                    for rel, raw in self.files.items()
                },
                (
                    {
                        str(self.root / name.lstrip("/")): value
                        for name, value in old["files"].items()
                    }
                    if prior
                    else {}
                ),
                _write,
            )
            if prior and old["link"] == "/" + str(LEGACY):
                journal.remove(self.root / LEGACY)
            if not prior or old["link"] != info["link"]:
                journal.link(self.link, LINK)
            if not prior or "watchLinks" not in old:
                for link, target in LINKS.items():
                    journal.link(self.root / link, target)
            info["webShortcut"] = webport.install_entry(
                self.layout, journal, info["webShortcut"]
            )
            journal.file(
                self.receipt,
                storage.encode(info),
                replace=bool(old and not legacy),
            )
            self.verify()
            journal.activating()
            self.system("daemon-reload")
            self.system("start", WATCH)
            self.system("is-active", WATCH)
        except BaseException:
            if journal.data.get("activating"):
                self.system(
                    "stop",
                    NAME,
                    AUTHORITY,
                    WATCH,
                    self.layout.unit,
                    self.output.unit,
                )
                _require(not self.layout.check())
                _require(not self.output.check())
                if not old and (
                    any(self.output.data.iterdir())
                    or self.output.data.stat().st_uid != os.geteuid()
                    or any(self.layout.data.iterdir())
                    or self.layout.data.stat().st_uid != os.geteuid()
                ):
                    # A first launch already wrote private files. Keep the
                    # complete receipt until ordinary removal retains them.
                    journal.commit()
                    self.remove()
                    raise
            self._resume(rollback=True)
            if prior:
                if "watchLinks" in old:
                    self.system("start", WATCH)
            raise
        journal.commit()

    def _settings(self) -> bytes:
        """Validates a saved preference without importing any media library."""
        path = self.layout.data / "settings.json"
        cleanup.private_file(path, 65536)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            meta = os.fstat(fd)
            _require(
                stat.S_ISREG(meta.st_mode)
                and os.path.samestat(meta, path.lstat())
            )
            raw = stream.read(65537)
            _require(len(raw) == meta.st_size <= 65536)
        _rules().preferences(json.loads(raw))
        return raw

    def _products(self) -> bool:
        """Never transforms an index or tries to decode an interrupted take."""
        output = self.output.data
        home.check_data(output)
        used = False
        rules = _rules()
        for folder in output.iterdir():
            if folder.is_symlink():
                raise ValueError("unsafe recording")
            if folder.is_file() and folder.name.endswith(".partial"):
                cleanup.private_file(folder, quota.PRODUCT)
            else:
                if not rules.TAKE_ID.fullmatch(folder.name):
                    raise cleanup.Conflict(output)
                home.check_data(folder)
                for path in folder.iterdir():
                    if not rules.product_file(path.name):
                        raise cleanup.Conflict(output)
                    cleanup.private_file(path, quota.PRODUCT)
            used = True
        return used

    def _retained(self) -> None:
        """Rejects unmarked or foreign content before a compact reinstall."""
        base = self.layout.base
        data = self.layout.data
        output = self.output.data
        cleanup.verify_mark(base, PACKAGE)
        keep_port = webport.retained(self.layout)
        allowed = {data, output}
        if keep_port:
            allowed.add(self.layout.admin)
            cleanup.check_tree(
                self.layout.admin, {self.layout.admin / webport.FILE}
            )
        cleanup.check_tree(base, allowed)
        _require(_exists(data) or _exists(output) or keep_port)
        if _exists(data):
            home.check_data(data)
            cleanup.check_tree(
                data, {data / "settings.json", data / schedule.FILE}
            )
            calendar = schedule.read_file(data)
            if _exists(data / "settings.json"):
                self._settings()
            else:
                _require(calendar is not None)
        if _exists(output):
            _require(self._products())

    def check(self) -> None:
        """Detects complete removal, leaving a present replacement untouched."""
        self._resume()
        current = self._inspect()
        if not current or "watchLinks" not in current:
            return
        if cleanup.absent(self.app, current["appsParent"]):
            self.remove(automatic=True)
            return
        try:
            self.verify()
        except (OSError, ValueError, KeyError):
            self.system("stop", NAME, AUTHORITY)
            raise
        self.shortcut.refresh(self._journal(), self.receipt, current, boot=True)

    def _keep(self, journal: deployment.Journal, purge: bool) -> None:
        base = self.layout.base
        data = self.layout.data
        output = self.output.data
        config = data / "settings.json"
        admin = self.layout.admin
        keep_port = webport.retained(self.layout, purge)
        cleanup.check_tree(base, {data, output, admin})
        cleanup.check_tree(
            admin, {self.receipt, admin / webport.FILE, self.root / JOURNAL}
        )
        if _exists(self.root / JOURNAL):
            ownership.record(self.root / JOURNAL, PACKAGE)
        cleanup.check_tree(
            data,
            {
                config,
                data / schedule.FILE,
                data / "web.pem",
                data / "startup-checks.json",
                data / "logs",
            },
        )
        calendar = schedule.read_file(data)
        if purge:
            calendar = None
        quota.log_files(data)
        for path in (config, data / "web.pem", data / "startup-checks.json"):
            if _exists(path):
                cleanup.private_file(path, 65536)
        settings = self._settings() if not purge and _exists(config) else None
        products = self._products()
        if (
            not keep_port
            and not products
            and settings is None
            and calendar is None
        ):
            relocate.move(journal, base, None)
            return
        cleanup.mark(base, PACKAGE)
        if keep_port:
            journal.remove(self.receipt)
            if _exists(self.root / JOURNAL):
                journal.remove(self.root / JOURNAL)
        else:
            relocate.move(journal, admin, None)
        relocate.move(journal, data, None)
        if settings is not None or calendar is not None:
            journal.mkdir(data)
        if calendar is not None:
            journal.file(data / schedule.FILE, calendar)
            _require(schedule.read_file(data) == calendar)
        if settings is not None:
            journal.file(config, settings)
            _require(self._settings() == settings)
        if not products:
            relocate.move(journal, output, None)

    def remove(self, *, purge: bool = False, automatic: bool = False) -> None:
        """Stops both services and removes only verified application resources."""
        self._resume()
        current = self._inspect()
        if not current or "files" not in current:
            return
        _require(current.get("storage") == LAYOUT.record())
        _require("watchLinks" in current)
        tools = self.root / PRIVATE
        helpers = [self.root / p for p in self.files if PRIVATE in p.parents]
        cleanup.check_files(tools, set(helpers))
        self.system("stop", NAME, AUTHORITY)
        self.system("stop", self.layout.unit, self.output.unit)
        _require(self._inspect() == current)
        cleanup.expect_absent({self.root / p for p in RUNTIME})
        if automatic and _exists(self.app):
            return
        journal = self._journal()
        journal.begin("remove")
        try:
            journal.data["purge"] = purge
            self.shortcut.retire(journal, current)
            journal.defer([self.root / rel for rel in LINKS])
            journal.defer([self.root / UNITS / name for name in MONITORS])
            cleanup.retire_tools(journal, helpers, tools)
            self.clear_cache(journal=journal)
            self.output.detach(journal)
            self.layout.detach(journal)
            journal.remove(self.link)
            for rel in self.files:
                if rel.parent == UNITS and rel.name not in MONITORS:
                    journal.remove(self.root / rel)
            with quota.product_writer(self.output.data):
                self._keep(journal, purge)
            self.system("daemon-reload")
        except BaseException:
            self._resume()
            raise
        journal.commit()


def _preflight() -> None:
    _require(
        APP.resolve() == APP and Path(__file__) == APP / "voice/install.py"
    )
    for parent in (APP.parent, APP, APP / "voice", APP / "shared"):
        _guard(parent)
    for f in APP.rglob("*"):
        info = f.lstat()
        _require(
            not f.is_symlink()
            and info.st_uid == 0
            and not info.st_mode & 0o022
            and (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode))
        )
    _require(json.loads((APP / "app.json").read_bytes())["app_id"] == PACKAGE)
    if not any(_exists(Path("/") / p) for p in (RECEIPT, OLD_RECEIPT)):
        try:
            pwd.getpwnam("voice-record")
        except KeyError:
            pass
        else:
            raise ValueError("identity conflict")
    _check_units()


def _check_units() -> None:
    paths = subprocess.check_output(
        ["/usr/bin/systemd-analyze", "unit-paths"], text=True, timeout=10
    )
    deployment.check_units(
        (
            NAME,
            BOOT,
            AUTHORITY,
            SETUP,
            APP.name + "-reload.service",
            LAYOUT.unit,
            OUTPUT.unit,
            *MONITORS,
            *webport.units(APP.name),
        ),
        map(Path, paths.splitlines()),
        owned=Path("/") / UNITS,
        transient=(SETUP, APP.name + "-reload.service"),
    )
    for tool in ("systemd-run", "systemctl", "python3"):
        _require(os.access("/usr/bin/" + tool, os.X_OK))


def main() -> None:
    """Runs a fixed deployment action or one authorized touchscreen job."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=(
            "install",
            "remove",
            "verify",
            "web-port",
            "setup",
            "check",
            "boot",
            "start",
        ),
    )
    parser.add_argument("operation", nargs="?")
    parser.add_argument("approval", nargs="?")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--keep", action="store_true")
    mode.add_argument("--purge-confirmed", action="store_true")
    args = parser.parse_args()
    if args.action != "remove" and (args.keep or args.purge_confirmed):
        parser.error("配置选项仅用于卸载")
    if args.action != "setup" and (
        args.operation is not None or args.approval is not None
    ):
        parser.error("无效操作")
    os.umask(0o077)
    try:
        _require(os.geteuid() == 0)
        deploy = Deployment(
            Path("/"),
            check_job=args.action == "check"
            and cleanup.running_check(APP.name),
        )
        if args.action == "web-port":
            webport.serve(deploy)
            return
        if args.action == "verify":
            deploy.verify(mounted=True)
            return
        with deployment.exclusive(
            PACKAGE, wait=90 if args.action in ("install", "boot") else 0
        ):
            if args.action == "install":
                _preflight()
                deploy.install()
                print("Voice Record 已部署，首次补装请在触屏确认")
            elif args.action in ("boot", "start"):
                deploy.start(boot=args.action == "boot")
            elif args.action == "check":
                deploy.check()
            elif args.action == "setup":
                deploy.verify()
                deployment.setup_runtime(deploy.app)
                from shared import lifecycle

                from voice import firmware, setup

                _require(args.operation in setup.ACTIONS)
                with lifecycle.hold(firmware.PANEL, "setup"):
                    setup.Job(deploy).run(args.operation, args.approval)
            else:
                deploy.remove(purge=args.purge_confirmed)
                print("已清理外置安装，保留录音。请在原厂页面移除应用。")
    except cleanup.Conflict as error:
        sys.exit(str(error))
    except OSError as error:
        if args.action == "check" and error.errno in cleanup.RETRY:
            sys.exit(75)
        sys.exit("操作未完成，请核对服务、空间和归属。")
    except Exception:  # noqa: BLE001 - keep deployment details private
        sys.exit("操作未完成，请核对部署路径、资源归属和服务状态。")


if __name__ == "__main__":
    main()
