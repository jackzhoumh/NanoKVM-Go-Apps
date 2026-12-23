"""Recoverable, allowlisted installation journal for a single application."""

import base64
import errno
import io
import os
import socket
import subprocess
import sys
import time
import zipfile
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path

from . import ownership, relocate, storage


def _restore_object(path: Path, before: dict, raw: str | None) -> None:
    if before["kind"] == "file":
        data = base64.b64decode(raw, validate=True)
        if ownership.file_state(data, before["mode"]) != before:
            raise ValueError("invalid prior content")
        storage.write(path, data, before["mode"])
    elif before["kind"] == "directory":
        path.mkdir(mode=before["mode"])
        path.chmod(before["mode"])
    elif before["kind"] == "link":
        path.symlink_to(before["target"])
    else:
        raise ValueError("unknown prior object")


def check_units(
    names: Iterable[str],
    folders: Iterable[Path],
    *,
    owned: Path | None = None,
    transient: tuple[str, ...] = (),
) -> None:
    """Rejects conflicting units and drop-ins using one unit-path snapshot."""
    names = set(names)
    for folder in set(folders):
        for name in names:
            if (
                (folder != owned or name in transient)
                and os.path.lexists(folder / name)
                or os.path.lexists(folder / (name + ".d"))
            ):
                raise ValueError("unit conflict")


@contextmanager
def exclusive(app_id: str, *, wait: float = 0) -> Iterator[None]:
    """Serializes jobs, allowing bounded waits during rapid reinstalls."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as lease:
        deadline = time.monotonic() + wait
        while True:
            try:
                lease.bind("\0" + app_id + ".deployment")
                break
            except OSError as error:
                if (
                    error.errno != errno.EADDRINUSE
                    or time.monotonic() >= deadline
                ):
                    raise
                time.sleep(0.25)
        yield


class Journal:
    """Writes intent before each change and reverses only matching objects."""

    def __init__(self, path: Path, app_id: str, allowed: set[Path]) -> None:
        self.path = path
        self.app_id = app_id
        self.allowed = set(allowed)
        self.rescue = path.with_suffix(".pyz")
        if path.name.endswith("-deployment.json"):
            self.allowed.add(self.rescue)
        self.data = {}
        self.created_file = None
        self.before_finish = None
        self.after_finish = None

    def begin(self, action: str) -> None:
        """Starts after preflight. Refuses to replace an earlier intent."""
        self.data = {"appId": self.app_id, "action": action, "steps": []}
        self.persist(exclusive=True)

    def persist(self, *, exclusive: bool = False, reserve: int = 0) -> None:
        """Refuses an intent that cannot be read back after interruption."""
        raw = storage.encode(self.data)
        if len(raw) + reserve > ownership.MAX_FILE:
            raise ValueError("journal capacity exceeded")
        storage.write(self.path, raw, exclusive=exclusive)

    def intent(self, step: dict) -> None:
        """Reserves space for progress, verification and activation flags."""
        steps = self.data["steps"]
        steps.append(step)
        try:
            self.persist(reserve=relocate.PROGRESS_RESERVE)
        except BaseException:
            steps.pop()
            raise

    def change(
        self,
        path: Path,
        expected: dict,
        operation: Callable,
        *,
        replace: bool = False,
        registered: str | None = None,
    ) -> None:
        """Performs and verifies one declared operation or raises on drift."""
        if path not in self.allowed:
            raise ValueError("unknown resource")
        unchanged = registered is not None and registered == expected.get(
            "sha256"
        )
        old = ownership.observe(path, backup=not unchanged)
        if registered is not None:
            prior = {k: v for k, v in old.items() if k != "content"}
            if prior != {**expected, "sha256": registered}:
                raise ValueError("registered file changed")
            if prior == expected:
                return
        elif old["kind"] != "absent" and not replace:
            raise FileExistsError()
        step = {
            "path": str(path),
            "before": old,
            "after": expected,
            "phase": "prepared",
        }
        self.intent(step)
        try:
            operation()
        except FileExistsError:
            # An exclusive create lost a race. Never undo the winner's object.
            if old["kind"] == "absent":
                self.data["steps"].pop()
                self.persist()
            raise
        storage.sync(path.parent)
        if ownership.observe(path) != expected:
            raise ValueError("write verification failed")
        step["phase"] = "verified"
        self.persist()

    def file(
        self,
        path: Path,
        raw: bytes,
        mode: int = 0o600,
        write: Callable | None = None,
        *,
        replace: bool = False,
    ) -> None:
        """Publishes one checked file, exclusively unless replacing it."""
        operation = write or partial(
            storage.write, path, raw, mode, exclusive=not replace
        )
        self.change(
            path, ownership.file_state(raw, mode), operation, replace=replace
        )

    def install_files(
        self,
        files: dict[Path, tuple[bytes, int]],
        registered: dict[str, str],
        write: Callable,
    ) -> None:
        """Rechecks prior receipts and publishes only changed fixed files."""
        for path, (raw, mode) in files.items():
            self.change(
                path,
                ownership.file_state(raw, mode),
                partial(write, path, raw, mode, str(path) not in registered),
                registered=registered.get(str(path)),
            )

    def link(self, path: Path, target: str) -> None:
        """Creates an allowlisted symlink and verifies its literal target."""
        self.change(
            path,
            {"kind": "link", "target": target},
            partial(path.symlink_to, target),
        )

    def mkdir(self, path: Path, mode: int = 0o700) -> None:
        """Creates a new private directory without claiming another one."""

        def create():
            path.mkdir(mode=mode)
            path.chmod(mode)

        self.change(path, {"kind": "directory", "mode": mode}, create)

    def remove(self, path: Path) -> None:
        """Journals removal of an already validated object."""
        self.change(
            path,
            {"kind": "absent"},
            (
                path.rmdir
                if not path.is_symlink() and path.is_dir()
                else path.unlink
            ),
            replace=True,
        )

    def pin_directory(self, path: Path) -> None:
        """Requires the same package-marked public directory on rollback."""
        if path not in self.allowed:
            raise ValueError("unknown directory")
        self.data.setdefault("markedRoots", {})[str(path)] = path.lstat().st_ino
        self.persist(reserve=relocate.PROGRESS_RESERVE)

    def defer(self, paths: list[Path], *, marked: bool = False) -> None:
        """Record fixed objects, including private directories and their IDs."""
        table = relocate.mounts()
        self.data.setdefault("finishVersion", 2)
        self.data.setdefault("finishCursor", 0)
        for path in paths:
            if path not in self.allowed:
                raise ValueError("unknown cleanup resource")
            state = ownership.observe(path, table=table)
            if state["kind"] == "absent":
                raise ValueError("missing cleanup resource")
            meta = path.lstat()
            state["identity"] = [meta.st_dev, meta.st_ino]
            if marked:
                state["inode"] = meta.st_ino
            self.data.setdefault("finish", []).append([str(path), state])
        self.persist(reserve=relocate.PROGRESS_RESERVE)

    def _pending_state(self, path, state, table=None):
        actual = ownership.observe(path, table=table)
        if actual["kind"] == "absent":
            return actual
        if "identity" in state:
            info = path.lstat()
            actual["identity"] = [info.st_dev, info.st_ino]
        if "inode" in state:
            actual["inode"] = path.lstat().st_ino
            if actual["kind"] == "directory":
                from . import cleanup

                cleanup.verify_mark(path, self.app_id, private=False)
        return actual

    def _preflight(self, pending):
        """Reject drift anywhere, before consuming even one remaining object."""
        table = relocate.mounts()
        version = self.data.get("finishVersion", 1)
        cursor = self.data.get("finishCursor", 0)
        intent = self.data.get("deleting")
        if (
            version not in (1, 2)
            or type(cursor) is not int
            or not 0 <= cursor <= len(pending)
            or version == 1
            and (cursor or intent is not None)
            or intent is not None
            and (
                type(intent) is not int
                or intent != cursor
                or cursor >= len(pending)
            )
        ):
            raise ValueError("invalid cleanup checkpoint")
        planned = {Path(name) for name, _ in pending}
        if len(planned) != len(pending) or not planned <= self.allowed:
            raise ValueError("invalid cleanup inventory")
        for index, (name, state) in enumerate(pending):
            path = Path(name)
            if version == 2 and "identity" not in state:
                raise ValueError("missing cleanup identity")
            actual = self._pending_state(path, state, table)
            if actual["kind"] == "absent":
                if index < cursor or index == intent:
                    continue
                raise ValueError("unexpected missing resource")
            if index < cursor or actual != state:
                raise ValueError("cleanup resource replaced")
            if actual["kind"] == "directory":
                if any(p not in planned for p in path.iterdir()):
                    raise ValueError("unexpected cleanup resource")
                if any(
                    Path(n).is_relative_to(path)
                    for n, _ in pending[index + 1 :]
                ):
                    raise ValueError("invalid cleanup order")

        if version == 1:
            # Legacy records must still match in full. Never infer progress
            # from missing files or derive a new allowlist from the directory.
            for name, state in pending:
                meta = Path(name).lstat()
                state["identity"] = [meta.st_dev, meta.st_ino]
            self.data.update(finishVersion=2, finishCursor=0)
            self.persist(reserve=relocate.PROGRESS_RESERVE)
        return cursor

    def _prepare_rescue(self, pending: list) -> None:
        """Publish a private, self-contained finalizer before losing imports."""
        if self.rescue not in self.allowed or self.data["action"] != "remove":
            return
        # The archive fixes the authorized path list in trusted code. Never
        # import modules, execute instructions or add paths from the journal.
        files = helpers()
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            for name in (
                "__init__",
                "deployment",
                "ownership",
                "storage",
                "quota",
                "cleanup",
                "relocate",
                "home",
            ):
                leaf = name + ".py"
                archive.writestr(zipfile.ZipInfo("shared/" + leaf), files[leaf])
            paths = tuple(n for n, _ in pending) + (str(self.rescue),)
            entry = (
                "from shared.deployment import resume_tail\n"
                f"resume_tail({str(self.path)!r}, {self.app_id!r}, {paths!r})\n"
            )
            archive.writestr(zipfile.ZipInfo("__main__.py"), entry)
        self.file(self.rescue, stream.getvalue())
        self.defer([self.rescue])

    def _finish(self, pending: list) -> None:
        cursor = self._preflight(pending)
        if self.before_finish:
            self.before_finish()
        self._preflight(pending)
        if pending and Path(pending[-1][0]) == self.rescue:
            self.data["tailDigest"] = ownership.digest(storage.encode(pending))
            self.persist(reserve=relocate.PROGRESS_RESERVE)
        remaining = {Path(n) for n, _ in pending[cursor:]}
        folders = {
            Path(n): value
            for n, value in pending[cursor:]
            if value["kind"] == "directory"
        }
        after = self.after_finish
        for index in range(cursor, len(pending)):
            name, state = pending[index]
            path = Path(name)
            if path == self.rescue and after:
                after()
                after = None
            in_flight = self.data.get("deleting") == index
            if not in_flight:
                self.data["deleting"] = index
                self.persist(reserve=relocate.PROGRESS_RESERVE)
            # Recheck siblings after intent so a new file cannot silently
            # cost the operator their remaining repair entry and watcher.
            table = relocate.mounts()
            for directory, saved in folders.items():
                if (
                    in_flight
                    and directory == path
                    and not os.path.lexists(path)
                ):
                    continue
                if self._pending_state(directory, saved, table) != saved:
                    raise ValueError("cleanup directory replaced")
                if any(p not in remaining for p in directory.iterdir()):
                    raise ValueError("unexpected cleanup resource")
            actual = self._pending_state(path, state, table)
            if actual["kind"] == "absent" and not in_flight:
                raise ValueError("unexpected missing resource")
            if actual["kind"] != "absent":
                if actual != state:
                    raise ValueError("cleanup resource replaced")
                if actual["kind"] == "directory":
                    path.rmdir()
                else:
                    path.unlink()
            storage.sync(path.parent)
            if os.path.lexists(path):
                raise ValueError("incomplete cleanup")
            self.data["finishCursor"] = index + 1
            self.data.pop("deleting")
            self.persist(reserve=relocate.PROGRESS_RESERVE)
            remaining.remove(path)
            folders.pop(path, None)
        if after:
            after()
        if any(os.path.lexists(name) for name, _ in pending):
            raise ValueError("incomplete cleanup")

    def commit(self) -> None:
        """Drops the intent only after all required checks have passed."""
        moves = [s for s in self.data["steps"] if "move" in s]
        checked = {}
        pending = self.data.get("finish", [])
        if (moves or pending) and not self.data.get("committed"):
            for step in moves:
                checked[step["move"]] = relocate.verify(step, self.allowed)
            if pending:
                self._preflight(pending)
                self._prepare_rescue(pending)
            # A committed transaction only needs its cleanup evidence.
            old = self.data
            self.data = {**old, "committed": True, "steps": moves}
            try:
                self.persist(reserve=relocate.PROGRESS_RESERVE)
            except BaseException:
                self.data = old
                raise
        if pending:
            self._preflight(pending)
        for step in moves:
            relocate.finish(
                step, self, commit=True, verified=checked.get(step["move"])
            )
        if pending:
            self._finish(pending)
        self.path.unlink()
        storage.sync(self.path.parent)

    def activating(self) -> None:
        """Marks an installed receipt ready for its first service activation."""
        self.data["activating"] = True
        self.persist()

    def load(self) -> bool:
        """Loads an owned intent before deciding how to recover it."""
        if not os.path.lexists(self.path):
            return False
        self.data = ownership.record(self.path, self.app_id)
        if not isinstance(self.data.get("steps"), list):
            raise TypeError("invalid journal steps")
        return True

    def _restore(self, step: dict) -> None:
        path = Path(step["path"])
        if path not in self.allowed and not (
            self.created_file
            and self.created_file(path)
            and step["before"]["kind"] == "absent"
            and step["after"]["kind"] == "file"
        ):
            raise ValueError("journal path conflict")
        for folder in (path.parent, path):
            inode = self.data.get("markedRoots", {}).get(str(folder))
            if inode is not None:
                expected = {"kind": "directory", "mode": 0o755, "inode": inode}
                current = self._pending_state(folder, expected)
                if current["kind"] != "absent" and current != expected:
                    raise ValueError("rollback directory replaced")
        before = step["before"].copy()
        raw = before.pop("content", None)
        actual = ownership.observe(path)
        if actual == before:
            return
        if actual != step["after"]:
            raise ValueError("resource replaced")
        if before["kind"] == "absent":
            if actual["kind"] == "directory":
                path.rmdir()
            else:
                path.unlink()
        else:
            _restore_object(path, before, raw)
        storage.sync(path.parent)
        if ownership.observe(path) != before:
            raise ValueError("incomplete rollback")

    def rollback_to(self, count: int) -> None:
        """Undoes steps after a checkpoint, stopping on any changed resource."""
        steps = self.data["steps"]
        if self.data.get("committed") or not 0 <= count <= len(steps):
            raise ValueError("invalid rollback checkpoint")
        while len(steps) > count:
            step = steps[-1]
            if "move" in step:
                relocate.finish(step, self, commit=False)
            else:
                self._restore(step)
            steps.pop()
            self.persist()

    def recover(self) -> bool:
        """Reverses an incomplete deployment. Conflicts retain the journal."""
        if not self.load():
            return False
        if not self.data.get("committed"):
            self.data.pop("finish", None)
            if self.data.pop("activating", None):
                self.persist()
            self.rollback_to(0)
        self.commit()
        return True


def resume_tail(path: str, app_id: str, names: tuple[str, ...]) -> None:
    """Resume an already verified tail from the isolated finalizer only.

    An earlier interruption must go through the ordinary application-specific
    recovery path, including all product and network checks.
    """
    tx = Journal(Path(path), app_id, {Path(n) for n in names})
    if not sys.flags.isolated or Path(sys.argv[0]) != tx.rescue:
        raise PermissionError("isolated finalizer required")
    with exclusive(app_id):
        if not tx.load() or not tx.data.get("committed"):
            raise ValueError("cleanup not committed")
        pending = tx.data["finish"]
        if (
            tx.data["action"] != "remove"
            or tx.data.get("finishVersion") != 2
            or tuple(n for n, _ in pending) != names
            or Path(names[-1]) != tx.rescue
            or tx.data.get("tailDigest")
            != ownership.digest(storage.encode(pending))
        ):
            raise ValueError("unverified finalizer")
        # No moves, installation, retention changes or rollback are allowed.
        tx._preflight(pending)
        tx.after_finish = lambda: subprocess.run(
            ["/usr/bin/systemctl", "daemon-reload"], check=True, timeout=70
        )
        tx._finish(pending)
        tx.path.unlink()
        storage.sync(tx.path.parent)


OLD_HELPERS = (
    "__init__",
    "storage",
    "ownership",
    "deployment",
    "apt",
    "dependencies",
    "setup",
)
HOME_HELPERS = OLD_HELPERS + ("home", "relocate")
DATA_HELPERS = HOME_HELPERS + ("quota",)
HELPERS = DATA_HELPERS + ("cleanup", "shortcut", "webport", "port_policy")


def helpers(*, paths_only: bool = False) -> dict[str, bytes]:
    """Reads exactly the standard-library modules needed outside the app."""
    if paths_only:
        return {name + ".py": b"" for name in HELPERS}
    directory = Path(__file__).resolve().parent
    result = {}
    for name in HELPERS:
        path = directory / (name + ".py")
        if path.resolve() != path or not path.is_file():
            raise ValueError("invalid helper")
        result[path.name] = path.read_bytes()
    return result


def setup_runtime(app: Path) -> None:
    """Expose the verified app to the one-shot dependency setup process.

    Call after verifying the installed inventory under the deployment lock.
    The external remover has already imported its own minimal shared package.
    Keep that package first and let it find runtime-only siblings in the app.
    """
    runtime = app / "shared"
    ownership.trusted(app, True)
    ownership.trusted(runtime, True)
    ownership.trusted(runtime / "__init__.py")
    paths = sys.modules[__package__].__path__
    if str(runtime) not in paths:
        paths.append(str(runtime))
    sys.path.insert(0, str(app))


def launch_service(
    system: Callable, name: str, boot: bool, root: Path = Path("/")
) -> None:
    """Marks just the synchronous boot invocation in systemd's private directory.

    The boot unit owns and removes this directory. Manual starts and failure
    restarts must not inherit the initial wait for the first user.
    """
    if not boot or root != Path("/"):
        system("--no-block", "start", name)
        return
    directory = Path("/run") / (name.removesuffix(".service") + "-boot")
    ownership.trusted(directory, True)
    if os.environ.get("RUNTIME_DIRECTORY") != str(directory):
        raise ValueError("invalid startup context")
    marker = directory / "launch"
    ticks = Path("/proc/self/stat").read_text().rsplit(")", 1)[1].split()
    stamp = int(ticks[19]) / os.sysconf("SC_CLK_TCK")
    body = f"NANOKVM_BOOT=1\nNANOKVM_START={stamp}\n"
    storage.write(marker, body.encode(), exclusive=True)
    try:
        system("start", name)
    finally:
        marker.unlink(missing_ok=True)
