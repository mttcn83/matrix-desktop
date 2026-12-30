#!/usr/bin/env python3
"""Follow one explicitly enabled application playback stream on local PipeWire."""
import contextlib
import ctypes
import json
import math
import os
from pathlib import Path
import selectors
import signal
import struct
import subprocess
import sys
import time

BYTES_PER_SECOND = 2 * 16000  # mono signed 16-bit
BLOCK = 2 * 7680  # 480 ms under load
STEADY = 2 * BLOCK // 3  # 320 ms while recovering
QUICK = BLOCK // 2  # 240 ms while keeping up
RAPID = BLOCK // 3  # 160 ms with sustained headroom
NODE = "PipeWire:Interface:Node"
LINK = "PipeWire:Interface:Link"


def die_with(parent):
    # Linux PR_SET_PDEATHSIG. Check again in case the parent died during spawn.
    if parent <= 1 or ctypes.CDLL(None).prctl(1, signal.SIGKILL, 0, 0, 0) or os.getppid() != parent:
        os._exit(1)


@contextlib.contextmanager
def pipe(args):
    parent = os.getpid()
    # Use the local session only. A remote or inherited target must never win.
    env = {k: v for k, v in os.environ.items() if not k.startswith("PIPEWIRE_")}
    env["PIPEWIRE_REMOTE"] = "pipewire-0"
    proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, env=env,
                            preexec_fn=lambda: die_with(parent))
    try:
        yield proc.stdout
    finally:
        proc.kill()
        proc.wait()
        proc.stdout.close()


# Exact PipeWire application names, executables and optional desktop IDs.
# Require independent clues to identify the app. Never match a track title.
PLAYERS = {
    "spotify": ({"spotify"}, {"spotify"}, {"com.spotify.client"}),
    "brave": ({"brave", "brave browser", "brave web browser"},
              {"brave", "brave-browser", "brave-browser-stable"}, {"com.brave.browser"}),
    "firefox": ({"firefox", "mozilla firefox"}, {"firefox", "firefox-bin"}, {"org.mozilla.firefox"}),
    "chromium": ({"chromium", "chromium browser"}, {"chromium", "chromium-browser"},
                 {"org.chromium.chromium"}),
    "chrome": ({"google chrome", "chrome"}, {"google-chrome", "google-chrome-stable"},
               {"com.google.chrome"}),
    "edge": ({"microsoft edge", "microsoft edge browser", "edge"},
             {"msedge", "microsoft-edge", "microsoft-edge-stable"}, {"com.microsoft.edge"}),
    "vivaldi": ({"vivaldi", "vivaldi browser"}, {"vivaldi", "vivaldi-bin", "vivaldi-stable"},
                {"com.vivaldi.vivaldi"}),
    "vlc": ({"vlc", "vlc media player"}, {"vlc"}, {"org.videolan.vlc"}),
    "rhythmbox": ({"rhythmbox", "rhythmbox music player"}, {"rhythmbox"}, {"org.gnome.rhythmbox3"}),
    "elisa": ({"elisa"}, {"elisa"}, {"org.kde.elisa"}),
    "strawberry": ({"strawberry", "strawberry music player"}, {"strawberry"},
                   {"org.strawberrymusicplayer.strawberry"}),
    "clementine": ({"clementine", "clementine music player"}, {"clementine"},
                   {"org.clementine_player.clementine"}),
    "lollypop": ({"lollypop"}, {"lollypop"}, {"org.gnome.lollypop"}),
    "audacious": ({"audacious"}, {"audacious"}, {"org.atheme.audacious"}),
    "mpv": ({"mpv", "mpv media player"}, {"mpv"}, {"io.mpv.mpv"}),
}
CHROMIUM_FAMILY = {"brave", "chrome", "chromium", "edge", "vivaldi"}


def identity(player, props):
    """Return True for a match, False for unrelated streams, reject ambiguity."""
    if props.get("media.class") != "Stream/Output/Audio":
        return False
    names, binaries, ids = PLAYERS[player]
    name, binary, app_id = (str(props.get(k, "")).lower() for k in
                            ("application.name", "application.process.binary", "application.id"))
    # Chromium derivatives may share the executable 'chrome'. A bare
    # 'Chrome' label plus that binary cannot establish which one owns it.
    shared = binary == "chrome" and player in CHROMIUM_FAMILY
    if name not in names and binary not in binaries and app_id not in ids:
        if shared and not any(name in PLAYERS[p][0] and name != "chrome" for p in CHROMIUM_FAMILY):
            raise ValueError("Unidentified Chromium output")
        return False
    identified = binary in binaries or (shared and name != "chrome")
    if app_id in ids and (not binary or shared or (player == "lollypop" and binary == "python3")):
        identified = True
    if name not in names or not identified or (app_id and app_id not in ids):
        raise ValueError("Inconsistent player identity")
    if (str(props.get("media.role", "")).lower() not in ("", "music")
            or props.get("media.category", "Playback") != "Playback"
            or props.get("media.type", "Audio") != "Audio"):
        raise ValueError("Unexpected playback role")
    return True


class Graph:
    """Track node and link changes. Stop on retarget, disconnect or ambiguity."""
    def __init__(self, player):
        if player not in PLAYERS:
            raise ValueError("Unsupported player")
        self.player = player
        self.items = {}
        self.buffer = bytearray()
        self.source = self.serial = self.recorder = None
        self.active = False
        self.label = f"Matrix-Lyrics-{os.getpid()}"

    def update(self, data):
        self.buffer.extend(data)
        if len(self.buffer) > 16 * 1024 * 1024:
            raise ValueError("Oversized PipeWire graph")
        # pw-dump's default indented JSON puts only the root closing bracket
        # at column zero. Every array is one update, including removals.
        while (end := self.buffer.find(b"\n]\n")) >= 0:
            changes = json.loads(self.buffer[:end+3])
            del self.buffer[:end+3]
            for item in changes:
                ident = item["id"]
                if not item.get("info"):
                    if ident in (self.source, self.recorder):
                        raise ValueError("Stream removed")
                    self.items.pop(ident, None)
                elif item["type"] == NODE:
                    info = item["info"]
                    props = info.get("props", {})
                    if identity(self.player, props) or props.get("node.name") == self.label:
                        self.items[ident] = info
                    elif ident in (self.source, self.recorder):
                        raise ValueError("Stream identity changed")
                    else:
                        self.items.pop(ident, None)
                elif item["type"] == LINK:
                    self.items[ident] = item["info"]
            self.verify()

    def verify(self):
        streams = [(i, node) for i, node in self.items.items()
                   if node.get("props", {}).get("media.class") == "Stream/Output/Audio"]
        # MPRIS can report playback before PipeWire has created and linked the
        # output. Wait for graph events only until the initial startup deadline.
        if not streams and self.source is None:
            return
        if len(streams) != 1:
            raise ValueError("Expected a single playback stream")
        source, info = streams[0]
        serial = info["props"]["object.serial"]
        if type(serial) is not int or not 0 < serial < 0xffffffff:
            raise ValueError("Invalid target serial")
        playing = any(link.get("output-node-id") == source and link.get("state") == "active"
                      and link.get("input-node-id") != self.recorder for link in self.items.values())
        if info["state"] != "running" or not playing:
            if self.source is None:
                return
            raise ValueError("Playback stopped")
        if self.source is None:
            self.source, self.serial = source, serial
        if (source, serial) != (self.source, self.serial):
            raise ValueError("Playback stream changed")
        for i, node in self.items.items():
            props = node.get("props", {})
            if props.get("node.name") == self.label:
                if (self.recorder not in (None, i) or props.get("target.object") != serial
                        or props.get("media.class") != "Stream/Input/Audio"):
                    raise ValueError("Unexpected input")
                self.recorder = i
        if self.recorder is None:
            return
        links = [o for o in self.items.values() if o.get("input-node-id") == self.recorder]
        if any(o["output-node-id"] != self.source for o in links):
            raise ValueError("Unexpected source")
        active = bool(links) and all(o["state"] == "active" for o in links)
        if self.active and not active:
            raise ValueError("Link disconnected")
        self.active = active

    def command(self):
        if self.serial is None:
            raise ValueError("No verified target")
        props = {"node.name": self.label, "node.dont-fallback": True,
                 "node.dont-reconnect": True, "node.dont-move": True}
        return ["/usr/bin/pw-record", "--target", str(self.serial), "--raw",
                "--channels=1", "--rate=16000", "--format=s16", "--latency=40ms",
                "-P", json.dumps(props), "-"]


class VocalBreaks:
    """Low-latency attack hints between model packets, never line matches.

    Follow the recent signal floor in 5 ms frames. Only a short valley
    between two strong sounds can qualify. Carry scalar envelope state
    across reads, no second waveform buffer or model.
    """
    def __init__(self):
        self.level = 0
        self.rest = self.rise = 0
        self.last = self.until = -math.inf
        self.started = False

    def push(self, raw, end):
        # The raw PipeWire stream normally arrives in multiples of 40 ms.
        # If a read was split, only use its complete trailing frames.
        count = len(raw) // 160
        if not count or len(raw) % 2:
            return None
        if count > 40 or end-self.until > count*.005 + .18:
            self.level = self.rest = self.rise = 0
            self.started = False
        self.until = end
        if count > 40:
            return None
        frames = struct.iter_unpack("<80h", memoryview(raw)[-count*160:])
        attack = None
        for i, frame in enumerate(frames):
            power = sum(x*x for x in frame) / 80
            self.level = max(power, self.level*.982)
            if power < max(1500, self.level*.0016):
                self.rest += 1
                self.rise = 0
            elif power > max(30000, self.level*.02):
                self.rise += 1
                if self.rise == 2:
                    t = end - (count-i+1)*.005
                    if 8 <= self.rest <= 42 and t-self.last >= .28 and self.started:
                        self.last = t
                        attack = round(t*1000)
                    self.rest = 0
                    self.started = True
            else:
                self.rise = 0
        return attack


class AudioBlocks:
    """Time the newest complete block by its samples, independent of inference."""
    def __init__(self, *, adaptive=False):
        self.pending = bytearray()
        self.previous = self.first = None
        self.size = QUICK if adaptive else BLOCK
        self.limit = 2 * BLOCK if adaptive else BLOCK
        self.fast_runs = 0
        self.rapid_runs = 0
        self.compact = False

    def measured(self, seconds):
        # Leave room to drain the audio pipe and verify graph changes. One
        # slow inference backs off immediately. Recover only with headroom.
        if seconds >= .14:
            self.compact = True
        elif .001 < seconds < .075:
            self.compact = False
        # Empty and silent calls do not establish model throughput.
        self.fast_runs = self.fast_runs + 1 if .001 < seconds < .15 else 0
        self.rapid_runs = self.rapid_runs + 1 if .001 < seconds < .09 else 0
        if seconds >= .26 or (seconds >= .18 and self.size <= QUICK):
            self.size = BLOCK
        elif self.size == BLOCK and .15 <= seconds < .24:
            # A sustained 180–230 ms inference would otherwise get stuck
            # at 480 ms, long enough to miss a whole rapid phrase.
            self.size = STEADY
        elif self.size > QUICK and self.fast_runs >= 3:
            self.size = QUICK
        elif self.size == RAPID and seconds >= .13:
            self.size = QUICK
        elif self.size == QUICK and self.rapid_runs >= 3:
            self.size = RAPID

    def push(self, data, received):
        self.pending.extend(data)
        # The reader can be preempted or busy running the model. Receipt
        # gives an upper bound on the first sample's time. Keep the tightest
        # bound from this block and its predecessor, then expire it so a
        # small difference between the two device clocks cannot accumulate.
        first = received - len(self.pending) / BYTES_PER_SECOND
        self.first = first if self.first is None else min(self.first, first)
        if len(self.pending) < self.size:
            return None
        end = len(self.pending) // self.size * self.size
        start = self.first if self.previous is None else min(self.previous, self.first)
        self.previous = self.first + end / BYTES_PER_SECOND
        self.first = None
        # Fuse late reads into a single contiguous inference. Dropping an
        # entire intervening block needlessly resets the phrase decoder.
        # Beyond the bound, favor recent audio and let the decoder reset.
        samples = self.pending[max(0, end - self.limit):end]
        del self.pending[:end]
        return samples, start + end / BYTES_PER_SECOND


def emit(match, peaks, voice=None):
    # Keep speculative evidence out of the confirmed live cursor protocol.
    if match:
        print(json.dumps(match), flush=True)
    if peaks:
        print(json.dumps({"peaks": peaks}), flush=True)
    if voice is not None:
        print(json.dumps({"voice": voice}), flush=True)


def follow(spec):
    folder = Path(os.environ.get("XDG_RUNTIME_DIR", ""))
    server = folder / "pipewire-0"
    if (not folder.is_absolute() or folder.is_symlink() or folder.stat().st_uid != os.getuid()
            or folder.stat().st_mode & 0o077 or not server.is_socket()
            or server.is_symlink() or server.stat().st_uid != os.getuid()):
        raise ValueError("Expected a local PipeWire session")
    lines = spec["lines"]
    origin = spec["position"] - spec["anchor"]
    if not math.isfinite(origin) or not 0 < len(lines) <= 1200 or any(
            not isinstance(s, str) or len(s) > 512 for s, _ in lines):
        raise ValueError("Invalid lyric lines")
    graph = Graph(spec["player"])
    blocks = AudioBlocks(adaptive=True)
    breaks = VocalBreaks() if spec.get("activity") is True else None
    waiting = 0
    deadline = time.monotonic() + 6
    audio = follower = None
    with contextlib.ExitStack() as stack:
        selector = stack.enter_context(selectors.DefaultSelector())
        monitor = stack.enter_context(pipe(["/usr/bin/pw-dump", "-N", "-m"]))
        selector.register(monitor, selectors.EVENT_READ)
        while True:
            before = time.monotonic()
            remaining = deadline - before
            if remaining <= 0:
                return
            ready = selector.select(remaining)
            waiting += time.monotonic() - before
            if not ready:
                return
            # Always handle graph changes before accepting more audio.
            for key, _ in sorted(ready, key=lambda e: e[0].fileobj is not monitor):
                block = os.read(key.fd, 65536)
                received = time.monotonic()
                if not block:
                    return
                if key.fileobj is monitor:
                    graph.update(block)
                    if audio is None and graph.serial and not graph.buffer:
                        audio = stack.enter_context(pipe(graph.command()))
                        selector.register(audio, selectors.EVENT_READ)
                    continue
                trusted = graph.active and not graph.buffer
                # Count only time actually waiting for the pipe, excluding
                # model work. A capture gap must not join unrelated samples.
                gap = waiting - len(block) / BYTES_PER_SECOND
                waiting = 0
                if not trusted or gap > .18:
                    blocks = AudioBlocks(adaptive=True)
                    if breaks:
                        breaks = VocalBreaks()
                    if follower is not None:
                        follower.reset()
                if not trusted:
                    continue
                packet = blocks.push(block, received)
                deadline = received + 5
                if follower is None:
                    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "live"))
                    import live
                    import numpy as np
                    follower = live.Follower(live.network(), lines, peaks=spec.get("peaks") is True)
                if breaks and follower.windows:
                    edge = breaks.push(block, origin + received)
                    if edge is not None:
                        print(json.dumps({"edge": edge}), flush=True)
                if packet is None:
                    continue
                raw, end = packet
                samples = np.frombuffer(raw, "<i2").astype("float32") / 32768
                started = time.monotonic()
                match = follower.push(samples, 16000, origin + end, compact=blocks.compact)
                blocks.measured(time.monotonic() - started)
                activity = spec.get("activity") is True and follower.quiet_samples == 0 and follower.windows
                emit(match, follower.peaks, round((origin + end)*1000) if activity else None)


if __name__ == "__main__":
    die_with(os.getppid())
    try:
        request = sys.stdin.buffer.readline(384 * 1024 + 1)
        if request.endswith(b"\n") and len(request) <= 384 * 1024:
            follow(json.loads(request))
    except (ValueError, TypeError, KeyError, OSError, RuntimeError, ImportError, subprocess.SubprocessError):
        # Never echo lyric lines, device names or playback metadata.
        sys.exit(1)
