"""Physical-panel dependency workflow and isolated systemd job."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from shared import apt as packages
from shared import setup as common

from . import info, install, probe

ACTIONS = ("review", "refresh", "apply", "recheck", "cancel")


def launch(action: str, approval: str) -> None:
    """Starts an approved, bounded operation independently of the panel."""
    common.launch(
        install.SETUP, Path("/") / install.REMOVE, ACTIONS, action, approval
    )


def _report() -> dict:
    result = info.dispatch(info.PANEL, {"op": "recheck"}, timeout=55)
    if not isinstance(result.get("setup"), dict):
        raise packages.Blocked("unavailable")
    return result["setup"]


class Job(common.Receipt):
    """Applies Monitor dependency verification and APT policies."""

    def __init__(self, deployment: install.Deployment):
        self.deployment = deployment
        super().__init__(
            deployment.root / install.JOURNAL,
            install.PACKAGE,
            ACTIONS,
            _report,
            lambda: packages.refresh(packages.run),
        )

    def _prepare(self, action: str) -> str:
        self.deployment.verify()
        return action

    def _finish(self, snap: dict, final: bool) -> bool:
        if final or not snap["problem"]:
            self._save("waiting" if snap["problem"] else "ready")
            return True
        if snap["problem"] != "missing":
            raise packages.Blocked("broken")
        return False

    def _resolve(self, snap: dict, wheels: bool) -> dict:
        missing = snap["missing"]
        if (
            wheels
            or not missing
            or any(k in snap["installed"] for k in missing)
        ):
            raise packages.Blocked("broken")
        return packages.plan(
            snap,
            missing,
            probe.PROVIDERS,
            ("--no-install-recommends", "--no-remove", "--no-upgrade"),
            packages.run,
            install.PACKAGE,
        )

    def _install(self, snap: dict, source: str, digest: str) -> None:
        def space(plan: dict, path: Path) -> None:
            if shutil.disk_usage(path).free < plan["peakBytes"] + (257 << 20):
                raise packages.Blocked("space")

        self.deployment.verify()
        if source != "apt":
            raise packages.Blocked("unknown")
        packages.apply(self._resolve(snap, False), digest, packages.run, space)


def panel_state(snapshot: dict, command: dict) -> dict:
    """Combines local-only setup progress with the dynamic user's probe."""
    try:
        if os.geteuid() != 0:
            raise packages.Blocked("unavailable")
        current = common.read(Path("/") / install.JOURNAL, install.PACKAGE)
        stage = current.get("stage", "waiting")
        if command.get("op") == "setup":
            accepted = info.dispatch(info.PANEL, {"op": "launchingJob"})
            if not accepted.get("accepted"):
                raise packages.Blocked("unavailable")
            try:
                launch(command["action"], command.get("approval", "-"))
            except (packages.Blocked, OSError, subprocess.SubprocessError):
                info.dispatch(info.PANEL, {"op": "launchFailed"})
                raise
            return {"stage": "testing"}
        if stage in common.WORKING:
            if common.active(install.SETUP):
                return {"stage": stage}
            return {"stage": "blocked", "reason": "interrupted"}
        if current.get("snapshot") != packages.fingerprint(snapshot):
            return {"stage": "waiting"}
        if stage == "review" and current.get("digest") != packages.fingerprint(
            current["plan"]
        ):
            return {"stage": "blocked", "reason": "changed"}
        if stage in ("ready", "cancelled"):
            return {"stage": "waiting"}
        return {
            k: current[k]
            for k in ("stage", "plan", "reason", "approval")
            if k in current
        }
    except (
        ValueError,
        OSError,
        subprocess.SubprocessError,
        packages.Blocked,
        KeyError,
    ):
        return {"stage": "blocked", "reason": "unavailable"}
