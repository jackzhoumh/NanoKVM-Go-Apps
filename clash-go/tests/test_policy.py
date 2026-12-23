"""Source, format, authorization and merge regression tests, using fake data."""

import base64
import copy
import json
import secrets
import unittest
from unittest import mock

import yaml

from modules import codec, network, policy, store, transfer


def source(label: str = "A", text: str | None = None) -> dict:
    """Builds an isolated complete input, with no real endpoints."""
    if text is None:
        text = """proxy-groups:
- name: 公用
  type: select
  proxies: [DIRECT, REJECT]
rule-providers:
  常用:
    type: inline
    behavior: domain
    payload: [work.example]
rules: ["RULE-SET,常用,公用", "MATCH,公用"]
"""
    return {
        "sourceId": secrets.token_hex(6),
        "revision": 1,
        "name": label,
        "enabled": True,
        "body": text,
    }


class ParseTest(unittest.TestCase):
    """Checks parser equivalence and denial, including the native paths."""

    def test_yaml(self):
        for loader in {
            yaml.SafeLoader,
            getattr(yaml, "CSafeLoader", yaml.SafeLoader),
        }:
            self.assertEqual(
                codec.mapping("中文: [a, 1]", loader), {"中文": ["a", 1]}
            )
            for raw in (
                "a: 1\na: 2",
                "a: &x [*x]",
                "a: !bad v",
                "a: .inf",
                "a: .NaN",
                "a: b\n---\na: b",
                "42: 1",
                "a: !!str 2",
                "a: " + str(2**53),
                "x: " + "[" * 32 + "]" * 32,
            ):
                with self.subTest(text=raw), self.assertRaises(codec.Rejected):
                    codec.mapping(raw, loader)

    def test_json(self):
        for raw in (b'{"a":1,"a":2}', b"NaN", b"1e800", b"{}{}", b"\xff"):
            with self.assertRaises(codec.Rejected):
                codec.decode(raw)

    def test_jq_backends(self):
        layers = [
            {
                "hosts": {"example": "x"},
                "x": {"a": 1},
                "y": [1],
                "dns": {"nameserver-policy": {"a": 1}, "enable": True},
            },
            {
                "hosts": {},
                "x": {"b": "二"},
                "y": [],
                "dns": {"nameserver-policy": {"c": 2}},
            },
        ]
        expected = {
            "x": {"a": 1, "b": "二"},
            "y": [],
            "hosts": {},
            "dns": {"nameserver-policy": {"c": 2}, "enable": True},
        }
        for command in (False, True):
            merge = codec.Merge(command)
            self.assertEqual(merge(layers), expected)
            with self.assertRaises(codec.Rejected):
                merge([{"large": 2**53}])
            with self.assertRaises(codec.Rejected):
                merge([{"dns": None}])

    def test_links(self):
        url = "trojan://" + secrets.token_hex(8) + "@node.example:443#demo"
        for raw in (url, base64.b64encode(url.encode()).decode()):
            self.assertEqual(
                codec.subscription(raw)["proxies"][0]["name"], "demo"
            )
        with self.assertRaises(codec.Rejected):
            codec.subscription(url.split("#")[0] + "?plugin=bad")

    def test_transfers(self):
        for url in (
            "file:" + "/" + "x",
            "http://node.example",
            "https://a.example\n",
            "https://a.example\\path",
            "https://" + secrets.token_hex(4) + "@x",
        ):
            with self.assertRaises(codec.Rejected):
                transfer.endpoint(url)
        with self.assertRaises(codec.Rejected):
            transfer.headers({"X-Test": "a\r\nb"})
        with (
            mock.patch.object(
                transfer.socket,
                "getaddrinfo",
                return_value=[(0, 0, 0, "", (network.LOCAL, 443))],
            ),
            self.assertRaises(codec.Rejected),
        ):
            transfer._pin("service.example", 443)

    def test_redirect(self):
        with (
            mock.patch.object(transfer, "backend", return_value="curl"),
            mock.patch.object(transfer, "_pin", return_value="pin"),
            mock.patch.object(
                transfer,
                "_command",
                return_value=(
                    b"HTTP/1.1 302 Found\r\nLocation: https://other.example",
                    b"",
                ),
            ) as handler,
        ):
            with self.assertRaises(codec.Rejected):
                transfer.request("https://service.example")
            handler.assert_called_once()

    def test_dav_unknown_write_and_conflict(self):
        blob = secrets.token_bytes(128)
        settings = {"collection": "https://service.example"}
        with mock.patch.object(
            transfer, "request", side_effect=[TimeoutError(), (200, {}, blob)]
        ) as http:
            self.assertEqual(len(transfer.remote(settings, blob)), 32)
            self.assertEqual(http.call_count, 2)
            self.assertNotIn("payload", http.call_args.kwargs)
        with mock.patch.object(
            transfer, "request", return_value=(412, {}, b"")
        ) as http:
            with self.assertRaises(codec.Rejected):
                transfer.remote(settings, blob)
            http.assert_called_once()


class PolicyTest(unittest.TestCase):
    """Verifies scoped references, final ownership and user-controlled DNS."""

    def test_priority_and_fallback(self):
        a, b = source(), source("B")
        a["edits"] = {"rules": {"prepend": ["DOMAIN,work.example,DIRECT"]}}
        state = {**store.empty(), "sources": [a, b]}
        out = policy.compile_policy(state)
        self.assertEqual(
            out["owners"],
            [a["sourceId"], a["sourceId"], b["sourceId"], a["sourceId"]],
        )
        first_group = out["config"]["proxy-groups"][0]["name"]
        self.assertEqual(out["config"]["rules"][-1], "MATCH," + first_group)
        self.assertEqual(len(out["config"]["rule-providers"]), 2)
        for rule in out["config"]["rules"][1:3]:
            _, name, target = rule.split(",")
            self.assertEqual(name[:12], target[:12])
        state["sources"].reverse()
        again = policy.compile_policy(state)
        self.assertEqual(again["owners"][-1], b["sourceId"])
        self.assertEqual(again["labels"], out["labels"])
        b["enabled"] = False
        self.assertEqual(len(policy.compile_policy(state)["labels"]), 1)

    def test_ambiguous_groups(self):
        for refs in (["missing"], ["公用"], ["DIRECT", "DIRECT"]):
            item = source()
            doc = codec.mapping(item["body"])
            doc["proxy-groups"][0]["proxies"] = refs
            item["body"] = json.dumps(doc)
            with self.assertRaises(codec.Rejected):
                policy.compile_policy({"sources": [item]})

    def test_dns_ownership(self):
        a, b = source(), source("B")
        b["body"] += "hosts: {inherited: test}\n"
        a["override"] = "dns: {nameserver-policy: {abc: dns.example}}\n"
        state = {
            "sources": [a, b],
            "override": "dns: {nameserver-policy: {lost: other.example}}\n",
            "manual": "hosts: {}\ndns: {nameserver: [dns.example]}",
        }
        compiled = policy.compile_policy(state)
        config = compiled["config"]
        self.assertEqual(config["hosts"], {})
        self.assertEqual(
            config["dns"]["nameserver-policy"], {"abc": "dns.example"}
        )
        self.assertEqual(compiled["origins"]["dns.nameserver"], "手动")
        self.assertEqual(
            compiled["origins"]["dns.nameserver-policy"], a["sourceId"]
        )

    def test_system_fields(self):
        item = source()
        item["body"] += "mixed-port: 4000\ntun: {enable: true}\n"
        cfg = policy.compile_policy({"sources": [item]})["config"]
        self.assertNotIn("mixed-port", cfg)
        self.assertNotIn("tun", cfg)
        item["body"] += "post-up: bad\n"
        with self.assertRaises(codec.Rejected):
            policy.compile_policy({"sources": [item]})

    def test_missing_default_and_extra_default(self):
        item = source()
        item["override"] = "rules: []"
        state = {"sources": [item]}
        out = policy.compile_policy(state)
        self.assertTrue(out["needsFallback"])
        state["fallback"] = next(iter(out["labels"]))
        self.assertFalse(policy.compile_policy(state)["needsFallback"])
        item["override"] = 'rules: ["MATCH,DIRECT","MATCH,REJECT"]'
        with self.assertRaises(codec.Rejected):
            policy.compile_policy(state)

    def test_logical_and_sub_rules(self):
        item = source()
        item["override"] = """
rules:
- SUB-RULE,(NETWORK,TCP),子
- MATCH,公用
sub-rules:
  子:
  - AND,((RULE-SET,常用),(NETWORK,TCP)),公用
"""
        config = policy.compile_policy({"sources": [item]})["config"]
        sub, rows = next(iter(config["sub-rules"].items()))
        self.assertIn(sub, config["rules"][0])
        self.assertIn(next(iter(config["rule-providers"])), rows[0])

    def test_denied_listener_and_dialer(self):
        item = source()
        for field in ("interface-name", "routing-mark", "post-up", "plugin"):
            bad = copy.deepcopy(item)
            bad["body"] += (
                "proxies: [{name: x, type: http, server: node.example,"
                "port: 80, " + field + ": bad}]\n"
            )
            with self.assertRaises(codec.Rejected):
                policy.compile_policy({"sources": [bad]})


class ResourceTest(unittest.TestCase):
    """Checks explicit resource review and source-scoped expansion."""

    def test_provider_consent_and_localization(self):
        from modules import resources

        url = "https://service.example/rule"
        item = source()
        item["body"] = json.dumps(
            {
                **codec.mapping(item["body"]),
                "rule-providers": {
                    "常用": {
                        "type": "http",
                        "url": url,
                        "behavior": "domain",
                        "format": "text",
                    }
                },
            }
        )
        state = {"sources": [item]}
        with mock.patch.object(transfer, "request") as fetch:
            with self.assertRaises(codec.Rejected):
                policy.compile_policy(state)
            resources.refresh(
                state,
                {"resourceKind": "text", "url": url, "body": "example.org"},
            )
            result = policy.compile_policy(state)
            self.assertNotIn(url, str(result))
            self.assertIn("example.org", str(result))
            fetch.assert_not_called()

    def test_proxy_collection(self):
        doc = {
            "proxy-providers": {
                "资源": {
                    "type": "inline",
                    "payload": [
                        {
                            "name": "节点",
                            "type": "socks5",
                            "server": "node.example",
                            "port": 8000,
                        }
                    ],
                }
            },
            "proxy-groups": [
                {"name": "手选", "type": "select", "use": ["资源"]}
            ],
            "rules": ["MATCH,手选"],
        }
        item = source(text=json.dumps(doc))
        cfg = policy.compile_policy({"sources": [item]})["config"]
        self.assertEqual(
            cfg["proxy-groups"][0]["proxies"], [cfg["proxies"][0]["name"]]
        )
        self.assertNotIn("proxy-providers", cfg)
