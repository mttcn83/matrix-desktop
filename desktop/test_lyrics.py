"""Offline regression tests for the one-shot Matrix lyrics worker."""

import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent / 'tubes@local'))
import lyrics


TRACK = dict(title='Rain / Glass', artist='Moss & Chalk', album='Dry Season',
             duration=151.7, online=True, localName='Moss & Chalk - Rain Glass')
RECORD = dict(trackName=TRACK['title'], artistName=TRACK['artist'], duration=152,
              albumName=TRACK['album'], syncedLyrics='[00:01.000]Steam on the sill')


class LyricsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.enterContext(patch.dict(os.environ, XDG_DATA_HOME=directory.name))
        self.folder = Path(directory.name) / 'tubes-matrix' / 'lyrics'
        self.folder.mkdir(parents=True)
        self.file = self.folder / (TRACK['localName'] + '.lrc')
        # No test may send real requests, even if the fallback order changes.
        self.http = self.enterContext(patch.object(lyrics, 'build_opener')).return_value.open
        self.http.side_effect = AssertionError('unexpected lookup')

    def reply(self, *records):
        self.http.side_effect = [
            HTTPError('', data, 'error', {}, None) if isinstance(data, int)
            else data if isinstance(data, Exception)
            else io.BytesIO(data if isinstance(data, bytes) else json.dumps(data).encode())
            for data in records
        ]

    def worker(self, request):
        run = subprocess.run([sys.executable, lyrics.__file__], input=json.dumps(request),
                             text=True, capture_output=True, timeout=3, check=True)
        self.assertEqual(run.stderr, '')
        return json.loads(run.stdout)

    def test_worker_and_model_format(self):
        self.file.write_text('\ufeff[ar:Field]\r\n[01:11.001][00:01.4]Мой <00:01.7>окно\n'
                             '[00:00.10]Fog\n[00:10]\n[00:11.99]Glow\n[offset:+250]')
        result = self.worker(dict(TRACK, online=False))
        self.assertEqual(result['source'], 'Local')
        self.assertTrue(result['synced'])
        self.assertEqual(result['lines'], [
            {'time': 0, 'text': 'Fog'}, {'time': 1150, 'text': 'Мой окно'},
            {'time': 9750, 'text': ''}, {'time': 11740, 'text': 'Glow'},
            {'time': 70751, 'text': 'Мой окно'}])

    def test_repeated_cue_is_one_seek_target(self):
        got = lyrics.parse('[offset:-100]\n[00:03]Blue\n[00:03]Gold\n[00:04][00:04]Mist', 'Local')
        self.assertEqual(got['lines'], [{'time': 3100, 'text': 'Blue / Gold'},
                                        {'time': 4100, 'text': 'Mist'}])

    def test_alignment_uses_written_order_without_any_times(self):
        result = lyrics.parse('[offset:-150]\n[00:46.4]<00:46.6>One\n[00:14]\n'
                              '[00:03]Two\n[00:03]Three\n[00:12][00:15]Four', 'Local')
        self.assertEqual(result['words'], ['One', 'Two', 'Three', 'Four'])
        self.assertEqual(result['lines'][0], {'time': 3150, 'text': 'Two / Three'})

    def test_plain_source_expands_repeats_for_model_only(self):
        self.reply(dict(RECORD, plainLyrics='A\nB\nA'))
        result = lyrics.lookup(TRACK)
        self.assertEqual(result['words'], ['A', 'B', 'A'])
        self.assertEqual(result['lines'], [{'time': 1000, 'text': 'Steam on the sill'}])

    def test_local_priority_and_text_fallback(self):
        self.file.with_suffix('.txt').write_text('Rain\n\n on  glass\x00\u202e')
        result = lyrics.lookup(TRACK)
        self.assertFalse(result['synced'])
        self.assertEqual(result['lines'][1], {'time': None, 'text': 'on glass'})
        self.file.write_text('[00:00.0]Wind')
        self.assertTrue(lyrics.lookup(TRACK)['synced'])

    def test_local_bounds_and_paths(self):
        other = self.folder.parent / 'outside.lrc'
        other.write_text('Outside')
        for name in ['../outside', str(other)[:-4], 'hello\x00', 'a' * 252]:
            self.assertIsNone(lyrics.local(name))
        self.file.symlink_to(other)
        self.assertEqual(lyrics.lookup(TRACK)['status'], 'invalid')
        self.file.unlink()
        os.mkfifo(self.file)
        self.assertEqual(self.worker(dict(TRACK, online=False))['status'], 'invalid')
        self.file.unlink()
        self.file.write_text('a' * (lyrics.MAX_TEXT + 1))
        self.assertEqual(lyrics.lookup(TRACK)['status'], 'invalid')
        self.assertIsNone(lyrics.parse('a\n' * 1201, 'Local'))

    def test_no_metadata_or_network_permission(self):
        self.assertEqual(lyrics.lookup(dict(TRACK, artist=''))['status'], 'metadata')
        for bad in (dict(title='file:///private/song'), dict(title='/private/song'),
                    dict(artist='https://example.com'), dict(album='~/private')):
            self.assertEqual(lyrics.lookup(TRACK | bad)['status'], 'metadata')
        self.assertEqual(lyrics.lookup(dict(TRACK, online=False))['status'], 'local-only')
        self.assertEqual(self.worker([])['status'], 'invalid')
        self.assertEqual(self.worker({})['status'], 'local-only')

    def test_exact_match_and_header(self):
        self.reply(RECORD)
        self.assertTrue(lyrics.lookup(TRACK)['synced'])
        req = self.http.call_args.args[0]
        self.assertTrue(req.full_url.startswith('https://lrclib.net/api/get?'))
        self.assertIn('Matrix-Tubes', req.get_header('User-agent'))
        self.assertEqual(parse_qs(urlsplit(req.full_url).query),
                         dict(track_name=[TRACK['title']], artist_name=[TRACK['artist']],
                              album_name=[TRACK['album']], duration=['152']))

    def test_no_album_search_and_video_cleanup(self):
        self.reply([RECORD])
        title = 'Moss & Chalk – Rain / Glass (Official Music Video) [HD] - YouTube'
        result = lyrics.lookup(dict(TRACK, title=title, artist='Moss & Chalk - Topic', album=''))
        self.assertTrue(result['synced'])
        self.assertTrue(self.http.call_args.args[0].full_url.startswith('https://lrclib.net/api/search?'))

    def test_avoid_wrong_recording(self):
        wrong = [dict(RECORD, duration=154), dict(RECORD, trackName='Rain / Glass (Live)'),
                 dict(RECORD, artistName='Cover Orchestra'), dict(RECORD, duration=None)]
        self.reply(404, wrong, {'lyrics': 'Manual lines'})
        result = lyrics.lookup(TRACK)
        self.assertEqual(result['source'], 'lyrics.ovh')
        self.assertFalse(result['synced'])
        self.assertEqual(self.http.call_args.args[0].full_url,
                         'https://api.lyrics.ovh/v1/Moss%20%26%20Chalk/Rain%20%2F%20Glass')

    def test_search_upgrades_plain_match(self):
        self.reply(dict(RECORD, syncedLyrics=None, plainLyrics='Manual'), [RECORD])
        result = lyrics.lookup(TRACK)
        self.assertEqual(result['source'], 'LRCLIB')
        self.assertTrue(result['synced'])

    def test_instrumental(self):
        self.reply(dict(RECORD, instrumental=True, syncedLyrics=None))
        self.assertEqual(lyrics.lookup(TRACK)['status'], 'instrumental')

    def test_provider_failures(self):
        for first, second, status in [
                (429, 404, 'limited'), (TimeoutError(), 503, 'offline'),
                (b'broken JSON', 404, 'invalid'), (b' ' * (lyrics.MAX_RESPONSE + 1), 404, 'invalid'),
                ([], 404, 'missing')]:
            self.reply(first, second)
            self.assertEqual(lyrics.lookup(dict(TRACK, album=''))['status'], status)

    def test_limit_with_working_fallback(self):
        self.reply(HTTPError('', 429, 'limited', {'Retry-After': '125'}, None), {'lyrics': 'Rocks'})
        result = lyrics.lookup(TRACK)
        self.assertEqual(result['source'], 'lyrics.ovh')
        self.assertEqual(result['retryAfter'], 125)
        self.assertEqual(self.http.call_count, 2)


if __name__ == '__main__':
    unittest.main()
