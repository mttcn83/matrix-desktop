# SPDX-License-Identifier: GPL-2.0-or-later
"""Small dot-matrix artwork cached at 2×, independent of the active desktop."""
from functools import lru_cache
import math
from pathlib import Path
import re

import cairo
import gi
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, Gio, GLib, Gtk


def _load_stencils():
    # These are the same hand-tuned 15x15 masks the extension uses. Read only
    # the literal rows. Never evaluate JavaScript or desktop entry contents.
    src = Path(__file__).resolve().parents[1] / 'tubes@local' / 'appGlyphs.js'
    try:
        data = src.read_text(encoding='utf-8')
    except OSError:
        return {}
    masks = {}
    for name, art in re.findall(r"\['([^']+\.desktop)',\s*\[([^\]]+)\]", data):
        rows = re.findall(r"'([#.r]{15})'", art)
        if len(rows) == 15:
            masks[name] = ''.join(rows)
    return masks


_STENCILS = _load_stencils()


# Common desktop launchers need a crisp silhouette at a 36-pixel size,
# even on minimal themes with little more than a generic placeholder.
_ROLES = {
    'browser': 'firefox firefox-esr org.mozilla.firefox chromium chromium-browser brave-browser google-chrome epiphany',
    'files': 'io.local.matrixfiles thunar nemo caja org.kde.dolphin org.gnome.nautilus pcmanfm pcmanfm-qt',
    'terminal': 'xfce4-terminal org.kde.konsole mate-terminal org.gnome.console org.gnome.terminal org.gnome.ptyxis foot kitty alacritty debian-xterm',
    'editor': 'io.github.mttcn83.matrixnotes mousepad org.xfce.mousepad org.kde.kate org.kde.kwrite org.gnome.texteditor org.gnome.gedit pluma xed leafpad vim',
    'calc': 'galculator org.gnome.calculator org.kde.kcalc mate-calc speedcrunch',
    'player': 'mpv io.mpv.mpv vlc org.videolan.vlc org.kde.haruna org.gnome.showtime org.gnome.totem parole',
    'pictures': 'ristretto org.xfce.ristretto org.kde.gwenview org.gnome.loupe org.gnome.eog eom xviewer',
    'volume': 'pavucontrol org.pulseaudio.pavucontrol mate-volume-control',
    'settings': 'xfce-settings-manager systemsettings org.kde.systemsettings cinnamon-settings matecc mate-control-center org.gnome.settings',
    'archive': 'xarchiver org.kde.ark org.gnome.fileroller engrampa',
    'calendar': 'org.gnome.calendar org.kde.korganizer orage',
    'clock': 'io.github.mttcn83.matrixclock org.gnome.clocks',
    'display': 'xfce-display-settings cinnamon-display-panel mate-display-properties',
    'keyboard': 'xfce-keyboard-settings cinnamon-settings-keyboard mate-keyboard-properties',
}

PREFERRED = {role: keys.split() for role,keys in _ROLES.items()}
ROLES = {key:role for role,keys in PREFERRED.items() for key in keys}

# Each line describes a row of a 15×15 LED matrix. The red centre of a
# player dial or cursor remains discrete when a small disc is antialiased.
_MASKS = {
    'files': """
...............
.#####.........
#######........
##....########.
##.....########
##...........##
###############
###############
##...........##
##...........##
##...........##
##...........##
###############
.#############.
...............
""",
    'terminal': """
...............
.#############.
###############
##...........##
##.#.........##
##.##........##
##..##.......##
##...##......##
##..##.......##
##.##........##
##.#...####..##
##...........##
###############
.#############.
...............
""",
    'browser': """
.....#####.....
...#########...
..##..#.#..##..
.##..##.##..##.
.##..#...#..##.
##..##...##..##
##..#.....#..##
###############
##..#.....#..##
##..##...##..##
.##..#...#..##.
.##..##.##..##.
..##..#.#..##..
...#########...
.....#####.....
""",
    'editor': """
.##########....
##########..##.
##.........####
##.######.#####
##.......#####.
##.####.#####..
##.....#####...
##.##.#####..##
##...#####...##
##..#####....##
##..####.....##
##..##.......##
##...........##
###############
.#############.
""",
    'calc': """
..###########..
.#############.
.##.........##.
.##.........##.
.##.........##.
.#############.
.#############.
.##.........##.
.##.##.#.##.##.
.##.........##.
.##.##.#.##.##.
.##.........##.
.##.##.#.##.##.
.#############.
..###########..
""",
    'player': """
.....#####.....
...###...###...
..##.......##..
.##..#......##.
.#...###.....#.
##...####....##
#....######...#
#....#######..#
#....######...#
##...####....##
.#...###.....#.
.##..#......##.
..##.......##..
...###...###...
.....#####.....
""",
    'pictures': """
...............
.#############.
###############
##...........##
##..##.......##
##..##.......##
##........#..##
##.......###.##
##...#..#######
##..###########
##.############
###############
###############
.#############.
...............
""",
    'volume': """
...............
............#..
......##....##.
.....###..#..#.
....####..##..#
.#######...#..#
########...##.#
########...##.#
########...##.#
.#######...#..#
....####..##..#
.....###..#..#.
......##....##.
............#..
...............
""",
    'settings': """
...............
...###.........
..##.##........
###...#########
..##.##........
...###....###..
.........##.##.
##########...##
.........##.##.
.....###..###..
....##.##......
#####...#######
....##.##......
.....###.......
...............
""",
    'archive': """
.#############.
###############
##...........##
###############
.#############.
.##....##...##.
.##...##....##.
.##....##...##.
.##...##....##.
.##..####...##.
.##..#..#...##.
.##..####...##.
.##.........##.
.#############.
..###########..
""",
    'calendar': """
....#.....#....
....#.....#....
.#############.
###############
##...........##
###############
##...........##
##.##.##.##..##
##.##.##.##..##
##...........##
##.##.##.##..##
##.##.##.##..##
##...........##
###############
.#############.
""",
    'display': """
...............
.#############.
###############
##...........##
##...........##
##...........##
##...........##
##...........##
##...........##
###############
.#############.
......###......
......###......
...#########...
...............
""",
    'keyboard': """
...............
...............
.#############.
###############
##...........##
##.#.#.#.#.#.##
##...........##
##..#.#.#.#..##
##...........##
##..#######..##
##...........##
###############
.#############.
...............
...............
""",
}

MASKS = {role: ''.join(rows.split()) for role,rows in _MASKS.items()}


def _logo(gicon, title):
    theme = Gtk.IconTheme.get_default()
    try:
        if gicon and theme:
            info = None
            if isinstance(gicon, Gio.ThemedIcon):
                name = gicon.get_names()[0]
                info = theme.lookup_icon(name+'-symbolic', 60, Gtk.IconLookupFlags.FORCE_SIZE)
            symbolic = info is not None
            if not info:
                info = theme.lookup_by_gicon(gicon, 60, Gtk.IconLookupFlags.FORCE_SIZE)
            if info:
                pixels = info.load_icon()
                if not pixels.get_has_alpha():
                    pixels = pixels.add_alpha(False, 0, 0, 0)
                small = pixels.scale_simple(15, 15, GdkPixbuf.InterpType.BILINEAR)
                raw, stride = small.get_pixels(), small.get_rowstride()
                colors = [raw[y*stride+x*4:y*stride+x*4+4] for y in range(15) for x in range(15)]
                levels = [c[3]/255 for c in colors]
                # Flat silhouettes keep their alpha. For photographic or tiled
                # apps, distinguish foreground from the dominant perimeter ink.
                rim = [c for i,c in enumerate(colors) if c[3] > 160 and
                       min(i%15, 14-i%15, i//15, 14-i//15) < 3]
                if not symbolic and rim and sum(levels) > 108:
                    bg = [sorted(col)[len(rim)//2] for col in zip(*rim)]
                    delta = [max(abs(a-b) for a,b in zip(c[:3], bg)) * level
                             for c,level in zip(colors, levels)]
                    peak = sorted(delta)[-5]
                    if peak > 15:
                        ink = [max(0, min(1, (d/peak-.24)*1.65)) for d in delta]
                        if 12 < sum(ink) < 131:
                            levels = ink if sum(levels) > 158 else [
                                a*(1-v) for a,v in zip(levels, ink)]
                if 12 < sum(levels) < 198:
                    return [max(0, min(1, (a-.18)*2)) for a in levels]
    except (GLib.Error, ValueError):
        pass
    # A missing theme should never make the launcher or dock unusable.
    surface = cairo.ImageSurface(cairo.FORMAT_A8, 15, 15)
    cr = cairo.Context(surface)
    cr.select_font_face('sans', cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    cr.set_font_size(14)
    letter = title[:1].upper() or '?'
    x,y,w,h,*_ = cr.text_extents(letter)
    cr.move_to(7.5-x-w/2, 7.5-y-h/2)
    cr.show_text(letter)
    surface.flush()
    data = surface.get_data()
    return [data[y*surface.get_stride()+x]/255 for y in range(15) for x in range(15)]


@lru_cache(maxsize=200)
def stamp(key, gicon, title, role=""):
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 72, 72)
    cr = cairo.Context(surface)
    cr.scale(2, 2)
    mask = _STENCILS.get(key) or MASKS.get(role)
    if mask:
        levels = [{'.':0, '#':1, 'r':2}[v] for v in mask]
    else:
        levels = _logo(gicon, title)
    for i, level in enumerate(levels):
        if level < .06:
            continue
        if level == 2:
            cr.set_source_rgb(1, .26, .21)
        else:
            cr.set_source_rgba(1, 1, 1, level)
        cr.arc(18 + (i%15-7)*2.4, 18 + (i//15-7)*2.4, 1 if mask else .87, 0, math.tau)
        cr.fill()
    return surface


def artwork(cr, item, x, y):
    if item is None:
        cr.set_source_rgb(.98, .98, .96)
        for dx in (-8, 0, 8):
            for dy in (-8, 0, 8):
                cr.new_sub_path()
                cr.arc(x+dx, y+dy, 2.2, 0, math.tau)
        cr.fill()
        return
    image = stamp(item.key, item.gicon, item.title, item.role)
    cr.save()
    cr.translate(x-18, y-18)
    cr.scale(.5, .5)
    cr.set_source_surface(image, 0, 0)
    cr.paint()
    cr.restore()
