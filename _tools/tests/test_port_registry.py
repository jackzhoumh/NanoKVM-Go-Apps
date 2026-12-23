"""Checks IANA parsing, offline defaults and port policy snapshot integrity."""

import unittest
from _shared import port_policy, webport
from _tools import update_port_registry


class RegistryTest(unittest.TestCase):
    def test_parse(self):
        data = (
            b"Service Name,Port Number,Transport Protocol,Description\n"
            b"web,2001,tcp,Service\n"
            b"other,2002,udp,Service\n"
            b",2003-2005,,Reserved\n"
            b",2006-2007,,Unassigned\n"
            b",2008,udp,Unassigned [was sample]\n"
            b",2009,tcp,Unassigned\n"
            b"demo,2009,udp,Example\n"
            b",2010,,(Unassigned)\n"
            b"demo,,tcp,No port\n"
        )
        table = update_port_registry.bitmap(data)
        self.assertEqual(
            [n for n in range(65536) if table[n // 8] & (1 << (n % 8))],
            [2001, 2002, 2003, 2004, 2005, 2009],
        )
        for invalid in (b"-1", b"65536", b"12-11", b"123x"):
            with self.assertRaises(ValueError):
                update_port_registry.bitmap(
                    data + b"test," + invalid + b",tcp,X\n"
                )

    def test_offline_registry(self):
        self.assertEqual(len(port_policy.IANA), 8192)
        self.assertGreater(sum(b.bit_count() for b in port_policy.IANA), 6000)
        self.assertEqual(len(port_policy.IANA_SHA256), 64)
        for n in (53, 443, 3306, 5432, 8443, 8444, 8445, 9090, 27017):
            self.assertTrue(port_policy.IANA[n // 8] & (1 << (n % 8)))
        for n in webport.DEFAULTS.values():
            self.assertNotIn(n, port_policy.COMMON)
            self.assertFalse(port_policy.IANA[n // 8] & (1 << (n % 8)))
        for n in (5037, 5173, 7890, 7891, 7892, 17893, 51820):
            self.assertIn(n, port_policy.COMMON)
        self.assertEqual(webport.ROUTES["ai-dashboard"], ("ai", 19373))
