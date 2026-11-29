"""Operator stop while closing a rotated synthetic inbox."""
import json
import os
import signal
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from sentry.core import Sentry, load_manifest
from sentry.demo import NAMES, deliver, message, records, setup

class RotationCancellation(unittest.TestCase):
    def exercise(self, stop_at=None, sig=None):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            inbox,out,manifest,payloads=setup(root)
            prior_input=root/"previous-inbox"
            for i in range(125):
                m=message(f"Routine agenda {i}", "Team meeting notes.")
                if i%4==0:
                    m.add_alternative("<p>Team meeting notes</p>",subtype="html")
                deliver(inbox,f"routine-{i}.eml",m)
            for i in (0,1,3):
                deliver(inbox,f"volume-{i}.eml",message("Backup archive","Snapshot delivery.",payloads[i],NAMES[i]))
            for i in range(384): (inbox/f"meta-{i}").touch()
            original={f.name:f.read_bytes() for f in inbox.iterdir()}
            sent = []
            baseline = {}
            def emit(e):
                if e["action"]=="receipt" and e["status"]=="INCOMPLETE":
                    prior=out/e["file"]
                    baseline[prior]=prior.read_bytes()
                    inbox.replace(prior_input)
                    inbox.mkdir()
                    deliver(inbox,"new-third.eml",message("Backup archive","New inbox delivery.",payloads[2],NAMES[2]))
                if stop_at=="before" and e["action"]=="inbox_directory_changed":
                    sent.append(True)
                    signal.raise_signal(sig)
            link=os.link
            def stop_on_review_link(src,dst,**kwargs):
                link(src,dst,**kwargs)
                if stop_at=="after" and json.loads((out/dst).read_text())["status"]=="REVIEW":
                    sent.append(True)
                    signal.raise_signal(sig)
            s=Sentry(load_manifest(manifest),inbox,out,emit)
            with patch("sentry.core.os.link", side_effect=stop_on_review_link):
                rc=s.watch(.05,2,False)
            self.assertEqual(len(sent),int(stop_at is not None))
            self.assertEqual(rc,130 if stop_at else 2)
            trace,=out.glob("trace-*.jsonl")
            rows=[json.loads(row) for row in trace.read_text().splitlines()]
            changed=next(i for i,e in enumerate(rows) if e["action"]=="inbox_directory_changed")
            tail=rows[changed+1:]
            actions=[] if stop_at=="before" else ["receipt"]
            if stop_at: actions.append("cancelled")
            self.assertEqual([e["action"] for e in tail],actions)
            self.assertEqual([r["status"] for r in records(out)],["INCOMPLETE"] if stop_at=="before" else ["INCOMPLETE","REVIEW"])
            if stop_at!="before":
                self.assertEqual(records(out)[-1]["issues"],[{"reason":"inbox_directory_changed"}])
                self.assertFalse(records(out)[-1]["verified"])
                self.assertTrue((out/tail[0]["file"]).exists())
            self.assertTrue(all(f.read_bytes()==b for f,b in baseline.items()))
            self.assertEqual(original,{f.name:f.read_bytes() for f in prior_input.iterdir()})
            self.assertEqual([f.name for f in inbox.iterdir()],["new-third.eml"])
            self.assertFalse(list(out.glob(".*.tmp")))

    def test_interrupt_before_rotation_review_publication(self):
        self.exercise("before",signal.SIGINT)
    def test_terminate_after_rotation_review_link(self):
        self.exercise("after",signal.SIGTERM)
    def test_rotation_without_stop_still_requires_restart(self):
        self.exercise()
