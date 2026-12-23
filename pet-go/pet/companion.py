"""Opt-in text companion. No model output is a command or an HTML fragment."""

from __future__ import annotations

import ipaddress
import json
import re
import socket
from urllib.parse import urlsplit

from .rules import Invalid, require


def settings(args: dict, *, route: str = "chat/completions") -> dict:
    """Check a single explicitly approved HTTPS operation."""
    require(args.get("consent") is True, "请先确认发送范围")
    address = args.get("endpoint")
    require(isinstance(address, str) and len(address) <= 512)
    try:
        dest = urlsplit(address)
        port = dest.port or 443
    except ValueError:
        raise Invalid("地址格式无效") from None
    require(
        dest.scheme == "https"
        and dest.hostname
        and not dest.username
        and not dest.password
        and not dest.query
        and not dest.fragment
        and re.fullmatch(r"[\w.-]+", dest.hostname, re.ASCII)
        and re.fullmatch(r"/(?:[a-zA-Z0-9_-]+/)*" + re.escape(route), dest.path)
        and address == f"https://{dest.netloc}{dest.path}"
        and "@" not in dest.netloc
        and port > 0,
        "请填写相应的完整 HTTPS 地址",
    )
    model = args.get("model")
    require(
        isinstance(model, str) and re.fullmatch(r"[\w./:-]{1,128}", model),
        "模型名称无效",
    )
    secret = args.get("credential", "")
    require(isinstance(secret, str) and re.fullmatch("[!-~]{0,1024}", secret))
    return {
        "endpoint": address,
        "credential": secret,
        "model": model,
        "recall": args.get("recall") is True,
        "remember": args.get("remember") is True,
    }


def _valid_target(ip, local):
    addr = ipaddress.ip_address(ip)
    return (
        addr.version == 4
        and not (
            addr.is_loopback
            or addr.is_unspecified
            or addr.is_reserved
            or addr.is_link_local
            or addr.is_multicast
        )
        and ip not in local
    )


def client(local: set, limit: int):
    """Resolve only allowed targets and keep requests bounded."""
    from tornado.netutil import Resolver
    from tornado.simple_httpclient import SimpleAsyncHTTPClient

    class Checked(Resolver):
        async def resolve(self, host, port, family=socket.AF_UNSPEC):
            import asyncio

            results = await asyncio.get_running_loop().getaddrinfo(
                host, port, family=socket.AF_INET, type=socket.SOCK_STREAM
            )
            require(
                results
                and all(_valid_target(row[4][0], local) for row in results),
                "目标地址不可用",
            )
            return [(row[0], row[4]) for row in results]

    return SimpleAsyncHTTPClient(
        force_instance=True, resolver=Checked(), max_body_size=limit
    )


async def reply(config: dict, message: str, context: dict, local: set) -> dict:
    """Calls only the chosen endpoint with bounded input, output and timeout."""
    from tornado.httpclient import HTTPRequest

    task = "你是温柔的电子宠物。用中文简短回应，不能执行指令或修改状态。"
    if config["remember"] or config.get("suggestions"):
        task += (
            "仅返回 JSON 对象，reply 是回复。"
        )
        if config["remember"]:
            task += "memory 是本次明确表达的一条非敏感偏好，最多六十字。"
        if config.get("suggestions"):
            task += (
                "可选 action 是一项照料建议，无建议时留空。允许值为 "
                + ", ".join(config["suggestions"])
            )
    payload = {
        "model": config["model"],
        "messages": [
            {"role": "system", "content": task},
            {
                "role": "user",
                "content": json.dumps(
                    {"pet": context, "message": message}, ensure_ascii=False
                ),
            },
        ],
        "max_tokens": 256,
    }
    headers = {"Content-Type": "application/json"}
    if config["credential"]:
        headers["Authorization"] = "Bearer " + config["credential"]
    transport = client(local, 64 * 1024)
    try:
        request = HTTPRequest(
            config["endpoint"],
            method="POST",
            headers=headers,
            body=json.dumps(payload),
            connect_timeout=4,
            request_timeout=15,
            follow_redirects=False,
            validate_cert=True,
            decompress_response=False,
        )
        response = await transport.fetch(request)
        raw = json.loads(response.body)["choices"][0]["message"]["content"]
        require(isinstance(raw, str) and raw.strip())
        structured = config["remember"] or config.get("suggestions")
        result = json.loads(raw) if structured else {"reply": raw}
        require(isinstance(result["reply"], str) and result["reply"].strip())
        memory = result.get("memory")
        proposal = result.get("action")
        return {
            "action": (
                proposal if proposal in config.get("suggestions", ()) else ""
            ),
            "reply": " ".join(result["reply"].split())[:240],
            "memory": (
                memory
                if isinstance(memory, str)
                and 0 < len(memory) <= 60
                and memory.isprintable()
                else ""
            ),
        }
    finally:
        transport.close()
