"""Offline illustrations. Files, times and readings here are examples."""
from functools import lru_cache
from math import atan2, cos, hypot, pi, sin
from pathlib import Path
import sys

from distribution import NAME
from gi.repository import Gtk, GLib, Pango, PangoCairo

ROOT = Path(__file__).resolve().parents[1]
if not Path(__file__).with_name('koi.py').is_file() and (ROOT/'terminal/koi.py').is_file():
    sys.path.insert(1, str(ROOT / 'terminal'))

WHITE, RED, GRAY = 'f5f4ef', 'ff4235', 'b2b1ae'


@lru_cache
def rgb(code):
    return tuple(n/255 for n in bytes.fromhex(code))


def dot(c, x, y, r, color=WHITE):
    c.set_source_rgb(*rgb(color))
    c.arc(x, y, r, 0, 2*pi)
    c.fill()


def panel(c, x, y, w, h, r, color='090909', border=True):
    c.new_path()
    for i, (px, py) in enumerate(((x+w-r,y+r),(x+w-r,y+h-r),(x+r,y+h-r),(x+r,y+r))):
        c.arc(px, py, r, (i-1)*pi/2, i*pi/2)
    c.close_path()
    c.set_source_rgb(*rgb(color))
    c.fill_preserve()
    if border:
        c.set_source_rgb(*rgb('363636'))
        c.set_line_width(1)
        c.stroke()
    else:
        c.new_path()


def text(c, x, y, content, size=14, color=WHITE, bold=False, center=False):
    layout = PangoCairo.create_layout(c)
    font = Pango.FontDescription.from_string('Geist, Sans')
    font.set_absolute_size(size * Pango.SCALE)
    if bold:
        font.set_weight(Pango.Weight.SEMIBOLD)
    layout.set_font_description(font)
    layout.set_text(content, -1)
    w, h = layout.get_pixel_size()
    c.move_to(x - w/2 if center else x, y - h/2)
    c.set_source_rgb(*rgb(color))
    PangoCairo.show_layout(c, layout)


def grid(c, x, y, mask, step=4):
    for i, bits in enumerate(mask):
        for j in range(5):
            if bits & (16 >> j):
                dot(c, x+step*j, y+step*i, step*.38)


def desktop(c, t):
    panel(c, 233, 18, 194, 29, 14)
    for i in range(7):
        for j in range(1 + int(2.7*abs(sin(t*2 + i*.69)))):
            for sign in (-1, 1):
                dot(c, 268+i*3.2, 32+sign*j*2.9, 1.1, RED)
    text(c, 305, 32, 'Morning Light', 13, bold=True)
    digits = [(4,12,4,4,4,4,14), (14,17,17,17,17,17,14),
              (14,17,1,2,4,8,31), (2,6,10,18,31,2,2)]
    for i, mask in enumerate(digits):
        grid(c, 215+i*58+(22 if i>1 else 0), 98, mask, 8.5)
    for y in (115,132):
        dot(c, 330, y, 3.5, RED)
    text(c, 330, 179, 'M O N     0 6     J U L', 12, center=True)
    shapes = [(0,12,31,17,17,31,0), (0,16,8,4,8,19,0), (0,10,31,17,21,31,0),
              (0,4,14,31,14,4,0), (0,21,0,21,0,21,0)]
    for i, shape in enumerate(shapes):
        x=330+(i-2)*48
        panel(c,x-20,219,40,40,20)
        grid(c,x-7,228.5,shape,3.5)
    dot(c,234,265,2,RED)


def island(c, t):
    panel(c,129,23,402,234,32)
    text(c,160,55,'System',17,bold=True)
    text(c,400,55,'Last minute',13,GRAY)
    for i, (name,pct,temp) in enumerate((('CPU',32,54),('GPU',56,62),('RAM',43,38),('VRAM',24,0))):
        y=99+i*38
        text(c,160,y,name,14,GRAY)
        for n in range(25):
            dot(c,226+n*7,y,2.1,WHITE if n<pct/4 else '333333')
        text(c,416,y,f'{pct}%',14,bold=True)
        if temp:
            text(c,465,y,f'{temp}°',14,RED)


def files(c,t):
    panel(c,95,25,470,230,18)
    text(c,122,53,'Disk Usage',16,bold=True)
    text(c,452,53,'40.0 GiB',15,GRAY)
    for i,(name,share) in enumerate((('Videos',45),('Projects',30),('Music',15),('Pictures',10))):
        y=99+i*39
        panel(c,122,y-9,12,9,2,'989898',False)
        panel(c,122,y-6,21,14,2,WHITE,False)
        text(c,154,y,name)
        panel(c,252,y-2.5,156,5,2,'323232',False)
        panel(c,252,y-2.5,156*share/100,5,2,WHITE,False)
        text(c,426,y,f'{share}%',13,GRAY)
        text(c,469,y,f'{share*.4:g} GiB',13)


@lru_cache(maxsize=36)
def fish_frame(phase):
    # Shell Only does not ship the terminal artwork. Load it only for this page.
    from koi import pond
    pixel = pond(phase / 36)
    colors = [None, WHITE, RED, 'ff998f', '611a19', 'af2722', '969896', 'abaeac', '393939', 'c7c9c6']
    return [(x,y,colors[value]) for x in range(92) for y in range(76) if (value:=pixel(x,y))]


def terminal(c,t):
    panel(c,95,25,470,230,18)
    for x,y,color in fish_frame(int(t*12)%36):
        dot(c,117+2.2*x,51+2.2*y,.85,color)
    for i,(name,value) in enumerate((('SYSTEM',NAME),('SHELL','fish'),('DESKTOP','GNOME'))):
        text(c,347,96+27*i,name,12,GRAY)
        text(c,432,96+27*i,value,14,bold=True)
    text(c,348,191,'~',16)
    text(c,369,191,'❯',14,RED)
    panel(c,386,183,8,16,1,WHITE,False)


def planner(c, t):
    # A small, self-contained mockup. No access to the user's notes or zone list.
    panel(c, 67, 52, 278, 176, 18)
    text(c, 92, 83, 'Before the call', 18, bold=True)
    for i, item in enumerate(('Pick a time', 'Send the agenda', 'Start the call')):
        y = 122 + 34*i
        panel(c, 94, y-7, 14, 14, 3, '151515')
        if i == 0:
            for j, offset in enumerate((0, 1, 0, -1, -2)):
                dot(c, 97+j*2, y+offset*2, 1.2, RED)
        text(c, 121, y, item, 14, GRAY if i == 0 else WHITE)
    panel(c, 321, 33, 266, 214, 20, '101010')
    text(c, 345, 63, 'World', 16, bold=True)
    digits = ((4,12,4,4,4,4,14), (14,17,1,2,4,8,31),
              (30,1,1,14,1,1,30), (14,17,17,17,17,17,14))
    for i, mask in enumerate(digits):
        grid(c, 352+i*55+(12 if i>1 else 0), 90, mask, 7)
    for y in (104, 118):
        dot(c, 454, y, 3, RED)
    for i, (name, hour, value) in enumerate((('London',12,'12:30'), ('Tokyo',21,'21:30'))):
        y = 174 + i*36
        text(c, 345, y, name, 14)
        for j in range(24):
            dot(c, 413+j*4, y, 2.1 if j == hour else 1.2,
                RED if j == hour else WHITE if 7 <= j <= 18 else '484848')
        text(c, 523, y, value, 14, bold=True)


def settings(c, t):
    # Match the sliders and gear in Quick Settings. Both marks share a 21-dot grid.
    for cx, name in ((244, 'Matrix'), (416, 'GNOME')):
        panel(c, cx-64, 23, 128, 128, 64)
        for y in range(-10, 11):
            for x in range(-10, 11):
                color = WHITE
                if name == 'Matrix':
                    dy, knob = min(((y+6, -3), (y, 4), (y-6, -4)), key=lambda v: abs(v[0]))
                    radius = hypot(x-knob, dy)
                    if radius <= 2.1:
                        color = RED if knob == 4 else WHITE
                    elif dy or abs(x) > 9 or radius < 4:
                        continue
                else:
                    edge = 9 if cos(8*atan2(y,x)) >= 0 else 7
                    if not 3.6 <= hypot(x,y) <= edge:
                        continue
                dot(c, cx+4.7*x, 87+4.7*y, 1.75, color)
        text(c, cx, 175, name, 15, bold=True, center=True)


def preview(texture, index, *, compact=False):
    last = index == 4
    height = 216 if compact or index == 1 else 202 if last else 296
    canvas = Gtk.DrawingArea(content_height=height)
    display = Gtk.Overlay(overflow=Gtk.Overflow.HIDDEN, css_classes=['illustration'])
    picture = Gtk.Picture(paintable=texture, content_fit=Gtk.ContentFit.COVER, can_shrink=True)
    display.set_child(Gtk.Box(height_request=height))
    display.add_overlay(picture)
    display.wallpaper = picture
    display.add_overlay(canvas)

    def draw(_, c, width, height):
        design_height = 204 if last else 280
        k = min(width/660, height/design_height)
        c.translate((width-660*k)/2, (height-design_height*k)/2)
        c.scale(k,k)
        (desktop,island,files,terminal,settings,planner)[index](c, GLib.get_monotonic_time()/1e6)
    canvas.set_draw_func(draw)

    def pulse(widget, clock):
        if clock.get_frame_time() - widget.last > 70000:
            widget.last = clock.get_frame_time()
            widget.queue_draw()
        return True

    def start(widget):
        widget.last = 0
        if widget.get_settings().get_property('gtk-enable-animations'):
            widget.tick = widget.add_tick_callback(pulse)

    def stop(widget):
        if getattr(widget,'tick',0):
            widget.remove_tick_callback(widget.tick)
            widget.tick = 0
    if index in (0,3):
        canvas.connect('map', start)
        canvas.connect('unmap', stop)
    return display
