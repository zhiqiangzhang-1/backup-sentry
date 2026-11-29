"""Capture four actual CLI processes and render their elapsed terminal output.
Pillow, FFmpeg and DejaVu fonts are optional, for reproducing the video only.
"""
import json
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
TRACES = ROOT / "traces" / "v8"
W, H, FPS = 1280, 720, 24
FONTROOT = Path("/usr/share/fonts/truetype/dejavu")

def font(name, n):
    return ImageFont.truetype(str(FONTROOT / name), n)

TITLE = font("DejaVuSans-Bold.ttf", 47)
SUB = font("DejaVuSans.ttf", 21)
BODY = font("DejaVuSans.ttf", 23)
SMALL = font("DejaVuSans-Bold.ttf", 16)
MONO = font("DejaVuSansMono.ttf", 16)
INK, DIM = "#e7f1ff", "#a8bdd6"

def capture(base, name, extra):
    workdir = base / name
    started = time.monotonic()
    cmd = [sys.executable, "-m", "sentry.demo", "--workdir", str(workdir), *extra]
    p = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    lines = []
    with p.stdout:
        for line in p.stdout:
            lines.append((round(time.monotonic() - started, 3), line.rstrip()))
    assert p.wait() == 0
    assert any("CHECK |" in line for _, line in lines)
    (TRACES / (name + "-terminal.json")).write_text(json.dumps(lines, indent=2) + "\n")
    for f in (workdir / "out").iterdir():
        (TRACES / (name + "-" + f.name)).write_bytes(f.read_bytes())
    return lines

def canvas():
    im = Image.new("RGB", (W, H), "#091321")
    draw = ImageDraw.Draw(im)
    draw.rectangle((0, 0, W, 8), fill="#39cfba")
    draw.text((68, 41), "AGENTWARE 2026   /   INBOX & CALENDAR", font=SMALL, fill="#78ddce")
    draw.text((66, 76), "Backup Sentry", font=TITLE, fill=INK)
    return im, draw

def card(title, subtitle, lines):
    im, d = canvas()
    d.rounded_rectangle((66, 198, 1214, 633), radius=23, fill="#111f32", outline="#2d4c65", width=2)
    d.text((110, 241), title, font=TITLE, fill=INK)
    d.text((111, 312), subtitle, font=SUB, fill="#78ddce")
    for i, line in enumerate(lines):
        d.text((111, 385 + i * 51), line, font=BODY, fill=DIM)
    d.text((67, 677), "OFFLINE   /   SYNTHETIC INPUTS   /   NO PAID API", font=SMALL, fill=DIM)
    return im

def clip(rows, elapsed, case):
    im, d = canvas()
    sub = {"normal": "01  /  Unattended from delivery to verified receipt",
           "review": "02  /  A damaged resend blocks clean verification",
           "rotation": "03  /  Directory replacement triggers a safe stop",
           "cancel": "04  /  One interrupt stops the first message check"}[case]
    d.text((68, 141), sub, font=SUB, fill=DIM)
    d.rounded_rectangle((66, 191, 1214, 635), radius=20, fill="#101d2c", outline="#2d4c65", width=2)
    d.text((89, 210), "ACTUAL TERMINAL RECORDING   •   1× real time", font=SMALL, fill="#78ddce")
    visible = [r for t, r in rows if t <= elapsed]
    wrapped = []
    for line in visible:
        color = ("#79efd0" if any(x in line for x in ("CHECK |", "CHECKSUM_VERIFIED"))
                 else "#f6d184" if any(x in line for x in ("INCOMPLETE", "REVIEW", "CANCELLED", "OPERATOR", "DEEP_CHECK"))
                 else DIM)
        for chunk in textwrap.wrap(line, width=108, replace_whitespace=False) or [""]:
            wrapped.append((chunk, color))
    for i, (line, color) in enumerate(wrapped[-15:]):
        d.text((89, 250 + i * 23), line, font=MONO, fill=color)
    last_receipt = next((line for line in reversed(visible) if " | RECEIPT " in line), "")
    state = ("Pending work stopped; no receipt published." if case == "cancel" and any("CANCELLED" in t for t in visible)
             else "Four attachment digests match. Restore itself was not tested."
             if "status=CHECKSUM_VERIFIED" in last_receipt
             else "The watched directory changed. Inspect it and restart explicitly."
             if case == "rotation" and any("INBOX_DIRECTORY_CHANGED" in t for t in visible)
             else "Four digests match, but the damaged named resend still needs review."
             if "status=REVIEW" in last_receipt
             else "A partial batch has arrived. The watcher keeps checking."
             if "status=INCOMPLETE" in last_receipt
             else "Watching the local receiving sandbox.")
    d.text((67, 662), state, font=SUB, fill=INK)
    return im

def render(output, auto, reviewed, rotated, stopped):
    proc = subprocess.Popen(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pixel_format", "rgb24", "-video_size", f"{W}x{H}",
        "-framerate", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf",
        "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(output)],
        stdin=subprocess.PIPE)
    def hold(im, n):
        buf = im.tobytes()
        for _ in range(round(n * FPS)):
            proc.stdin.write(buf)
    try:
        hold(card("Did the backup really arrive?", "A receipt from the receiver, not the sender.",
             ["Volumes arrive out of order and can be resent under different names.",
              "An offline text model prioritizes checks. A trusted manifest decides what counts.",
              "The next clip is one uninterrupted, unattended run with timed synthetic deliveries."]), 6)
        for rows, case in [(auto, "normal"), (reviewed, "review"), (rotated, "rotation"), (stopped, "cancel")]:
            if case == "review":
                hold(card("Four matches are not enough", "An unreadable named resend blocks a clean receipt.",
                    ["The full set is present, but one damaged duplicate names volume 3.",
                     "The watcher reports REVIEW instead of certifying the batch.",
                     "When the fixture producer withdraws it, the watcher reassesses automatically."]), 6)
            if case == "rotation":
                hold(card("The inbox itself can change", "A renamed directory can still be open.",
                    ["A synthetic producer rotates the watched folder.",
                     "The watcher flags REVIEW and stops, preserving its earlier receipt.",
                     "It does not silently switch to an unreviewed replacement."]), 5)
            if case == "cancel":
                hold(card("A separate stop test", "A real queue. One interrupt. No completed receipt.",
                    ["Five messages are waiting, including a large attachment.",
                     "The operator sends SIGINT on the first READ event.",
                     "The audit shows no completed inspection; originals are checked byte for byte." ]), 5)
            for frame in range(round(rows[-1][0]*FPS)+1):
                proc.stdin.write(clip(rows, frame/FPS, case).tobytes())
            hold(clip(rows, rows[-1][0]+.1, case), 7)
        hold(card("What the receipt proves", "Matching SHA-256 on all expected volumes.",
             ["No extraction. No assertion that the application or data can be restored.",
              "The judge can run the same workflow locally with one command.",
              "The inbox is rechecked just before a clean receipt is published."]), 6)
    finally:
        proc.stdin.close()
    if proc.wait():
        raise RuntimeError("video render failed")

if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="sentry-capture-") as tmp:
        base = Path(tmp)
        TRACES.mkdir(parents=True, exist_ok=True)
        render(Path(sys.argv[1]), capture(base, "normal", ["--staggered"]),
               capture(base, "review", ["--review"]), capture(base, "rotation", ["--rotation"]),
               capture(base, "cancel", ["--cancel"]))
