"""Collect an isolated NanoKVM run over a live SSH master or replay it offline.

Only the selected release executable is sent. Device code is delivered on
stdin, never installed. The SSH socket and destination are runtime arguments.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shlex
import stat
import subprocess
import tarfile
import zipfile
from collections import Counter
from pathlib import Path

AGENT = Path(__file__).with_name("ai_dashboard_device.py")
RELEASES = {
    "09": (
        "v0.71.3", "inference-gateway_Linux_armv7.tar.gz",
        "2962b86a758abc191f1e6496acf53d32e6f3dace8757965884860bf513c025a4",
        "inference-gateway", 37224608,
        "bcfdf03931d39a44ddc6d3682b2c2524845a9439017df53f12ad0c1155e32cf4",
    ),
    "19": (
        "v2.3.1", "opencode-router-linux-armv7.zip",
        "560298da196bf40018c0decfcb10e6d41857d4249873a4b74e7ec61b506ce750",
        "opencode-router-linux-armv7/opencode-router", 8388792,
        "6db779d18f7074b4fadf318e33c41519a6b7edcbbac691df552c2ce49bf2cd84",
    ),
}


def executable(folder: Path, code: str) -> bytes:
    """Returns only the pinned ARM binary, raising ValueError on mismatch."""
    _, name, archive_hash, member, size, binary_hash = RELEASES[code]
    path = folder / name
    if hashlib.sha256(path.read_bytes()).hexdigest() != archive_hash:
        raise ValueError("archive digest")
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            blob = archive.read(member)
    else:
        with tarfile.open(path, "r:gz") as archive:
            blob = archive.extractfile(member).read()
    if (len(blob) != size or not blob.startswith(b"\x7fELF\x01\x01")
            or blob[18:20] != b"\x28\x00"
            or hashlib.sha256(blob).hexdigest() != binary_hash):
        raise ValueError("unexpected executable")
    return blob


def _ssh(args, command):
    if not re.fullmatch(r"[A-Za-z0-9_.@:-]+", args.target):
        raise ValueError("invalid target")
    info = args.socket.stat()
    if not stat.S_ISSOCK(info.st_mode):
        raise ValueError("missing master")
    return [
        "ssh", "-F", "/dev/null", "-T", "-S", str(args.socket),
        "-o", "BatchMode=yes", "-o", "ProxyCommand=false",
        "-o", "StrictHostKeyChecking=yes", "--", args.target,
        shlex.join(command),
    ]


def _collect(args):
    code = args.code
    source = AGENT.read_bytes()
    binary = executable(args.packages, code) if code in RELEASES else b""
    pin = hashlib.sha256(binary).hexdigest()
    boot = ("import sys,linecache;"
            f"s=sys.stdin.buffer.read({len(source)}).decode();"
            "linecache.cache['<string>']=(len(s),None,"
            "s.splitlines(True),'<string>');exec(s)")
    command = ["python3", "-I", "-B", "-u", "-c", boot,
               args.stage, code, str(len(binary)), pin, str(args.round)]
    if args.stage != "probe":
        command = [
            "unshare", "--mount", "--pid", "--ipc", "--net", "--uts",
            "--fork", "--propagation", "private",
            *command,
        ]
    with args.output.open("x", encoding="utf-8") as out:
        with subprocess.Popen(
            _ssh(args, command), stdin=subprocess.PIPE, stdout=subprocess.PIPE
        ) as proc:
            try:
                proc.stdin.write(source)
                proc.stdin.write(binary)
                proc.stdin.flush()
                aborted = False
                for line in proc.stdout:
                    event = json.loads(line)
                    aborted |= "aborted" in event
                    print(json.dumps(event, separators=(",", ":")), file=out,
                          flush=True)
                    if not ("sample" in event or "request" in event):
                        print(args.stage, code, args.round, list(event),
                              flush=True)
                if proc.wait():
                    if not aborted:
                        print('{"aborted":"incomplete SSH session"}', file=out)
                    raise RuntimeError("incomplete device run")
            finally:
                proc.stdin.close()
                if proc.poll() is None:
                    proc.terminate()


SAMPLE = (
    "elapsedMs totalTicks idleTicks availableKiB swapFreeKiB zramReadSectors "
    "zramWriteSectors oemTicks oemRssKiB oemPssKiB gatewayTicks gatewayRssKiB "
    "gatewayPssKiB harnessTicks harnessRssKiB harnessPssKiB tmpfsKiB "
    "frequencyKHz temperatureMilliC processes frames outputFps "
    "inputFrames inputDrops inputFps jpegFrames"
).split()
REQUEST = (
    "case bytes status outcome firstMs elapsedMs replyBytes contentBytes "
    "stop done upstreamCount upstreamBytes upstreamStreams drainMs"
).split()
CODES = ("direct", "09", "19")


def _dist(data):
    values = sorted(x for x in data if x is not None)
    if not values:
        return {"count": 0}
    return dict(count=len(values), minimum=values[0],
                p50=values[math.ceil(len(values) * 0.50) - 1],
                p95=values[math.ceil(len(values) * 0.95) - 1],
                maximum=values[-1])


def _metrics(rows, ticks, interval):
    if any(len(row) != len(SAMPLE) for row in rows):
        raise ValueError("sample width")
    if len(rows) < 2:
        return dict(count=len(rows), valid=False)
    start, end = rows[0], rows[-1]
    dt = end[0] - start[0]
    if ticks <= 0 or dt <= 0:
        raise ValueError("sample time")
    missing = 0
    for a, b in zip(rows, rows[1:]):
        if b[0] <= a[0] or any(b[i] < a[i] for i in (1, 2, 5, 6, 7, 10, 13)):
            raise ValueError("discontinuous counters")
        missing += max(0, round((b[0] - a[0]) / interval) - 1)
    total = end[1] - start[1]
    if total <= 0:
        raise ValueError("missing CPU denominator")
    system = (1 - (end[2] - start[2]) / total) * 100
    result = dict(count=len(rows), durationMs=dt, missing=missing,
                  valid=not missing, systemBusyPct=round(system, 3),
                  zramReadSectors=end[5] - start[5],
                  zramWriteSectors=end[6] - start[6])
    for pos in (7, 10, 13):
        key = SAMPLE[pos].removesuffix("Ticks") + "CpuPct"
        result[key] = round((end[pos] - start[pos]) * 1e5 / ticks / dt, 3)
    for col in (3, 4, 8, 9, 11, 12, *range(14, len(SAMPLE))):
        result[SAMPLE[col]] = _dist(row[col] for row in rows)
    return result


def _requests(rows):
    counts = Counter(r[1] for r in rows)
    good = [r for r in rows if r[1] == "ok"]
    return dict(count=len(rows), outcomes=dict(counts),
                http=dict(Counter(str(r[0]) for r in rows)),
                firstMs=_dist(r[2] for r in good),
                totalMs=_dist(r[3] for r in good),
                observedMs=_dist(r[3] for r in rows),
                responseBytes=sum(r[4] for r in rows))


def _summarize_run(run):
    stage = run["stage"]
    stats = {k: run[k] for k in ("stage", "code", "round", "completed")}
    if "video" in run:
        stats["video"] = run["video"]
        stats["encoderState"] = run.get("encoderState")
    if "aborted" in run:
        stats["aborted"] = run["aborted"]
    launches = run.get("starts", [])
    if launches:
        stats["readyMs"] = _dist(launches)
        stats["exitMs"] = _dist(row[0] for row in run.get("stops", []))
        stats["exitCodes"] = dict(Counter(str(r[1]) for r in run["stops"]))
        if stage == "startup":
            for col in (11, 12, 16):
                stats[SAMPLE[col]] = _dist(
                    row[col] for w in run["windows"] for row in w["samples"])
    stats["windows"] = []
    for window in run["windows"]:
        item = {"section": window["section"]}
        if stage not in ("startup", "smoke"):
            period = 1000 if stage == "idle" else 500
            item["resources"] = _metrics(window["samples"], run["ticks"],
                                         period)
            item["resources"]["valid"] &= run["completed"]
            rows = window["samples"]
            for column in (20, 22, 23, 25):
                if len(rows) >= 2 and rows[-1][column] is not None:
                    item[SAMPLE[column] + "Delta"] = (
                        rows[-1][column] - rows[0][column])
            if stage == "idle":
                item["resources"]["valid"] &= (
                    item["resources"].get("durationMs", 0) >= 600000
                    and len(rows) == 601)
        requests = window.get("requests", [])
        if requests:
            item.update(_requests([r[2:10] for r in requests]))
            item["upstreamCount"] = sum(r[10] for r in requests)
            item["upstreamBytes"] = sum(r[11] for r in requests)
            item["upstreamStreams"] = sum(r[12] for r in requests)
            item["drainMs"] = _dist(r[13] for r in requests)
            item["cancelMs"] = _dist(
                round(r[5] - r[4], 3) for r in requests
                if r[3] == "cancelled" and r[4] is not None)
        if "parallel" in window:
            data = window["parallel"]
            item.update({k: v for k, v in data.items() if k != "requests"})
            if "contentMs" in data:
                item["meanGeneration"] = round(
                    data["contentMs"] / data["durationMs"], 3)
            item.update(_requests([row for lane in data["requests"]
                                   for row in lane]))
            item["completedPerSecond"] = round(
                item["outcomes"].get("ok", 0) * 1000 / data["durationMs"], 3)
        stats["windows"].append(item)
    if "libraries" in run:
        stats["libraries"] = []
        for lib in run["libraries"]:
            record = {k: v for k, v in lib.items() if k != "batches"}
            record["cases"] = []
            for n, length, pairs in lib.get("batches", []):
                duration = sum(p[0] for p in pairs)
                record["cases"].append(dict(
                    bytes=n, encodedBytes=length,
                    wallUs=_dist(p[0] for p in pairs),
                    cpuUs=_dist(p[1] for p in pairs),
                    mibPerSecond=round(n * len(pairs) * 1e6 / 2**20 / duration,
                                       3) if duration else None))
            stats["libraries"].append(record)
    return stats


def summarize(report: dict) -> dict:
    """Recomputes per-run statistics from raw rows or rejects malformed data."""
    if report["schemaVersion"] != 1:
        raise ValueError("schema version")
    for key, release in RELEASES.items():
        want = dict(zip(("version", "archive", "archiveSha256",
                         "elfBytes", "elfSha256"),
                        (*release[:3], *release[4:])))
        if report["artifacts"][key] != want:
            raise ValueError("release identity")
    if report.get("runs") and (
            report["sampleColumns"] != SAMPLE or
            report["requestColumns"] != REQUEST or
            report["parallelColumns"] != REQUEST[2:10]):
        raise ValueError("incompatible columns")
    summary = dict(runs=[])
    if "supplement" in report:
        summary["supplement"] = summarize(report["supplement"])
    if "calibration" in report:
        summary["calibration"] = _summarize_run(report["calibration"])
    if "preflight" in report:
        summary["snapshotMiB"] = {
            k: round(v / 1024, 2)
            for k, v in report["preflight"]["memoryKiB"].items()}
    for run in report["runs"]:
        if run["code"] not in CODES:
            raise ValueError("unknown run identity")
        if run["code"] in RELEASES:
            if run.get("binarySha256") != RELEASES[run["code"]][-1]:
                raise ValueError("unverified device executable")
        if run["completed"] and "aborted" in run:
            raise ValueError("conflicting termination markers")
        for window in run["windows"]:
            if any(len(row) != len(REQUEST)
                   for row in window.get("requests", [])):
                raise ValueError("unexpected request width")
            if "parallel" in window:
                data = window["parallel"]
                if (len(data["requests"]) != data["width"] or
                        any(len(row) != len(REQUEST[2:10])
                            for lane in data["requests"] for row in lane)):
                    raise ValueError("invalid parallel request data")
        summary["runs"].append(_summarize_run(run))
    summary["coverage"] = _coverage(report["runs"])
    summary["streams"] = _stream_summary(report["runs"])
    return summary


def _coverage(runs):
    counts = Counter((r["stage"], r["code"], r["round"])
                     for r in runs if r["completed"])
    return dict(missing=[k for k in _matrix() if k not in counts],
                repeated=[k for k, n in counts.items() if n > 1],
                interrupted=sum(not r["completed"] for r in runs))


def _stream_summary(runs):
    """Pool only matched rounds and keep client counts distinct from POSTs."""
    groups = {}
    for run in runs:
        if run["stage"] != "streams" or not run["completed"]:
            continue
        for item in run["windows"]:
            if "parallel" not in item:
                continue
            key = run["code"], item["parallel"]["width"]
            groups.setdefault(key, []).append((run, item))
    results = []
    for (code, width), entries in sorted(groups.items()):
        rounds = sorted(run["round"] for run, _ in entries)
        if rounds != [1, 2, 3]:
            continue
        conditions = {(tuple(run["video"]), run["encoderState"])
                      for run, _ in entries}
        if len(conditions) != 1:
            raise ValueError("mixed video load")
        records = [w["parallel"] for _, w in entries]
        if any("contentMs" not in p for p in records):
            continue
        rows = [r for p in records for lane in p["requests"] for r in lane]
        stats = _requests(rows)
        total_ms = sum(p["durationMs"] for p in records)
        res = [_metrics(w["samples"], run["ticks"], 500) for run, w in entries]
        if not all(m["valid"] for m in res):
            continue
        stats.update(
            code=code, width=width,
            completedPerSecond=round(
                stats["outcomes"].get("ok", 0) * 1000 / total_ms, 3),
            upPeak=max(p["upPeak"] for p in records),
            contentPeak=max(p["contentPeak"] for p in records),
            meanGeneration=round(
                sum(p["contentMs"] for p in records) / total_ms, 3),
            upCount=sum(p["upCount"] for p in records),
            minimumAvailableKiB=min(m["availableKiB"]["minimum"] for m in res),
            peakPssKiB=max(m["gatewayPssKiB"]["maximum"] for m in res),
            peakRssKiB=max(m["gatewayRssKiB"]["maximum"] for m in res),
            medianCpuPct=_dist(m["gatewayCpuPct"] for m in res)["p50"],
        )
        results.append(stats)
    return results


def _read_run(path):
    run = dict(windows=[], starts=[], stops=[], completed=False)
    window = None
    for line in path.read_text().splitlines():
        event = json.loads(line)
        if "run" in event:
            run.update(event["run"])
        elif "section" in event:
            window = dict(section=event["section"], samples=[])
            run["windows"].append(window)
        elif "readyMs" in event:
            run["starts"].append(event["readyMs"])
        elif "stop" in event:
            run["stops"].append(event["stop"])
        elif "library" in event:
            run.setdefault("libraries", []).append(event["library"])
        elif "sample" in event or "request" in event:
            if window is None:
                window = dict(section=[run["stage"], 0], samples=[])
                run["windows"].append(window)
            if "sample" in event:
                if len(event["sample"]) == 22 and run["video"] == [0, 0, 0]:
                    event["sample"].extend([None] * 4)
                window["samples"].append(event["sample"])
            else:
                window.setdefault("requests", []).append(event["request"])
        elif "parallel" in event:
            window.update(event)
        else:
            run.update(event)
    # Keep counter changes, not accumulated work since the last device boot.
    for win in run["windows"]:
        if not win["samples"]:
            continue
        first = win["samples"][0].copy()
        for row in win["samples"]:
            for col in (1, 2, 5, 6, 7, 10, 13):
                row[col] -= first[col]
    return run


def _matrix():
    for code in CODES:
        yield "smoke", code, 1
    for i in range(3):
        for code in CODES[i:] + CODES[:i]:
            yield "idle", code, i + 1
    yield "libraries", "direct", 1
    for code in RELEASES:
        yield "startup", code, 1
    for code in CODES:
        yield "requests", code, 1
    for i in range(3):
        for code in CODES[i:] + CODES[:i]:
            yield "streams", code, i + 1


def _pack(folder, output):
    report = dict(schemaVersion=1, sampleColumns=SAMPLE, requestColumns=REQUEST,
                  parallelColumns=REQUEST[2:10], artifacts={}, runs=[])
    for code, release in RELEASES.items():
        report["artifacts"][code] = dict(
            version=release[0], archive=release[1], archiveSha256=release[2],
            elfBytes=release[4], elfSha256=release[5])
    for path in sorted(folder.glob("*.jsonl")):
        row = _read_run(path)
        if "system" in row:
            for change in row.get("simulation", {}).get("changes", []):
                # Keep public Debian version components separate from dates.
                change[2:] = [s.split(".") if s else [] for s in change[2:]]
            for key in ("starts", "stops", "completed", "windows"):
                row.pop(key)
            report.setdefault("probes", []).append(row)
        elif "stage" in row:
            report["runs"].append(row)
        else:
            raise ValueError("missing run header")
    if not report["runs"]:
        raise ValueError("no measured runs")
    summarize(report)
    with output.open("x") as file:
        json.dump(report, file, ensure_ascii=False, separators=(",", ":"))
        file.write("\n")


def _suite(args):
    folder = args.output
    folder.mkdir(mode=0o700)
    for code in RELEASES:
        executable(args.packages, code)
    args.code, args.stage = "direct", "probe"
    args.output = folder / "00-before.jsonl"
    _collect(args)
    before = _read_run(args.output)["system"]
    if (before["architecture"] != "armhf" or before["bits"] != 32 or
            before["machine"] != "armv7l"):
        raise RuntimeError("release architecture mismatch")
    expected = before["video"]
    if args.no_signal:
        if expected != [0, 0, 0] or before["encoder"][2] != 0:
            raise RuntimeError("expected a disconnected HDMI source")
    elif args.hdmi_input:
        if not all(expected) or before["encoder"][2] != 0:
            raise RuntimeError("expected HDMI input without H.264 output")
    elif not all(expected[:2]) or not before["encoder"][2]:
        raise RuntimeError("no active video, verify the video source")
    try:
        for i, (stage, code, number) in enumerate(_matrix(), 1):
            args.stage, args.code, args.round = stage, code, number
            args.output = folder / f"{i:02}-{stage}-{code}-{number}.jsonl"
            _collect(args)
            run = _read_run(args.output)
            if (not run["completed"] or run["video"] != expected
                    or run["codec"] != before["codec"]
                    or run["encoderState"] != before["encoder"][0]):
                raise RuntimeError("incomplete or changed video conditions")
            if stage == "smoke":
                requests = run["windows"][0]["requests"]
                if len(requests) != 3 or any(r[3] != "ok" for r in requests):
                    raise RuntimeError("gateway smoke test failed")
    finally:
        args.stage, args.code = "probe", "direct"
        args.output = folder / "99-after.jsonl"
        _collect(args)
        after = _read_run(args.output)["system"]
        fields = ("services", "appPaths", "testListeners",
                  "testMounts", "workers", "video")
        if any(before[key] != after[key] for key in fields):
            raise RuntimeError("inspect post-test differences")


def _chart_values(rows):
    data = []
    for i in range(0, 600, 10):
        bucket = rows[i:i + 11]
        a, b = bucket[0], bucket[-1]
        idle = (b[2] - a[2]) / (b[1] - a[1])
        data.append((min(r[3] for r in bucket) / 1024,
                     100 * (1 - idle),
                     max(r[12] for r in bucket) / 1024))
    return data


def idle_chart(report: dict) -> str:
    """Draws the nine measured idle windows or raises for missing samples."""
    codes = {"direct": ("#526477", "无网关"),
             "09": ("#006d73", "09"),
             "19": ("#ae510f", "19")}
    measurements = {}
    for run in report["runs"]:
        if run["stage"] != "idle" or not run["completed"]:
            continue
        rows = run["windows"][0]["samples"]
        key = run["round"], run["code"]
        if (len(rows) != 601 or not _metrics(rows, run["ticks"], 1000)["valid"]
                or rows[-1][0] - rows[0][0] < 600000 or key in measurements):
            raise ValueError("idle window")
        measurements[key] = _chart_values(rows)
    order = [(r, code) for stage, code, r in _matrix() if stage == "idle"]
    if set(measurements) != set(order):
        raise ValueError("incomplete series")
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1150 620" '
        'width="1150" height="620" role="img" aria-labelledby="title desc">',
        '<title id="title">三轮空闲资源对照</title>',
        '<desc id="desc">每栏十分钟，分段显示最低可用内存、整机忙时占比和'
        '网关进程树峰值 PSS。无网关、09 和 19 轮换测试。</desc>',
        '<rect width="1150" height="620" rx="12" fill="#f7fafc"/>',
        '<g font-family="Noto Sans CJK SC, sans-serif" fill="#183247">',
        '<text x="32" y="40" font-size="23" font-weight="bold">'
        '网关空闲时的设备资源</text>',
        '<text x="32" y="69" font-size="15">每栏 600 秒，'
        '每点汇总 10 秒。不同窗口互不连接。</text>',
    ]

    def label(x, y, text, color="#445c70", anchor="middle"):
        svg.append(
            f'<text x="{x}" y="{y}" fill="{color}" font-size="15" '
            f'text-anchor="{anchor}">{text}</text>')

    label(725, 40, "09   Inference Gateway", codes["09"][0])
    label(954, 40, "19   OpenCode Router", codes["19"][0])
    for index, (_, code) in enumerate(order):
        x = 99 + index * 114
        color, name = codes[code]
        label(x + 53, 104, name, color)
        svg.append(f'<rect x="{x}" y="114" width="106" height="446" '
                   f'fill="{color}" fill-opacity="0.045"/>')
    for i in range(3):
        label(266 + i * 342, 595, f"第 {i+1} 轮")
    for metric, title in enumerate(("可用内存最低值 · MiB", "整机忙时占比 · %",
                                    "网关 PSS 峰值 · MiB")):
        y = 148 + 152 * metric
        values = [point[metric] for group in measurements.values()
                  for point in group]
        low = math.floor((min(values) - 1) / 10) * 10 if metric == 0 else 0
        high = math.ceil((max(values) + 1) / 10) * 10
        label(30, y - 12, title, anchor="start")
        for k in range(3):
            level = y + 50 * k
            label(82, level + 5, f"{high - (high-low)*k/2:g}", anchor="end")
            svg.append(f'<path d="M99 {level}H1117" stroke="#cdd9e1"/>')
        for i, key in enumerate(order):
            points = []
            for j, point in enumerate(measurements[key]):
                x = 99 + i * 114 + 106 * j / 59
                value = y + 100 * (high - point[metric]) / (high - low)
                points.append(f"{x:.1f},{value:.1f}")
            color = codes[key[1]][0]
            svg.append(f'<polyline points="{" ".join(points)}" fill="none" '
                       f'stroke="{color}" stroke-width="2" '
                       'stroke-linejoin="round"/>')
    svg.append("</g></svg>")
    return "\n".join(svg) + "\n"


def main() -> None:
    """Parses collection or replay arguments and runs the requested task."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=[
        "probe", "smoke", "idle", "requests", "startup", "libraries",
        "streams", "suite", "pack", "replay",
    ])
    parser.add_argument("--code", choices=CODES, default="direct")
    parser.add_argument("--round", type=int, default=1)
    parser.add_argument("--packages", type=Path, default=Path("."))
    parser.add_argument("--socket", type=Path)
    parser.add_argument("--target")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--chart", type=Path)
    parser.add_argument("--video-confirmed", action="store_true")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--no-signal", action="store_true",
                        help="require the separate HDMI-disconnected case")
    source.add_argument("--hdmi-input", action="store_true",
                        help="require HDMI input but no main encoder output")
    args = parser.parse_args()
    if args.stage == "replay":
        report = json.loads(args.output.read_bytes())
        print(json.dumps(summarize(report), ensure_ascii=False, indent=2))
        if args.chart:
            chart = idle_chart(report)
            with args.chart.open("x") as file:
                file.write(chart)
        return
    if args.stage == "pack":
        if not args.input:
            parser.error("pack requires --input")
        _pack(args.input, args.output)
        return
    if not args.target or not args.socket:
        parser.error("live measurements need --target and --socket")
    if args.stage == "suite":
        if not args.video_confirmed:
            parser.error("confirm a stable OEM video session first")
        _suite(args)
    elif args.stage in ("probe", "libraries") and args.code != "direct":
        parser.error("do not send a gateway for this stage")
    elif args.stage == "startup" and args.code == "direct":
        parser.error("select a gateway for startup")
    else:
        _collect(args)


if __name__ == "__main__":
    main()
