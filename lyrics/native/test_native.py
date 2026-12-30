"""Exercise the stream guard with synthetic messages, without opening PipeWire."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from playback import AudioBlocks, VocalBreaks, BLOCK, STEADY, QUICK, RAPID, BYTES_PER_SECOND, Graph, LINK, NODE, PLAYERS, emit


def packet(*objects):
    return json.dumps(objects, indent=2).encode() + b"\n"


def playback(ident=2, serial=123, name="Spotify", state="running", binary=None, **extra):
    props = {"media.class": "Stream/Output/Audio", "object.serial": serial,
             "application.process.binary": binary or name.lower(), "application.name": name, **extra}
    return {"id": ident, "type": NODE, "info": {"props": props, "state": state}}


def link(source=2):
    return {"id": 4, "type": LINK, "info": {
        "input-node-id": 3, "output-node-id": source, "state": "active"}}


def route():
    return {"id": 9, "type": LINK, "info": {
        "input-node-id": 8, "output-node-id": 2, "state": "active"}}


def recorder(graph, target=123):
    return {"id": 3, "type": NODE, "info": {"props": {
        "media.class": "Stream/Input/Audio", "node.name": graph.label, "target.object": target}}}


class TestVocalBreaks(unittest.TestCase):
    def test_short_attack_across_reads(self):
        probe = VocalBreaks()
        sound = (4000).to_bytes(2, 'little') * 80
        # A quiet intro and the first sound have no preceding context.
        self.assertIsNone(probe.push(bytes(160*12) + sound*4, 1.0))
        self.assertIsNone(probe.push(bytes(160*12)+sound, 1.065))
        self.assertEqual(probe.push(sound*4, 1.085), 1060)
        self.assertIsNone(probe.push(bytes(160*12)+sound*4, 1.165))

    def test_long_quiet_and_discontinuities(self):
        probe = VocalBreaks()
        loud = (5000).to_bytes(2, 'little') * 640
        self.assertIsNone(probe.push(loud, 1.0))
        for i in range(1, 10):
            self.assertIsNone(probe.push(bytes(1280), 1+i*.04))
        self.assertIsNone(probe.push(loud, 1.40))
        self.assertIsNone(probe.push(bytes(1280), 1.44))
        self.assertIsNone(probe.push(loud, 2.0))
        self.assertIsNone(probe.push(loud*8, 2.32))


class TestAudioBlocks(unittest.TestCase):
    def test_adaptive_backoff_preserves_order_and_requires_sustained_headroom(self):
        blocks = AudioBlocks(adaptive=True)
        a, b, c, d = (bytes([n]) * (BLOCK // 2) for n in range(4))
        self.assertEqual(blocks.push(a, .24), (a, .24))
        blocks.measured(.20)
        self.assertIsNone(blocks.push(b, .48))
        data, end = blocks.push(c, .72)
        self.assertEqual(data, b + c)
        self.assertAlmostEqual(end, .72)
        for n in range(2):
            blocks.measured(.10)
            self.assertIsNone(blocks.push(d, .96 + n * .48))
            data, end = blocks.push(a, 1.20 + n * .48)
            self.assertEqual(data, d + a)
            self.assertAlmostEqual(end, 1.20 + n * .48)
        blocks.measured(.10)
        data, end = blocks.push(b, 1.92)
        self.assertEqual(data, b)
        self.assertAlmostEqual(end, 1.92)

    def test_rapid_tracking_keeps_sample_order_and_backs_off(self):
        blocks = AudioBlocks(adaptive=True)
        for _ in range(5):
            blocks.measured(.0001)
        self.assertEqual(blocks.size, QUICK)  # quiet packets are not inference
        for _ in range(3):
            blocks.measured(.065)
        self.assertEqual(blocks.size, RAPID)
        stream = bytes(range(256)) * (BLOCK // 256)
        self.assertEqual(blocks.push(stream[:RAPID+320], .17), (stream[:RAPID], .16))
        blocks.measured(.145)
        self.assertEqual(blocks.size, QUICK)
        self.assertTrue(blocks.compact)
        stop = RAPID + QUICK
        rest, end = blocks.push(stream[RAPID+320:stop], .40)
        self.assertEqual(rest, stream[RAPID:stop])
        self.assertAlmostEqual(end, .40)
        blocks.measured(.195)
        self.assertEqual(blocks.size, BLOCK)
        for _ in range(3):
            blocks.measured(.065)
        self.assertFalse(blocks.compact)
        self.assertEqual(blocks.size, QUICK)
        blocks.measured(.065)
        self.assertEqual(blocks.size, RAPID)

    def test_sustained_load_uses_middle_cadence(self):
        blocks = AudioBlocks(adaptive=True)
        blocks.measured(.19)
        self.assertEqual(blocks.size, BLOCK)
        for cost in (.22, .20, .18):
            blocks.measured(cost)
            self.assertEqual(blocks.size, STEADY)
            self.assertTrue(blocks.compact)
        blocks.measured(.27)
        self.assertEqual(blocks.size, BLOCK)
        for _ in range(3):
            blocks.measured(.0)
        self.assertEqual(blocks.size, BLOCK)  # no inference during silence
        blocks.measured(.20)
        for _ in range(3):
            blocks.measured(.12)
        self.assertEqual(blocks.size, QUICK)

    def test_adaptive_late_reads_merge_contiguous_audio_with_a_limit(self):
        blocks = AudioBlocks(adaptive=True)
        a, b, c, d, e = (bytes([n]) * (BLOCK // 2) for n in range(5))
        blocks.push(a, .24)
        data, end = blocks.push(b + c + d[:320], .91)
        self.assertEqual(data, b + c)
        self.assertAlmostEqual(end, .72)
        data, end = blocks.push(d[320:], .96)
        self.assertEqual(data, d)
        self.assertAlmostEqual(end, .96)
        data, end = blocks.push(a + b + c + d + e, 2.16)
        self.assertEqual(data, b + c + d + e)
        self.assertAlmostEqual(end, 2.16)

    def test_delayed_reads_do_not_change_the_playback_clock(self):
        blocks = AudioBlocks()
        raw = bytes(range(256)) * (BLOCK // 256)
        # 40 ms quanta. The last quantum of alternating blocks arrives
        # 240 ms late under load. The queued samples follow immediately.
        origin = 12.5
        received = origin
        ends = []
        for i in range(1, 73):
            delay = .24 if i % 24 == 12 else 0
            received = max(received, origin + i * .04 + delay)
            packet = blocks.push(raw[:1280], received)
            if packet:
                samples, end = packet
                self.assertEqual(samples, raw)
                self.assertLessEqual(end, received + 1e-9)
                ends.append(round((end - origin) * 1000))
        self.assertEqual(ends, [480, 960, 1440, 1920, 2400, 2880])

    def test_backlog_preserves_newest_block_and_unconsumed_tail(self):
        blocks = AudioBlocks()
        first, second, third = (bytes([i]) * BLOCK for i in range(3))
        size = 1234
        data, end = blocks.push(first + second + third[:size], .96 + size / BYTES_PER_SECOND)
        self.assertEqual(data, second)
        self.assertAlmostEqual(end, .96)
        data, end = blocks.push(third[size:], 1.44)
        self.assertEqual(data, third)
        self.assertAlmostEqual(end, 1.44)
        self.assertFalse(blocks.pending)

    def test_long_playback_does_not_accumulate_device_clock_skew(self):
        blocks = AudioBlocks()
        for i in range(1, 1001):
            _, end = blocks.push(bytes(BLOCK), i * .4801)
        self.assertAlmostEqual(end, 480.1, delta=.001)


class TestNative(unittest.TestCase):
    def test_activity_is_separate_from_line_matches(self):
        out = StringIO()
        with redirect_stdout(out):
            emit(None, [], 940)
        self.assertEqual(json.loads(out.getvalue()), {"voice": 940})

    def test_peaks_are_separate_and_optional(self):
        match = {"line": 7, "start": 2100}
        peaks = [(9, 2220, 8), (8, 2220, 8)]
        out = StringIO()
        with redirect_stdout(out):
            emit(None, [])
            emit(match, [])
            emit(match, peaks)
            emit(None, peaks)
        evidence = {"peaks": [[9, 2220, 8], [8, 2220, 8]]}
        self.assertEqual([json.loads(line) for line in out.getvalue().splitlines()],
                         [match, match, evidence, evidence])

    def test_supported_players(self):
        examples = {
            "spotify": ("Spotify", "spotify"), "brave": ("Brave Browser", "chrome"),
            "firefox": ("Firefox", "firefox-bin"), "chromium": ("Chromium", "chrome"),
            "chrome": ("Google Chrome", "chrome"), "edge": ("Microsoft Edge", "msedge"),
            "vivaldi": ("Vivaldi", "chrome"), "vlc": ("VLC media player", "vlc"),
            "rhythmbox": ("Rhythmbox", "rhythmbox"), "elisa": ("Elisa", "elisa"),
            "strawberry": ("Strawberry", "strawberry"), "clementine": ("Clementine", "clementine"),
            "lollypop": ("Lollypop", "lollypop"), "audacious": ("Audacious", "audacious"),
            "mpv": ("mpv", "mpv"),
        }
        self.assertEqual(examples.keys(), PLAYERS.keys())
        for player, (name, binary) in examples.items():
            with self.subTest(player=player):
                graph = Graph(player)
                source = playback(name=name, binary=binary, **{"media.role": "Music"})
                graph.update(packet(source, route(), recorder(graph), link()))
                self.assertTrue(graph.active)

    def test_chromium_ambiguity(self):
        for player in ("brave", "chrome", "chromium", "edge", "vivaldi"):
            with self.subTest(player=player), self.assertRaises(ValueError):
                Graph(player).update(packet(playback(name="Chrome"), route()))
        for extra in ({"application.id": "com.google.Chrome"}, {"media.role": "Phone"},
                      {"media.role": "Notification"}, {"media.role": "Game"}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                Graph("brave").update(packet(playback(name="Brave", binary="chrome", **extra), route()))
        graph = Graph("brave")
        graph.update(packet(playback(name="Brave", binary="chrome"), route(),
                            playback(5, 124, "Google Chrome", binary="chrome"), recorder(graph), link()))
        self.assertTrue(graph.active)
        with self.assertRaises(ValueError):
            graph.update(packet(playback(6, 128, "Brave", binary="brave")))

    def test_single_playback(self):
        graph = Graph("spotify")
        stream = packet(playback(), playback(7, 111, "Other")) + packet(recorder(graph))
        for pos in range(0, len(stream), 7):
            graph.update(stream[pos:pos+7])
        self.assertFalse(graph.active)
        with self.assertRaises(ValueError):
            graph.command()
        graph.update(packet(route()) + packet(link()))
        self.assertTrue(graph.active)
        args = graph.command()
        self.assertEqual(args[args.index("--target")+1], "123")
        props = json.loads(args[args.index("-P")+1])
        for flag in ("node.dont-fallback", "node.dont-reconnect", "node.dont-move"):
            self.assertIs(props[flag], True)

    def test_unsupported_streams(self):
        mic = playback()
        mic["info"]["props"]["media.class"] = "Audio/Source"
        browser = playback()
        browser["info"]["props"]["application.process.binary"] = "brave"
        with self.assertRaises(ValueError):
            Graph("untrusted")
        for stream in (mic, playback(state="idle"), playback(name="Other")):
            graph = Graph("spotify")
            graph.update(packet(stream, route()))
            self.assertIsNone(graph.serial)
        for stream in (browser, playback(serial=-1), playback(serial=0xffffffff),
                       playback(serial="123"), playback(**{"media.role": "Communication"}),
                       playback(**{"media.category": "Capture"}), playback(**{"media.type": "Video"})):
            with self.subTest(stream=stream), self.assertRaises(ValueError):
                Graph("spotify").update(packet(stream))
        with self.assertRaises(ValueError):
            Graph("spotify").update(packet(playback(), playback(5, 124)))

    def test_disconnect_or_retarget(self):
        for change in (playback(5, 124), playback(serial=124), playback(name="Other"),
                       playback(state="suspended"), link(source=7),
                       {"id": 2}, {"id": 3}, {"id": 4}, {"id": 9}):
            graph = Graph("spotify")
            graph.update(packet(playback(), route(), recorder(graph), link()))
            self.assertTrue(graph.active)
            with self.subTest(change=change), self.assertRaises(ValueError):
                graph.update(packet(change))
        graph = Graph("spotify")
        with self.assertRaises(ValueError):
            graph.update(packet(playback(), route(), recorder(graph, 111), link()))


if __name__ == "__main__":
    unittest.main()
