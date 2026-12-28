"""Small shared native controls for the browser and storage pages."""
from core import Adw, Gdk, Gio, Gtk, Pango, ROOT

CENTER = Gtk.Align.CENTER
END = Gtk.Align.END


def box(*items, vertical=False, spacing=0, css=None, **kwargs):
    widget = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL,
                     spacing=spacing, **kwargs)
    if css:
        widget.add_css_class(css)
    for item in items:
        widget.append(item)
    return widget


def clear(widget):
    while (child := widget.get_first_child()) is not None:
        widget.remove(child)


def label(text='', css=None, expand=False, align=0, **kwargs):
    widget = Gtk.Label(label=text, xalign=align, hexpand=expand, **kwargs)
    if css:
        widget.add_css_class(css)
    if expand:
        widget.set_ellipsize(Pango.EllipsizeMode.END)
    return widget


def icon(name, px=16):
    if name == 'usage':
        widget = Gtk.Image.new_from_gicon(Gio.FileIcon.new(Gio.File.new_for_path(str(ROOT / 'assets/usage-symbolic.svg'))))
    else:
        widget = Gtk.Image.new_from_icon_name(name + '-symbolic')
    widget.set_pixel_size(px)
    return widget


def button(name, action, symbol=None, text=None, css='flat'):
    widget = Gtk.Button(valign=CENTER, tooltip_text=name)
    widget.update_property([Gtk.AccessibleProperty.LABEL], [name])
    if text and symbol:
        widget.set_child(box(icon(symbol), label(text), spacing=7))
    elif symbol:
        widget.set_child(icon(symbol))
    else:
        widget.set_label(text or name)
    if css:
        widget.add_css_class(css)
    widget.connect('clicked', lambda _: action())
    return widget


def scroll(child=None):
    return Gtk.ScrolledWindow(child=child, vexpand=True, hexpand=True,
                              hscrollbar_policy=Gtk.PolicyType.NEVER)


def popup(anchor, entries, point=None, *, scrollable=False):
    content = box(vertical=True, css='popup-list')
    menu = content
    if scrollable:
        menu = Gtk.ScrolledWindow(child=content, propagate_natural_height=True,
                                  max_content_height=280, min_content_width=200,
                                  hscrollbar_policy=Gtk.PolicyType.NEVER)
    pop = Gtk.Popover(has_arrow=False, child=menu)
    pop.set_parent(anchor)
    pop.connect('closed', lambda p: p.unparent())
    if point:
        rect = Gdk.Rectangle()
        rect.x, rect.y = map(int, point)
        rect.width = rect.height = 1
        pop.set_pointing_to(rect)
    for entry in entries:
        if entry is None:
            content.append(Gtk.Separator(margin_top=4, margin_bottom=4))
            continue
        text, callback, *accel = entry
        def choose(cb=callback):
            pop.popdown()
            cb()
        item = button(text, choose)
        row = box(label(text, expand=True), spacing=24)
        if accel:
            row.append(label(accel[0], 'muted'))
        item.set_child(row)
        content.append(item)
    pop.popup()


def path_text(value):
    return label(value, 'muted', True, selectable=True)


def alert(window, heading, message):
    dialog = Adw.AlertDialog(heading=heading, body=message)
    dialog.add_response('close', 'Close')
    dialog.present(window)


def right_click(widget, callback):
    gesture = Gtk.GestureClick(button=3)
    def pressed(g, count, x, y):
        g.set_state(Gtk.EventSequenceState.CLAIMED)
        callback(x, y)
    gesture.connect('pressed', pressed)
    widget.add_controller(gesture)
