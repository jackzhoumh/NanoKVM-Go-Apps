"""Single-use, memory-only speech requests bound to the selected pet."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import secrets
import time
from urllib.parse import urlsplit

from . import companion
from .rules import require

MAX_AUDIO = 192 * 1024
MAX_FRAME = 16384
PATHS = {"listen": "audio/transcriptions", "speak": "audio/speech"}


class Turn:
    """One short recording or playback. The caller owns its transport."""

    def __init__(self, command: dict, control, owner):
        control._target(command)
        self.direction = command.get("direction")
        require(self.direction in PATHS)
        self.config = companion.settings(command, route=PATHS[self.direction])
        self.identity = {
            key: command[key] for key in ("petId", "revision", "generation")
        }
        self.proof = secrets.token_hex(16)
        self.owner = hashlib.sha256(owner.encode()).digest()
        self.end = time.monotonic() + 30
        self.data = bytearray()
        self.seq = 0
        self.task = None
        self.card = command.get("card") is True
        self.stream = None
        self.ref = secrets.token_hex(16)
        self.started = False
        self.finished = False
        self.audio = b""
        self.offset = 0
        self.text = ""
        if self.direction == "speak":
            last = control.last_reply
            require(
                last.get("petId") == self.identity["petId"]
                and last.get("text"),
                "没有可播报的回复",
            )
            require(command.get("text") == last["text"], "回复已更新")
            self.text = last["text"]

    def accept(self, block: bytes) -> None:
        """Check the four-byte frame number and the total buffer size."""
        require(self.direction == "listen" and self.task is None)
        require(time.monotonic() < self.end and isinstance(block, bytes))
        require(4 < len(block) <= MAX_FRAME + 4 and self.seq < 128)
        require(int.from_bytes(block[:4], "big") == self.seq)
        require(len(self.data) + len(block) - 4 <= MAX_AUDIO)
        self.seq += 1
        self.data.extend(block[4:])

    def cancel(self) -> None:
        """Discard credentials and in-flight requests on revocation."""
        self.end = 0
        self.audio = b""
        if self.stream:
            self.stream.close()
            self.stream = None
        if self.task and not self.task.done():
            self.task.cancel()
        self.config = {}
        self.text = ""
        self.data.clear()

    def panel(self, control, cmd):
        """Authorize one panel, one direction, and one ordered data flow."""
        require(self.card and self.stream and cmd.get("ref") == self.ref)
        require(time.monotonic() < self.end and control.life.panels)
        control._target(self.identity)
        action = cmd.get("action")
        if action == "cancel":
            control.cancel_speech()
        elif action == "start":
            require(not self.started and not self.finished)
            self.started = True
            if self.direction == "speak":
                self.stream.begin_card()
        else:
            require(self.started)
            if action == "chunk":
                require(type(cmd.get("seq")) is int and cmd["seq"] == self.seq)
                require(isinstance(cmd.get("data"), str))
                self.accept(self.seq.to_bytes(4, "big") + base64.b64decode(
                    cmd["data"], validate=True))
            elif action == "read":
                require(self.direction == "speak" and cmd.get("offset") == self.offset)
                if not self.audio:
                    return dict(ok=True, wait=True)
                part = self.audio[self.offset:self.offset + MAX_FRAME]
                require(part)
                self.offset += len(part)
                return dict(ok=True, data=base64.b64encode(part).decode("ascii"),
                            end=self.offset == len(self.audio))
            elif action == "finish":
                if self.direction == "listen":
                    require(self.data and self.task is None)
                    self.finished = True
                    self.stream.begin_card()
                else:
                    require(self.audio and self.offset == len(self.audio))
                    self.stream.write_message({"played": True})
                    control.cancel_speech()
            else:
                require(action == "check")
        return {"ok": True}

    async def finish(self, control):
        """Dispatch once, then recheck presence, age of the grant and identity."""
        require(control.speech is self and self.task is None)
        control._target(self.identity)
        require(time.monotonic() < self.end)
        if self.direction == "listen":
            if self.card:
                require(self.data.startswith(b"RIFF") and self.data[8:12] == b"WAVE")
            else:
                require(self.data.startswith(bytes.fromhex("1a45dfa3")), "仅接受 WebM")
        local = {urlsplit(address).hostname for address in control.urls}
        self.task = asyncio.create_task(
            request(
                self.config, self.direction, bytes(self.data), self.text, local
            )
        )
        self.data.clear()
        answer = await self.task
        require(control.speech is self and time.monotonic() < self.end)
        control._target(self.identity)
        if self.direction == "speak":
            require(control.last_reply.get("text") == self.text)
        return answer


async def request(
    cfg: dict, direction: str, audio: bytes, text: str, local: set
):
    """Send only the authorized field to the selected HTTPS service."""
    from tornado.httpclient import HTTPRequest

    if direction == "listen":
        fence = secrets.token_hex(20)
        fmt = "wav" if audio.startswith(b"RIFF") else "webm"
        content = "multipart/form-data; boundary=" + fence
        body = (
            (
                f'--{fence}\r\nContent-Disposition: form-data; name="model"\r\n\r\n'
                f'{cfg["model"]}\r\n--{fence}\r\nContent-Disposition: form-data; '
                f'name="file"; filename="clip.{fmt}"\r\nContent-Type: audio/{fmt}\r\n\r\n'
            ).encode()
            + audio
            + f"\r\n--{fence}--\r\n".encode()
        )
    else:
        content = "application/json"
        body = json.dumps(
            dict(
                model=cfg["model"],
                input=text,
                voice="alloy",
                response_format="wav",
            )
        ).encode()
    headers = {"Content-Type": content}
    if cfg["credential"]:
        headers["Authorization"] = "Bearer " + cfg["credential"]
    client = companion.client(local, 1 << 20 if direction == "speak" else 16384)
    try:
        response = await client.fetch(
            HTTPRequest(
                cfg["endpoint"],
                method="POST",
                headers=headers,
                body=body,
                follow_redirects=False,
                validate_cert=True,
                request_timeout=12,
                connect_timeout=4,
                decompress_response=False,
            )
        )
        if direction == "listen":
            result = json.loads(response.body)["text"]
            require(isinstance(result, str) and 0 < len(result.strip()) <= 500)
            return {"text": result.strip()}
        require(response.body[:4] == b"RIFF" and response.body[8:12] == b"WAVE")
        return response.body
    finally:
        client.close()
