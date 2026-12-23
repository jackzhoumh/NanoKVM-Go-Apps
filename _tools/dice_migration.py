"""Check stopped Dice data, make one device-only copy, and compare read-only."""

import argparse
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

APP_ID = "io.github.jackzhoumh.dice_go"
MARK = "user.nanokvm.appId"
BASE = Path("/home/dice-go")
BACKUP = BASE.with_name(BASE.name + "-migration")
HISTORY = "history/rolls.sqlite"
FILES = (HISTORY, "admin/web-port.json", "data/settings.json")
FOLDERS = ("admin", "data", "history")


def require(condition: bool) -> None:
    """Stop on an incomplete or unsafe snapshot without printing its contents."""
    if not condition:
        raise ValueError("Dice migration check failed")


def private(path: Path, directory: bool) -> os.stat_result:
    """Reject foreign object types, unsafe modes, links and nested mounts."""
    st = path.lstat()
    require(path.resolve() == path and not path.is_mount())
    if directory:
        require(stat.S_ISDIR(st.st_mode) and stat.S_IMODE(st.st_mode) == 0o700)
    else:
        require(stat.S_ISREG(st.st_mode) and stat.S_IMODE(st.st_mode) == 0o600)
        require(st.st_nlink == 1)
    return st


def inspect(root: Path) -> dict:
    """Validate ownership and all records while holding the deployment lock."""
    require(private(root, True).st_uid == os.geteuid())
    require(os.getxattr(root, MARK, follow_symlinks=False) == APP_ID.encode())
    require({p.name for p in root.iterdir()} <= set(FOLDERS))
    files = {}
    for folder in FOLDERS:
        parent = root / folder
        if not os.path.lexists(parent):
            continue
        owner = private(parent, True).st_uid
        require(folder == "history" or owner == os.geteuid())
        for path in parent.iterdir():
            leaf = str(path.relative_to(root))
            require(leaf in FILES)
            st = private(path, False)
            require(st.st_uid == owner)
            require(st.st_dev == root.stat().st_dev)
            with open(path, "rb", opener=_nofollow) as stream:
                require(os.path.samestat(st, os.fstat(stream.fileno())))
                sha = hashlib.file_digest(stream, "sha256").hexdigest()
            files[leaf] = (st.st_size, sha)
    require(HISTORY in files)
    uri = (root / HISTORY).as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        require(db.execute("PRAGMA quick_check").fetchall() == [("ok",)])
        require(db.execute("SELECT count(*) FROM meta").fetchone() == (1,))
        count, unique = db.execute(
            "SELECT count(*),count(DISTINCT rid) FROM rolls"
        ).fetchone()
        require(count == unique)
        for rid, raw in db.execute("SELECT rid,payload FROM rolls"):
            row = json.loads(raw)
            require(row["roundId"] == rid and isinstance(row["groups"], list))
            require(type(row["total"]) is int)
            require(isinstance(row["configSnapshot"], dict))
    for leaf in FILES[1:]:
        if leaf in files:
            require(files[leaf][0] <= 65536)
            require(isinstance(json.loads((root / leaf).read_bytes()), dict))
    return {"records": count, "files": files}


def _nofollow(name, flags):
    return os.open(name, flags | os.O_NOFOLLOW, 0o600)


def sync(path: Path) -> None:
    """Flush directory metadata at a completed copy boundary."""
    fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def copy_checked(root: Path, target: Path) -> dict:
    """Create a new private directory. Never merge, remove or overwrite."""
    source = inspect(root)
    require(target.parent.resolve() == target.parent)
    parent = target.parent.stat()
    require(parent.st_uid == os.geteuid() and not parent.st_mode & 0o022)
    needed = sum(size for size, _ in source["files"].values())
    require(shutil.disk_usage(target.parent).free >= needed + (256 << 20))
    target.mkdir(mode=0o700)
    os.setxattr(target, MARK, APP_ID.encode(), os.XATTR_CREATE)
    for leaf in source["files"]:
        dst = target / leaf
        dst.parent.mkdir(mode=0o700)
        with (
            open(root / leaf, "rb", opener=_nofollow) as src,
            open(dst, "xb", opener=_nofollow) as out,
        ):
            shutil.copyfileobj(src, out, 1 << 16)
            out.flush()
            os.fsync(out.fileno())
        sync(dst.parent)
    sync(target)
    sync(target.parent)
    require(source == inspect(target) == inspect(root))
    return source


def rehearsal(folder: Path) -> dict:
    """Simulate interruption, refusal and recovery without production paths."""
    source = folder / "fixture"
    (source / "history").mkdir(mode=0o700, parents=True)
    source.chmod(0o700)
    os.setxattr(source, MARK, APP_ID.encode(), os.XATTR_CREATE)
    for leaf in FILES[1:]:
        path = source / leaf
        path.parent.mkdir(mode=0o700)
        path.write_text("{}")
        path.chmod(0o600)
    with closing(sqlite3.connect(source / HISTORY)) as db:
        db.executescript(
            "CREATE TABLE meta(generation TEXT); INSERT INTO meta VALUES('a');"
            "CREATE TABLE rolls(seq INTEGER PRIMARY KEY,rid TEXT UNIQUE,payload TEXT);"
        )
        db.executemany(
            "INSERT INTO rolls(rid,payload) VALUES(?,?)",
            [
                (
                    str(i),
                    json.dumps(
                        dict(
                            roundId=str(i),
                            groups=[],
                            total=i,
                            configSnapshot={},
                        )
                    ),
                )
                for i in range(100)
            ],
        )
        db.commit()
    (source / HISTORY).chmod(0o600)
    expected = copy_checked(source, folder / "backup")
    partial = folder / "partial"
    partial.mkdir(mode=0o700)
    try:
        copy_checked(source, partial)
    except FileExistsError:
        pass
    else:
        raise RuntimeError("overwrote partial backup")
    restored = copy_checked(folder / "backup", folder / "restored")
    require(restored == expected == inspect(source))
    return expected


def stopped() -> None:
    """Require an uninstalled, quiescent retained root for a real copy."""
    for path in (
        "/kvmcomm/apps/dice-go",
        "/etc/dice-go",
        "/run/dice-go",
        "/etc/dice-go-deployment.json",
        "/etc/dice-go-deployment.pyz",
        "/run/dice-go-info",
    ):
        require(not os.path.lexists(path))
    for unit in ("dice-go", "dice-go-info", "dice-go-check", "dice-go-setup"):
        state = subprocess.run(
            ["systemctl", "is-active", unit + ".service"],
            capture_output=True,
            timeout=6,
            text=True,
        )
        require(state.stdout.strip() == "inactive")


def worker(mode: str) -> None:
    """Perform one bounded device operation, returning only summary counts."""
    os.umask(0o077)
    if mode == "rehearse":
        with tempfile.TemporaryDirectory(
            dir="/home", prefix="dice-go-trial-"
        ) as tmp:
            result = rehearsal(Path(tmp))
    else:
        require(mode in ("inspect", "backup", "compare"))
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as lease:
            lease.bind("\0" + APP_ID + ".deployment")
            stopped()
            if mode == "backup":
                result = copy_checked(BASE, BACKUP)
            else:
                result = inspect(BASE)
                if mode == "compare":
                    require(inspect(BACKUP) == result)
            stopped()
    print(
        json.dumps(
            dict(
                mode=mode,
                checked=True,
                records=result["records"],
                files=len(result["files"]),
            )
        )
    )


def main() -> None:
    """Use an authenticated master, never transfer the database or settings."""
    from _tools import ai_dashboard_benchmark

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode", choices=("rehearse", "inspect", "backup", "compare")
    )
    parser.add_argument("--target", required=True)
    parser.add_argument("--socket", type=Path, required=True)
    args = parser.parse_args()
    proc = subprocess.run(
        ai_dashboard_benchmark._ssh(
            args, ["python3", "-I", "-B", "-", args.mode]
        ),
        input=Path(__file__).read_bytes(),
        timeout=120,
        capture_output=True,
    )
    if proc.returncode:
        raise SystemExit("核验失败，保留原目录及未完成副本")
    print(json.dumps(json.loads(proc.stdout)))


if __name__ == "__main__":
    if sys.argv[0] == "-":
        worker(sys.argv[1])
    else:
        main()
