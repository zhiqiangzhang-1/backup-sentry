"""Protect exact MIME evidence when parsing a bounded message incrementally."""
import unittest
from email import policy
from email.parser import BytesParser
from unittest.mock import patch

from sentry.core import Sentry, digest_part, parse_message, sha


def attachment(newline, content, cte=b"8bit"):
    headers = (b"Subject: Nightly backup attachment", b"Content-Type: application/zip",
               b'Content-Disposition: attachment; filename="volume.zip"',
               b"Content-Transfer-Encoding: " + cte)
    return newline.join((*headers, b"", b"")) + content


class ParserChecks(unittest.TestCase):
    def test_unencoded_attachment_preserves_bytes(self):
        for newline in (b"\r\n", b"\n", b"\r"):
            # Squarely cross the parser's read-chunk boundary.
            body = b"payload\xe9" + newline + b"x" * 8250 + newline + b"end\x00"
            raw = attachment(newline, body)
            with self.subTest(newline=newline):
                self.assertEqual(parse_message(raw).get_payload(decode=True), body)
                self.assertEqual(digest_part(parse_message(raw)), sha(body))

    def test_matches_previous_parser_for_transfer_encodings_and_defects(self):
        old_parse = BytesParser(policy=policy.default).parsebytes
        sentry = Sentry({"batch": "fixture", "volumes": {"volume.zip": sha(b"hello")}}, None, None)
        for data, cte in ((b"aGVs\r\nbG8=", b"base64"), (b"!aGVsbG8=", b"base64"),
                          (b"aGVsbG8", b"base64"), (b"hello=0D=0A", b"quoted-printable"),
                          (b"hello\r\n\xff", b"binary")):
            raw = attachment(b"\r\n", data, cte)
            with self.subTest(cte=cte, data=data):
                for opaque_only in (False, True):
                    with patch("sentry.core.parse_message", side_effect=old_parse):
                        expected = sentry.inspect(raw, opaque_only)
                    self.assertEqual(sentry.inspect(raw, opaque_only), expected)
