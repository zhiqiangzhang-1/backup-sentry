"""Offline receiver-side reconciler. Attachment bytes are hashed, never extracted."""
import errno
import hashlib
import io
import json
import os
import re
import signal
import stat
import time
from datetime import datetime, timezone
from email import policy
from email.parser import Parser
from uuid import uuid4

from .router import Router

MAX_MAIL = 24 * 1024 * 1024
MAX_MESSAGES = 128
MAX_DIRECTORY_ENTRIES = 512
MAX_PARTS = 96
SAFE_BATCH = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
SAFE_ZIP = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}\.zip", re.ASCII)
SAFE_DIGEST = re.compile(r"[0-9a-f]{64}")

def sha(b):
    return hashlib.sha256(b).hexdigest()

def distinct(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError("duplicate manifest key")
        result[k] = v
    return result

def load_manifest(path):
    with open(path, "rb") as f:
        data = f.read(16385)
    if len(data) > 16384:
        raise ValueError("manifest too large")
    m = json.loads(data, object_pairs_hook=distinct)
    if not isinstance(m, dict) or set(m) != {"batch", "volumes"}:
        raise ValueError("manifest schema")
    if not isinstance(m["batch"], str) or not SAFE_BATCH.fullmatch(m["batch"]):
        raise ValueError("manifest batch")
    v = m["volumes"]
    if not isinstance(v, dict) or not 1 <= len(v) <= 32:
        raise ValueError("manifest volume count")
    if any(not SAFE_ZIP.fullmatch(n) or not isinstance(h, str) or not SAFE_DIGEST.fullmatch(h)
           for n, h in v.items()) or len(set(v.values())) != len(v):
        raise ValueError("manifest volume entries must have unique valid SHA-256")
    return m

def open_dir(path):
    return os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)

class DirectoryChanged(Exception):
    def __init__(self, kind):
        super().__init__(kind)
        self.kind = kind

def ensure_directory_current(path, fd, kind):
    # Linux keeps an open descriptor alive across rename. A pinned descriptor
    # makes children safe to open relative to it, but does not prove the configured
    # path still names that directory.
    try:
        configured = os.stat(path, follow_symlinks=False)
        if stat.S_ISDIR(configured.st_mode) and os.path.samestat(configured, os.fstat(fd)):
            return
    except OSError:
        pass
    raise DirectoryChanged(kind)

def file_stamp(s):
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)

def inbox_names(fd):
    names = set()
    with os.scandir(fd) as entries:
        for count, entry in enumerate(entries, 1):
            if count > MAX_DIRECTORY_ENTRIES:
                return None
            if entry.name.endswith(".eml") and not entry.name.startswith("."):
                names.add(entry.name)
                if len(names) > MAX_MESSAGES:
                    return None
    return names

def current_stamp(fd, name):
    return file_stamp(os.stat(name, dir_fd=fd, follow_symlinks=False))

def read_mail(fd, name, expected):
    f = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(f, "rb") as reader:
        a = os.fstat(reader.fileno())
        if not stat.S_ISREG(a.st_mode) or a.st_size > MAX_MAIL:
            raise ValueError("not a bounded regular message")
        if file_stamp(a) != expected:
            raise ValueError("message replaced before read")
        data = reader.read(MAX_MAIL + 1)
        b = os.fstat(reader.fileno())
        if len(data) != a.st_size or file_stamp(b) != expected:
            raise ValueError("message changed during read")
        return data

def parts(msg):
    # Descend only into MIME containers, not an attached e-mail.
    count = 0
    stack = [(msg, 0)]
    while stack:
        part, depth = stack.pop()
        count += 1
        if count > MAX_PARTS or depth > 12:
            raise ValueError("MIME part/depth limit")
        kind = part.get_content_maintype()
        if kind == "message":
            continue
        if kind == "multipart" and part.is_multipart():
            if not part.is_attachment():
                stack.extend((child, depth + 1) for child in reversed(list(part.iter_parts())))
        else:
            yield part

def digest_part(part):
    data = part.get_payload(decode=True)
    if data is None or part.defects:
        return None
    return sha(data)

def parse_message(data):
    # Match BytesParser's ASCII/surrogateescape mapping without materializing
    # a second whole-message string. Preserve wire line endings for digests
    # of attachments that do not use a transfer encoding.
    with io.TextIOWrapper(io.BytesIO(data), encoding="ascii",
                          errors="surrogateescape", newline="") as stream:
        return Parser(policy=policy.default).parse(stream)

class Stop(BaseException):
    pass

class Sentry:
    def __init__(self, manifest, inbox, out, emit=print):
        self.manifest, self.inbox, self.out = manifest, inbox, out
        self.emit = emit
        self.router = Router()
        self.cache = {}
        self.run = uuid4().hex[:12]
        self.start = time.monotonic()
        self.seq = 0
        self.previous = None
        self.last_escalation = None
        self.scan_stamps = {}
        self._publishing_receipt = False
        self._stop_requested = False

    def event(self, action, *, announce=True, **data):
        entry = {"run": self.run, "utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                 "elapsed_s": round(time.monotonic() - self.start, 3), "action": action, **data}
        self.audit.write(json.dumps(entry, sort_keys=True) + "\n")
        self.audit.flush()
        if announce:
            self.emit(entry)
        return entry

    def snapshot_is_current(self):
        try:
            if inbox_names(self.in_fd) != self.scan_stamps.keys():
                return False
            if any(current_stamp(self.in_fd, name) != stamp for name, stamp in self.scan_stamps.items()):
                return False
            # Catch entries arriving during the per-file identity check.
            return inbox_names(self.in_fd) == self.scan_stamps.keys()
        except OSError:
            return False

    def write_receipt(self, receipt):
        return self._write_receipt(receipt, check_inbox=True)

    def _write_receipt(self, receipt, check_inbox):
        ensure_directory_current(self.out, self.out_fd, "output")
        self.seq += 1
        final = f"receipt-{self.run}-{self.seq:03}.json"
        tmp = f".receipt-{self.run}-{self.seq:03}.tmp"
        created = False
        try:
            try:
                new = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=self.out_fd)
            except OSError as failure:
                # An already-open audit may still work when creating files no longer does.
                # If it cannot be written, keep the original output error for the CLI.
                try:
                    self.event("output_write_failed", announce=False, stage="receipt_create",
                               error=errno.errorcode.get(failure.errno, "UNKNOWN"),
                               operator_action="check_output_and_restart")
                except OSError:
                    pass
                raise
            created = True
            with os.fdopen(new, "w") as f:
                json.dump(receipt, f, indent=2, sort_keys=True)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            # Recheck the inbox as late as possible. A fresh, bounded recheck catches
            # known changes, but is not a filesystem transaction or a future guarantee.
            if check_inbox:
                ensure_directory_current(self.inbox, self.in_fd, "inbox")
            if receipt["status"] == "CHECKSUM_VERIFIED" and not self.snapshot_is_current():
                self.event("inbox_changed", reason="verification_withheld")
                return False
            if check_inbox:
                ensure_directory_current(self.inbox, self.in_fd, "inbox")
            ensure_directory_current(self.out, self.out_fd, "output")
            # link() publishes a complete, new file and never overwrites an existing receipt.
            # Complete the audit of a receipt once its local publication starts.
            # A stop during this short section still prevents all subsequent mail work.
            self._publishing_receipt = True
            if self._stop_requested:
                raise Stop()
            os.link(tmp, final, src_dir_fd=self.out_fd, dst_dir_fd=self.out_fd, follow_symlinks=False)
            entry = self.event("receipt", announce=False, file=final, status=receipt["status"],
                               missing=receipt["missing"], verified=len(receipt["verified"]),
                               duplicates=receipt["duplicates"], restore=receipt["restore"])
        finally:
            try:
                if created:
                    os.unlink(tmp, dir_fd=self.out_fd)
            except FileNotFoundError:
                pass
            finally:
                self._publishing_receipt = False
        if self._stop_requested:
            raise Stop()
        self.emit(entry)
        return True

    def scan(self):
        volumes = self.manifest["volumes"]
        by_hash = {h: n for n, h in volumes.items()}
        matches = {n: [] for n in volumes}
        issues = []
        self.scan_stamps = {}
        inventory = inbox_names(self.in_fd)
        if inventory is None:
            return self.receipt(matches, [{"reason": "inbox_limit"}], scope_error=True)
        # Only retain current input observations; withdrawn deliveries cannot count.
        for stale in self.cache.keys() - set(inventory):
            del self.cache[stale]
        deferred = []
        for name in sorted(inventory):
            ref = sha(name.encode("utf-8", "surrogateescape"))[:10]
            try:
                s = os.stat(name, dir_fd=self.in_fd, follow_symlinks=False)
                stamp = file_stamp(s)
                self.scan_stamps[name] = stamp
                row = self.cache.get(name)
                if not row or row["stamp"] != stamp:
                    self.event("read", message=ref, bytes=s.st_size)
                    data = read_mail(self.in_fd, name, stamp)
                    route, margin, candidates, problems, pending = self.inspect(data)
                    row = dict(stamp=stamp, digest=sha(data), candidates=candidates,
                               problems=problems, pending=pending, fallback=None)
                    self.cache[name] = row
                    self.event("route", message=ref, model="naive-bayes", route=route,
                               margin=margin, hashed=len(candidates), deferred=pending)
            except (OSError, ValueError, RecursionError):
                self.cache.pop(name, None)
                issues.append({"message": ref, "reason": "input_rejected"})
                continue
            issues.extend(self.problem_details(ref, row["problems"]))
            for filename, digest, slot in row["candidates"]:
                self.reconcile((filename, digest, ref, row["digest"], slot), volumes, by_hash, matches, issues)
            if row["pending"]:
                deferred.append((name, ref, row))
        must_expand = any(not copies for copies in matches.values())
        deferred = [(name, ref, row) for name, ref, row in deferred
                    if must_expand or row["fallback"] is not None]
        if deferred:
            key = tuple((ref, row["digest"]) for _, ref, row in deferred)
            if must_expand and key != self.last_escalation:
                self.event("escalation", reason="unresolved_volumes", messages=len(deferred))
                self.last_escalation = key
            for name, ref, row in deferred:
                try:
                    if row["fallback"] is None:
                        data = read_mail(self.in_fd, name, row["stamp"])
                        if sha(data) != row["digest"]:
                            raise ValueError("message changed before second pass")
                        _, _, extra, problems, _ = self.inspect(data, opaque_only=True)
                        row["fallback"] = (extra, problems)
                        self.event("deep_check", message=ref, hashed=len(extra))
                    extra, problems = row["fallback"]
                except (OSError, ValueError, RecursionError):
                    issues.append({"message": ref, "reason": "deep_read_rejected"})
                    continue
                issues.extend(self.problem_details(ref, set(problems) - set(row["problems"])))
                for filename, digest, slot in extra:
                    self.reconcile((filename, digest, ref, row["digest"], slot), volumes, by_hash, matches, issues)
        else:
            self.last_escalation = None
        return self.receipt(matches, issues)

    @staticmethod
    def problem_details(ref, problems):
        for reason, detail in sorted(problems):
            issue = {"message": ref, "reason": reason}
            if detail:
                issue["defect" if reason == "message_parse_defect" else "volume"] = detail
            yield issue

    def inspect(self, data, opaque_only=False):
        msg = parse_message(data)
        problems = [("message_parse_defect", type(d).__name__) for d in msg.defects]
        if problems:
            return "uncertain", 0, [], sorted(set(problems)), 0
        subject = str(msg.get("Subject", ""))[:1200]
        body = []
        attachments = []
        candidates = []
        pending = 0
        for p in parts(msg):
            filename = p.get_filename()
            if p.is_attachment() and (p.get_content_type() in {"application/zip", "application/octet-stream"}
                                      or bool(filename and filename.lower().endswith(".zip"))):
                attachments.append((filename, p))
            elif not p.is_attachment() and p.get_content_type() == "text/plain" and not body:
                payload = p.get_payload(decode=True) or b""
                body.append(payload[:2800].decode("utf-8", "replace"))
        route, margin = self.router.classify(subject + " " + " ".join(body))
        for slot, (filename, p) in enumerate(attachments, 1):
            named = filename in self.manifest["volumes"]
            if (opaque_only and named) or (not opaque_only and not named and route != "delivery"):
                pending += int(not opaque_only)
                continue
            dg = digest_part(p)
            if dg is None:
                problems.append(("attachment_decode_defect", filename if named else ""))
            else:
                candidates.append((filename, dg, slot))
        return route, margin, candidates, sorted(set(problems)), pending

    @staticmethod
    def reconcile(item, volumes, by_hash, matches, issues):
        filename, digest, ref, message_hash, slot = item
        if filename in volumes and digest != volumes[filename]:
            issues.append({"message": ref, "volume": filename, "reason": "checksum_mismatch",
                           "observed_sha256": digest})
            return
        identity = by_hash.get(digest)
        if identity:
            matches[identity].append({"message": ref, "message_sha256": message_hash, "slot": slot,
                                      "sha256": digest, "identity": "name_and_hash" if filename == identity
                                      else "hash_only"})

    def receipt(self, matches, issues, scope_error=False):
        verified = {name: copies for name, copies in matches.items() if copies}
        missing = sorted(set(matches) - set(verified))
        blocked = any(i["reason"] in {"checksum_mismatch", "input_rejected",
                                       "deep_read_rejected", "message_parse_defect"}
                      or (i["reason"] == "attachment_decode_defect" and "volume" in i)
                      for i in issues)
        if scope_error:
            status = "REVIEW"
        elif missing:
            status = "INCOMPLETE"
        elif blocked:
            status = "REVIEW"
        else:
            status = "CHECKSUM_VERIFIED"
        return {"batch": self.manifest["batch"], "status": status, "verified": verified,
                "missing": missing, "issues": issues, "restore": "NOT_TESTED",
                "duplicates": sum(len(c) - 1 for c in verified.values()),
                "expected": self.manifest["volumes"]}

    def watch(self, interval=.25, timeout=60, stop_on_verified=False):
        old = {}
        self.in_fd = open_dir(self.inbox)
        try:
            self.out_fd = open_dir(self.out)
            try:
                if os.path.samestat(os.fstat(self.in_fd), os.fstat(self.out_fd)):
                    raise ValueError("inbox and output must differ")
                fd = os.open(f"trace-{self.run}.jsonl", os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                             0o600, dir_fd=self.out_fd)
                with os.fdopen(fd, "w") as self.audit:
                    def stop(signum, frame):
                        if self._publishing_receipt:
                            self._stop_requested = True
                        else:
                            raise Stop()
                    for sig in (signal.SIGINT, signal.SIGTERM):
                        old[sig] = signal.signal(sig, stop)
                    try:
                        try:
                            self.event("watching", batch=self.manifest["batch"], model="naive-bayes",
                                       paid_api_cost=0)
                            while True:
                                ensure_directory_current(self.out, self.out_fd, "output")
                                ensure_directory_current(self.inbox, self.in_fd, "inbox")
                                receipt = self.scan()
                                observed = bool(receipt["verified"] or receipt["issues"])
                                if (observed or self.previous is not None) and receipt != self.previous:
                                    if not self.write_receipt(receipt):
                                        remaining = timeout - (time.monotonic() - self.start)
                                        if remaining > 0:
                                            time.sleep(min(interval, remaining))
                                            continue
                                        receipt = self.receipt(
                                            {name: [] for name in self.manifest["volumes"]},
                                            [{"reason": "inbox_changed_during_verification"}], scope_error=True)
                                        if receipt != self.previous:
                                            self.write_receipt(receipt)
                                    self.previous = receipt
                                if stop_on_verified and receipt["status"] == "CHECKSUM_VERIFIED":
                                    self.event("finished", status=receipt["status"])
                                    return 0
                                remaining = timeout - (time.monotonic() - self.start)
                                if remaining <= 0:
                                    if self.previous is None:
                                        self.write_receipt(receipt)
                                    self.event("window_closed", status=receipt["status"])
                                    return 0 if receipt["status"] == "CHECKSUM_VERIFIED" else 2
                                # Keep the final scan without intentionally waiting past the deadline.
                                time.sleep(min(interval, remaining))
                        except DirectoryChanged as change:
                            reason = change.kind + "_directory_changed"
                            self.event(reason, reason="configured_path_changed", operator_action="restart")
                            if change.kind == "inbox":
                                review = self.receipt(
                                    {name: [] for name in self.manifest["volumes"]},
                                    [{"reason": reason}], scope_error=True)
                                try:
                                    self._write_receipt(review, check_inbox=False)
                                except DirectoryChanged:
                                    self.event("output_directory_changed",
                                               reason="configured_path_changed", operator_action="restart")
                            return 2
                    except Stop:
                        self.event("cancelled", note="pending work stopped; existing receipts preserved")
                        return 130
            finally:
                os.close(self.out_fd)
        finally:
            os.close(self.in_fd)
            for sig, handler in old.items():
                signal.signal(sig, handler)
