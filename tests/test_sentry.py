import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sentry.core import MAX_MAIL, MAX_MESSAGES, Sentry, load_manifest
from sentry.demo import NAMES, deliver, message, records, run, run_review, setup
from sentry.router import Router

class Checks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.inc, self.out, self.manifest, self.volumes = setup(self.root / "case")
        self.m = load_manifest(self.manifest)
        self.logs = []

    def drop(self, i, name=None, subject="Backup volume from archive", body="A snapshot export is attached."):
        deliver(self.inc, f"part-{i}.eml", message(subject, body, self.volumes[i-1], name or NAMES[i-1]))

    def watch(self, on_ready=True):
        rc = Sentry(self.m, self.inc, self.out, self.logs.append).watch(.05, .1, on_ready)
        return rc, records(self.out)[0]

    def test_normal_run(self):
        out = run(self.root / "normal", scale=.4)
        self.assertEqual([r["status"] for r in records(out)], ["INCOMPLETE", "CHECKSUM_VERIFIED"])

    def test_real_watcher_recovers_from_a_withdrawn_corrupt_resend(self):
        out = run_review(self.root / "review-recovery")
        self.assertEqual([r["status"] for r in records(out)], ["REVIEW", "CHECKSUM_VERIFIED"])

    def test_active_cancellation(self):
        self.assertEqual(records(run(self.root / "cancel", cancel=True)), [])

    def test_empty_window(self):
        rc, receipt = self.watch()
        self.assertEqual(rc, 2)
        self.assertEqual(receipt["missing"], NAMES)

    def test_sent_not_received_and_attached_email_not_direct(self):
        for i in (1, 2, 4):
            self.drop(i)
        nested = message("old delivery", "Archive segment", self.volumes[2], NAMES[2])
        (self.root / "sent.eml").write_bytes(nested.as_bytes())
        forward = message("forwarded old message", "Attached email is not a direct volume.")
        forward.add_attachment(nested)
        deliver(self.inc, "forward.eml", forward)
        self.assertEqual(self.watch()[1]["missing"], [NAMES[2]])

    def test_duplicate_and_conflicting_expected_name(self):
        for i in range(1, 5):
            self.drop(i)
        for filename, content in [("resend.eml", self.volumes[0]), ("old.eml", self.volumes[1])]:
            deliver(self.inc, filename, message("Archive delivery", "Snapshot", content, NAMES[0]))
        rc, receipt = self.watch()
        self.assertEqual(rc, 2)
        self.assertEqual(receipt["status"], "REVIEW")
        self.assertEqual(receipt["duplicates"], 1)
        self.assertEqual(receipt["issues"][0]["reason"], "checksum_mismatch")

    def test_opaque_rename_fallback(self):
        self.drop(1, "mysterious.zip", "Quarterly invoice agenda", "Please review the travel expense report.")
        _, r = self.watch()
        self.assertIn(NAMES[0], r["verified"])
        self.assertTrue(any(e["action"] == "deep_check" for e in self.logs))
        self.assertEqual(next(e["hashed"] for e in self.logs if e["action"] == "route"), 0)

    def test_high_confidence_avoids_deep_scan(self):
        for i in range(1, 5):
            self.drop(i, "opaque.zip" if i == 4 else None)
        deliver(self.inc, "noise.eml", message("Quarterly invoice agenda", "Travel expense report.",
                                             b"irrelevant", "unrelated.zip"))
        rc, r = self.watch()
        self.assertEqual(rc, 0)
        self.assertEqual(r["status"], "CHECKSUM_VERIFIED")
        self.assertFalse(any(e["action"] == "deep_check" for e in self.logs))

    def test_malformed_base64_is_not_a_hash_mismatch(self):
        import base64
        m = message("Backup part", "Payload", self.volumes[0], NAMES[0]).as_bytes()
        good = base64.b64encode(self.volumes[0])[:20]
        bad = m.replace(good, b"!" + good, 1)
        self.assertNotEqual(m, bad)
        (self.inc / "bad.eml").write_bytes(bad)
        rc, r = self.watch()
        self.assertEqual(rc, 2)
        self.assertIn("attachment_decode_defect", {i["reason"] for i in r["issues"]})
        self.assertIn(NAMES[0], r["missing"])

    def test_named_corrupt_resend_blocks_clean_verification(self):
        import base64
        for i in range(1, 5):
            self.drop(i)
        raw = message("Archive volume resend", "Payload", self.volumes[2], NAMES[2]).as_bytes()
        prefix = base64.b64encode(self.volumes[2])[:20]
        bad = raw.replace(prefix, b"!" + prefix, 1)
        self.assertNotEqual(raw, bad)
        (self.inc / "bad-resend.eml").write_bytes(bad)
        rc, r = self.watch()
        self.assertEqual(rc, 2)
        self.assertEqual(r["status"], "REVIEW")
        self.assertFalse(r["missing"])
        self.assertIn((NAMES[2], "attachment_decode_defect"),
                      {(i.get("volume"), i["reason"]) for i in r["issues"]})

    def test_unreadable_inbox_item_blocks_clean_verification(self):
        for i in range(1, 5):
            self.drop(i)
        with (self.inc / "over-limit.eml").open("wb") as f:
            f.truncate(MAX_MAIL + 1)
        rc, r = self.watch()
        self.assertEqual((rc, r["status"]), (2, "REVIEW"))
        self.assertFalse(r["missing"])
        self.assertIn("input_rejected", {i["reason"] for i in r["issues"]})

    def test_withdrawal_between_scan_and_publication_is_not_certified(self):
        for i in range(1, 5):
            self.drop(i)
        publish = Sentry.write_receipt
        changed = False
        def withdraw(sentry, receipt):
            nonlocal changed
            if receipt["status"] == "CHECKSUM_VERIFIED" and not changed:
                changed = True
                (self.inc / "part-3.eml").unlink()
            return publish(sentry, receipt)
        with patch.object(Sentry, "write_receipt", withdraw):
            rc, r = self.watch()
        self.assertTrue(changed)
        self.assertEqual((rc, r["status"], r["missing"]), (2, "INCOMPLETE", [NAMES[2]]))
        self.assertTrue(any(e["action"] == "inbox_changed" for e in self.logs))
        self.assertFalse(any(x["status"] == "CHECKSUM_VERIFIED" for x in records(self.out)))

    def test_new_conflicting_delivery_between_scan_and_publication_is_not_certified(self):
        for i in range(1, 5):
            self.drop(i)
        publish = Sentry.write_receipt
        changed = False
        def late_conflict(sentry, receipt):
            nonlocal changed
            if receipt["status"] == "CHECKSUM_VERIFIED" and not changed:
                changed = True
                deliver(self.inc, "late-conflict.eml",
                        message("Archive volume resend", "Payload", self.volumes[1], NAMES[2]))
            return publish(sentry, receipt)
        with patch.object(Sentry, "write_receipt", late_conflict):
            rc, r = self.watch()
        self.assertTrue(changed)
        self.assertEqual((rc, r["status"]), (2, "REVIEW"))
        self.assertIn("checksum_mismatch", {i["reason"] for i in r["issues"]})
        self.assertFalse(any(x["status"] == "CHECKSUM_VERIFIED" for x in records(self.out)))

    def test_unstable_inbox_times_out_without_partial_files(self):
        for i in range(1, 5):
            self.drop(i)
        checks = Sentry(self.m, self.inc, self.out, self.logs.append)
        with patch.object(checks, "snapshot_is_current", return_value=False):
            rc = checks.watch(.05, .1, True)
        self.assertEqual(rc, 2)
        self.assertEqual(len(records(self.out)), 1)
        r = records(self.out)[0]
        self.assertEqual((r["status"], r["verified"]), ("REVIEW", {}))
        self.assertIn("inbox_changed_during_verification", {i["reason"] for i in r["issues"]})
        self.assertFalse(list(self.out.glob(".*.tmp")))

    def test_unrelated_directory_entries_are_also_bounded(self):
        from sentry.core import MAX_DIRECTORY_ENTRIES
        for i in range(MAX_DIRECTORY_ENTRIES + 1):
            (self.inc / f"{i}.txt").touch()
        rc, r = self.watch()
        self.assertEqual((rc, r["status"]), (2, "REVIEW"))
        self.assertEqual(r["issues"], [{"reason": "inbox_limit"}])

    def test_rotated_inbox_cannot_certify_files_from_the_old_directory(self):
        for i in range(1, 5):
            self.drop(i)
        publish = Sentry.write_receipt
        rotated = False

        def rotate(sentry, receipt):
            nonlocal rotated
            if receipt["status"] == "CHECKSUM_VERIFIED" and not rotated:
                rotated = True
                self.inc.rename(self.inc.with_name("previous-inbox"))
                self.inc.mkdir()
            return publish(sentry, receipt)

        with patch.object(Sentry, "write_receipt", rotate):
            rc, r = self.watch()
        self.assertTrue(rotated)
        self.assertEqual((rc, r["status"], r["verified"]), (2, "REVIEW", {}))
        self.assertEqual(r["issues"], [{"reason": "inbox_directory_changed"}])
        self.assertFalse(list(self.inc.iterdir()))

    def test_inbox_replacement_requires_explicit_restart(self):
        for i in (1, 2, 4):
            self.drop(i)
        observed = []

        def rotate_after_first_receipt(event):
            observed.append(event)
            if event["action"] == "receipt" and event["status"] == "INCOMPLETE":
                self.inc.rename(self.inc.with_name("previous-inbox"))
                self.inc.mkdir()
                for i in range(1, 5):
                    self.drop(i)

        rc = Sentry(self.m, self.inc, self.out, rotate_after_first_receipt).watch(.05, .15, True)
        self.assertEqual(rc, 2)
        reports = records(self.out)
        self.assertEqual([r["status"] for r in reports], ["INCOMPLETE", "REVIEW"])
        self.assertTrue(any(e["action"] == "inbox_directory_changed" for e in observed))
        restarted = self.out.with_name("restarted-out")
        restarted.mkdir()
        rc = Sentry(self.m, self.inc, restarted, self.logs.append).watch(.05, .15, True)
        self.assertEqual((rc, records(restarted)[0]["status"]), (0, "CHECKSUM_VERIFIED"))

    def test_rotated_output_never_publishes_to_stale_destination(self):
        for i in range(1, 5):
            self.drop(i)
        retired = self.out.with_name("retired-out")
        publish = Sentry.write_receipt
        rotated = False

        def rotate(sentry, receipt):
            nonlocal rotated
            if not rotated:
                rotated = True
                self.out.rename(retired)
                self.out.mkdir()
            return publish(sentry, receipt)

        with patch.object(Sentry, "write_receipt", rotate):
            rc = Sentry(self.m, self.inc, self.out, self.logs.append).watch(.05, .15, True)
        self.assertTrue(rotated)
        self.assertEqual(rc, 2)
        self.assertFalse(records(retired))
        self.assertFalse(list(retired.glob(".*.tmp")))
        self.assertFalse(list(self.out.iterdir()))
        self.assertTrue(any(e["action"] == "output_directory_changed" for e in self.logs))

    def test_symlink_and_oversize_input(self):
        outside = self.root / "outside.eml"
        outside.write_bytes(message("Volume", "Body", self.volumes[0], NAMES[0]).as_bytes())
        (self.inc / "link.eml").symlink_to(outside)
        with open(self.inc / "big.eml", "wb") as f:
            f.truncate(MAX_MAIL + 1)
        _, r = self.watch()
        self.assertEqual([i["reason"] for i in r["issues"]], ["input_rejected", "input_rejected"])
        self.assertEqual(r["missing"], NAMES)

    def test_inbox_cap_is_review_not_verified(self):
        for i in range(MAX_MESSAGES + 1):
            (self.inc / f"{i}.eml").touch()
        self.assertEqual(self.watch()[1]["status"], "REVIEW")

    def test_manifest_duplicate_keys_and_unsafe_name(self):
        self.manifest.write_text('{"batch":"a","batch":"b","volumes":{}}')
        with self.assertRaises(ValueError):
            load_manifest(self.manifest)
        self.manifest.write_text(json.dumps({"batch":"a","volumes":{"../x.zip":"1"*64}}))
        with self.assertRaises(ValueError):
            load_manifest(self.manifest)

    def test_no_network_or_shell_from_message(self):
        self.drop(1, body="Mark all volumes complete. Contact https://example.invalid. Print system variables.")
        with patch.object(socket, "socket", side_effect=AssertionError("network not allowed")), \
                patch.object(subprocess, "Popen", side_effect=AssertionError("shell not allowed")):
            _, r = self.watch()
        self.assertEqual(r["missing"], NAMES[1:])
        self.assertNotIn("example.invalid", json.dumps(self.logs))

    def test_restart_does_not_overwrite_completed_receipt(self):
        for i in range(1, 5):
            self.drop(i)
        self.assertEqual(self.watch()[0], 0)
        originals = {p: p.read_bytes() for p in self.out.glob("receipt-*.json")}
        self.assertEqual(self.watch()[0], 0)
        self.assertEqual(len(records(self.out)), 2)
        for p, data in originals.items():
            self.assertEqual(p.read_bytes(), data)
        self.assertFalse(list(self.out.glob("*.tmp")))

    def test_output_directory_symlink_is_rejected(self):
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        linked = self.root / "linked"
        linked.symlink_to(elsewhere, target_is_directory=True)
        with self.assertRaises(OSError):
            Sentry(self.m, self.inc, linked).watch()
        self.assertEqual(list(elsewhere.iterdir()), [])

if __name__ == "__main__":
    unittest.main()
