"""Synthetic model service contracts and independent client-side checks."""

from __future__ import annotations

import json
from collections.abc import Callable

FORMATS = ("chat", "responses", "messages", "gemini")
PATHS = {
    "chat": "/v1/chat/completions",
    "responses": "/v1/responses",
    "messages": "/v1/messages",
}
PIECES = ("segment-甲", "segment-乙")
EXPECTED = "".join(PIECES)
COUNTS = (13, 7)


def encode(obj: object) -> bytes:
    """Returns compact UTF-8 suitable for JSON and single-line SSE."""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()


def kind(dst: str) -> str:
    """Returns the wire format of a fake provider."""
    return "responses" if dst == "xai" else dst


def route(fmt: str, model: str, stream: bool) -> str:
    """Returns the canonical call path, including Gemini stream selection."""
    if fmt != "gemini":
        return PATHS[fmt]
    action = "streamGenerateContent?alt=sse" if stream else "generateContent"
    return "/v1beta/models/" + model + ":" + action


def payload(
    fmt: str, model: str, stream: bool, marker: str, size: int = 0
) -> bytes:
    """Builds a three-turn request with a unique correlation marker."""
    turns = [
        ("user", "probe-text-first"),
        ("assistant", "segment-before"),
        ("user", "probe-text-" + marker),
    ]
    messages = [{"role": role, "content": text} for role, text in turns]
    obj = dict(model=model, stream=stream)
    if fmt == "gemini":
        obj = {
            "contents": [
                {
                    "role": "model" if role == "assistant" else role,
                    "parts": [{"text": text}],
                }
                for role, text in turns
            ]
        }
    elif fmt == "responses":
        obj.update(input=messages, store=False)
    else:
        obj.update(messages=messages)
        if fmt == "messages":
            obj.update(max_tokens=128)
        if fmt == "chat" and stream:
            obj.update(stream_options={"include_usage": True})
    raw = encode(obj)
    if size:
        if len(raw) > size:
            raise ValueError("payload too small")
        raw = raw.replace(
            b"probe-text-first", b"probe-text-first" + b"x" * (size - len(raw))
        )
    return raw


def valid_turns(fmt: str, body: dict, marker: str, padding: int) -> bool:
    """Checks role order and exact text after changes of representation."""
    field = {"responses": "input", "gemini": "contents"}.get(fmt, "messages")
    turns = []
    for entry in body.get(field, []):
        if not isinstance(entry, dict):
            return False
        role = entry.get("role")
        content = entry.get("parts", entry.get("content"))
        if isinstance(content, list):
            if not all(isinstance(c, dict) and "text" in c for c in content):
                return False
            content = "".join(c["text"] for c in content)
        turns.append(("assistant" if role == "model" else role, content))
    return turns == [
        ("user", "probe-text-first" + "x" * padding),
        ("assistant", "segment-before"),
        ("user", "probe-text-" + marker),
    ]


def _chat(model):
    base = dict(id="chatcmpl-lab", created=1, model=model)
    counts = dict(prompt_tokens=13, completion_tokens=7, total_tokens=20)
    answer = dict(
        index=0,
        message=dict(role="assistant", content=EXPECTED),
        finish_reason="stop",
    )
    plain = dict(base, object="chat.completion", choices=[answer], usage=counts)
    chunk = dict(base, object="chat.completion.chunk")
    frames = []
    for n, part in enumerate((*PIECES, "")):
        delta = {"content": part} if part else {}
        if not n:
            delta["role"] = "assistant"
        item = dict(
            index=0, delta=delta, finish_reason=None if part else "stop"
        )
        frames.append(dict(chunk, choices=[item]))
    frames.extend([dict(chunk, choices=[], usage=counts), "[DONE]"])
    return plain, frames


def _responses(model):
    part = dict(type="output_text", text=EXPECTED, annotations=[])
    message = dict(
        id="msg_lab",
        type="message",
        role="assistant",
        status="completed",
        content=[part],
    )
    counts = dict(input_tokens=13, output_tokens=7, total_tokens=20)
    plain = dict(
        id="resp_lab",
        object="response",
        model=model,
        created_at=1,
        status="completed",
        output=[message],
        usage=counts,
    )
    start = dict(plain, status="in_progress", output=[], usage=None)
    slot = dict(output_index=0, item_id=message["id"], content_index=0)
    frames = [
        dict(type="response.created", response=start),
        dict(type="response.in_progress", response=start),
        dict(
            type="response.output_item.added",
            output_index=0,
            item=dict(message, status="in_progress", content=[]),
        ),
        dict(
            slot, type="response.content_part.added", part=dict(part, text="")
        ),
        *(
            dict(slot, type="response.output_text.delta", delta=p)
            for p in PIECES
        ),
        dict(slot, type="response.output_text.done", text=EXPECTED),
        dict(slot, type="response.content_part.done", part=part),
        dict(type="response.output_item.done", output_index=0, item=message),
        dict(type="response.completed", response=plain),
    ]
    for i, event in enumerate(frames):
        event["sequence_number"] = i
    return plain, frames


def _messages(model):
    counts = dict(input_tokens=13, output_tokens=7)
    plain = dict(
        id="msg_lab",
        type="message",
        role="assistant",
        model=model,
        content=[dict(type="text", text=EXPECTED)],
        usage=counts,
        stop_reason="end_turn",
        stop_sequence=None,
    )
    start = dict(
        plain, content=[], stop_reason=None, usage=dict(counts, output_tokens=0)
    )
    frames = [
        dict(type="message_start", message=start),
        dict(
            type="content_block_start",
            index=0,
            content_block=dict(type="text", text=""),
        ),
        *(
            dict(
                type="content_block_delta",
                index=0,
                delta=dict(type="text_delta", text=p),
            )
            for p in PIECES
        ),
        dict(type="content_block_stop", index=0),
        dict(
            type="message_delta",
            usage=dict(output_tokens=7),
            delta=dict(stop_reason="end_turn", stop_sequence=None),
        ),
        dict(type="message_stop"),
    ]
    return plain, frames


def _gemini(model):
    def chunk(text, final):
        content = dict(role="model", parts=[dict(text=text)])
        row = dict(index=0, content=content)
        usage = dict(promptTokenCount=13)
        if final:
            row["finishReason"] = "STOP"
            usage.update(candidatesTokenCount=7, totalTokenCount=20)
        return dict(candidates=[row], modelVersion=model, usageMetadata=usage)

    return chunk(EXPECTED, True), [
        chunk(PIECES[0], False),
        chunk(PIECES[1], True),
    ]


def answer(
    fmt: str,
    model: str,
    stream: bool,
    full_delta: bool = False,
    detail: Callable | None = None,
) -> list[bytes]:
    """Returns response fragments for the selected upstream service."""
    make = dict(
        chat=_chat, responses=_responses, messages=_messages, gemini=_gemini
    )
    plain, events = make[fmt](model)
    if detail:
        detail(fmt, plain)
        for event in events:
            if isinstance(event, dict):
                detail(fmt, event)
    if not stream:
        return [encode(plain)]
    if fmt == "messages" and full_delta:
        events[-2]["usage"] = plain["usage"]
    out = []
    for event in events:
        if isinstance(event, str):
            out.append(b"data: [DONE]\n\n")
            continue
        name = b""
        if fmt in {"responses", "messages"}:
            name = b"event: " + event["type"].encode() + b"\n"
        out.append(name + b"data: " + encode(event) + b"\n\n")
    return out


class Parsed:
    """Validates the downstream protocol without filling missing fields."""

    def __init__(self, fmt, stream):
        self.fmt = fmt
        self.stream = stream
        self.parts = []
        self.counts = [None, None]
        self.finish = False
        self.done = not stream
        self.events = []
        self.errors = set()
        self.role = False
        self.plain = {}

    def _counts(self, usage, fields=("input_tokens", "output_tokens")):
        if usage:
            for i, key in enumerate(fields):
                if key in usage:
                    self.counts[i] = usage[key]

    def consume(self, raw: bytes) -> None:
        """Observes one JSON response or one incremental SSE data field."""
        if raw.strip() == b"[DONE]":
            if self.fmt == "chat":
                self.done = True
            return
        obj = json.loads(raw)
        if not isinstance(obj, dict):
            raise ValueError("invalid message")
        if not self.stream:
            self.plain = obj
        name = obj.get("type")
        if obj.get("error") or name in {
            "error",
            "response.failed",
            "response.incomplete",
        }:
            self.errors.add("errorEvent")
        if name:
            self.events.append(name)
        if self.fmt == "chat":
            self._counts(
                obj.get("usage"), ("prompt_tokens", "completion_tokens")
            )
            for row in obj.get("choices", []):
                message = row.get("delta" if self.stream else "message", {})
                self.role |= message.get("role") == "assistant"
                self._part(message.get("content"))
                self.finish |= row.get("finish_reason") == "stop"
        elif self.fmt == "messages":
            if name == "content_block_delta":
                self._part(obj["delta"].get("text"))
            if name == "message_start":
                self.role = obj["message"].get("role") == "assistant"
                self._counts(obj["message"].get("usage"))
            if not self.stream:
                self.role = obj.get("role") == "assistant"
                for part in obj.get("content", []):
                    self._part(part.get("text"))
            self._counts(obj.get("usage"))
            self.finish |= (
                obj.get("delta", obj).get("stop_reason") == "end_turn"
            )
            self.done |= name == "message_stop"
        elif self.fmt == "gemini":
            self._counts(
                obj.get("usageMetadata"),
                ("promptTokenCount", "candidatesTokenCount"),
            )
            for candidate in obj.get("candidates", []):
                content = candidate.get("content", {})
                self.role |= content.get("role") == "model"
                for part in content.get("parts", []):
                    self._part(part.get("text"))
                self.finish |= candidate.get("finishReason") == "STOP"
                self.done |= self.finish
        elif self.fmt == "responses":
            if name == "response.output_text.delta":
                self._part(obj["delta"])
            if not self.stream or name == "response.completed":
                body = obj["response"] if self.stream else obj
                self.done = True
                self.finish = body.get("status") == "completed"
                self._counts(body.get("usage"))
                text = ""
                for item in body.get("output", []):
                    self.role |= item.get("role") == "assistant"
                    for part in item.get("content", []):
                        text += part.get("text", "")
                if self.stream and text != "".join(self.parts):
                    self.errors.add("finalText")
                if not self.stream:
                    self._part(text)

    def _part(self, text):
        if text:
            self.parts.append(text)

    def issues(self) -> set[str]:
        """Returns only fixed categories, never the underlying data."""
        result = set(self.errors)
        if "".join(self.parts) != EXPECTED:
            result.add("text")
        if not self.role:
            result.add("role")
        if not self.finish or not self.done:
            result.add("terminal")
        if tuple(self.counts) != COUNTS:
            result.add("usage")
        if self.stream:
            if len(self.parts) < 2:
                result.add("incremental")
            if self.fmt == "messages":
                required = [
                    "message_start",
                    "content_block_start",
                    "content_block_delta",
                    "content_block_stop",
                    "message_delta",
                    "message_stop",
                ]
                if [
                    k for k in dict.fromkeys(self.events) if k in required
                ] != required:
                    result.add("order")
        return result
