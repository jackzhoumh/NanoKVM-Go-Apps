"""Transactional installer and retained, ownership-checked service remover."""

from __future__ import annotations

import argparse
import json
import os
import pwd
import secrets
import stat
import subprocess
import sys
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
    storage,
    shortcut,
    webport,
)

APP = Path("/kvmcomm/apps/ai-dashboard")
PACKAGE = "io.github.jackzhoumh.ai_dashboard"
NAME = "ai-dashboard.service"
AUTHORITY = "ai-dashboard-info.service"
SETUP = "ai-dashboard-setup.service"
UNITS = Path("etc/systemd/system")
BOOT = "ai-dashboard-boot.service"
WANTS = UNITS / "multi-user.target.wants" / BOOT
MAIN_LINK = WANTS.parent / NAME
LINK = "../" + BOOT
PRIVATE = Path("etc/ai-dashboard")
LAYOUT = home.Layout(APP.name)
OUTPUT = home.Layout(APP.name, history=True)
ADMIN = LAYOUT.admin.relative_to("/")
RECEIPT = ADMIN / "owner.json"
MEMORY = ADMIN / "device.key"
REMOVE = PRIVATE / "remove.py"
RULES = PRIVATE / "rules.py"
WATCH = "ai-dashboard-watch.path"
CHECK = "ai-dashboard-check.service"
MONITORS = cleanup.units(
    APP, "/usr/bin/python3 -I -B /etc/ai-dashboard/remove.py"
)
LINKS = {WANTS.parent / unit: "../" + unit for unit in MONITORS}
JOURNAL = ADMIN / "dependencies.json"
STATE = Path("var/lib/ai-dashboard")
PROTECTED = Path("var/lib/private/ai-dashboard")
RUNTIME = (Path("run/ai-dashboard"), Path("run/ai-dashboard-info"))
BOOT_UNIT = """[Unit]
Description=Check the AI Dashboard startup preference at boot
RequiresMountsFor=/kvmcomm/apps /home
After=local-fs.target ai-dashboard-check.service
ConditionPathExists=/kvmcomm/apps/ai-dashboard/main.py
ConditionPathExists=/etc/ai-dashboard/remove.py

[Service]
Type=oneshot
RuntimeDirectory=ai-dashboard-boot
RuntimeDirectoryMode=0700
ExecStart=/usr/bin/python3 -I -B /etc/ai-dashboard/remove.py boot
UMask=0077
LimitCORE=0
TimeoutStartSec=120
"""
SERVICE = f"""[Unit]
Description=AI Dashboard account and gateway service
BindsTo={LAYOUT.unit} {OUTPUT.unit}
Requires={APP.name}-web-port.socket
After=network.target {LAYOUT.unit} {OUTPUT.unit} {APP.name}-web-port.socket
Wants=ai-dashboard-info.service
ConditionPathExists=/kvmcomm/apps/ai-dashboard/main.py

[Service]
Type=exec
EnvironmentFile=-/run/ai-dashboard-boot/launch
DynamicUser=yes
RuntimeDirectory=ai-dashboard
RuntimeDirectoryMode=0700
StateDirectory=ai-dashboard ai-dashboard-history
StateDirectoryMode=0700
LoadCredential=device.key:/home/ai-dashboard/admin/device.key
WorkingDirectory=/kvmcomm/apps/ai-dashboard
ExecStart=/usr/bin/python3 -B -s -m dashboard.server
PrivateDevices=yes
CapabilityBoundingSet=
Restart=on-failure
RestartSec=5
KillMode=mixed
TimeoutStopSec=45
"""
ASSISTANT = """[Unit]
Description=AI Dashboard local read-only storage accounting
After=ai-dashboard.service
BindsTo=ai-dashboard.service
PartOf=ai-dashboard.service
ConditionPathExists=/kvmcomm/apps/ai-dashboard/dashboard/info.py

[Service]
Type=exec
RuntimeDirectory=ai-dashboard-info
BindReadOnlyPaths=/home/ai-dashboard:/run/ai-dashboard-info/ai-dashboard-usage:norbind
InaccessiblePaths=/run/ai-dashboard-info/ai-dashboard-usage/data /run/ai-dashboard-info/ai-dashboard-usage/history
RuntimeDirectoryMode=0755
ExecStart=/usr/bin/python3 -I -B /kvmcomm/apps/ai-dashboard/dashboard/info.py
PrivateDevices=yes
CapabilityBoundingSet=CAP_CHOWN
Restart=on-failure
RestartSec=5
"""
HARDEN = """NoNewPrivileges=yes
TimeoutStartSec=45
ExecCondition=+/usr/bin/python3 -I -B /etc/ai-dashboard/remove.py verify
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
    ports = webport.units(APP.name)
    return {
        UNITS / OUTPUT.unit: OUTPUT.definition().encode(),
        UNITS / LAYOUT.unit: LAYOUT.definition().encode(),
        UNITS / NAME: (SERVICE + HARDEN).encode(),
        UNITS / BOOT: BOOT_UNIT.encode(),
        UNITS / AUTHORITY: (ASSISTANT + HARDEN).encode(),
        REMOVE: b"" if paths_only else Path(__file__).read_bytes(),
        RULES: (
            b""
            if paths_only
            else Path(__file__).with_name("rules.py").read_bytes()
        ),
        **{UNITS / k: v.encode() for k, v in MONITORS.items()},
        **{UNITS / k: v.encode() for k, v in ports.items()},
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


def _paths() -> dict:
    return {
        "appId": PACKAGE,
        "appRoot": str(APP),
        "storage": LAYOUT.record(),
        "link": "/" + str(WANTS),
        "target": LINK,
        "watchLinks": {"/" + str(k): v for k, v in LINKS.items()},
        "data": ["/" + str(p) for p in (STATE, PROTECTED, *RUNTIME)],
        "setup": {"task": SETUP, "journal": "/" + str(JOURNAL)},
    }


def _guard(parent: Path) -> None:
    ownership.trusted(parent, True)


def _code(app: Path) -> dict:
    for parent in (
        app.parent,
        app,
        app / "dashboard",
        app / "shared",
        app / "assets",
    ):
        _guard(parent)
    ownership.trusted(app / "app.json")
    _require(json.loads((app / "app.json").read_bytes())["app_id"] == PACKAGE)
    programs = [app / "main.py"]
    for key in ("shared", "dashboard", "assets"):
        for p in sorted((app / key).rglob("*")):
            if "__pycache__" in p.parts:
                continue
            if p.is_dir():
                _guard(p)
            else:
                programs.append(p)
    return ownership.inventory(app, programs)


def _rules():
    if Path(__file__).name == REMOVE.name:
        import rules
    else:
        from dashboard import rules
    return rules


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
        self.output = home.Layout(APP.name, root, history=True)
        self.receipt = root / RECEIPT
        self.link = root / WANTS
        self.app = root / APP.relative_to("/")

    def _journal(self) -> deployment.Journal:
        journal = deployment.Journal(
            self.root / "etc/ai-dashboard-deployment.json",
            PACKAGE,
            {
                self.root / p
                for p in (
                    *self.files,
                    PRIVATE,
                    PRIVATE / "shared",
                    WANTS,
                    MAIN_LINK,
                    *LINKS,
                    RECEIPT,
                    MEMORY,
                    JOURNAL,
                )
            }
            | self.layout.resources()
            | self.shortcut.resources()
            | self.output.resources()
            | {
                self.layout.admin / webport.FILE,
                self.layout.data / "settings.json",
                self.layout.data / "components",
            },
        )
        journal.before_finish = self._finish_removal
        if not self.check_job:
            journal.after_finish = lambda: self.system("daemon-reload")
        return journal

    def _finish_removal(self) -> None:
        # Retained data checks still need the standalone rules module.
        cleanup.expect_absent(
            {
                self.link,
                self.root / MAIN_LINK,
                self.layout.entry,
                self.output.entry,
                self.layout.mount,
                self.output.mount,
                *(self.root / path for path in RUNTIME),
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

    def verify(self, *, mounted: bool = False) -> None:
        """Checks the deployed code and, at service start, the active mount."""
        record = self._inspect()
        _require(bool(record) and record.get("programs") == _code(self.app))
        _require(record.get("storage") == LAYOUT.record())
        if mounted:
            self.layout.check(mounted=True)
            self.output.check(mounted=True)

    def start(self, *, boot: bool) -> None:
        """Starts only a verified installation, gated by settings at boot."""
        _require(not _exists(self._journal().path))
        self.verify()
        if boot:
            if not _exists(self.layout.data / "settings.json"):
                return
            if not self._settings()[1]["autoStartEnabled"]:
                return
        if self.root == Path("/"):
            _check_units()
        deployment.launch_service(self.system, NAME, boot, self.root)

    def _inspect(self) -> dict | None:
        for parent in (PRIVATE.parent, UNITS, WANTS.parent):
            _guard(self.root / parent)
        tools = self.root / PRIVATE
        if not _exists(self.receipt):
            if _exists(self.layout.base):
                self._retained()
            cleanup.expect_absent(
                {
                    self.link,
                    self.root / MAIN_LINK,
                    tools,
                    self.layout.entry,
                    self.layout.mount,
                    self.output.entry,
                    self.output.mount,
                    *(self.root / p for p in (*self.files, *LINKS, *RUNTIME)),
                }
            )
            return None
        self.layout.check()
        self.output.check()
        self._memory_key()
        record = ownership.record(self.receipt, PACKAGE)
        _require(all(record.get(k) == v for k, v in _paths().items()))
        _require(type(record.get("appsParent")) is int)
        files = set(self.files)
        helper = PRIVATE / "shared/port_policy.py"
        if "/" + str(helper) not in record["files"]:
            files.discard(helper)
            cleanup.expect_absent({self.root / helper})
        if "/" + str(PRIVATE / "shared/webport.py") not in record["files"]:
            additions = {UNITS / key for key in webport.units(APP.name)}
            additions.add(PRIVATE / "shared/webport.py")
            cleanup.expect_absent({self.root / key for key in additions})
            files -= additions
        cleanup.expect_absent({self.root / MAIN_LINK})
        _require(set(record["files"]) == {"/" + str(p) for p in files})
        cleanup.check_files(
            tools, {self.root / p for p in files if PRIVATE in p.parents}
        )
        table = relocate.mounts()
        for path in files:
            _require(
                ownership.observe(self.root / path, table=table)
                == {
                    "kind": "file",
                    "mode": _mode(path),
                    "sha256": record["files"]["/" + str(path)],
                }
            )
        link = WANTS
        for path, target in {link: record["target"], **LINKS}.items():
            _require(
                ownership.observe(self.root / path, table=table)
                == {"kind": "link", "target": target}
            )
        return record

    def install(self) -> None:
        """Checks ownership and restores files on activation error."""
        self._resume()
        old = self._inspect()
        info = _paths() | {
            "webShortcut": (old or {}).get("webShortcut"),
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
        prior = bool(old)
        journal = self._journal()
        journal.begin("upgrade" if prior else "install")
        try:
            if prior:
                self.system("stop", NAME, AUTHORITY)
                self.system("stop", self.output.unit, self.layout.unit)
                _require(not self.layout.check() and not self.output.check())
                _require(self._inspect() == old)
                legacy = self.layout.data / "components"
                if _exists(legacy):
                    _rules().check_files(self.layout.data)
                    relocate.move(journal, legacy, None)
            else:
                if _exists(self.layout.base):
                    self._retained()
                    if not _exists(self.layout.admin):
                        journal.mkdir(self.layout.admin)
                    if not _exists(self.layout.data):
                        journal.mkdir(self.layout.data)
                else:
                    self.layout.prepare(journal)
                if not _exists(self.output.data):
                    journal.mkdir(self.output.data)
                if not _exists(self.root / MEMORY):
                    journal.file(self.root / MEMORY, secrets.token_bytes(32))
                self.layout.attach(journal)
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
            if not prior:
                journal.link(self.link, LINK)
                for link, target in LINKS.items():
                    journal.link(self.root / link, target)
            info["webShortcut"] = webport.install_entry(
                self.layout, journal, info["webShortcut"]
            )
            journal.file(
                self.receipt,
                storage.encode(info),
                replace=prior,
            )
            self.verify()
            journal.activating()
            self.system("daemon-reload")
            self.system("start", WATCH)
            self.system("is-active", WATCH)
        except BaseException:
            if journal.data.get("activating"):
                self.system("stop", WATCH)
            self._resume(rollback=True)
            if prior:
                self.system("start", WATCH)
            raise
        journal.commit()

    def _settings(self) -> tuple[bytes, dict]:
        path = self.layout.data / "settings.json"
        limit = _rules().SETTINGS_LIMIT
        cleanup.private_file(path, limit)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            metadata = os.fstat(fd)
            _require(
                stat.S_ISREG(metadata.st_mode) and metadata.st_size <= limit
            )
            _require(os.path.samestat(metadata, path.lstat()))
            raw = stream.read(limit + 1)
            _require(len(raw) == metadata.st_size)
        return raw, _rules().preferences(raw)

    def _products(self) -> bool:
        folder = self.output.data
        home.check_data(folder)
        cleanup.check_tree(
            folder,
            {folder / "history.sqlite", folder / "history.sqlite-journal"},
        )
        for path in folder.iterdir():
            cleanup.private_file(path, quota.PRODUCT)
        return any(folder.iterdir())

    def _memory_key(self) -> None:
        key = self.root / MEMORY
        ownership.trusted(key)
        cleanup.private_file(key, 32)
        _require(key.stat().st_size == 32)

    def _retained(self) -> None:
        """Rejects unmarked or foreign content before a compact reinstall."""
        base = self.layout.base
        data = self.layout.data
        output = self.output.data
        cleanup.verify_mark(base, PACKAGE)
        keep_port = webport.retained(self.layout)
        allowed = {data, output}
        if keep_port and not _exists(data):
            allowed.add(self.layout.admin)
            cleanup.check_tree(
                self.layout.admin, {self.layout.admin / webport.FILE}
            )
        if _exists(data):
            allowed.add(self.layout.admin)
            home.trusted(self.layout.admin)
            cleanup.check_tree(
                self.layout.admin,
                {self.root / MEMORY, self.layout.admin / webport.FILE},
            )
            self._memory_key()
        cleanup.check_tree(base, allowed)
        _require(_exists(data) or _exists(output) or keep_port)
        if _exists(data):
            home.check_data(data)
            cleanup.check_tree(data, {data / "settings.json"})
            self._settings()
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
            admin,
            {
                self.receipt,
                admin / webport.FILE,
                self.root / JOURNAL,
                self.root / MEMORY,
            },
        )
        if _exists(self.root / JOURNAL):
            ownership.record(self.root / JOURNAL, PACKAGE)
        cleanup.check_tree(
            data,
            {
                config,
                data / "web.pem",
                data / "startup-checks.json",
                data / "logs",
                data / "components",
                data / "prices",
                data / "status.json",
                data / "audit.json",
                data / "guard.json",
            },
        )
        _rules().check_files(data)
        quota.log_files(data)
        for path in (config, data / "web.pem", data / "startup-checks.json"):
            if _exists(path):
                cleanup.private_file(
                    path, _rules().SETTINGS_LIMIT if path == config else 65536
                )
        settings = (
            self._settings()[0] if not purge and _exists(config) else None
        )
        products = self._products()
        if not keep_port and not products and settings is None:
            relocate.move(journal, base, None)
            return
        cleanup.mark(base, PACKAGE)
        keep_key = settings is not None
        if keep_key or keep_port:
            if not keep_key:
                journal.remove(self.root / MEMORY)
            if purge and _exists(admin / webport.FILE):
                journal.remove(admin / webport.FILE)
            journal.remove(self.receipt)
            if _exists(self.root / JOURNAL):
                journal.remove(self.root / JOURNAL)
        else:
            relocate.move(journal, admin, None)
        relocate.move(journal, data, None)
        if settings is not None:
            journal.mkdir(data)
            settings = _rules().retain(settings)
            journal.file(config, settings)
            _require(self._settings()[0] == settings)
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
        APP.resolve() == APP and Path(__file__) == APP / "dashboard/install.py"
    )
    for parent in (APP.parent, APP, APP / "dashboard", APP / "shared"):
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
    if not _exists(Path("/") / RECEIPT):
        try:
            pwd.getpwnam("ai-dashboard")
        except KeyError:
            pass
        else:
            raise ValueError("identity conflict")
    _check_units()
    for tool in ("systemd-run", "systemctl", "python3"):
        _require(os.access("/usr/bin/" + tool, os.X_OK))


def _check_units() -> None:
    paths = subprocess.check_output(
        ["/usr/bin/systemd-analyze", "unit-paths"], text=True, timeout=10
    )
    deployment.check_units(
        (
            NAME,
            AUTHORITY,
            BOOT,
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
                print("AI Dashboard 已部署，首次补装请在触屏确认")
            elif args.action == "check":
                deploy.check()
            elif args.action in ("boot", "start"):
                deploy.start(boot=args.action == "boot")
            elif args.action == "setup":
                deploy.verify()
                deployment.setup_runtime(deploy.app)
                from dashboard import info, setup

                _require(args.operation in setup.ACTIONS)
                with info.hold("setup"):
                    setup.Job(deploy).run(args.operation, args.approval)
            else:
                deploy.remove(purge=args.purge_confirmed)
                print("已清理外置安装，保留家园。请在原厂页面移除应用。")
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
