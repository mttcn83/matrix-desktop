"""Exercise the stream guard with synthetic messages, without opening PipeWire."""
from contextlib import closing, contextmanager, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import selectors
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from playback import AudioBlocks, VocalBreaks, BLOCK, STEADY, QUICK, RAPID, BYTES_PER_SECOND, Graph, LINK, NODE, PLAYERS, capture, emit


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


class TestCapture(unittest.TestCase):
    """Use ordinary local pipes and feed one synthetic event per select."""

    @contextmanager
    def script(self, *events):
        pending = iter(events)
        writers = {}
        self.targets = []
        self.monitors = 0

        @contextmanager
        def spawn(args):
            if args[0] == "/usr/bin/pw-dump":
                self.assertFalse(writers)
                self.monitors += 1
                name = "graph"
            else:
                self.assertEqual(args[0], "/usr/bin/pw-record")
                self.targets.append(args[args.index("--target")+1])
                name = "audio"
            self.assertNotIn(name, writers)
            reader, writers[name] = os.pipe()
            with os.fdopen(reader, "rb") as stream:
                try:
                    yield stream
                finally:
                    if name in writers:
                        os.close(writers.pop(name))

        class ScriptedSelector(selectors.DefaultSelector):
            def select(inner, timeout=None):
                self.assertGreater(timeout, 0)
                self.assertLessEqual(timeout, 6)
                event = next(pending, None)
                if event is None:
                    return []
                for name, data in zip(("graph", "audio"), event):
                    if data is None:
                        continue
                    if data:
                        os.write(writers[name], data)
                    else:
                        os.close(writers.pop(name))
                # Deliberately offer audio first when the graph changes.
                ready = super().select(0)
                self.assertTrue(ready)
                return sorted(ready, key=lambda e: e[0].fd, reverse=True)

        with patch("playback.pipe", spawn), patch("playback.selectors.DefaultSelector", ScriptedSelector):
            try:
                with closing(capture("spotify")) as stream:
                    yield stream
            finally:
                self.assertFalse(writers)

    def test_replacement_waits_for_fresh_route_and_links(self):
        first, second = Graph("spotify"), Graph("spotify", 1)
        with self.script(
            (packet(playback(), route()),),
            (packet(recorder(first), link()), b"before"),
            (packet({"id": 2}), b"stale"),
            (packet(playback(serial=456, state="idle"), route()),),
            (packet(playback(serial=456)),),
            (packet(recorder(second, 456)), b"unlinked"),
            (packet(link()), b"after"),
        ) as stream:
            self.assertEqual([raw for raw, _ in stream], [b"before", None, None, b"after"])
        self.assertEqual(self.targets, ["123", "456"])
        self.assertEqual(self.monitors, 2)

    def test_no_tap_while_ambiguous_then_recover_without_stale_audio(self):
        first, second = Graph("spotify"), Graph("spotify", 1)
        duplicate = playback(5, 124)
        ambiguous = packet(playback(), route(), duplicate)
        with self.script(
            (ambiguous,),
            (packet({"id": 5}),),
            (packet(recorder(first), link()), b"before"),
            (packet(duplicate)[:20], b"fragment"),
            (packet(duplicate)[20:], b"stale"),
            (ambiguous,),
            (packet({"id": 5}),),
            (packet(recorder(second), link()), b"after"),
        ) as stream:
            self.assertEqual([raw for raw, _ in stream], [b"before", None, None, b"after"])
        self.assertEqual(self.targets, ["123", "123"])
        self.assertEqual(self.monitors, 2)

    def test_no_route_from_own_tap_or_previous_tap(self):
        for epoch in (0, 1):
            graph = Graph("spotify", epoch)
            graph.update(packet(playback(), recorder(Graph("spotify")), link()))
            self.assertIsNone(graph.serial)
            self.assertFalse(graph.active)
            if epoch:
                graph.update(packet({"id": 3}))
                self.assertIsNone(graph.serial)

    def test_other_tab_cannot_inherit_capture_after_overlap(self):
        other_route = route()
        other_route["info"]["output-node-id"] = 5
        other = playback(5, 124)
        with self.script(
            (packet(playback(), route()),),
            (packet(recorder(Graph("spotify")), link()), b"before"),
            (packet(other), b"stale"),
            (packet(other, other_route),),
        ) as stream:
            self.assertEqual([raw for raw, _ in stream], [b"before", None])
        self.assertEqual(self.targets, ["123"])

    def test_original_stream_still_checks_serial_after_reattachment(self):
        with self.script(
            (packet(playback(), route()),),
            (packet(recorder(Graph("spotify")), link()), b"before"),
            (packet(playback(5, 124)), b"stale"),
            (packet(playback(), route()),),
            (packet(recorder(Graph("spotify", 1)), link()), b"after"),
            (packet(playback(serial=456)), b"switched"),
        ) as stream:
            self.assertEqual(next(stream)[0], b"before")
            self.assertIsNone(next(stream)[0])
            self.assertEqual(next(stream)[0], b"after")
            with self.assertRaisesRegex(ValueError, "Playback stream changed"):
                next(stream)

    def test_recorder_eof_before_graph_loss_waits_for_actual_removal(self):
        with self.script(
            (packet(playback(), route()),),
            (packet(recorder(Graph("spotify")), link()), b"before"),
            (None, b""),
            (packet({"id": 3}),),
            (packet(playback(), route()),),
            (packet(recorder(Graph("spotify", 1)), link()), b"after"),
        ) as stream:
            self.assertEqual([raw for raw, _ in stream if raw], [b"before", b"after"])
        self.assertEqual(self.targets, ["123", "123"])

    def test_bad_retarget_and_in_place_identity_change_are_terminal(self):
        first = Graph("spotify")
        for change in (link(source=7), playback(serial=456), playback(name="Other"),
                       recorder(first, 456), playback(**{"media.role": "Phone"})):
            with self.subTest(change=change), self.script(
                (packet(playback(), route()),),
                (packet(recorder(first), link()), b"before"),
                (packet(change), b"stale"),
            ) as stream:
                self.assertEqual(next(stream)[0], b"before")
                with self.assertRaises(ValueError):
                    next(stream)
                self.assertEqual(self.monitors, 1)

    def test_stop_and_cancellation_reap_children_without_retry(self):
        events = [(packet(playback(), route()),),
                  (packet(recorder(Graph("spotify")), link()), b"before")]
        with self.script(*events, (None, b"")) as stream:
            self.assertEqual([raw for raw, _ in stream], [b"before", None])
        self.assertEqual(self.monitors, 1)
        with self.script(*events, (packet({"id": 9}), b"stale"),
                         (packet(playback(state="idle")),)) as stream:
            self.assertEqual([raw for raw, _ in stream], [b"before", None])
        self.assertEqual(self.targets, ["123"])
        with self.script(*events) as stream:
            self.assertEqual(next(stream)[0], b"before")

    def test_constant_graph_churn_is_bounded(self):
        events = [(packet(playback(), route()),), (packet({"id": 2}),)]
        with self.script(*(events * 12)) as stream:
            self.assertFalse(any(raw for raw, _ in stream))
        self.assertEqual(self.monitors, 4)
        self.assertEqual(len(self.targets), 4)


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
