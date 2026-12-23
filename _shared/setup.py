"""Private transient tasks and one-use approval receipts."""

import os
import secrets
import subprocess
from collections.abc import Callable
from pathlib import Path

from . import apt, ownership, storage

WORKING = ("resolving", "refreshing", "fetching", "installing", "testing")
ERRORS = {
    "command",
    "changed",
    "changes",
    "broken",
    "noCandidate",
    "incompatible",
    "shadow",
    "unknown",
    "audit",
    "wheel",
    "protected",
    "index",
    "aptAvailable",
    "pipUnavailable",
    "space",
    "interrupted",
    "unavailable",
    "busy",
}


def read(path: Path, app_id: str) -> dict:
    """Reads only an owned regular job receipt, returning empty if absent."""
    if not os.path.lexists(path):
        return {}
    try:
        return ownership.record(path, app_id)
    except (OSError, ValueError):
        raise apt.Blocked("unavailable") from None


def migrated(path: Path, app_id: str) -> bytes:
    """Preserves prior evidence but never transfers an approval on upgrade."""
    previous = ownership.record(path, app_id)
    previous.pop("approval", None)
    previous.update(stage="waiting", snapshot="")
    return storage.encode(previous)


def launch(
    task: str, entry: Path, actions: tuple, action: str, approval: str
) -> None:
    """Delegates a fixed job. No packages, paths or shell text come from UI."""
    if (
        os.geteuid()
        or action not in actions
        or not isinstance(approval, str)
        or (approval != "-" and not apt.SHA.fullmatch(approval))
    ):
        raise apt.Blocked("unavailable")
    try:
        subprocess.run(
            [
                "/usr/bin/systemd-run",
                "--unit=" + task,
                "--collect",
                "--quiet",
                "--no-block",
                "--property=Type=exec",
                "--property=UMask=0077",
                "--property=StandardOutput=null",
                "--property=StandardError=null",
                "--property=LimitCORE=0",
                "--",
                "/usr/bin/python3",
                "-I",
                "-B",
                str(entry),
                "setup",
                action,
                approval,
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=True,
            timeout=8,
        )
    except (OSError, subprocess.SubprocessError):
        raise apt.Blocked("busy") from None


def active(task: str) -> bool:
    """Detects missing transient tasks after a reboot or failed launch."""
    state = subprocess.run(
        ["/usr/bin/systemctl", "is-active", task],
        capture_output=True,
        text=True,
        check=False,
        timeout=3,
    )
    return state.stdout.strip() in ("active", "activating", "deactivating")


class Receipt:
    """Runs one mutually exclusive task with a durable, one-use approval."""

    def __init__(
        self,
        path: Path,
        app_id: str,
        actions: tuple[str, ...],
        inspect: Callable[[], dict],
        refresh: Callable[[], None],
    ) -> None:
        self.actions = actions
        self.inspect = inspect
        self.refresh = refresh
        self.review_fields = {}
        self.blocked_fields = {}
        self.app_id = app_id
        self.path = path
        self.old = read(path, app_id)
        self.history = self.old.get("lastInstall")
        self.attempt = self.old.get("lastAttempt")
        self.snapshot = ""

    def _save(self, stage: str, **fields) -> None:
        data = {
            "appId": self.app_id,
            "stage": stage,
            "snapshot": self.snapshot,
            "lastInstall": self.history,
            "lastAttempt": self.attempt,
            **fields,
        }
        if stage in ("review", "blocked"):
            data["approval"] = secrets.token_hex(32)
        storage.write(self.path, data)

    def _allowed(self, op: str, approval: str) -> None:
        if op in ("review", "recheck"):
            return
        if (
            not isinstance(approval, str)
            or not apt.SHA.fullmatch(approval)
            or approval != self.old.pop("approval", None)
        ):
            raise apt.Blocked("changed")
        stage = self.old["stage"]
        if op in ("apply", "cancel") and stage == "review":
            return
        if op == "refresh" and stage in ("blocked", "review"):
            return
        if (
            op == "wheels"
            and stage == "blocked"
            and self.old.get("reason")
            in (
                "incompatible",
                "noCandidate",
            )
        ):
            return
        raise apt.Blocked("changed")

    def _prepare(self, action: str) -> str:
        """Checks application state and normalizes a registered action."""
        return action

    def _finish(self, snap: dict, final: bool) -> bool:
        """Persists a terminal probe result or allows planning to continue."""
        raise NotImplementedError

    def _resolve(self, snap: dict, wheels: bool) -> dict:
        raise NotImplementedError

    def _install(self, snap: dict, source: str, digest: str) -> None:
        raise NotImplementedError

    def _probe(self) -> dict:
        self._save("testing")
        snap = self.inspect()
        self.snapshot = apt.fingerprint(snap)
        return snap

    def _apply(self, snap: dict) -> None:
        plan = self.old.get("plan")
        if (
            not isinstance(plan, dict)
            or plan.get("appId") != self.app_id
            or plan.get("snapshot") != self.snapshot
            or apt.fingerprint(plan) != self.old.get("digest")
        ):
            raise apt.Blocked("changed")
        digest = self.old["digest"]
        self.attempt = {"digest": digest, "plan": plan}
        self._save("installing")
        self._install(snap, plan["source"], digest)
        self.history, self.attempt = self.attempt, None
        self._finish(self._probe(), True)

    def _run(self, action: str, approval: str) -> None:
        if action not in self.actions:
            raise apt.Blocked("unknown")
        op = self._prepare(action)
        self._allowed(op, approval)
        if op == "cancel":
            self._save("cancelled")
            return
        snap = self._probe()
        if self._finish(snap, op == "recheck"):
            return
        if op != "review" and self.old.get("snapshot") != self.snapshot:
            raise apt.Blocked("changed")
        if op == "apply":
            self._apply(snap)
            return
        if op == "refresh":
            self._save("refreshing")
            self.refresh()
        self._save("fetching" if op == "wheels" else "resolving")
        plan = self._resolve(snap, op == "wheels")
        if not plan:
            self._finish(snap, True)
            return
        self._save(
            "review",
            plan=plan,
            digest=apt.fingerprint(plan),
            **self.review_fields,
        )

    def run(self, action: str, approval: str) -> None:
        """Runs under the app lease, recording only sanitized failures."""
        try:
            self._run(action, approval)
        except apt.Blocked as exc:
            reason = str(exc)
            self._save(
                "blocked",
                reason=reason if reason in ERRORS else "unknown",
                **self.blocked_fields,
            )
        except Exception:  # noqa: BLE001 - never expose package or probe output
            self._save("blocked", reason="unavailable")
