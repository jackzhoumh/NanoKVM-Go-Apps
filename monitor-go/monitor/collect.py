"""Read-only Linux observations. No probing or threads on import."""

import importlib
import json
import os
import platform
import shutil
import subprocess
import time
from contextlib import suppress
from pathlib import Path


def text(path):
    try:
        with open(path, "rb") as f:
            return f.read(4096).decode(errors="replace").strip("\0\n ")
    except OSError:
        return ""


def command(*args, timeout=4):
    try:
        out = subprocess.check_output(
            args,
            timeout=timeout,
            stderr=subprocess.DEVNULL,
            env={
                "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
                "LANG": "C.UTF-8",
                "HOME": "/nonexistent",
            },
        )
        if len(out) <= 1 << 20:
            return out.decode(errors="replace").strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def fields(path, names):
    return {k: v for k in names.split() if (v := text(path / k))}


def topology():
    return tuple(
        tuple(
            sorted(
                (x.name, text(x / "status")) for x in Path(parent).glob(pattern)
            )
        )
        for parent, pattern in (
            ("/sys/class/drm", "card*-*"),
            ("/sys/block", "*"),
            ("/sys/bus/usb/devices", "*"),
            ("/sys/class/net", "*"),
        )
    )


def inventory():
    """Collects static and hotplug information separately from fast samples."""
    result = {
        "os": platform.platform(),
        "machine": platform.machine(),
        "host": platform.node(),
        "kernel": platform.release(),
        "cores": os.cpu_count(),
        "board": text("/proc/device-tree/model"),
        "dmi": fields(
            Path("/sys/class/dmi/id"),
            "bios_version bios_vendor board_name product_name product_serial",
        ),
        "usb": {},
        "disks": {},
        "screen": {},
        "network": {},
        "accelerators": {},
    }
    for path in Path("/sys/bus/usb/devices").glob("*"):
        data = fields(
            path,
            "idVendor idProduct manufacturer product serial speed version bMaxPower",
        )
        if data:
            result["usb"][path.name] = data
    for path in Path("/sys/block").glob("*"):
        if path.name.startswith(("ram", "loop")):
            continue
        result["disks"][path.name] = fields(
            path / "device",
            "vendor model rev serial firmware_rev state health life_time pre_eol_info",
        ) | fields(path / "queue", "logical_block_size rotational")
    for path in Path("/sys/class/drm").glob("card*-*"):
        info = fields(path, "status modes enabled")
        with suppress(OSError):
            info["edid"] = (path / "edid").read_bytes()[:4096].hex()
        result["screen"][path.name] = info
    for path in Path("/sys/class/net").glob("*"):
        result["network"][path.name] = fields(
            path, "address speed mtu duplex operstate"
        )
    for kind in ("drm", "accel"):
        for p in Path("/sys/class", kind).glob("*"):
            if "-" not in p.name:
                result["accelerators"][p.name] = fields(
                    p / "device", "vendor device subsystem_vendor uevent"
                )
    for key, argv in {
        "interfaces": ("ip", "-j", "address", "show"),
        "routes": ("ip", "-j", "route", "show"),
        "storage": (
            "lsblk",
            "--json",
            "-b",
            "-o",
            "NAME,TYPE,SIZE,MOUNTPOINT,FSTYPE,MODEL,SERIAL,TRAN",
        ),
        "system": (
            "fastfetch",
            "--config",
            "none",
            "--format",
            "json",
            "--structure",
            "OS:Kernel:Host:BIOS:Board:CPU:GPU:Memory:PhysicalMemory:Disk:Display:Wifi:Battery",
        ),
    }.items():
        with suppress(ValueError):
            result[key] = json.loads(command(*argv))
    result["dns"] = [
        line.split()[1]
        for line in text("/etc/resolv.conf").splitlines()
        if line.startswith("nameserver ") and len(line.split()) > 1
    ]
    return result


def slow():
    """Returns sensors, Wi-Fi, KVM, GPU and power telemetry."""
    m = {}
    for path in Path("/sys/class/thermal").glob("thermal_zone*"):
        with suppress(ValueError):
            m["thermal." + path.name + "." + text(path / "type") + ".tempC"] = (
                float(text(path / "temp")) / 1000
            )
    for path in Path("/sys/class/hwmon").glob("hwmon*"):
        for sensor in path.glob("*_input"):
            for prefix, mul, unit in (
                ("temp", 0.001, "C"),
                ("fan", 1, "Rpm"),
                ("power", 0.000001, "Watts"),
                ("in", 0.001, "Volts"),
            ):
                name = sensor.name.split("_")[0]
                if name.startswith(prefix):
                    with suppress(ValueError):
                        m[
                            ".".join(
                                (path.name, text(path / "name"), name + unit)
                            )
                        ] = round(float(text(sensor)) * mul, 4)
    temps = [v for k, v in m.items() if k.endswith("C") and -40 < v < 160]
    if temps:
        m["tempC"] = max(temps)
    for path in Path("/sys/class/power_supply").glob("*"):
        for k, v in fields(
            path,
            "capacity status voltage_now current_now power_now temp health",
        ).items():
            m[f"power.{path.name}.{k}"] = v
    for path in Path("/sys/class/drm").glob("card[0-9]*"):
        if "-" in path.name:
            continue
        for arg, key in (
            ("gpu_busy_percent", "gpuPct"),
            ("mem_info_vram_used", "vramBytes"),
            ("mem_info_vram_total", "vramTotalBytes"),
        ):
            with suppress(ValueError):
                value = int(text(path / "device" / arg))
                m[path.name + "." + key] = value
                m.setdefault(key, value)
    for p in Path("/sys/class/accel").glob("*"):
        for arg, key in (
            ("npu_busy_time_us", "busyUs"),
            ("npu_memory_utilization", "memoryBytes"),
        ):
            with suppress(ValueError):
                m["npu." + p.name + "." + key] = int(text(p / "device" / arg))
    # Read existing firmware statistics only. No kernel control writes.
    top = text("/proc/ax_proc/npu/top")
    if top:
        import re

        loads = [
            float(x)
            for x in re.findall(
                r"(?i)(?:load|usage|utilization)\s*[:=]\s*([0-9.]+)%", top
            )
            if x.replace(".", "", 1).isdigit()
        ]
        if loads:
            m.update(npuPct=max(loads), npuCoresPct=loads)
    for name in ("width", "height", "fps"):
        with suppress(ValueError):
            m["video." + name] = float(text("/proc/lt7911_info/" + name))
    for p in Path("/sys/class/udc").glob("*"):
        m["usb." + p.name + ".state"] = text(p / "state")
    for p in Path("/sys/class/net").glob("*"):
        if not (p / "wireless").exists():
            continue
        for line in command(
            "iw", "dev", p.name, "link", timeout=1
        ).splitlines():
            key, _, val = line.strip().partition(": ")
            if key in ("SSID", "freq", "signal", "tx bitrate", "rx bitrate"):
                m["wifi." + p.name + "." + key] = val
            if key == "freq" and val.isdigit():
                freq = int(val)
                if 2412 <= freq <= 2472 or freq == 2484:
                    channel, band = (
                        (14 if freq == 2484 else (freq - 2407) // 5),
                        "2.4 GHz",
                    )
                elif 5000 < freq < 5925:
                    channel, band = (freq - 5000) // 5, "5 GHz"
                elif 5955 <= freq <= 7115:
                    channel, band = (freq - 5950) // 5, "6 GHz"
                else:
                    continue
                m[f"wifi.{p.name}.channel"] = channel
                m[f"wifi.{p.name}.band"] = band
            if key.startswith("Connected to "):
                m["wifi." + p.name + ".bssid"] = key.split()[2]
    units = command(
        "systemctl",
        "show",
        "--property=Id,ActiveState,LoadState",
        "nanokvm.service",
        "kvm_vin.service",
        "tailscaled.service",
        timeout=2,
    )
    for item in units.split("\n\n"):
        values = dict(
            line.split("=", 1) for line in item.splitlines() if "=" in line
        )
        if values.get("LoadState") == "loaded" and "Id" in values:
            m["service." + values["Id"]] = values.get("ActiveState")
    return m


class Rates:
    """Derives deltas only for consecutive samples of one identity and source."""

    def __init__(self):
        self.old = {}

    def calculate(self, m, source, t):
        prior = self.old
        self.old = {}
        for key, v in list(m.items()):
            if not isinstance(v, (int, float)):
                continue
            for suffix, unit, scale in (
                ("rxBytes", "rxBps", 1),
                ("txBytes", "txBps", 1),
                ("readBytes", "readBps", 1),
                ("writeBytes", "writeBps", 1),
                ("reads", "readIops", 1),
                ("writes", "writeIops", 1),
                ("busyUs", "npuPct", 0.0001),
                ("busyMs", "busyPct", 0.1),
            ):
                if not key.endswith(suffix):
                    continue
                identity = (source, key)
                self.old[identity] = (t, v)
                if identity in prior:
                    then, previous = prior[identity]
                    if t > then and v >= previous:
                        val = round((v - previous) * scale / (t - then), 2)
                        m[key[: -len(suffix)] + unit] = val
                        if unit == "npuPct":
                            m.setdefault("npuPct", val)
        for key, val in list(m.items()):
            if key.endswith(("readIops", "writeIops")) and val > 0:
                prefix = key.removesuffix("Iops")
                if prefix + "Ms" in m and (source, prefix + "Ms") in prior:
                    then, old = prior[source, prefix + "Ms"]
                    elapsed = m[prefix + "Ms"] - old
                    if elapsed >= 0 and t > then:
                        m[prefix + "LatencyMs"] = round(
                            elapsed / ((t - then) * val), 3
                        )
            if key.endswith(("readMs", "writeMs")):
                self.old[source, key] = (t, val)
        for suffix in ("rxBps", "txBps", "readBps", "writeBps"):
            values = [
                v
                for k, v in m.items()
                if k.endswith("." + suffix) and not k.startswith("net.lo.")
            ]
            if values:
                m.setdefault(suffix, round(sum(values), 2))


def fallback():
    """Minimal standard-library bootstrap when optional providers are missing."""
    mem = {
        line.split(":")[0]: int(line.split()[1]) * 1024
        for line in text("/proc/meminfo").splitlines()
        if "kB" in line
    }
    disk = shutil.disk_usage("/")
    out = {
        "diskPct": round(100 * disk.used / disk.total, 2),
        "diskTotalBytes": disk.total,
        "diskUsedBytes": disk.used,
        "load1": os.getloadavg()[0],
    }
    if mem.get("MemTotal") and "MemAvailable" in mem:
        out.update(
            ramBytes=mem["MemTotal"],
            availableBytes=mem["MemAvailable"],
            ramPct=round(100 * (1 - mem["MemAvailable"] / mem["MemTotal"]), 2),
        )
    for line in text("/proc/net/dev").splitlines()[2:]:
        name, _, data = line.partition(":")
        if len(data.split()) >= 16:
            out["net." + name.strip() + ".rxBytes"] = int(data.split()[0])
            out["net." + name.strip() + ".txBytes"] = int(data.split()[8])
    return out


class Local:
    """Retains CPU tick baselines on one collector, independent of worker ID."""

    def __init__(self):
        self.last = {}
        self.proc = {}

    def sample(self):
        m = fallback()
        previous, self.last = self.last, {}
        for line in text("/proc/stat").splitlines():
            if not line.startswith("cpu"):
                break
            name, *ticks = line.split()
            values = list(map(int, ticks[:8]))
            total = sum(values)
            idle = sum(values[3:5])
            if name in previous:
                old, prev = previous[name]
                if total > old and 0 <= idle - prev <= total - old:
                    m[name + "Pct"] = round(
                        100 * max(0, 1 - (idle - prev) / (total - old)), 2
                    )
            self.last[name] = (total, idle)
        with suppress(ValueError, IndexError):
            m["uptimeSeconds"] = float(text("/proc/uptime").split()[0])
        try:
            ps = importlib.import_module("psutil")
        except ImportError:
            return m
        vm = ps.virtual_memory()
        m.update(
            ramPct=vm.percent,
            ramBytes=vm.total,
            ramUsedBytes=vm.used,
            cacheBytes=getattr(vm, "cached", None),
            availableBytes=vm.available,
            swapUsedBytes=ps.swap_memory().used,
            swapBytes=ps.swap_memory().total,
        )
        with suppress(OSError, NotImplementedError):
            for i, freq in enumerate(ps.cpu_freq(percpu=True)):
                m[f"cpu{i}MHz"] = freq.current
        for name, disk in (
            ps.disk_io_counters(perdisk=True, nowrap=False) or {}
        ).items():
            if not Path("/sys/block", name).exists() or name.startswith(
                ("ram", "loop")
            ):
                continue
            for attr, key in (
                ("read_bytes", "readBytes"),
                ("write_bytes", "writeBytes"),
                ("read_count", "reads"),
                ("write_count", "writes"),
                ("read_time", "readMs"),
                ("write_time", "writeMs"),
                ("busy_time", "busyMs"),
            ):
                if hasattr(disk, attr):
                    m[f"disk.{name}.{key}"] = getattr(disk, attr)
        for name, net in ps.net_io_counters(pernic=True, nowrap=False).items():
            for attr in ("errin", "errout", "dropin", "dropout"):
                m[f"net.{name}.{attr}"] = getattr(net, attr)
        for part in ps.disk_partitions():
            with suppress(OSError):
                disk = ps.disk_usage(part.mountpoint)
                m[f"volume.{part.mountpoint}.usedBytes"] = disk.used
                m[f"volume.{part.mountpoint}.totalBytes"] = disk.total
        return m

    def processes(self):
        ps = importlib.import_module("psutil")
        stamp = time.monotonic()
        items = []
        old = self.proc
        self.proc = {}
        for proc in ps.process_iter():
            try:
                with proc.oneshot():
                    started = proc.create_time()
                    t = proc.cpu_times()
                    total = t.user + t.system
                    pid = (proc.pid, started)
                    row = {
                        "pid": proc.pid,
                        "name": proc.name(),
                        "start": started,
                        "state": proc.status(),
                        "threads": proc.num_threads(),
                        "rssBytes": proc.memory_info().rss,
                    }
                    if pid in old:
                        when, prev = old[pid]
                        if stamp > when and total >= prev:
                            row["cpuPct"] = round(
                                100 * (total - prev) / (stamp - when), 2
                            )
                    self.proc[pid] = (stamp, total)
                    with suppress(ps.Error, OSError):
                        io = proc.io_counters()
                        row.update(
                            readBytes=io.read_bytes, writeBytes=io.write_bytes
                        )
                    items.append(row)
            except (ps.Error, OSError):
                continue
        return items
