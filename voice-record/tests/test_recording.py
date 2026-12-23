"""Signal-level checks, including codec delay, gaps and rollovers."""

import math
import secrets
import shutil
import tempfile
import unittest
from array import array
from pathlib import Path
from unittest import mock

import av

from voice import audio, library, probe, routing


def tone(frequency: int) -> bytes:
    """Generates one PCM frame with an integral number of cycles."""
    return array(
        "h",
        [
            round(12000 * math.sin(2 * math.pi * frequency * i / audio.RATE))
            for i in range(audio.SAMPLES)
        ],
    ).tobytes()


def decode(path: Path, count: int) -> list:
    """Reads the real decoded layout, without downmixing or reordering it."""
    samples = array("h")
    with av.open(str(path)) as stream:
        converter = None
        for frame in stream.decode(audio=0):
            assert frame.sample_rate == audio.RATE
            assert len(frame.layout.channels) == count
            if converter is None:
                converter = av.AudioResampler(
                    format="s16", layout=frame.layout, rate=audio.RATE
                )
            for block in converter.resample(frame):
                samples.frombytes(
                    bytes(block.planes[0])[: block.samples * count * 2]
                )
    return [samples[i::count] for i in range(count)]


def energy(channel, frequency):
    """Measures one frequency component away from priming and padding."""
    phase = 2 * math.pi * frequency / audio.RATE
    samples = channel[4800:9600]
    real = sum(v * math.cos(phase * i) for i, v in enumerate(samples))
    imag = sum(v * math.sin(phase * i) for i, v in enumerate(samples))
    return math.hypot(real, imag) / len(samples)


class RecordingTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = library.Library(Path(temp.name))
        self.left = tone(400)
        self.right = tone(900)

    def new(self, fmt="wav", mode="mix"):
        return library.Take(
            self.store,
            secrets.token_hex(8),
            {"format": fmt, "mode": mode, "minutes": 0},
        )

    def test_all_outputs_and_speaker_separation(self):
        formats = probe.profiles()
        self.assertTrue(set(routing.BASE) <= formats.keys())
        for fmt in formats:
            for mode in audio.MODES:
                with self.subTest(fmt=fmt, mode=mode):
                    take = self.new(fmt, mode)
                    for _ in range(30):
                        take.append(
                            audio.interleave(self.left, self.right), tone(1200)
                        )
                    take.finish()
                    files = self.store.files(take.meta["id"])
                    self.assertEqual(len(files), len(take.plan["outputs"]))
                    channels = []
                    for path, item in zip(
                        files, take.meta["files"], strict=True
                    ):
                        self.assertEqual(
                            path.suffix, "." + routing.FORMATS[fmt][2]
                        )
                        channels.extend(decode(path, len(item["channels"])))
                    self.assertEqual(len(channels), 2 if mode == "mix" else 3)
                    for pcm in channels:
                        self.assertLessEqual(abs(len(pcm) - 30 * 960), 2048)
                    self.assertGreater(energy(channels[0], 400), 900)
                    self.assertGreater(energy(channels[1], 900), 900)
                    self.assertLess(energy(channels[0], 900), 500)
                    self.assertLess(energy(channels[1], 400), 500)
                    if mode == "mix":
                        for pcm in channels:
                            self.assertGreater(energy(pcm, 1200), 900)
                    else:
                        self.assertGreater(energy(channels[2], 1200), 900)
                        self.assertLess(energy(channels[2], 400), 500)

    def test_missing_silence_and_continuous_rollover(self):
        take = self.new(mode="stereo")
        take.segment_ticks = 4
        for i in range(11):
            take.append(self.left, None if 3 <= i < 7 else audio.SILENCE)
        take.finish()
        self.assertEqual(
            take.meta["gaps"], [{"channel": "mic1", "from": 3, "to": 7}]
        )
        self.assertEqual([x["to"] for x in take.meta["files"]], [4, 8, 11])
        self.assertEqual(take.meta["inputs"][0]["conversion"], "duplicate")
        result = [decode(f, 3) for f in self.store.files(take.meta["id"])]
        for ch in range(2):
            self.assertEqual(
                b"".join(x[ch].tobytes() for x in result), self.left * 11
            )
        self.assertFalse(any(v for group in result for v in group[2]))

    def test_safety_capacity_limit(self):
        take = self.new(mode="dual")
        with mock.patch.object(library, "LIMIT", 1):
            for _ in range(2):
                take.append(self.left, self.right)
        take.finish()
        self.assertEqual(len(take.meta["files"]), 4)

    def test_low_space_finishes_prior_frames(self):
        take = self.new()
        for _ in range(50):
            take.append(self.left, self.right)
        with mock.patch.object(
            shutil, "disk_usage", return_value=mock.Mock(free=1)
        ):
            with self.assertRaises(OSError):
                take.append(self.left, self.right)
            take.finish("interrupted")
            with self.assertRaises(OSError):
                self.new()
        self.assertEqual(len(self.store.files(take.meta["id"])), 1)

    def test_crash_recovery_and_untrusted_paths(self):
        take = self.new()
        take.append(self.left, self.right)
        take.finish()
        ident = take.meta["id"]
        path = self.store.files(ident)[0]
        path.rename(path.with_name(path.name + ".partial"))
        library.save(
            take.folder / "index.json",
            take.meta | {"state": "active", "files": [], "size": 0},
        )
        self.store.recover()
        self.assertEqual(self.store.read(ident)["state"], "interrupted")
        self.assertEqual(self.store.files(ident), [path])
        self.store.manage(ident, "访谈")
        self.assertEqual(self.store.read(ident)["name"], "访谈")
        with self.assertRaises(ValueError):
            self.store.manage(ident, "../")
        with self.assertRaises(ValueError):
            self.store.read("../")
        with self.assertRaises(FileNotFoundError):
            self.store.files(ident, "../index.json")
        path.unlink()
        path.symlink_to(take.folder / "index.json")
        with self.assertRaises(FileNotFoundError):
            self.store.files(ident)
        with self.assertRaises(ValueError):
            self.store.manage(ident, None)
        path.unlink()
        self.store.manage(ident, None)
        self.assertFalse(take.folder.exists())

    def test_slots_reject_duplicates_and_limit_skew(self):
        track = audio.Track()
        track.feed(45, self.left, 0, 0)
        track.feed(45, self.right, 1, 0)
        self.assertEqual(track.take(0), self.left)
        self.assertIsNone(track.take(1))
        track.reset()
        track.feed(1, self.right, 100, 95)
        self.assertEqual(track.take(100), self.right)
        for i in range(2, 600):
            track.feed(i, self.right, 101, 95)
        self.assertLessEqual(len(track.frames), audio.BUFFER_FRAMES)

    def test_buffer_window_moves_with_cursor(self):
        track = audio.Track()
        for i in range(101):
            track.feed(i, self.left, i, 0)
        self.assertEqual(set(track.frames), set(range(100)))
        self.assertEqual(track.take(0), self.left)
        self.assertEqual(track.take(1), self.left)
        track.feed(101, self.right, 101, 2)
        self.assertEqual(track.take(101), self.right)
        self.assertNotIn(100, track.frames)

    def test_invalid_settings(self):
        for name, value in (
            ("format", "raw"),
            ("mode", "unknown"),
            ("minutes", False),
        ):
            with self.assertRaises(ValueError):
                audio.settings(audio.DEFAULTS | {name: value})
