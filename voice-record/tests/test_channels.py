"""End-to-end, decoded channel identity and per-format failure checks."""

import errno
import json
import secrets
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_recording import decode, energy, tone
from voice import audio, library, probe, routing

from shared import quota


def configuration(widths, fmt="wav", **other):
    """Builds a frozen, synthetic input map for a chosen set of widths."""
    mics = [
        {"id": slot, "channels": 0, "swap": False}
        for slot in routing.SLOTS[: len(widths)]
    ]
    options = audio.settings(
        audio.DEFAULTS | {"mics": mics, "format": fmt} | other
    )
    inputs = dict(zip((m["id"] for m in mics), widths, strict=True))
    return options, routing.plan(options, inputs, probe.profiles())


class ChannelTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = library.Library(Path(tmp.name))

    def new(self, cfg, plan):
        return library.Take(self.store, secrets.token_hex(8), cfg, plan)

    def test_six_channel_counts_every_available_codec(self):
        profiles = probe.profiles()
        self.assertEqual(len(audio.FORMATS), 10)
        self.assertTrue(set(routing.BASE) <= profiles.keys())
        for widths in [(1,), (2,), (1, 2), (2, 2), (1, 2, 2), (2, 2, 2)]:
            n = 2 + sum(widths)
            signals = [tone(300 + 200 * i) for i in range(n)]
            speaker = audio.interleave(*signals[:2])
            mics = {}
            offset = 2
            for name, width in zip(routing.SLOTS, widths):
                mics[name] = audio.interleave(*signals[offset : offset + width])
                offset += width
            for fmt in profiles:
                with self.subTest(widths=widths, fmt=fmt):
                    cfg, plan = configuration(widths, fmt)
                    take = self.new(cfg, plan)
                    for _ in range(24):
                        take.append(speaker, mics)
                    take.finish()
                    self.assertEqual(take.meta["state"], "saved")
                    self.assertEqual(plan["channelCount"], n)
                    files = self.store.files(take.meta["id"])
                    self.assertEqual(len(files) == 1, n in profiles[fmt])
                    decoded = []
                    for file, item in zip(
                        files, take.meta["files"], strict=True
                    ):
                        channels = item["channels"]
                        self.assertNotIn(".1", item["layout"])
                        if len(files) > 1:
                            self.assertLessEqual(len(channels), 2)
                            for name in channels:
                                if name.endswith(".L"):
                                    self.assertIn(name[:-1] + "R", channels)
                        decoded.extend(decode(file, len(channels)))
                    self.assertEqual(len(decoded), n)
                    for i, channel in enumerate(decoded):
                        peaks = [
                            energy(channel, 300 + j * 200) for j in range(n)
                        ]
                        self.assertGreater(peaks[i], 900)
                        self.assertEqual(peaks.index(max(peaks)), i)
                        self.assertLess(
                            max(peaks[:i] + peaks[i + 1 :]), peaks[i] / 4
                        )

    def test_automatic_width_and_locked_conversion(self):
        cfg, plan = configuration((2, 1), speakerSwap=True)
        self.assertEqual(plan["channelCount"], 5)
        take = self.new(cfg, plan)
        take.segment_ticks = 5
        a, b, c, d = tone(400), tone(700), tone(900), tone(1300)
        for _ in range(10):
            take.append(
                audio.interleave(a, b),
                {"mic1": c, "mic2": audio.interleave(d, a)},
            )
        take.finish()
        self.assertEqual(
            [e["conversion"] for e in take.meta["inputs"]],
            ["", "duplicate", "downmix"],
        )
        self.assertEqual(
            [e["channels"] for e in take.meta["files"]],
            [["speaker.R", "speaker.L", "mic1.L", "mic1.R", "mic2"]] * 2,
        )
        for path in self.store.files(take.meta["id"]):
            r, l, x, y, z = decode(path, 5)
            for channel, expected in zip([r, l, x, y], [b, a, c, c]):
                self.assertEqual(channel.tobytes(), expected * 5)
            self.assertEqual(z.tobytes(), audio.Mixer().combine(d, a) * 5)

    def test_stereo_mix_and_four_individual_sources(self):
        speaker = audio.interleave(tone(300), tone(500))
        mics = {
            "mic1": tone(700),
            "mic2": audio.interleave(tone(900), tone(1100)),
            "mic3": tone(1300),
        }
        for mode in ("mix", "dual"):
            take = self.new(*configuration((1, 2, 1), mode=mode))
            for _ in range(20):
                take.append(speaker, mics)
            take.finish()
            paths = self.store.files(take.meta["id"])
            if mode == "dual":
                self.assertEqual(
                    [len(f["channels"]) for f in take.meta["files"]],
                    [2, 1, 2, 1],
                )
                self.assertEqual(len(paths), 4)
            else:
                left, right = decode(paths[0], 2)
                for channel, expected in (
                    (left, (300, 700, 900, 1300)),
                    (right, (500, 700, 1100, 1300)),
                ):
                    for freq in (300, 500, 700, 900, 1100, 1300):
                        value = energy(channel, freq)
                        if freq in expected:
                            self.assertGreater(value, 900)
                        else:
                            self.assertLess(value, 20)

    def test_two_m4a_encodings_and_common_rollover(self):
        if "alac" not in probe.profiles():
            self.skipTest("ALAC unavailable")
        take = self.new(*configuration((1,), "m4a", secondary="alac"))
        take.segment_ticks = 14
        for _ in range(28):
            take.append(audio.SILENCE, None)
        take.finish()
        names = [p.name for p in self.store.files(take.meta["id"])]
        self.assertEqual(len(set(names)), 4)
        self.assertTrue(any(name.endswith("-aac.m4a") for name in names))
        self.assertTrue(any(name.endswith("-alac.m4a") for name in names))
        self.assertEqual(
            [(item["from"], item["to"]) for item in take.meta["files"]],
            [(0, 14), (0, 14), (14, 28), (14, 28)],
        )

    def test_storage_errors_are_shared_by_all_outputs(self):
        take = self.new(*configuration((1,), "flac", secondary="wav"))
        take.append(audio.SILENCE, None)
        try:
            for reason in (errno.EDQUOT, errno.ENOSPC, errno.EIO):
                with (
                    self.subTest(reason=reason),
                    mock.patch.object(
                        take.sinks["flac"],
                        "write",
                        side_effect=OSError(reason, "storage"),
                    ),
                    self.assertRaises(OSError) as failure,
                ):
                    take.append(audio.SILENCE, None)
                self.assertEqual(failure.exception.errno, reason)
                self.assertEqual(set(take.sinks), {"flac", "wav"})
                self.assertFalse(take.meta["errors"])
        finally:
            take.finish("interrupted")

    def test_dead_worker_does_not_stop_good_output(self):
        take = self.new(*configuration((1,), "flac", secondary="wav"))
        take.segment_ticks = 10
        for _ in range(11):
            take.append(audio.SILENCE, None)
        proc = take.sinks["flac"].process
        proc.terminate()
        proc.wait(timeout=5)
        for _ in range(14):
            take.append(audio.SILENCE, None)
        take.finish()
        entry = self.store.read(take.meta["id"])
        self.assertEqual(entry["state"], "partial")
        self.assertEqual(
            entry["errors"],
            [
                {
                    "format": "flac",
                    "reason": "encode",
                    "from": 10,
                    "to": 25,
                    "at": 11,
                    "part": 2,
                }
            ],
        )
        good = [item for item in entry["files"] if item["format"] == "wav"]
        self.assertEqual([f["to"] for f in good], [10, 20, 25])
        self.assertFalse(take.sinks)
        self.store.manage(entry["id"], None)

    def test_event_pages_and_exact_intervals(self):
        take = self.new(*configuration((1,)))
        for i in range(1050):
            take.append(audio.SILENCE, audio.SILENCE if i % 2 else None)
        take.finish()
        ident = take.meta["id"]
        self.assertGreater(take.meta["eventPages"], 2)
        cursor = 0
        gaps = []
        while True:
            page = self.store.detail(ident, cursor)
            self.assertLessEqual(len(page["inputs"]) + len(page["gaps"]), 256)
            gaps.extend(page["gaps"])
            if "nextCursor" not in page:
                break
            cursor = page["nextCursor"]
        self.assertEqual([e["from"] for e in gaps], list(range(0, 1050, 2)))
        self.assertEqual(self.store.list_page(0)["rows"][0]["missing"], 525)
        for page in take.folder.glob("events-*.json"):
            self.assertLessEqual(page.stat().st_size, 65536)
        self.store.manage(ident, None)
        self.assertFalse(take.folder.exists())

    def test_interruption_after_event_page(self):
        take = self.new(*configuration((1,)))
        for i in range(20):
            take.append(audio.SILENCE, audio.SILENCE if i % 2 else None)
        take.finish()
        take.meta["state"] = "active"
        original = library.save

        def crash(path, data):
            original(path, data)
            if path.name.startswith("events-"):
                raise OSError("simulated power loss")

        with (
            mock.patch.object(library, "save", side_effect=crash),
            self.assertRaises(OSError),
        ):
            take._archive_events()
        self.store.recover()
        self.store.recover()
        self.assertEqual(self.store.list_page(0)["rows"][0]["missing"], 10)
        self.assertEqual(self.store.read(take.meta["id"])["eventPages"], 1)
        self.store.manage(take.meta["id"], None)

    def test_two_workers_receive_stop_before_trailers(self):
        take = self.new(*configuration((1,), "wav", secondary="flac"))
        for _ in range(50):
            take.append(audio.SILENCE, None)
        for worker in take.sinks.values():
            worker.process.terminate()
        take.finish()
        self.assertEqual(take.meta["state"], "saved")
        self.assertEqual(len(self.store.files(take.meta["id"])), 2)
        self.assertFalse(list(take.folder.glob("*.partial")))

    def test_shared_product_limit_seals_both_workers(self):
        cfg, plan = configuration((2, 2, 2), "wav", secondary="aiff")
        previous = self.store.directory / "prior.partial"
        previous.write_bytes(bytes(80000))
        self.store.products.scan()
        take = self.new(cfg, plan)
        limit = (
            self.store.products.used
            + library.required_space(plan, take.index_bytes)
            - library.RESERVE
            + 100000
        )
        with mock.patch.object(quota, "PRODUCT", limit):
            with self.assertRaises(OSError) as failure:
                for _ in range(101):
                    take.append(audio.SILENCE * 2, {})
            self.assertEqual(failure.exception.errno, errno.EDQUOT)
            take.finish("interrupted")
            self.assertEqual(len(self.store.files(take.meta["id"])), 2)
            self.assertLessEqual(self.store.products.used, limit)
            self.assertEqual(
                self.store.products.used,
                sum(quota._measure(self.store.directory).values()),
            )
            self.assertEqual(previous.stat().st_size, 80000)
            self.store.manage(take.meta["id"], None)
            self.assertTrue(previous.exists())
            self.assertLess(self.store.products.used, limit)

    def test_double_pcm_reserve(self):
        cfg, plan = configuration((2, 2, 2), "wav", secondary="aiff")
        baseline = library.RESERVE + (1 << 20) + 65536

        def disk(_):
            size = sum(
                p.stat().st_size
                for p in self.store.directory.rglob("*")
                if p.is_file()
            )
            return mock.Mock(free=baseline - size)

        take = None
        with mock.patch.object(library.shutil, "disk_usage", disk):
            try:
                with self.assertRaises(OSError):
                    take = self.new(cfg, plan)
                    for _ in range(51):
                        take.append(audio.SILENCE * 2, {})
            finally:
                if take:
                    take.finish("interrupted")
            self.assertGreaterEqual(disk(None).free, library.RESERVE)

    def test_recover_interrupted_and_partial(self):
        for state in ("interrupted", "partial"):
            take = self.new(*configuration((1,), "wav"))
            for _ in range(20):
                take.append(audio.SILENCE, {})
            take.finish()
            file = self.store.files(take.meta["id"])[0]
            file.rename(file.with_name(file.name + ".partial"))
            library.save(
                take.folder / "index.json",
                take.meta | {"state": state, "files": [], "size": 0},
            )
            for _ in range(2):
                self.store.recover()
            row = self.store.read(take.meta["id"])
            self.assertEqual(len(row["files"]), 1)
            self.assertTrue(row["files"][0]["recovered"])
            self.assertNotEqual(row["state"], "saved")

    def test_reject_duplicate_or_invalid_options(self):
        for changes in (
            {"secondary": "m4a"},
            {"secondary": "other"},
            {"mics": []},
            {"mics": audio.DEFAULTS["mics"] * 2},
            {"speakerSwap": 1},
            {"mics": [{"id": "mic4", "channels": 1, "swap": False}]},
        ):
            with self.assertRaises(ValueError):
                audio.settings(audio.DEFAULTS | changes)
        self.assertEqual(
            configuration((1,))[1]["bytesPerHour"], 48000 * 2 * 3 * 3600
        )

    def test_unavailable_layout_and_probe_crash_are_local(self):
        results = [
            subprocess.CompletedProcess([], 0, stdout="1\n2\n3\n")
            for fmt in audio.FORMATS
        ]
        results[-1] = subprocess.CompletedProcess([], -6, stdout="")
        results[-2] = subprocess.CompletedProcess([], -6, stdout="1\n2\n")
        with mock.patch.object(probe.subprocess, "run", side_effect=results):
            caps = probe.profiles.__wrapped__()
        self.assertIn("wav", caps)
        self.assertNotIn("caf", caps)
        self.assertEqual(set(caps["wv"]), {1, 2})
        cfg, _ = configuration((2,), "wv")
        files = routing.plan(cfg, {"mic1": 2}, caps)["outputs"]
        self.assertEqual(
            [f["channels"] for f in files],
            [["speaker.L", "speaker.R"], ["mic1.L", "mic1.R"]],
        )

    def test_legacy_preferences_and_file_names(self):
        old = {"format": "wav", "mode": "mix", "minutes": 10}
        self.store.config.write_text(json.dumps(old))
        new = self.store.options()
        self.assertEqual(new["mode"], "mix")
        self.assertEqual(new["secondary"], "")
        ident = secrets.token_hex(8)
        folder = self.store.directory / ident
        folder.mkdir()
        file = folder / "000001-stereo.wav"
        file.write_bytes(b"legacy")
        entry = {
            "id": ident,
            "name": "保留",
            "size": 6,
            "ticks": 50,
            "options": old,
            "start": 0,
            "gaps": [],
            "state": "saved",
            "files": [{"name": file.name, "bytes": 6}],
        }
        library.save(folder / "index.json", entry)
        self.assertTrue(self.store.list_page(0)["rows"][0]["legacy"])
        self.assertEqual(self.store.files(ident), [file])
        self.assertEqual(entry, self.store.read(ident))
