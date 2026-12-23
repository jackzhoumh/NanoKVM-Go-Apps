"""Socket activation and removal interleavings without system configuration."""

import errno
import json
import socket
import unittest
from unittest import mock

from _shared import deployment, web_access, webport


class RequestTest(unittest.TestCase):
    """Exercise the actual Unix request framing and deployment lease."""

    def setUp(self):
        self.deploy = mock.Mock()
        self.deploy.layout.name = "voice-record"
        self.server, self.client = socket.socketpair()
        self.addCleanup(self.client.close)
        self.addCleanup(self.server.close)
        self.enterContext(
            mock.patch.object(socket, "fromfd", return_value=self.server)
        )
        self.peer = self.enterContext(
            mock.patch.object(webport, "_peer", return_value=(30, 61234))
        )
        path = self.enterContext(mock.patch.object(webport, "Path"))
        (
            path.return_value / self.deploy.layout.name
        ).stat.return_value.st_uid = 61234
        self.show = self.enterContext(
            mock.patch.object(webport.subprocess, "check_output")
        )
        self.show.return_value = "MainPID=30\nActiveState=active\n"
        self.handle = self.enterContext(mock.patch.object(webport, "request"))
        self.client.sendall(b'{"op":"publish","port":19375}\n')
        self.client.settimeout(1)

    def reply(self):
        webport.serve(self.deploy)
        return json.loads(self.client.recv(1024))

    def test_removal_lock_refuses_without_publication(self):
        with deployment.exclusive(webport.identity("voice-record")):
            self.assertEqual(self.reply(), {"problem": "unavailable"})
        self.deploy.verify.assert_not_called()
        self.handle.assert_not_called()

    def test_deactivating_does_not_take_lock(self):
        self.show.return_value = "ActiveState=deactivating\nMainPID=30\n"
        with mock.patch.object(deployment, "exclusive") as lease:
            self.assertEqual(self.reply(), {"problem": "unavailable"})
            lease.assert_not_called()
        self.handle.assert_not_called()

    def test_peer_must_still_match_during_shutdown(self):
        self.show.return_value = "ActiveState=deactivating\nMainPID=31\n"
        with self.assertRaises(PermissionError):
            webport.serve(self.deploy)
        self.handle.assert_not_called()

    def test_bad_uid_is_rejected_before_dispatch(self):
        self.peer.return_value = (30, 61235)
        with self.assertRaises(PermissionError):
            webport.serve(self.deploy)
        self.show.assert_not_called()

    def test_live_client_receives_result_on_same_socket(self):
        self.handle.return_value = {"shortcut": True}
        self.assertEqual(self.reply(), self.handle.return_value)
        self.deploy.verify.assert_called_once_with(mounted=True)
        self.assertEqual(self.handle.call_args.args[-1], 30)

    def test_client_disconnect_after_read(self):
        self.client.close()
        self.handle.return_value = {"shortcut": False}
        webport.serve(self.deploy)
        self.handle.assert_called_once()

    def test_registration_error_never_becomes_busy(self):
        self.deploy.verify.side_effect = OSError(errno.EADDRINUSE, "other")
        with self.assertRaises(OSError):
            webport.serve(self.deploy)
        self.handle.assert_not_called()

    def test_mutation_failure_is_not_a_closed_peer(self):
        self.handle.side_effect = BrokenPipeError()
        with self.assertRaises(BrokenPipeError):
            webport.serve(self.deploy)


class DrainTest(unittest.TestCase):
    def test_templates_share_only_the_slice_not_the_resource_limits(self):
        for app in webport.DEFAULTS:
            if app == "clash-go":
                continue
            unit = webport.units(app)[app + "-web-port@.service"]
            self.assertEqual(unit.count("Slice=system.slice\n"), 1)
            self.assertIn("CPUQuota=50%\n", unit)
            self.assertIn("RuntimeMaxSec=15\n", unit)

    active = (
        "voice-record-web-port@" + str(3) + ".service loaded active running"
    )
    failed = active.replace("active running", "failed failed")

    def test_finish_only_after_last_instance(self):
        with mock.patch.object(
            webport.subprocess, "check_output", side_effect=[self.active, ""]
        ) as query:
            webport.wait_for_requests("voice-record")
        self.assertEqual(query.call_count, 2)
        self.assertEqual(
            query.call_args.args[0][-1], "voice-record-web-port@*.service"
        )

    def test_failed_unknown_and_foreign_instances_block(self):
        for line in (
            self.failed,
            "unknown",
            self.active.replace("voice-record", "pet-go"),
        ):
            with (
                self.subTest(line=line),
                mock.patch.object(
                    webport.subprocess, "check_output", return_value=line
                ),
            ):
                with self.assertRaises(ValueError):
                    webport.wait_for_requests("voice-record")

    def test_drain_timeout_blocks_cleanup(self):
        with (
            mock.patch.object(
                webport.subprocess, "check_output", return_value=self.active
            ),
            mock.patch.object(webport.time, "monotonic", side_effect=(0, 18)),
        ):
            with self.assertRaises(TimeoutError):
                webport.wait_for_requests("voice-record")


class PublishTest(unittest.IsolatedAsyncioTestCase):
    async def test_busy_does_not_publish_shift_or_persist(self):
        rpc = mock.Mock(
            side_effect=[
                {"preferredPort": 19375, "revision": 0, "reserved": []},
                {"problem": "unavailable"},
            ]
        )
        access = web_access.Access("voice-record", rpc)
        server = mock.Mock()
        with (
            mock.patch.object(webport.Selection, "reason", return_value=""),
            self.assertRaises(ValueError),
        ):
            await access.listen(["local"], lambda: server)
        server.stop.assert_called_once()
        self.assertEqual(rpc.call_count, 2)
        self.assertFalse(access.shortcut)
        self.assertIsNone(access.active)
        self.assertIsNone(access.lease)
        self.assertEqual(access.startup, 19375)
