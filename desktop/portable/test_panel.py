# SPDX-License-Identifier: GPL-2.0-or-later
"""State tests. The optional GUI test must run in an isolated DBus + display."""
import os
import time
import unittest

from panel import Focus, Motion, Panel
from panel_player import PLAYER, PATH
from panel_workspaces import numbered, kwin_desktops, niri_desktops
from gi.repository import GLib, Gio, Gtk, Gdk


def pump(test,timeout=3):
    deadline = time.monotonic()+timeout
    main = GLib.MainContext.default()
    while time.monotonic()<deadline:
        while main.pending():
            main.iteration(False)
        if test():
            return
        time.sleep(.005)
    raise AssertionError('Notification timeout')


class Tests(unittest.TestCase):
    def test_kwin_reordering(self):
        rows = [(1, 'alpha', 'Dev'), (0, 'beta', 'Dev')]
        self.assertEqual(kwin_desktops(dict(current='alpha', desktops=rows)),
                         (['beta', 'alpha'], 1))
        self.assertEqual(kwin_desktops(dict(current='removed', desktops=rows)), ([], 0))

    def test_niri_output_local_indices(self):
        rows = [dict(id=44, idx=1, output='DP-1'),
                dict(id=98, idx=2, output='DP-1', is_focused=True),
                dict(id=7, idx=1, output='DP-2')]
        self.assertEqual(niri_desktops(rows), ([1, 2], 1))
        self.assertEqual(niri_desktops(rows, 44), ([1, 2], 0))
        self.assertEqual(niri_desktops(rows, 7), ([1], 0))

    def test_workspace_mapping(self):
        self.assertEqual(numbered([dict(num=4, focused=True),dict(num=1),dict(num=-1)]), ([1,4],1))
        self.assertEqual(numbered([dict(id=7),dict(id=0),dict(id='name')],0), ([0,7],0))
        self.assertEqual(numbered([dict(num=-1,focused=True)]), ([],0))

    def test_timer(self):
        timer=Focus()
        self.assertEqual(timer.label(),'25 min')
        timer.adjust(1)
        self.assertEqual(timer.minutes,30)
        timer.toggle(100.5)
        timer.adjust(1)
        timer.tick(102.4)
        self.assertEqual(timer.label(),'29:59')
        timer.toggle(102.4)
        self.assertFalse(timer.tick(3100))
        self.assertEqual(timer.label(),'29:59')
        timer.toggle(3100)
        self.assertTrue(timer.tick(4900))
        self.assertFalse(timer.tick(4901))
        self.assertEqual(timer.label(),'30 min')

    def test_curve_reversals(self):
        motion = Motion()
        motion.to(1,.33,0)
        self.assertTrue(motion.tick(.09,True,True))
        val = motion.value
        self.assertGreater(val,.2)
        self.assertLess(val,.8)
        motion.to(0,.2,.09)
        motion.tick(.09,True)
        self.assertEqual(motion.value,val)
        self.assertFalse(motion.tick(.5,True))
        self.assertEqual(motion.value,0)
        motion.to(1,.33,.5)
        self.assertFalse(motion.tick(.5,False))
        self.assertEqual(motion.value,1)


@unittest.skipUnless(os.environ.get('MATRIX_PANEL_ISOLATED')=='1','disposable graphical session required')
class Isolated(unittest.TestCase):
    def setUp(self):
        class Host:
            width,height,layer = 1280,720,None
            monitor = Gdk.Display.get_default().get_monitor(0)
            twelve = False
            def __init__(self):
                self.clock=self
            def quit(self):
                pass
            def redraw(self):
                pass

        self.p=Panel(Host())
        self.p.settings.set_property('gtk-enable-animations',True)

    def tearDown(self):
        self.p.shutdown()
        self.p.win.destroy()

    def render(self,name):
        import cairo
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32,1280,369)
        p = self.p
        p.paint(cairo.Context(surface),1280,369,time.monotonic()+.7)
        if os.environ.get('RUN'):
            surface.write_to_png(os.path.join(os.environ['RUN'],name+'.png'))

    def test_week(self):
        p = self.p
        p.open()
        self.render('week')
        p.click(765,63,1)
        self.assertEqual(p.page,'calendar')
        self.assertTrue(p.pinned)

    def test_notice_replacement(self):
        p = self.p
        p.notify('Screenshot taken','Saved to Screenshots')
        first = p.notice_timeout
        p.notify('Screenshot failed','Check display access or storage')
        self.assertNotEqual(first,p.notice_timeout)
        self.assertEqual(p.notice[0], 'Screenshot failed')
        self.render('notice')
        pump(lambda: p.notice is None)
        self.assertIsNone(p.notice_timeout)

    def test_pointer(self):
        p=self.p
        self.render('initial')
        p.pointer(640,0)
        pump(lambda:p.opened)
        self.render('expanded')
        p.click(691,128,1)
        self.assertTrue(p.timer.remaining)
        self.render('focus')
        p.click(662,164,1)
        self.assertFalse(p.timer.deadline)
        self.render('paused')
        p.click(707,164,1)
        self.assertFalse(p.timer.remaining)
        self.render('home')
        p.click(474,128,1)
        self.assertEqual(p.page,'calendar')
        self.render('month')
        p.click(474,324,1)
        self.render('calendar-back')
        self.assertEqual(p.page,'home')
        p.click(796,128,1)
        self.assertEqual(p.page,'system')
        self.render('system')
        p.click(474,222,1)
        self.render('system-back')
        p.click(839,128,1)
        self.assertTrue(p.pinned)
        p.leave()
        self.assertIsNone(p.dismiss)
        p.click(839,128,1)
        self.assertFalse(p.pinned)
        p.leave()
        pump(lambda:not p.opened)
        self.render('closed')
        p.click(1232,27,1)
        self.render('quick')
        self.assertTrue(p.menu.goal)
        p.click(1232,27,1)
        self.assertFalse(p.menu.goal)

    def test_player(self):
        bus=Gio.bus_get_sync(Gio.BusType.SESSION,None)
        calls=[]
        xml=f"""<node><interface name="{PLAYER}">
          <property name="Metadata" type="a{{sv}}" access="read"/>
          <property name="Position" type="x" access="read"/>
          <property name="CanSeek" type="b" access="read"/>
          <property name="PlaybackStatus" type="s" access="read"/>
          <method name="PlayPause"/>
          <method name="SetPosition"><arg type="o"/><arg type="x"/></method>
        </interface></node>"""
        info=Gio.DBusNodeInfo.new_for_xml(xml).interfaces[0]
        properties={
            'PlaybackStatus': GLib.Variant('s','Playing'),
            'Position': GLib.Variant('x',12125000),
            'CanSeek': GLib.Variant('b',True),
            'Metadata': GLib.Variant('a{sv}',{
                'xesam:title':GLib.Variant('s','One sample'),
                'xesam:artist':GLib.Variant('as',['Matrix test']),
                'mpris:trackid':GLib.Variant('o','/track/one'),
                'mpris:length':GLib.Variant('x',240000000)})}

        def method(_bus,sender,path,interface,name,args,reply):
            calls.append((name,args.unpack()))
            reply.return_value(None)

        obj=bus.register_object(PATH,info,method,lambda *args:properties[args[-1]],None)
        name=Gio.bus_own_name_on_connection(bus,'org.mpris.MediaPlayer2.TestPanel',Gio.BusNameOwnerFlags.NONE,None,None)
        try:
            panel=self.p
            pump(lambda: panel.players.current is not None)
            p=panel.players.current
            self.assertEqual(p.title,'One sample')
            self.assertEqual(p.artist,'Matrix test')
            self.assertAlmostEqual(p.elapsed(time.monotonic()),12.125,delta=.4)
            self.assertTrue(p.seekable)
            panel.open()
            self.render('player')
            panel.click(797,63,1)
            panel.click(640,121,1)
            pump(lambda:len(calls)>=2)
            self.assertEqual(calls,[('PlayPause',()),('SetPosition',('/track/one',120000000))])
            bus.emit_signal(None, PATH, PLAYER, 'Seeked', GLib.Variant('(x)',(99000000,)))
            pump(lambda:p.position==99)
        finally:
            Gio.bus_unown_name(name)
            bus.unregister_object(obj)
        pump(lambda: self.p.players.current is None)


if __name__=='__main__':
    unittest.main()
