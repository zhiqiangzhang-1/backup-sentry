import argparse
import math
from pathlib import Path
from .core import Sentry, load_manifest

def say(e):
    tail = ", ".join(f"{k}={v}" for k, v in e.items()
                     if k not in {"utc", "run", "elapsed_s", "action"})
    print(f"{e['elapsed_s']:06.2f}s | {e['action'].upper():13} | {tail}", flush=True)

def main():
    p = argparse.ArgumentParser(description="Verify split backup deliveries in an offline EML inbox.")
    p.add_argument("--inbox", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--timeout", type=float, default=60)
    p.add_argument("--interval", type=float, default=.25)
    p.add_argument("--stop-on-verified", action="store_true")
    a = p.parse_args()
    if not math.isfinite(a.timeout) or not .1 <= a.timeout <= 86400 or not .05 <= a.interval <= 10:
        p.error("timeout must be 0.1–86400 seconds and interval 0.05–10 seconds")
    try:
        return Sentry(load_manifest(a.manifest), a.inbox, a.out, say).watch(a.interval, a.timeout, a.stop_on_verified)
    except (OSError, ValueError) as e:
        p.error(str(e))

if __name__ == "__main__":
    raise SystemExit(main())
