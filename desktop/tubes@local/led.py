#!/usr/bin/python3
"""Sample installed desktop icons outside the compositor. No network or app launches."""
import json
import os
from pathlib import Path
import statistics
import sys
import tempfile

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk, GdkPixbuf

# Use only the local desktop entry and its installed icon themes.
THEME = Gtk.IconTheme.new()
THEME.set_theme_name('hicolor')
ACTIVE = Gtk.IconTheme.new()
ACTIVE.set_theme_name(Gio.Settings.new('org.gnome.desktop.interface').get_string('icon-theme'))

def candidates(app):
    name = app.get_string('Icon')
    if not name or name == 'application-x-executable':
        return
    if os.path.isabs(name):
        yield Path(name), 'auto'
        return
    for theme, symbolic in [(THEME,True), (THEME,False), (ACTIVE,False)]:
        lookup = name + '-symbolic' if symbolic else name
        if not theme.has_icon(lookup):
            continue
        result = theme.lookup_icon(lookup, None, 128, 1, Gtk.TextDirection.NONE,
                                   Gtk.IconLookupFlags.FORCE_SYMBOLIC if symbolic
                                   else Gtk.IconLookupFlags.FORCE_REGULAR)
        file = result.get_file()
        if file and file.get_path():
            yield Path(file.get_path()), 'symbol' if symbolic or '-symbolic.' in file.get_basename() else 'auto'

def sample(path, mode):
    # Fifteen columns give a center LED and a 3px pitch on a 56px disc.
    # Preserve paired strokes on these even-grid stencils. Corner-heavy
    # symbols use fewer LEDs to leave room against the circular edge.
    aligned = {'org.gnome.Calendar-symbolic', 'org.gnome.Calculator-symbolic',
               'org.gnome.Nautilus-symbolic', 'org.gnome.Software-symbolic',
               'org.gnome.SimpleScan-symbolic', 'org.gnome.clocks-symbolic',
               'org.gnome.baobab-symbolic', 'org.gnome.font-viewer-symbolic',
               'org.gnome.Yelp-symbolic', 'steam'}
    square = {'org.gnome.Boxes-symbolic', 'org.gnome.DiskUtility-symbolic',
              'org.gnome.Logs-symbolic', 'org.gnome.Loupe-symbolic',
              'org.gnome.Maps-symbolic', 'org.gnome.Papers-symbolic',
              'libreoffice-calc-symbolic', 'libreoffice-impress-symbolic',
              'libreoffice-writer-symbolic'}
    n = 16 if path.stem in aligned else 14 if path.stem in square else 15
    side = n*4
    buf = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), side, side, True)
    w,h = buf.get_width(),buf.get_height()
    if not buf.get_has_alpha():
        buf = buf.add_alpha(False,0,0,0)
    data, stride = buf.get_pixels(),buf.get_rowstride()
    pixels = [(0,0,0,0)] * (side*side)
    for y in range(h):
        row = (y+(side-h)//2)*side + (side-w)//2
        for x in range(w):
            i = y*stride + 4*x
            pixels[row+x] = tuple(data[i:i+4])
    # For a detailed logo on a full tile, isolate the foreground by contrast
    # with the most common perimeter colour. Use RGB distance, even for
    # equal-luminance colours. Sparse or single-ink art uses its alpha mask.
    level = [p[3]/255 for p in pixels]
    if mode == 'auto' and sum(level) > len(level)*.48:
        rim = []
        for i,p in enumerate(pixels):
            x,y = i%side,i//side
            if p[3] > 160 and min(x,y,side-x-1,side-y-1) < side*.19:
                rim.append(p)
        if rim:
            bg = [statistics.median(channel) for channel in zip(*rim)]
            delta = [max(abs(p[i]-bg[i]) for i in range(3))*a for p,a in zip(pixels,level)]
            peak = sorted(delta)[int(.98*len(delta))]
            ink = [min(1,max(0,(d/peak-.24)*1.65)) for d in delta] if peak >= 12 else []
            if ink and .055 < sum(ink)/len(ink) < .58:
                if sum(level)/len(level) < .70:
                    # Preserve irregular silhouettes with their negative space.
                    level = [a*(1-v) for a,v in zip(level,ink)]
                else:
                    level = ink
    dots = []
    for y in range(0,side,4):
        for x in range(0,side,4):
            mean = sum(level[(y+j)*side+x+i] for j in range(4) for i in range(4))/16
            # Coverage controls brightness, not radius. A short ramp preserves
            # negative space while retaining antialiasing on curved strokes.
            dots.append(max(0, min(9, round((mean - .205) * 22))))
    if not 9*n*.8 < sum(dots) < 9*n*n*.88:
        return None
    return ''.join(map(str, dots))

def convert(app, previous):
    missing = None
    for path,mode in candidates(app):
        if missing is None:
            missing = {'stamp':[str(path)],'dots':''}
        try:
            st = path.stat()
            if not path.is_file() or st.st_size > 12*1024*1024:
                continue
            stamp = [str(path),str(st.st_mtime_ns),st.st_size,mode]
            if (isinstance(previous,dict) and previous.get('stamp')==stamp
                    and isinstance(previous.get('dots'),str)
                    and len(previous['dots']) in (196,225,256)
                    and previous['dots'].isascii() and previous['dots'].isdigit()):
                return previous
            grid = sample(path,mode)
            if grid:
                return {'stamp':stamp, 'dots':grid}
        except (OSError, GLib.Error, ValueError):
            continue
    return missing

def main():
    cache = Path(GLib.get_user_cache_dir())/'tubes-matrix'
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = cache/'matrix-v2.json'
    try:
        old = json.loads(path.read_text())
        if not isinstance(old,dict): old = {}
    except (OSError, ValueError):
        old = {}
    entries = {}
    for app in Gio.AppInfo.get_all():
        if not app.should_show() or not app.get_id():
            continue
        try:
            record = convert(app,old.get(app.get_id()))
            if record: entries[app.get_id()] = record
        except Exception as error:
            print(app.get_id(), error, file=sys.stderr)
    if entries != old:
        with tempfile.NamedTemporaryFile(mode='w',dir=cache,delete=False) as f:
            json.dump(entries,f)
        os.replace(f.name,path)
    print(json.dumps(entries))

if __name__ == '__main__':
    main()
