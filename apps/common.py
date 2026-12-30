"""Small GTK building blocks shared by Matrix Clock and Matrix Notes."""
from pathlib import Path

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango


def box(*widgets, vertical=False, spacing=0, css=None, **kwargs):
    orientation = Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL
    view = Gtk.Box(orientation=orientation, spacing=spacing, **kwargs)
    if css:
        view.add_css_class(css)
    for widget in widgets:
        view.append(widget)
    return view


def label(text='', css=None, shorten=False, **kwargs):
    widget = Gtk.Label(label=text, **kwargs)
    if css:
        widget.add_css_class(css)
    if shorten:
        widget.set_ellipsize(Pango.EllipsizeMode.END)
        widget.set_xalign(0)
    return widget


def button(title, callback, icon=None, *, css='flat'):
    widget = Gtk.Button(valign=Gtk.Align.CENTER)
    if icon:
        widget.set_icon_name(icon + '-symbolic')
        widget.set_tooltip_text(title)
    else:
        widget.set_label(title)
    widget.add_css_class(css)
    widget.connect('clicked', lambda *_: callback())
    return widget


def scroll(child):
    return Gtk.ScrolledWindow(child=child, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)


def segments(items, changed):
    group = Adw.ToggleGroup(valign=Gtk.Align.CENTER, homogeneous=True)
    for name in items:
        group.add(Adw.Toggle(label=name))
    group.connect('notify::active', lambda *_: changed(group.get_active()))
    return group


def accessible(widget, name):
    widget.update_property([Gtk.AccessibleProperty.LABEL], [name])
    return widget


class Window(Adw.ApplicationWindow):
    def __init__(self, app, title, width, height):
        super().__init__(application=app, title=title, default_width=width, default_height=height,
                         width_request=390, height_request=440)
        self.overlay = Adw.ToastOverlay()
        self.set_content(self.overlay)
        self.toast_message = None

    def toast(self, message):
        if self.toast_message:
            self.toast_message.dismiss()
        self.toast_message = Adw.Toast(title=message, use_markup=False, timeout=3)
        self.toast_message.connect('dismissed', self._dismissed)
        self.overlay.add_toast(self.toast_message)

    def _dismissed(self, toast):
        if toast is self.toast_message:
            self.toast_message = None


def run(name, window):
    app_id = 'io.github.mttcn83.Matrix' + name
    app = Adw.Application(application_id=app_id)

    def startup(*_):
        GLib.set_application_name('Matrix ' + name)
        Gtk.Window.set_default_icon_name(app_id)
        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", lambda *_: app.get_active_window() and app.get_active_window().close())
        app.add_action(quit_action)
        app.set_accels_for_action("app.quit", ["<Control>q", "<Control>w"])
        app.get_style_manager().set_color_scheme(Adw.ColorScheme.PREFER_DARK)
        provider = Gtk.CssProvider()
        provider.load_from_path(str(Path(__file__).with_name('style.css')))
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    app.connect('startup', startup)
    app.connect('activate', lambda *_: (app.get_active_window() or window(app)).present())
    return app.run()
