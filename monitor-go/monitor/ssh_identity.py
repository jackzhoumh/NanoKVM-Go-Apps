"""Prepare a private passwd entry on firmware without dynamic NSS support."""

import os
import pwd
import stat
import sys


def prepare(directory: str) -> bool:
    """Create the optional service-only mapping before the main exec.

    systemd gives the pre-start child the same dynamic UID and a fresh runtime
    directory. The next exec gets a new mount namespace. No process writes to
    the host's user database. Failures leave the ordinary SSH probe in charge.
    """
    uid, gid = os.getuid(), os.getgid()
    if not uid or not gid or uid != os.geteuid() or gid != os.getegid():
        return False
    try:
        pwd.getpwuid(uid)
        return False
    except KeyError:
        pass
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(directory, flags)
    try:
        info = os.fstat(parent)
        if (
            info.st_uid != uid
            or info.st_gid != gid
            or stat.S_IMODE(info.st_mode) != 0o700
        ):
            return False
        entry = f"monitor-go:!:{uid}:{gid}::/nonexistent:/usr/sbin/nologin\n"
        fd = os.open(
            "ssh-identity.tmp",
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=parent,
        )
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(entry.encode("ascii"))
            os.link(
                "ssh-identity.tmp", "ssh-identity",
                src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False,
            )
        finally:
            os.unlink("ssh-identity.tmp", dir_fd=parent)
    finally:
        os.close(parent)
    return True


if __name__ == "__main__":
    directory = "/run/monitor-go"
    if os.getenv("RUNTIME_DIRECTORY") != directory:
        sys.exit(1)
    try:
        prepare(directory)
    except OSError:
        # Optional capability. The probe distinguishes missing and unusable.
        pass
