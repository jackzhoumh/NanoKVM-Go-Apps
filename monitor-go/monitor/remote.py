"""Explicitly bound desktop and metrics providers. No free-form command API."""

from __future__ import annotations

import http.client
import json
import math
import os
import re
import secrets
import select
import subprocess
import tempfile
import time
from pathlib import Path

from . import rules

RUNTIME = Path("/run/monitor-go")
ENV = {
    "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
    "LC_ALL": "C",
    "HOME": str(RUNTIME),
}
MAX = 4 << 20

LINUX = """LC_ALL=C
export LC_ALL
echo @cpu; head -n 256 /proc/stat
echo @mem; cat /proc/meminfo
echo @io; for f in /sys/block/*; do basename "$f"; done | awk 'NR==FNR {disk[$1]=1;next} $3 in disk' - /proc/diskstats
echo @net; cat /proc/net/dev
echo @disk; df -Pk /
echo @thermal
for f in /sys/class/thermal/thermal_zone*/temp /sys/class/hwmon/*/temp*_input /sys/class/drm/card*/device/gpu_busy_percent /sys/class/accel/*/device/npu_busy_time_us; do
  if test -r "$f"; then echo "$f $(cat "$f")"; fi
done
echo @gpu
if command -v nvidia-smi >/dev/null; then
  nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,clocks.gr,utilization.encoder,utilization.decoder --format=csv,noheader,nounits
fi
echo @extra; uptime
"""
LINUX_DETAIL = """echo @os; uname -a; cat /etc/os-release
echo @cpu; lscpu
echo @disk; lsblk -bJ -o NAME,TYPE,SIZE,MOUNTPOINT,FSTYPE,MODEL,SERIAL,TRAN
echo @network; ip -j addr; ip -j route
echo @wifi; iw dev; for f in /sys/class/net/*/wireless; do if test -d "$f"; then iw dev "$(basename "$(dirname "$f")")" link; fi; done
echo @usb; lsusb
echo @screen; xrandr --current
echo @pci; lspci
echo @board; cat /sys/class/dmi/id/board_name /sys/class/dmi/id/bios_version
echo @gpu; nvidia-smi --query-gpu=name,driver_version --format=csv,noheader
true
"""
PS = "LC_ALL=C ps -A -o pid=,pcpu=,rss=,state=,etime=,comm="
MAC = """export LC_ALL=C
echo @cpu; top -l 1 -n 0 | grep 'CPU usage'
echo @mem; sysctl -n hw.memsize; vm_stat
echo @disk; df -Pk /
echo @links; netstat -ibn
echo @battery; pmset -g batt
echo @io; iostat -Id -c 1
"""
MAC_DETAIL = """echo @os; sw_vers; uname -a
echo @interfaces; ifconfig
echo @system; system_profiler -json SPHardwareDataType SPDisplaysDataType SPMemoryDataType SPStorageDataType SPUSBDataType SPNetworkDataType
echo @usb; ioreg -p IOUSB -w0
true
"""
WIN_START = """[Console]::OutputEncoding=[Text.Encoding]::UTF8
$ErrorActionPreference='SilentlyContinue'
"""
WIN = """$os=Get-CimInstance Win32_OperatingSystem
$vol=Get-CimInstance Win32_LogicalDisk -Filter "DriveType=3"
$cores=Get-CimInstance Win32_PerfFormattedData_PerfOS_Processor
$net=Get-CimInstance Win32_PerfFormattedData_Tcpip_NetworkInterface
$io=Get-CimInstance Win32_PerfFormattedData_PerfDisk_PhysicalDisk
$gpu=Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine
$ram=[double]$os.TotalVisibleMemorySize
@{cpuPct=($cores|Where-Object Name -eq '_Total').PercentProcessorTime;ramPct=100*(1-$os.FreePhysicalMemory/$ram);ramBytes=$ram*1024;cores=@($cores|Select-Object Name,PercentProcessorTime);diskPct=100*(1-($vol|Measure-Object FreeSpace -Sum).Sum/($vol|Measure-Object Size -Sum).Sum);rxBps=($net|Measure-Object BytesReceivedPersec -Sum).Sum;txBps=($net|Measure-Object BytesSentPersec -Sum).Sum;readBps=($io|Where-Object Name -eq '_Total').DiskReadBytesPersec;writeBps=($io|Where-Object Name -eq '_Total').DiskWriteBytesPersec;gpuPct=($gpu|Measure-Object UtilizationPercentage -Maximum).Maximum;volumes=@($vol|Select-Object DeviceID,Size,FreeSpace);network=@($net|Select-Object Name,BytesReceivedPersec,BytesSentPersec)}|ConvertTo-Json -Depth 5 -Compress
"""
WIN_DETAIL = """$result=@{}
foreach($class in 'Win32_OperatingSystem','Win32_ComputerSystem','Win32_Processor','Win32_BIOS','Win32_BaseBoard','Win32_PhysicalMemory','Win32_DiskDrive','Win32_VideoController','Win32_DesktopMonitor','Win32_USBController','Win32_USBHub','Win32_NetworkAdapterConfiguration','Win32_Battery'){$result[$class]=@(Get-CimInstance $class|Select-Object Name,Version,Manufacturer,Model,NumberOfCores,NumberOfLogicalProcessors,SerialNumber,Capacity,Speed,Size,AdapterRAM,DriverVersion,CurrentHorizontalResolution,CurrentVerticalResolution,CurrentRefreshRate,PNPDeviceID,MACAddress,IPAddress,DefaultIPGateway,DNSServerSearchOrder)}
$result['wifi']=@(netsh wlan show interfaces)
$result|ConvertTo-Json -Depth 6 -Compress
"""
WIN_PS = """@(Get-CimInstance Win32_PerfFormattedData_PerfProc_Process|Where-Object IDProcess -gt 0|Select-Object @{n='pid';e={$_.IDProcess}},@{n='name';e={$_.Name}},@{n='threads';e={$_.ThreadCount}},@{n='rssBytes';e={$_.WorkingSet}},@{n='cpuPct';e={$_.PercentProcessorTime}},ElapsedTime,IOReadBytesPersec,IOWriteBytesPersec)|ConvertTo-Json -Depth 4 -Compress
"""
TASKS = {
    "windows": (WIN, WIN_DETAIL, WIN_PS),
    "linux": (LINUX, LINUX_DETAIL, PS),
    "macos": (MAC, MAC_DETAIL, PS),
}


def run(args, content=b"", env=None, timeout=8):
    """Bound subprocess runtime and isolate command input from the launcher."""
    deadline = time.monotonic() + timeout
    with subprocess.Popen(
        args,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=env or ENV,
    ) as proc:
        try:
            proc.stdin.write(content)
            proc.stdin.close()
            out = bytearray()
            while True:
                left = deadline - time.monotonic()
                if (
                    left <= 0
                    or not select.select([proc.stdout], [], [], left)[0]
                ):
                    raise TimeoutError
                block = os.read(proc.stdout.fileno(), 65536)
                if not block:
                    break
                out.extend(block)
                if len(out) > MAX:
                    raise ValueError("oversized response")
            if proc.wait(timeout=max(0.01, deadline - time.monotonic())):
                raise OSError("query failed")
            return out.decode("utf8", "replace").strip()
        except BaseException:
            proc.kill()
            raise


def sections(raw):
    parts = re.split(r"(?m)^@([a-z]+)\r?\n", raw)
    result = {}
    for offset in range(1, len(parts), 2):
        k, v = parts[offset : offset + 2]
        v = v.strip()
        if v:
            try:
                result[k] = json.loads(v)
            except ValueError:
                result[k] = v
    return result


def process_rows(raw):
    rows = []
    for line in raw.splitlines():
        cols = line.strip().split(None, 5)
        if len(cols) == 6 and cols[0].isdigit():
            rows.append(
                {
                    "pid": int(cols[0]),
                    "cpuPct": float(cols[1]),
                    "rssBytes": int(cols[2]) * 1024,
                    "state": cols[3],
                    "elapsed": cols[4],
                    "name": cols[5].split("/")[-1],
                }
            )
    return rows


def system(raw, previous):
    """Parses only named output sections shared by Linux, macOS and Android."""
    m = {}
    current = {}
    for name, value in sections(raw).items():
        if not isinstance(value, str):
            m[name] = value
            continue
        lines = value.splitlines()
        if name == "cpu":
            for line in lines:
                if match := re.match(r"^(cpu\d*)\s+([\d ]+)", line):
                    core = match[1]
                    ticks = list(map(int, match[2].split()[:8]))
                    total, idle = sum(ticks), sum(ticks[3:5])
                    if core in previous:
                        then, old = previous[core]
                        if total > then and 0 <= idle - old <= total - then:
                            m[core + "Pct"] = round(
                                max(
                                    0, 100 * (1 - (idle - old) / (total - then))
                                ),
                                2,
                            )
                    current[core] = (total, idle)
                elif match := re.search(r"([\d.]+)% idle", line):
                    m["cpuPct"] = round(100 - float(match[1]), 2)
                elif match := re.search(r"([\d.]+)% TOTAL:", line):
                    m["cpuPct"] = float(match[1])
        elif name == "mem":
            mem = dict(re.findall(r"(?m)^(\w+):\s+(\d+) kB", value))
            if mem.get("MemTotal") and "MemAvailable" in mem:
                m["ramBytes"] = int(mem["MemTotal"]) * 1024
                m["availableBytes"] = int(mem["MemAvailable"]) * 1024
            elif len(lines) > 1 and lines[0].isdigit():
                page = re.search(r"page size of (\d+)", value)
                counts = re.findall(
                    r"Pages (?:free|inactive|speculative):\s+(\d+)", value
                )
                if page and counts:
                    m["ramBytes"] = int(lines[0])
                    m["availableBytes"] = int(page[1]) * sum(map(int, counts))
            if m.get("ramBytes"):
                m["ramPct"] = round(
                    100 * (1 - m["availableBytes"] / m["ramBytes"]), 2
                )
        elif name == "disk":
            hits = re.findall(r"(\d+)%", value)
            if hits:
                m["diskPct"] = int(hits[-1])
            m["volume"] = value
        elif name == "net":
            for line in lines:
                nic, _, vals = line.partition(":")
                cols = vals.split()
                if len(cols) >= 16 and cols[0].isdigit():
                    m["net." + nic.strip() + ".rxBytes"] = int(cols[0])
                    m["net." + nic.strip() + ".txBytes"] = int(cols[8])
        elif name == "io":
            for line in lines:
                cols = line.split()
                if len(cols) >= 14 and cols[0].isdigit():
                    prefix = "disk." + cols[2] + "."
                    for i, key in (
                        (3, "reads"),
                        (5, "readBytes"),
                        (6, "readMs"),
                        (7, "writes"),
                        (9, "writeBytes"),
                        (10, "writeMs"),
                        (12, "busyMs"),
                    ):
                        m[prefix + key] = int(cols[i]) * (
                            512 if i in (5, 9) else 1
                        )
                else:
                    m["io"] = value
        elif name == "thermal":
            for line in lines:
                cols = line.split()
                if len(cols) != 2 or not cols[1].isdigit():
                    continue
                v = int(cols[1])
                if cols[0].endswith("gpu_busy_percent"):
                    m["gpuPct"] = v
                elif cols[0].endswith("busy_time_us"):
                    m[cols[0] + ".busyUs"] = v
                elif 0 < v < 160000:
                    m[cols[0] + ".tempC"] = v / 1000
                    m["tempC"] = max(m.get("tempC", -100), v / 1000)
        elif name == "gpu":
            for i, line in enumerate(lines):
                for key, val in zip(
                    (
                        "gpuPct",
                        "vramMiB",
                        "vramTotalMiB",
                        "tempC",
                        "powerWatts",
                        "clockMHz",
                        "encodePct",
                        "decodePct",
                    ),
                    line.split(","),
                ):
                    try:
                        m[f"gpu{i}.{key}"] = float(val)
                        if key == "gpuPct":
                            m[key] = max(m.get(key, 0), float(val))
                    except ValueError:
                        pass
        elif name == "links":
            for line in lines:
                cols = line.split()
                if (
                    len(cols) > 9
                    and cols[2].startswith("<Link")
                    and cols[6].isdigit()
                    and cols[9].isdigit()
                ):
                    for i, k in ((6, "rxBytes"), (9, "txBytes")):
                        m["net." + cols[0] + "." + k] = int(cols[i])
        else:
            m[name] = value
    previous.clear()
    previous.update(current)
    return m


class Desktop:
    def __init__(self, config, private):
        self.cfg = config
        self.auth = private
        self.last = {}
        self.socket = RUNTIME / ("ssh-" + secrets.token_hex(8))

    def reset_rates(self) -> None:
        """Discards tick baselines at gaps in the SSH stream."""
        self.last.clear()

    def close(self):
        if self.socket.exists():
            subprocess.run(
                [
                    "/usr/bin/ssh",
                    "-F",
                    "/dev/null",
                    "-S",
                    str(self.socket),
                    "-O",
                    "exit",
                    self.cfg["host"],
                ],
                capture_output=True,
                check=False,
                timeout=3,
                env=ENV,
            )

    def get(self, task):
        cfg = self.cfg
        windows = cfg["platform"] == "windows"
        cmd = TASKS[cfg["platform"]][task]
        with tempfile.TemporaryDirectory(dir=RUNTIME) as folder:
            trust = Path(folder) / "known"
            host = cfg["host"]
            trust.write_text(host + " " + cfg["hostKey"] + "\n")
            args = [
                "/usr/bin/ssh",
                "-T",
                "-F",
                "/dev/null",
                "-S",
                str(self.socket),
                "-o",
                "ControlMaster=auto",
                "-o",
                "ControlPersist=45",
                "-o",
                "ConnectTimeout=4",
                "-o",
                "StrictHostKeyChecking=yes",
                "-o",
                "GlobalKnownHostsFile=/dev/null",
                "-o",
                "HostKeyAlias=" + host,
                "-o",
                "UserKnownHostsFile=" + str(trust),
                "-o",
                "IdentitiesOnly=yes",
                "-o",
                "NumberOfPasswordPrompts=1",
                "-o",
                "ClearAllForwardings=yes",
                "-p",
                str(cfg["port"]),
                "-l",
                cfg["user"],
            ]
            env = ENV.copy()
            data = Path(folder) / "input"
            if "password" in self.auth:
                data.write_text(self.auth["password"])
                env.update(
                    SSH_ASKPASS=str(Path(__file__).with_name("askpass.py")),
                    SSH_ASKPASS_REQUIRE="force",
                    MONITOR_INPUT=str(data),
                )
                args += ["-o", "PreferredAuthentications=password"]
            else:
                data.write_text(self.auth["private"])
                args += ["-o", "BatchMode=yes", "-i", str(data)]
            data.chmod(0o600)
            args += [
                host,
                "powershell.exe -NoProfile -NonInteractive -Command -"
                if windows
                else "sh -s",
            ]
            raw = run(
                args,
                ((WIN_START if windows else "") + cmd + "\n").encode(),
                env,
                25 if task == 1 else 9,
            )
        if not raw:
            raise OSError("empty")
        if windows:
            value = json.loads(raw.lstrip("\ufeff"))
            return [value] if task == 2 and isinstance(value, dict) else value
        if task == 2:
            return process_rows(raw)
        return sections(raw) if task else system(raw, self.last)


def prometheus(cfg, secret):
    """Accept only direct responses. Never forward secrets across redirects."""
    from prometheus_client.parser import text_string_to_metric_families

    cls = (
        http.client.HTTPSConnection
        if cfg["tls"]
        else http.client.HTTPConnection
    )
    conn = cls(cfg["host"], cfg["port"], timeout=5)
    headers = {"Accept": "text/plain;version=0.0.4"}
    if secret.get("bearer"):
        rules.require(cfg["tls"])
        headers["Authorization"] = "Bearer " + secret["bearer"]
    try:
        conn.request("GET", cfg["path"], headers=headers)
        response = conn.getresponse()
        if response.status in (401, 403):
            raise PermissionError
        if response.status != 200:
            raise OSError
        body = response.read(MAX + 1)
        rules.require(len(body) <= MAX)
    finally:
        conn.close()
    return parse_prom(
        body.decode(), cfg["mapping"], text_string_to_metric_families
    )


def parse_prom(raw, mapping, parser):
    names = {
        "node_memory_MemTotal_bytes": "ramBytes",
        "node_memory_MemAvailable_bytes": "availableBytes",
        "windows_memory_available_bytes": "availableBytes",
        "windows_cs_physical_memory_bytes": "ramBytes",
        "windows_memory_physical_total_bytes": "ramBytes",
        "node_hwmon_temp_celsius": "tempC",
        "node_thermal_zone_temp": "tempC",
        "DCGM_FI_DEV_GPU_UTIL": "gpuPct",
        "node_filesystem_size_bytes": "diskTotalBytes",
        "node_filesystem_avail_bytes": "diskFreeBytes",
        "windows_logical_disk_size_bytes": "diskTotalBytes",
        "windows_logical_disk_free_bytes": "diskFreeBytes",
    }
    names.update({v: k for k, v in mapping.items()})
    counters = {
        "node_network_receive_bytes_total": "net.rxBytes",
        "node_network_transmit_bytes_total": "net.txBytes",
        "node_disk_read_bytes_total": "disk.readBytes",
        "node_disk_written_bytes_total": "disk.writeBytes",
        "windows_net_bytes_received_total": "net.rxBytes",
        "windows_net_bytes_sent_total": "net.txBytes",
        "windows_logical_disk_read_bytes_total": "disk.readBytes",
        "windows_logical_disk_write_bytes_total": "disk.writeBytes",
    }
    out = {}
    for family in parser(raw):
        for sample in family.samples:
            name, labels, v = sample.name, sample.labels, sample.value
            if not math.isfinite(v):
                continue
            if name in names:
                if "filesystem" in name and labels.get("mountpoint") != "/":
                    continue
                out.setdefault(names[name], v)
            elif name in counters:
                grp, k = counters[name].split(".")
                dev = labels.get(
                    "device", labels.get("nic", labels.get("volume", "all"))
                )
                out[grp + "." + dev + "." + k] = v
            elif name in ("node_cpu_seconds_total", "windows_cpu_time_total"):
                key = "cpuIdle" if labels.get("mode") == "idle" else "cpuWork"
                out[key] = out.get(key, 0) + v
            if len(out) > 4096:
                raise ValueError("metrics")
    for prefix, free in (("ram", "availableBytes"), ("disk", "diskFreeBytes")):
        total = out.get("ramBytes" if prefix == "ram" else "diskTotalBytes")
        if total and free in out:
            out.setdefault(prefix + "Pct", 100 * (1 - out[free] / total))
    if not out:
        raise ValueError("empty")
    return out
