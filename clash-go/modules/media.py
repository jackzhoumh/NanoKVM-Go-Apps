"""Opt-in public service evidence with a private test selector."""

import ipaddress
import re
import secrets
import time
from urllib.parse import urlsplit

from shared import webport

from . import transfer
from .codec import decode, require

SELECTOR = "CLASH-PROBE"

# Service label, approved HTTPS page, evidence marker, region field.
TARGETS = {
    "netflix": (
        "Netflix",
        "www.netflix.com/",
        "netflix",
        "requestCountry|geoCountry",
    ),
    "disney": (
        "Disney Plus",
        "www.disneyplus.com/",
        "disney",
        "countryCode|locationCountry",
    ),
    "max": ("HBO Max", "www.max.com/", "isUserOutOfRegion", "userCountry"),
    "youtube": ("YouTube Premium", "m.youtube.com/premium", "youtube", "GL"),
    "tvb": (
        "TVB Anywhere+",
        "uapisfm.tvbanywhere.com.sg/geoip/check/platform/android",
        "allow_in_this_country",
        "country|country_code",
    ),
    "prime": (
        "Amazon Prime Video",
        "www.primevideo.com/",
        "primevideo|prime video",
        "currentTerritory",
    ),
    "dazn": ("DAZN", "www.dazn.com/", "dazn", "DetectedCountry|countryCode"),
    "paramount": (
        "Paramount Plus",
        "www.paramountplus.com/",
        "paramount",
        "userCountry|countryCode",
    ),
    "discovery": (
        "Discovery Plus",
        "www.discoveryplus.com/",
        "discovery",
        "countryCode|territory",
    ),
    "bilibili": (
        "Bilibili",
        "api.bilibili.com/x/web-interface/zone",
        "country_code",
        "country_code|country",
    ),
    "google": ("Google", "www.google.com/", "google", "countryCode|gl"),
    "openai": (
        "OpenAI",
        "chatgpt.com/",
        "chatgpt|openai",
        "countryCode|geoCountry",
    ),
    "claude": (
        "Claude",
        "claude.ai/",
        "anthropic|claude",
        "countryCode|geoCountry",
    ),
    "gemini": (
        "Gemini",
        "gemini.google.com/",
        "gemini",
        "countryCode|geoCountry",
    ),
    "bahamut": ("Bahamut Anime", "ani.gamer.com.tw/", "data-geo", "data-geo"),
    "spotify": (
        "Spotify",
        "open.spotify.com/",
        "spotify",
        "market|countryCode",
    ),
    "steam": (
        "Steam",
        "store.steampowered.com/",
        "steampowered|steam store",
        "countryCode|country",
    ),
}


def catalog() -> dict:
    """Returns the fixed, public destinations for the approval view."""
    return {
        k: {
            "label": t[0],
            "host": urlsplit("https://" + t[1]).hostname,
            "url": "https://" + t[1],
        }
        for k, t in TARGETS.items()
    }


def classify(
    service: str, status: int, body: bytes, regions: list[str]
) -> dict:
    """Classifies public region evidence. Login prompts and redirects are unknown."""
    _, _, marker, field = TARGETS[service]
    unknown = {"state": "unknown", "region": None}
    if status != 200 or not body or len(body) > 512 * 1024:
        return unknown
    text = body.decode("utf-8", errors="replace")
    if re.search(
        "captcha|challenge-platform|rate limit|sign in to continue",
        text,
        re.IGNORECASE,
    ):
        return unknown
    if not re.search(marker, text, re.IGNORECASE):
        return unknown
    if re.search(
        r'isUserOutOfRegion"\s*:\s*true|not available in your (?:country|region)|'
        r'allow_in_this_country"\s*:\s*false',
        text,
        re.IGNORECASE,
    ):
        return {"state": "unavailable", "region": None}
    pattern = (
        r"""(?:["']|\b)(?:"""
        + field
        + r""")(?:["']|\b)\s*[:=]\s*["']([a-z]{2})["']"""
    )
    hits = {v.upper() for v in re.findall(pattern, text, re.IGNORECASE)}
    if len(hits) != 1:
        return unknown
    region = hits.pop()
    return {
        "state": "available" if not regions or region in regions else "outside",
        "region": region,
    }


def settings(
    value: dict, policy: dict, protected: set[int] | None = None
) -> dict:
    """Validates an explicit target/group grant with a finite request budget."""
    require(
        set(value)
        <= {
            "group",
            "members",
            "services",
            "regions",
            "interval",
            "budget",
            "autoSelect",
            "port",
            "exitURL",
        }
    )
    groups = {g["name"]: g for g in policy["config"]["proxy-groups"]}
    nodes = {n["name"] for n in policy["config"]["proxies"]}
    key = value["group"]
    require(
        key in groups
        and key not in policy["schedules"]
        and groups[key]["type"] == "select",
        "仅允许独立手选组",
    )
    members = list(dict.fromkeys(value["members"]))
    services = list(dict.fromkeys(value["services"]))
    regions = list(dict.fromkeys(value.get("regions", [])))
    require(
        0 < len(members) <= 32
        and set(members) <= nodes & set(groups[key]["proxies"])
    )
    require(services and set(services) <= TARGETS.keys())
    require(
        len(regions) <= 32 and all(re.fullmatch("[A-Z]{2}", k) for k in regions)
    )
    endpoint = value.get("exitURL", "")
    if endpoint:
        transfer.endpoint(endpoint)
        require("?" not in endpoint, "出口检查禁止查询参数")
    interval = value.get("interval", 0)
    budget = value["budget"]
    port = value["port"]
    require(
        type(port) is int
        and 1024 <= port <= 65535
        and port not in (protected or {webport.ROUTES["clash-go"][1]})
    )
    require(
        type(interval) is int and (interval == 0 or 300 <= interval <= 86400)
    )
    require(
        type(budget) is int and len(members) * len(services) <= budget <= 128,
        "探测请求数量超过预算",
    )
    return {
        "group": key,
        "members": members,
        "services": services,
        "regions": regions,
        "interval": interval,
        "budget": budget,
        "autoSelect": value.get("autoSelect") is True,
        "port": port,
        "exitURL": endpoint,
    }


def attach(cfg: dict, plan: dict) -> dict:
    """Builds a short-lived authenticated, loopback-only SOCKS path."""
    require(cfg["mode"] == "rule", "无法证明此模式的探测路径")
    auth = secrets.token_urlsafe(24)
    cfg["proxy-groups"].append(
        {"name": SELECTOR, "type": "select", "proxies": plan["members"]}
    )
    return {"port": plan["port"], "credential": auth, "group": SELECTOR}


class Monitor:
    """A serial probe queue with no child requests after cancellation."""

    def __init__(self):
        self.egress = None
        self.pending = []
        self.results = {}
        self.consecutive = None
        self.due = 0
        self.cooldown = 0
        self.revision = None
        self.old = None

    def reset(self) -> None:
        """Invalidates old candidate evidence, including pending switches."""
        self.egress = None
        self.pending.clear()
        self.results.clear()
        self.consecutive = None
        self.revision = None

    def exit_check(self, app: object, node: str) -> dict:
        """Gets one previously approved IP echo response, retaining no raw address."""
        require(app.live and app.channel and not app.fault and not self.pending)
        profile = app.state["media"]
        require(node in profile["members"] and profile.get("exitURL"))
        self.egress = None
        app.ctrl.select(SELECTOR, node)
        code, _, raw = transfer.request(
            profile["exitURL"], 4096, proxy=app.channel, single=True
        )
        require(code == 200 and app.ctrl.current(SELECTOR) == node)
        value = (
            decode(raw, 4096)["ip"]
            if raw.strip().startswith(b"{")
            else raw.decode().strip()
        )
        address = ipaddress.ip_address(value)
        require(address.is_global and not address.is_multicast)
        masked = (
            str(address).split(".")[0] + ".*.*.*"
            if address.version == 4
            else address.exploded[:4] + ":…"
        )
        self.egress = {
            "member": node,
            "revision": app.state["revision"],
            "masked": masked,
            "family": address.version,
            "observed": time.monotonic(),
        }
        return self.egress

    def start(self, app: object) -> int:
        """Freezes the revision and current production member for one round."""
        require(app.channel and app.live and not self.pending and not app.fault)
        plan = app.state["media"]
        self.old = app.ctrl.current(plan["group"])
        self.revision = app.state["revision"]
        self.results = {}
        self.pending = [
            (n, s) for n in plan["members"] for s in plan["services"]
        ]
        require(len(self.pending) <= plan["budget"])
        self.due = time.monotonic() + plan["interval"]
        return len(self.pending)

    def step(self, app: object) -> None:
        """Consumes one token. Switches only after two qualifying rounds."""
        plan = app.state.get("media")
        if (
            not plan
            or not app.channel
            or not app.live
            or app.trial
            or app.fault
            or app.plan
        ):
            return
        if (
            not self.pending
            and plan["interval"]
            and time.monotonic() >= self.due
        ):
            self.start(app)
        if not self.pending:
            return
        if self.revision != app.state["revision"]:
            self.reset()
            return
        node, service = self.pending.pop(0)
        start = time.monotonic()
        try:
            app.ctrl.select(SELECTOR, node)
            code, _, raw = transfer.request(
                "https://" + TARGETS[service][1],
                512 * 1024,
                proxy=app.channel,
                single=True,
            )
            require(app.ctrl.current(SELECTOR) == node)
            evidence = classify(service, code, raw, plan["regions"])
        except Exception:  # noqa: BLE001 - uncertain responses are not evidence
            evidence = {"state": "unknown", "region": None}
        evidence.update(
            elapsedMs=round((time.monotonic() - start) * 1000),
            observed=time.monotonic(),
        )
        self.results.setdefault(node, {})[service] = evidence
        if not self.pending:
            self._finish(app, plan)

    def _finish(self, app, plan):
        now = time.monotonic()
        if (
            not plan["autoSelect"]
            or self.old not in self.results
            or now < self.cooldown
            or self.revision != app.state["revision"]
        ):
            return
        if any(
            now - row["observed"] > min(300, plan["interval"] or 300)
            for data in self.results.values()
            for row in data.values()
        ):
            self.consecutive = None
            return
        if not any(
            r["state"] in ("outside", "unavailable")
            for r in self.results[self.old].values()
        ):
            self.consecutive = None
            return
        ranked = []
        for n, node in enumerate(plan["members"]):
            tests = self.results[node].values()
            if all(test["state"] == "available" for test in tests):
                ranked.append((sum(r["elapsedMs"] for r in tests), n, node))
        if not ranked:
            self.consecutive = None
            return
        best = min(ranked)[2]
        if self.consecutive != (self.old, best):
            self.consecutive = (self.old, best)
            return
        if app.ctrl.current(plan["group"]) == self.old:
            app.select(
                plan["group"],
                {"member": best, "baseRevision": self.revision},
                automatic=True,
            )
            self.cooldown = now + 600
        self.consecutive = None
