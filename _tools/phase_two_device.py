"""Read-only video checks and measurements for one verified device session."""

import hashlib
import http.client
import http.server
import json
import os
import secrets
import socket
import stat
import statistics
import sys
import threading
import time
from pathlib import Path

MIXED_PORT = 17981


def core_mount_mib(expanded: int, maximum: int) -> int:
    """Size the temporary core mount with the installer's 8 MiB reserve."""
    if type(expanded) is not int or not 64 <= expanded <= maximum:
        raise ValueError("invalid core size")
    return ((expanded + (1 << 20) - 1) >> 20) + 8


def _owns_listener(checks, address):
    unit = "clash-go-core@" + "port.service"
    identity = checks._process(unit)
    if not identity:
        return False
    files = Path("/proc") / str(identity[0]) / "fd"
    sockets = {os.readlink(entry) for entry in files.iterdir()}
    host = socket.inet_aton(address)[::-1].hex().upper()
    endpoint = f"{host}:{MIXED_PORT:04X}"
    rows = Path("/proc/net/tcp").read_text().splitlines()[1:]
    return (
        any(
            row[1] == endpoint
            and row[3] == "0A"
            and f"socket:[{row[9]}]" in sockets
            for row in map(str.split, rows)
        )
        and checks._process(unit)[:2] == identity[:2]
    )


def mixed(checks) -> dict:
    """Check an already enabled loopback listener, without changing any policy."""
    host = socket.inet_ntoa(bytes((127, 0, 0, 1)))
    if not _owns_listener(checks, host):
        raise RuntimeError("listener owner")
    challenge = secrets.token_hex(20)
    reply = secrets.token_bytes(32)

    class Origin(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path != "/" + challenge:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)

    with http.server.ThreadingHTTPServer((host, 0), Origin) as peer:
        thread = threading.Thread(
            target=peer.serve_forever, args=(0.05,), daemon=True
        )
        thread.start()
        try:
            for _ in range(3):
                client = http.client.HTTPConnection(host, MIXED_PORT, timeout=5)
                try:
                    dest = f"http://{host}:{peer.server_port}/{challenge}"
                    client.request("GET", dest)
                    response = client.getresponse()
                    if response.status != 200 or response.read(33) != reply:
                        raise RuntimeError("loopback response")
                finally:
                    client.close()
        finally:
            peer.shutdown()
            thread.join()
    return {"complete": _owns_listener(checks, host), "mixedResponses": 3}


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("duplicate field")
    return data


def installed(
    rows: list,
    expected_sdk: str,
    base=Path("/"),
    *,
    manifests=None,
    applications=(("clash-go", "install.json"), ("monitor-go", "owner.json")),
) -> dict:
    """Verify files from each ZIP without reading any user-generated content."""
    result = {}
    root = base / "kvmcomm/apps"
    sdk = root / "appbase.py"
    result["sdkMatch"] = (
        sdk.resolve() == sdk
        and sdk.is_file()
        and hashlib.sha256(sdk.read_bytes()).hexdigest() == expected_sdk
    )
    for name, receipt in applications:
        tree = root / name
        entry = base / "home" / name / "admin" / receipt
        item = {
            "present": os.path.lexists(tree),
            "receipt": entry.is_file() and entry.resolve() == entry,
            "expected": 0,
            "matched": 0,
            "modeChanges": 0,
            "unsafe": 0,
            "missing": 0,
            "manifestEquivalent": False,
            "reorderedManifest": 0,
        }
        for leaf, mode, size, digest in rows:
            if not leaf.startswith("app/" + name + "/"):
                continue
            item["expected"] += 1
            path = root / leaf[4:]
            if ".." in path.parts or path.resolve() != path:
                item["unsafe"] += 1
                continue
            if not path.exists():
                item["missing"] += 1
                continue
            st = path.lstat()
            if (
                not stat.S_ISREG(st.st_mode)
                or st.st_nlink != 1
                or st.st_uid != os.geteuid()
                or st.st_mode & 0o022
            ):
                item["unsafe"] += 1
                continue
            if stat.S_IMODE(st.st_mode) != mode:
                item["modeChanges"] += 1
            matched = st.st_size == size and (
                hashlib.sha256(path.read_bytes()).hexdigest() == digest
            )
            if matched:
                item["matched"] += 1
            if (
                manifests
                and leaf == f"app/{name}/app.json"
                and st.st_size <= 32768
            ):
                try:
                    parsed = json.loads(
                        path.read_bytes(), object_pairs_hook=_unique
                    )
                    item["manifestEquivalent"] = isinstance(
                        parsed, dict
                    ) and json.dumps(
                        parsed, sort_keys=True, allow_nan=False
                    ) == json.dumps(
                        manifests[name], sort_keys=True, allow_nan=False
                    )
                    item["reorderedManifest"] = int(
                        item["manifestEquivalent"] and not matched
                    )
                except ValueError:
                    pass
        result[name] = item
    return result


def dashboard_readback(rows: list, manifest: dict, base=Path("/")) -> None:
    """Stream verified Dashboard program bytes only, never persistent state."""
    root = base / "kvmcomm/apps/ai-dashboard"
    if root.resolve() != root or not root.is_dir():
        raise ValueError("安装根异常")
    names = {item[0] for item in rows}
    if len(names) != len(rows) or "app.json" not in names:
        raise ValueError("运行清单重复或缺失")
    directories = {
        str(parent) for name in names for parent in Path(name).parents
    }
    for path in root.rglob("*"):
        relative = str(path.relative_to(root))
        if (
            path.is_symlink()
            or path.is_mount()
            or relative not in (directories if path.is_dir() else names)
        ):
            raise ValueError("安装目录含未知对象")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    for leaf, mode, size, digest in rows:
        path = root / leaf
        if (
            Path(leaf).is_absolute()
            or not path.is_relative_to(root)
            or ".." in path.parts
            or path.resolve() != path
            or path.is_mount()
        ):
            raise ValueError("程序路径异常")
        with os.fdopen(os.open(path, flags), "rb") as stream:
            info = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid()
                or info.st_nlink != 1
                or stat.S_IMODE(info.st_mode) != mode
            ):
                raise ValueError("程序归属或权限异常")
            if leaf == "app.json":
                if info.st_size > 32768 or json.loads(
                    stream.read(32769), object_pairs_hook=_unique
                ) != manifest:
                    raise ValueError("原厂清单不等价")
                continue
            raw = stream.read(size + 1)
            if len(raw) != size or hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError("实装内容不匹配")
        sys.stdout.buffer.write(raw)


def readiness(lab, units=None) -> dict:
    """Return only system capabilities and signal information, without frames."""
    if units is None:
        units = lab._units()
    flags = {}
    for name in ("clash-go", "monitor-go"):
        flags[name] = [
            base
            for base in ("/kvmcomm/apps", "/home", "/etc", "/run")
            if os.path.lexists(Path(base) / name)
        ]
    return {
        "originalActive": all(
            row[1] == "active" and row[2] > 1 for row in units.values()
        ),
        "existing": flags,
        "video": lab._video(),
        "codec": lab._codec(),
        "encoderFps": lab._encoder()[2],
        "volumesKiB": lab._disk(),
    }


class Video:
    """Reject missing input, stalled counters and restarted original services."""

    def __init__(self, lab, units=None):
        self.lab = lab
        self.units = lab._units() if units is None else units
        info = readiness(lab, self.units)
        self.source = info["video"]
        self.codec = info["codec"]
        if (
            not info["originalActive"]
            or not all(self.source)
            or not self.codec
            or not info["encoderFps"]
        ):
            raise RuntimeError("video unavailable")
        self.services = {}
        for _, state, pid in self.units.values():
            path = Path("/proc") / str(pid) / "stat"
            ident = self._identity(path)
            if state != "active" or not ident:
                raise RuntimeError("inactive service")
            self.services[path] = ident
        self.last = None
        self.minimum = lab._mem()["MemAvailable"]
        self.check()

    def _identity(self, path):
        parts = self.lab._text(path).rsplit(")", 1)[-1].split()
        if len(parts) > 19 and parts[0] != "Z":
            return parts[19]
        return None

    def check(self) -> tuple:
        """Read counters. Require progress in both capture and encoding."""
        lab = self.lab
        self.minimum = min(self.minimum, lab._mem()["MemAvailable"])
        lab._guard_memory(self.minimum)
        lab._check_source(self.source)
        if self.codec != lab._codec() or any(
            self._identity(p) != v for p, v in self.services.items()
        ):
            raise RuntimeError("original service or encoding changed")
        _, count, fps = lab._encoder()
        total, lost, _, _ = lab._capture()
        now = time.monotonic()
        current = (total, lost, count)
        if count is None or fps is None:
            raise RuntimeError("encoder absent")
        if self.last is not None and any(
            a < b for a, b in zip(current, self.last)
        ):
            raise RuntimeError("video counters reset")
        if self.last is None or (total > self.last[0] and count > self.last[2]):
            self.advanced = now
            self.last = current
        if now - self.advanced > 3:
            raise RuntimeError("video stalled")
        return (*current, fps)

    def wait(self, seconds: float) -> None:
        """Bound the gap between checks during warmup and sampling."""
        end = time.monotonic() + seconds
        while (delay := end - time.monotonic()) > 0:
            time.sleep(min(delay, 1))
            self.check()

    def measure(self, checks, app: str, warm: int, duration: int) -> dict:
        """Observe one uninterrupted window, including KVM and host CPU."""
        self.wait(warm)
        self.minimum = self.lab._mem()["MemAvailable"]
        first = self.check()
        initial = self.lab._absolute()
        fps = []

        def wait_step(delay):
            self.wait(delay)
            fps.append(self.check()[3])

        report = checks.sample(0, duration, app=app, wait=wait_step)
        last = self.check()
        final = self.lab._absolute()
        if self.units != self.lab._units() or final[0] <= initial[0]:
            raise RuntimeError("invalid service or system readings")
        if first[0] >= last[0] or first[2] >= last[2]:
            raise RuntimeError("missing frames")
        return dict(
            report,
            warmSeconds=warm,
            fullDuration=warm >= 120 and duration >= 600,
            minAvailableKiB=self.minimum,
            hostCpuPercent=round(
                100 * (1 - (final[1] - initial[1]) / (final[0] - initial[0])),
                3,
            ),
            video=self.source,
            codec=self.codec,
            vinFrames=last[0] - first[0],
            droppedInputFrames=last[1] - first[1],
            encodedFrames=last[2] - first[2],
            medianEncoderFps=statistics.median(fps),
        )
