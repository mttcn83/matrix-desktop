# SPDX-License-Identifier: GPL-2.0-or-later
"""The seven-row clock, its animated dial and the optional Tubes wallpaper."""
import datetime
import json
import math
from pathlib import Path
import time

from surface import BITMAP, Surface, source, text
from gi.repository import Gdk, GdkPixbuf, GLib
from panel_art import face


def digit(cr, char, x, y, pitch, led=False):
    cols = 1 if char == ':' else 5
    source(cr, '#ffffff' if led else '#ff3c30' if char == ':' else '#f5f4ed')
    for row, bits in enumerate(BITMAP.get(char, ())):
        for col in range(cols):
            if bits & (1 << (cols-1-col)):
                cr.new_sub_path()
                if led:
                    cr.rectangle(x+(col+.13)*pitch, y+(row+.13)*pitch, pitch*.74, pitch*.74)
                    continue
                cr.arc(x+(col+.5)*pitch, y+(row+.5)*pitch, pitch*.403, 0, math.tau)
    cr.fill()


def draw_time(cr, cx, cy, pitch, previous, current, progress, led=False):
    # As in the GNOME version, roll only the characters that changed.
    count = max(len(previous), len(current))
    new = current.rjust(count)
    old = previous.rjust(count)
    t = max(0, min(progress, 1))
    mix = t*t*(3-2*t)
    length = len(previous)*(1-mix) + len(current)*mix
    x = cx - (((count-1)*6+2)*.5 + 3*(count-length))*pitch
    y = cy - pitch*3.5
    cr.save()
    cr.rectangle(cx-15*pitch, y, 30*pitch, 7*pitch)
    cr.clip()
    for i, char in enumerate(new):
        if t >= 1 or old[i] == char:
            digit(cr, char, x, y, pitch, led)
        else:
            phase = max(0, min((t-.047*(count-i-1))/.80, 1))
            lift = 8*pitch*phase*phase*(3-2*phase)
            digit(cr, old[i], x, y-lift, pitch, led)
            digit(cr, char, x, y+8*pitch-lift, pitch, led)
        x += pitch*(2 if char == ':' else 6)
    cr.restore()


def default_position(w, h, width):
    safe = min(w/2+264, w*.93-width)
    return max(.723*w, safe+width/2), h/2 - .168*w


class Clock(Surface):
    def __init__(self, app):
        super().__init__(app, 'clock', app.width, app.height, anchor='center', layer='bottom')
        self.pitch = max(5, round(min(app.width/175, app.height/98)))
        self.box_w = 37*self.pitch+18
        self.box_h = max(11*self.pitch, 7*self.pitch+38)
        self.file = Path(GLib.get_user_config_dir())/'matrix-portable'/'clock.json'
        self.drag = None
        self.moved = self.hovered = False
        self.twelve = False
        self.current = self.previous = ''
        self.roll = self.orbit = self.next_tick = 0
        self.placement = None
        self.background = None
        if app.image:
            # Decode once before mapping. Bad images must not break every draw.
            resolution = app.monitor.get_scale_factor()
            side = max(self.width, self.height) * resolution
            picture = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(app.image), side, side, True)
            # Cairo's image dimensions are in physical pixels. Apply the
            # mapping to logical coordinates in paint() just once on HiDPI.
            self.background = Gdk.cairo_surface_create_from_pixbuf(picture, 1, None)
        try:
            values = json.loads(self.file.read_text())
            self.twelve = values.get('twelve') is True
            if values.get('center'):
                x, y = values['center']
                if 0 <= x <= 1 and 0 <= y <= 1:
                    self.placement = (x, y)
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        self.place()
        self.tick()

    def place(self):
        if self.placement:
            self.move_to(self.placement[0]*self.width, self.placement[1]*self.height)
        else:
            self.move_to(*default_position(self.width, self.height, self.box_w))

    def move_to(self, x, y):
        a, b = self.box_w/2, self.box_h/2
        self.x = round(max(a+14, min(self.width-a-14, x)))
        self.y = round(max(b+60, min(self.height-b-90, y)))

    def save(self):
        try:
            self.file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            GLib.file_set_contents(str(self.file), json.dumps(
                dict(center=self.placement, twelve=self.twelve)).encode())
        except (OSError, GLib.Error) as exc:
            print('Could not save the clock position:', exc, flush=True)

    def redraw(self):
        # Moving digits and the spinning record never damage the rest of the wallpaper.
        if hasattr(self, 'x') and self.win.get_mapped():
            pad = 2*self.pitch + 6
            self.win.queue_draw_area(int(self.x-self.box_w/2)-6, int(self.y-self.box_h/2)-pad,
                                     self.box_w+12, self.box_h+2*pad)
        else:
            super().redraw()

    def tick(self):
        now = datetime.datetime.now()
        value = now.strftime('%I:%M').lstrip('0') if self.twelve else now.strftime('%H:%M')
        if value != self.current:
            self.previous, self.current = self.current or value, value
            self.roll = time.monotonic()
        self.caption = now.strftime('%a  %d  %b').upper()
        self.mode = 'night' if now.hour < 6 or now.hour >= 18 else 'day'
        self.redraw()
        self.next_tick = GLib.timeout_add(max(1, (60-now.second)*1000-now.microsecond//1000), self.tick)
        return False

    def shutdown(self):
        if self.next_tick:
            GLib.source_remove(self.next_tick)
            self.next_tick = 0

    def press(self, x, y, button):
        if button == 1:
            self.drag = x-self.x, y-self.y
            self.moved = False
        return True

    def pointer(self, x, y):
        if self.drag:
            px, py = x-self.drag[0], y-self.drag[1]
            if self.moved or math.hypot(px-self.x, py-self.y) > 4:
                self.moved = True
                self.redraw()
                self.move_to(px, py)
                self.redraw()
        else:
            over = x > self.x - self.box_w/2 + 11*self.pitch and self.app.width > 1000
            if over != self.hovered:
                self.hovered = over
                self.redraw()

    def leave(self):
        self.hovered = False
        self.redraw()

    def click(self, x, y, button):
        self.redraw()
        if button == 3:
            self.placement = None
            self.place()
        elif button == 2:
            self.twelve = not self.twelve
            self.shutdown()
            self.tick()
        elif button == 1 and self.drag:
            if self.moved:
                self.placement = self.x/self.width, self.y/self.height
            else:
                self.orbit = time.monotonic()
        self.drag = None
        self.hovered = False
        self.save()
        self.redraw()
        return True

    def paint(self, cr, w, h, now):
        if self.background:
            bg = self.background
            scale = max(w/bg.get_width(), h/bg.get_height())
            cr.save()
            cr.translate((w-scale*bg.get_width())/2, (h-scale*bg.get_height())/2)
            cr.scale(scale, scale)
            cr.set_source_surface(bg, 0, 0)
            cr.paint()
            cr.restore()
        p = self.pitch
        left = round(self.x - self.box_w/2)
        self.region([(left, self.y-self.box_h/2, self.box_w, self.box_h)])
        mode, fraction = self.app.panel.clock_mode() or (self.mode, 1)
        moving = self.app.motion
        elapsed = now - self.orbit
        visit = bool(self.orbit) and elapsed < (4.3 if moving else 3)
        if visit:
            mode = 'planet'
        offset = 0
        if visit and moving:
            offset = 2*p*math.sin(elapsed*math.tau/4.3)*math.sin(elapsed*math.pi/4.3)
        face(cr, left + 5.5*p, self.y + offset, p*11, mode, now if moving else 0, fraction)
        cx = left + 24*p + 18
        progress = (now-self.roll)/.46 if moving else 1
        draw_time(cr, cx, self.y-18, p, self.previous, self.current, progress)
        if self.hovered and p >= 8 and not self.drag:
            text(cr, 'Drag to move  ·  Right-click to reset', cx, self.y+3.5*p+5,
                 12, '#dddddd', 500, 'center', 26*p)
        else:
            text(cr, self.caption, cx, self.y+3.5*p+5, min(23,p*2.8),
                 '#f4f4f1', 900, 'center', 26*p, family='Doto')
        return visit or (moving and (mode == 'playing' or progress < 1))
