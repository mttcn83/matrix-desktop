"""Small, cancellable thumbnail queue. Let GNOME sandbox its decoders."""
from collections import OrderedDict
from core import Gdk, Gio, GLib
import gi
try:
    gi.require_version('GnomeDesktop','4.0')
    from gi.repository import GnomeDesktop
except (ImportError, ValueError):
    GnomeDesktop = None


class Thumbnails:
    def __init__(self):
        self.cache = OrderedDict()
        self.waiting = OrderedDict()
        self.active = {}
        self.factory = None
        if GnomeDesktop:
            self.factory = GnomeDesktop.DesktopThumbnailFactory.new(GnomeDesktop.DesktopThumbnailSize.LARGE)

    def cancel(self, image):
        self.waiting.pop(image, None)
        pending = self.active.get(image)
        if pending:
            pending.cancel()

    def request(self, image, item):
        if not self.factory or item.dir or item.link or item.size > 96*1024*1024:
            return
        mime = Gio.content_type_guess(item.name, None)[0]
        if not mime.startswith('image/'):
            return
        key = item.uri, item.mtime, item.size
        if key in self.cache:
            self.cache.move_to_end(key)
            image.set_from_paintable(self.cache[key])
            return
        self.waiting[image] = (key, mime)
        self.process()

    def process(self):
        while len(self.active) < 2 and self.waiting:
            image, (key, mime) = self.waiting.popitem(last=False)
            if image in self.active:
                self.waiting[image] = (key,mime)
                break
            uri, stamp, _ = key
            if not self.factory.can_thumbnail(uri, mime, stamp):
                continue
            self.active[image] = cancel = Gio.Cancellable()
            self.factory.generate_thumbnail_async(uri, mime, cancel, self.finished, (image,key))

    def finished(self, factory, result, request):
        image, key = request
        cancel = self.active.pop(image)
        try:
            pixbuf = factory.generate_thumbnail_finish(result)
            if pixbuf and not cancel.is_cancelled():
                texture = Gdk.Texture.new_for_pixbuf(pixbuf)
                image.set_from_paintable(texture)
                self.cache[key] = texture
                if len(self.cache) > 72:
                    self.cache.popitem(last=False)
        except GLib.Error:
            pass  # Keep the ordinary file icon for unsupported or incomplete images.
        finally:
            self.process()
