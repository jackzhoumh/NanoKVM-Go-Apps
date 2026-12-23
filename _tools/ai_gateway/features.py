"""Independent probes for tool calls, images, history and accounting."""

from __future__ import annotations

import base64
import json
import struct
import zlib
from collections.abc import Iterator
from typing import TYPE_CHECKING

from .contracts import FORMATS, encode
from .runtime import PROVIDERS

if TYPE_CHECKING:
    from .traffic import Lab

CASES = ("tools", "image", "details", "reference")
NAME = "double_n"
CALL = "call_probe"
REFERENCE = "resp_probe"


def _pixel():
    """Creates a synthetic opaque pixel in memory. No file or metadata."""

    def chunk(tag, content):
        return (
            struct.pack(">I", len(content))
            + tag
            + content
            + struct.pack(">I", zlib.crc32(tag + content))
        )

    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    blob = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(bytes(4)))
        + chunk(b"IEND", b"")
    )
    return base64.b64encode(blob).decode()


def _image(fmt):
    data = _pixel()
    url = "data:image/png;base64," + data
    if fmt == "gemini":
        return dict(inlineData=dict(mimeType="image/png", data=data))
    if fmt == "messages":
        return dict(
            type="image",
            source=dict(type="base64", media_type="image/png", data=data),
        )
    if fmt == "chat":
        return dict(type="image_url", image_url=dict(url=url))
    return dict(type="input_image", image_url=url)


def _tools(fmt):
    schema = dict(
        type="object", properties=dict(n=dict(type="integer")), required=["n"]
    )
    decl = dict(name=NAME, description="Double n", parameters=schema)
    args = dict(n=2)
    function = dict(name=NAME, arguments=encode(args).decode())
    if fmt == "gemini":
        call = dict(functionCall=dict(name=NAME, args=args))
        reply = dict(functionResponse=dict(name=NAME, response=dict(result=4)))
        return [dict(functionDeclarations=[decl])], [
            dict(role="model", parts=[call]),
            dict(role="user", parts=[reply]),
        ]
    if fmt == "messages":
        tool = dict(name=NAME, description="Double n", input_schema=schema)
        call = dict(type="tool_use", id=CALL, name=NAME, input=args)
        reply = dict(type="tool_result", tool_use_id=CALL, content="4")
        return [tool], [
            dict(role="assistant", content=[call]),
            dict(role="user", content=[reply]),
        ]
    if fmt == "chat":
        call = dict(type="function", id=CALL, function=function)
        return [dict(type="function", function=decl)], [
            dict(role="assistant", tool_calls=[call]),
            dict(role="tool", tool_call_id=CALL, content="4"),
        ]
    return [dict(type="function", **decl)], [
        dict(type="function_call", call_id=CALL, **function),
        dict(type="function_call_output", call_id=CALL, output="4"),
    ]


def _turns(fmt, doc):
    field = dict(responses="input", gemini="contents").get(fmt, "messages")
    return doc[field]


def extend(case: str, fmt: str, raw: bytes) -> bytes:
    """Adds one independent feature to an ordinary client request."""
    doc = json.loads(raw)
    turns = _turns(fmt, doc)
    if case == "reference":
        doc["previous_response_id"] = REFERENCE
    elif case == "tools":
        doc["tools"], turns[1:2] = _tools(fmt)
    elif case == "image":
        if fmt == "gemini":
            turns[-1]["parts"].append(_image(fmt))
        else:
            item = turns[-1]
            typ = "input_text" if fmt == "responses" else "text"
            item["content"] = [
                dict(type=typ, text=item["content"]),
                _image(fmt),
            ]
    return encode(doc)


def _objects(data):
    if isinstance(data, dict):
        yield data
        for item in data.values():
            yield from _objects(item)
    elif isinstance(data, list):
        for item in data:
            yield from _objects(item)


def _pair(fmt, turns):
    blocks = list(_objects(turns))
    if fmt == "gemini":
        call = next(b["functionCall"] for b in blocks if "functionCall" in b)
        out = next(
            b["functionResponse"] for b in blocks if "functionResponse" in b
        )
        return (
            call["name"] == out["name"] == NAME
            and call.get("id") == out.get("id")
            and call["args"] == {"n": 2}
            and "4" in str(out["response"])
        )
    if fmt == "messages":
        call = next(b for b in blocks if b.get("type") == "tool_use")
        out = next(b for b in blocks if b.get("type") == "tool_result")
        return (
            call["name"] == NAME
            and call["input"] == {"n": 2}
            and call["id"]
            and call["id"] == out["tool_use_id"]
            and "4" in str(out["content"])
        )
    if fmt == "chat":
        call = next(b for b in blocks if b.get("type") == "function")
        out = next(b for b in blocks if b.get("role") == "tool")
        linked = call["id"] and call["id"] == out["tool_call_id"]
        function = call["function"]
        value = out["content"]
    else:
        function = next(b for b in blocks if b.get("type") == "function_call")
        out = next(b for b in blocks if b.get("type") == "function_call_output")
        linked = function["call_id"] and function["call_id"] == out["call_id"]
        value = out["output"]
    return (
        linked
        and function["name"] == NAME
        and json.loads(function["arguments"]) == {"n": 2}
        and "4" in str(value)
    )


def preserved(case: str, fmt: str, doc: dict) -> bool:
    """Checks only the relevant upstream feature, never executes a tool."""
    try:
        if case == "reference":
            return doc.get("previous_response_id") == REFERENCE
        turns = _turns(fmt, doc)
        if case == "image":
            if fmt == "gemini":
                for part in turns[-1]["parts"]:
                    blob = part.get("inlineData", part.get("inline_data", {}))
                    mime = blob.get("mimeType", blob.get("mime_type"))
                    if mime == "image/png" and blob.get("data") == _pixel():
                        return True
                return False
            want = _image(fmt)
            if fmt == "chat":
                return any(
                    b.get("url") == want["image_url"]["url"]
                    and b.get("detail", "auto") == "auto"
                    for b in _objects(turns)
                )
            return any(
                all(obj.get(k) == v for k, v in want.items())
                for obj in _objects(turns)
            )
        if case == "tools":
            for decl in _objects(doc["tools"]):
                if decl.get("name") != NAME:
                    continue
                schema = (
                    decl.get("parameters")
                    or decl.get("input_schema")
                    or decl.get("parametersJsonSchema")
                    or {}
                )
                field = schema.get("properties", {}).get("n", {})
                if field.get(
                    "type", ""
                ).lower() == "integer" and "n" in schema.get("required", []):
                    return bool(_pair(fmt, turns))
            return False
        return True
    except (LookupError, AttributeError, StopIteration, TypeError, ValueError):
        return False


def add_detail(fmt: str, obj: dict) -> None:
    """Adds cached input and reasoning subsets with fixed totals."""
    if fmt == "gemini":
        usage = obj.get("usageMetadata")
        if usage and "totalTokenCount" in usage:
            usage.update(
                cachedContentTokenCount=3,
                thoughtsTokenCount=2,
                candidatesTokenCount=5,
            )
        return
    if fmt == "messages":
        usage = obj.get("message", obj).get("usage")
        if usage and "input_tokens" in usage:
            usage.update(input_tokens=10, cache_read_input_tokens=3)
        return
    usage = obj.get("response", obj).get("usage")
    if usage:
        if fmt == "chat":
            usage.update(
                prompt_tokens_details=dict(cached_tokens=3),
                completion_tokens_details=dict(reasoning_tokens=2),
            )
        else:
            usage.update(
                input_tokens_details=dict(cached_tokens=3),
                output_tokens_details=dict(reasoning_tokens=2),
            )


def details(fmt: str, obj: dict) -> tuple[int | None, int | None]:
    """Reads detail fields, leaving absent data unknown."""
    if fmt == "gemini":
        usage = obj.get("usageMetadata", {})
        return usage.get("cachedContentTokenCount"), usage.get(
            "thoughtsTokenCount"
        )
    usage = obj.get("usage") or {}
    if fmt == "messages":
        return usage.get("cache_read_input_tokens"), None
    keys = ("prompt", "completion") if fmt == "chat" else ("input", "output")
    return tuple(
        (usage.get(k + "_tokens_details") or {}).get(field)
        for k, field in zip(keys, ("cached_tokens", "reasoning_tokens"))
    )


def features(lab: Lab) -> Iterator[dict]:
    """Tests advanced inputs and accounting in ordinary client calls."""
    for case in CASES:
        for dst in PROVIDERS:
            sources = FORMATS if dst != "xai" else ("responses",)
            for src in sources:
                if case == "reference" and not (
                    src == "responses" and dst in {"responses", "xai"}
                ):
                    continue
                yield dict(
                    src=src,
                    dst=dst,
                    case=case,
                    rows=[
                        lab.request(src, dst, False, n % 2, case)
                        for n in range(30)
                    ],
                )
