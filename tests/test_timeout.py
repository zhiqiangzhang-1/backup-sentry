"""Verify poll scheduling and the end-of-window scan with a controlled clock."""
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from sentry.core import Sentry, load_manifest
from sentry.demo import NAMES, deliver, message, records, setup


class TimeoutChecks(unittest.TestCase):
    def run_window(self, add_during_sleep=False):
        with tempfile.TemporaryDirectory() as d:
            inbox, out, manifest, payloads = setup(Path(d))
            elapsed = 0
            sleeps = []
            audit = []

            def sleep(seconds):
                sleeps.append(seconds)
                if add_during_sleep:
                    for index, payload in enumerate(payloads):
                        deliver(inbox, f"{index}.eml",
                                message("Nightly backup archive", "Backup volume.",
                                        payload, NAMES[index]))
                elapsed_advance(seconds)

            def elapsed_advance(seconds):
                nonlocal elapsed
                elapsed += seconds

            clock = SimpleNamespace(monotonic=lambda: elapsed, sleep=sleep)
            with patch("sentry.core.time", clock):
                watcher = Sentry(load_manifest(manifest), inbox, out, audit.append)
                rc = watcher.watch(interval=2, timeout=.2)
                self.assertEqual(sleeps, [.2])
            receipt, = records(out)
            closed = audit[-1]
            self.assertEqual(closed["action"], "window_closed")
            self.assertEqual(closed["elapsed_s"], .2)
            return rc, receipt

    def test_timeout_shorter_than_poll_interval(self):
        rc, result = self.run_window()
        self.assertEqual(rc, 2)
        self.assertEqual(result["status"], "INCOMPLETE")
        self.assertEqual(result["missing"], NAMES)

    def test_final_scan_still_counts_arrivals_during_last_wait(self):
        rc, result = self.run_window(add_during_sleep=True)
        self.assertEqual(rc, 0)
        self.assertEqual(result["status"], "CHECKSUM_VERIFIED")
        self.assertEqual(sorted(result["verified"]), NAMES)
