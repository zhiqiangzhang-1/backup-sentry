"""Generate real, fictional MIME deliveries and run an independent inbox watcher."""
import argparse
import base64
import io
import json
import os
import selectors
import signal
import subprocess
import sys
import tempfile
import time
from email.message import EmailMessage
from email.policy import SMTP
from pathlib import Path
from zipfile import ZipFile

from .core import sha

NAMES = [f"larkspur-v{i}.zip" for i in range(1, 5)]
BATCH = "larkspur-nightly"

def zip_bytes(i):
    stream = io.BytesIO()
    with ZipFile(stream, "w") as archive:
        from zipfile import ZipInfo
        archive.writestr(ZipInfo(f"record-{i}.txt"), f"Synthetic export shard {i}.\n")
    return stream.getvalue()

def message(subject, body, data=None, name=None):
    m = EmailMessage(policy=SMTP)
    m["From"] = "sandbox-export@larkspur.example"
    m["To"] = "receiver@larkspur.example"
    m["Subject"] = subject
    m.set_content(body)
    if data is not None:
        m.add_attachment(data, maintype="application", subtype="zip", filename=name)
    return m

def deliver(inbox, path, m):
    tmp = inbox / ("." + path)
    tmp.write_bytes(m.as_bytes())
    os.replace(tmp, inbox / path)

def setup(root):
    root.mkdir(parents=True, exist_ok=True)
    inbox, out = root / "inbox", root / "out"
    inbox.mkdir()
    out.mkdir()
    payloads = [zip_bytes(i) for i in range(1, 5)]
    manifest = root / "manifest.json"
    manifest.write_text(json.dumps({"batch": BATCH, "volumes": dict(zip(NAMES, map(sha, payloads)))}) + "\n")
    return inbox, out, manifest, payloads

def records(out):
    return [json.loads(p.read_text()) for p in sorted(out.glob("receipt-*.json"))]

def await_incomplete(out, child, missing, deadline, duplicates=None):
    """Wait for a milestone without confusing earlier receipts with failure."""
    while time.monotonic() < deadline:
        receipts = records(out)
        if any(r["status"] != "INCOMPLETE" for r in receipts):
            raise RuntimeError("unexpected receipt before the late delivery")
        if any(r["missing"] == missing and
               (duplicates is None or r["duplicates"] == duplicates) for r in receipts):
            return
        rc = child.poll()
        if rc is not None:
            raise RuntimeError(f"watcher exited before the incomplete milestone ({rc})")
        time.sleep(.05)
    raise RuntimeError(f"timed out waiting for incomplete receipt: {missing}")

def run(root, cancel=False, scale=1, staggered=False):
    inbox, out, manifest, p = setup(root)
    timeout = max(6, 15*scale)
    args = [sys.executable, "-m", "sentry", "--inbox", str(inbox), "--out", str(out),
            "--manifest", str(manifest), "--timeout", str(timeout), "--stop-on-verified"]
    if cancel:
        return run_active_cancel(inbox, out, args, p)
    print("SANDBOX | local inbox; four manifest volumes; no credentials or network", flush=True)
    child = subprocess.Popen(args)
    try:
        deadline = time.monotonic() + timeout
        deliver(inbox, "001.eml", message("Tier B snapshot handoff", "First shard attached.", p[0], NAMES[0]))
        if staggered:
            await_incomplete(out, child, NAMES[1:], deadline)
        deliver(inbox, "002.eml", message("Fourth volume from archive", "Recovery slice enclosed.", p[3], NAMES[3]))
        if staggered:
            await_incomplete(out, child, NAMES[1:3], deadline)
        deliver(inbox, "003.eml", message("Quarterly invoice agenda", "Please review the travel expense report.", p[1], "opaque-8c.zip"))
        deliver(inbox, "004.eml", message("Resending archive volume one", "Same snapshot payload.", p[0], NAMES[0]))
        await_incomplete(out, child, [NAMES[2]], deadline, duplicates=1)
        print("DELIVERY | Volumes 1, 4 and 2 received; one resend; volume 3 not yet delivered.", flush=True)
        deliver(inbox, "005.eml", message("A parcel for restore", "Recovery bundle segment; landed late.", p[2], "delivery-093.zip"))
        print("DELIVERY | Late attachment landed under an opaque filename; no operator input.", flush=True)
        rc = child.wait(timeout=timeout)
        rs = records(out)
        if (rc != 0 or len(rs) < 2 or any(r["status"] != "INCOMPLETE" for r in rs[:-1])
                or rs[-1]["status"] != "CHECKSUM_VERIFIED" or sorted(rs[-1]["verified"]) != NAMES
                or rs[-1]["missing"] or rs[-1]["duplicates"] != 1 or rs[-1]["restore"] != "NOT_TESTED"):
            raise RuntimeError("watcher did not produce a single final 4/4 checksum verification")
        print("CHECK | 4/4 byte hashes match; 1 duplicate not counted; actual restore not tested.", flush=True)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
    return out

def run_review(root):
    """Exercise a valid full set plus a broken named resend in a real child."""
    inbox, out, manifest, payloads = setup(root)
    args = [sys.executable, "-m", "sentry", "--inbox", str(inbox), "--out", str(out),
            "--manifest", str(manifest), "--timeout", "10", "--stop-on-verified"]
    for i, payload in enumerate(payloads, 1):
        deliver(inbox, f"{i:03}.eml", message("Backup volume", "Snapshot delivery.", payload, NAMES[i-1]))
    bad_copy = inbox / "damaged-resend.eml"
    raw = message("Backup resend", "This duplicate is damaged.", payloads[2], NAMES[2]).as_bytes()
    encoded = base64.b64encode(payloads[2])[:20]
    assert encoded in raw
    bad_copy.write_bytes(raw.replace(encoded, b"!" + encoded, 1))
    print("SANDBOX | 4 good volumes and 1 malformed resend naming volume 3.", flush=True)
    child = subprocess.Popen(args)
    try:
        deadline = time.monotonic() + 5
        first = []
        while not first and time.monotonic() < deadline:
            first = records(out)
            if not first:
                time.sleep(.05)
        assert len(first) == 1 and first[0]["status"] == "REVIEW" and not first[0]["missing"]
        assert any(x.get("volume") == NAMES[2] and x["reason"] == "attachment_decode_defect"
                   for x in first[0]["issues"])
        print("CHECK | 4/4 match, but the unreadable named resend still requires review.", flush=True)
        time.sleep(2)
        print("DELIVERY | Fixture producer withdraws the damaged duplicate; no operator input.", flush=True)
        bad_copy.unlink()
        rc = child.wait(timeout=5)
        assert rc == 0 and [r["status"] for r in records(out)] == ["REVIEW", "CHECKSUM_VERIFIED"]
        print("CHECK | Automatic recheck now verifies all four; restore untested.", flush=True)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
    return out

def run_rotation(root):
    """Verify that moving an inbox aside never silently changes trust boundaries."""
    inbox, out, manifest, payloads = setup(root)
    archive = inbox.with_name("previous-inbox")
    args = [sys.executable, "-m", "sentry", "--inbox", str(inbox), "--out", str(out),
            "--manifest", str(manifest), "--timeout", "8", "--stop-on-verified"]
    for i in (1, 2, 4):
        deliver(inbox, f"{i:03}.eml", message("Backup volume", "Snapshot delivery.", payloads[i-1], NAMES[i-1]))
    print("SANDBOX | 3 volumes in the configured local inbox.", flush=True)
    child = subprocess.Popen(args)
    try:
        deadline = time.monotonic() + 4
        first = []
        while not first and time.monotonic() < deadline:
            first = records(out)
            if not first:
                time.sleep(.05)
        assert len(first) == 1 and first[0]["status"] == "INCOMPLETE" and first[0]["missing"] == [NAMES[2]]
        time.sleep(.8)
        print("DELIVERY | Fixture producer moves the inbox aside and creates a replacement.", flush=True)
        inbox.rename(archive)
        inbox.mkdir()
        rc = child.wait(timeout=5)
        assert rc == 2
        previous, current = records(out)
        assert previous == first[0] and current["status"] == "REVIEW" and not current["verified"]
        assert current["issues"] == [{"reason": "inbox_directory_changed"}] and not list(inbox.iterdir())
        print("CHECK | Watcher exits in REVIEW and asks for an explicit restart; old receipts preserved.",
              flush=True)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
    return out

def run_active_cancel(inbox, out, args, payloads):
    # Real work queue: 1 large attachment and 4 remaining deliveries.
    heavy = b"synthetic workload\x00" * 490_000
    deliver(inbox, "000.eml", message("Snapshot archive payload", "Inspect this attachment.",
                                      heavy, "other-generation.zip"))
    for i, (name, data) in enumerate(zip(NAMES, payloads), 1):
        deliver(inbox, f"{i:03}.eml", message("Backup volume", "Snapshot delivery.", data, name))
    before = {p.name: sha(p.read_bytes()) for p in inbox.iterdir()}
    print("SANDBOX | separate run; 5 received messages queued, including a ~9 MiB attachment.", flush=True)
    child = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        with selectors.DefaultSelector() as sel:
            sel.register(child.stdout, selectors.EVENT_READ)
            pending = b""
            stopped_at = None
            expires = time.monotonic() + 8
            while time.monotonic() < expires and sel.select(timeout=.5):
                data = os.read(child.stdout.fileno(), 8192)
                if not data:
                    break
                pending += data
                while b"\n" in pending:
                    line, pending = pending.split(b"\n", 1)
                    print(line.decode("utf-8", "replace"), flush=True)
                    if b" | READ " in line and stopped_at is None:
                        stopped_at = time.monotonic()
                        child.send_signal(signal.SIGINT)
                        print("OPERATOR | SIGINT sent on the first READ event.", flush=True)
            rc = child.wait(timeout=3)
        assert stopped_at is not None and rc == 130
        elapsed = round((time.monotonic() - stopped_at) * 1000)
        trace = [json.loads(line) for p in out.glob("trace-*.jsonl") for line in p.read_text().splitlines()]
        assert sum(e["action"] == "read" for e in trace) == 1
        assert not any(e["action"] == "route" for e in trace)
        assert trace[-1]["action"] == "cancelled" and not records(out)
        assert before == {p.name: sha(p.read_bytes()) for p in inbox.iterdir()}
        print(f"CHECK | exited {rc} in {elapsed} ms; 4 queued reads skipped; no receipt; originals unchanged.", flush=True)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        child.stdout.close()
    return out

def main():
    ap = argparse.ArgumentParser(description="Run a fully local, timed demo with fictional mail.")
    ap.add_argument("--workdir", type=Path)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--cancel", action="store_true")
    mode.add_argument("--review", action="store_true")
    mode.add_argument("--rotation", action="store_true")
    mode.add_argument("--staggered", action="store_true", help="wait after the first two individual arrivals")
    ap.add_argument("--scale", type=float, default=1)
    a = ap.parse_args()
    if not .3 <= a.scale <= 2:
        ap.error("scale must be 0.3 to 2")
    def launch(path):
        if a.review:
            return run_review(path)
        if a.rotation:
            return run_rotation(path)
        return run(path, a.cancel, a.scale, a.staggered)

    if a.workdir:
        launch(a.workdir)
    else:
        with tempfile.TemporaryDirectory(prefix="backup-sentry-") as d:
            launch(Path(d))

if __name__ == "__main__":
    main()
