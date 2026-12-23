"""Receive-only WebRTC subscriber for the local factory audio endpoint."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable
from typing import TYPE_CHECKING

from . import audio, firmware

if TYPE_CHECKING:
    from aiortc import RTCPeerConnection


async def ask(op: str) -> dict:
    """Queries the local helper, returning offline on IPC failure."""
    try:
        return await asyncio.to_thread(
            firmware.dispatch, firmware.HELPER, {"op": op}, 18
        )
    except (OSError, ValueError):
        return {"state": "offline"}


async def _signal(ws, peer: RTCPeerConnection) -> None:
    from aiortc import RTCSessionDescription
    from aiortc.sdp import candidate_from_sdp

    early = []
    while True:
        raw = await ws.read_message()
        if not raw:
            raise ConnectionError("signaling")
        message = json.loads(raw)
        kind = message.get("event")
        if kind not in ("answer", "candidate"):
            continue
        info = json.loads(message["data"])
        if kind == "answer":
            await peer.setRemoteDescription(RTCSessionDescription(**info))
            for ice in early:
                await peer.addIceCandidate(ice)
            early.clear()
        elif info.get("candidate"):
            ice = candidate_from_sdp(
                info["candidate"].removeprefix("candidate:")
            )
            ice.sdpMid = info.get("sdpMid")
            ice.sdpMLineIndex = info.get("sdpMLineIndex")
            if peer.remoteDescription is not None:
                await peer.addIceCandidate(ice)
            elif len(early) < 64:
                early.append(ice)


async def _consume(incoming: asyncio.Future, emit: Callable) -> None:
    track = await asyncio.wait_for(incoming, 8)
    playback = audio.Playback()
    while True:
        frame = await asyncio.wait_for(track.recv(), 5)
        for pts, data in playback.convert(frame):
            emit(round(pts / audio.SAMPLES), data)


def stereo_offer(sdp: str) -> str:
    """Adds the RFC 7587 stereo receive preference only to the Opus payload."""
    lines = sdp.splitlines()
    for idx, line in enumerate(lines):
        match = re.fullmatch(r"a=rtpmap:(\d+) opus/48000/2", line, re.I)
        if not match:
            continue
        prefix = "a=fmtp:" + match[1] + " "
        for j, existing in enumerate(lines):
            if existing.startswith(prefix):
                params = [
                    s
                    for s in existing[len(prefix) :].split(";")
                    if not s.strip().lower().startswith("stereo=")
                ]
                lines[j] = prefix + ";".join([*params, "stereo=1"])
                break
        else:
            lines.insert(idx + 1, prefix + "stereo=1")
        break
    return "\r\n".join(lines) + "\r\n"


async def subscribe(ticket: dict, emit: Callable[[int, bytes], None]) -> None:
    """Receives until cancellation or transport failure."""
    from aiortc import RTCConfiguration, RTCPeerConnection, RTCRtpReceiver
    from tornado.httpclient import HTTPRequest
    from tornado.websocket import websocket_connect

    port = ticket["port"]
    origin = f"https://{firmware.LOOPBACK}:{port}"
    url = f"wss://{firmware.LOOPBACK}:{port}" + ticket["path"]
    request = HTTPRequest(
        url,
        headers={"Origin": origin},
        connect_timeout=4,
        request_timeout=8,
        follow_redirects=False,
        ssl_options=firmware.trust(ticket["cert"]),
    )
    # Tornado 6.4 checks elapsed pong time *before* the first ping. Use
    # the library's version-appropriate default timeout on both channels.
    ws = await websocket_connect(
        request, ping_interval=20, max_message_size=256 << 10
    )
    peer = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    tasks = []
    incoming = asyncio.get_running_loop().create_future()

    @peer.on("track")
    def on_track(track):
        if track.kind == "audio" and not incoming.done():
            incoming.set_result(track)

    try:
        receiver = peer.addTransceiver("audio", direction="recvonly")
        codecs = [
            codec
            for codec in RTCRtpReceiver.getCapabilities("audio").codecs
            if codec.mimeType.lower() == "audio/opus"
            and codec.clockRate == audio.RATE
        ]
        if not codecs:
            raise ValueError("Opus")
        receiver.setCodecPreferences(codecs)
        await peer.setLocalDescription(await peer.createOffer())
        offer = peer.localDescription
        await ws.write_message(
            json.dumps(
                {
                    "event": "offer",
                    "data": json.dumps(
                        {"sdp": stereo_offer(offer.sdp), "type": offer.type}
                    ),
                }
            )
        )
        tasks = [
            asyncio.create_task(_signal(ws, peer)),
            asyncio.create_task(_consume(incoming, emit)),
        ]
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        ws.close()
        await peer.close()
