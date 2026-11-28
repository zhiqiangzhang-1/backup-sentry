"""Exercise the same judge-facing CLI with ordinary staggered deliveries."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from sentry.demo import NAMES


class DemoTests(unittest.TestCase):
    def test_staggered_arrivals_allow_multiple_incomplete_receipts(self):
        with tempfile.TemporaryDirectory() as directory:
            run = subprocess.run(
                [sys.executable, "-m", "sentry.demo", "--staggered", "--workdir", directory],
                capture_output=True, text=True, timeout=20,
            )
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            out = Path(directory) / "out"
            rs = [json.loads(p.read_text()) for p in sorted(out.glob("receipt-*.json"))]
            self.assertGreaterEqual(len(rs), 4, run.stdout)
            self.assertTrue(all(r["status"] == "INCOMPLETE" for r in rs[:-1]))
            self.assertEqual(rs[0]["missing"], NAMES[1:])
            self.assertEqual(rs[1]["missing"], NAMES[1:3])
            self.assertEqual(rs[-2]["missing"], [NAMES[2]])
            final = rs[-1]
            self.assertEqual(final["status"], "CHECKSUM_VERIFIED")
            self.assertEqual(sorted(final["verified"]), NAMES)
            self.assertEqual(final["duplicates"], 1)
            self.assertEqual(final["restore"], "NOT_TESTED")
            self.assertEqual(len(list(out.glob("trace-*.jsonl"))), 1)
