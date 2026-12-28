"""Measure local process startup and output formatting, excluding terminal painting."""
import os
from pathlib import Path
import shutil
import statistics
import time

def test(command, loops):
    env = dict(os.environ, TERM="xterm-256color", COLORTERM="truecolor")
    env.pop("NO_COLOR", None)
    times = []
    with open(os.devnull, "wb") as output:
        actions = [(os.POSIX_SPAWN_DUP2, output.fileno(), 1)]
        for i in range(loops + 8):
            start = time.perf_counter_ns()
            pid = os.posix_spawn(command[0], command, env, file_actions=actions)
            _, status = os.waitpid(pid, 0)
            elapsed = (time.perf_counter_ns() - start) / 1000
            if status:
                raise SystemExit(f"{command[0]} failed with wait status {status}")
            if i >= 8:
                times.append(elapsed)
    print(" ".join(command), len(times), "runs microseconds median/p95",
          round(statistics.median(times)), round(sorted(times)[int(len(times) * .95)]))

exe = str(Path(__file__).resolve().with_name("picofetch"))
test([exe, "--color"], 500)
test([exe, "--mini", "--color"], 200)
if fastfetch := shutil.which("fastfetch"):
    test([fastfetch, "--pipe", "false"], 35)
