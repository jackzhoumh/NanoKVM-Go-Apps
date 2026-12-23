"""Optional static HTTPS shortcuts in the stock NanoKVM web root."""

from __future__ import annotations

import base64
import hashlib
import os
import stat
from pathlib import Path

from . import cleanup, deployment, home, ownership, relocate, storage


def _pages(port: int) -> dict[str, bytes]:
    # The stock CSP permits external scripts from the same origin only.
    script = f"""'use strict';
if (location.protocol === 'https:') {{
  const target = new URL('/', location.origin);
  target.port = '{port}';
  location.replace(target.href);
}}
"""
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    page = f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="referrer" content="no-referrer">
    <title>打开应用</title>
    <script src="./redirect.js" integrity="sha256-{digest}" defer></script>
  </head>
  <body>
    <p>如未自动跳转，请使用触屏显示的 HTTPS 地址直接访问 {port} 端口。</p>
  </body>
</html>
"""
    return {"redirect.js": script.encode(), "index.html": page.encode()}


class Shortcut:
    """Binds one fixed public directory to the app's private receipt."""

    def __init__(self, layout: home.Layout, port: int | None = None) -> None:
        from . import webport

        slug, default = webport.ROUTES[layout.name]
        self.layout = layout
        self.explicit = port is not None
        self.port = default if port is None else port
        if not webport.valid(self.port):
            raise ValueError("invalid shortcut port")
        self.route = f"/{slug}/"
        self.web = layout.root / "kvmapp/server/web"
        self.folder = self.web / slug
        self.files = {
            self.folder / name: raw for name, raw in _pages(self.port).items()
        }

    def resources(self) -> set[Path]:
        """Returns the only paths the installer may change in the web root."""
        return {self.folder, *self.files}

    def _record(self) -> dict:
        return {
            "directory": str(self.folder),
            "port": self.port,
            "inode": self.folder.lstat().st_ino,
            "files": {
                str(path): ownership.digest(raw)
                for path, raw in self.files.items()
            },
        }

    def _inspect(self, saved, app_id, *, removing=False):
        """Checks the entire directory before allowing even a partial repair."""
        mounts = relocate.mounts()
        for parent in (self.web.parent.parent, self.web.parent, self.web):
            ownership.trusted(parent, directory=True)
            if parent in mounts:
                raise cleanup.Conflict(self.folder)
        if not removing:
            ownership.trusted(self.web / "index.html")
        if saved is not None and (
            not isinstance(saved, dict)
            or saved.get("directory") != str(self.folder)
            or type(saved.get("inode")) is not int
            or not isinstance(saved.get("files"), dict)
            or set(saved["files"]) != set(map(str, self.files))
        ):
            raise cleanup.Conflict(self.folder)
        try:
            info = self.folder.lstat()
        except FileNotFoundError:
            if not removing and not self.web.stat().st_mode & stat.S_IWUSR:
                raise cleanup.Conflict(self.folder)
            return None
        if (
            saved is None
            or info.st_ino != saved.get("inode")
            or info.st_uid != os.geteuid()
            or info.st_mode != (stat.S_IFDIR | 0o755)
            or self.folder in mounts
        ):
            raise cleanup.Conflict(self.folder)
        cleanup.verify_mark(self.folder, app_id, private=False)
        cleanup.check_tree(self.folder, set(self.files))
        present = {}
        for path in self.files:
            if os.path.lexists(path) and path.lstat().st_size > 4096:
                raise cleanup.Conflict(self.folder)
            state = ownership.observe(path, table=mounts)
            if state["kind"] == "absent":
                continue
            digest = saved["files"][str(path)]
            if state != {"kind": "file", "mode": 0o644, "sha256": digest}:
                raise cleanup.Conflict(self.folder)
            present[str(path)] = digest
        return present

    def available(self, receipt: Path, app_id: str) -> bool:
        """Checks registration and both public files from a touch worker."""
        try:
            saved = ownership.record(receipt, app_id).get("webShortcut")
            return (
                saved is not None
                and self._inspect(saved, app_id) == saved["files"]
                and saved == self._record()
            )
        except (OSError, ValueError, KeyError, TypeError):
            return False

    def install(
        self, tx: deployment.Journal, saved: dict | None
    ) -> dict | None:
        """Updates a trusted entry or keeps direct access on a conflict.

        The caller owns the deployment lock and saves the returned registration
        in the same transaction. An unsafe rollback propagates to the caller.
        """
        if not self.explicit and isinstance(saved, dict) and "port" in saved:
            return Shortcut(self.layout, saved["port"]).install(tx, saved)
        checkpoint = len(tx.data["steps"])
        try:
            present = self._inspect(saved, tx.app_id)
            if present is None:
                tx.mkdir(self.folder, 0o755)
                cleanup.mark(self.folder, tx.app_id, private=False)
            tx.pin_directory(self.folder)
            tx.install_files(
                {p: (raw, 0o644) for p, raw in self.files.items()},
                present or {},
                storage.write,
            )
            updated = self._record()
            if self._inspect(updated, tx.app_id) != updated["files"]:
                raise cleanup.Conflict(self.folder)
            return updated
        except (OSError, ValueError):
            tx.rollback_to(checkpoint)
            return saved

    def refresh(
        self,
        tx: deployment.Journal,
        receipt: Path,
        record: dict,
        *,
        boot: bool = False,
    ) -> None:
        """Repairs registered files at boot and retries a skipped install.

        Refuses to start over an existing transaction. A failed rollback
        leaves the durable intent for the normal recovery path.
        """
        saved = record.get("webShortcut")
        if not self.explicit and isinstance(saved, dict) and "port" in saved:
            return Shortcut(self.layout, saved["port"]).refresh(
                tx, receipt, record, boot=boot
            )
        if (boot and saved is None) or self.available(receipt, tx.app_id):
            return
        tx.begin("shortcut")
        try:
            updated = self.install(tx, saved)
            if saved != updated:
                tx.file(
                    receipt,
                    storage.encode(record | {"webShortcut": updated}),
                    replace=True,
                )
        except Exception:
            tx.recover()
            raise
        tx.commit()

    def retire(self, tx: deployment.Journal, record: dict) -> None:
        """Queues verified files before their empty directory, or raises."""
        saved = record.get("webShortcut")
        if saved is None:
            return
        present = self._inspect(saved, tx.app_id, removing=True)
        if present is not None:
            paths = [p for p in reversed(self.files) if str(p) in present]
            tx.defer([*paths, self.folder], marked=True)
            if self._inspect(saved, tx.app_id, removing=True) != present:
                raise cleanup.Conflict(self.folder)
