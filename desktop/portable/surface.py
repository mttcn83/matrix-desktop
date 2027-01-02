# SPDX-License-Identifier: GPL-2.0-or-later
"""Matrix's drawing primitives and window-system boundary. Geometry is in logical pixels."""
from functools import lru_cache
import math
import time
import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango, PangoCairo

INK = '#f5f4ef'
RED = '#ff4235'


@lru_cache(160)
def rgba(value):
    if not isinstance(value, str):
        return value
    return tuple(c / 255 for c in bytes.fromhex(value.lstrip('#')).ljust(4, b'\xff'))


def source(cr, color):
    cr.set_source_rgba(*rgba(color))


def ease(t):
    return 1 - (1 - max(0, min(t, 1))) ** 3


def rounded(cr, x, y, w, h, r, fill, stroke=None, line=1):
    if min(w, h) <= 0:
        return
    r = min(w / 2, h / 2, max(0, r))
    cr.new_path()
    for i, (cx, cy) in enumerate(((x+w-r, y+r), (x+w-r, y+h-r),
                                   (x+r, y+h-r), (x+r, y+r))):
        cr.arc(cx, cy, r, (i-1)*math.pi/2, i*math.pi/2)
    cr.close_path()
    if fill:
        source(cr, fill)
        cr.fill_preserve()
    if stroke:
        source(cr, stroke)
        cr.set_line_width(line)
        cr.stroke()
    cr.new_path()


@lru_cache(96)
def _font(family, size, weight):
    desc = Pango.FontDescription()
    desc.set_family(family)
    desc.set_absolute_size(round(size * Pango.SCALE))
    desc.set_variations(f'wght={int(weight)}')
    desc.set_weight(Pango.Weight.BOLD if weight >= 620 else
                    Pango.Weight.MEDIUM if weight >= 470 else Pango.Weight.NORMAL)
    return desc


def text_width(cr, value, size, weight, family):
    layout = PangoCairo.create_layout(cr)
    layout.set_font_description(_font(family, size, weight))
    layout.set_single_paragraph_mode(True)
    layout.set_text(str(value), -1)
    return layout.get_pixel_size()[0]


def text(cr, value, x, y, size, color=INK, weight=500, align='left', max_width=None,
         family='Geist'):
    layout = PangoCairo.create_layout(cr)
    layout.set_font_description(_font(family, size, weight))
    layout.set_single_paragraph_mode(True)
    layout.set_text(str(value), -1)
    if max_width is not None:
        layout.set_width(max(1, int(max_width * Pango.SCALE)))
        layout.set_ellipsize(Pango.EllipsizeMode.END)
    w, h = layout.get_pixel_size()
    cr.move_to(round(x - {'center': w/2, 'right': w}.get(align, 0)), round(y - h/2))
    source(cr, color)
    PangoCairo.show_layout(cr, layout)
    return w


@lru_cache(192)
def _symbol(name, size, scale):
    try:
        theme = Gtk.IconTheme.get_default()
        pix = theme.load_icon(name, size * scale, Gtk.IconLookupFlags.FORCE_SIZE)
        return Gdk.cairo_surface_create_from_pixbuf(pix, scale, None)
    except GLib.Error:
        return None


def icon(cr, name, x, y, size, color=INK):
    scale = max(1, int(cr.get_target().get_device_scale()[0]))
    symbol = _symbol(name, max(1, round(size)), scale)
    if symbol:
        source(cr, color)
        cr.mask_surface(symbol, round(x-size/2), round(y-size/2))
        return True
    return False


# Same seven scan lines as tubes@local/matrix.js. Display punctuation occupies
# a shorter cell so times don't drift across the panel as digits change.
BITMAP = dict(zip('0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ', (
    (14,17,17,17,17,17,14),(4,12,20,4,4,4,14),(14,17,1,2,4,8,31),
    (30,1,1,14,1,1,30),(2,6,10,18,31,2,2),(31,16,16,30,1,1,30),
    (6,8,16,30,17,17,14),(31,1,2,4,8,8,8),(14,17,17,14,17,17,14),
    (14,17,17,15,1,2,12),(14,17,17,31,17,17,17),(30,17,17,30,17,17,30),
    (14,17,16,16,16,17,14),(30,17,17,17,17,17,30),(31,16,16,30,16,16,31),
    (31,16,16,30,16,16,16),(14,17,16,23,17,17,15),(17,17,17,31,17,17,17),
    (14,4,4,4,4,4,14),(7,2,2,2,2,18,12),(17,18,20,24,20,18,17),
    (16,16,16,16,16,16,31),(17,27,21,21,17,17,17),(17,25,21,21,19,17,17),
    (14,17,17,17,17,17,14),(30,17,17,30,16,16,16),(14,17,17,17,21,18,13),
    (30,17,17,30,20,18,17),(15,16,16,14,1,1,30),(31,4,4,4,4,4,4),
    (17,17,17,17,17,17,14),(17,17,17,17,17,10,4),(17,17,17,21,21,21,10),
    (17,17,10,4,10,17,17),(17,17,10,4,4,4,4),(31,1,2,4,8,16,31))))
BITMAP.update({':': (0,0,1,0,1,0,0), '.': (0,0,0,0,0,0,1),
               '-': (0,0,0,31,0,0,0), '/': (1,1,2,4,8,16,16)})


def dots(cr, value, x, y, step, color=INK, align='left'):
    value = str(value).upper()
    advances = [2 if c in ':.' else 4 if c == ' ' else 6 for c in value]
    width = (sum(advances)-1)*step
    x -= {'center': width/2, 'right': width}.get(align, 0)
    source(cr, color)
    cr.new_path()
    for c, advance in zip(value, advances):
        for row, mask in enumerate(BITMAP.get(c, ())):
            for col in range(advance-1):
                if mask & (1 << (advance-2-col)):
                    cr.new_sub_path()
                    cr.arc(x+(col+.5)*step, y+(row-3)*step, step*.402, 0, math.tau)
        x += advance*step
    cr.fill()
    return width


def layer_api(display):
    if 'Wayland' not in type(display).__name__:
        if 'X11' not in type(display).__name__:
            raise RuntimeError('Matrix needs an X11 or Wayland session.')
        return None
    try:
        gi.require_version('GtkLayerShell', '0.1')
        from gi.repository import GtkLayerShell
    except (ValueError, ImportError) as exc:
        raise RuntimeError('Install gtk-layer-shell with its GTK 3 introspection data.') from exc
    if not GtkLayerShell.is_supported():
        raise RuntimeError('This compositor lacks layer-shell. Use the GNOME extension on GNOME.')
    return GtkLayerShell


class Surface:
    """One frame-clock driven surface. Inactive surfaces request no frames."""
    def __init__(self, app, name, width, height, anchor='top', layer='top', keyboard=False):
        self.app, self.name, self.keyboard = app, name, keyboard
        self.width, self.height = int(width), int(height)
        self._region = self._tick = self._seat = None
        self._frame = False
        desktop = layer in ('bottom', 'background')
        self.lower = desktop and not app.layer and getattr(app, 'unmanaged', False)
        self.win = w = Gtk.Window(type=Gtk.WindowType.TOPLEVEL if app.layer or (desktop and not self.lower)
                                 else Gtk.WindowType.POPUP)
        w.set_name('matrix-' + name)
        w.set_title('Matrix · ' + name.title())
        w.set_role('matrix-' + name)
        w.set_decorated(False)
        w.set_resizable(False)
        w.set_app_paintable(True)
        w.set_accept_focus(keyboard)
        w.set_skip_taskbar_hint(True)
        w.set_skip_pager_hint(True)
        w.set_size_request(self.width, self.height)
        w.set_default_size(self.width, self.height)
        w.get_accessible().set_name('Matrix ' + name)
        screen = w.get_screen()
        if (visual := screen.get_rgba_visual()):
            w.set_visual(visual)
        if app.layer:
            api = app.layer
            api.init_for_window(w)
            api.set_namespace(w, 'matrix-' + name)
            api.set_monitor(w, app.monitor)
            api.set_layer(w, getattr(api.Layer, layer.upper()))
            if anchor != 'center':
                api.set_anchor(w, getattr(api.Edge, anchor.upper()), True)
            api.set_keyboard_mode(w, api.KeyboardMode.EXCLUSIVE if keyboard else api.KeyboardMode.NONE)
            # Reserve only the compact strip, never the expanded island's
            # 369 px drawing area. A retracting dock should reserve nothing.
            zone = -1
            if getattr(app, 'reserve', False):
                if name == 'panel':
                    zone = 54
                elif name == 'dock' and not app.autohide:
                    zone = 90
            api.set_exclusive_zone(w, zone)
        else:
            g = app.monitor.get_geometry()
            x = g.x + (g.width - self.width)//2
            y = g.y + {'center': (g.height-self.height)//2, 'top': 0,
                       'bottom': g.height-self.height}[anchor]
            w.move(x, y)
            if desktop:
                w.set_type_hint(Gdk.WindowTypeHint.DESKTOP)
                w.set_keep_below(True)
                w.stick()
            else:
                w.set_type_hint(Gdk.WindowTypeHint.NOTIFICATION)
                w.set_keep_above(True)
        w.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK |
                     Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK |
                     Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.SCROLL_MASK |
                     Gdk.EventMask.SMOOTH_SCROLL_MASK | Gdk.EventMask.KEY_PRESS_MASK)
        w.connect('draw', self._draw)
        w.connect('unmap', self._unmap)
        w.connect('map', self._map)
        w.connect('motion-notify-event', lambda _, e: self.pointer(e.x, e.y))
        w.connect('enter-notify-event', lambda _, e: self.pointer(e.x, e.y))
        w.connect('leave-notify-event', lambda _, e: self.leave())
        # GtkLayerShell wraps the toplevel. Consume each event here so GTK
        # cannot propagate it a second time and immediately undo a toggle.
        w.connect('button-press-event', self._press)
        w.connect('button-release-event', self._release)
        w.connect('key-press-event', lambda _, e: self.key(e))
        w.connect('scroll-event', self._scroll)
        w.connect('delete-event', lambda *_: app.quit())

    def show(self):
        self.win.show_all()
        self.redraw()

    def hide(self):
        self.win.hide()

    def _map(self, *_):
        if self.lower:
            self.win.get_window().lower()
        if self.keyboard and not self.app.layer:
            seat = self.win.get_display().get_default_seat()
            result = seat.grab(self.win.get_window(), Gdk.SeatCapabilities.KEYBOARD,
                               False, None, None, None, None)
            if result == Gdk.GrabStatus.SUCCESS:
                self._seat = seat
            else:
                # Never leave a modal overlay over a different app receiving text.
                GLib.idle_add(self.close if hasattr(self, 'close') else self.hide)

    def _unmap(self, *_):
        if self._seat:
            self._seat.ungrab()
            self._seat = None
        if self._tick:
            self.win.remove_tick_callback(self._tick)
            self._tick = None
        self._region = None

    def pointer_position(self):
        # A grab ending or an input shape change can synthesize a leave.
        # Only trust the coordinates if this surface still owns the pointer.
        if self.win.get_mapped():
            seat = self.win.get_display().get_default_seat()
            device = seat.get_pointer() if seat else None
            if device:
                view, x, y = device.get_window_at_position()
                if view == self.win.get_window():
                    return x, y
        return None

    def region(self, rectangles):
        rects = tuple((math.floor(x), math.floor(y), math.ceil(x+w)-math.floor(x),
                       math.ceil(y+h)-math.floor(y)) for x, y, w, h in rectangles if w>0 and h>0)
        if rects == self._region or not self.win.get_realized():
            return
        shape = cairo.Region()
        for rect in rects:
            shape.union(cairo.RectangleInt(*rect))
        self.win.input_shape_combine_region(shape)
        self._region = rects

    def redraw(self):
        self.win.queue_draw()

    def _draw(self, widget, cr):
        cr.save()
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.restore()
        self._frame = bool(self.paint(cr, widget.get_allocated_width(),
                                      widget.get_allocated_height(), time.monotonic()))
        if self._frame and not self._tick and widget.get_mapped():
            self._tick = widget.add_tick_callback(self._next)
        return True

    def _next(self, widget, clock):
        if not self._frame:
            self._tick = None
            return False
        self.redraw()
        return True

    def _scroll(self, _, event):
        dy = event.get_scroll_deltas()[2] if event.direction == Gdk.ScrollDirection.SMOOTH else (
            1 if event.direction in (Gdk.ScrollDirection.DOWN, Gdk.ScrollDirection.RIGHT) else -1)
        if dy:
            self.scroll(event.x, event.y, dy)
        return True

    def _press(self, _, event):
        if event.type == Gdk.EventType.BUTTON_PRESS:
            self.press(event.x, event.y, event.button)
        return True

    def _release(self, _, event):
        self.click(event.x, event.y, event.button)
        return True

    def key(self, event):
        return False

    def pointer(self, x, y):
        pass

    def leave(self):
        pass

    def press(self, x, y, button):
        pass

    def click(self, x, y, button):
        pass

    def scroll(self, x, y, dy):
        pass
