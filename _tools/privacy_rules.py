"""Content and manifest checks shared by the tree, Git index and ZIP scans."""

from __future__ import annotations

import base64
import hashlib
import io
import ipaddress
import json
import re
from pathlib import Path
from typing import BinaryIO

_OCTET = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
_IPV6 = re.compile(
    r"(?<![\w:])[\da-f:]{1,37}:[\da-f:]{1,4}(?![\w:])", re.IGNORECASE
)
_PRIVATE_FIELD = (
    r"(?:[a-z0-9]+[-_])*(?:pass(?:word|wd)|(?:client[-_]?)?secret|"
    r"(?:(?:access|refresh|auth|id|session|api)[-_]?)?token|"
    r"(?:api|private|access|secret|mcp|auth|app|client|signing)[-_]?key|"
    r"authorization|cookie|user(?:[-_]?name)?|author|full[-_]?name|"
    r"account(?:[-_]?name)?|login|serial(?:[-_]?number)?|device[-_]?id|"
    r"host[-_]?name|ssid|用户名|账号|姓名|密码|密钥|序列号)"
)
_PRIVATE_NAME = re.compile(_PRIVATE_FIELD, re.IGNORECASE)
# Only registered device paths may resemble a local home directory.
_DEVICE_HOME = (
    r"(?-i:home/ai-dashboard)(?=:/run/ai-dashboard-info/ai-dashboard-usage:norbind)|"
    r"(?-i:home/ai-dashboard(?:/(?:admin(?:/device[.]key)?|data(?:/logs)?|history))?/?)"
    r"(?=$|[\s`'\"),，。、])|"
    r"(?-i:home/(?:voice-record|clash-go|dice-go|monitor-go|pet-go|"
    r"(?:voice-record/(?:admin|data|recordings)|clash-go/(?:admin|data|recovery)"
    r"|(?:dice-go|monitor-go|pet-go)/(?:admin|data|history))"
    r"(?:/[a-zA-Z0-9_-]+(?:\.[a-zA-Z0-9_-]+)*)*)"
    r"/?)(?=:/run/voice-record-mcp/usage:norbind|:/run/dice-go-info/dice-usage:norbind|:/run/monitor-go-info/monitor-usage:norbind|:/run/pet-go-info/pet-usage:norbind|$|[\s`'\"),，。、])"
)
_RULES = {
    "本机路径，改用工程相对路径": (
        rf"(?<![\w/])(?:/(?!{_DEVICE_HOME})"
        r"(?:home|Users|root|tmp|var/tmp|private/var|"
        r"mnt|media|workspace|workspaces|Volumes|builds)/[^\s*]|"
        r"[a-z]:[\\/]|\\\\[\w.-]+\\[\w$]|file:/{2,3}[^\s/])"
    ),
    "时间记录，移除真实日期和时间": (
        r"(?<![a-z0-9])(?:19|20)\d\d[-./_年:]"
        r"(?:0?[1-9]|1[0-2])[-./_月:](?:0?[1-9]|[12]\d|3[01])(?!\d)|"
        r"(?<![a-z0-9])(?:19|20)\d\d(?:0[1-9]|1[0-2])"
        r"(?:0[1-9]|[12]\d|3[01])(?:[T_-]?\d{6})?(?![a-z0-9])|"
        r"(?<![\w\[])(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?(?![\w\]])|"
        r"\b(?:timestamp|created_at|updated_at|mtime)\b[\x22'\s:=]+"
        r"[1-9]\d{9,18}\b"
    ),
    "邮件地址，删除个人联系方式": (
        r"(?<![\w.+-])[\w.+-]{1,64}@[\w.-]+\.[a-z]{2,}\b"
    ),
    "设备地址，改用部署时配置": (
        rf"(?<![\w.])(?:{_OCTET}\.){{3}}{_OCTET}(?![\w.])|"
        r"(?<![a-f\d])(?:[a-f\d]{2}[:-]){5}[a-f\d]{2}(?![a-f\d])"
    ),
    "身份或凭据，移除实际值并改用运行时注入": (
        rf"(?<!\w){_PRIVATE_FIELD}[\x22']?\s*[:=]\s*"
        r"(?:[\x22'][^\s\x22']|"
        r"(?!(?:true|false|null|none)\b)[\w./+@-]+(?=\s|[,;&}]|$))|"
        r"\b(?:bearer|basic)\s+[a-z0-9._~+/=-]{8,}|"
        r"\b[a-z][\w+.-]{0,20}://[^/\s]+@|"
        r"-----BEGIN (?:\w+ )*PRIVATE KEY-----|"
        r"\b(?:gh[pousr]_[a-z0-9]{20,}|github_pat_[\w]{20,}|"
        r"sk-[a-z0-9_-]{16,}|(?:AKIA|ASIA)[A-Z0-9]{16}|"
        r"eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,})"
    ),
}
_PATTERNS = {
    message: re.compile(pattern, re.IGNORECASE)
    for message, pattern in _RULES.items()
}
_PRIVATE_FILE = re.compile(
    r"(?:\.env(?:rc|\..*)?|(?:credentials|secrets)(?:\..*)?|"
    r"\.(?:git-credentials|netrc|npmrc|pypirc)|_netrc|"
    r"id_(?:rsa|ed25519|ecdsa)|.*\.(?:pem|key|p12|pfx|jks))",
    re.IGNORECASE,
)
_APP_ID_PREFIX = "io.github.jackzhoumh."
_CREATOR = "Zhou Minghao"
APP_NAME = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
_BLOCK_SIZE = 128 * 1024
_OVERLAP = 512


def text_issues(text: str) -> set[str]:
    """Returns rule descriptions only. Matched values never leave this API."""
    problems = {
        message
        for message, pattern in _PATTERNS.items()
        if pattern.search(text)
    }
    for match in _IPV6.finditer(text):
        if match.group().count(":") < 2:
            continue
        try:
            ipaddress.IPv6Address(match.group())
        except ValueError:
            continue
        problems.add("设备地址，改用部署时配置")
        break
    return problems


def path_issues(name: str) -> set[str]:
    """Checks names, including credentials with empty file contents."""
    problems = text_issues(name)
    if any(_PRIVATE_FILE.fullmatch(part) for part in name.split("/")):
        problems.add("敏感配置文件，移出工程并改用部署配置")
    if not name.isprintable():
        problems.add("文件名含控制字符，请重命名")
    return problems


def _image_metadata(header: bytes, block: bytes) -> bool:
    """Recognizes image metadata containers, including compressed text."""
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return any(
            tag in block
            for tag in (b"tIME", b"eXIf", b"iTXt", b"tEXt", b"zTXt")
        )
    if header.startswith((b"\xff\xd8", b"RIFF")):
        return any(
            tag in block
            for tag in (b"Exif\0\0", b"EXIF", b"XMP ", b"xap/1.0/", b"IPTC")
        )
    return False


# Three.js r188 documentation includes dated article URLs, a file URL
# scheme example and material descriptions resembling HTTP auth headers.
_THREE_CORE = (
    "d1b39908842386771ba74ea324af1e0e9778f9c3667a95fb2e4bef07038519a7",
    {
        "时间记录，移除真实日期和时间",
        "本机路径，改用工程相对路径",
        "身份或凭据，移除实际值并改用运行时注入",
    },
)

# Reviewed upstream literals only. A different path or byte restarts full
# enforcement, including in Git blobs and nested application members.
_REVIEWED = {
    "dice-go/assets/web/three.core.js": _THREE_CORE,
    "pet-go/assets/web/three.core.js": _THREE_CORE,
    # Upstream API version identifiers and Go pseudo-versions. Every byte
    # is pinned so unrelated dates still trigger a fresh review on changes.
    # Exact model identifiers include a version suffix from GenAI Prices.
    "ai-dashboard/assets/limits.json": (
        "4d9bfdfbeae122d782a9a2720b9df0532ebf1be479bfbff6806c9cae57a393d7",
        {"时间记录，移除真实日期和时间"},
    ),
    "ai-dashboard/native/reports.go": (
        "192424364643e31da475ea6a6e76bd266a8ae436eec57ed1f9e16cc2eca2b6a1",
        {"时间记录，移除真实日期和时间"},
    ),
    "ai-dashboard/native/relay.go": (
        "ca1ac8202879a8699503b84bc4f8c2387bd011fb2f2ca9a1d5dda5528f246117",
        {"时间记录，移除真实日期和时间"},
    ),
    "ai-dashboard/native/go.sum": (
        "acf15587da27302a0139df33c645b532e66e4c36391d8306951fe7f6172410e9",
        {"时间记录，移除真实日期和时间"},
    ),
    # Reviewed trimpath Go ARMv7 builds. Includes X.509 certificate constraints,
    # loopback / reserved literals, protocol and price versions, machine code
    # adjoining colon or slash bytes. A single-byte drift disables the entry.
    "ai-dashboard/assets/bin/relay-armv7": (
        "45dff6b4fa05c053b787a2c6e88a6668810a47db78f69c5e14bf9b290c235b6c",
        {
            # A NUL-stripped Go runtime table resembles an email address.
            # The original bytes are disjoint and contain no address.
            "邮件地址，删除个人联系方式",
            "时间记录，移除真实日期和时间",
            "本机路径，改用工程相对路径",
            "设备地址，改用部署时配置",
            "身份或凭据，移除实际值并改用运行时注入",
        },
    ),
    # idevice 0.1.69 RemotePairing uses a fixed example link address.
    # The same literal also matches the time pattern on both architectures.
    "monitor-go/assets/bin/ios-aarch64": (
        "5ab90182e213a5e928cdf8e3dd84b7d2a8bcaa8f7204af9326566a34ab1bebbc",
        {"时间记录，移除真实日期和时间", "设备地址，改用部署时配置"},
    ),
    "monitor-go/assets/bin/ios-armv7": (
        "18444b6f3b7d187b4da1de05e8e231a7f1d7e66ef48040ad580d30d0856e2a9f",
        {"时间记录，移除真实日期和时间", "设备地址，改用部署时配置"},
    ),
    # Module docstring parsed as an HTTP authentication header.
    "dice-go/icepool/evaluator/basic.py": (
        "d7585d4d810021156234052d8565ada3040b290a71eb933c2ad6fa688bc7a4ec",
        {"身份或凭据，移除实际值并改用运行时注入"},
    ),
    # Reference article URLs in the physics engine comments.
    "dice-go/assets/web/cannon-es.js": (
        "f0700cbd3a482954949b9d58c1b0f76dcc74767750297647a39d8c40dd63d37c",
        {"时间记录，移除真实日期和时间"},
    ),
    # D3 format regex and constant dates in ISO parsing feature tests.
    "dice-go/assets/web/d3.min.js": (
        "912111098ea99503a6f4967361d2bbdc9dbf58cf9c678c8e27e5b02d1a07f0c1",
        {"本机路径，改用工程相对路径", "时间记录，移除真实日期和时间"},
    ),
}


# Accepted exclusively for auditing indexed blobs during an upgrade.
_INDEX_PINS = {
    "monitor-go/assets/NOTICES": (
        "13aef8d719a77dbfcde5f499bc7c9db3f71b4af349ecf7e32d87bf0b287f7295"
    ),
    "dice-go/assets/licenses/d3": (
        "3e6849627f74ff73c257a3ae1efb574015d94fc1035c05ec3c15805165efcbc4"
    ),
    "dice-go/assets/web/d3.min.js": (
        "f2094bbf6141b359722c4fe454eb6c4b0f0e42cc10cc7af921fc158fceb86539"
    ),
    "ai-dashboard/assets/limits.json": (
        "533eafb627fb044decbff303d802edbd6dcea7336e63906b2989ded1ce12bad2"
    ),
    "ai-dashboard/native/go.sum": (
        "f6a62a796656993362d52b1a81ab4062aa100f68d8cee71d9d0854056c893fbd"
    ),
    "ai-dashboard/assets/bin/relay-armv7": (
        "fa2f99a7fe0fba8eb19934fa576da48e0af6790612521d2e4a578927a27a8a0f"
    ),
    "monitor-go/assets/bin/ios-armv7": (
        "2df9474a8d0a7dd320e71752a74b1fe4be09a5e15419956097166620ec8a00c1"
    ),
    "monitor-go/assets/bin/ios-aarch64": (
        "9b73f4525cdc20fff990db4712e6e1725c0404a262525c97e06f4b5634be6d0f"
    ),
}
_LICENSES = json.loads(Path(__file__).with_name("licenses.json").read_bytes())


def content_issues(
    stream: BinaryIO, name: str = "", *, indexed: bool = False
) -> set[str]:
    """Checks each snapshot against the registered upstream license bytes."""
    if name in {
        "docs/screenshots/web-menus.html",
        "docs/screenshots/touchscreen-menus.html",
    }:
        return _gallery_issues(stream)
    prior = _INDEX_PINS.get(name) if indexed else None
    entry = _LICENSES.get(name)
    if not entry:
        return _scan(stream, name, prior=prior)
    data = stream.read(4 * 1024**2 + 1)
    digest = hashlib.sha256(data).hexdigest()
    if len(data) > 4 * 1024**2 or digest not in (entry["sha256"], prior):
        issues = _scan(io.BytesIO(data), name) | _scan(stream, name)
        return issues | {"上游许可原件摘要不符，请复核来源"}
    if "ranges" not in entry:
        return set()
    raw = bytearray(data)
    last = 0
    for a, b in entry["ranges"]:
        if not last <= a < b <= len(data):
            return {"许可段落范围无效"}
        raw[a:b] = b" " * (b - a)
        last = b
    return _scan(io.BytesIO(raw), name, digest, prior)


def _gallery_issues(stream: BinaryIO) -> set[str]:
    """Checks the HTML and each embedded PNG for both snapshot sources."""
    data = stream.read(32 * 1024**2 + 1)
    if len(data) > 32 * 1024**2:
        return {"图库超过检查上限"}
    issues = set()
    try:
        start, marker, tail = data.decode().partition("const data=")
        items, end = json.JSONDecoder(
            object_pairs_hook=_unique_fields
        ).raw_decode(tail)
        if not marker or not isinstance(items, dict) or not items:
            raise ValueError()
        issues.update(text_issues(start + tail[end:]))
        seen = set()
        for key, row in items.items():
            if not isinstance(row, dict):
                raise TypeError()
            encoded = row.pop("img")
            issues.update(
                text_issues(key + json.dumps(row, ensure_ascii=False))
            )
            if encoded.startswith("@"):
                if encoded[1:] not in seen:
                    raise ValueError()
                continue
            raw = base64.b64decode(encoded, validate=True)
            if not raw.startswith(b"\x89PNG\r\n\x1a\n") or not raw.endswith(
                b"IEND\xaeB\x60\x82"
            ):
                raise ValueError()
            issues.update(_scan(io.BytesIO(raw), key))
            seen.add(key)
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        issues.add("图库数据损坏或图片引用无效")
    return issues


def _scan(
    stream: BinaryIO,
    name: str,
    source_hash: str = "",
    prior: str | None = None,
) -> set[str]:
    """Scans bounded overlapping blocks of text and binary resources."""
    problems = set()
    review = _REVIEWED.get(name)
    digest = hashlib.sha256() if review else None
    previous = b""
    header = b""
    while chunk := stream.read(_BLOCK_SIZE):
        if digest:
            digest.update(chunk)
        header = header or chunk[:16]
        block = previous + chunk
        if header.startswith((b"PK\x03\x04", b"PK\x05\x06")):
            problems.add("移除嵌套或改名的 ZIP，单独检查正式发布包")
        if _image_metadata(header, block):
            problems.add("图片包含附加元数据，请清理后重新导出")
        problems.update(text_issues(block.decode("utf-8", errors="replace")))
        if b"\0" in block:
            # Include wide strings embedded at either byte alignment.
            wide = block.replace(b"\0", b"").decode("utf-8", errors="replace")
            problems.update(text_issues(wide))
        previous = block[-_OVERLAP:]
    if review and digest:
        # Both the index and the working tree are checked. Accept only the
        # enumerated reviewed builds, never a prefix or an arbitrary version.
        pins = (review[0], prior)
        if (source_hash or digest.hexdigest()) in pins:
            problems.difference_update(review[1])
    return problems


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Rejects duplicate fields before a later value can hide an earlier one."""
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate field")
    return result


def manifest_issues(data: bytes, app_name: str) -> tuple[dict, set[str]]:
    """Checks the SDK contract, project publisher and private configuration."""
    try:
        manifest = json.loads(
            data.decode("utf-8"), object_pairs_hook=_unique_fields
        )
    except (ValueError, RecursionError):
        return {}, {"清单无法解析，请检查 UTF-8、JSON 及重复字段"}
    if not isinstance(manifest, dict):
        return {}, {"清单必须是 JSON 对象"}

    # Check decoded values as well as the original, possibly escaped JSON.
    problems = text_issues(json.dumps(manifest, ensure_ascii=False))
    for key in ("app_id", "name", "version", "creator", "create_time"):
        value = manifest.get(key)
        if not isinstance(value, str) or not value.strip():
            problems.add("请补齐 SDK 必填的非空字符串字段")
    expected_id = _APP_ID_PREFIX + app_name.replace("-", "_")
    if (
        not APP_NAME.fullmatch(app_name)
        or manifest.get("app_id") != expected_id
    ):
        problems.add("请核对 app_id 的项目命名空间及应用目录名")
    if manifest.get("creator") != _CREATOR:
        problems.add("请使用项目清单模板指定的 creator")
    if manifest.get("name") == "<display_name>":
        problems.add("请将清单模板中的 name 替换为应用显示名称")
    if manifest.get("create_time") != "unspecified":
        problems.add("请将 create_time 设为 unspecified")

    env = manifest.get("env", {})
    if not isinstance(env, dict):
        problems.add("请将 env 声明为对象")
        return manifest, problems
    for key, spec in env.items():
        if not isinstance(spec, dict):
            problems.add("请将环境变量配置声明为对象")
            continue
        private = spec.get("secret") or _PRIVATE_NAME.fullmatch(key)
        populated = any(
            spec.get(k) not in (None, "") for k in ("value", "default")
        )
        if private and populated:
            problems.add("清除敏感环境变量的预填值及默认值")
    return manifest, problems
