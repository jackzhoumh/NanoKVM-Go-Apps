"""Private subscription queries, counter normalization and display snapshots."""

import re
import time
from decimal import Decimal
from urllib.parse import urlsplit

from . import transfer
from .codec import Rejected, decode, require

LIMIT = 64 * 1024
DECIMAL = ("B", "KB", "MB", "GB", "TB")
BINARY = ("B", "KiB", "MiB", "GiB", "TiB")
SCALES = {u: 1000**i for i, u in enumerate(DECIMAL)}
SCALES.update({u: 1024**i for i, u in enumerate(BINARY)})
UNITS = {"auto", *SCALES}
_FIELDS = {"used", "upload", "download", "total", "expire", "resetDay"}
_JMS = {
    "used": "/bw_counter_b",
    "total": "/monthly_bw_limit_b",
    "resetDay": "/bw_reset_day_of_month",
}
_UNKNOWN = "无法识别用量，请检查接口或自定义字段映射"


def _identity(api):
    url = urlsplit(api["url"])
    auth = tuple(
        sorted(
            (k.lower(), v.strip())
            for k, v in api["headers"].items()
            if k.lower() == "authorization" or k.lower().startswith("x-")
        )
    )
    return (
        url.hostname,
        url.port or 443,
        url.path or "/",
        url.query,
        auth,
    )


def validate(api: dict, *, detect: bool = False) -> None:
    """Rejects unsafe requests or incomplete parser settings before any I/O."""
    require(type(api) is dict)
    require(
        set(api)
        <= {
            "url",
            "headers",
            "format",
            "auto",
            "minutes",
            "mapping",
            "inputUnit",
            "timeUnit",
            "review",
        }
    )
    transfer.endpoint(api["url"])
    transfer.headers(api["headers"])
    names = {name.lower() for name in api["headers"]}
    require(len(names) == len(api["headers"]))
    require(names.isdisjoint({"if-none-match", "if-modified-since"}))
    require(type(api["auto"]) is bool)
    require(
        type(api["minutes"]) is int and 1 <= api["minutes"] <= 10080,
        "更新周期应为 1～10080 整分钟",
    )
    kind = api["format"]
    require(kind in ("jms", "json", "head") or detect and kind == "auto")
    if kind != "json":
        require(not {"inputUnit", "timeUnit", "mapping"}.intersection(api))
        return
    fields = api.get("mapping")
    require(type(fields) is dict and fields.keys() <= _FIELDS)
    require(
        "total" in fields
        and fields.keys() & {"used", "upload", "download"}
        in ({"used"}, {"upload", "download"}),
        "请提供总量和已用，或总量、上传与下载",
    )
    for path in fields.values():
        require(
            type(path) is str
            and path.startswith("/")
            and len(path) <= 192
            and path.count("/") <= 16
            and path.isprintable()
            and not re.search(r"~(?![01])", path),
            "请使用以 / 开头的字段路径",
        )
    require(len(set(fields.values())) == len(fields))
    require(
        api.get("inputUnit") in SCALES and api.get("timeUnit") in ("s", "ms")
    )


def check_sources(sources: list[dict]) -> None:
    """Checks display choices and rejects shared credentials across sources."""
    seen = set()
    for item in sources:
        require(item.get("usageDisplayUnit", "auto") in UNITS)
        if "usageApi" not in item:
            continue
        api = item["usageApi"]
        validate(api, detect=True)
        identity = _identity(api)
        require(identity not in seen, "该用量 API 已绑定其他订阅")
        seen.add(identity)


def configure(source: dict, changes: dict) -> bool:
    """Applies a partial private edit and reports whether a probe is required."""
    require(type(changes) is dict and "review" not in changes)
    old = source.get("usageApi", {})
    api = {"auto": True, "minutes": 10, "headers": {}, **old}
    # Never send a previously stored credential to a replacement URL.
    if "url" in changes:
        api["headers"] = {}
    identify = (
        not old
        or old.get("review")
        or bool(changes.keys() - {"auto", "minutes"})
    )
    if identify:
        api.pop("review", None)
        for key in ("mapping", "inputUnit", "timeUnit"):
            api.pop(key, None)
        api["format"] = "auto"
    api.update(changes)
    require(api.get("url"), "请填写用量查询地址")
    validate(api, detect=True)
    source["usageApi"] = api
    return bool(identify)


def _pointer(obj, path):
    for token in path[1:].split("/"):
        name = token.replace("~1", "/").replace("~0", "~")
        if type(obj) is list:
            require(re.fullmatch("0|[1-9][0-9]{0,5}", name), _UNKNOWN)
            index = int(name)
            require(index < len(obj), _UNKNOWN)
            obj = obj[index]
        else:
            require(type(obj) is dict and name in obj, _UNKNOWN)
            obj = obj[name]
    return obj


def _number(value, scale=1):
    require(type(value) in (int, float, str), _UNKNOWN)
    if type(value) is str:
        require(
            re.fullmatch(r"[0-9]{1,16}(?:[.][0-9]{1,12})?", value), _UNKNOWN
        )
    number = Decimal(str(value)) * scale
    require(0 <= number < 2**53, _UNKNOWN)
    if scale == 1:
        require(number == int(number), _UNKNOWN)
    count = int(number.to_integral_value())
    require(count < 2**53, _UNKNOWN)
    return count


def _counters(obj, fields, unit="B", timestamp="s"):
    result = {}
    for name, path in fields.items():
        value = _pointer(obj, path)
        if name == "expire":
            if value is None:
                continue
            number = _number(value) // (1000 if timestamp == "ms" else 1)
            require(number < 253402300800, _UNKNOWN)
        elif name == "resetDay":
            number = _number(value)
            require(1 <= number <= 31, _UNKNOWN)
        else:
            number = _number(value, SCALES[unit])
        result[name] = number
    if "used" not in result:
        result["used"] = result["upload"] + result["download"]
        require(result["used"] < 2**53, _UNKNOWN)
    return result


def _detect_json(obj):
    require(type(obj) is dict, _UNKNOWN)
    if {"bw_counter_b", "monthly_bw_limit_b"} <= obj.keys():
        return {"format": "jms"}
    for prefix, row in (("", obj), ("/data", obj.get("data"))):
        if type(row) is not dict:
            continue
        paths = {k: prefix + "/" + k for k in _FIELDS if k in row}
        if "used" in paths:
            paths.pop("upload", None)
            paths.pop("download", None)
        if {"u", "d", "transfer_enable"} <= row.keys():
            paths = {
                "upload": prefix + "/u",
                "download": prefix + "/d",
                "total": prefix + "/transfer_enable",
            }
            if "expired_at" in row:
                paths["expire"] = prefix + "/expired_at"
        if "total" in paths and (
            "used" in paths or {"upload", "download"} <= paths.keys()
        ):
            return {
                "format": "json",
                "mapping": paths,
                "inputUnit": "B",
                "timeUnit": "s",
            }
    raise Rejected(_UNKNOWN)


def query(api: dict, proxy: dict | None) -> dict:
    """Returns bounded counters and resolves the format of an auto candidate."""
    kind = api["format"]
    kwargs = {
        "limit": LIMIT,
        "fields": api["headers"],
        "proxy": proxy,
        "single": True,
    }
    url = api["url"]
    if kind == "head" or (
        kind == "auto" and not urlsplit(url).path.endswith("/getbwcounter.php")
    ):
        status, info, _ = transfer.request(url, method="HEAD", **kwargs)
        if 200 <= status < 300:
            result = transfer.userinfo(info)
            if {"upload", "download", "total"} <= result.keys():
                if kind == "auto":
                    api["format"] = "head"
                return result
        else:
            require(status in (405, 501), "用量接口拒绝请求")
        require(kind == "auto", "未取得有效用量响应头")
    status, _, raw = transfer.request(url, **kwargs)
    require(status == 200, "用量接口拒绝请求")
    obj = decode(raw, LIMIT)
    if kind == "auto":
        api.update(_detect_json(obj))
        validate(api)
    if api["format"] == "jms":
        return _counters(obj, _JMS)
    return _counters(obj, api["mapping"], api["inputUnit"], api["timeUnit"])


def _amount(value, unit, decimal):
    if value is None:
        return "未知"
    if unit == "auto":
        choices = DECIMAL if decimal else BINARY
        unit = next((u for u in reversed(choices) if value >= SCALES[u]), "B")
    text = f"{value / SCALES[unit]:.2f}".rstrip("0").rstrip(".")
    if value and text == "0":
        text = "<0.01"
    return f"{text} {unit}"


def display(info: dict, unit: str, decimal: bool) -> dict:
    """Formats both UIs from the same raw bytes, preserving unknowns."""
    used = info.get("used")
    if used is None and {"upload", "download"} <= info.keys():
        used = info["upload"] + info["download"]
    total = info.get("total")
    left = ratio = None
    if used is not None and total is not None:
        left = total - used
        if total:
            ratio = round(100 * used / total, 2)
    return {
        "used": _amount(used, unit, decimal),
        "total": _amount(total, unit, decimal),
        "balance": _amount(None if left is None else abs(left), unit, decimal),
        "over": left is not None and left < 0,
        "percent": ratio,
    }


class Reading:
    """Volatile samples and a single monotonic deadline for one source."""

    def __init__(self):
        self.header = {}
        self.etag = None
        self.sample = {}
        self.error = None
        self.failures = 0
        self.due = None
        self.next_at = None

    def schedule(self, api: dict, immediate: bool = False) -> None:
        """Starts the next period at completion, coalescing missed ticks."""
        self.due = self.next_at = None
        if api and api["auto"] and not api.get("review"):
            delay = 0 if immediate else api["minutes"] * 60 * (2**self.failures)
            self.due = time.monotonic() + delay
            self.next_at = time.time() + delay

    def success(self, api: dict, sample: dict) -> None:
        """Publishes one complete result and clears retry state."""
        self.sample = sample
        self.error = None
        self.failures = 0
        self.schedule(api)

    def failure(self, api: dict, message: str) -> None:
        """Retains the previous result and backs off only this source."""
        self.error = message
        self.failures = min(4, self.failures + 1)
        self.schedule(api)

    def project(self, source: dict, default: str) -> dict:
        """Projects display values without publishing private request fields."""
        api = source.get("usageApi", {})
        header = {
            "values": source.get("usage") or {},
            "at": source.get("usageAt", 0),
        }
        recent = max(
            header, self.header, self.sample, key=lambda r: r.get("at", 0)
        )
        info = recent["values"]
        unit = source.get("usageDisplayUnit", default)
        origin = "subscription" if info else None
        public = None
        if api:
            if recent is self.sample:
                origin = api["format"]
            public = {
                k: api[k]
                for k in (
                    "minutes",
                    "auto",
                    "format",
                    "mapping",
                    "inputUnit",
                    "timeUnit",
                    "review",
                )
                if k in api
            }
            public.update(
                host=urlsplit(api["url"]).netloc,
                error=self.error,
                nextAt=self.next_at,
                lastSuccess=self.sample.get("at"),
            )
        return {
            "usageApi": public,
            "usageDisplayUnit": source.get("usageDisplayUnit", "inherit"),
            "usage": info,
            "usageOrigin": origin,
            "usageAt": recent["at"] or None,
            "usageDisplay": display(info, unit, origin == "jms"),
            "viaProbe": source.get("viaProbe") if source.get("url") else None,
        }
