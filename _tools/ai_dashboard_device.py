"""Linux worker for the AI Dashboard benchmark, streamed via SSH stdin."""

from __future__ import annotations

import hashlib
import http.client
import http.server
import json
import os
import platform
import re
import select
import socket
import subprocess
import sys
import sysconfig
import threading
import time
from contextlib import contextmanager, suppress
from pathlib import Path

ROOT = Path("/dev/shm")
LOCAL = ROOT / "pids"
JAIL = ROOT / "sandbox"
LOOP = socket.inet_ntoa(bytes([127, 0, 0, 1]))
PORT = 18361
SOURCE = 18362
MIN_FREE = 64 * 1024
CLOCK = time.monotonic
OUTPUT_LOCK = threading.Lock()
PACKAGES = (
    "python3-httpx", "python3-authlib", "python3-oauthlib", "python3-tornado",
    "python3-cryptography", "python3-aiohttp", "python3-pycurl",
    "python3-orjson", "python3-zstandard", "python3-freetype", "python3-openai",
    "haproxy", "python3-anthropic", "python3-google-genai", "python3-xai-sdk",
    "python3-httpx2", "python3-jiter", "python3-pydantic", "python3-grpcio",
    "python3-tiktoken", "libsqlite3-0", "libcurl4t64", "libzstd1",
)
UNITS = ("nanokvm-go.service", "kvmcomm.service")
OEM_TASKS = {"NanoKVM-Server", "kvm_vin", "kvm_ui"}


def _text(path, default=""):
    try:
        return Path(path).read_text().strip()
    except (OSError, UnicodeError):
        return default


def _number(path):
    raw = _text(path)
    if raw.isdigit():
        return int(raw)
    return None


def _emit(**event):
    with OUTPUT_LOCK:
        print(json.dumps(event, separators=(",", ":"), allow_nan=False),
              flush=True)


def _command(*args, timeout=15):
    return subprocess.run(
        args, capture_output=True, text=True, timeout=timeout,
        env={"LANG": "C", "PATH": os.defpath + ":/usr/sbin:/sbin"},
    )


def _mem():
    return {k: int(v.split()[0])
            for k, v in (s.split(":", 1) for s in
                         _text("/proc/meminfo").splitlines())
            if k in ("MemTotal", "MemAvailable", "SwapFree", "SwapTotal")}


def _video():
    return [_number(Path("/proc/lt7911_info") / k)
            for k in ("width", "height", "fps")]


def _encoder():
    lines = _text("/proc/ax_proc/venc").splitlines()
    for i, line in enumerate(lines):
        if line.split()[:2] == ["ID", "ChnStat"]:
            for fields in map(str.split, lines[i + 1:]):
                if not fields or not fields[0].isdigit():
                    break
                if fields[0] == "0":
                    # A stopped channel can retain the last nonzero FPS.
                    # Keep the frame counter for diagnostics and require
                    # actual counter progress during a measurement.
                    state = fields[1]
                    fps = float(fields[11])
                    if state.upper() in ("STOPPED", "RESET"):
                        fps = 0.0
                    return [state, int(fields[4]), fps]
    return [None, None, None]


def startup_counters(active, previous=None):
    """Require an explicit encoder state, stable counters and no loss."""
    state, encoded, _ = _encoder()
    frames, lost, _, jpeg, still_state = _capture(with_jpeg_state=True)
    valid = ("STARTED", "RUNNING") if active else ("STOPPED", "RESET")
    counters = (frames, encoded, lost, jpeg)
    if state not in valid or any(type(v) is not int or v < 0 for v in counters):
        raise RuntimeError("unknown or changed encoder")
    if not active and still_state not in ("STOPPED", "RESET"):
        raise RuntimeError("JPEG stream")
    if previous is not None and (
        any(a < b for a, b in zip(counters, previous))
        or lost != previous[2]
        or not active and encoded != previous[1]
    ):
        raise RuntimeError("video counters changed")
    return counters


def stopped_window():
    """Confirm a live HDMI source without a video stream for five intervals."""
    source = _video()
    if not all(source):
        raise RuntimeError("missing video source")
    first = previous = startup_counters(False)
    for _ in range(5):
        time.sleep(1)
        _guard_memory(_mem()["MemAvailable"])
        _check_source(source)
        current = startup_counters(False, previous)
        if current[0] <= previous[0]:
            raise RuntimeError("input not advancing")
        previous = current
    return dict(vinFrames=current[0] - first[0], encodedFrames=0, active=False,
                jpeg=current[3] - first[3])


def encoding_window():
    """Observe both frame counters over five seconds, without reading media."""
    video = _video()
    codec = _codec()
    if not all(video) or not codec:
        raise RuntimeError("missing video source")
    first = previous = None
    for i in range(6):
        if i:
            time.sleep(1)
        _guard_memory(_mem()["MemAvailable"])
        _check_source(video)
        state, encoded, fps = _encoder()
        captured = _capture()[0]
        current = (captured, encoded)
        if (not fps or state in (None, "STOPPED", "RESET")
                or _codec() != codec or encoded is None
                or previous and any(new <= old for new, old in
                                    zip(current, previous))):
            raise RuntimeError("video not advancing")
        previous = current
        if first is None:
            first = current
    return {"vinFrames": captured - first[0],
            "encodedFrames": encoded - first[1]}


def _codec():
    lines = _text("/proc/ax_proc/venc").splitlines()
    for i, line in enumerate(lines):
        if line.split()[:4] == ["ID", "Type", "wSrc", "hSrc"]:
            channel, codec, width, height = lines[i + 1].split()[:4]
            if channel == "0" and codec in ("h264", "h265", "jpeg", "mjpeg"):
                return [codec, int(width), int(height)]
    return None


def _counter(lines, header, row_id, columns):
    for i, line in enumerate(lines):
        keys = line.split()
        if keys[:len(header)] != header or not set(columns) <= set(keys):
            continue
        for row in lines[i + 1:]:
            parts = row.split()
            if not parts or not parts[0].isdigit():
                break
            if parts[:len(row_id)] == row_id:
                return [parts[keys.index(k)] for k in columns]
    raise RuntimeError("missing video counters")


def _capture(*, with_jpeg_state=False):
    """Read only driver counters. HDMI input and encoded frames differ."""
    video = _text("/proc/ax_proc/vin/statistics").splitlines()
    n, lost, fps = _counter(
        video, ["Pipe", "ChnId", "InFrmCnt"], ["0", "0"],
        ["OutFrmCnt", "OutFrmDrop", "OutFps"])
    jpeg = _text("/proc/ax_proc/jenc").splitlines()
    total, state = _counter(jpeg, ["ID", "State"], ["1"], ["FrmEnc", "State"])
    counters = int(n), int(lost), float(fps), int(total)
    return (*counters, state) if with_jpeg_state else counters


def _units():
    result = {}
    for unit in UNITS:
        out = _command("systemctl", "show", unit, "-p", "ActiveState",
                       "-p", "MainPID", "-p", "LoadState").stdout
        props = dict(row.split("=", 1) for row in out.splitlines()
                     if "=" in row)
        result[unit] = [props.get("LoadState"), props.get("ActiveState"),
                        int(props.get("MainPID", 0))]
    return result


def _disk():
    result = {}
    for name in ["/", "/home", "/kvmcomm", "/dev/shm"]:
        if not Path(name).is_dir():
            continue
        data = os.statvfs(name)
        result[name] = [n * data.f_frsize // 1024
                        for n in (data.f_blocks, data.f_bavail)]
    return result


def _packages():
    opts = ["-o", "Dir::Cache::pkgcache=", "-o", "Dir::Cache::srcpkgcache="]
    result = _command("apt-cache", *opts, "policy", *PACKAGES, timeout=60)
    rows = {name: {} for name in PACKAGES}
    name = None
    for line in result.stdout.splitlines():
        if line and not line[0].isspace():
            name = line.split(":")[0]
        elif name in rows:
            match = re.fullmatch(r"  (Installed|Candidate): (\S+)", line)
            if match and match[2] != "(none)":
                rows[name][match[1].lower()] = match[2]
    missing = [pkg for pkg in PACKAGES[:12] if
               "candidate" in rows[pkg] and "installed" not in rows[pkg]]
    plan = {}
    if missing:
        txn = _command("apt-get", *opts, "-s", "install", *missing, timeout=90)
        plan["exit"] = txn.returncode
        plan["roots"] = missing
        plan["changes"] = re.findall(
            r"^(Inst|Remv) ([\w.+:-]+)(?: \[([^\]]+)\])?(?: \(([^ )]+))?",
            txn.stdout, re.M)
        plan["counts"] = re.findall(
            r"(\d+) upgraded, (\d+) newly installed, (\d+) to remove",
            txn.stdout)
    return dict(policyExit=result.returncode, packages=rows, simulation=plan)


def _probe():
    firmware = Path("/proc/device-tree/model")
    model = firmware.read_bytes().strip(b"\0") if firmware.exists() else b""
    boot = re.search(r"\bmem=(\d+M)\b", _text("/proc/cmdline"))
    units = _units()
    paths = ["/home/ai-dashboard", "/etc/ai-dashboard", "/run/ai-dashboard",
             "/kvmcomm/apps/ai-dashboard"]
    ports = {PORT, SOURCE}
    bound = [int(r.split()[1].rsplit(":", 1)[1], 16)
             for tab in ("tcp", "tcp6")
             for r in _text("/proc/net/" + tab).splitlines()[1:]
             if r.split()[3] == "0A"]
    _emit(system=dict(
        board="NanoKVM-Go" if model == b"NanoKVM-Go" else "other",
        bootMemory=boot[1] if boot else None, memoryKiB=_mem(),
        kernel=platform.release(), machine=platform.machine(),
        cpuCount=os.cpu_count(), bits=64 if sys.maxsize > 2**32 else 32,
        debian=_text("/etc/debian_version"), python=platform.python_version(),
        abi=sysconfig.get_config_var("SOABI"), disksKiB=_disk(),
        architecture=_command("dpkg", "--print-architecture").stdout.strip(),
        zram=Path("/sys/block/zram0").exists(), video=_video(),
        encoder=_encoder(), codec=_codec(),
        services={k: v[:2] for k, v in units.items()},
        appPaths={p: os.path.lexists(p) for p in paths},
        testListeners=len(ports.intersection(bound)),
        testMounts=sum("tmpfs nkg-ai " in s or " nkg-ai " in s
                       for s in _text("/proc/self/mountinfo").splitlines()),
        workers=sum(_text(p) == "gateway"
                    for p in Path("/proc").glob("[0-9]*/comm")),
    ))
    _emit(**_packages())


def _check_isolation(pid, interfaces, mounts, shared):
    if (pid != 1 or interfaces != ["lo"] or shared
            or set(mounts) != {"mnt", "net", "ipc", "pid", "uts"}):
        raise RuntimeError("incomplete isolation")


def _isolate():
    # The original procfs stays visible to the supervisor only. Mount another
    # procfs for the new PID namespace, outside the candidate's chroot.
    host = Path("/proc/1/ns")
    own = Path("/proc/self/ns")
    diff = [n for n in ("mnt", "net", "ipc", "pid", "uts")
            if os.readlink(host / n) != os.readlink(own / n)]
    shared = any(" shared:" in s for s in
                 _text("/proc/self/mountinfo").splitlines())
    # Some kernels create an inactive sit0 tunnel even in an empty netns.
    links = json.loads(_command("ip", "-j", "link", "show").stdout)
    allowed = [r["ifname"] for r in links if r["ifname"] != "sit0"
               or "UP" in r["flags"] or r["operstate"] != "DOWN"]
    _check_isolation(os.getpid(), allowed, diff, shared)
    _command("ip", "link", "set", "lo", "up").check_returncode()
    if _command("ip", "route", "show").stdout.strip():
        raise RuntimeError("unexpected route")
    _command("mount", "-t", "tmpfs", "-o", "size=56m,nosuid,nodev,mode=0755",
             "nkg-ai", str(ROOT)).check_returncode()
    LOCAL.mkdir()
    JAIL.mkdir()
    _command("mount", "-t", "proc", "proc", str(LOCAL)).check_returncode()
    if not (LOCAL / "1").is_dir() or os.readlink(LOCAL / "self") != "1":
        raise RuntimeError("invalid pid namespace")
    _emit(isolation=dict(private=diff, loopback=True, limitMiB=56))


def _receive(length, digest):
    if not length:
        return
    if length > 38_000_000:
        raise ValueError("unexpected size")
    _guard_memory(_mem()["MemAvailable"] - length // 1024)
    signing = hashlib.sha256()
    with (JAIL / "gateway").open("xb") as destination:
        while length:
            part = sys.stdin.buffer.read(min(length, 65536))
            if not part:
                raise EOFError()
            signing.update(part)
            destination.write(part)
            length -= len(part)
            _guard_memory(_mem()["MemAvailable"])
    if signing.hexdigest() != digest:
        raise ValueError("binary digest")
    (JAIL / "gateway").chmod(0o555)
    _emit(binarySha256=digest)


def _guard_memory(available):
    if available < MIN_FREE:
        raise RuntimeError("memory guard")


def _main():
    stage, code, length, digest, number = sys.argv[1:]
    if stage == "probe":
        _probe()
        return
    _guard_memory(_mem()["MemAvailable"])
    _isolate()
    _receive(int(length), digest)
    _measure(stage, code, int(number))
    _emit(completed=True)


def _process(root):
    fields = _text(root / "stat").rsplit(")", 1)[-1].split()
    if not fields or fields[0] == "Z":
        raise RuntimeError("process exited")
    data = _text(root / "smaps_rollup")
    sizes = dict(re.findall(r"^(Pss|Rss):\s+(\d+)", data, re.M))
    check = _text(root / "stat").rsplit(")", 1)[-1].split()
    if len(check) < 20 or fields[19] != check[19]:
        raise RuntimeError("process identity changed")
    return [int(fields[11]) + int(fields[12]),
            int(sizes["Rss"]), int(sizes["Pss"])]


def _sum_group(roots):
    return [sum(group) for group in zip(*map(_process, roots))] or [0, 0, 0]


def _descendants(pid):
    """Walk the private PID namespace, including kernels without children."""
    families = None
    if not (LOCAL / str(pid) / "task" / str(pid) / "children").is_file():
        families = {}
        for entry in LOCAL.glob("[0-9]*/stat"):
            fields = _text(entry).rsplit(")", 1)[-1].split()
            if len(fields) >= 2 and fields[0] != "Z":
                families.setdefault(int(fields[1]), set()).add(
                    int(entry.parent.name)
                )
    todo = {pid}
    seen = set()
    while todo:
        child = todo.pop()
        seen.add(child)
        root = LOCAL / str(child)
        yield root
        if families is not None:
            todo.update(families.get(child, set()) - seen)
            continue
        for children in root.glob("task/*/children"):
            todo.update(set(map(int, _text(children).split())) - seen)


def _absolute():
    line = _text("/proc/stat").partition("\n")[0]
    ticks = [int(v) for v in line.split()[1:9]]
    zram = _text("/sys/block/zram0/stat").split()
    mem = _mem()
    return [sum(ticks), ticks[3] + ticks[4], mem["MemAvailable"],
            mem["SwapFree"], int(zram[2]), int(zram[6])]


def _check_video(expected, actual):
    if expected != actual:
        raise RuntimeError("video signal changed")


def _check_source(video):
    # In the disconnected case the receiver has no valid timing to compare.
    # Watch the presence bit. VENC state and frames are checked independently.
    if video == [0, 0, 0]:
        if _text("/proc/lt7911_info/status") != "disappear":
            raise RuntimeError("HDMI source state changed")
    else:
        _check_video(video, _video())


class _Window:
    """Sample the actual host and keep the client out of gateway totals."""

    def __init__(self, services, proc, encoder, capture):
        self.services = services
        self.proc = proc
        self.first = CLOCK()
        self.temperature = list(Path("/sys/class/thermal").glob(
            "thermal_zone*/temp"))
        self.frequency = Path("/sys/devices/system/cpu/cpu0/cpufreq")
        self.encoder = encoder
        self.capture = capture
        self.last_frame = None
        self.advanced = CLOCK()
        self.processes = None

    def sample(self):
        roots = list(_descendants(self.proc.pid)) if self.proc else []
        if self.processes is not None and self.processes != roots:
            raise RuntimeError("process tree changed")
        self.processes = roots
        state, frames, fps = _encoder()
        if state != self.encoder[0]:
            raise RuntimeError("encoder state changed")
        delta = frames - self.encoder[1] if frames is not None else None
        vin = [None] * 4
        if self.capture:
            n, lost, speed, jpeg = _capture()
            vin = [n - self.capture[0], lost - self.capture[1],
                   speed, jpeg - self.capture[3]]
            progress = (n, frames if self.encoder[2] else None)
            if (self.last_frame is None or
                    (n > self.last_frame[0] and
                     (not self.encoder[2] or frames > self.last_frame[1]))):
                self.advanced = CLOCK()
                self.last_frame = progress
            if CLOCK() - self.advanced > 3 or min(vin) < 0:
                raise RuntimeError("video counters stalled or reset")
        clock = round((CLOCK() - self.first) * 1000)
        disk = os.statvfs(ROOT)
        space = (disk.f_blocks - disk.f_bfree) * disk.f_frsize // 1024
        temps = [n for n in map(_number, self.temperature) if n is not None]
        _emit(sample=[
            clock, *_absolute(), *_sum_group(self.services),
            *_sum_group(roots), *_process(LOCAL / "1"),
            space, _number(self.frequency / "scaling_cur_freq"),
            max(temps, default=None), len(roots), delta, fps, *vin,
        ])
        return clock

    def record(self, seconds, interval, done=None):
        self.first = CLOCK()
        index = 0
        initial = self.sample()
        origin = self.first + initial / 1000
        while True:
            elapsed = CLOCK() - origin
            index = max(index + 1, int(elapsed / interval) + 1)
            due = min(index * interval, seconds)
            time.sleep(max(0, origin + due - CLOCK()))
            stamp = self.sample()
            if stamp - initial >= seconds * 1000 or (done and done.is_set()):
                return


def _watch(services, video, finished, roles=None):
    """PID 1 exiting also terminates every process in its PID namespace."""
    details = {}
    try:
        while not finished.wait(0.2):
            _guard_memory(_mem()["MemAvailable"])
            _check_source(video)
            if select.select([sys.stdin], [], [], 0)[0]:
                raise RuntimeError("control disconnected")
            for root, identity in services.items():
                parts = _text(root / "stat").rsplit(")", 1)[-1].split()
                if len(parts) < 20 or parts[19] != identity or parts[0] == "Z":
                    role = (roles or {}).get(root)
                    if role in OEM_TASKS:
                        details["role"] = role
                        details["condition"] = (
                            "unreadable" if len(parts) < 20
                            else "replaced" if parts[19] != identity
                            else "zombie"
                        )
                    raise RuntimeError("original service lost")
    except BaseException as exc:
        with suppress(Exception):
            _emit(aborted=str(exc) if isinstance(exc, RuntimeError)
                  else type(exc).__name__, **details)
        os._exit(75)


def _ready(port):
    conn = http.client.HTTPConnection(LOOP, port, timeout=1)
    try:
        conn.request("GET", "/health")
        result = conn.getresponse()
        result.read()
        return result.status == 200
    except OSError:
        return False
    finally:
        conn.close()


def _launch(code):
    upstream = f"http://{LOOP}:{SOURCE}/v1"
    env = {"HOME": "/", "GOMAXPROCS": "2", "GOMEMLIMIT": "48MiB"}
    args = ["/gateway"]
    if code == "09":
        env.update(SERVER_HOST=LOOP, SERVER_PORT=str(PORT),
                   OPENAI_API_URL=upstream, OPENAI_API_KEY=os.urandom(8).hex(),
                   TELEMETRY_ENABLED="false", A2A_ENABLED="false",
                   MCP_ENABLED="false", CLIENT_RESPONSE_HEADER_TIMEOUT="3s")
    elif code == "19":
        settings = dict(upstream=upstream, autoSync=False, autoUA=False,
                        tlsSpoof=False, injectSession=False,
                        metaEndpoint=upstream, defaultModel="bench-free",
                        fallbackModels=["bench-free"], timeoutMs=3000)
        (JAIL / "opencode-router.json").write_text(json.dumps(settings))
        args.append(str(PORT))
    else:
        raise ValueError("unknown gateway")
    cmd = [
        "/usr/bin/setpriv", "--no-new-privs",
        "/usr/bin/prlimit", "--core=0", "--nofile=256", "--nproc=96",
        "--fsize=1048576", "--", "/usr/sbin/chroot",
        "--userspec=61091:61091", "--groups=61091", str(JAIL), *args,
    ]
    start = CLOCK()
    proc = subprocess.Popen(
        cmd, env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        while CLOCK() - start < 10:
            if proc.poll() is not None:
                raise RuntimeError(f"gateway exit {proc.returncode}")
            if _ready(PORT):
                elapsed = round((CLOCK() - start) * 1000, 3)
                status = _text(LOCAL / str(proc.pid) / "status")
                if not (re.search(r"^Uid:\s+61091\s+61091\b", status, re.M)
                        and re.search(r"^CapEff:\s+0+$", status, re.M)
                        and re.search(r"^NoNewPrivs:\s+1$", status, re.M)):
                    raise RuntimeError("unexpected gateway privileges")
                return proc, elapsed
            time.sleep(0.01)
        raise TimeoutError("gateway readiness")
    except BaseException:
        _stop(proc)
        raise


def _stop(proc):
    start = CLOCK()
    proc.terminate()
    try:
        proc.wait(5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    return [round((CLOCK() - start) * 1000, 3), proc.returncode]


class _Traffic:
    """Counters on the local upstream side, with no retained headers/bodies."""

    def __init__(self, scenario):
        self.scenario = scenario
        self.lock = threading.Lock()
        self.active = self.peak = self.posts = self.up_bytes = 0
        self.streams = 0
        self.end = threading.Event()
        self.generating = self.peak_generation = 0
        self.stream_seconds = 0.0

    @contextmanager
    def generation(self):
        """Count content generation separately from handler teardown."""
        with self.lock:
            start = CLOCK()
            self.generating += 1
            self.peak_generation = max(self.peak_generation, self.generating)
        try:
            yield
        finally:
            with self.lock:
                self.generating -= 1
                self.stream_seconds += CLOCK() - start

    def begin(self, length, stream):
        with self.lock:
            self.posts += 1
            self.active += 1
            self.peak = max(self.peak, self.active)
            self.up_bytes += length
            self.streams += int(stream)
            self.end.clear()

    def finish(self):
        with self.lock:
            self.active -= 1
            if not self.active:
                self.end.set()


def _dump(obj):
    return json.dumps(obj, separators=(",", ":")).encode()


def _response(part, stop=False):
    piece = {"delta": {"content": part}} if part else {"delta": {}}
    piece["index"] = 0
    piece["finish_reason"] = "stop" if stop else None
    return dict(id="chatcmpl-synthetic", object="chat.completion.chunk",
                created=1, model="bench-free", choices=[piece])


class _Mock(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def handle(self):
        """Allow test clients to close their keep-alive sockets abruptly."""
        with suppress(ConnectionResetError, BrokenPipeError):
            super().handle()

    def log_message(self, *args):
        pass

    def _reply(self, status, data):
        payload = _dump(data)
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if self.path == "/health":
            self._reply(200, {})
        elif self.path.endswith("/models"):
            self._reply(200, dict(object="list", data=[
                dict(id="bench-free", object="model", owned_by="mock",
                     created=1)]))
        else:
            self._reply(404, {})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        if self.path == "/echo" and length in (4096, 65536):
            raw = self.rfile.read(length)
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if (not self.path.endswith("/chat/completions")
                or not 0 < length < 2**20):
            self._reply(400, {})
            return
        stream = json.loads(self.rfile.read(length)).get("stream", False)
        job = self.server.traffic
        job.begin(length, stream)
        try:
            self._serve(job, stream)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        finally:
            job.finish()

    def _serve(self, job, stream):
        case = job.scenario
        if case in ("reject", "limit"):
            self._reply(403 if case == "reject" else 429,
                        dict(error=dict(message=case, type="mock")))
            return
        if case == "timeout":
            # The client deadline is shorter than the upstream delay.
            time.sleep(0.5)
        chunk = "x" * 64
        if not stream:
            time.sleep(0.08)
            self._reply(200, dict(
                id="chatcmpl-synthetic", object="chat.completion", created=1,
                model="bench-free", choices=[dict(
                    index=0, finish_reason="stop",
                    message=dict(role="assistant", content=chunk * 8))],
                usage=dict(prompt_tokens=10, completion_tokens=8,
                           total_tokens=18)))
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        with job.generation():
            for i in range(8):
                time.sleep(0.01)
                self.wfile.write(b"data: " + _dump(_response(chunk)) + b"\n\n")
                if i == 1 and case == "break":
                    return
        self.wfile.write(b"data: " + _dump(_response("", True))
                         + b"\n\ndata: [DONE]\n\n")


def _payload(size, stream, code):
    model = "openai/bench-free" if code == "09" else "bench-free"
    message = dict(role="user", content="")
    body = dict(model=model, stream=stream, messages=[message])
    message["content"] = "x" * (size - len(_dump(body)))
    return _dump(body)


def _request(code, case, size):
    port = SOURCE if code == "direct" else PORT
    stream = case not in ("models", "plain")
    payload = _payload(size, stream, code) if size else None
    conn = http.client.HTTPConnection(
        LOOP, port, timeout=0.18 if case == "timeout" else 6)
    first = None
    received = status = content = 0
    stop = done = False
    outcome = "invalid"
    start = CLOCK()
    try:
        if case == "models":
            conn.request("GET", "/v1/models")
        else:
            conn.request("POST", "/v1/chat/completions", payload,
                         {"Content-Type": "application/json"})
        with conn.getresponse() as response:
            status = response.status
            if status != 200:
                received = len(response.read())
                outcome = "httpError"
            elif not stream:
                raw = response.read()
                received = len(raw)
                value = json.loads(raw)
                if case == "models":
                    if any(m["id"].split("/")[-1] == "bench-free"
                           for m in value["data"]):
                        outcome = "ok"
                else:
                    choice = value["choices"][0]
                    if (choice["message"]["content"] == "x" * 512
                            and choice.get("finish_reason") == "stop"):
                        outcome = "ok"
            else:
                for line in response:
                    received += len(line)
                    if not line.startswith(b"data:"):
                        continue
                    data = line[5:].strip()
                    if data == b"[DONE]":
                        done = True
                        break
                    obj = json.loads(data)
                    for choice in obj.get("choices", []):
                        part = choice.get("delta", {}).get("content")
                        if part:
                            if part.strip("x"):
                                raise ValueError("unexpected data")
                            content += len(part)
                            if first is None:
                                first = round((CLOCK() - start) * 1000, 3)
                        stop |= choice.get("finish_reason") == "stop"
                    if case == "cancel" and first is not None:
                        outcome = "cancelled"
                        break
                else:
                    outcome = "truncated"
                if done:
                    outcome = ("ok" if stop and content == 512
                               else "falseEnd")
    except TimeoutError:
        outcome = "timeout"
    except (OSError, http.client.HTTPException, LookupError, ValueError,
            TypeError) as exc:
        outcome = type(exc).__name__
    finally:
        conn.close()
    return [status, outcome, first, round((CLOCK() - start) * 1000, 3),
            received, content, stop, done]


def _series(server, code, case, size, count):
    for _ in range(count):
        job = server.traffic = _Traffic(case)
        result = _request(code, case, size)
        wait = None
        if job.posts:
            end = CLOCK()
            if job.end.wait(5):
                wait = round((CLOCK() - end) * 1000, 3)
        _emit(request=[case, size, *result, job.posts, job.up_bytes,
                       job.streams, wait])


def _measure(stage, code, number):
    # The observer sees the original procfs. systemd's bus is outside the
    # PID namespace, so check worker identity and unit membership directly.
    services = {}
    tasks = set()
    for comm in Path("/proc").glob("[0-9]*/comm"):
        name = _text(comm)
        if name not in OEM_TASKS:
            continue
        path = comm.parent
        group = _text(path / "cgroup")
        if not any(line.endswith("/" + unit) for line in group.splitlines()
                   for unit in UNITS):
            raise RuntimeError("unexpected OEM unit")
        tasks.add(name)
        fields = _text(path / "stat").rsplit(")", 1)[1].split()
        services[path] = fields[19]
    if not OEM_TASKS.issubset(tasks):
        raise RuntimeError("OEM worker missing")
    video = _video()
    if None in video:
        raise RuntimeError("missing receiver timing")
    _check_source(video)
    encoder = _encoder()
    capture = _capture() if all(video[:2]) else None
    _emit(run=dict(stage=stage, code=code, round=number, video=video,
                   codec=_codec(),
                   ticks=os.sysconf("SC_CLK_TCK"), services=len(services),
                   encoderState=encoder[0]))
    finished = threading.Event()
    guard = threading.Thread(target=_watch, args=(services, video, finished),
                             daemon=True)
    guard.start()
    try:
        with http.server.ThreadingHTTPServer((LOOP, SOURCE), _Mock) as server:
            server.traffic = _Traffic("plain")
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                _run_cases(stage, code, server, services, encoder, capture)
            finally:
                server.shutdown()
    finally:
        finished.set()
        guard.join()
    _check_video(video, _video())


def _run_cases(stage, code, server, services, encoder, capture=None):
    for _ in range(10 if stage == "startup" else 1):
        proc = None
        if code != "direct":
            proc, elapsed = _launch(code)
            _emit(readyMs=elapsed)
        try:
            window = _Window(services, proc, encoder, capture)
            if stage == "startup":
                window.sample()
            elif stage == "idle":
                time.sleep(5)
                window.record(600, 1)
            elif stage == "smoke":
                window.sample()
                for case in ("models", "plain", "stream"):
                    size = 0 if case == "models" else 4096
                    _series(server, code, case, size, 1)
                window.sample()
            else:
                _workload(stage, code, server, window)
        finally:
            if proc:
                _emit(stop=_stop(proc))


def _library_operation(name, lib, n):
    text = "d" * (n - 11)
    value = {"item": text}
    raw = _dump(value)
    if name in ("json", "orjson"):
        def process():
            if name == "json":
                encoded = lib.dumps(value, separators=(",", ":")).encode()
            else:
                encoded = lib.dumps(value)
            if lib.loads(encoded) != value:
                raise ValueError("round trip")
            return len(encoded)
    elif name in ("zlib", "zstandard"):
        enc, dec = lib, lib
        if name == "zstandard":
            enc, dec = lib.ZstdCompressor(), lib.ZstdDecompressor()

        def process():
            encoded = enc.compress(raw)
            if dec.decompress(encoded) != raw:
                raise ValueError("round trip")
            return len(encoded)
    elif name == "sqlite3":
        db = lib.connect(":memory:")
        db.execute("CREATE TABLE events(data BLOB)")

        def process():
            with db:
                db.execute("DELETE FROM events")
                db.execute("INSERT INTO events VALUES (?)", (raw,))
            if db.execute("SELECT data FROM events").fetchone()[0] != raw:
                raise ValueError("query")
            return len(raw)
    else:
        raise ValueError("unlisted operation")
    return process


def _http_operation(name, lib, size):
    url = f"http://{LOOP}:{SOURCE}/echo"
    body = b"x" * size
    if name == "httpx":
        def fetch():
            return lib.post(url, content=body, trust_env=False,
                            timeout=3).content
    elif name == "aiohttp":
        import asyncio

        async def once():
            async with lib.ClientSession() as session:
                async with session.post(url, data=body, timeout=3) as reply:
                    return await reply.read()

        def fetch():
            return asyncio.run(once())
    elif name == "pycurl":
        import io

        def fetch():
            target = io.BytesIO()
            req = lib.Curl()
            try:
                req.setopt(lib.URL, url)
                req.setopt(lib.POSTFIELDS, body)
                req.setopt(lib.TIMEOUT, 3)
                req.setopt(lib.WRITEDATA, target)
                req.perform()
            finally:
                req.close()
            return target.getvalue()
    elif name == "tornado.httpclient":
        def fetch():
            client = lib.HTTPClient()
            try:
                return client.fetch(url, method="POST", body=body,
                                    request_timeout=3).body
            finally:
                client.close()
    else:
        def fetch():
            with lib.urlopen(url, data=body, timeout=3) as response:
                return response.read()

    def process():
        if fetch() != body:
            raise ValueError("content mismatch")
        return len(body)

    return process


LIBRARIES = ("json", "orjson", "zlib", "zstandard", "sqlite3")
CLIENTS = ("urllib.request", "httpx", "aiohttp", "pycurl", "tornado.httpclient")
CHECKS = ("openai", "anthropic", "google.genai", "xai_sdk", "authlib",
          "oauthlib", "cryptography", "freetype", "pydantic", "grpc",
          "tiktoken", "jiter", "httpx2")


def _library(name):
    import importlib

    start = CLOCK()
    result = {"module": name, "batches": []}
    try:
        lib = importlib.import_module(name)
        result["importMs"] = round((CLOCK() - start) * 1000, 3)
        path = getattr(lib, "__file__", None)
        parts = Path(path).resolve().parts if path else ()
        if not path:
            result["source"] = "builtin"
        elif "dist-packages" in parts and "local" not in parts:
            result["source"] = "distribution"
        elif "site-packages" in parts or "local" in parts:
            result["source"] = "local"
        else:
            result["source"] = "stdlib" if "lib" in parts else "other"
        for size in (4096, 65536) if name not in CHECKS else ():
            func = (_library_operation if name in LIBRARIES
                    else _http_operation)(name, lib, size)
            samples = []
            for _ in range(30):
                begin = time.perf_counter_ns()
                cpu = time.process_time_ns()
                length = func()
                samples.append([(time.perf_counter_ns() - begin) // 1000,
                                (time.process_time_ns() - cpu) // 1000])
            result["batches"].append([size, length, samples])
        result["status"] = "import" if name in CHECKS else "ok"
    except ModuleNotFoundError as exc:
        result["status"] = ("missing" if name.startswith(exc.name)
                            else "dependencyMissing")
    except Exception as exc:
        result["status"] = type(exc).__name__
    # The pre-exec parent can inflate ru_maxrss. VmHWM is for this mm only.
    status = Path("/proc/self/status").read_text().splitlines()
    result["peakKiB"] = next(int(s.split()[1]) for s in status
                             if s.startswith("VmHWM:"))
    if result.get("status") in ("ok", "import"):
        version = getattr(lib, "__version__", None)
        if name == "sqlite3":
            version = lib.sqlite_version
        if name == "zlib":
            version = lib.ZLIB_RUNTIME_VERSION
        if name == "tornado.httpclient":
            version = sys.modules["tornado"].version
        if (isinstance(version, str)
                and all(c in "0123456789." for c in version)):
            result["version"] = version
    _emit(**result)


def _libraries():
    import inspect

    parts = ["import sys,time,json,threading",
             "OUTPUT_LOCK=threading.Lock()", "from pathlib import Path",
             "CLOCK=time.monotonic", f"LOOP={LOOP!r}", f"SOURCE={SOURCE}",
             f"CHECKS={CHECKS!r}", f"LIBRARIES={LIBRARIES!r}"]
    for func in (_dump, _emit, _library, _http_operation, _library_operation):
        parts.append(inspect.getsource(func))
    parts.append("_library(sys.argv[1])")
    for name in LIBRARIES + CLIENTS + CHECKS:
        start = CLOCK()
        try:
            task = _command(
                "setpriv", "--no-new-privs", "--reuid=61092", "--regid=61092",
                "--clear-groups", "python3", "-I", "-B", "-c",
                "\n".join(parts), name, timeout=40)
            result = json.loads(task.stdout) if not task.returncode else {
                "module": name, "status": "workerError"}
        except (subprocess.TimeoutExpired, ValueError) as exc:
            result = {"module": name, "status": type(exc).__name__}
        result["wallMs"] = round((CLOCK() - start) * 1000, 3)
        _emit(library=result)


def _parallel(server, code, width, seconds=60):
    server.traffic = job = _Traffic("stream")
    barrier = threading.Barrier(width + 1)
    records = [[] for _ in range(width)]

    def client(bucket):
        barrier.wait(timeout=5)
        while CLOCK() < deadline:
            bucket.append(_request(code, "stream", 4096))

    threads = [threading.Thread(target=client, args=(bucket,))
               for bucket in records]
    for thread in threads:
        thread.start()
    start = CLOCK()
    deadline = start + seconds
    barrier.wait(timeout=5)
    for thread in threads:
        thread.join()
    _emit(parallel=dict(width=width, upPeak=job.peak, upCount=job.posts,
                        contentPeak=job.peak_generation,
                        contentMs=round(job.stream_seconds * 1000, 3),
                        upBytes=job.up_bytes, upStreams=job.streams,
                        durationMs=round((CLOCK() - start) * 1000),
                        requests=records))


def _during(window, func, *args):
    done = threading.Event()
    errors = []

    def worker():
        try:
            func(*args)
        except Exception as exc:
            errors.append(exc)
        finally:
            done.set()

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    window.record(900, 0.5, done)
    if errors:
        raise errors[0]
    if not done.is_set():
        raise TimeoutError("load deadline")
    thread.join()


def _workload(stage, code, server, window):
    if stage == "requests":
        cases = [("models", 0)]
        cases += [(name, n) for n in (4096, 65536)
                  for name in ("plain", "stream")]
        cases += [(name, 4096) for name in
                  ("reject", "limit", "timeout", "break", "cancel")]
        for name, size in cases:
            _emit(section=[name, size])
            _during(window, _series, server, code, name, size, 30)
    elif stage == "streams":
        for width in (1, 2, 4):
            _emit(section=["parallel", width])
            _during(window, _parallel, server, code, width)
    elif stage == "libraries":
        _during(window, _libraries)
    else:
        raise ValueError("unknown stage")


if __name__ == "__main__":
    try:
        _main()
    except Exception as error:
        _emit(aborted=str(error) if isinstance(error, RuntimeError)
              else type(error).__name__)
        raise
