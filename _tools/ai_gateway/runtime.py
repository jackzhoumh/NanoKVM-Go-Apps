"""Runs original gateway processes inside the network-free lab only."""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import secrets
import socket
import stat
import subprocess
import time
import uuid
from pathlib import Path

ROOT = Path("/job")
CLOCK = time.monotonic
HOST = socket.inet_ntoa(bytes((127, 0, 0, 1)))
AUTH = "Authorization"
PROVIDERS = {
    "chat": "openai-compatibility",
    "responses": "codex",
    "messages": "claude",
    "gemini": "gemini",
    "xai": "xai",
}
ACCOUNTS = tuple(range(8))
TICKS = os.sysconf("SC_CLK_TCK")
DOMAINS = (
    "api.openai.com",
    "api.anthropic.com",
    "generativelanguage.googleapis.com",
    "api.x.ai",
)


def address(index: int) -> str:
    """Returns a dedicated loopback address inside the private namespace."""
    return socket.inet_ntoa(bytes((127, 0, 0, 2 + index)))


def provider_index(target: str) -> int:
    """Maps the two OpenAI endpoints to the same account pair."""
    return max(0, list(PROVIDERS).index(target) - 1)


def account(target: str, replica: int = 0) -> int:
    """Returns a synthetic account index."""
    return 2 * provider_index(target) + replica


def prefix(target: str, replica: int) -> str:
    """Selects one specific protocol and one specific identity."""
    return f"route{list(PROVIDERS).index(target)}r{replica}"


def alias(target: str, replica: int = 0) -> str:
    """Returns the only externally requested model identifier."""
    return prefix(target, replica) + "/bench-" + target


def source_port(target: str) -> int:
    """Returns a different loopback port for each fake upstream contract."""
    return 18410 + list(PROVIDERS).index(target)


def check_isolation() -> None:
    """Rejects unsafe defaults, even if launched without the host driver."""
    entries = Path("/proc/self/mountinfo").read_text().splitlines()
    private = [s for s in entries if s.split()[4] == str(ROOT)]
    if (
        not os.getuid()
        or set(socket.if_nameindex()) != {(1, "lo")}
        or len(Path("/proc/net/route").read_text().splitlines()) != 1
        or len(private) != 1
        or " - tmpfs " not in private[0]
        or ROOT.stat().st_uid != os.getuid()
        or stat.S_IMODE(ROOT.stat().st_mode) != 0o700
        or not os.statvfs("/").f_flag & os.ST_RDONLY
        or Path("/var/run/docker.sock").exists()
    ):
        raise RuntimeError("unsafe isolation")
    check_process(os.getpid())


def check_process(pid: int) -> None:
    """Checks identity, capabilities and privilege escalation restrictions."""
    raw = Path(f"/proc/{pid}/status").read_text().splitlines()
    fields = dict(s.split(":", 1) for s in raw if ":" in s)
    if (
        int(fields["CapEff"], 16)
        or int(fields["CapBnd"], 16)
        or int(fields["NoNewPrivs"]) != 1
        or set(map(int, fields["Uid"].split())) != {os.getuid()}
    ):
        raise RuntimeError("unsafe worker privileges")


def key() -> str:
    """Generates unique short-lived credentials inside the isolated worker."""
    return secrets.token_hex(24)


def configuration(
    port: int, home: Path, slots: set[int], client: str, keys: list[str]
) -> dict:
    """Builds the public v8 configuration for a fixed set of accounts."""
    groups = {}
    for dst, family in PROVIDERS.items():
        for replica in range(2):
            slot = account(dst, replica)
            if slot not in slots:
                continue
            base = f"https://{HOST}:{source_port(dst)}"
            if (ROOT / "ca.crt").exists():
                base = "https://" + DOMAINS[provider_index(dst)]
            if dst in {"chat", "responses", "xai"}:
                base += "/v1"
            name = prefix(dst, replica)
            row = {
                "name": name,
                "prefix": name,
                "base-url": base,
                "request-retry": 0,
                "disable-cooling": False,
                "keys": [{"api-key": keys[slot]}],
                "models": [{"name": "bench-" + dst}],
            }
            groups.setdefault(family, []).append(row)
    return {
        "config-version": 8,
        "server": {
            "host": HOST,
            "port": port,
            "server-id": str(uuid.uuid4()),
            "commercial-mode": True,
            "kv-store": {"disabled": True},
            "discovery": {"enabled": False},
            "max-request-body-bytes": 262144,
        },
        "management": {
            "allow-remote": False,
            "disable-control-panel": True,
            "disable-auto-update-panel": True,
        },
        "access": {"api-keys": [client]},
        "oauth": {"auth-dir": str(home / "auth")},
        "routing": {
            "force-model-prefix": True,
            "session-affinity": False,
            "strategy": "fill-first",
            "retry": {
                "request-retry": 0,
                "max-retry-credentials": 1,
                "max-retry-interval": 0,
            },
            "cooldown": {"save-cooldown-status": False},
        },
        "requests": {"streaming": {"bootstrap-retries": 0}},
        "plugins": {"enabled": False},
        "upstream": {
            "codex": {"disable-codex-cloaking": True},
            "claude": {
                "disable-claude-cloak-mode": True,
                "server-side-fallback": False,
            },
        },
        "observability": {
            "logs": {"logging-to-file": False, "request-log": False},
            "usage": {"usage-statistics-enabled": False},
            "pprof": {"enable": False},
        },
        "api-keys": groups,
    }


def read_status(port: int, route: str, auth: str = "") -> tuple[int, bytes]:
    """Issues a local control request without retaining headers."""
    conn = http.client.HTTPConnection(HOST, port, timeout=2)
    try:
        headers = {AUTH: "Bearer " + auth} if auth else {}
        conn.request("GET", route, headers=headers)
        reply = conn.getresponse()
        return reply.status, reply.read(512 * 1024)
    finally:
        conn.close()


def usage(pids: list[int]) -> list[int]:
    """Samples aggregate RSS, PSS, CPU ticks and private writable file bytes."""
    rss = pss = ticks = 0
    for pid in pids:
        proc = Path(f"/proc/{pid}")
        fields = (proc / "stat").read_text().rsplit(")", 1)[1].split()
        ticks += int(fields[11]) + int(fields[12])
        for line in (proc / "smaps_rollup").read_text().splitlines():
            if line.startswith("Rss:"):
                rss += int(line.split()[1])
            elif line.startswith("Pss:"):
                pss += int(line.split()[1])
    used = sum(p.stat().st_blocks * 512 for p in ROOT.rglob("*"))
    return [round(CLOCK() * 1000), ticks, rss, pss, used]


class StartupError(RuntimeError):
    """The executable exited before an authorized catalog was available."""


class Fleet:
    """Owns one multi-account gateway or eight isolated gateway processes."""

    def __init__(self, arch, mode, trace=False, disable_image_tool=False):
        self.multi = mode == "pool"
        self.arch = arch
        self.slots = [ACCOUNTS] if self.multi else [(i,) for i in ACCOUNTS]
        self.keys = [key() for _ in ACCOUNTS]
        self.clients = [key() for _ in self.slots]
        self.folders = [ROOT / f"g{i}" for i in range(len(self.slots))]
        self.children = []
        self.baseline = {}
        self.previous = []
        self.flags = set()
        self.trace = trace
        self.disable_image_tool = disable_image_tool
        self.approved_pair = None
        self.offline = set()

    def target(self, slot: int) -> tuple[int, str]:
        """Returns only the loopback port and internal client proof."""
        index = 0 if self.multi else slot
        return 18361 + index, self.clients[index]

    def write_config(self, i: int) -> None:
        """Writes the only permitted plaintext file using a private rename."""
        folder = self.folders[i]
        path = folder / "config.yaml"
        staging = folder / "staged"
        active = set(self.slots[i]) - self.offline
        doc = configuration(
            18361 + i, folder, active, self.clients[i], self.keys
        )
        if self.disable_image_tool:
            doc["multimedia"] = {"disable-image-generation": True}
        if self.approved_pair:
            for priority, (dst, rep) in zip((20, 10), self.approved_pair):
                for row in doc["api-keys"].get(PROVIDERS[dst], []):
                    if row["name"] == prefix(dst, rep):
                        row.update(prefix="granted", priority=priority)
                        row["models"][0]["alias"] = "chosen"
        staging.write_text(json.dumps(doc))
        staging.replace(path)
        self.baseline[path] = hashlib.sha256(path.read_bytes()).digest()

    def start(self) -> float:
        """Starts the fleet and waits for every authorized catalog."""
        start = CLOCK()
        for i, folder in enumerate(self.folders):
            folder.mkdir(exist_ok=True)
            (folder / "auth").mkdir(exist_ok=True)
            self.write_config(i)
            command = ["/gateway", "-config", "config.yaml", "-local-model"]
            if self.arch == "armv7":
                command[:0] = ["/qemu-arm", "-cpu", "cortex-a15"]
            if self.trace:
                command[:0] = [
                    "/usr/bin/strace",
                    "-D",
                    "-qq",
                    "-f",
                    "-e",
                    "trace=connect",
                    "-o",
                    str(ROOT / f"trace{i}"),
                ]
            env = {
                "HOME": str(folder),
                "TMPDIR": str(folder),
                "GOMAXPROCS": "2",
                "GOMEMLIMIT": "48MiB",
                "SSL_CERT_FILE": str(ROOT / "ca.crt"),
            }
            with (folder / "output").open("wb") as log:
                self.children.append(
                    subprocess.Popen(
                        command,
                        env=env,
                        cwd=folder,
                        stdin=subprocess.DEVNULL,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                    )
                )
        for i, proc in enumerate(self.children):
            while True:
                if proc.poll() is not None or CLOCK() - start > 60:
                    reason = "timeout" if proc.returncode is None else "exit"
                    raw = (self.folders[i] / "output").read_bytes().lower()
                    for tag in (
                        b"address already in use",
                        b"fatal error",
                        b"panic:",
                        b"uncaught target signal",
                    ):
                        if tag in raw:
                            reason = tag.decode()
                            break
                    if b"panic:" in raw:
                        markers = (
                            b"nil pointer",
                            b"runtime error",
                            b"invalid memory",
                            b"out of memory",
                            b"atomic",
                            b"unaligned",
                            b"bounds",
                            b"signal",
                            b"concurrent",
                            b"thread",
                            b"file",
                            b"map",
                            b"unknown",
                            b"channel",
                            b"regexp",
                            b"json",
                            b"dns",
                        )
                        excerpt = raw.split(b"panic:", 1)[1].splitlines()[0]
                        labels = [s.decode() for s in markers if s in excerpt]
                        frames = re.findall(
                            r"/([a-z_0-9]+\.go:\d+)",
                            raw.decode(errors="ignore"),
                        )
                        if b"failed to parse embedded" in raw:
                            labels.append("embedded catalog")
                        reason += " ".join(labels + frames[:6])
                    raise StartupError(
                        f"gateway {i} startup {reason} ({proc.returncode})"
                    )
                try:
                    code, raw = read_status(
                        18361 + i, "/v1/models", self.clients[i]
                    )
                    if code == 200 and json.loads(raw).get("data"):
                        break
                except (OSError, http.client.HTTPException):
                    pass
                time.sleep(0.025)
            check_process(proc.pid)
        self.check_ports()
        return round((CLOCK() - start) * 1000, 3)

    def check_ports(self) -> None:
        """Requires the expected IPv4 loopback listeners only."""
        seen = set()
        for kind in ("tcp", "tcp6", "udp", "udp6"):
            for line in Path("/proc/net", kind).read_text().splitlines()[1:]:
                cells = line.split()
                if kind.startswith("tcp") and cells[3] != "0A":
                    continue
                host, port = cells[1].split(":")
                ip = socket.inet_ntoa(bytes.fromhex(host)[::-1])
                if (
                    self.trace
                    and kind == "udp"
                    and ip == HOST
                    and int(port, 16) == 53
                ):
                    continue
                if (
                    kind == "tcp"
                    and int(port, 16) == 443
                    and ip in {address(i) for i in range(len(DOMAINS))}
                    and (ROOT / "ca.crt").exists()
                ):
                    continue
                if kind != "tcp" or ip != HOST:
                    raise RuntimeError("unexpected listener")
                seen.add(int(port, 16))
        expected = {18361 + i for i in range(len(self.slots))}
        if seen != expected:
            raise RuntimeError("listener mismatch")

    def sample(self) -> list[int]:
        """Fails if any original process has exited."""
        if any(p.poll() is not None for p in self.children):
            raise RuntimeError("gateway exited")
        return usage([p.pid for p in self.children])

    def audit(self) -> None:
        """Scans the private tree in memory, emitting only risk categories."""
        needles = [k.encode() for k in self.keys + self.clients + self.previous]
        for folder in self.folders:
            for item in folder.rglob("*"):
                if item.is_symlink():
                    self.flags.add("link")
                    continue
                if item.is_dir():
                    continue
                if not item.is_file() or item.stat().st_size > 4 << 20:
                    self.flags.add("unexpectedFile")
                    continue
                data = item.read_bytes()
                if item in self.baseline:
                    if (
                        self.baseline[item] != hashlib.sha256(data).digest()
                        or stat.S_IMODE(item.stat().st_mode) != 0o600
                    ):
                        self.flags.add("configChanged")
                    continue
                if any(token in data for token in needles):
                    self.flags.add("credentialCopy")
                if b"probe-text-" in data or b"segment-" in data:
                    self.flags.add("bodyCopy")
                if item.name != "output":
                    self.flags.add("extraFile")

    def stop(self) -> dict:
        """Terminates only owned processes and checks all private artifacts."""
        start = CLOCK()
        for proc in self.children:
            if proc.poll() is None:
                proc.terminate()
        exits = []
        for proc in self.children:
            try:
                exits.append(proc.wait(10))
            except subprocess.TimeoutExpired:
                proc.kill()
                exits.append(proc.wait())
        self.children.clear()
        elapsed = round((CLOCK() - start) * 1000, 3)
        self.audit()
        for folder in self.folders:
            for name in ("output", "config.yaml"):
                (folder / name).unlink(missing_ok=True)
        return {"ms": elapsed, "exits": exits, "flags": sorted(self.flags)}
