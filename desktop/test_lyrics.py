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
REFERENCE = dict(RECORD, duration=161.7, plainLyrics='Window\nDesk',
                 syncedLyrics='[offset:+100]\n[02:38][00:10]Window\n[00:12]\n[00:15.9]Desk')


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

    def test_recording_beats_availability_of_timestamps(self):
        exact = dict(RECORD, syncedLyrics=None, plainLyrics='Album words')
        for other in [dict(RECORD, albumName='Early Takes', duration=151.7),
                      dict(RECORD, duration=151)]:
            with self.subTest(other=other):
                self.reply(exact, [other])
                self.assertEqual(lyrics.lookup(TRACK)['lines'], [{'text': 'Album words', 'time': None}])

    def test_player_precision_and_album_decide_between_editions(self):
        # The rounded duration sent to the exact endpoint is not sufficient.
        near = dict(RECORD, duration=151.75, syncedLyrics='[00:03]Near')
        other = dict(RECORD, duration=151.7, albumName='Another edition')
        self.reply(dict(RECORD, duration=151), [other, near])
        self.assertEqual(lyrics.lookup(TRACK)['lines'], [{'time': 3000, 'text': 'Near'}])
        self.assertEqual(self.http.call_count, 2)

    def test_uncertain_recordings_remain_readable(self):
        for record in [dict(RECORD, albumName='Live'), dict(RECORD, albumName=None),
                       dict(RECORD, duration=153), dict(RECORD, syncedLyrics='[03:09]Too late')]:
            with self.subTest(record=record):
                self.reply(record, [record])
                result = lyrics.lookup(TRACK)
                self.assertFalse(result['synced'])
                self.assertIsNone(result['lines'][0]['time'])
                self.assertTrue(result['lines'][0]['text'])
        self.reply([RECORD])
        self.assertFalse(lyrics.lookup(dict(TRACK, duration=0))['synced'])

    def test_end_marker_cannot_invalidate_real_cues(self):
        text = '[00:01]Pebble\n[00:02]\n[00:03]Bridge\n[99:59]\n[99:59.99]'
        row = dict(RECORD, syncedLyrics=text)
        self.reply(row)
        result = lyrics.lookup(TRACK)
        self.assertEqual(result['lines'], [{'time': 1000, 'text': 'Pebble'},
                                           {'time': 2000, 'text': ''},
                                           {'time': 3000, 'text': 'Bridge'}])
        invalid = dict(RECORD, syncedLyrics=text + 'Another verse')
        self.reply(invalid, [invalid])
        self.assertFalse(lyrics.lookup(TRACK)['synced'])

    def test_conflicting_timelines_and_duplicates(self):
        shifted = dict(RECORD, albumName='Another edition', syncedLyrics='[00:07]Steam on the sill')
        for candidates in ([RECORD, shifted], [shifted, RECORD]):
            self.reply(candidates)
            result = lyrics.lookup(dict(TRACK, album=''))
            self.assertEqual(result['lines'], [{'text': 'Steam on the sill', 'time': None}])
        self.reply([RECORD, RECORD])
        self.assertTrue(lyrics.lookup(dict(TRACK, album=''))['synced'])

    def test_bad_album_cue_requires_full_same_album_corroboration(self):
        def sheet(early=False):
            rows = [f'[00:{i * 4 + 2:02d}]Window {i}' for i in range(12)]
            if early:
                rows[7] = '[00:27]Window 7'
            else:
                rows.insert(7, '[00:27]')
            return '\n'.join(rows)

        best = dict(RECORD, syncedLyrics=sheet(True))
        other = dict(RECORD, syncedLyrics=sheet(), duration=154)
        a = dict(RECORD, albumName='North', syncedLyrics=sheet())
        b = dict(a, albumName='South', syncedLyrics='[offset:+60]\n' + sheet())
        request = dict(TRACK, relative=True)
        for records in ([best, a, b], [a, b, best]):
            self.reply(other, records)
            result = lyrics.lookup(request)
            self.assertEqual(result['lines'], lyrics.parse(sheet(), 'test')['lines'])
            self.assertEqual(result['lines'][7], {'time': 27000, 'text': ''})
        for records in ([best, a, a, other], [best, a, b], [best, a, b, dict(other, duration=159)],
                        [best, a, b, dict(other, albumName='Another release')],
                        [best, a, b, dict(other, syncedLyrics=sheet().replace('Window 2', 'Lamp'))],
                        [best, a, dict(b, artistName='Another band'), other]):
            self.reply(404, records)
            self.assertEqual(lyrics.lookup(request)['lines'], lyrics.parse(sheet(True), 'test')['lines'])
        self.reply(other, [a, b, best])
        self.assertEqual(lyrics.lookup(TRACK)['lines'], lyrics.parse(sheet(True), 'test')['lines'])
        # A consistent shift across the entire timeline could be an intro edit.
        consistent = dict(best, syncedLyrics='[offset:+500]\n' + sheet())
        self.reply(other, [a, b, consistent])
        self.assertEqual(lyrics.lookup(request)['lines'][0]['time'], 1500)

    def test_browser_without_album_can_keep_consistent_rapid_cues(self):
        # Compilations often differ in punctuation, silence markers and
        # hundredths of a second. Preserve one real, ordered set of cues.
        a = dict(RECORD, syncedLyrics='[00:01]Lamp\n[00:01.33]Shade\n[00:01.72]Bulb\n[00:02.04]Table')
        b = dict(a, albumName='Other release',
                 syncedLyrics='[00:00.5]\n[00:01.05]Lamp!\n[00:01.35]Shade\n[00:01.85]Bulb\n[00:02.12]Table')
        for album in ['', 'Radio playlist']:
            request = dict(TRACK, album=album, relative=True)
            self.reply(*([404] if album else []), [a, b])
            result = lyrics.lookup(request)
            self.assertTrue(result['synced'])
            self.assertEqual(result['lines'], lyrics.parse(a['syncedLyrics'], 'test')['lines'])
            self.reply(*([404] if album else []), [b, a])
            self.assertEqual(lyrics.lookup(request), result)
        self.reply([a, b])
        self.assertFalse(lyrics.lookup(dict(TRACK, album=''))['synced'])

    def test_cross_release_check_rejects_unrelated_or_outvoted_cues(self):
        a = dict(RECORD, syncedLyrics='[00:01]Lamp\n[00:01.33]Shade\n[00:01.72]Bulb\n[00:02.04]Table')
        b = dict(a, albumName='Other release')
        late = dict(b, albumName='Edited', syncedLyrics='[offset:-800]\n' + b['syncedLyrics'])
        request = dict(TRACK, album='Playlist', relative=True)
        for records in ([a, a], [a, late], [a, dict(b, trackName=TRACK['title']+' (Live)')],
                        [a, dict(b, duration=152.5)], [a, dict(b, artistName='Other band')],
                        [a, dict(b, syncedLyrics=b['syncedLyrics'].replace('Table', 'Shelf'))]):
            self.reply(404, records)
            self.assertFalse(lyrics.lookup(request)['synced'])
        self.reply(404, [late] * 3 + [a, b])
        self.assertEqual(lyrics.lookup(request)['lines'][0]['time'], 1000)
        self.reply(404, [a, b, dict(a, albumName='Playlist', syncedLyrics=None, plainLyrics='Other text')])
        self.assertFalse(lyrics.lookup(request)['synced'])

    def test_cross_release_preserves_missing_rapid_cue_but_rejects_retiming(self):
        lines = [f'[00:0{i // 4}.{i % 4 * 25:02d}]Sample {i}' for i in range(12)]
        full = dict(RECORD, albumName='Zebra', syncedLyrics='\n'.join(lines))
        shorter = dict(RECORD, albumName='Apple', syncedLyrics='\n'.join(lines[:4] + lines[5:]))
        late = dict(shorter, syncedLyrics=full['syncedLyrics'].replace('01.00', '09.00'))
        request = dict(TRACK, album='', relative=True)
        for records in ([full, shorter], [shorter, full]):
            self.reply(records)
            result = lyrics.lookup(request)
            self.assertTrue(result['synced'])
            self.assertEqual(result['lines'][4], {'time': 1000, 'text': 'Sample 4'})
            self.assertEqual(len(result['lines']), len(lines))
        for records in ([full, late], [late, full]):
            self.reply(records)
            result = lyrics.lookup(request)
            self.assertFalse(result['synced'])
            self.assertNotIn('relative', result)

    def test_shared_spacing_needs_audio_when_intros_disagree(self):
        a = dict(RECORD, syncedLyrics='[00:06]Marbled glass\n[00:07.30]Moss covered\n'
                                      '[00:07.58]Blue table\n[00:09.45]Paper clip')
        b = dict(a, albumName='Compilation', syncedLyrics='[offset:-3600]\n' +
                 a['syncedLyrics'].replace('07.58', '07.61'))
        for album in ('', 'Playlist'):
            for records in ([a, b], [b, a]):
                self.reply(*([404] if album else []), records)
                result = lyrics.lookup(dict(TRACK, album=album, relative=True))
                self.assertEqual(result['relative'], [6000, 7300, 7580, 9450])
                self.assertFalse(result['synced'])
                self.assertTrue(all(line['time'] is None for line in result['lines']))
        self.reply([a, dict(b, syncedLyrics=b['syncedLyrics'].replace('3600', '24500'))])
        result = lyrics.lookup(dict(TRACK, album='', relative=True))
        self.assertEqual(result['extraMs'], 24500)
        self.assertEqual(result['relative'][0], 6000)
        self.reply([a, b])
        self.assertNotIn('relative', lyrics.lookup(dict(TRACK, album='')))
        for conflict in (dict(b, albumName=a['albumName']),
                         dict(b, duration=152.1),
                         dict(b, syncedLyrics=b['syncedLyrics'].replace('07.61', '07.89')),
                         dict(b, syncedLyrics=b['syncedLyrics'].replace('table', 'sky')),
                         dict(b, syncedLyrics=b['syncedLyrics'].replace('3600', '31000')),
                         dict(b, syncedLyrics=b['syncedLyrics'].split('[00:09')[0])):
            self.reply(404, [a, conflict])
            result = lyrics.lookup(dict(TRACK, album='Playlist', relative=True))
            self.assertNotIn('relative', result)
            self.assertFalse(result['synced'])

    def test_relative_cues_are_ordered_separate_and_opt_in(self):
        self.reply(404, [REFERENCE])
        result = lyrics.lookup(dict(TRACK, relative=True))
        self.assertEqual(result, dict(
            source='LRCLIB', status='ok', synced=False, extraMs=0, relative=[9900, 15800, 157900],
            lines=[{'text': s, 'time': None} for s in ('Window', 'Desk', 'Window')]))
        for call in self.http.call_args_list:
            self.assertNotIn('relative', parse_qs(urlsplit(call.args[0].full_url).query))
        for flag in (None, False, 1, 'yes'):
            self.reply(404, [REFERENCE], {'lyrics': 'Readable'})
            result = lyrics.lookup(dict(TRACK, relative=flag))
            self.assertEqual(result['source'], 'lyrics.ovh')
            self.assertNotIn('relative', result)

    def test_relative_outro_clears_without_inventing_an_end(self):
        for tail, expected in [('', []), ('[01:08]\n[01:09]', [68000]), ('[10:00]', [])]:
            with self.subTest(tail=tail):
                record = dict(REFERENCE, syncedLyrics='[00:03]Window\n[01:06.2]Desk\n' + tail)
                self.reply(404, [record])
                result = lyrics.lookup(dict(TRACK, relative=True))
                self.assertEqual(result['relative'], [3000, 66200] + expected)
                self.assertEqual([row['text'] for row in result['lines']],
                                 ['Window', 'Desk'] + [''] * len(expected))
                self.assertFalse(result['synced'])

    def test_relative_cue_bounds(self):
        for duration, gap, allowed in [(151.7, 1.3, True), (151.7, 30, True),
                                      (151.7, 30.001, False), (40, -8, True),
                                      (40, -8.001, False), (0, 12, False)]:
            with self.subTest(duration=duration, gap=gap):
                row = dict(RECORD, duration=duration + gap, syncedLyrics='[00:01]Window\n[00:04]Desk')
                if duration:
                    self.reply(404, [row], {'lyrics': 'Readable'})
                else:
                    self.reply([row])
                result = lyrics.lookup(dict(TRACK, relative=True, duration=duration))
                self.assertFalse(result['synced'])
                self.assertEqual('relative' in result, allowed)
                if allowed:
                    self.assertEqual(result['extraMs'], max(0, round(-gap * 1000)))

    def test_relative_cues_never_displace_a_closer_record(self):
        for closer in (RECORD, dict(RECORD, syncedLyrics=None, plainLyrics='This recording'),
                       dict(RECORD, duration=155, syncedLyrics=None, plainLyrics='This recording')):
            for rows in ([closer, REFERENCE], [REFERENCE, closer]):
                self.reply(404, rows)
                result = lyrics.lookup(dict(TRACK, relative=True))
                self.assertNotIn('relative', result)
                self.assertEqual(result['synced'], closer is RECORD)
                if closer is not RECORD:
                    self.assertEqual(result['lines'], [{'time': None, 'text': 'This recording'}])

    def test_relative_rejects_other_editions_and_invalid_cues(self):
        for changed in (dict(trackName='Rain / Glass (Live)'), dict(artistName='Other'),
                        dict(albumName='Remixes'), dict(albumName=''), dict(duration=None),
                        dict(syncedLyrics='[00:03]Desk\n[03:40]Late'),
                        dict(syncedLyrics='[00:01]Only one')):
            with self.subTest(changed=changed):
                self.reply(404, [REFERENCE | changed], {'lyrics': 'Readable'})
                result = lyrics.lookup(dict(TRACK, relative=True))
                self.assertFalse(result['synced'])
                self.assertNotIn('relative', result)

    def test_relative_ambiguity_and_identical_duplicates(self):
        conflict = dict(REFERENCE, syncedLyrics='[00:09]Window\n[00:11]Desk')
        for rows in ([REFERENCE, conflict], [conflict, REFERENCE]):
            self.reply(404, rows)
            result = lyrics.lookup(dict(TRACK, relative=True))
            self.assertFalse(result['synced'])
            self.assertNotIn('relative', result)
            self.assertTrue(all(line['time'] is None for line in result['lines']))
        self.reply(REFERENCE, [REFERENCE])
        self.assertEqual(lyrics.lookup(dict(TRACK, relative=True))['relative'], [9900, 15800, 157900])

    def test_unverified_fallback_cannot_supply_timing(self):
        self.reply(404, [], {'lyrics': '[00:07]Fallback'})
        self.assertEqual(lyrics.lookup(TRACK)['lines'], [{'text': 'Fallback', 'time': None}])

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
