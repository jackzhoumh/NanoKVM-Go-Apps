"""Per-application persistent roots and dynamic-user state mount contracts."""

from __future__ import annotations

import os
import stat
from pathlib import Path

from . import deployment, ownership, relocate

HISTORY_APPS = ("dice-go", "monitor-go", "pet-go", "ai-dashboard")


def _require(value: bool) -> None:
    if not value:
        raise ValueError("private storage ownership conflict")


def trusted(path: Path, *, private: bool = True) -> None:
    """Checks a real administrative directory or raises on unsafe ownership."""
    info = ownership.trusted(path, directory=True)
    if private:
        _require(stat.S_IMODE(info.st_mode) == 0o700)


def check_data(path: Path) -> None:
    """Checks a real private directory owned by root or a dynamic identity."""
    info = path.lstat()
    _require(
        stat.S_ISDIR(info.st_mode)
        and path.resolve() == path
        and stat.S_IMODE(info.st_mode) == 0o700
        and (
            info.st_uid in (os.geteuid(), 65534)
            or 61184 <= info.st_uid <= 65519
        )
    )


class Layout:
    """Maps the device tree below root, also usable with isolated test roots."""

    def __init__(
        self,
        app: str,
        root: Path = Path("/"),
        *,
        recordings: bool = False,
        history: bool = False,
    ) -> None:
        _require(app in ("voice-record", "clash-go", *HISTORY_APPS))
        _require(not recordings or app == "voice-record")
        _require(not history or app in HISTORY_APPS)
        self.name = app
        self.output = recordings or history
        product = "history" if history else "recordings"
        leaf = f"{app}-{product}" if self.output else app
        self.root = root
        self.base = root / "home" / app
        self.admin = self.base / "admin"
        self.data = self.base / (product if self.output else "data")
        self.recovery = self.base / "recovery"
        self.entry = root / "var/lib" / leaf
        self.mount = self.entry.parent / "private" / leaf
        self.unit = "var-lib-private-" + leaf.replace("-", r"\x2d") + ".mount"

    def resources(self) -> set[Path]:
        """Returns the fixed paths managed by the deployment journal."""
        return {
            self.base,
            self.admin,
            self.data,
            self.recovery,
            self.mount.parent,
            self.mount,
            self.entry,
        }

    def record(self, *, previous: bool = False) -> dict:
        """Returns stable device paths for installed and retained receipts."""
        names = {
            "home": self.base,
            "admin": self.admin,
            "data": self.data,
            "state": self.entry,
            "mount": self.mount,
        }
        if self.name == "clash-go" and previous:
            names["recovery"] = self.recovery
        if self.name in ("voice-record", *HISTORY_APPS) and not (
            self.output or previous
        ):
            extras = Layout(
                self.name,
                self.root,
                recordings=self.name == "voice-record",
                history=self.name in HISTORY_APPS,
            )
            names[extras.data.name] = extras.data
            names.update(
                productState=extras.entry,
                productMount=extras.mount,
            )
        return {
            **{
                k: "/" + str(p.relative_to(self.root)) for k, p in names.items()
            },
            "unit": self.unit,
            **({"productUnit": extras.unit} if "productState" in names else {}),
        }

    def definition(self) -> str:
        """Builds a demand-only host bind mount for the private state path."""
        paths = self.record()
        return f"""[Unit]
Description=Private persistent state for {self.name}
DefaultDependencies=no
RequiresMountsFor={paths["home"]} /var/lib/private
After=local-fs.target
Before=umount.target
Conflicts=umount.target
StopWhenUnneeded=yes
AssertPathIsDirectory={paths["data"]}
AssertPathIsDirectory={paths["mount"]}
AssertPathIsSymbolicLink=!{paths["home"]}
AssertPathIsSymbolicLink=!{paths["data"]}
AssertPathIsSymbolicLink=!{paths["mount"]}

[Mount]
What={paths["data"]}
Where={paths["mount"]}
Type=none
Options=bind,nosuid,nodev,noexec
DirectoryMode=0700
"""

    def check_home(self, *, table: set[Path] | None = None) -> None:
        """Rejects substituted, mounted, or non-private persistent roots."""
        trusted(self.base.parent, private=False)
        trusted(self.base)
        trusted(self.admin)
        check_data(self.data)
        if table is None:
            table = relocate.mounts()
        _require(not any(p.is_relative_to(self.base) for p in table))

    def service_path(self) -> Path:
        """Returns the systemd entry only inside the mounted service view."""
        expected = ["/var/lib/" + self.name]
        if self.name == "voice-record":
            expected.append(expected[0] + "-recordings")
        elif self.name in HISTORY_APPS:
            expected.append(expected[0] + "-history")
        _require(os.environ.get("STATE_DIRECTORY", "").split(":") == expected)
        _require(self.entry.resolve(strict=True) == self.mount)
        _require(self.mount in relocate.mounts())
        return self.entry

    def _parents(self, *, namespaced: bool = False) -> None:
        trusted(self.base.parent, private=False)
        trusted(self.entry.parent, private=False)
        if os.path.lexists(self.mount.parent):
            trusted(self.mount.parent, private=not namespaced)

    def _link(self) -> None:
        _require(self.entry.is_symlink())
        dest = self.entry.parent / os.readlink(self.entry)
        _require(dest == self.mount and self.mount.resolve() == self.mount)

    def check(self, *, mounted: bool = False) -> bool:
        """Checks the endpoint and returns mount status. Raises on mismatch."""
        table = relocate.mounts()
        # PID 1 overlays the private parent in a DynamicUser unit. Only the
        # verified data mount is exposed there, even during privileged checks.
        isolated = (
            self.mount.parent in table
            and self.mount in table
            and not os.path.samefile("/proc/self/ns/mnt", "/proc/1/ns/mnt")
        )
        self._parents(namespaced=isolated)
        self.check_home(table=table)
        self._link()
        _require(not any(self.mount in p.parents for p in table))
        if self.mount in table:
            _require(self.mount.samefile(self.data))
            return True
        _require(not mounted)
        trusted(self.mount)
        _require(not any(self.mount.iterdir()))
        return False

    def prepare(
        self,
        tx: deployment.Journal,
        *,
        legacy: bool = False,
        admin_from: Path | None = None,
    ) -> None:
        """Creates the private tree or migrates a verified legacy deployment."""
        self._parents()
        _require(not os.path.lexists(self.base))
        present = os.path.lexists(self.entry)
        _require(present == os.path.lexists(self.mount))
        if present:
            _require(legacy)
            self._link()
            check_data(self.mount)
        tx.mkdir(self.base)
        if admin_from is None:
            tx.mkdir(self.admin)
        else:
            _require(legacy)
            trusted(admin_from)
            relocate.move(tx, admin_from, self.admin)
        if present:
            relocate.move(tx, self.mount, self.data)
        else:
            tx.mkdir(self.data)

    def attach(self, tx: deployment.Journal) -> None:
        """Installs an empty mount point and a precise dynamic-user alias."""
        self._parents()
        self.check_home()
        target = str(self.mount.relative_to(self.entry.parent))
        if not self.mount.parent.exists():
            tx.mkdir(self.mount.parent)
        tx.mkdir(self.mount)
        if os.path.lexists(self.entry):
            self._link()
            if os.readlink(self.entry) != target:
                tx.remove(self.entry)
        if not os.path.lexists(self.entry):
            tx.link(self.entry, target)
        self.check()

    def detach(self, tx: deployment.Journal) -> None:
        """Removes only the verified, unmounted access paths."""
        _require(not self.check())
        tx.remove(self.entry)
        tx.remove(self.mount)
