"""Local performance comparison for synthetic, ordinary email only."""
import json
import re
import platform
from pathlib import Path
import subprocess
import sys
import tempfile

from sentry import demo

def measure(scenario):
    with tempfile.TemporaryDirectory(prefix="sentry-bench-") as d:
        inbox, _, manifest, payloads = demo.setup(Path(d))
        cases = {"many": (120, 0), "mixed": (48, 768 * 1024), "single-large": (1, 16 * 1024 * 1024), "named-large": (0, 0)}
        count, attachment_bytes = cases[scenario]
        if scenario == "named-large":
            payloads[0] = bytes(16 * 1024 * 1024)
            trusted = json.loads(manifest.read_text())
            trusted["volumes"][demo.NAMES[0]] = demo.sha(payloads[0])
            manifest.write_text(json.dumps(trusted))
        for i, payload in enumerate(payloads):
            demo.deliver(inbox, f"backup-{i:03d}.eml",
                         demo.message("Nightly backup snapshot", "Recovery volume.", payload, demo.NAMES[i]))
        for i in range(count):
            demo.deliver(inbox, f"routine-{i:03d}.eml",
                         demo.message("Quarterly invoice agenda", "Please review travel receipts.",
                                      bytes(attachment_bytes) if attachment_bytes else None,
                                      "routine-archive.zip"))
        total = sum(p.stat().st_size for p in inbox.iterdir())
        previous = None
        for index, style in enumerate(("v4", "candidate", "candidate", "v4", "v4", "candidate")):
            out = Path(d) / f"results-{index}"
            out.mkdir()
            cmd = [sys.executable, "-m", "tests.bench_mime_worker", "--style", style,
                   "--inbox", str(inbox), "--out", str(out), "--manifest", str(manifest),
                   "--timeout", "30", "--stop-on-verified"]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=40)
            receipts = demo.records(out)
            assert proc.returncode == 0 and len(receipts) == 1, proc.stdout + proc.stderr
            assert receipts[0]["status"] == "CHECKSUM_VERIFIED" and sorted(receipts[0]["verified"]) == demo.NAMES
            wanted = json.loads(manifest.read_text())["volumes"]
            assert all(len(entries) == 1 and entries[0]["sha256"] == wanted[name]
                       for name, entries in receipts[0]["verified"].items())
            if previous is not None:
                assert receipts[0] == previous
            previous = receipts[0]
            line = re.search(r"^BENCH style=(\w+) peak=(\d+) wall=([0-9.]+)$", proc.stdout, re.M)
            assert line and line[1] == style
            print(json.dumps(dict(scenario=scenario, style=style, messages=count+4, bytes=total,
                                  wall_s=float(line[3]), peak_rss_kib=int(line[2]))), flush=True)

if __name__ == "__main__":
    print(json.dumps(dict(python=platform.python_version(), system=platform.system(),
                          architecture=platform.machine(), metric="Linux VmHWM in KiB")), flush=True)
    for case in ("many", "mixed", "single-large", "named-large"):
        measure(case)
