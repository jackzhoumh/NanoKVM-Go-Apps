"""Overlap the verified, fixed start request with SDK panel initialization."""

from __future__ import annotations

import os
import stat
import subprocess

_CHILD = None
_APPS = ("dice-go", "pet-go", "monitor-go", "voice-record", "ai-dashboard")


def begin(entry: str, app: str) -> None:
    """Start only the installed generation, never from imports or previews."""
    global _CHILD
    if app not in _APPS or _CHILD is not None or os.geteuid() != 0:
        return
    root = "/kvmcomm/apps/" + app
    if os.path.abspath(entry) != root + "/main.py":
        return
    if os.path.lexists("/run/" + app + "/panel.sock"):
        return
    helper = "/etc/" + app + "/remove.py"
    try:
        # The external helper performs all deployment, unit and digest checks.
        for path in (root, entry, root + "/app.json", helper):
            meta = os.lstat(path)
            valid = stat.S_ISDIR if path == root else stat.S_ISREG
            if (
                not valid(meta.st_mode)
                or meta.st_uid
                or meta.st_mode & 0o022
                or os.path.realpath(path) != path
            ):
                return
        _CHILD = subprocess.Popen(
            ["/usr/bin/python3", "-I", "-B", helper, "start"],
            cwd="/",
            env={"PATH": os.defpath},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        # A concurrent upgrade or a missing helper uses the normal panel path.
        return


def consume() -> bool:
    """Join one launch in the IPC worker, never in the drawing thread."""
    global _CHILD
    proc, _CHILD = _CHILD, None
    if proc is None:
        return False
    if proc.wait(timeout=45):
        raise OSError("verified start rejected")
    return True
