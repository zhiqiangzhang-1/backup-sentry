"""Failure to create a new receipt never changes existing output."""
import errno
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sentry.core import Sentry, load_manifest
from sentry.demo import NAMES, deliver, message, setup

class ReceiptCreationFailure(unittest.TestCase):
    def exercise(self, fail_audit=False):
        with tempfile.TemporaryDirectory() as tmp:
            inbox, out, manifest, payloads = setup(Path(tmp))
            for i in (0, 1, 3):
                deliver(inbox, f"{i}.eml", message("Backup delivery", "Local test.", payloads[i], NAMES[i]))
            previous = {}
            def emit(e):
                if e["action"]=="receipt":
                    path=out/e["file"]
                    previous[path]=path.read_bytes()
                    deliver(inbox,"late.eml",message("Backup delivery","Local test.",payloads[2],NAMES[2]))
            s=Sentry(load_manifest(manifest),inbox,out,emit)
            open_file=os.open
            def fail(name,*args,**kwargs):
                if isinstance(name,str) and name.startswith(".receipt-") and previous:
                    raise OSError(errno.ENOSPC, "synthetic quota", "not-for-audit")
                return open_file(name,*args,**kwargs)
            event=s.event
            def audit(action,**data):
                if fail_audit and action=="output_write_failed":
                    raise OSError(errno.EIO,"synthetic audit failure")
                return event(action,**data)
            with patch("sentry.core.os.open",side_effect=fail),patch.object(s,"event",side_effect=audit):
                with self.assertRaises(OSError) as exc:
                    s.watch(.05,3,True)
            self.assertEqual(exc.exception.errno,errno.ENOSPC)
            self.assertEqual(len(previous),1)
            self.assertEqual(list(out.glob("receipt-*.json")),list(previous))
            self.assertTrue(all(path.read_bytes()==raw for path,raw in previous.items()))
            self.assertFalse(list(out.glob(".*.tmp")))
            trace,=out.glob("trace-*.jsonl")
            raw=trace.read_text()
            records=[json.loads(line) for line in raw.splitlines()]
            self.assertFalse(any(e["action"]=="finished" for e in records))
            self.assertNotIn("not-for-audit",raw)
            if fail_audit:
                self.assertFalse(any(e["action"]=="output_write_failed" for e in records))
            else:
                last=records[-1]
                self.assertEqual((last["action"],last["stage"],last["error"],last["operator_action"]),
                                 ("output_write_failed","receipt_create","ENOSPC","check_output_and_restart"))

    def test_first_failure_gets_sanitized_terminal_audit_event(self):
        self.exercise()
    def test_unwriteable_audit_does_not_mask_original_failure(self):
        self.exercise(fail_audit=True)
