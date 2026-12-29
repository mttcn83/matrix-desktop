"""Exercise the stream guard with synthetic messages, without opening PipeWire."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from playback import AudioBlocks, BLOCK, BYTES_PER_SECOND, Graph, LINK, NODE, PLAYERS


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


class TestAudioBlocks(unittest.TestCase):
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
