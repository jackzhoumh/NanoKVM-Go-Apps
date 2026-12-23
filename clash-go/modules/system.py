#!/usr/bin/python3 -I
"""Root installer and independent recovery dispatcher. No APP imports at runtime."""

import datetime as dt
import fcntl
import hashlib
import importlib.util
import ipaddress
import json
import os
import pwd
import re
import secrets
import shutil
import socket
import stat
import struct
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

if __name__ == "__main__" and sys.flags.isolated:
    here = Path(__file__).resolve()
    base = here.parents[1] if here.name == "system.py" else here.parent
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
    apt,
    cleanup,
    deployment,
    home,
    ownership,
    quota,
    relocate,
    setup,
    shortcut,
    storage,
    webport,
)

APP = Path("/kvmcomm/apps/clash-go")
TOOLS = Path("/usr/local/libexec/clash-go")
LAYOUT = home.Layout(APP.name)
ADMIN = LAYOUT.admin
OLD_ADMIN = Path("/etc/clash-go")
OLD_REC = Path("/var/lib/clash-go-recovery")
RUN = Path("/run/clash-go-ops")
CORE = Path("/run/clash-go-core")
UNITS = Path("/etc/systemd/system")
ID = "io.github.jackzhoumh.clash_go"
SERVICE = "clash-go.service"
RECOVER = "clash-go-recover.service"
WATCH = "clash-go-watch.path"
CHECK = "clash-go-check.service"
MONITORS = (WATCH, CHECK)
BOOT = "clash-go-boot.service"
LINKED = (BOOT, RECOVER, *MONITORS)
MODES = ("port", "tun")
PENDING = ADMIN / "pending"
RECORD = ADMIN / "install.json"
LOCK = RUN / "transaction.lock"
MANUAL = RUN / "manual-start"
REBIND = ADMIN / "review-required"
AUTO = Path("/run/clash-go/approved-boot")
PRESERVED = ADMIN / "retained.json"
CONFIG = RUN / "config.json"
SOCK = RUN / "ops.sock"
BINARY = APP / "cores/active/mihomo"
CONTROL = str(CORE / "controller.sock")
ENV = {"LC_ALL": "C", "PATH": "/usr/sbin:/usr/bin:/sbin:/bin"}
QUERY_UNIT = "clash-go-release-check.service"
LIBS = (
    "network",
    "units",
    "release",
    "wireless",
    "packages",
    "metrics",
    "store",
    "codec",
)


def _need(ok):
    if not ok:
        raise ValueError("操作条件不满足")


_trusted = ownership.trusted
_digest = ownership.digest
_write = storage.write
_sync = storage.sync


def _lib(name):
    _need(name in LIBS)
    path = Path(__file__).parent / (name + ".py")
    _trusted(path)
    if name == "store" and path.parent.name == "modules":
        name = "modules.store"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _exec(*args, timeout=30, data=None):
    return (
        subprocess.check_output(
            args,
            env=ENV,
            input=data,
            cwd="/",
            stderr=subprocess.DEVNULL,
            timeout=timeout,
        )
        .decode()
        .strip()
    )


def _ctl(*args):
    if (
        len(args) == 2
        and args[0] == "stop"
        and args[1]
        in (SERVICE, *(f"clash-go-core@{mode}.service" for mode in MODES))
    ):
        return cleanup.stop_services(args[1], execute=_exec)
    return _exec("/usr/bin/systemctl", *args, timeout=75)


def _link(unit):
    _need(unit in LINKED or unit == SERVICE)
    return UNITS / "multi-user.target.wants" / unit


def _layout():
    _trusted(APP, True)
    for leaf in ("app.json", "main.py"):
        _trusted(APP / leaf)
    manifest = json.loads((APP / "app.json").read_bytes())
    _need(manifest["app_id"] == ID)
    _need(manifest["version"] == _lib("release").APP_VERSION)
    paths = [APP / "app.json", APP / "main.py"]
    for name in ("modules", "assets", "scripts", "shared"):
        folder = APP / name
        _trusted(folder, True)
        for path in folder.rglob("*"):
            if path.is_dir():
                _trusted(path, True)
            else:
                paths.append(path)
    return ownership.inventory(APP, paths, _trusted)


def _owned(*, restoring=False, legacy=False, previous=False, upgrading=False):
    rec = OLD_REC if legacy else LAYOUT.recovery if previous else ADMIN
    admin = OLD_ADMIN if legacy else ADMIN
    path = rec / "install.json"
    home.trusted(rec)
    entry = ownership.record(path, ID)
    _need(entry["root"] == str(APP))
    units = _lib("units").definitions()
    if legacy:
        units.pop(LAYOUT.unit)
        _need("storage" not in entry)
        if "instances" in entry:
            _need(
                {
                    str(p)
                    for p in (OLD_ADMIN, OLD_REC, LAYOUT.entry, LAYOUT.mount)
                }
                <= set(entry["directories"])
            )
        _need(not os.path.lexists(UNITS / LAYOUT.unit))
    else:
        _need(entry["storage"] == LAYOUT.record(previous=previous))
        _need(entry["directories"] == _directories(previous))
        if not previous:
            _need(not os.path.lexists(LAYOUT.recovery))
        if not restoring:
            LAYOUT.check()
    old_boot = BOOT not in entry["units"]
    if old_boot:
        _need(upgrading)
        units.pop(BOOT)
        cleanup.expect_absent({UNITS / BOOT, _link(BOOT)})
    elif not upgrading:
        cleanup.expect_absent({_link(SERVICE)})
    _need(entry["units"] == sorted(units))
    registered = _files(units, installed=True)
    if "instances" in entry:
        paths = set(registered)
        if upgrading and str(admin / "release.pub") in entry["files"]:
            _need(
                entry["instances"]
                == [unit for unit in _instances() if unit != QUERY_UNIT]
            )
            paths.add(admin / "release.pub")
        else:
            _need(entry["instances"] == _instances())
        if previous:
            paths = {
                p
                for p in paths
                if p.parent != TOOLS / "shared"
                or p.stem in deployment.HOME_HELPERS
            }
        if legacy:
            for helper in set(deployment.HELPERS) - set(deployment.OLD_HELPERS):
                paths.discard(TOOLS / "shared" / (helper + ".py"))
    else:
        _need(legacy)
        paths = {p for p in registered if p.parent in (TOOLS, UNITS)}
    watched = "appsParent" in entry
    policy_helper = TOOLS / "shared/port_policy.py"
    if upgrading and str(policy_helper) not in entry["files"]:
        paths.discard(policy_helper)
        cleanup.expect_absent({policy_helper})
    port_helper = TOOLS / "shared/webport.py"
    if upgrading and str(port_helper) not in entry["files"]:
        paths.discard(port_helper)
        cleanup.expect_absent({port_helper})
    if upgrading and "webShortcut" not in entry:
        paths.discard(TOOLS / "shared/shortcut.py")
    if watched:
        _need(type(entry["appsParent"]) is int)
    else:
        _need(upgrading)
        paths -= {
            TOOLS / "shared/cleanup.py",
            TOOLS / "store.py",
            TOOLS / "codec.py",
        }
        cleanup.expect_absent({_link(unit) for unit in MONITORS})
    _need(set(entry["files"]) == {str(p) for p in paths})
    linked = (SERVICE if old_boot else BOOT, RECOVER)
    if watched:
        linked += MONITORS
    _need(
        entry["links"]
        == {str(_link(unit)): str(UNITS / unit) for unit in linked}
    )
    for name, digest in entry["files"].items():
        path = Path(name)
        if (
            upgrading
            and path == admin / "release.pub"
            and not os.path.lexists(path)
        ):
            # The former public file is no longer needed for any operation.
            continue
        _trusted(path)
        _need(_digest(path.read_bytes()) == digest)
    for unit in linked:
        link = _link(unit)
        if unit in MONITORS or unit == BOOT:
            _need(link.is_symlink())
        if os.path.lexists(link):
            _need(
                link.is_symlink()
                and os.readlink(link)
                == entry["links"][str(link)]
                == str(UNITS / unit)
            )
    return entry


def _identity():
    entry = _owned()
    _need(entry["inventory"] == _layout())
    return entry


def _enable(unit, wanted):
    link = _link(unit)
    _owned()
    if wanted and not link.is_symlink():
        link.symlink_to(UNITS / unit)
    elif not wanted and link.is_symlink():
        link.unlink()
    _sync(link.parent)


def _instances():
    return [
        *(f"clash-go-core@{mode}.service" for mode in MODES),
        "clash-go-core-verify.service",
        "clash-go-setup.service",
        "clash-go-setup-probe.service",
        "clash-go-wifi-rollback.service",
        "clash-go-wifi-rollback.timer",
        QUERY_UNIT,
    ]


def _files(units, installed=False):
    paths = {
        UNITS / name: (body.encode(), 0o644) for name, body in units.items()
    }
    for leaf in ("ops", "recover", "uninstall"):
        paths[TOOLS / leaf] = (b"", 0o700)
    for name in LIBS:
        paths[TOOLS / (name + ".py")] = (b"", 0o600)
    if installed:
        for name in deployment.HELPERS:
            paths[TOOLS / "shared" / (name + ".py")] = (b"", 0o600)
    else:
        for leaf, raw in deployment.helpers().items():
            paths[TOOLS / "shared" / leaf] = (raw, 0o600)
    if not installed:
        paths[TOOLS / "ops"] = (Path(__file__).read_bytes(), 0o700)
        for name in LIBS:
            leaf = name + ".py"
            paths[TOOLS / leaf] = ((APP / "modules" / leaf).read_bytes(), 0o600)
        for name in ("recover", "uninstall"):
            paths[TOOLS / name] = (
                f'#!/bin/sh\nexec {TOOLS}/ops {name} "$@"\n'.encode(),
                0o700,
            )
    return paths


def _deployment():
    units = _lib("units").definitions()
    allowed = set(_files(units, installed=True)) | {
        TOOLS.parent,
        TOOLS,
        TOOLS / "shared",
        _link(RECOVER),
        _link(SERVICE),
        _link(BOOT),
        _link(WATCH),
        _link(CHECK),
        ADMIN / webport.FILE,
        LAYOUT.data / "runtime.enc",
        LAYOUT.data / "current.json",
        LAYOUT.data / "revisions",
        LAYOUT.data / "revisions/1.enc",
        LAYOUT.data / "objects",
        MANUAL,
        RUN / "reopen.enc",
        LOCK,
        RUN,
    }
    allowed.update(LAYOUT.resources())
    allowed.update(shortcut.Shortcut(LAYOUT).resources())
    for folder in (OLD_REC, LAYOUT.recovery, ADMIN):
        allowed.add(folder)
        allowed.update(folder / leaf for leaf in _REC_FILES | _OLD_RUNTIME)
    # Prior names are allowed only for undoing a journalled migration.
    for folder in (OLD_REC, LAYOUT.recovery, ADMIN):
        allowed.add(folder / "sequence.json")
    allowed.update({OLD_ADMIN / "release.pub", ADMIN / "release.pub"})
    allowed.add(OLD_ADMIN)
    for leaf in _ADMIN_FILES:
        allowed.update({ADMIN / leaf, OLD_ADMIN / leaf})
    tx = deployment.Journal(
        OLD_REC.with_name("clash-go-deployment.json"), ID, allowed
    )
    tx.before_finish = _finish_removal
    if sys.argv[1:] == ["check"] and cleanup.running_check(APP.name):

        def finish_check():
            _finish_removal()
            cleanup.queue_reload(APP.name)

        tx.before_finish = finish_check
    else:
        tx.after_finish = lambda: _ctl("daemon-reload")
    tx.created_file = _object_path
    return tx


def _object_path(path):
    return path.parent == LAYOUT.data / "objects" and bool(
        re.fullmatch("[a-f0-9]{64}[.]enc", path.name)
    )


def _links():
    return {str(_link(u)): str(UNITS / u) for u in LINKED}


def _watch(tx):
    for unit in MONITORS:
        tx.link(_link(unit), str(UNITS / unit))


def _resume_install():
    if _deployment().recover():
        _ctl("daemon-reload")


_ADMIN_FILES = {
    "device.key",
    "tls.key",
    "tls.crt",
    "policy.json",
    "retained.json",
}


_REC_FILES = {
    "install.json",
    "packages.json",
    "pending",
    "rotation.json",
    "releases.json",
    "side-approval.json",
    "review-required",
}
_OLD_RUNTIME = {"last-result.json", "manual-start", "transaction.lock"}


def _retire_references(tx, registered, rec, admin):
    """Removes only a stopped installation's registered, unchanged legacy data."""
    key = admin / "release.pub"
    seq = rec / "sequence.json"
    _need(not os.path.lexists(ADMIN / "releases.json"))
    if rec != ADMIN:
        _need(not os.path.lexists(ADMIN / "sequence.json"))
    if os.path.lexists(key):
        _trusted(key)
        _need(registered.get(str(key)) == _digest(key.read_bytes()))
        tx.remove(key)
    if os.path.lexists(seq):
        _trusted(seq)
        _need(seq.stat().st_size <= 64 and seq.stat().st_nlink == 1)
        value = json.loads(seq.read_bytes())
        _need(
            isinstance(value, dict)
            and set(value) == {"sequence"}
            and type(value["sequence"]) is int
            and 0 <= value["sequence"] < 2**53
        )
        tx.remove(seq)


def _merge_records(tx, folder):
    """Moves only verified records from a stopped, fully recovered install."""
    _known_files(folder, (_REC_FILES - {"releases.json"}) | _OLD_RUNTIME)
    _need(
        not any(
            os.path.lexists(folder / n) for n in ("pending", "rotation.json")
        )
    )
    for source in sorted(folder.iterdir()):
        raw = source.read_bytes()
        if source.name == "manual-start":
            _need(raw == b"manual")
        elif source.name == "transaction.lock":
            _need(not raw)
            with source.open("rb") as stream:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        elif source.name == "last-result.json":
            _need(
                json.loads(raw)
                in ({"remaining": 0}, {"remaining": 0, "slots": "appRemoved"})
            )
        else:
            dest = ADMIN / source.name
            tx.file(dest, raw)
        tx.remove(source)
    _need(not any(folder.iterdir()))
    tx.remove(folder)


def _runtime():
    """Validates the root-owned volatile directory, including at early boot."""
    try:
        RUN.mkdir(mode=0o700)
    except FileExistsError:
        _trusted(RUN, True)
    _need(not RUN.is_mount() and RUN not in relocate.mounts())
    # The manual-start marker can precede creation by the activation socket.
    # Restore traversal explicitly even under the helper's restrictive umask.
    if stat.S_IMODE(RUN.stat().st_mode) != 0o711:
        _need(stat.S_IMODE(RUN.stat().st_mode) == 0o700)
        RUN.chmod(0o711)


def _known_files(folder, names):
    home.trusted(folder)
    for p in folder.iterdir():
        _need(p.name in names)
        _trusted(p)
        _need(p.stat().st_nlink == 1 and not p.stat().st_mode & 0o077)


def _move_legacy(tx, *, retained=False):
    """Moves only an independently authenticated legacy installation."""
    _known_files(
        OLD_ADMIN,
        (
            {"retained.json", "device.key"}
            if retained
            else _ADMIN_FILES - {"retained.json"}
        ),
    )
    LAYOUT.prepare(tx, legacy=True, admin_from=OLD_ADMIN)
    if not retained:
        _merge_records(tx, OLD_REC)
    LAYOUT.attach(tx)


def _directories(previous=False):
    return sorted(
        map(
            str,
            (
                TOOLS,
                TOOLS / "shared",
                Path("/run/clash-go-core-verify"),
                LAYOUT.base,
                LAYOUT.data,
                ADMIN,
                *((LAYOUT.recovery,) if previous else ()),
                LAYOUT.entry,
                LAYOUT.mount,
                RUN,
                CORE,
                Path("/run/clash-go"),
            ),
        )
    )


def _replace_deployment(entry, inventory, *, legacy=False, previous=False):
    """Stops an owned deployment and migrates without reusing old grants."""
    rec = OLD_REC if legacy else LAYOUT.recovery if previous else ADMIN
    pid = _ctl("show", SERVICE, "-p", "MainPID", "--value")
    if pid.isdecimal() and int(pid) > 1:
        _ctl("stop", SERVICE)
    if not legacy:
        _ctl("stop", LAYOUT.unit)
    _need(
        not any(os.path.lexists(rec / k) for k in ("pending", "rotation.json"))
    )
    _need(_ctl("show", SERVICE, "-p", "MainPID", "--value") == "0")
    if not legacy:
        _need(not LAYOUT.check())
    _trusted(OLD_ADMIN if legacy else ADMIN, True)
    _trusted(TOOLS, True)
    _need(_link(RECOVER).is_symlink())
    files = _files(_lib("units").definitions())
    registered = dict(entry["files"])
    tx = _deployment()
    prior = QUERY_UNIT not in entry.get("instances", ())
    required = ([LAYOUT.unit] if legacy else []) + (
        [QUERY_UNIT] if prior else []
    )
    if BOOT not in entry["units"]:
        required.append(BOOT)
    else:
        cleanup.expect_absent({_link(SERVICE)})
    if required:
        _check_units(required)
    tx.begin("upgrade")
    try:
        _discard_reopen(tx)
        if prior:
            _retire_references(
                tx, registered, rec, OLD_ADMIN if legacy else ADMIN
            )
        if legacy:
            _move_legacy(tx)
        if previous:
            _merge_records(tx, LAYOUT.recovery)
        if (legacy or previous) and "instances" in entry:
            history = ADMIN / "packages.json"
            if history.exists():
                tx.file(history, setup.migrated(history, ID), replace=True)
        if "instances" not in entry:
            tx.mkdir(TOOLS / "shared")
            history = ADMIN / "packages.json"
            if history.exists():
                _trusted(history)
                previous = json.loads(history.read_bytes())
                _need(
                    previous.get("stage") in ("installed", "installing")
                    and apt.SHA.fullmatch(previous.get("digest", ""))
                )
                # Old receipts are evidence only, never an authorization.
                raw = json.dumps(
                    {"appId": ID, "stage": "waiting", "legacy": previous},
                    sort_keys=True,
                ).encode()
                tx.file(history, raw, replace=True)
        tx.install_files(files, registered, _write)
        if BOOT not in entry["units"]:
            if _link(SERVICE).is_symlink():
                tx.remove(_link(SERVICE))
            tx.link(_link(BOOT), str(UNITS / BOOT))
        if not REBIND.exists():
            tx.file(REBIND, b"review")
        updated = dict(
            entry,
            webShortcut=webport.install_entry(
                LAYOUT, tx, entry.get("webShortcut")
            ),
            inventory=inventory,
            appsParent=APP.parent.stat().st_ino,
            links=_links(),
            instances=_instances(),
            units=sorted(_lib("units").definitions()),
            directories=_directories(),
            storage=LAYOUT.record(),
            files={str(p): _digest(v[0]) for p, v in files.items()},
        )
        if "appsParent" not in entry:
            _watch(tx)
        record = json.dumps(updated, sort_keys=True).encode()
        tx.file(RECORD, record, replace=True)
        _exec(
            "/usr/bin/systemd-analyze",
            "verify",
            *(str(UNITS / name) for name in updated["units"]),
        )
        _ctl("daemon-reload")
        _identity()
        _ctl("restart", WATCH)
    except Exception:
        _resume_install()
        raise
    tx.commit()


def _check_units(names):
    search = _exec("/usr/bin/systemd-analyze", "unit-paths").splitlines()
    deployment.check_units(
        (*names, "clash-go-reload.service"), [UNITS, *map(Path, search)]
    )


def _install():
    _resume_install()
    inventory = _layout()
    legacy = os.path.lexists(OLD_ADMIN) or os.path.lexists(OLD_REC)
    if legacy:
        _need(not os.path.lexists(LAYOUT.base))
    previous = os.path.lexists(LAYOUT.recovery)
    if previous:
        _need(not os.path.lexists(RECORD))
    if previous or os.path.lexists(OLD_REC if legacy else RECORD):
        entry = _owned(legacy=legacy, previous=previous, upgrading=True)
        if (
            legacy
            or previous
            or entry.get("appsParent") != APP.parent.stat().st_ino
            or BOOT not in entry["units"]
            or entry["inventory"] != inventory
            or str(TOOLS / "shared/webport.py") not in entry["files"]
            or str(TOOLS / "shared/port_policy.py") not in entry["files"]
            or "webShortcut" not in entry
            or QUERY_UNIT not in entry.get("instances", ())
        ):
            _replace_deployment(
                entry, inventory, legacy=legacy, previous=previous
            )
        elif (
            PENDING.exists() and PENDING.read_bytes() == b'{"phase": "install"}'
        ):
            _recover()
        else:
            shortcut.Shortcut(LAYOUT).refresh(_deployment(), RECORD, entry)
            _ctl("start", WATCH)
        return
    admin = OLD_ADMIN if legacy else ADMIN
    marker = admin / "retained.json"
    retained = os.path.lexists(marker)
    if retained:
        _known_files(admin, {"retained.json", "device.key"})
        if legacy:
            _need(os.path.lexists(LAYOUT.entry))
        else:
            LAYOUT.check_home()
            _need(not os.path.lexists(LAYOUT.entry))
            _need(not os.path.lexists(LAYOUT.mount))
        saved = json.loads(marker.read_bytes())
        expected = _retention(legacy)
        _need(
            saved == expected
            or (
                not legacy
                and saved
                == dict(expected, storage=LAYOUT.record(previous=True))
            )
        )
    elif not legacy and os.path.lexists(LAYOUT.base):
        _validate_retained()
        retained = True
    else:
        _need(not legacy)
    _need(
        not any(
            os.path.lexists(p)
            for p in (
                LAYOUT.recovery,
                TOOLS,
                RUN,
                CORE,
                Path("/run/clash-go"),
                Path("/run/clash-go-core-verify"),
                APP / "cores",
                _link(SERVICE),
                _link(BOOT),
                _link(RECOVER),
                _link(WATCH),
                _link(CHECK),
            )
        )
    )
    units = _lib("units").definitions()
    _check_units((*units, *_instances()))
    for identity in (
        "clash-go",
        "clash-go-core",
        QUERY_UNIT.removesuffix(".service"),
    ):
        try:
            pwd.getpwnam(identity)
        except KeyError:
            continue
        raise ValueError("系统身份冲突")
    files = _files(units)
    entry = {
        "appId": ID,
        "root": str(APP),
        "inventory": inventory,
        "units": sorted(units),
        "instances": _instances(),
        "files": {str(p): _digest(raw) for p, (raw, _) in files.items()},
        "directories": _directories(),
        "storage": LAYOUT.record(),
        "links": _links(),
        "appsParent": APP.parent.stat().st_ino,
    }
    entry["parentCreated"] = not TOOLS.parent.exists()
    if not entry["parentCreated"]:
        _trusted(TOOLS.parent, True)
    tx = _deployment()
    tx.begin("install")
    try:
        if legacy:
            _move_legacy(tx, retained=True)
        else:
            if not retained:
                LAYOUT.prepare(tx)
            LAYOUT.attach(tx)
        entry["webShortcut"] = webport.install_entry(LAYOUT, tx, None)
        raw = json.dumps(entry, sort_keys=True).encode()
        tx.file(RECORD, raw)
        if entry["parentCreated"]:
            tx.mkdir(TOOLS.parent, 0o755)
        for directory in (TOOLS, TOOLS / "shared"):
            tx.mkdir(directory)
        tx.install_files(files, {}, _write)
        _exec(
            "/usr/bin/systemd-analyze",
            "verify",
            *(str(UNITS / name) for name in units),
        )
        _ctl("daemon-reload")
        _watch(tx)
        tx.link(_link(BOOT), str(UNITS / BOOT))
        tx.change(
            _link(RECOVER),
            {"kind": "link", "target": str(UNITS / RECOVER)},
            lambda: _enable(RECOVER, True),
        )
        _identity()
        if retained:
            tx.file(REBIND, b"review")
            if PRESERVED.exists():
                tx.remove(PRESERVED)
        _ctl("start", WATCH)
    except Exception:
        _resume_install()
        raise
    tx.commit()


def _boot_link(net):
    """Never widen an existing binding or choose a LAN or a peer implicitly."""
    policy = ADMIN / "policy.json"
    if os.path.lexists(policy):
        _trusted(policy)
        link = json.loads(policy.read_bytes())
        return link if net.valid_management(link) else None
    choices = [
        link
        for link in net.management()
        if link["usb"] and not link["network"].endswith(("/32", "/128"))
    ]
    if len(choices) == 1:
        return choices[0]
    return None


def _autostart():
    """Starts management only after recovery and a service-identity probe."""
    _identity()
    cleanup.expect_absent(
        {_deployment().path, PENDING, ADMIN / "rotation.json"}
    )
    if _ctl("show", SERVICE, "-p", "MainPID", "--value") != "0":
        return
    if os.path.lexists(LAYOUT.data / "runtime.enc"):
        key = ADMIN / "device.key"
        _trusted(key)
        if not _lib("store").runtime(LAYOUT.data, key.read_bytes())[
            "autoStartEnabled"
        ]:
            return
    pkg = _lib("packages")
    report = pkg.service_probe(APP, required_only=True)
    if set(report["problems"]).intersection(pkg.PACKAGES):
        return
    net = _lib("network")
    link = _boot_link(net)
    if link is not None:
        _bootstrap(link, boot=True)


def _reopen():
    """A fresh SDK launch may reuse only a previously authorized interface."""
    phase = _ctl("show", SERVICE, "-p", "ActiveState", "--value")
    if phase in ("active", "activating", "reloading"):
        return {"starting": True}
    _need(phase == "inactive")
    snapshot = _dispatch("startup-inspect", [])
    if "caps" not in snapshot:
        return {"job": snapshot}
    with deployment.exclusive(ID, wait=5):
        entry = _identity()
        caps = snapshot["caps"]
        _need(caps["appDigest"] == apt.fingerprint(entry["inventory"]))
        if (
            not caps.get("missing")
            and not set(caps["problems"]).intersection(
                _lib("packages").PACKAGES
            )
            and not REBIND.exists()
            and os.path.lexists(ADMIN / "policy.json")
            and not setup.active(_lib("packages").TASK)
        ):
            link = _boot_link(_lib("network"))
            if link is not None:
                if _ctl("show", SERVICE, "-p", "MainPID", "--value") == "0":
                    _bootstrap(link)
                return {"starting": True}
    return snapshot


def _bootstrap(link, *, boot=False):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    _identity()
    _need(_lib("network").valid_management(link))
    _trusted(ADMIN, True)
    master = ADMIN / "device.key"
    if not master.exists():
        _need(not LAYOUT.check() and not any(LAYOUT.data.iterdir()))
        _write(master, secrets.token_bytes(32), exclusive=True)
    _trusted(master)
    _need(len(master.read_bytes()) == 32)
    policy = ADMIN / "policy.json"
    cert = ADMIN / "tls.crt"
    rotate = not cert.exists() or not (ADMIN / "tls.key").exists()
    if not rotate:
        current = x509.load_pem_x509_certificate(cert.read_bytes())
        rotate = current.not_valid_after < dt.datetime.now(dt.UTC).replace(
            tzinfo=None
        ) + dt.timedelta(days=1)
    if rotate or not policy.exists() or json.loads(policy.read_bytes()) != link:
        key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name(
            [x509.NameAttribute(x509.NameOID.COMMON_NAME, "Clash")]
        )
        now = dt.datetime.now(dt.UTC)
        san = x509.SubjectAlternativeName(
            [x509.IPAddress(ipaddress.ip_address(link["address"]))]
        )
        crt = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=5))
            .not_valid_after(now + dt.timedelta(days=365))
            .add_extension(san, False)
            .sign(key, hashes.SHA256())
        )
        _write(
            ADMIN / "tls.key",
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ),
        )
        _write(cert, crt.public_bytes(serialization.Encoding.PEM))
        _write(policy, link)
    _runtime()
    if boot:
        deployment.launch_service(_ctl, SERVICE, True)
        return
    _write(MANUAL, b"manual")
    try:
        _ctl("start", SERVICE)
    finally:
        MANUAL.unlink(missing_ok=True)


def _seal(data):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = secrets.token_bytes(12)
    cipher = AESGCM((ADMIN / "device.key").read_bytes())
    _write(
        PENDING,
        nonce + cipher.encrypt(nonce, json.dumps(data).encode(), ID.encode()),
    )


def _journal():
    if not PENDING.exists():
        return None
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    raw = PENDING.read_bytes()
    return json.loads(
        AESGCM((ADMIN / "device.key").read_bytes()).decrypt(
            raw[:12], raw[12:], ID.encode()
        )
    )


def _reopen_record(value=None):
    """Read or seal a small, device-bound grant outside RuntimeDirectory."""
    path = RUN / "reopen.enc"
    if value is None and not os.path.lexists(path):
        return None
    _trusted(RUN, True)
    _trusted(ADMIN / "device.key")
    key = (ADMIN / "device.key").read_bytes()
    vault = _lib("store")
    purpose = b"clash-go/reopen/1"
    if value is not None:
        _write(path, vault.seal(key, purpose, value), exclusive=True)
        return
    _trusted(path)
    cleanup.private_file(path, 4096)
    record = vault.unseal(key, purpose, path.read_bytes())
    _need(record["appId"] == ID)
    return record


def _discard_reopen(tx=None):
    """Only consume an authenticated file, including during uninstall."""
    record = _reopen_record()
    if record is not None:
        path = RUN / "reopen.enc"
        if tx is None:
            path.unlink()
            _sync(RUN)
        else:
            tx.remove(path)
    return record


def _reopen_identity():
    policy = ADMIN / "policy.json"
    _trusted(policy)
    return {
        "appId": ID,
        "boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        "inventory": apt.fingerprint(_identity()["inventory"]),
        "policy": _digest(policy.read_bytes()),
    }


def _prepare_quit(msg):
    """Stage only the audited live layout. No network grant comes from UI."""
    _need(not setup.active(_lib("packages").TASK))
    _discard_reopen()
    scopes = msg["scopes"]
    if not scopes:
        return {"staged": False}
    try:
        data = _journal()
        _need(data and not data.get("wifi"))
        _need(data["layout"]["sides"] == scopes)
        _need(not REBIND.exists() and not (ADMIN / "rotation.json").exists())
        _need(type(msg["revision"]) is int and msg["revision"] >= 0)
        invocation = _ctl("show", SERVICE, "-p", "InvocationID", "--value")
        _need(re.fullmatch("[0-9a-f]{32}", invocation))
        _reopen_record(
            {
                **_reopen_identity(),
                "invocation": invocation,
                "ready": False,
                "revision": msg["revision"],
                "scopes": _digest(storage.encode(scopes)),
                "baseline": data["baseline"],
            }
        )
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
    ):
        # An unverifiable grant must never prevent emergency network cleanup.
        return {"staged": False}
    return {"staged": True}


def _finish_exit():
    """ExecStopPost promotes the grant only after a clean, verified stop."""
    warnings = _recover()
    record = _discard_reopen()
    if (
        record
        and not record["ready"]
        and not warnings
        and os.environ.get("SERVICE_RESULT") == "success"
        and record["invocation"] == os.environ.get("INVOCATION_ID")
        and not PENDING.exists()
        and not CONFIG.exists()
    ):
        _reopen_record({**record, "ready": True})


def _take_reopen():
    record = _discard_reopen()
    if not record:
        return {}
    _need(record["ready"] and not REBIND.exists() and not AUTO.exists())
    _need(not PENDING.exists() and not (ADMIN / "rotation.json").exists())
    _need(_reopen_identity().items() <= record.items())
    return {k: record[k] for k in ("revision", "scopes", "baseline")}


def _allow_controller():
    """Grant only the running manager group traversal of the core directory."""
    manager = Path("/run/clash-go").lstat()
    _need(stat.S_ISDIR(manager.st_mode) and manager.st_uid and manager.st_gid)
    fd = os.open(CORE, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        active = os.fstat(fd)
        _need(active.st_uid and active.st_uid != manager.st_uid)
        _need(stat.S_IMODE(active.st_mode) in (0o700, 0o710))
        os.fchown(fd, -1, manager.st_gid)
        os.fchmod(fd, 0o710)
        current = CORE.lstat()
        _need(os.path.samestat(current, active))
        _need(current.st_gid == manager.st_gid)
        _need(stat.S_IMODE(current.st_mode) == 0o710)
    finally:
        os.close(fd)


def _start_core(mode, *, restart=False):
    """Recheck the group after systemd prepares RuntimeDirectory for ExecStart."""
    _need(mode in MODES)
    _ctl("restart" if restart else "start", f"clash-go-core@{mode}.service")
    _allow_controller()


def _halt(mode):
    _need(mode in MODES)
    unit = f"clash-go-core@{mode}.service"
    warnings = _ctl("stop", unit)
    _need(_ctl("show", unit, "-p", "MainPID", "--value") == "0")
    return warnings


def _recover(keep=()):
    if _deployment().path.exists():
        with deployment.exclusive(ID):
            _resume_install()
        if not RECORD.exists():
            return
    _owned(restoring=True)
    installing = (
        PENDING.exists() and PENDING.read_bytes() == b'{"phase": "install"}'
    )
    if installing:
        _identity()
        _enable(RECOVER, True)
        PENDING.unlink()
        _sync(ADMIN)
    data = _journal()
    warnings = ()
    rotation = (ADMIN / "rotation.json").exists()
    if data:
        if data.get("wifi"):
            _lib("wireless").rollback(data["wifi"])
            if "deadline" in data["wifi"]:
                _clear_timer(data["wifi"])
        if data.get("mode"):
            warnings = _halt(data["mode"])
            if data["mode"] == "tun":
                _need(not Path("/sys/class/net/nkg-tun").exists())
        _lib("network").undo(data, lambda: _seal(data))
        CONFIG.unlink(missing_ok=True)
        PENDING.unlink()
        _sync(ADMIN)
    _clean_assets(keep)
    if rotation:
        if not APP.is_dir():
            # A removed app has no remaining slots. Never recreate them.
            _trusted(ADMIN / "rotation.json")
            _need(not os.path.lexists(APP))
            (ADMIN / "rotation.json").unlink()
            _sync(ADMIN)
        else:
            _identity()
            _rotation().finish(False)
    return warnings


def _asset(leaf, digest):
    _need(
        re.fullmatch(
            r"(?:GeoIP\.dat|GeoSite\.dat|Country\.mmdb|[0-9a-f]{64}\.mrs)", leaf
        )
    )
    _need(re.fullmatch("[0-9a-f]{64}", digest))
    _need(not leaf.endswith(".mrs") or leaf == digest + ".mrs")
    return RUN / "objects" / digest


def _materialize(msg, stream):
    target = _asset(msg["leaf"], msg["digest"])
    _need(type(msg["size"]) is int and 0 < msg["size"] <= 32 << 20)
    target.parent.mkdir(mode=0o700, exist_ok=True)
    _trusted(target.parent, True)
    raw = stream.read(msg["size"])
    _need(len(raw) == msg["size"] and _digest(raw) == msg["digest"])
    if not target.exists():
        _write(target, raw, exclusive=True)
    _trusted(target)
    if msg.get("public") is True:
        _need(msg["leaf"] in ("GeoIP.dat", "GeoSite.dat", "Country.mmdb"))
        directory = APP
        for name in ("resources", "geodata", msg["digest"]):
            directory /= name
            if not directory.exists():
                directory.mkdir()
                directory.chmod(0o755)
            _trusted(directory, True)
        leaf = directory / msg["leaf"]
        if not leaf.exists():
            _write(leaf, raw, 0o644, exclusive=True)
        _trusted(leaf)
        _need(_digest(leaf.read_bytes()) == msg["digest"])


def _asset_files(files):
    total = 0
    for name, digest in files.items():
        source = _asset(name, digest)
        _trusted(source)
        total += source.stat().st_size
        _need(total <= 64 << 20)
        with source.open("rb") as file:
            _need(hashlib.file_digest(file, "sha256").hexdigest() == digest)
        yield name, source


def _clean_assets(keep):
    folder = RUN / "objects"
    if not folder.exists():
        return
    _trusted(folder, True)
    for path in folder.iterdir():
        if re.fullmatch("[0-9a-f]{64}", path.name) and path.name not in keep:
            _trusted(path)
            with path.open("rb") as stream:
                _need(
                    hashlib.file_digest(stream, "sha256").hexdigest()
                    == path.name
                )
            path.unlink()
    if not any(folder.iterdir()):
        folder.rmdir()


def _check_core(raw, binary=None, files=None):
    binary = binary or BINARY
    _trusted(binary)
    _trusted(binary.parent, True)
    _trusted(binary.parent.parent, True)
    rot = _rotation()
    _need(binary == rot.root / binary.parent.name / "mihomo")
    active = rot.info(binary.parent.name)
    _need(active)
    if files is None:
        files = (_journal() or {}).get("files", {})
    paths = list(_asset_files(files))
    header = [["config.yaml", len(raw)]] + [
        [k, v.stat().st_size] for k, v in paths
    ]
    # Transfer bytes only over a private pipe. No source strings in argv.
    program = """
import json,os,subprocess,sys
os.chdir(os.environ["RUNTIME_DIRECTORY"])
os.umask(0o077)
stream=sys.stdin.buffer
for name,size in json.loads(stream.readline()):
    with open(name,"xb") as out:
        while size:
            data=stream.read(min(size,262144))
            if not data: raise ValueError()
            out.write(data)
            size-=len(data)
if sys.argv[2] not in subprocess.check_output([sys.argv[1],"-v"],env={}).decode():
    raise ValueError()
os.execve(sys.argv[1],[sys.argv[1],"-t","-d",".","-f","config.yaml"],{})
"""
    props = [
        "DynamicUser=yes",
        "PrivateNetwork=yes",
        "PrivateDevices=yes",
        "ProtectSystem=strict",
        "RuntimeDirectory=clash-go-core-verify",
        "RuntimeDirectoryMode=0700",
        "RuntimeMaxSec=30",
        "NoNewPrivileges=yes",
        "LimitCORE=0",
        "TimeoutStartSec=35",
    ]
    cmd = [
        "/usr/bin/systemd-run",
        "--unit=clash-go-core-verify.service",
        "--quiet",
        "--pipe",
        "--wait",
        "--collect",
        *("-p" + p for p in props),
        "/usr/bin/python3",
        "-I",
        "-B",
        "-c",
        program,
        str(binary),
        active["version"],
    ]
    with subprocess.Popen(
        cmd,
        env=ENV,
        cwd="/",
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) as proc:
        try:
            proc.stdin.write(json.dumps(header).encode() + b"\n")
            proc.stdin.write(raw)
            for _, path in paths:
                with path.open("rb") as f:
                    shutil.copyfileobj(f, proc.stdin, 262144)
            proc.stdin.close()
            _need(proc.wait(timeout=40) == 0)
        finally:
            if proc.poll() is None:
                proc.kill()


def _rotation():
    release = _lib("release")
    root = APP / "cores"
    if root.exists():
        _trusted(root, True)
    return release.Rotation(
        root,
        ADMIN,
        release.architecture(),
        _write,
    )


def _query_release():
    """Runs only the fixed HTTPS lookup under a separate, ephemeral UID."""
    rot = _rotation()
    _need(not rot.pending.exists())
    try:
        pwd.getpwnam(QUERY_UNIT.removesuffix(".service"))
    except KeyError:
        pass
    else:
        raise ValueError("版本查询身份冲突")
    result = _exec(
        "/usr/bin/systemd-run",
        "--quiet",
        "--pipe",
        "--wait",
        "--collect",
        "--unit=" + QUERY_UNIT,
        "--property=DynamicUser=yes",
        "--property=PrivateDevices=yes",
        "--property=ProtectSystem=strict",
        "--property=ProtectHome=yes",
        "--property=NoNewPrivileges=yes",
        "--property=RuntimeMaxSec=20",
        "--property=LimitCORE=0",
        "--working-directory=" + str(APP),
        "--",
        "/usr/bin/python3",
        "-B",
        "-s",
        "-m",
        "modules.release",
        timeout=25,
        data=b"",
    )
    _need(len(result) <= 1024)
    return rot.remember(json.loads(result))


def _resume_after_upgrade(data):
    if data and data.get("mode"):
        _start_core(data["mode"])
        if data["mode"] == "tun":
            _resume_tun(_lib("network"))


def _finish_upgrade(commit):
    net = _lib("network")
    rot = _rotation()
    if not rot.pending.exists():
        return
    data = _journal()
    if data and data.get("mode"):
        if commit:
            _audit_listeners(data)
            _need(net.preflight(data["layout"], data) == data["baseline"])
            _clean_assets(data.get("files", {}).values())
        else:
            _halt(data["mode"])
    rot.finish(commit)
    if not commit:
        _resume_after_upgrade(data)


def _upgrade(msg, stream):
    rot = _rotation()
    data = _journal()
    _need(not data or "wifi" not in data)
    _need(set(msg) == {"action", "version", "size"})
    _need(type(msg["size"]) is int and 0 <= msg["size"] <= 48 << 20)
    _need((msg["version"] is None) == (msg["size"] == 0))
    if not rot.root.exists():
        rot.root.mkdir()
        rot.root.chmod(0o755)
    raw = stream.read(msg["size"])
    _need(len(raw) == msg["size"])
    doc = rot.prepare(msg["version"], raw)
    if doc.get("recovered"):
        return {"recovered": True, **rot.status()}
    candidate = (
        rot.root
        / ("staged" if msg["version"] is not None else "previous")
        / "mihomo"
    )
    try:
        _check_core(
            (
                CONFIG.read_bytes()
                if CONFIG.exists()
                else b'{"mode":"rule","rules":["MATCH,REJECT"]}'
            ),
            candidate,
        )
    except Exception:
        rot.finish(False)
        raise
    try:
        if data and data.get("mode"):
            _halt(data["mode"])
        rot.switch()
        _resume_after_upgrade(data)
    except Exception:
        _finish_upgrade(False)
        raise
    return {"version": doc["version"]}


def _activate(message, protected=None):
    net = _lib("network")
    layout = net.build(message["scopes"], net.interfaces(), protected)
    arm = layout["sides"].get("lan", {})
    if arm.get("singleArm"):
        proof = ADMIN / "side-approval.json"
        _trusted(proof)
        approved = json.loads(proof.read_bytes())
        _need(
            approved["hash"] == net.grant(arm)
            and approved["baseline"] == message["baseline"]
        )
        _need(
            approved.get("active")
            or (
                approved["expires"] > time.monotonic()
                and approved["boot"]
                == Path("/proc/sys/kernel/random/boot_id").read_text().strip()
            )
        )
    config = message["config"]
    _need(
        config.keys()
        <= {
            "proxies",
            "proxy-groups",
            "rule-providers",
            "proxy-providers",
            "rules",
            "sub-rules",
            "geo-auto-update",
            "geodata-mode",
            "geodata-loader",
            "dns",
            "hosts",
            "log-level",
            "mode",
            "profile",
            "ipv6",
        }
    )
    if layout["needsCore"]:
        raw = json.dumps(
            net.configure(
                config, layout, CONTROL, message.get("channel"), protected
            )
        ).encode()
        _check_core(raw, files=message.get("files", {}))
    old = _journal()
    net.check_ports(layout, old.get("layout") if old else None)
    if old:
        _need(not old.get("wifi"))
        net.audit_rules(old)
        _need(
            all(
                net.present(r["op"])
                for r in old["entries"]
                if r["op"][0] != "route"
            )
        )
        if old["layout"] == layout:
            _need(net.preflight(layout, old) == message["baseline"])
            if old.get("mode"):
                _halt(old["mode"])
                old["probePort"] = (message.get("channel") or {}).get("port")
                old["files"] = message.get("files", {})
                _seal(old)
                _write(CONFIG, raw)
                _start_core(old["mode"])
                if layout["tun"]:
                    _resume_tun(net)
            return
    if not layout["sides"]:
        _recover()
        return
    _need(net.preflight(layout, old) == message["baseline"])
    mode = ("tun" if layout["tun"] else "port") if layout["needsCore"] else None
    journal = old or {
        "entries": [],
        "boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        "tag": "clash-go-" + secrets.token_hex(8),
    }
    before, after = net.operations(layout, journal["tag"])
    if old and old.get("mode"):
        _halt(old["mode"])

    def sync():
        _seal(journal)

    # Old TUN marks and unreachable routes survive the whole restart.
    net.reconcile(before, journal, sync)
    retired = [
        r["op"] for r in journal["entries"] if r["op"] not in before + after
    ]
    guards = [
        op
        for op in retired
        if op[0] in ("fallback", "policy") or "REJECT" in op or "MARK" in op
    ]
    net.retain(journal, before + after + guards, sync)
    journal.update(
        layout=layout,
        probePort=(message.get("channel") or {}).get("port"),
        files=message.get("files", {}),
        mode=mode,
        baseline=message["baseline"],
    )
    sync()
    if mode:
        _write(CONFIG, raw)
        _start_core(mode)
    else:
        CONFIG.unlink(missing_ok=True)
    if mode == "tun":
        for _ in range(60):
            if Path("/sys/class/net/nkg-tun").exists():
                break
            time.sleep(0.1)
        else:
            raise RuntimeError()
    net.reconcile(after, journal, sync)
    net.retain(journal, before + after, sync)
    net.audit_rules(journal)
    if arm.get("singleArm"):
        _write(
            proof,
            {
                "hash": net.grant(arm),
                "baseline": message["baseline"],
                "active": True,
            },
        )


def _resume_tun(net):
    for _ in range(60):
        if Path("/sys/class/net/nkg-tun").exists():
            for record in _journal()["entries"]:
                if record["op"][0] == "route" and not net.present(record["op"]):
                    net._change(record["op"], True)
            return
        time.sleep(0.1)
    raise RuntimeError()


def _local_peer():
    with socket.fromfd(0, socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        pid, uid, _ = struct.unpack(
            "3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        )
    _need(
        pid > 1
        and uid == Path("/run/clash-go").stat().st_uid
        and str(pid) == _ctl("show", SERVICE, "-p", "MainPID", "--value")
    )
    return pid


def _audit_listeners(data):
    mode = data.get("mode")
    if not mode:
        return
    unit = f"clash-go-core@{mode}.service"
    pid = int(_ctl("show", unit, "-p", "MainPID", "--value"))
    _need(pid > 1)
    proc = Path("/proc") / str(pid)
    _need((proc / "exe").resolve() == BINARY)
    inodes = set()
    for descriptor in (proc / "fd").iterdir():
        try:
            target = os.readlink(descriptor)
        except FileNotFoundError:
            continue
        if target.startswith("socket:["):
            inodes.add(target[8:-1])
    found = set()
    for name in ("tcp", "tcp6"):
        table = Path("/proc/net") / name
        if not table.exists():
            continue
        for row in table.read_text().splitlines()[1:]:
            fields = row.split()
            if fields[3] == "0A" and fields[9] in inodes:
                found.add(fields[1])
    expected = set()
    for item in data["layout"]["listeners"]:
        address = socket.inet_aton(item["listen"])[::-1].hex().upper()
        expected.add(f"{address}:{item['port']:04X}")
    dns = data["layout"].get("dns")
    if dns:
        dns_host = socket.inet_aton(dns["address"])[::-1].hex().upper()
        expected.add(f"{dns_host}:{dns['dnsPort']:04X}")
    if data.get("probePort"):
        host = socket.inet_aton(_lib("network").LOCAL)[::-1].hex().upper()
        expected.add(f"{host}:{data['probePort']:04X}")
    _need(expected == found)
    expected_udp = {
        socket.inet_aton(v["listen"])[::-1].hex().upper() + f":{v['port']:04X}"
        for v in data["layout"]["listeners"]
        if v.get("udp")
    }
    if dns:
        expected_udp.add(f"{dns_host}:{dns['dnsPort']:04X}")
    if expected_udp:
        bound = {
            row.split()[1]
            for row in Path("/proc/net/udp").read_text().splitlines()[1:]
            if row.split()[9] in inodes
        }
        _need(expected_udp <= bound)


def _serve():
    pid = _local_peer()
    _identity()
    stream = sys.stdin.buffer
    line = stream.readline(13 << 20)
    _need(line.endswith(b"\n"))
    msg = json.loads(line)
    verb = msg["action"]
    if verb == "storage" and set(msg) == {"action"}:
        return {"bytes": quota.overhead(LAYOUT.base)}
    with _locked():
        if verb == "webport" and set(msg) == {"action", "request"}:
            with deployment.exclusive(ID, wait=2):
                return webport.request(
                    LAYOUT, RECORD, _deployment(), msg["request"], pid
                )
        protected = None
        if verb in ("apply", "preflight", "audit", "restart"):
            protected = webport.listening(pid) | {
                webport.preference(LAYOUT)["preferredPort"]
            }
        return _request(verb, msg, stream, protected)


def _request(verb, msg, stream, protected=None):
    net = _lib("network")
    if verb == "prepare-quit":
        with deployment.exclusive(ID):
            return _prepare_quit(msg)
    if verb == "take-reopen":
        return _take_reopen()
    if verb == "rebound":
        REBIND.unlink(missing_ok=True)
        _sync(ADMIN)
    elif verb == "install-font":
        _need(set(msg) == {"action", "size", "expected"})
        _need(type(msg["size"]) is int and 0 < msg["size"] <= 32 << 20)
        raw = stream.read(msg["size"])
        _need(len(raw) == msg["size"])
        return _lib("release").install_font(APP, msg["expected"], raw, _write)
    elif verb == "materialize":
        _materialize(msg, stream)
    elif verb == "verify-assets":
        _need(not _journal() or not _journal().get("mode"))
        _check_core(json.dumps(msg["config"]).encode(), files=msg["files"])
        _clean_assets(())
    elif verb == "upgrade":
        return _upgrade(msg, stream)
    elif verb == "upgrade-status":
        return _rotation().status()
    elif verb == "upgrade-check" and set(msg) == {"action"}:
        return _query_release()
    elif verb == "upgrade-offline" and set(msg) == {"action"}:
        return {"assets": _rotation().catalog()}
    elif verb == "upgrade-finish":
        _finish_upgrade(msg["commit"] is True)
    elif verb == "apply":
        with deployment.exclusive(ID):
            _activate(msg, protected)
    elif verb == "preflight":
        layout = net.build(msg["scopes"], net.interfaces(), protected)
        old = _journal()
        if old:
            net.audit_rules(old)
            _audit_listeners(old)
        net.check_ports(layout, old.get("layout") if old else None)
        if old:
            _need(all(net.present(r["op"]) for r in old["entries"]))
        return {"baseline": net.preflight(layout, old)}
    elif verb == "direct-stats":
        data = _journal()
        _need(data and data.get("layout"))
        return net.direct_counters(data)
    elif verb == "stats":
        data = _journal()
        _need(data and data.get("mode") in MODES)
        unit = "clash-go-core@" + data["mode"] + ".service"
        pid = int(_ctl("show", unit, "-p", "MainPID", "--value"))
        _need(
            pid > 1 and (Path("/proc") / str(pid) / "exe").resolve() == BINARY
        )
        return _lib("metrics").memory(pid)
    elif verb == "audit":
        data = _journal()
        if data:
            net.audit_rules(data)
            _need(all(net.present(r["op"]) for r in data["entries"]))
            _need(
                data["layout"]
                == net.build(msg["scopes"], net.interfaces(), protected)
            )
            _audit_listeners(data)
            _need(net.preflight(data["layout"], data) == data["baseline"])
            _clean_assets(data.get("files", {}).values())
            return {"verifiedEntries": len(data["entries"])}
        else:
            _need(not msg["scopes"])
            return {"verifiedEntries": 0}
    elif verb == "recover":
        _recover()
    elif verb == "restart":
        data = _journal()
        _need(data and data.get("mode") in MODES)
        net.audit_rules(data)
        _need(
            data["layout"]
            == net.build(msg["scopes"], net.interfaces(), protected)
        )
        _start_core(data["mode"], restart=True)
        if data["mode"] == "tun":
            _resume_tun(net)
    elif verb in ("wifi", "scan", "trial", "confirm", "cancel", "power"):
        return _wifi(verb, msg)
    else:
        raise ValueError()
    return {}


def _control_return(net, link):
    _need(link["usb"] and net.valid_management(link))
    block = ipaddress.ip_network(link["network"])
    family = "-4" if block.version == 4 else "-6"
    peers = net._ip(family, "neigh", "show", "dev", link["device"])
    for row in peers:
        if ipaddress.ip_address(row["dst"]) in block and set(
            row.get("state", [])
        ) & {"STALE", "REACHABLE", "DELAY", "PROBE"}:
            route = net._ip(
                family, "route", "get", row["dst"], "from", link["address"]
            )
            if route and route[0].get("dev") == link["device"]:
                return
    raise ValueError("管理回程未验证")


def _arm_rollback(trial):
    _exec(
        "/usr/bin/systemd-run",
        "--quiet",
        "--collect",
        "--unit=clash-go-wifi-rollback",
        "--on-active=60s",
        "--timer-property=AccuracySec=100ms",
        "--timer-property=RemainAfterElapse=no",
        "--property=StandardOutput=null",
        "--property=StandardError=null",
        "--",
        str(TOOLS / "ops"),
        "expire",
        trial["id"],
    )


def _clear_timer(trial):
    # Reboot removes transient units. Never stop a subsequent or foreign one.
    unit = "clash-go-wifi-rollback.timer"
    if not trial.get("timerId"):
        return
    try:
        current = _ctl("show", unit, "-p", "InvocationID", "--value")
    except subprocess.CalledProcessError:
        return
    if current == trial["timerId"]:
        _need(_ctl("show", unit, "-p", "Transient", "--value") == "yes")
        _ctl("stop", unit)


def _wifi(verb, msg):
    wifi = _lib("wireless")
    if verb == "wifi":
        return wifi.status()
    if verb == "scan":
        current = _journal() or {}
        _need(not current.get("wifi") and current.get("mode") in (None, "port"))
        return wifi.scan()
    if verb in ("trial", "power"):
        _need(not PENDING.exists())
        link = json.loads((ADMIN / "policy.json").read_bytes())
        _control_return(_lib("network"), link)
        trial = (
            wifi.prepare(msg["target"])
            if verb == "trial"
            else wifi.prepare_power(msg["enabled"])
        )
        if trial["old"]:
            trial["baseline"] = wifi.verify(trial["old"])
        data = {"wifi": trial, "entries": []}
        _seal(data)
        try:
            route = wifi.connect(trial)
            _control_return(_lib("network"), link)
            trial["route"] = route
            trial["deadline"] = time.monotonic() + 60
            _seal(data)
            _arm_rollback(trial)
            trial["timerId"] = _ctl(
                "show",
                "clash-go-wifi-rollback.timer",
                "-p",
                "InvocationID",
                "--value",
            )
            _need(re.fullmatch(r"[0-9a-f]{32}", trial["timerId"]))
            _seal(data)
            _need(time.monotonic() < trial["deadline"])
            return {
                "trialId": trial["id"],
                "remaining": 60,
                "route": route,
                "deadline": trial["deadline"],
            }
        except Exception:
            _recover()
            raise
    data = _journal()
    if not data:
        return {"confirmed": False}
    _need(data["wifi"]["id"] == msg["trialId"])
    trial = data["wifi"]
    if verb == "confirm" and time.monotonic() < trial["deadline"]:
        now = (
            wifi.verify_power(trial["power"])
            if "power" in trial
            else wifi.verify(trial["target"])
        )
        _need(now == trial["route"])
        link = json.loads((ADMIN / "policy.json").read_bytes())
        _control_return(_lib("network"), link)
        _need(time.monotonic() < trial["deadline"])
        _clear_timer(trial)
        _need(time.monotonic() < trial["deadline"])
        PENDING.unlink()
        _sync(ADMIN)
        return {"confirmed": True}
    _recover()
    return {"confirmed": False}


def _retention(legacy=False):
    key = (OLD_ADMIN if legacy else ADMIN) / "device.key"
    _trusted(key)
    _need(key.stat().st_size == 32)
    return {
        "appId": ID,
        "private": str(LAYOUT.mount if legacy else LAYOUT.data),
        "keyDigest": _digest(key.read_bytes()),
        **({} if legacy else {"storage": LAYOUT.record()}),
    }


def _check_purge():
    """Limits irreversible cleanup to recognized encrypted storage."""
    actual = LAYOUT.data
    folders = {
        "objects": r"[a-f0-9]{64}[.]enc",
        "pairings": r"[a-f0-9]{32}[.]enc",
        "revisions": r"[0-9]+[.]enc",
    }
    for path in actual.iterdir():
        _need(not path.is_symlink())
        if path.name == "logs":
            quota.log_files(actual)
        elif path.name in folders:
            home.check_data(path)
            for child in path.iterdir():
                if not re.fullmatch(folders[path.name], child.name):
                    raise cleanup.Conflict(path)
                cleanup.private_file(child, quota.PROGRAM)
        else:
            if path.name not in (
                "current.json",
                "startup-checks.json",
                "backup-state.enc",
                "external.enc",
                "login.enc",
                "runtime.enc",
            ):
                raise cleanup.Conflict(actual)
            cleanup.private_file(path, quota.PROGRAM)


def _validate_retained():
    cleanup.verify_mark(LAYOUT.base, ID)
    LAYOUT.check_home()
    cleanup.expect_absent({LAYOUT.entry, LAYOUT.mount})
    cleanup.check_tree(LAYOUT.base, {ADMIN, LAYOUT.data})
    _known_files(ADMIN, {"device.key", webport.FILE})
    port = webport.retained(LAYOUT)
    _check_purge()
    data = LAYOUT.data
    cleanup.check_tree(
        data,
        {
            data / p
            for p in ("current.json", "revisions", "objects", "runtime.enc")
        },
    )
    cleanup.check_tree(data / "revisions", {data / "revisions/1.enc"})
    master = ADMIN / "device.key"
    _trusted(master)
    vault = _lib("store")
    draft, objects = vault.retained(data, master.read_bytes())
    if (data / "objects").exists():
        _need(objects)
        cleanup.check_tree(data / "objects", set(objects))
    prefs = vault.runtime(data, master.read_bytes())
    _need(port or draft != vault.empty() or prefs["runRevision"] > 0)


def _retain(tx, purge):
    data = LAYOUT.data
    master = ADMIN / "device.key"
    runtime = data / "runtime.enc"
    has_runtime = runtime.exists()
    keep_port = webport.retained(LAYOUT, purge)
    if keep_port:
        port_data = (ADMIN / webport.FILE).read_bytes()
    if not (data / "current.json").exists():
        _need(purge or not any((data / "revisions").glob("*.enc")))
        _need(purge or not any((data / "objects").glob("*.enc")))
        purge = purge or not (has_runtime or keep_port)
    if not purge:
        _trusted(master)
        key = master.read_bytes()
        vault = _lib("store")
        if has_runtime:
            vault.runtime(data, key)
            saved_runtime = runtime.read_bytes()
        draft, objects = (
            vault.retained(data, key)
            if (data / "current.json").exists()
            else (vault.empty(), {})
        )
        purge = not (has_runtime or keep_port) and draft == vault.empty()
    if purge:
        relocate.move(tx, LAYOUT.base, None)
        return
    draft["revision"] = 1
    raw = vault.seal(key, b"state/1/1.enc", draft)
    need = len(raw) + sum(path.stat().st_size for path in objects)
    _need(need + (1 << 20) < shutil.disk_usage(LAYOUT.base).free)
    # Stage the verified original until every retained byte has been read back.
    base = LAYOUT.base
    staged = base.with_name("." + base.name + ".retiring")
    relocate.move(tx, base, None)
    for folder in (base, ADMIN, data, data / "revisions"):
        tx.mkdir(folder)
    cleanup.mark(base, ID)
    tx.file(master, key)
    if keep_port:
        tx.file(ADMIN / webport.FILE, port_data)
    if has_runtime:
        tx.file(runtime, saved_runtime)
    tx.file(data / "revisions/1.enc", raw)
    tx.file(data / "current.json", b'{"current":1}')
    if objects:
        tx.mkdir(data / "objects")
    for path, digest in objects.items():
        _need(_object_path(path))
        tx.allowed.add(path)
        source = staged / path.relative_to(base)

        def publish(source=source, path=path):
            with (
                source.open("rb") as src,
                storage.atomic(path, exclusive=True) as dest,
            ):
                shutil.copyfileobj(src, dest, 262144)

        tx.change(
            path, {"kind": "file", "mode": 0o600, "sha256": digest}, publish
        )
    _validate_retained()


def _runtime_paths():
    return {RUN, CORE, Path("/run/clash-go"), Path("/run/clash-go-core-verify")}


def _uninstall(purge, *, automatic=False):
    entry = _owned()
    warnings = _ctl("stop", SERVICE) or ()
    warnings += _recover() or ()
    if warnings:
        cleanup.verify_network()
        cleanup.settle_failures(warnings, execute=_exec)
    _ctl("stop", LAYOUT.unit)
    _need(not LAYOUT.check())
    _need(entry == _owned())
    _need(set(LAYOUT.base.iterdir()) == {ADMIN, LAYOUT.data})
    _known_files(
        ADMIN,
        (_ADMIN_FILES | _REC_FILES | {webport.FILE})
        - {"retained.json", "pending", "rotation.json"},
    )
    _check_purge()
    if not (ADMIN / "device.key").exists():
        _need(not (LAYOUT.data / "current.json").exists())
        _need(not any((LAYOUT.data / "revisions").glob("*.enc")))
        _need(not any((LAYOUT.data / "objects").glob("*.enc")))
    cleanup.expect_absent(_runtime_paths() - {RUN})
    if os.path.lexists(RUN):
        _trusted(RUN, True)
        cleanup.check_tree(RUN, {LOCK, MANUAL, RUN / "reopen.enc"})
    if automatic and os.path.lexists(APP):
        return
    tx = _deployment()
    tx.begin("remove")
    try:
        tx.data["purge"] = purge
        _remove_files(entry, purge, tx)
    except Exception:
        if tx.recover():
            _ctl("daemon-reload")
        raise
    tx.commit()


def _finish_removal():
    # Post-commit verification must still have access to standalone helpers.
    cleanup.expect_absent(
        {
            *(_link(u) for u in (BOOT, RECOVER)),
            *(
                UNITS / u
                for u in _lib("units").definitions()
                if u not in MONITORS
            ),
            *_runtime_paths(),
            LAYOUT.entry,
            LAYOUT.mount,
            RECORD,
        }
    )
    if os.path.lexists(LAYOUT.base):
        _validate_retained()
    if os.path.lexists(UNITS / WATCH):
        _ctl("stop", WATCH)


def _remove_files(entry, purge, tx):
    shortcut.Shortcut(LAYOUT).retire(tx, entry)
    for unit in (BOOT, RECOVER):
        if os.path.lexists(_link(unit)):
            tx.remove(_link(unit))
    for unit in entry["units"]:
        if unit not in MONITORS:
            tx.remove(UNITS / unit)
    _ctl("daemon-reload")
    LAYOUT.detach(tx)
    _discard_reopen(tx)
    for path, expected in ((LOCK, b""), (MANUAL, b"manual")):
        if os.path.lexists(path):
            _trusted(path)
            _need(path.read_bytes() == expected)
            with path.open("rb") as stream:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                tx.remove(path)
    if RUN.exists():
        tx.remove(RUN)
    helpers = []
    for name, digest in entry["files"].items():
        if Path(name).parent in (TOOLS, TOOLS / "shared"):
            _need(_digest(Path(name).read_bytes()) == digest)
            helpers.append(Path(name))
    tx.defer([_link(u) for u in MONITORS] + [UNITS / u for u in MONITORS])
    cleanup.retire_tools(tx, helpers, TOOLS)
    if entry["parentCreated"] and set(TOOLS.parent.iterdir()) == {TOOLS}:
        _trusted(TOOLS.parent, True)
        tx.defer([TOOLS.parent])
    _retain(tx, purge)


def _check():
    _resume_install()
    if not os.path.lexists(RECORD):
        return
    entry = _owned()
    if cleanup.absent(APP, entry["appsParent"]):
        _uninstall(False, automatic=True)
        return
    try:
        _identity()
    except (OSError, ValueError, KeyError):
        _ctl("--no-block", "stop", SERVICE)
        raise
    shortcut.Shortcut(LAYOUT).refresh(_deployment(), RECORD, entry, boot=True)


@contextmanager
def _locked():
    _runtime()
    fd = os.open(
        LOCK, os.O_CREAT | os.O_APPEND | os.O_WRONLY | os.O_NOFOLLOW, 0o600
    )
    with os.fdopen(fd, "a") as lock:
        _trusted(LOCK)
        _need(os.fstat(fd).st_nlink == 1)
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _dispatch(verb, args):
    _need(os.geteuid() == 0)
    os.umask(0o077)
    if verb in ("install", "check"):
        with deployment.exclusive(ID, wait=90 if verb == "install" else 0):
            if verb == "install":
                _install()
            else:
                _check()
        return {}
    if (
        verb in ("recover", "finish-exit", "uninstall")
        and _deployment().path.exists()
    ):
        with deployment.exclusive(ID):
            _resume_install()
        if not RECORD.exists():
            return {}
    # _serve validates the peer and then calls _identity (including _owned).
    if verb == "serve":
        return _serve()
    _owned(restoring=verb in ("recover", "finish-exit", "expire", "stop"))
    if verb == "finish-exit" and not args:
        with _locked():
            _finish_exit()
        return {}
    if verb == "reopen" and not args:
        return _reopen()
    if verb == "offline-exit" and not args:
        with deployment.exclusive(ID):
            _need(not setup.active(_lib("packages").TASK))
            phase = _ctl("show", SERVICE, "-p", "ActiveState", "--value")
            _need(phase in ("inactive", "failed"))
            with _locked():
                _recover()
        return {"accepted": True}
    if verb in ("storage", "logs/clear"):
        _identity()
        with deployment.exclusive(ID):
            _need(_ctl("show", SERVICE, "-p", "MainPID", "--value") == "0")
            usage = quota.Budget(
                LAYOUT.data, extra=lambda: quota.overhead(LAYOUT.base)
            )
            if verb == "storage":
                return usage.snapshot()
            _need(json.load(sys.stdin).get("confirm") is True)
            return usage.clear()
    if verb in (
        "setup",
        "setup-launch",
        "setup-status",
        "inspect",
        "startup-inspect",
    ):
        verified = _identity()
        pkg = _lib("packages")

        def inspect():
            current = _identity() if verb == "setup" else verified
            report = pkg.service_probe(
                APP, required_only=verb == "startup-inspect"
            )
            report["appDigest"] = apt.fingerprint(current["inventory"])
            return report

        if verb == "inspect":
            return inspect()
        if verb in ("setup-status", "startup-inspect"):
            active = setup.active(pkg.TASK)
            state = setup.read(ADMIN / "packages.json", ID)
            if active:
                return {
                    "stage": (
                        state["stage"]
                        if state.get("stage") in setup.WORKING
                        else "testing"
                    )
                }
            if state.get("stage") in setup.WORKING:
                return {"stage": "blocked", "reason": "interrupted"}
            if verb == "startup-inspect" and state.get("stage") not in (
                "review",
                "blocked",
            ):
                return {
                    "caps": inspect(),
                    "preferredPort": webport.preference(LAYOUT)[
                        "preferredPort"
                    ],
                }
            return {
                k: v
                for k, v in state.items()
                if k
                in ("stage", "approval", "reason", "report", "plan", "option")
            }
        if verb == "setup-launch":
            request = json.load(sys.stdin)
            setup.launch(
                pkg.TASK,
                TOOLS / "ops",
                pkg.ACTIONS,
                request["operation"],
                request.get("approval", "-"),
            )
            return {"stage": "testing"}
        with deployment.exclusive(ID):
            _identity()
            _need(len(args) == 2 and args[0] in pkg.ACTIONS)
            job = pkg.Job(ADMIN, inspect)
            if PENDING.exists() and args[0] not in ("cancel", "recheck"):
                job.blocked("busy")
            else:
                job.run(*args)
        return {}
    if verb == "core-prepare":
        _identity()
        _need(args[0] in MODES and _journal()["mode"] == args[0])
        _trusted(BINARY)
        _need(_rotation().info("active"))
        path = CORE / "config.yaml"
        _write(path, CONFIG.read_bytes())
        os.chown(path, CORE.stat().st_uid, -1)
        for name, source in _asset_files(_journal().get("files", {})):
            dest = CORE / name
            with source.open("rb") as f, dest.open("xb") as out:
                shutil.copyfileobj(f, out, 262144)
            os.chown(dest, CORE.stat().st_uid, -1)
        return {}
    if verb == "prepare":
        _identity()
        LAYOUT.check(mounted=True)
        if REBIND.exists():
            _write(Path("/run/clash-go/review-required"), b"review", 0o644)
        if not MANUAL.exists() and os.environ.get("NANOKVM_BOOT") == "1":
            _write(AUTO, b"approved", 0o644)
        else:
            AUTO.unlink(missing_ok=True)
        if MANUAL.exists() and not REBIND.exists():
            _write(AUTO.with_name("manual-open"), b"manual", 0o644)
        else:
            _discard_reopen()
        _need(_ctl("is-active", "clash-go-watch.path") == "active")
        _need(
            _exec("/usr/bin/findmnt", "-T", "/run", "-n", "-o", "FSTYPE")
            == "tmpfs"
        )
        _runtime()
        os.chown(SOCK, Path("/run/clash-go").stat().st_uid, -1)
        verb = "recover"
    if verb == "approve-bypass":
        _identity()
        data = json.load(sys.stdin)
        _need(
            data["expiry"] > time.monotonic()
            and data["expiry"] <= time.monotonic() + 121
        )
        net = _lib("network")
        _write(
            ADMIN / "side-approval.json",
            {
                "hash": net.grant(data["scope"]),
                "baseline": data["baseline"],
                "expires": data["expiry"],
                "boot": Path("/proc/sys/kernel/random/boot_id")
                .read_text()
                .strip(),
            },
        )
        return {}
    if verb == "start":
        _need(_ctl("show", SERVICE, "-p", "MainPID", "--value") == "0")
        with deployment.exclusive(ID):
            _bootstrap(json.load(sys.stdin))
    elif verb == "autostart" and not args:
        with deployment.exclusive(ID, wait=90):
            _autostart()
    elif verb == "stop":
        _ctl("stop", SERVICE)
        return _dispatch("recover", [])
    elif verb == "uninstall" and args in (["--keep"], ["--purge-confirmed"]):
        with deployment.exclusive(ID):
            _uninstall(args == ["--purge-confirmed"])
    elif verb in ("recover", "expire"):
        with _locked():
            if verb == "expire":
                trial = (_journal() or {}).get("wifi")
                if not trial or args != [trial["id"]]:
                    return {}
                _need(time.monotonic() >= trial["deadline"])
            _recover()
    else:
        raise ValueError()
    return {}


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    try:
        response = json.dumps(_dispatch(sys.argv[1], sys.argv[2:]))
        try:
            print(response, flush=True)
        except (BrokenPipeError, ConnectionResetError):
            # The authenticated RPC completed. A vanished reader must not
            # turn the interpreter's final stdout flush into exit code 120.
            if sys.argv[1:] != ["serve"]:
                raise
            with open(os.devnull, "w") as sink:
                os.dup2(sink.fileno(), sys.stdout.fileno())
    except cleanup.Conflict as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False))
        sys.exit(1)
    except Exception as error:  # noqa: BLE001 - suppress sensitive tracebacks
        if (
            sys.argv[1:2] == ["check"]
            and isinstance(error, OSError)
            and error.errno in cleanup.RETRY
        ):
            sys.exit(75)
        print('{"error":"系统检查或操作失败，请核对权限、网络和恢复记录"}')
        sys.exit(1)
