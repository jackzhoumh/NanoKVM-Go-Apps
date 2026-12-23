"""Physical-panel dependency workflow and isolated systemd job."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from shared import setup as common

from . import firmware, install, packages

ACTIONS = ("review", "refresh", "wheels", "apply", "recheck", "cancel")


def launch(action: str, approval: str) -> None:
    """Starts an approved, bounded operation independently of the panel."""
    common.launch(
        install.SETUP, Path("/") / install.REMOVE, ACTIONS, action, approval
    )


def _report() -> dict:
    result = firmware.dispatch(firmware.PANEL, {"op": "recheck"}, timeout=55)
    if not isinstance(result.get("setup"), dict):
        raise packages.Blocked("unavailable")
    return result["setup"]


class Job(common.Receipt):
    """Applies recorder-specific verification and wheel policies."""

    def __init__(self, deployment: install.Deployment):
        self.deployment = deployment
        super().__init__(
            deployment.root / install.JOURNAL,
            install.PACKAGE,
            ACTIONS,
            _report,
            packages.refresh,
        )

    def _prepare(self, action: str) -> str:
        self.deployment.verify()
        self.deployment.clear_cache()
        return action

    def _finish(self, snap: dict, final: bool) -> bool:
        if final or not snap["problem"]:
            self._save("waiting" if snap["problem"] else "ready")
            return True
        if snap["problem"] != "missing":
            raise packages.Blocked("broken")
        return False

    def _resolve(self, snap: dict, wheels: bool) -> dict:
        if not wheels:
            return packages.apt_plan(snap)
        with self.deployment.staging() as folder:
            return packages.wheels(snap, folder)

    def _install(self, snap: dict, source: str, digest: str) -> None:
        self.deployment.verify()
        if source == "apt":
            packages.install_apt(snap, digest)
        elif source == "pip":
            with self.deployment.staging() as folder:
                packages.wheels(snap, folder, digest)
        else:
            raise packages.Blocked("unknown")


def panel_state(snapshot: dict, command: dict) -> dict:
    """Combines local-only setup progress with the dynamic user's probe."""
    try:
        if os.geteuid() != 0:
            raise packages.Blocked("unavailable")
        current = common.read(Path("/") / install.JOURNAL, install.PACKAGE)
        stage = current.get("stage", "waiting")
        if command.get("op") == "setup":
            firmware.dispatch(firmware.PANEL, {"op": "launchingJob"})
            try:
                launch(command["action"], command.get("approval", "-"))
            except (OSError, packages.Blocked, subprocess.SubprocessError):
                firmware.dispatch(firmware.PANEL, {"op": "launchFailed"})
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
