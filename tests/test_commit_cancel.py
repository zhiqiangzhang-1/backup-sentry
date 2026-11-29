"""The operator can stop during the final local receipt commit."""
import json
import os
import signal
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sentry.core import Sentry, load_manifest
from sentry.demo import NAMES, deliver, message, records, setup

class CommitCancellation(unittest.TestCase):
    def run_case(self, sig):
        with tempfile.TemporaryDirectory() as temp:
            inbox, out, manifest, payloads = setup(Path(temp))
            for idx, (name, data) in enumerate(zip(NAMES, payloads)):
                deliver(inbox, f"volume-{idx}.eml", message("Backup archive", "Snapshot delivery.", data, name))
            for idx in range(124):
                mail = message(f"Routine agenda {idx}", "Meeting notes.")
                if idx % 4 == 0:
                    mail.add_alternative("<p>Meeting notes</p>", subtype="html")
                deliver(inbox, f"routine-{idx}.eml", mail)
            for idx in range(384):
                (inbox / f"meta-{idx}").touch()
            events = []
            sent = False
            link = os.link
            def stop_after_publish(src, dst, **kwargs):
                nonlocal sent
                link(src, dst, **kwargs)
                sent = True
                signal.raise_signal(sig)
            s = Sentry(load_manifest(manifest), inbox, out, events.append)
            prior = signal.getsignal(sig)
            with patch("sentry.core.os.link", side_effect=stop_after_publish):
                self.assertEqual(s.watch(.05, 2, True), 130)
            self.assertEqual(signal.getsignal(sig), prior)
            self.assertTrue(sent)
            receipt, = records(out)
            saved, = out.glob("receipt-*.json")
            self.assertEqual(receipt["status"], "CHECKSUM_VERIFIED")
            self.assertEqual(sorted(receipt["verified"]), NAMES)
            self.assertFalse(list(out.glob(".*.tmp")))
            trace, = out.glob("trace-*.jsonl")
            audit = [json.loads(line) for line in trace.read_text().splitlines()]
            self.assertEqual([e["action"] for e in audit[-2:]], ["receipt", "cancelled"])
            self.assertEqual(audit[-2]["file"], saved.name)
            self.assertNotIn("finished", [e["action"] for e in audit])
            # An interrupted commit is recorded in the audit; do not wait for a UI callback.
            self.assertEqual(audit[:-2] + audit[-1:], events)

    def test_interrupt_after_local_link(self):
        self.run_case(signal.SIGINT)

    def test_terminate_after_local_link(self):
        self.run_case(signal.SIGTERM)
