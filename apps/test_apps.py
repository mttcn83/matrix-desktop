"""Run with python3 -IB apps/test_apps.py. No display or session bus needed."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from clock import Stopwatch, duration, get_zones, offset
from notes import Gtk, Notebook, match_position, next_task, note_title, text_matches, unfinished_task


class NotebookTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.store = Notebook(self.directory)
        self.addCleanup(self.store.db.close)

    def test_literal_search_including_unicode_and_body(self):
        self.store.write(None, 'Straße', 'A' * 500 + '100% done')
        self.store.write(None, 'Plan 2', '1000 done')
        self.assertEqual(len(self.store.search(text='STRASSE')), 1)
        self.assertEqual(len(self.store.search(text='100%')), 1)
        self.assertFalse(self.store.search(text='_'))

    def test_task_navigation(self):
        text = "☑ Done\n  [ ] Alpha\n☐ Bravo\n[X] Charlie\n☐ Delta"
        a, b, d = (text.index(name) for name in ('Alpha', 'Bravo', 'Delta'))
        self.assertEqual(unfinished_task(text, 0), a)
        self.assertEqual(unfinished_task(text, a + 2), b)
        self.assertEqual(unfinished_task(text, d), a)
        self.assertEqual(unfinished_task(text, a, True), d)
        self.assertEqual(unfinished_task(text, d, True), b)
        self.assertEqual(unfinished_task(text, b, True), a)
        self.assertEqual(unfinished_task('☐ Only', 3), 2)
        self.assertIsNone(unfinished_task('[X] Done\nText ☐ here', 2))

    def test_archive_pin_and_reopen(self):
        first = self.store.write(None, 'One', 'Title')
        self.store.write(None, 'Two', 'Title')
        self.store.flag(first, 'pinned')
        self.assertEqual(self.store.search()[0]['id'], first)
        self.store.flag(first, 'archived')
        self.assertEqual(len(self.store.search()), 1)
        other = Notebook(self.directory)
        self.addCleanup(other.db.close)
        self.assertEqual(other.search(True)[0]['id'], first)
        other.flag(first, 'archived')
        other.write(first, 'Updated', 'Worked')
        self.assertEqual(self.store.search()[0]['title'], 'Updated')
        self.assertEqual(len(self.store.search()), 2)

    def test_failed_edit_retains_committed_copy(self):
        note = self.store.write(None, 'Original', 'Body')
        self.store.db.execute('PRAGMA query_only = 1')
        with self.assertRaises(sqlite3.OperationalError):
            self.store.write(note, 'Revision', 'Changed')
        self.assertEqual(self.store.get(note)['title'], 'Original')

    def test_checklist_roundtrip(self):
        self.assertEqual(next_task('buy coffee'), '☐ buy coffee')
        self.assertEqual(next_task('☐ buy coffee'), '☑ buy coffee')
        self.assertEqual(next_task('    [X] go'), '    [ ] go')
        self.assertEqual(next_task(next_task('    [ ] go')), '    [ ] go')
        self.assertEqual(note_title('', '\nFirst line\nSecond'), 'First line')

    def test_find_follows_the_live_cursor_and_wraps(self):
        matches = [(0, 4), (7, 11), (13, 17)]
        self.assertEqual(match_position(matches, 7, (7, 11), 0), 1)
        self.assertEqual(match_position(matches, 7, (7, 11), 1), 2)
        self.assertEqual(match_position(matches, 7, (), 1), 1)
        self.assertEqual(match_position(matches, 12, (), -1), 1)
        self.assertEqual(match_position(matches, 0, (), -1), 2)
        self.assertEqual(match_position(matches, 13, (13, 17), 1), 0)

    def test_find_offsets_and_literal_terms(self):
        body = Gtk.TextBuffer()
        body.set_text('Straße + STRASSE\n☐ Straße\n100% [x] .*')
        self.assertEqual(list(text_matches(body, 'strasse')), [(0, 6), (9, 16), (19, 25)])
        self.assertEqual(list(text_matches(body, '.*')), [(35, 37)])
        self.assertFalse(list(text_matches(body, '')))
        self.assertFalse(list(text_matches(body, 'missing')))
        body.set_text('aAaAa')
        self.assertEqual(list(text_matches(body, 'aa')), [(0, 2), (2, 4)])
        body.set_text('sß')
        self.assertEqual(list(text_matches(body, 's')), [(0, 1)])
        self.assertEqual(list(text_matches(body, 'ss')), [(1, 2)])


class ClockTests(unittest.TestCase):
    def test_clock_offsets_and_zone_changes(self):
        self.assertEqual(offset(timedelta(hours=-3, minutes=-30)), '−3:30')
        self.assertEqual(offset(timedelta(minutes=345)), '+5:45')
        zones = get_zones([None, 'Not/AZone', '../UTC', 'Europe/London', 'UTC'])
        self.assertEqual(set(zones), {'Europe/London', 'UTC'})
        before = datetime(2024, 3, 31, 0, 30, tzinfo=timezone.utc)
        after = before + timedelta(hours=1)
        self.assertEqual(after.astimezone(zones['Europe/London']).hour, 2)

    def test_pause_resume_and_laps(self):
        now = 100
        timer = Stopwatch(lambda: now)
        timer.toggle()
        now += 1_500_000_000
        timer.lap()
        timer.toggle()
        now += 2_000_000_000
        self.assertEqual(duration(timer.read()), '00:01.50')
        timer.toggle()
        now += 3_600_000_000_000
        timer.lap()
        self.assertEqual(duration(timer.read()), '01:00:01.50')
        self.assertEqual(len(timer.laps), 2)
        saved = timer.snapshot()
        restored = Stopwatch(lambda: now)
        restored.restore(saved)
        now += 500_000_000
        if saved['boot']:
            self.assertEqual(duration(restored.read()), '01:00:02.00')
        restored.restore(dict(saved, boot='older boot'))
        self.assertEqual(duration(restored.read()), '01:00:01.50')
        self.assertIsNone(restored.started)
        restored.reset()
        self.assertEqual(restored.read(), 0)
        self.assertFalse(restored.laps)

    def test_invalid_laps_ignored(self):
        watch = Stopwatch()
        watch.restore({'elapsed': 1000, 'laps': [100, 50]})
        self.assertFalse(watch.laps)
        watch.restore({'elapsed': 1000, 'laps': [2000]})
        self.assertEqual(watch.read(), 0)


if __name__ == '__main__':
    unittest.main()
