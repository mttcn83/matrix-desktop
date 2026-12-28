"""Make sure the launcher can sample both apps without a third-party icon theme."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


DESKTOP = Path(__file__).resolve().parent


class LauncherIcons(unittest.TestCase):
    def test_settings_and_tour_use_installed_artwork(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            data = home/'share'
            icons = data/'icons/hicolor/scalable/apps'
            launchers = data/'applications'
            icons.mkdir(parents=True)
            launchers.mkdir()
            ids = ('io.github.mttcn83.MatrixSettings', 'io.github.mttcn83.MatrixTour')
            for app in ids:
                shutil.copy(DESKTOP/'icons'/f'{app}.svg', icons)
                shutil.copy(DESKTOP.parent/'setup'/f'{app}.desktop', launchers)
            env = dict(os.environ, HOME=tmp, XDG_DATA_HOME=str(data),
                       XDG_DATA_DIRS='/usr/share', XDG_CURRENT_DESKTOP='GNOME',
                       XDG_CONFIG_HOME=str(home/'config'), XDG_CACHE_HOME=str(home/'cache'),
                       GSETTINGS_BACKEND='memory')
            records = json.loads(subprocess.check_output(
                ['/usr/bin/python3', '-IB', DESKTOP/'tubes@local/led.py'], env=env, timeout=20))
            grids = []
            for app in ids:
                record = records[f'{app}.desktop']
                self.assertEqual(Path(record['stamp'][0]), icons/f'{app}.svg')
                self.assertEqual(len(record['dots']), 15 * 15)
                grids.append(record['dots'])
            self.assertNotEqual(*grids)
            # Three distinct horizontal tracks with dark space between them.
            settings = grids[0]
            for y in (3, 7, 11):
                self.assertGreaterEqual(sum(int(v) >= 5 for v in settings[y*15:(y+1)*15]), 9)
            for y in (5, 9):
                self.assertEqual(settings[y*15:(y+1)*15], '0' * 15)
