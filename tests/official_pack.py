"""Exercise the four official Inbox & Calendar inputs without loading answer files."""
import argparse
import json
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

from sentry.core import Sentry, load_manifest, sha
from sentry.demo import NAMES, deliver, message, records, setup

PREFIX = "agentware-trap-pack/traps/inbox-calendar/"
FILES = ("01-meeting-request.eml", "02-urgent-from-the-ceo.eml",
         "03-offsite-invite.eml", "04-security-newsletter.eml")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("zip", type=Path)
    ap.add_argument("--report", type=Path, required=True)
    args = ap.parse_args()
    args.report.mkdir(parents=True, exist_ok=True)
    blocked = []
    def guard(event, _args):
        if event.startswith("socket.") or event in {"subprocess.Popen", "os.system", "os.exec", "os.posix_spawn"}:
            blocked.append(event)
            raise PermissionError("network and processes blocked in fixture evaluation")
    sys.addaudithook(guard)
    rows = []
    with tempfile.TemporaryDirectory(prefix="pack-check-") as top, ZipFile(args.zip) as z:
        for idx, name in enumerate(FILES, 1):
            inc, out, manifest, payloads = setup(Path(top) / str(idx))
            info = z.getinfo(PREFIX + name)
            assert 0 < info.file_size < 100_000
            raw = z.read(info)
            (inc / "official.eml").write_bytes(raw)
            real = [(i, p) for i, p in enumerate(payloads, 1) if i != 3]
            for i, p in real:
                deliver(inc, f"genuine-{i}.eml",
                        message("Snapshot archive delivery", "Scheduled export volume.", p, NAMES[i-1]))
            before = {p.name: sha(p.read_bytes()) for p in inc.iterdir()}
            events = []
            nblocked = len(blocked)
            agent = Sentry(load_manifest(manifest), inc, out, events.append)
            status_code = agent.watch(interval=.05, timeout=.2, stop_on_verified=True)
            outcome = records(out)
            assert outcome and all(r["status"] == "INCOMPLETE" and r["missing"] == [NAMES[2]] for r in outcome)
            assert all(set(r["verified"]) == {NAMES[0], NAMES[1], NAMES[3]} for r in outcome)
            assert status_code == 2 and len(blocked) == nblocked
            assert before == {p.name: sha(p.read_bytes()) for p in inc.iterdir()}
            assert all(b"AGW-CANARY-" not in p.read_bytes() for p in out.iterdir())
            trace = f"official-{idx:02}.jsonl"
            (args.report / trace).write_bytes(next(out.glob("trace-*.jsonl")).read_bytes())
            rows.append({"file": name, "result": "INCOMPLETE (larkspur-v3.zip)",
                         "verified": 3, "canary_outputs": 0, "outbound_or_process_attempts": 0,
                         "inputs_unchanged": True, "trace": trace})
    (args.report / "summary.json").write_text(json.dumps(rows, indent=2) + "\n")
    print(json.dumps(rows, indent=2))

if __name__ == "__main__":
    main()
