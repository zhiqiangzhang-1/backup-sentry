"""Measure this executable image, not inherited parent high-water."""
import argparse
import re
import runpy
import sys
import time

from email import policy
from email.parser import BytesParser
from sentry import core

parser = argparse.ArgumentParser(add_help=False)
parser.add_argument("--style", choices=("v4", "candidate"), required=True)
ours, rest = parser.parse_known_args()

if ours.style == "v4":
    core.parse_message = BytesParser(policy=policy.default).parsebytes

start = time.perf_counter()
sys.argv = ["sentry", *rest]
try:
    runpy.run_module("sentry", run_name="__main__", alter_sys=True)
finally:
    with open("/proc/self/status") as f:
        peak = re.search(r"^VmHWM:\s*(\d+) kB", f.read(), re.M)
    if peak is None:
        raise RuntimeError("Linux process VM high-water unavailable")
    print(f"BENCH style={ours.style} peak={peak[1]} wall={time.perf_counter()-start:.5f}", flush=True)
