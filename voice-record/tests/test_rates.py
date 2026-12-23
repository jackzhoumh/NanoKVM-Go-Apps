"""Capture clocks, encoder settings, PCM identity and recorder boundaries."""

import asyncio
import io
import random
import secrets
import struct
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import audioop
import av

from shared import quota, schedule
from test_recording import tone
from voice import audio, engine, library, media, probe, routing, sinks


def config(fmt, rate=0, **changes):
    """Builds settings using the same validation as the UI."""
    return routing.settings(
        routing.DEFAULTS | {"format": fmt, "sampleRateHz": rate} | changes
    )


class SignalTest(unittest.TestCase):
    def test_lazy_peaks_and_reset(self):
        track = audio.Track()
        block = struct.pack("<hh", -32768, 8192) * 960
        with mock.patch.object(audioop, "max", wraps=audioop.max) as peak:
            for i in range(50):
                track.feed(i, block, i, i)
                self.assertEqual(track.take(i), block)
            peak.assert_not_called()
            self.assertEqual(track.width, 2)
            for _ in range(5):
                self.assertEqual(track.levels, [100, 25])
            self.assertEqual(peak.call_count, 2)
            self.assertIsNone(track.take(50))
            self.assertEqual(track.levels, [])
            track.feed(51, audio.SILENCE, 51, 51)
            track.take(51)
            self.assertEqual(track.levels, [0])
            track.reset()
            self.assertEqual(track.levels, [])

    def test_passthrough_reblocking_and_pts_gap(self):
        for layout, width in (("mono", 1), ("stereo", 2)):
            with (
                self.subTest(layout=layout),
                mock.patch.object(
                    av,
                    "AudioResampler",
                    side_effect=AssertionError("same rate"),
                ),
            ):
                raw = random.Random(46).randbytes(5 * width * 1920)
                playback = audio.Playback()
                output = []
                pos = 0
                for count in (960, 480, 960, 480, 1920):
                    frame = audio._frame(
                        raw[pos * width * 2 : (pos + count) * width * 2],
                        pos,
                        layout,
                    )
                    output.extend(playback.convert(frame))
                    pos += count
                self.assertEqual(
                    [x for x, _ in output], list(range(0, pos, 960))
                )
                self.assertEqual(b"".join(x for _, x in output), raw)
                short = audio._frame(raw[: width * 960], pos, layout)
                self.assertFalse(list(playback.convert(short)))
                current = audio._frame(raw[: width * 1920], pos + 960, layout)
                self.assertEqual(
                    list(playback.convert(current)),
                    [(pos + 960, raw[: width * 1920])],
                )
                current.sample_rate = 44100
                with self.assertRaises(ValueError):
                    list(playback.convert(current))

    def test_manual_rates_and_bitrates(self):
        for hz in (True, -1, 44.1, "48000", 96000):
            with self.assertRaises(ValueError):
                config("wav", hz)
        for fmt, second in (("wav", "opus"), ("opus", "wav")):
            with self.assertRaises(ValueError):
                config(fmt, 44100, secondary=second)
            self.assertEqual(
                routing.rates(config(fmt, 24000, secondary=second)),
                routing.OPUS_RATES,
            )
        self.assertEqual(routing.bitrate("aac", 3, 8000), 144000)
        self.assertEqual(routing.bitrate("m4a", 1, 16000), 96000)
        self.assertEqual(routing.bitrate("m4a", 3), 192000)
        self.assertEqual(routing.bitrate("mp3", 1, 12000), 64000)
        self.assertEqual(routing.bitrate("mp3", 1), 128000)
        self.assertEqual(routing.bitrate("opus", 3), 96000)
        for fmt in ("m4a", "aac"):
            self.assertEqual(
                routing.encoding(fmt, 3, 48000)["codecOptions"],
                {"profile": "aac_low", "aac_coder": "fast"},
            )
        self.assertEqual(routing.CODECS["flac"][1]["compression_level"], "5")
        self.assertEqual(routing.CODECS["wv"][0], "s16p")
        self.assertEqual(routing.CODECS["alac"][0], "s16p")

    def test_unrecognized_encoder_option_is_rejected(self):
        with (
            mock.patch.dict(routing.AAC_OPTIONS, {"invalid_audio_option": "1"}),
            self.assertRaises(ValueError),
        ):
            audio.Encoder(io.BytesIO(), "m4a", "stereo")

    def test_all_rate_format_pairs_in_isolated_probes(self):
        # Include complete WavPack blocks. Never decode risky layouts here.
        for fmt in audio.FORMATS:
            for rate in routing.rates({"format": fmt}):
                with self.subTest(fmt=fmt, rate=rate):
                    caps = probe.profile(fmt, rate)
                    self.assertTrue({1, 2} <= caps.keys())
                    cfg = config(fmt, rate)
                    plan = routing.plan(cfg, {}, {fmt: caps})
                    self.assertFalse(plan["unavailable"])
                    self.assertEqual(plan["sampleRateHz"], rate)
                    for row in plan["outputs"]:
                        self.assertEqual(row["sampleRateHz"], rate)
                        self.assertEqual(
                            row["encoder"], routing.FORMATS[fmt][1]
                        )
                        self.assertGreaterEqual(row["frameSize"], 0)
                        self.assertEqual(
                            row["decodedSampleRateHz"],
                            48000 if fmt == "opus" else rate,
                        )
                    self.assertTrue(probe.ready(plan))

    def test_long_block_budget(self):
        cfg = config("wv", 8000, mode="dual")
        item = routing.plan(cfg, {}, probe.for_options(cfg))["outputs"][1]
        window, trailer = sinks.allowance(item)
        self.assertGreaterEqual(window, item["frameSize"] * 2)
        self.assertGreaterEqual(trailer, item["frameSize"] * 2)


class TakeTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.store = library.Library(Path(directory))
        self.blocks = (audio.interleave(tone(400), tone(800)), tone(1200))

    def create(self, fmt, hz=0, **changes):
        return library.Take(
            self.store, secrets.token_hex(8), config(fmt, hz, **changes)
        )

    def test_same_rate_direct_pairs_and_no_conversion(self):
        for rate in (0, 48000):
            take = self.create("wav", rate, mode="dual")
            self.assertFalse(take.plan["resampling"])
            self.assertEqual(take.plan["captureRateHz"], 48000)
            with mock.patch.object(audio, "RateConverter") as conversion:
                with mock.patch.object(
                    audio, "split", wraps=audio.split
                ) as split:
                    take.extend([self.blocks] * 3)
                    self.assertFalse(
                        any(
                            len(call.args[0]) > 1920
                            for call in split.call_args_list
                        )
                    )
                take.finish()
                conversion.assert_not_called()
            self.assertEqual(take.meta["ticks"], 3)

    def test_shared_rate_conversion_odd_segments_and_exact_samples(self):
        for hz in (8000, 16000, 22050, 44100):
            with self.subTest(rate=hz):
                take = self.create("wav", hz, secondary="flac")
                take.segment_ticks = 7
                with mock.patch.object(
                    audio, "RateConverter", wraps=audio.RateConverter
                ) as conversion:
                    try:
                        take.extend([self.blocks] * 15)
                    finally:
                        take.finish()
                    self.assertEqual(conversion.call_count, 3)
                self.assertEqual(take.meta["state"], "saved")
                self.assertEqual(
                    take.plan["bytesPerHour"], hz * 2 * 3 * 3600 * 2
                )
                self.assertEqual(len(take.meta["files"]), 6)
                previous = None
                for i, path in enumerate(self.store.files(take.meta["id"])):
                    expected = 7 if i < 4 else 1
                    with av.open(str(path)) as stream:
                        self.assertEqual(stream.streams.audio[0].rate, hz)
                        frames = list(stream.decode(audio=0))
                    pcm = b"".join(
                        bytes(memoryview(f.planes[0])[: f.samples * 6])
                        for f in frames
                    )
                    self.assertEqual(len(pcm), expected * (hz // 50) * 6)
                    if i % 2:
                        self.assertEqual(pcm, previous)
                    else:
                        previous = pcm

    def test_mixed_layout_rollover_and_worker_failure(self):
        take = self.create("wav", 16000, secondary="mp3")
        take.segment_ticks = 11
        try:
            take.extend([self.blocks] * 5)
            take.sinks["mp3"].process.kill()
            take.sinks["mp3"].process.wait(timeout=5)
            take.extend([self.blocks] * 8)
        finally:
            take.finish()
        self.assertEqual(take.meta["state"], "partial")
        self.assertEqual([r["format"] for r in take.meta["errors"]], ["mp3"])
        self.assertEqual([r["to"] for r in take.meta["files"]], [11, 13])

    def test_opus_and_pcm_recovery_and_decoder_crash(self):
        for fmt in ("opus", "wav"):
            take = self.create(fmt, 16000)
            take.extend([self.blocks] * 25)
            take.finish()
            path = self.store.files(take.meta["id"])[0]
            partial = path.with_name(path.name + ".partial")
            path.rename(partial)
            library.save(
                take.folder / "index.json",
                take.meta | {"state": "active", "files": [], "size": 0},
            )
            with mock.patch.object(
                probe.subprocess,
                "run",
                side_effect=subprocess.CalledProcessError(-11, []),
            ):
                self.store.recover()
            self.assertTrue(partial.exists())
            self.assertEqual(
                self.store.read(take.meta["id"])["pendingFragments"], 1
            )
            self.store.recover()
            row = self.store.read(take.meta["id"])["files"][0]
            self.assertEqual(row["sampleRateHz"], 16000)
            self.assertEqual(
                row["decodedSampleRateHz"], 48000 if fmt == "opus" else 16000
            )
            self.assertEqual(
                row["decodedSamples"], row["decodedSampleRateHz"] // 2
            )


class ScheduleTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.store = library.Library(Path(folder))
        self.caps = probe.profiles()
        self.options = config("wav", secondary="flac")
        self.plan = routing.plan(self.options, {}, self.caps)

    def test_preflight_reserves_one_hundred_frames_per_input_channel(self):
        trial = mock.Mock(stdout="[0.4, 8192]")
        for channels, queue_kib in ((3, 563), (8, 1500)):
            plan = {
                "sources": [{"width": 2}] * (channels // 2)
                + [{"width": 1}] * (channels % 2),
                "outputs": self.plan["outputs"],
            }
            # Two encoder workers and the existing startup/download reserves.
            required = 16384 + 8192 + 2 * 3 * 128 + 2 * 8192 + queue_kib
            with (
                self.subTest(channels=channels),
                mock.patch.object(probe.subprocess, "run", return_value=trial),
                mock.patch.object(Path, "read_text") as memory,
            ):
                memory.return_value = f"MemAvailable: {required} kB"
                self.assertFalse(probe.ready(plan))
                memory.return_value = f"MemAvailable: {required + 1} kB"
                self.assertTrue(probe.ready(plan))

    async def test_recording_accepts_100_pending_frames_but_stops_at_101(self):
        options = config("wav")
        plan = routing.plan(options, {}, self.caps)
        loop = asyncio.get_running_loop()
        for pending in (100, 101):
            live = engine.Recording(plan, {})
            live.epoch = 0.0
            writer = mock.Mock(meta={"errors": []})
            # Request a normal stop after the first successful submission.
            writer.extend.side_effect = lambda batch, take=live: (
                loop.call_soon_threadsafe(take.halt)
            )
            with (
                self.subTest(pending=pending),
                mock.patch.object(probe, "ready", return_value=True),
                mock.patch.object(live, "_receiver", return_value=None),
                mock.patch.object(live, "position", return_value=pending + 7),
                mock.patch.object(library, "Take", return_value=writer),
            ):
                await asyncio.wait_for(live.run(self.store, options), 3)
                if pending == 100:
                    self.assertEqual(
                        len(writer.extend.call_args_list[0].args[0]), 100
                    )
                    self.assertEqual(live.error, "")
                    writer.finish.assert_called_once_with("saved")
                else:
                    writer.extend.assert_not_called()
                    self.assertEqual(live.error, "overload")
                    writer.finish.assert_called_once_with("interrupted")

    async def test_timed_session_and_independent_preferences(self):
        control = engine.Engine(self.store, self.caps)
        control.state = "ready"
        initial = control.status()
        self.assertTrue(initial["backgroundEnabled"])
        self.assertFalse(initial["autoStartEnabled"])

        async def hold(live, *_args):
            await live.stop.wait()

        with mock.patch.object(engine.Recording, "run", hold):
            await control.command({"op": "start", "duration": 1})
            self.assertIsNotNone(control.live)
            await control.command(
                dict(
                    op="runtime",
                    field="autoStartEnabled",
                    enabled=True,
                    runRevision=0,
                )
            )
            await control.command(
                dict(
                    op="runtime",
                    field="backgroundEnabled",
                    enabled=False,
                    runRevision=1,
                )
            )
            with self.assertRaises(ValueError):
                await control.command(
                    dict(
                        op="runtime",
                        field="backgroundEnabled",
                        enabled=True,
                        runRevision=1,
                    )
                )
            await asyncio.wait_for(control.job, 2)
            self.assertIsNone(control.live)
            self.assertEqual(self.store.options(), initial["settings"])
            self.assertFalse(self.store.run["backgroundEnabled"])
            self.assertTrue(self.store.run["autoStartEnabled"])
            self.assertFalse(control.keep_running)
            self.assertEqual(
                control.schedule.state(True)["scheduleHistory"][0]["reason"],
                "empty",
            )
            cal = control.schedule
            first = int(time.time()) + 1
            await cal.edit(
                dict(
                    scheduleRevision=cal.revision,
                    repeat="once",
                    start=schedule._stamp(first),
                    end=schedule._stamp(first + 1),
                )
            )
            wall = [first + 0.9]
            cal.clock = lambda: wall[0]
            await cal._claim(next(iter(cal.windows)))
            await control.scheduled_start(cal.timer.limit)
            self.assertTrue(control.keep_running)
            wall[0] = first + 1
            await asyncio.wait_for(control.job, 2)
            self.assertIsNone(control.live)

    async def test_clock_starts_before_preparation_and_caps_audio(self):
        c = engine.Engine(self.store, self.caps)
        c.state = "ready"
        now = [10.0]
        c.schedule.monotonic = lambda: now[0]

        async def prepare():
            now[0] += 4
            c.free = 1 << 36

        with mock.patch.object(c, "_refresh_space", side_effect=prepare):
            with self.assertRaisesRegex(ValueError, "expired"):
                await c.command({"op": "start", "duration": 3})
        self.assertFalse(c.keep_running and c.schedule.holding)
        self.assertIsNone(c.live)
        self.assertEqual(
            c.schedule.state(True)["scheduleHistory"][0]["reason"], "expired"
        )
        r = engine.Recording(self.plan, {})
        r.epoch = 10
        r.timer = schedule.Timer("countdown", 11, lambda: 12)
        with mock.patch.object(engine.time, "monotonic", return_value=12):
            r.receive(0, audio.SILENCE)
        self.assertTrue(r.stop.is_set())
        self.assertEqual(r.stop_tick, 50)

    async def test_start_uses_one_fresh_plan_and_one_scan(self):
        control = engine.Engine(self.store, self.caps)
        control.state = "ready"
        owner = object()
        products = self.store.products
        loop = asyncio.get_running_loop()
        original = products.scan

        def scan():
            loop.call_soon_threadsafe(control.release, owner)
            original()

        for unknown in (False, True):
            if unknown:
                with mock.patch.object(
                    control.budget, "extra", side_effect=OSError
                ):
                    control.budget.refresh(force=True)
                self.assertFalse(control.budget.known)
            control.claim(owner, "test", "mic1", {"actual": 2})
            self.assertEqual(control.status()["plan"]["channelCount"], 4)
            with (
                mock.patch.object(products, "scan", side_effect=scan) as walks,
                mock.patch.object(routing, "plan", wraps=routing.plan) as plan,
                mock.patch.object(
                    library, "required_space", wraps=library.required_space
                ) as need,
                mock.patch.object(control, "_record"),
            ):
                result = await control.command({"op": "start"})
                await control.job
                self.assertIs(result["plan"], control.live.plan)
                self.assertEqual(result["plan"]["channelCount"], 3)
                self.assertFalse(control.live.reserved)
                walks.assert_called_once()
                plan.assert_called_once()
                need.assert_called_once()
            control.live = None

    async def test_unknown_and_equal_space_limits_block_before_media(self):
        control = engine.Engine(self.store, self.caps)
        control.state = "ready"
        required = library.required_space(control.status()["plan"])
        usage = mock.Mock(free=required)
        with mock.patch.object(engine.shutil, "disk_usage", return_value=usage):
            with self.assertRaisesRegex(ValueError, "space"):
                await control.command({"op": "start"})
            self.assertFalse(control.status()["spaceReady"])
            self.assertFalse(control.status()["storage"]["productLow"])
            usage.free += 100
            left = required - library.RESERVE
            with mock.patch.object(
                quota, "PRODUCT", self.store.products.used + left
            ):
                with self.assertRaisesRegex(ValueError, "quota"):
                    await control.command({"op": "start"})
                self.assertTrue(control.status()["storage"]["productLow"])
                self.assertFalse(control.status()["spaceReady"])
            with mock.patch.object(
                control.budget, "extra", side_effect=OSError
            ):
                control.budget.refresh(force=True)
                with self.assertRaisesRegex(ValueError, "storage"):
                    await control.command({"op": "start"})
                self.assertFalse(control.status()["spaceReady"])
                self.assertEqual(
                    control.status()["storage"]["writableBytes"], 0
                )
            self.assertIsNone(control.live)

    async def test_mcp_retry_does_not_duplicate_or_clear_a_fault(self):
        control = engine.Engine(self.store, self.caps)
        results = iter(
            [
                "offline",
                "offline",
                "unauthorized",
                "disabled",
                "ready",
                "offline",
            ]
        )

        async def answer(op):
            if op == "events":
                return {"changed": True}
            if (state := next(results, None)) is None:
                raise asyncio.CancelledError()
            return {"state": state}

        async def retry(delay):
            await control.command({"op": "retry"})

        with (
            mock.patch.object(media, "ask", side_effect=answer),
            mock.patch.object(asyncio, "sleep", side_effect=retry),
            mock.patch.object(control.budget, "event") as event,
            self.assertRaises(asyncio.CancelledError),
        ):
            await control.monitor()
        self.assertEqual(
            event.call_args_list,
            [
                mock.call(code)
                for code in ("offline", "offline", "recovered", "offline")
            ],
        )

    async def test_prewarm_failure_reaps_before_media(self):
        clients = [mock.Mock(), mock.Mock()]
        clients[1].ready.side_effect = sinks.FormatError("startup")
        live = engine.Recording(self.plan, {})
        with (
            mock.patch.object(probe, "ready", return_value=True),
            mock.patch.object(sinks, "Worker", side_effect=clients),
            mock.patch.object(media, "ask") as ask,
        ):
            await live.run(self.store, self.options)
        ask.assert_not_called()
        self.assertEqual(live.error, "encode")
        for client in clients:
            client.close.assert_called_once()
        self.assertFalse(list(self.store.directory.iterdir()))

    async def test_disconnect_clears_levels_but_drains_accepted_pcm(self):
        control = engine.Engine(self.store, self.caps)
        owner = object()
        control.claim(owner, "inMemory", "mic1", {"actual": 1})
        control.live = engine.Recording(self.plan, control.links)
        mic = control.live.tracks["mic1"]
        mic.feed(0, tone(800), 0, 0)
        mic.feed(1, tone(800), 1, 0)
        mic.take(0)
        self.assertTrue(mic.levels)
        control.release(owner)
        self.assertEqual(mic.levels, [])
        self.assertEqual(mic.take(1), tone(800))
        self.assertEqual(control.status()["inputs"]["mic1"]["levels"], [])
        control.live = None
        await control.shutdown()

    async def test_cancel_during_warmup(self):
        live = engine.Recording(self.plan, {})
        worker = mock.Mock()
        started = asyncio.Event()
        resume = threading.Event()
        loop = asyncio.get_running_loop()

        def warm(*args):
            loop.call_soon_threadsafe(started.set)
            if not resume.wait(5):
                raise TimeoutError("warmup barrier")
            return {"wav": worker}

        with (
            mock.patch.object(probe, "ready", return_value=True),
            mock.patch.object(sinks, "warm_workers", side_effect=warm),
            mock.patch.object(media, "ask") as ask,
        ):
            task = asyncio.create_task(live.run(self.store, self.options))
            try:
                await asyncio.wait_for(started.wait(), 5)
                live.halt()
            finally:
                resume.set()
            await task
        worker.close.assert_called_once()
        ask.assert_not_called()
        self.assertFalse(list(self.store.directory.iterdir()))

    async def test_lazy_profiles_and_malformed_requests(self):
        control = engine.Engine(self.store, self.caps)
        control.state = "ready"
        with mock.patch.object(probe, "profile", wraps=probe.profile) as check:
            for hz in (44100, 48000, 44100):
                cfg = config("wav", hz)
                await control.command({"op": "settings", "settings": cfg})
                if control.rate_job:
                    await control.rate_job
                self.assertFalse(control.status()["ratePending"])
            check.assert_called_once_with("wav", 44100)
            with self.assertRaises(ValueError):
                await control.command(
                    {"op": "settings", "settings": cfg | {"secondary": "opus"}}
                )
            with self.assertRaises(ValueError):
                await control.command(
                    {"op": "settings", "settings": cfg | {"codecOptions": {}}}
                )
        self.assertEqual(control.status()["settings"]["sampleRateHz"], 44100)
        await control.shutdown()

    async def test_failed_rate_is_removed_only_for_the_tested_format(self):
        control = engine.Engine(self.store, self.caps)
        request = {"op": "settings", "settings": config("wav", 44100)}
        before = control.status()["formatRates"]
        with mock.patch.object(probe, "profile", return_value={}) as check:
            await control.command(request)
            await control.rate_job
            result = control.status()
            self.assertIn(44100, before["wav"])
            self.assertNotIn(44100, result["formatRates"]["wav"])
            self.assertIn(44100, result["formatRates"]["flac"])
            self.assertIn("wav", result["plan"]["unavailable"])
            with self.assertRaisesRegex(ValueError, "format"):
                await control.command(request)
            check.assert_called_once_with("wav", 44100)
        await control.shutdown()
