"""Align supplied lyrics to a local recording in a short-lived CPU process."""

import math
import os
from pathlib import Path
import resource
import stat
import sys
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parent
CPU_ROOT = ROOT / "Pico-Scribe-Song-CPU"
CPU_MANIFEST = CPU_ROOT / "dist/song/song-fast.json"
MAX_AUDIO = 512 * 1024 * 1024
MAX_TEXT = 96 * 1024


def check_local(path, limit):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
        raise ValueError("Expected a nonempty local file within size limits")
    return info


def prepare():
    os.umask(0o077)
    os.nice(10)
    os.environ.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", PATH="/usr/bin:/bin")
    # Never import a different singing package on a partial installation.
    if not (CPU_ROOT / "singing/__init__.py").is_file() or not CPU_MANIFEST.is_file():
        raise FileNotFoundError("Missing Pico Scribe Song CPU. Reinstall lyric timing in Matrix Setup.")
    sys.path.insert(0, str(CPU_ROOT))
    # Bound decoder and model allocations even when the input is malformed.
    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    ceiling = 2 * 1024**3
    if soft == resource.RLIM_INFINITY or soft > ceiling:
        if hard != resource.RLIM_INFINITY:
            ceiling = min(hard, ceiling)
        resource.setrlimit(resource.RLIMIT_AS, (ceiling, hard))


def estimate(audio, lyrics):
    from singing import sync

    if not lyrics.strip() or "\0" in lyrics:
        raise ValueError("Expected plain UTF-8 lyrics")
    result = sync(audio, lyrics, model=CPU_MANIFEST)
    words = result["words"]
    # Follow the bundle's own weak-overall warning. A forced match can
    # otherwise produce plausible timestamps for completely different words.
    if not words or sum(w["review"] for w in words) * 2 >= len(words):
        raise ValueError("Insufficient vocal match")
    previous = -1
    for line in result["lines"]:
        start = line["start"]
        if not math.isfinite(start) or not (0 <= start < result["duration"] and start > previous):
            raise ValueError("Invalid line timing")
        previous = start
    return result


def generate(audio, source):
    result = estimate(audio, source.read_text(encoding="utf-8-sig"))
    from singing.export import render

    lrc, _ = render(result)
    if not lrc.strip():
        raise ValueError("No timed lines")
    return lrc


def publish(target, text):
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    out = NamedTemporaryFile("w", dir=target.parent, encoding="utf-8", delete=False)
    tmp = Path(out.name)
    try:
        with out:
            out.write(text)
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)


def main(audio, source, target):
    prepare()
    check_local(audio, MAX_AUDIO)
    check_local(source, MAX_TEXT)
    if target.is_symlink() or (target.exists() and
            (not target.is_file() or target.samefile(audio) or target.samefile(source))):
        raise ValueError("Expected a separate LRC destination")
    publish(target, generate(audio, source))


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit("Usage: sync AUDIO TEXT OUTPUT_LRC")
    try:
        main(*map(Path, sys.argv[1:]))
    except Exception as exc:
        sys.exit(f"Alignment failed: {exc or type(exc).__name__}")
