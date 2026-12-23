"""Recording settings, deterministic channel maps and per-container fallback."""

from __future__ import annotations

import re
from copy import deepcopy

EVENT_PAGE = re.compile(r"events-[0-9]{8}\.json")
TAKE_ID = re.compile(r"[0-9a-f]{16}")
AUDIO_FILE = re.compile(
    r"\d{6}-(?:mix|stereo|speaker|mic|ch01-0[3-8]|mic[123](?:-mic[123])?)"
    r"(?:-aac|-alac)?\.(?:wav|flac|mp3|opus|m4a|aac|aiff|wv|caf)"
)

FORMATS = {
    "m4a": ("ipod", "aac", "m4a"),
    "wav": ("wav", "pcm_s16le", "wav"),
    "flac": ("flac", "flac", "flac"),
    "mp3": ("mp3", "libmp3lame", "mp3"),
    "opus": ("opus", "libopus", "opus"),
    "aac": ("adts", "aac", "aac"),
    "alac": ("ipod", "alac", "m4a"),
    "aiff": ("aiff", "pcm_s16be", "aiff"),
    "wv": ("wv", "wavpack", "wv"),
    "caf": ("caf", "pcm_s16le", "caf"),
}
BASE = ("wav", "flac", "mp3", "opus")
CAPTURE_RATE = 48000
RATES = (8000, 12000, 16000, 22050, 24000, 32000, 44100, 48000)
OPUS_RATES = (8000, 12000, 16000, 24000, 48000)
AAC_OPTIONS = {"profile": "aac_low", "aac_coder": "fast"}
CODECS = {
    "m4a": ("fltp", AAC_OPTIONS),
    "aac": ("fltp", AAC_OPTIONS),
    "wav": ("s16", {}),
    "aiff": ("s16", {}),
    "caf": ("s16", {}),
    "flac": ("s16", {"compression_level": "5"}),
    "mp3": ("s16p", {"abr": "0", "joint_stereo": "1", "reservoir": "1"}),
    "opus": (
        "s16",
        {
            "application": "audio",
            "frame_duration": "20",
            "vbr": "on",
            "compression_level": "10",
            "mapping_family": "-1",
            "fec": "0",
            "packet_loss": "0",
        },
    ),
    "alac": (
        "s16p",
        {
            "compression_level": "2",
            "min_prediction_order": "4",
            "max_prediction_order": "6",
        },
    ),
    "wv": ("s16p", {"joint_stereo": "-1", "optimize_mono": "0"}),
}
MODES = ("stereo", "mix", "dual")
MINUTES = (0, 10, 30, 60)
SLOTS = ("mic1", "mic2", "mic3")
DEFAULTS = {
    "format": "m4a",
    "secondary": "",
    "mode": "stereo",
    "minutes": 30,
    "sampleRateHz": 0,
    "speakerSwap": False,
    "mics": [{"id": "mic1", "channels": 0, "swap": False}],
}


def product_file(name: str) -> bool:
    """Checks known take files without requiring any installed codec."""
    return bool(
        name == "index.json"
        or EVENT_PAGE.fullmatch(name)
        or AUDIO_FILE.fullmatch(name.removesuffix(".partial"))
    )


def layout_limit(options: dict, fmt: str) -> int:
    """Bound startup tests by all possible widths, including mic rejoin."""
    if options["mode"] != "stereo" or fmt == "mp3":
        return 2
    return 2 + sum(1 if mic["channels"] == 1 else 2 for mic in options["mics"])


def rates(options: dict) -> tuple[int, ...]:
    """Returns the shared manual rate candidates for the selected formats."""
    if "opus" in (options["format"], options.get("secondary")):
        return OPUS_RATES
    return RATES


def settings(value: dict) -> dict:
    """Normalizes legacy settings and rejects ambiguous channel assignments."""
    if (
        not isinstance(value, dict)
        or not {"format", "mode", "minutes"} <= value.keys()
    ):
        raise ValueError("settings")
    cfg = DEFAULTS | value
    if (
        cfg.keys() != DEFAULTS.keys()
        or cfg["format"] not in FORMATS
        or cfg["secondary"] not in ("", *FORMATS)
        or cfg["format"] == cfg["secondary"]
        or cfg["mode"] not in MODES
        or type(cfg["minutes"]) is not int
        or cfg["minutes"] not in MINUTES
        or type(cfg["sampleRateHz"]) is not int
        or cfg["sampleRateHz"] not in (0, *rates(cfg))
        or type(cfg["speakerSwap"]) is not bool
        or not isinstance(cfg["mics"], list)
        or not 1 <= len(cfg["mics"]) <= 3
    ):
        raise ValueError("invalid settings")
    seen = set()
    for source in cfg["mics"]:
        if (
            not isinstance(source, dict)
            or set(source) != {"id", "channels", "swap"}
            or source["id"] not in SLOTS
            or source["id"] in seen
            or type(source["channels"]) is not int
            or source["channels"] not in (0, 1, 2)
            or type(source["swap"]) is not bool
        ):
            raise ValueError("microphone")
        seen.add(source["id"])
    return deepcopy(cfg)


RUN_DEFAULTS = {
    "autoStartEnabled": False,
    "backgroundEnabled": True,
    "runRevision": 0,
}


def preferences(value: dict) -> tuple[dict, dict]:
    """Validates legacy audio-only and current settings without media imports."""
    if not isinstance(value, dict):
        raise ValueError("settings")
    audio = value.copy()
    run = {
        key: audio.pop(key, default) for key, default in RUN_DEFAULTS.items()
    }
    if (
        type(run["autoStartEnabled"]) is not bool
        or type(run["backgroundEnabled"]) is not bool
        or type(run["runRevision"]) is not int
        or not 0 <= run["runRevision"] < 2**53
    ):
        raise ValueError("invalid preferences")
    return settings(audio), run


def bitrate(fmt: str, count: int, rate: int = CAPTURE_RATE) -> int:
    """Returns configured bits/s or zero for lossless streams."""
    if fmt in ("m4a", "aac"):
        return min(64000 * max(2, count), 6 * rate * count)
    if fmt == "mp3":
        return 64000 if rate < 16000 else 128000
    if fmt == "opus":
        return 32000 * max(2, count)
    return 0


def encoding(fmt: str, count: int, rate: int) -> dict:
    """Returns internal encoder parameters for one physical file."""
    sample_format, options = CODECS[fmt]
    bps = bitrate(fmt, count, rate)
    if fmt in ("wav", "aiff", "caf"):
        bps = rate * 16 * count
    return {
        "encoder": FORMATS[fmt][1],
        "sampleFormat": sample_format,
        "codecOptions": dict(options),
        "bitRate": bps,
        "sampleRateHz": rate,
        "decodedSampleRateHz": CAPTURE_RATE if fmt == "opus" else rate,
    }


def _pairs(sources: list[dict]) -> list[list[dict]]:
    result = []
    for src in sources:
        if (
            result
            and src["width"] == 1
            and len(result[-1]) == 1
            and result[-1][0]["width"] == 1
        ):
            result[-1].append(src)
        else:
            result.append([src])
    return result


def _groups(mode: str, sources: list[dict], count: int, supported: dict):
    if mode == "mix":
        return [("mix", ["mix.L", "mix.R"])]
    if mode == "stereo" and count in supported:
        return [
            (f"ch01-{count:02}", [ch for s in sources for ch in s["channels"]])
        ]
    groups = _pairs(sources) if mode == "stereo" else [[s] for s in sources]
    return [
        (
            "-".join(s["id"] for s in group),
            [ch for s in group for ch in s["channels"]],
        )
        for group in groups
    ]


def plan(options: dict, inputs: dict, profiles: dict) -> dict:
    """Builds a self-contained routing snapshot shared by both UIs and disk."""
    sources = []
    count = 0
    for entry in [
        {"id": "speaker", "swap": options["speakerSwap"]},
        *options["mics"],
    ]:
        name = entry["id"]
        width = (
            2
            if (
                name == "speaker"
                or inputs.get(name, 0) >= 2
                and entry["channels"] != 1
            )
            else 1
        )
        labels = [name] if width == 1 else [name + ".L", name + ".R"]
        if entry["swap"]:
            labels.reverse()
        sources.append(
            {"id": name, "width": width, "first": count + 1, "channels": labels}
        )
        count += width
    files = []
    rate = options.get("sampleRateHz") or CAPTURE_RATE
    bits_per_second = 0
    missing = []
    estimated = False
    for fmt in (options["format"], options["secondary"]):
        if not fmt:
            continue
        available = profiles.get(fmt, {})
        if not {1, 2} <= available.keys():
            missing.append(fmt)
            continue
        for role, channels in _groups(
            options["mode"], sources, count, available
        ):
            n = len(channels)
            suffix = {"m4a": "-aac", "alac": "-alac"}.get(fmt, "")
            cap = available[n]
            if isinstance(cap, str):
                cap = {"layout": cap, "frameSize": 0}
            info = {
                "format": fmt,
                "channels": channels,
                "layout": cap["layout"],
                "frameSize": cap["frameSize"],
                "leaf": f"{role}{suffix}.{FORMATS[fmt][2]}",
                **encoding(fmt, n, rate),
            }
            files.append(info)
            bits_per_second += info["bitRate"] or rate * 16 * n
            estimated |= fmt in ("alac", "flac", "wv")
    return {
        "sources": sources,
        "channelCount": count,
        "outputs": files,
        "captureRateHz": CAPTURE_RATE,
        "sampleRateHz": rate,
        "resampling": rate != CAPTURE_RATE,
        "bytesPerHour": bits_per_second * 450,
        "estimated": estimated,
        "unavailable": missing,
    }
