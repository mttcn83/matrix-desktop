"""Run with python3 verify_fish.py on the configured Matrix terminal account."""
import errno
import os
from pathlib import Path
import pty
import re
import select
import signal
import subprocess
import shutil
import sys
import termios
import time

ENV = dict(os.environ, TERM="xterm-256color", COLORTERM="truecolor", SHELL=shutil.which("fish") or sys.exit("Install Fish to run this test"))
for var in ("NO_COLOR", "PICO_NO_MOTION", "MATRIX_QUIET", "__MATRIX_WELCOME",
            "__matrix_koi_shown", "LINES", "COLUMNS"):
    ENV.pop(var, None)


def dots(data):
    return re.findall("[\u2801-\u28ff]", data.decode())


EXPECTED = dots(subprocess.check_output([Path.home()/".local/bin/picofetch", "--static"], env=ENV))
assert len(EXPECTED) > 100
PROMPT = b"\033]133;A"
HIDE, SHOW = b"\033[?25l", b"\033[?25h"
DA = b"\033[0c"
CONTROL = re.compile(rb"\x1b(?:\[[0-?]*[ -/]*[@-~]|[\]P][^\x07\x1b]*(?:\x07|\x1b\\)|[=>])")
REWIND = re.compile(rb"\x1b\[\d+A\r")
SIZES = [(38, 119), (28, 102), (42, 132)]


def trial(name, inherited=False, resize=False, quiet=False, early=False):
    local = ENV.copy()
    if inherited:
        local["__MATRIX_WELCOME"] = "1"
    if quiet:
        local["MATRIX_QUIET"] = "1"
    pid, fd = pty.fork()
    if not pid:
        os.chdir(Path.home())
        termios.tcsetwinsize(0, (31, 104))
        os.execve(local["SHELL"], ["fish", "--private", "-i"], local)
    buf = bytearray()
    markers = resized = 0
    sent = exited = False
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if not select.select([fd], [], [], max(0, deadline - time.monotonic()))[0]:
                break
            try:
                chunk = os.read(fd, 65536)
            except OSError as e:
                if e.errno == errno.EIO:
                    break
                raise
            if not chunk:
                break
            buf.extend(chunk)
            # Reply to Fish's device-attributes probe like VTE.
            while buf.count(DA) > markers:
                markers += 1
                os.write(fd, b"\033[?65;1;9c")
            # Trigger a separate SIGWINCH at each of three reveal frames.
            if resize and resized < len(SIZES) and HIDE in buf and SHOW not in buf.split(HIDE)[-1]:
                if len(REWIND.findall(buf)) >= resized:
                    termios.tcsetwinsize(fd, SIZES[resized])
                    resized += 1
            if not sent and (PROMPT in buf or early and HIDE in buf):
                os.write(fd, b"math 317+221\r")
                sent = True
            if not exited and buf.count(PROMPT) >= 2:
                os.write(fd, b"exit\r")
                exited = True
        before = bytes(buf).split(PROMPT)[0]
        cells = dots(before)
        errors = []
        if PROMPT not in buf:
            errors.append("no prompt")
        if quiet and (cells or b"SYSTEM" in before):
            errors.append("unexpected greeting")
        if not quiet and (cells[-len(EXPECTED):] != EXPECTED or b"SYSTEM" not in before):
            errors.append("koi absent/incomplete")
        if resize and resized != len(SIZES):
            errors.append(f"only {resized} of {len(SIZES)} live resize events")
        if before.rfind(HIDE) > before.rfind(SHOW):
            errors.append("cursor left hidden")
        if b"\r538\r\n" not in buf or not exited:
            errors.append("input or command failed")
        if b"\xef\xbf\xbd" in buf or b"^[" in buf or b"\033" in CONTROL.sub(b"", buf):
            errors.append("broken escape or UTF-8")
        result = "PASS" if not errors else "FAIL: " + ", ".join(errors)
        print(name, result, f"({len(cells)} cells emitted, {len(EXPECTED)} per final koi)", flush=True)
        return not errors
    finally:
        os.close(fd)
        if os.waitpid(pid, os.WNOHANG)[0] == 0:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            os.waitpid(pid, 0)


cases = [
    ("fresh", {}),
    ("quiet", dict(quiet=True)),
    ("inherited", dict(inherited=True)),
    ("resize", dict(resize=True)),
    ("inherited + resize", dict(inherited=True, resize=True)),
    ("typing during welcome", dict(early=True)),
]
results = [trial(name, **options) for name, options in cases]
sys.exit(int(not all(results)))
