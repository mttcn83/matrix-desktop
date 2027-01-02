# SPDX-License-Identifier: GPL-2.0-or-later
"""Run with a temporary HOME and a dedicated X server; no user apps are launched."""
import os
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import cairo
from shelf import Catalog, Dock, Launcher, Gdk, Gtk, GLib, FILES, rank, Item, app_title
from shelf_icons import MASKS
from shelf_windows import NativeWindows, parse_windows, focus_args


class CompositorTest(unittest.TestCase):
    def test_sway(self):
        tree = {'nodes':[{'type':'workspace','nodes':[{
            'type':'con', 'id':1, 'name':'Split', 'nodes':[
                {'type':'con', 'app_id':'foot', 'id': 13, 'name':'Atlas'},
                {'type':'con', 'app_id':'foot', 'id': True, 'name':'Bad ID'},
            ]}], 'floating_nodes':[{
                'type':'floating_con', 'id':19, 'window':258,
                'window_properties':{'class':'XTerm'}, 'focused':True,
                'name':'Orbit; exec something'},
            ]}]}
        windows = parse_windows('sway', tree)
        self.assertEqual([(w.ident,w.app_id) for w in windows], [(19,'XTerm'),(13,'foot')])
        self.assertEqual(focus_args('sway', windows[0].ident),
                         ['-r','-t','command','[con_id=19] focus'])
        with self.assertRaises(ValueError):
            focus_args('sway', '19] kill; exec')

    def test_hyprland(self):
        windows = parse_windows('hyprland', [
            {'title':'Not mapped','address':'0xabc', 'mapped':False},
            {'title':'Hidden','address':'0x1', 'hidden':True},
            {'title':'Atlas','class':'foot', 'address':'0x6745', 'focusHistoryID':0},
            {'title':'Invalid', 'address':'0x6745,exec,x'},
        ])
        self.assertEqual([w.title for w in windows], ['Atlas'])
        self.assertEqual(focus_args('hyprland', windows[0].ident),
                         ['dispatch','focuswindow','address:0x6745'])
        self.assertEqual(focus_args('hyprland', windows[0].ident, lua=True),
                         ['dispatch','hl.dsp.focus({window="address:0x6745"})'])
        with self.assertRaises(ValueError):
            focus_args('hyprland', '0x1,other', lua=True)

    def test_niri(self):
        windows = parse_windows('niri', [
            {'id':4, 'title':None, 'app_id':'foot'},
            {'id':5, 'title':'Orbit', 'app_id':None, 'is_focused':True},
            {'id':-1, 'title':'bad'},
        ])
        self.assertEqual([w.title for w in windows], ['Orbit','foot'])
        self.assertEqual(focus_args('niri', windows[0].ident),
                         ['msg','action','focus-window','--id','5'])

    @patch('shelf_windows.shutil.which', return_value='/usr/bin/swaymsg')
    def test_session(self, which):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(NativeWindows.detect())
            os.environ['SWAYSOCK'] = '/tmp/test.sock'
            self.assertEqual(NativeWindows.detect().wm, 'sway')
            which.return_value = None
            self.assertIsNone(NativeWindows.detect())

    def test_async_reload(self):
        fixture = '[{"id":6,"app_id":"foot","title":"Orbit"}]'
        wm = NativeWindows('niri', [sys.executable, '-c', f'print({fixture!r})'])
        seen = []
        loop = GLib.MainLoop()
        wm.refresh(lambda: seen.append('stale'))
        wm.refresh(loop.quit)
        self.assertIsNotNone(wm.pending)
        loop.run()
        self.assertEqual(seen, [])
        self.assertEqual([w.title for w in wm.rows], ['Orbit'])
        self.assertIsNone(wm.timer)
        wm.command = [sys.executable, '-c', "print('invalid')"]
        wm.refresh(loop.quit)
        loop.run()
        self.assertFalse(wm.rows)
        self.assertIn('F5', wm.status)


def isolated():
    root = os.environ.get('MATRIX_QA_OUTPUT')
    return bool(root and Path(root).resolve() == Path.home().resolve().parent and
                Path(root).resolve() == Path(GLib.get_user_config_dir()).resolve().parent and
                Gdk.Display.get_default())


@unittest.skipUnless(isolated(), 'Requires an isolated test account and display')
class ShelfTest(unittest.TestCase):
    def setUp(self):
        self.app = SimpleNamespace(monitor=Gdk.Display.get_default().get_monitor(0), layer=None,
                                   width=1280,height=720, quit=Gtk.main_quit)
        self.app.dock = self.dock = Dock(self.app)
        self.dock.show()
        self.app.launcher = self.launcher = Launcher(self.app)
        self.app.toggle_launcher = self.launcher.open

    def tearDown(self):
        for widget in (self.dock,self.launcher):
            if hasattr(widget,'shutdown'):
                widget.shutdown()
            widget.win.destroy()

    def capture(self, widget, name, when=None):
        canvas = cairo.ImageSurface(cairo.FORMAT_ARGB32, widget.width,widget.height)
        cr = cairo.Context(canvas)
        cr.set_source_rgb(.12,.12,.12)
        cr.paint()
        widget.paint(cr,widget.width,widget.height,when or time.monotonic()+1)
        if 'MATRIX_QA_OUTPUT' in os.environ:
            canvas.write_to_png(os.path.join(os.environ['MATRIX_QA_OUTPUT'], name+'.png'))

    def key(self, name, ctrl=False):
        event = SimpleNamespace(keyval=Gdk.keyval_from_name(name),
                                state=Gdk.ModifierType.CONTROL_MASK if ctrl else 0)
        self.assertTrue(self.launcher.key(event))

    def test_dock(self):
        self.assertGreater(len(self.dock.items),1)
        self.dock.pointer(self.dock.centers[0],84)
        self.capture(self.dock,'dock')
        self.assertEqual(self.dock._heights(time.monotonic()+1)[:2], [6,1])
        self.dock.leave()
        self.assertEqual(self.dock._heights(time.monotonic()+1)[:2], [0,0])
        self.dock.click(self.dock.centers[-1],84,1)
        self.assertTrue(self.launcher.opened)
        self.capture(self.launcher,'launcher')
        self.key('l',True)
        self.assertEqual(self.launcher.tab,self.launcher.folder_tab)
        self.capture(self.launcher,'folders')
        self.key('l',True)
        for name in 'files':
            self.key(name)
        self.assertEqual(self.launcher.query,'files')
        self.capture(self.launcher,'files')
        self.key('Escape')
        self.assertFalse(self.launcher.opened)
        self.capture(self.launcher,'closed')
        self.assertFalse(self.launcher.win.get_visible())

    def test_title(self):
        self.assertEqual(app_title('galculator.desktop','Galculator'),'Calculator')
        self.assertEqual(app_title('galculator.desktop','Rechner'),'Rechner')
        self.assertEqual(app_title('other.desktop','Galculator'),'Galculator')

    def test_dock_repick(self):
        self.dock.edge = True
        x = self.dock.centers[0]
        with patch.object(self.dock,'pointer_position',return_value=(x,131)):
            self.dock._hide_if_outside()
            self.assertEqual(self.dock.goal,1)
        with patch.object(self.dock,'pointer_position',return_value=None):
            self.dock._hide_if_outside()
            self.assertEqual(self.dock.goal,0)

    def test_priority(self):
        self.assertLess(rank(Item(FILES,'Matrix Files', None),'files'),
                        rank(Item('org.gnome.Nautilus.desktop','Files', None),'files'))

    def test_starters(self):
        catalog = self.app.catalog
        roles = [catalog.apps[key].role for key in catalog.defaults]
        self.assertEqual(len(roles), len(set(roles)))
        self.assertNotIn('', roles)
        for role, art in MASKS.items():
            with self.subTest(role=role):
                self.assertEqual(len(art), 15 * 15)
                self.assertLessEqual(set(art), set('#r.'))
                self.assertIn('#', art)
                self.assertIn('.', art)

    def test_pin(self):
        catalog = self.app.catalog
        item = catalog.suggested(1)[0]
        if item.key not in catalog.pins:
            catalog.pin(item)
        catalog.pin(item)
        self.assertNotIn(item.key,[a.key for a in catalog.suggested(8)])
        catalog.pin(item)
        self.assertIn(item.key,Catalog().pins)

    def test_edge(self):
        self.dock.edge = True
        self.dock._move(0)
        self.capture(self.dock,'hidden')
        self.assertEqual(self.dock.amount,0)
        self.dock.pointer(self.dock.centers[0],131)
        self.capture(self.dock,'moving',self.dock.started+.09)
        self.assertTrue(0 < self.dock.amount < 1)
        self.capture(self.dock,'visible')
        self.assertEqual(self.dock.amount,1)
        self.dock.leave()
        self.assertTrue(self.dock.pending)
        self.dock.pointer(self.dock.centers[0],84)
        self.assertFalse(self.dock.pending)

    def test_dock_switches_exact_window(self):
        target = Item('app', 'Editor', None)
        rows = [Item('app','Draft',None,window=object()), Item('other','Review',None,window=object()),
                Item('app','Second',None,window=object())]
        catalog = self.app.catalog
        with patch.object(catalog.windows, 'items', return_value=rows), patch.object(catalog, 'launch') as launch:
            actions = list(self.dock.window_actions(target))
            self.assertEqual([a[0] for a in actions], ['Draft','Second'])
            actions[0][1]()
            launch.assert_called_once_with(rows[0])
            actions[1][1]()
            launch.assert_called_with(rows[2])
        self.assertFalse(catalog.new_window(target))

    def test_windows(self):
        screen = self.app.catalog.windows.screen
        if not screen:
            self.skipTest('No X11 task list')
        app = Gtk.Window(title='Matrix task list test')
        self.addCleanup(app.destroy)
        app.show_all()
        self.launcher.open()
        self.launcher.change(2)
        loop = GLib.MainLoop()
        GLib.timeout_add(500,loop.quit)
        loop.run()
        screen.force_update()
        self.launcher.refresh()
        self.assertIn('Matrix task list test',[i.title for i in self.launcher.items])

    def test_native_navigation(self):
        runner = self.launcher
        fixture = '[{"id":5,"app_id":"foot","title":"Atlas"},' \
                  '{"id":9,"app_id":"foot","title":"Orbit"}]'
        runner.native = NativeWindows('niri', [sys.executable, '-c', f'print({fixture!r})'])
        runner.tabs = ('APPS','PINNED','WINDOWS','TOOLS')
        runner.open()
        self.key('w', True)
        self.assertEqual(runner.tab, 2)
        for name in 'orbit':
            self.key(name)
        self.key('F5')
        while runner.native.pending:
            GLib.MainContext.default().iteration(True)
        self.assertEqual([i.title for i in runner.items], ['Orbit'])
        self.capture(runner,'native')
        with patch.object(runner.native, 'focus') as focus:
            self.key('Return')
            focus.assert_not_called()
            self.capture(runner,'native_closed')
            self.assertEqual(focus.call_args.args[0].ident, 9)
            focus.assert_called_once()


if __name__ == '__main__':
    unittest.main()
