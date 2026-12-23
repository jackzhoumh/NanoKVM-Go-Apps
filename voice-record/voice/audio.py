"""Channel-preserving resampling, bounded playout and native audio codecs."""

from __future__ import annotations

import array
import io
from fractions import Fraction

import audioop
import av

from . import routing

FORMATS = routing.FORMATS
MODES = routing.MODES
DEFAULTS = routing.DEFAULTS
MINUTES = routing.MINUTES
settings = routing.settings
RATE = routing.CAPTURE_RATE
SAMPLES = 960
TICK = SAMPLES / RATE
BUFFER_FRAMES = 100  # Two seconds of capture, independent of output rate.
TIME_BASE = Fraction(1, RATE)
SILENCE = bytes(SAMPLES * 2)


def _frame(
    data: bytes,
    position: int,
    layout: str = "mono",
    rate: int = RATE,
    width: int = 1,
) -> av.AudioFrame:
    if layout == "stereo":
        width = 2
    samples, extra = divmod(len(data), width * 2)
    if not samples or extra:
        raise ValueError("PCM width")
    frame = av.AudioFrame("s16", layout, samples)
    frame.sample_rate = rate
    frame.time_base = TIME_BASE if rate == RATE else Fraction(1, rate)
    frame.pts = position
    frame.planes[0].update(data)
    return frame


class Playback:
    """Reblocks decoded Opus samples without running a rate converter."""

    def __init__(self) -> None:
        self.width = 0
        self.next_pts = 0
        self.pending = b""

    def convert(self, frame: av.AudioFrame):
        """Yields (sample PTS, packed PCM). Rejects non-Opus PCM contracts."""
        width = len(frame.layout.channels)
        if (
            width not in (1, 2)
            or frame.sample_rate != RATE
            or frame.format.name != "s16"
            or frame.samples <= 0
        ):
            raise ValueError("playback PCM")
        pts = self.next_pts
        base = frame.time_base
        if frame.pts is not None and base:
            pts = (
                frame.pts
                if base == TIME_BASE
                else round(frame.pts * base * RATE)
            )
        if self.width != width or self.next_pts != pts:
            self.pending = b""
        self.width = width
        self.next_pts = pts + frame.samples
        size = width * len(SILENCE)
        raw = bytes(memoryview(frame.planes[0])[: frame.samples * 2 * width])
        if not self.pending and len(raw) == size:
            yield pts, raw
            return
        pts -= len(self.pending) // (width * 2)
        raw = self.pending + raw
        end = len(raw) // size * size
        self.pending = raw[end:]
        for offset in range(0, end, size):
            yield pts, raw[offset : offset + size]
            pts += SAMPLES


def split(data: bytes) -> tuple[bytes, ...]:
    """Separates one or two interleaved channels without changing samples."""
    if len(data) == len(SILENCE):
        return (data,)
    if len(data) != len(SILENCE) * 2:
        raise ValueError("PCM size")
    packed = array.array("h", data)
    return packed[slice(0, None, 2)].tobytes(), packed[
        slice(1, None, 2)
    ].tobytes()


def interleave(*channels: bytes) -> bytes:
    """Packs ordered mono channels without per-sample Python loops."""
    if len(channels) == 1:
        return channels[0]
    count = len(channels)
    output = array.array("h", [0]) * (count * SAMPLES)
    for offset, block in enumerate(channels):
        output[slice(offset, None, count)] = array.array("h", block)
    return output.tobytes()


class Track:
    """Maps one source clock onto a bounded monotonic playout buffer."""

    def __init__(self) -> None:
        self.frames = {}
        self.reset()

    def reset(self) -> None:
        """Accepts a new sender epoch without shifting the recording clock."""
        self.offset = self.previous = None
        self.last = -1
        self.drift = 0.0
        self.latest = None
        self._levels = None
        self.width = 0

    def feed(self, index: int, data: bytes, now: int, cursor: int) -> None:
        """Buffers an indexed frame, bounding skew, late frames and backlog."""
        if len(data) not in (len(SILENCE), 2 * len(SILENCE)):
            raise ValueError("invalid block")
        if self.previous is not None and index <= self.previous:
            return
        if self.offset is None or abs(index + self.offset - now) > 20:
            self.offset = now - index
            self.drift = 0
        target = index + self.offset
        self.drift += (now - target - self.drift) / 100
        if abs(self.drift) >= 2:
            shift = 1 if self.drift > 0 else -1
            self.offset += shift
            self.drift -= shift
            target += shift
        self.previous = index
        if cursor <= target < cursor + BUFFER_FRAMES:
            self.frames[target] = data
            self.last = now

    def take(self, slot: int) -> bytes | None:
        """Retains one immutable block for meter readers."""
        self.latest = self.frames.pop(slot, None)
        self._levels = None
        if self.latest is not None:
            self.width = len(self.latest) // len(SILENCE)
        return self.latest

    @property
    def levels(self) -> list[int]:
        """Calculates independent channel peaks once per displayed block."""
        if self.latest is None:
            return []
        if self._levels is None:
            self._levels = [
                min(100, audioop.max(pcm, 2) * 100 // 32767)
                for pcm in split(self.latest)
            ]
        return self._levels


class Mixer:
    """Uses native FFmpeg equal-weight mixing separately per channel."""

    def __init__(self, count: int = 2, layout: str = "mono") -> None:
        self.layout = layout
        graph = av.filter.Graph()
        self.graph = graph
        self.sources = [
            graph.add_abuffer(
                sample_rate=RATE,
                format="s16",
                layout=layout,
                time_base=TIME_BASE,
            )
            for _ in range(count)
        ]
        mix = graph.add("amix", f"inputs={count}:normalize=1")
        for i, src in enumerate(self.sources):
            src.link_to(mix, 0, i)
        fmt = graph.add("aformat", "sample_fmts=s16:channel_layouts=" + layout)
        self.sink = graph.add("abuffersink")
        mix.link_to(fmt)
        fmt.link_to(self.sink)
        graph.configure()
        self.position = 0

    def combine(self, *blocks: bytes) -> bytes:
        """Averages synchronized blocks of the configured width."""
        for src, data in zip(self.sources, blocks, strict=True):
            src.push(_frame(data, self.position, self.layout))
        self.position += SAMPLES
        return bytes(memoryview(self.sink.pull().planes[0])[: len(blocks[0])])


def adaptation(source: dict, actual: int) -> str:
    """Marks width conversions without inferring hardware from identical PCM."""
    if not actual or actual == source["width"]:
        return ""
    return "duplicate" if actual == 1 else "downmix"


class Router:
    """Prepares each unique ordered channel group once per recording tick."""

    def __init__(self, plan: dict, mix: bool):
        sources = plan["sources"]
        self.routes = []
        self.groups = {tuple(item["channels"]) for item in plan["outputs"]}
        self.scratch = {
            keys: array.array("h", [0]) * (len(keys) * SAMPLES)
            for keys in self.groups
            if len(keys) > 1
        }
        for src in sources:
            name = src["id"]
            keys = (name,) if src["width"] == 1 else (name + ".L", name + ".R")
            order = tuple(src["channels"])
            direct = (
                len(keys) == 2
                and order == keys
                and (mix or keys in self.groups)
            )
            needs_planes = not direct or any(
                keys[0] in group and keys != group for group in self.groups
            )
            self.routes.append((name, keys, order, direct, needs_planes))
        self.mixer = Mixer(len(sources), "stereo") if mix else None
        self.fold = None

    def map(self, inputs: dict) -> dict[tuple, bytes]:
        """Packs the locked output map, reusing unmodified source pairs."""
        planes = {}
        packed = {}
        mix = []
        for name, keys, order, direct, needs_planes in self.routes:
            block = inputs.get(name)
            if block is None:
                block = SILENCE * len(keys)
            if direct and len(block) == 2 * len(SILENCE):
                if self.mixer:
                    mix.append(block)
                    continue
                packed[keys] = block
                if not needs_planes:
                    continue
            channels = split(block)
            if len(channels) == 2 and len(keys) == 1:
                if not self.fold:
                    self.fold = Mixer()
                channels = (self.fold.combine(*channels),)
            if len(channels) == 1 and len(keys) == 2:
                channels *= 2
            planes.update(zip(keys, channels, strict=True))
            if self.mixer:
                mix.append(interleave(planes[order[0]], planes[order[-1]]))
        if self.mixer:
            return {("mix.L", "mix.R"): self.mixer.combine(*mix)}
        for keys in self.groups:
            if keys in packed:
                continue
            if len(keys) == 1:
                packed[keys] = planes[keys[0]]
                continue
            buf = self.scratch[keys]
            for i, key in enumerate(keys):
                buf[i :: len(keys)] = array.array("h", planes[key])
            packed[keys] = buf.tobytes()
        return packed


class RateConverter:
    """One streaming S16 converter per distinct output group and segment."""

    def __init__(self, layout: str, width: int, rate: int) -> None:
        self.layout = layout
        self.width = width
        self.rate = rate
        self.position = 0
        self.emitted = 0
        self.converter = av.AudioResampler(
            format="s16", layout=layout, rate=rate
        )

    def convert(self, data: bytes | None) -> bytes:
        """Converts a block or drains delayed samples on None."""
        frame = None
        if data is not None:
            frame = _frame(data, self.position, self.layout, width=self.width)
            self.position += frame.samples
        output = b"".join(
            bytes(memoryview(block.planes[0])[: block.samples * self.width * 2])
            for block in self.converter.resample(frame)
        )
        self.emitted += len(output) // (2 * self.width)
        if data is None and self.emitted != self.position * self.rate // RATE:
            raise ValueError("resampler length")
        return output


class Encoder:
    """A single streaming muxer. The caller owns its seekable file."""

    def __init__(
        self, output: io.IOBase, fmt: str, layout: str, rate: int = RATE
    ) -> None:
        mux, codec, _ = FORMATS[fmt]
        self.layout = layout
        self.rate = rate
        self.width = len(av.AudioLayout(layout).channels)
        config = routing.encoding(fmt, self.width, rate)
        options = {}
        if fmt in ("m4a", "alac"):
            options = {
                "movflags": "+empty_moov+default_base_moof",
                "frag_duration": "2000000",
            }
        self.output = output
        self.container = av.open(output, "w", format=mux, options=options)
        try:
            self.stream = self.container.add_stream(codec, rate=rate)
            ctx = self.stream.codec_context
            ctx.layout = layout
            ctx.thread_count = 1
            ctx.format = config["sampleFormat"]
            ctx.options = config["codecOptions"]
            if config["bitRate"] and not codec.startswith("pcm_"):
                ctx.bit_rate = config["bitRate"]
            ctx.open()
            if (
                ctx.options
                or ctx.sample_rate != rate
                or ctx.format.name != config["sampleFormat"]
                or (codec == "aac" and ctx.profile != "LC")
            ):
                raise ValueError("encoder settings")
            self.frame_size = ctx.frame_size
            self.samples = 0
        except Exception:
            self.container.close()
            raise

    def write(self, data: bytes) -> None:
        """Writes packed output-rate data and counts actual samples."""
        if not data:
            return
        frame = _frame(data, self.samples, self.layout, self.rate, self.width)
        for packet in self.stream.encode(frame):
            self.container.mux(packet)
        self.samples += frame.samples

    def finish(self) -> None:
        """Flushes codec delay and finalizes the container."""
        try:
            for packet in self.stream.encode(None):
                self.container.mux(packet)
        finally:
            self.container.close()
