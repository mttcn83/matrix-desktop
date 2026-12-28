"""Validate both theme entry points without a display server."""
import sys, subprocess
from pathlib import Path

if len(sys.argv) == 1:
    for version in ('3.0', '4.0'):
        subprocess.run([sys.executable, __file__, version], check=True)
    sys.exit()

import gi
version = sys.argv[1]
gi.require_version('Gtk', version)
from gi.repository import Gtk

css = Gtk.CssProvider()
errors=[]
css.connect('parsing-error', lambda p, section, error: errors.append(error.message))
css.load_from_path(str(Path(__file__).resolve().parent/f'gtk-{version}'/'gtk.css'))
if errors:
    sys.exit('\n'.join(errors))
print(f'GTK {version} parsed cleanly')
