"""The diagnostic reader must not publish the full service payload."""

from pathlib import Path
import unittest
from unittest import mock

from _tools import startup_snapshot as snapshot


class SnapshotTest(unittest.TestCase):
    def test_excludes_non_metrics_and_counts_each_status(self):
        state = dict(
            private="example",
            startup=dict(phase="failed", items={"a": "cached", "b": "failed"}),
            waitingForFirstUse=True,
            webAccess={"activePort": 1},
        )
        out = snapshot.summary(
            state,
            {"startupMs": dict(core=8, web=True, checks=float("nan"), data=1)},
        )
        self.assertEqual(out["serviceMs"], {"core": 8})
        self.assertEqual((out["cached"], out["failed"]), (1, 1))
        self.assertNotIn("private", out)
        self.assertTrue(out["webPublished"])

    def test_only_reads_an_unchanged_service(self):
        status = dict(ActiveState="active", MainPID="3", NRestarts="0")
        with mock.patch.object(
            snapshot, "_service", side_effect=[status, status]
        ) as service, mock.patch.object(
            snapshot, "_read", return_value={}
        ) as read:
            self.assertTrue(snapshot.observe("dice-go")["active"])
            self.assertEqual(service.call_count, 2)
            self.assertEqual(
                [c.args[2] for c in read.call_args_list],
                [{"op": "state"}, {"op": "startup"}],
            )
            self.assertEqual(
                read.call_args.args[0], Path("/run/dice-go/panel.sock")
            )
        with mock.patch.object(
            snapshot,
            "_service",
            side_effect=[status, dict(status, MainPID="4")],
        ), mock.patch.object(snapshot, "_read", return_value={}):
            with self.assertRaises(RuntimeError):
                snapshot.observe("pet-go")
        with self.assertRaises(ValueError):
            snapshot.observe("other")
