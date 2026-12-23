"""Private service-side HTTPS selection, frozen for one service lifetime."""

from __future__ import annotations

import asyncio
import errno
import socket
from collections.abc import Callable

from . import startup, webport


class Access:
    """Separates the saved preference, this launch's choice and live sockets."""

    def __init__(self, name: str, rpc: Callable | None = None):
        self.name = name
        self.default = webport.DEFAULTS[name]
        self.rpc = rpc or (lambda msg: webport.call(name, msg))
        self.prefs = {"preferredPort": self.default, "revision": 0}
        self.startup = self.default
        self.selected = None
        self.active = None
        self.shortcut = False
        self.ready = False
        self.reserved = {}
        self.lease = None
        self.lock = asyncio.Lock()
        self.launch = None

    async def _prepare(self, fn, *args):
        """Keep the first bind on the same budget as the initial self tests."""
        if self.launch is not None and "web" not in self.launch.marks:
            return await startup.paced(self.launch, fn, *args)
        return await asyncio.to_thread(fn, *args)

    @property
    def protected(self) -> set[int]:
        """Returns ports unavailable to this application's other listeners."""
        return {self.prefs["preferredPort"], self.selected or self.startup}

    def state(self) -> dict:
        """Returns a public snapshot without other applications' settings."""
        return {
            **self.prefs,
            "defaultPort": self.default,
            "activePort": self.active,
            "pending": self.prefs["preferredPort"] != self.startup,
            "shifted": bool(self.active and self.active != self.startup),
            "shortcut": self.shortcut and bool(self.active),
            "ready": self.ready,
        }

    async def load(self) -> None:
        """Snapshots the startup preference once, including across rechecks."""
        if self.ready:
            return
        result = await self._prepare(self.rpc, {"op": "load"})
        if not webport.valid(result.get("preferredPort")):
            raise ValueError("port preference unavailable")
        self.startup = result["preferredPort"]
        self.reserved = dict.fromkeys(result["reserved"], "")
        self.prefs = {k: v for k, v in result.items() if k != "reserved"}
        self.ready = True

    def save(self, cmd: dict, blocked: set[int] | None = None) -> dict:
        """Commits one edit from a serialized worker without moving sockets."""
        port = cmd.get("port")
        revision = cmd.get("portRevision")
        if (
            type(port) is not int
            or not 1 <= port <= 65535
            or type(revision) is not int
        ):
            return {"portProblem": "invalid"}
        if not self.ready:
            return {"portProblem": "unavailable"}
        result = self.rpc(
            {
                "op": "save",
                "port": port,
                "revision": revision,
                "activePort": self.active,
                "business": sorted(blocked or ()),
            }
        )
        if result.get("problem"):
            if result["problem"] == "stale":
                self.prefs = {k: v for k, v in result.items() if k != "problem"}
            return {
                "portProblem": result["problem"],
                "portOwner": result.get("owner"),
                "suggestedPort": result.get("suggestedPort"),
            }
        self.prefs = result
        return {"webAccess": self.state()}

    async def edit(self, cmd: dict, notify: Callable) -> dict:
        """Notifies clients after serialized preference changes."""
        async with self.lock:
            previous = self.prefs
            result = await asyncio.to_thread(self.save, cmd)
            if previous != self.prefs:
                notify()
            return result

    def close(self) -> None:
        """Releases the per-port lease at service exit."""
        if self.lease:
            self.lease.close()
        self.lease = self.active = None

    async def listen(
        self,
        hosts: list[str],
        factory: Callable,
        blocked: set[int] | None = None,
    ) -> dict:
        """Binds all interfaces together. Advances only on a port collision."""
        self.active = None
        if not hosts:
            return {}
        await self.load()
        # Recheck the local namespace on each bind, including network changes.
        # The root helper repeats the check under the shared lock on publish.
        selection = await self._prepare(
            webport.Selection, self.reserved, blocked or set()
        )
        first = self.selected or self.startup
        limit = first + 1 if self.selected else 65536
        for port in range(first, limit):
            if port % 64 == 0:
                await asyncio.sleep(0)
            if selection.reason(port):
                continue
            opened = {}
            lease = None
            accepted = False
            binding = True
            try:
                if self.lease is None:
                    lease = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
                    lease.bind(f"\0nanokvm.https.{port}")
                for host in hosts:
                    server = factory()
                    opened[host] = server
                    server.listen(port, address=host)
                binding = False
                result = await self._prepare(
                    self.rpc, {"op": "publish", "port": port}
                )
                if result.get("problem"):
                    if result["problem"] not in {
                        "reserved",
                        "system",
                        "common",
                        "registered",
                        "inUse",
                    }:
                        raise ValueError("port check failed")
                    continue
                self.shortcut = result.get("shortcut") is True
                self.selected = self.active = port
                self.lease = self.lease or lease
                accepted = True
                return opened
            except OSError as error:
                if not binding or error.errno != errno.EADDRINUSE:
                    raise
            finally:
                if not accepted:
                    for server in opened.values():
                        server.stop()
                    if lease:
                        lease.close()
        return {}


async def bind(
    ctx, hosts: list[str], factory: Callable, trailing: str = "/"
) -> dict:
    """Publishes only successfully bound origins to Tornado and the panel."""
    control = ctx.control
    listeners = await control.access.listen(hosts, factory)
    if listeners and hasattr(control, "startup"):
        control.startup.mark("web")
    for host in listeners:
        authority = f"{host}:{control.access.active}"
        ctx.hosts.add(authority)
        control.urls.append(f"https://{authority}{trailing}")
    return listeners
