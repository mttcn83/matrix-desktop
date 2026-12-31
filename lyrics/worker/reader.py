"""Local island worker. JSON over pipes, only cue positions go into the cache."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run

AUDIO = (".flac", ".wav", ".mp3", ".ogg", ".opus")
ROOT = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "tubes-matrix"
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "tubes-matrix" / "cues"
MAX_REQUEST = 384 * 1024
MAX_DURATION = 1800


def recordings(request):
    name = request["localName"]
    if not name or name != Path(name).name or name in {".", ".."} or "\0" in name:
        return
    music = Path(request.get("music") or Path.home() / "Music")
    folders = [folder for folder in (ROOT / "lyrics", music)
               if folder.is_absolute() and not folder.is_symlink()]
    direct = request.get("audio")
    if direct:
        path = Path(direct)
        if path.is_absolute() and path.suffix.lower() in AUDIO and not path.is_symlink():
            real = path.resolve()
            if any(real.is_relative_to(folder.resolve()) for folder in [*folders, Path.home()]):
                if real.is_file():
                    yield real
                    return
    # Support web players via the user's own matching local file. Never
    # inspect the browser, fetch audio, or capture a microphone/output stream.
    for folder in folders:
        for ext in AUDIO:
            path = folder / (name + ext)
            if not path.is_symlink() and path.is_file():
                yield path


def check_times(times, count, duration):
    return (isinstance(times, list) and len(times) == count and
            all(type(t) is int and 0 <= t < 86400000 and
                (not duration or t < (duration + 1) * 1000) and
                (i == 0 or t > times[i-1]) for i, t in enumerate(times)))


def signature(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def private_cache():
    # Never follow a redirected cache during reads, writes or eviction.
    if not CACHE.is_absolute() or CACHE.parent.is_symlink():
        return False
    CACHE.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = CACHE.lstat()
    return (stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
            and not info.st_mode & 0o077)


def match(audio, seconds, text, count):
    stamp = signature(run.check_local(audio, run.MAX_AUDIO))
    key = sha256(json.dumps(["song-fast-v1", *stamp, seconds, text]).encode()).hexdigest()
    target = CACHE / (key + ".json")
    try:
        if private_cache() and not target.is_symlink() and target.is_file() and target.stat().st_size < 32_768:
            times = json.loads(target.read_bytes())
            if check_times(times, count, seconds):
                return stamp, target, times
    except (OSError, ValueError):
        pass

    import soundfile
    info = soundfile.info(audio)
    if not 0 < info.duration <= MAX_DURATION or seconds and abs(info.duration - seconds) > 1.5:
        return None
    return stamp, target, None


def align(request):
    lines = request["lines"]
    seconds = request["duration"]
    if type(seconds) not in (int, float) or not 0 <= seconds <= MAX_DURATION:
        return None
    if not isinstance(lines, list) or not 0 < len(lines) <= 1200:
        return None
    if not all(isinstance(line, str) and re.search("[A-Za-z]", line)
               and not re.search(r"[\r\n\x00]", line) for line in lines):
        return None
    text = "\n".join(lines)
    if len(text.encode()) > run.MAX_TEXT:
        return None
    # Skip unreadable copies and different editions before loading weights.
    # Never run more than one inference per request.
    for audio in recordings(request):
        try:
            candidate = match(audio, seconds, text, len(lines))
        except (OSError, ValueError, RuntimeError):
            continue
        if candidate:
            stamp, target, times = candidate
            if times is not None:
                return times
            break
    else:
        return None
    result = run.estimate(audio, text)
    times = [round(line["start"] * 1000) for line in result["lines"]]
    if not check_times(times, len(lines), seconds) or signature(audio.lstat()) != stamp:
        return None
    try:
        if not private_cache() or target.is_symlink():
            return times
        run.publish(target, json.dumps(times))
        files = [p for p in CACHE.glob("*.json") if re.fullmatch("[0-9a-f]{64}", p.stem)
                 and not p.is_symlink() and p.is_file()]
        if len(files) > 128:
            for p in sorted(files, key=lambda f: f.stat().st_mtime_ns)[:-128]:
                p.unlink(missing_ok=True)
    except OSError:
        pass  # A read-only cache should never prevent delivery.
    return times


if __name__ == "__main__":
    try:
        run.prepare()
        payload = sys.stdin.buffer.read(MAX_REQUEST + 1)
        if len(payload) > MAX_REQUEST:
            sys.exit(1)
        print(json.dumps(align(json.loads(payload))))
    except Exception:
        # A missing decoder, unsupported language or weak alignment leaves
        # the original reader intact. Do not write lyrics or paths to logs.
        sys.exit(1)
