import os,sys,time,traceback
from pathlib import Path
sys.path.insert(0, os.environ['APP_ROOT'])
from app import Application, HOME, GLib, Gtk, Gio, Gdk, Location
from core import file_uri
run=Path(os.environ['RUN'])
assert HOME==run/'home' and os.environ['XDG_RUNTIME_DIR']==str(run/'run')

def shot(window, name):
    paint=Gtk.WidgetPaintable.new(window)
    w,h=window.get_width(),window.get_height()
    snap=Gtk.Snapshot()
    paint.snapshot(snap,w,h)
    node=snap.to_node()
    texture=window.get_renderer().render_texture(node,None)
    assert texture.save_to_png(str(run/(name+'.png')))
    print('render',name,w,h,flush=True)

def until(fn, message, timeout=4):
    deadline=time.monotonic()+timeout
    while not fn():
        assert time.monotonic()<deadline, message
        yield 20
    print('ok',message,flush=True)

def suite():
    w=app.get_active_window()
    b=w.current
    yield from until(lambda:not b.loading and b.store.get_n_items()>=8,'home displayed')
    yield 320
    shot(w,'home')
    # Filtering must never rescan the folder or leave hidden items selected.
    total, serial, watch = b.store.get_n_items(), b.serial, b.watch
    assert w.key(None,Gdk.KEY_i,0,Gdk.ModifierType.CONTROL_MASK)
    assert b.filter_bar.get_visible() and isinstance(w.get_focus(), Gtk.Editable)
    b.selection.select_all()
    b.filter_entry.set_text('Do')
    assert [it.name for it in b.store]==['Documents','Downloads']
    assert b.filter_count.get_text()==f'2 of {total}'
    assert {it.name for it in b.selected()}=={'Documents','Downloads'}
    b.selection.unselect_all()
    yield 150
    shot(w,'filter')
    b.filter_entry.set_text('Practice.wav')
    assert not b.store.get_n_items() and b.no_matches.get_visible()
    assert not b.selected() and b.serial==serial and b.watch is watch
    yield 120
    shot(w,'filter-empty')
    b.no_matches.get_last_child().emit('clicked')
    assert b.store.get_n_items()==total and not b.filter_bar.get_visible()
    b.open_filter()
    b.filter_entry.set_text('downloads')
    b.filter_entry.emit('activate')
    assert [it.name for it in b.selected()]==['Downloads']
    w.set_grid(False)
    assert b.store.get_n_items()==1 and b.filter_entry.get_text()=='downloads'
    b.selection.unselect_all()
    yield 120
    w.context(b, 63, 24)
    assert [it.name for it in b.selected()]==['Downloads']
    b.scroller.get_last_child().popdown()
    yield 180
    assert w.key(None,Gdk.KEY_Escape,0,0)
    assert not b.filter_bar.get_visible() and not b.no_matches.get_visible()
    assert b.store.get_n_items()==total and [it.name for it in b.selected()]==['Downloads']
    assert b.serial==serial and b.watch is watch
    b.open_filter()
    b.filter_entry.set_text('new file')
    (HOME/'New File.txt').touch()
    yield from until(lambda:not b.loading and b.store.get_n_items()==1, 'filter sees a new file')
    assert b.store.get_item(0).name=='New File.txt' and not b.no_matches.get_visible()
    (HOME/'New File.txt').unlink()
    yield from until(lambda:b.no_matches.get_visible(), 'filter sees a removed file')
    w.set_grid(True)
    from reveal import groups
    sample = [file_uri(HOME/'Notes.txt'), file_uri(HOME/'Music')]
    assert groups('ShowItems', sample) == {HOME: set(sample)}
    b.navigate(HOME, sample[0])
    yield from until(lambda: not b.loading and b.snapshot().selected == {sample[0]}, 'selected reveal')
    assert not b.filter_bar.get_visible() and b.store.get_n_items()==total
    b.selection.unselect_all()
    serial, monitor = b.serial, b.watch
    b.selection.select_item(0, True)
    selected = b.snapshot().selected
    w.zoom(1)
    assert w.icon_size == 100 and b.snapshot().selected == selected
    w.zoom(0)
    assert w.icon_size == 80
    w.set_grid(False)
    assert b.serial == serial and b.watch is monitor and b.snapshot().selected == selected
    b.selection.unselect_all()
    yield from until(lambda:not b.loading,'list')
    yield 230
    shot(w,'list')
    w.disks()
    yield from until(lambda:not b.loading,'disks')
    yield 250
    shot(w,'disks')
    b.analyze(HOME)
    yield from until(lambda:b.scan,'analysis')
    yield 230
    shot(w,'analysis')
    session=b.usage
    assert session.ready and session.process.poll() is None
    # A file added after the first walk cannot show up on drill-down
    # until explicitly refreshed. This also catches silent rescans.
    marker=HOME/'Videos'/'New recording'
    marker.write_bytes(b'hi')
    total=b.scan['bytes']
    from browser import share_text
    assert share_text(.00012) == '<0.1%' and share_text(.9999) == '>99.9%'
    assert share_text(.25) == '25.0%' and share_text(0) == '0%'
    b.modes[1].emit('clicked')
    yield 230
    shot(w,'largest')
    b.activate(b.store.get_item(0))
    yield from until(lambda:not b.loading and b.selected(),'reveal file')
    yield 250
    shot(w,'reveal')
    yield from until(lambda: b.selected()[0].name=='Cut 04.mov','largest file selected')
    b.travel(-1)
    yield from until(lambda:b.scan and b.largest,'Back restores largest files')
    b.modes[0].emit('clicked')
    b.activate(b.store.get_item(0))
    yield from until(lambda:b.scan and b.loc.path==HOME/'Videos','drill down')
    assert b.usage is session and all(item.path!=marker for item in b.store)
    assert {item['name'] for item in b.scan['largest']}=={'Cut 04.mov'}
    b.parent()
    yield from until(lambda:b.scan and b.loc.path==HOME, 'up reuses the scan')
    assert b.usage is session and b.scan['bytes']==total
    b.travel(-1)
    b.travel(1)
    b.analyze(HOME/'Music')
    b.travel(-1)
    yield from until(lambda:b.scan and b.loc.path==HOME, 'ignore obsolete scan queries')
    assert b.usage is session and b.scan['bytes']==total
    b.analyze(marker.parent)
    yield from until(lambda:b.scan and b.loc.path==marker.parent, 'repeat drill down')
    assert b.usage is session and all(item.path!=marker for item in b.store)
    b.rescan.emit('clicked')
    yield from until(lambda:b.scan and any(item.path==marker for item in b.store), 'refresh sees new files')
    assert b.usage is not session
    yield from until(lambda:session.process.poll() is not None, 'old scan process exited')
    marker.unlink()
    # If the worker disappears between clicks, a stale request must never
    # overwrite the final page or strand it in a loading state.
    lost=b.usage
    lost.process.kill()
    yield from until(lambda:lost.process.poll() is not None, 'forced worker exit')
    b.analyze(marker.parent)
    b.analyze(marker.parent)
    yield from until(lambda:b.scan and b.usage is not lost and not b.loading, 'recover missing scan worker')
    assert all(item.path!=marker for item in b.store)
    b.navigate(HOME/'not there')
    yield from until(lambda: not b.loading and b.extras,'missing folder')
    yield 160
    shot(w,'error')
    b.travel(-1)
    yield from until(lambda:b.scan,'back recovers')
    w.places[HOME].emit('clicked')
    yield from until(lambda:b.loc.path==HOME and not b.loading,'sidebar home')
    w.edit(True)
    w.entry.set_text('practice')
    w.entry.emit('activate')
    yield from until(lambda:not b.loading and b.loc.kind=='search' and b.store.get_n_items()==1,'deep search')
    assert b.store.get_item(0).name=='Practice.wav' and b.hint.get_text().startswith('1 match') and not b.hint.get_text().startswith('1 matches')
    yield 140
    shot(w,'search')
    for code in ('z','l','b','q','p','a'):
        (HOME/'Documents'/(code+'.test')).touch()
    w.edit(True)
    w.entry.set_text('.test')
    w.entry.emit('activate')
    yield from until(lambda: not b.loading and b.store.get_n_items()==6,'all search batches')
    assert [it.name for it in b.store]==[c+'.test' for c in 'ablpqz']
    b.travel(-1)
    b.travel(-1)
    yield from until(lambda:not b.loading,'home again')
    w.edit()
    w.entry.set_text('~/Documents')
    w.entry.emit('activate')
    yield from until(lambda: not b.loading and b.loc.path == HOME/'Documents','address bar')
    w.set_grid(True)
    yield from until(lambda: not b.loading and b.grid,'grid')
    x=HOME/'Documents'
    def choose(name):
        for n,i in enumerate(b.store):
            if i.name==name:
                b.selection.select_item(n,True)
                return
        raise AssertionError(name)
    def done():
        return not b.loading and w.task is None
    def respond(text):
        d=w.get_visible_dialog()
        assert d
        entry=d.get_extra_child()
        entry.set_text(text)
        assert d.get_response_enabled('ok')
        d.emit('response','ok')
        d.force_close()
    w.ask_name('mkdir')
    yield 220
    respond('Test folder')
    yield from until(lambda:done() and (x/'Test folder').is_dir(),'create directory')
    yield 300
    w.ask_name('touch')
    yield 220
    respond("A ' α#file.txt")
    yield from until(lambda:done() and (x/"A ' α#file.txt").is_file(),'new file')
    yield 270
    choose("A ' α#file.txt")
    w.ask_name('rename')
    yield 250
    respond("A ' & B.txt")
    yield from until(lambda:done() and (x/"A ' & B.txt").is_file() and not (x/"A ' α#file.txt").exists(),'rename special characters')
    yield 230
    choose("A ' & B.txt")
    w.copy()
    w.paste()
    yield from until(lambda: done() and (x/"A ' & B (copy).txt").is_file(),'GTK clipboard paste same folder')
    choose("A ' & B (copy).txt")
    w.copy(True)
    w.paste(x/'Test folder')
    yield from until(lambda: done() and (x/'Test folder'/"A ' & B (copy).txt").is_file() and
                     not (x/"A ' & B (copy).txt").exists(),'GTK clipboard cut and paste')
    choose("A ' & B.txt")
    w.trash()
    yield 300
    d=w.get_visible_dialog()
    d.force_close()
    yield 300
    assert (x/"A ' & B.txt").exists() and w.task is None
    w.trash()
    yield 260
    d=w.get_visible_dialog()
    d.emit('response','trash')
    d.force_close()
    yield from until(lambda: done() and not (x/"A ' & B.txt").exists(),'trash and cancel trash')
    yield 300
    (x/'.hidden').write_text('test')
    (x/'changed.txt').write_text('changed')
    yield from until(lambda:done() and any(it.name=='changed.txt' for it in b.store),'folder monitor updated')
    assert not any(it.name=='.hidden' for it in b.store)
    b.analyze()
    yield from until(lambda:b.scan,'scan with hidden files')
    b.reveal_item(next(item for item in b.store if item.name=='.hidden'))
    yield from until(lambda:done() and b.selected() and b.selected()[0].name=='.hidden','reveal hidden')
    w.toggle_hidden()
    yield from until(lambda:done(),'hidden toggle')
    w.bookmark(x/'Test folder')
    assert x/'Test folder' in w.bookmarks
    from core import prefs
    assert file_uri(x/'Test folder') in prefs()['bookmarks']
    w.new_tab(HOME/'Pictures')
    yield from until(lambda:w.current is not b and not w.current.loading,'new tab')
    yield 660
    shot(w,'tabs')
    w.close_tab()
    yield from until(lambda:w.current is b and w.tabs.get_n_pages()==1,'close tab')
    def reopen():
        assert w.key(None, Gdk.KEY_T, 0, Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK)
    w.edit()
    assert w.mode == 'path' and isinstance(w.get_focus(), Gtk.Editable)
    reopen()
    yield from until(lambda:w.current is not b and not w.current.loading,'reopen with Ctrl+Shift+T')
    restored = w.current
    assert restored.loc.path == HOME/'Pictures' and not w.closed_tabs and not w.mode
    restored.navigate(Location('search',HOME,'Notes.txt'))
    yield from until(lambda:not restored.loading and restored.store.get_n_items()==1,'search before close')
    restored.change_sort('size')
    restored.selection.select_item(0, True)
    restored.navigate(HOME/'Downloads')
    yield from until(lambda:not restored.loading,'navigate before close')
    restored.travel(-1)
    yield from until(lambda:not restored.loading and restored.selected(),'back to prior selection')
    other = w.new_tab(HOME/'Music')
    yield from until(lambda:not other.loading,'third tab')
    w.tabs.close_page(restored.page)
    assert restored.disposed and restored.watch is None
    w.close_tab()
    assert len(w.closed_tabs)==2
    reopen()
    yield from until(lambda:w.current.loc.path==HOME/'Music' and not w.current.loading,'latest tab first')
    reopen()
    yield from until(lambda:w.current.loc.kind=='search' and not w.current.loading,'reopen a search')
    recovered = w.current
    assert w.pages()[1] is recovered and w.pages()[2].loc.path == HOME/'Music'
    assert recovered.sort_key=='size' and recovered.reverse
    assert recovered.selected()[0].name=='Notes.txt' and recovered.loc.query=='Notes.txt'
    assert recovered.back[-1].location.path==HOME/'Pictures'
    recovered.travel(1)
    yield from until(lambda:not recovered.loading and recovered.loc.path==HOME/'Downloads','restored forward history')
    recovered.analyze()
    yield from until(lambda:recovered.scan, 'usage before close')
    recovered.show_usage(True)
    w.close_tab()
    assert recovered.usage is None
    reopen()
    yield from until(lambda:w.current.scan and w.current.largest, 'reopen largest files with fresh scan')
    w.close_tab()
    w.tabs.close_page(w.pages()[1].page)
    yield from until(lambda:w.current is b and w.tabs.get_n_pages()==1,'original tab intact')
    w.disks()
    yield from until(done,'disks again')
    w.set_default_size(714,540)
    yield 480
    shot(w,'narrow')
    b.navigate(x)
    yield from until(done,'back to files')
    w.more()
    yield 320
    shot(w,'menu')
    pop = w.menu_btn.get_last_child()
    assert isinstance(pop, Gtk.Popover)
    restore_button = pop.get_child().get_first_child().get_next_sibling()
    assert restore_button.get_child().get_first_child().get_text()=='Reopen Closed Tab'
    restore_button.emit('clicked')
    yield from until(lambda:w.current is not b and not w.current.loading,'reopen from menu')
    w.close_tab()
    yield from until(lambda:w.current is b,'back after reopen from menu')
    yield 200
    w.set_grid(False)
    yield from until(done,'list again')
    b.change_sort('size')
    yield 220
    shot(w,'narrow-list')
    b.analyze(HOME)
    b.stop()
    assert b.worker is None and b.usage is None
    b.navigate(HOME)
    yield from until(lambda:done() and not b.scan and b.loc.kind=='folder','cancel scan and ignore stale data')
    # Test the largest list size we normally encounter on the desktop.
    big = HOME/'large'
    big.mkdir()
    for i in range(8000):
        (big/f'Test-{i:05}.txt').touch()
    start=time.monotonic()
    b.navigate(big)
    yield from until(lambda:done() and b.store.get_n_items()==8000,'large directory',10)
    print('8k rows, total seconds',round(time.monotonic()-start,3))
    w.set_grid(True)
    yield from until(lambda:done() and b.store.get_n_items()==8000,'large grid',10)
    serial, watch = b.serial, b.watch
    b.open_filter()
    start = time.monotonic()
    for pattern in ('07','079','0791','07910'):
        b.filter_entry.set_text(pattern)
    print('8k rows, four filters in ms',round((time.monotonic()-start)*1000,1),flush=True)
    assert b.store.get_n_items()==1 and b.store.get_item(0).name=='Test-07910.txt'
    b.selection.select_item(0, True)
    b.change_sort('name')
    assert b.store.get_n_items()==1 and b.items.get_n_items()==8000
    b.change_sort('size')
    b.close_filter()
    assert b.serial==serial and b.watch is watch and b.store.get_n_items()==8000
    b.selection.unselect_all()
    b.view.scroll_to(7910,Gtk.ListScrollFlags.FOCUS,None)
    yield 240
    shot(w,'large-grid')
    b.selection.select_all()
    assert not b.closed_tab(0).current.selected
    b.selection.select_item(7910, True)
    offset=b.scroller.get_vadjustment().get_value()
    assert offset > 500
    spare=w.new_tab(HOME/'Music')
    w.tabs.close_page(b.page)
    reopen()
    b=w.current
    yield from until(lambda:not b.loading and b.store.get_n_items()==8000,'restore large directory',10)
    yield from until(lambda:abs(b.scroller.get_vadjustment().get_value()-offset)<2,'restore scroll position')
    assert b.selection.is_selected(7910)
    w.tabs.close_page(spare.page)
    # Verify the system actually opens an existing directory in the same instance.
    external=HOME/'External folder'
    external.mkdir()
    import subprocess
    proc=subprocess.Popen(['/usr/bin/python3','-IB',str(Path(os.environ['APP_ROOT'])/'app.py'),str(external)])
    yield from until(lambda:proc.poll()==0 and w.current.loc.path==external,'second invocation opens correct tab')
    w.close_tab()
    yield from until(lambda:w.current==b,'returns to existing tab')
    b.navigate(x)
    yield from until(done,'return from large directory')
    yield 150
    w.context(b, 63, 52)
    yield 250
    pop=b.scroller.get_last_child()
    assert isinstance(pop,Gtk.Popover) and pop.get_visible()
    assert b.selection.get_selection().get_size()==1
    pop.popdown()
    yield 180
    w.properties()
    yield 220
    assert w.get_visible_dialog()
    w.get_visible_dialog().force_close()
    yield 250
    w.ask_name('touch')
    yield 220
    before=(x/'changed.txt').read_bytes()
    respond('changed.txt')
    yield from until(lambda:done() and w.get_visible_dialog() and w.get_visible_dialog().get_heading()=='Operation stopped',
                     'duplicate refused with visible error')
    assert (x/'changed.txt').read_bytes()==before
    w.get_visible_dialog().force_close()
    yield 250
    b.navigate(HOME)
    yield from until(done,'return home')
    w.toggle_hidden()
    b.analyze()
    yield from until(lambda:b.scan,'scan before leaving tab')
    Gtk.Settings.get_default().set_property('gtk-enable-animations',False)
    def key(keyval,flags=Gdk.ModifierType.CONTROL_MASK):
        assert w.key(None,keyval,0,flags)
    key(Gdk.KEY_l)
    w.entry.set_text(str(HOME))
    w.entry.emit('activate')
    yield from until(lambda:done() and b.loc.path==HOME,'Ctrl+L with reduced motion')
    key(Gdk.KEY_f)
    w.entry.set_text('Notes.txt')
    w.entry.emit('activate')
    yield from until(lambda:done() and b.store.get_n_items()==1,'Ctrl+F with reduced motion')
    # Use a disposable local viewer for testing external application activation.
    from gi.repository import GioUnix
    assert Gio.AppInfo.get_default_for_type('text/plain',False).get_id()=='test-matrix-viewer.desktop'
    print('viewer',b.store.get_item(0).uri,flush=True)
    b.view.emit('activate',0)
    yield 360
    print('toasts',w.last_toast.get_title() if w.last_toast else 'none',flush=True)
    yield from until(lambda:(run/'viewer-result').exists(),'external text viewer launched')
    assert Path((run/'viewer-result').read_text())==HOME/'Notes.txt'
    # Walk through the compact path menu and the two actionable empty states.
    deep = HOME/'Music'/'Albums'/'Drafts'/'Mixes'
    deep.mkdir(parents=True)
    b.navigate(deep)
    yield from until(lambda:done() and b.loc.path==deep,'deep folder')
    yield 120
    page=b.scroller.get_child()
    if isinstance(page,Gtk.Viewport):
        page=page.get_child()
    page.get_child().emit('clicked')
    yield from until(lambda:w.get_visible_dialog() is not None,'empty folder action')
    w.get_visible_dialog().force_close()
    yield 100
    overflow=w.crumbs.get_first_child()
    overflow.emit('clicked')
    yield 100
    menu=overflow.get_last_child()
    assert isinstance(menu,Gtk.Popover)
    items=menu.get_child().get_child()
    if isinstance(items,Gtk.Viewport):
        items=items.get_child()
    items.get_first_child().emit('clicked')
    yield from until(lambda:done() and b.loc.path==deep.parent.parent,'jump to hidden ancestor')
    b.navigate(Location('search',deep,'absent-mix'))
    yield from until(done,'empty search')
    page=b.scroller.get_child()
    if isinstance(page,Gtk.Viewport):
        page=page.get_child()
    page.get_child().emit('clicked')
    assert w.mode=='search' and w.entry.get_text()=='absent-mix'
    w.close()
    print('FILE-QA PASS',flush=True)

def start(*_):
    seq=suite()
    def tick():
        try:
            GLib.timeout_add(next(seq),tick)
        except StopIteration:
            app.quit()
        except Exception:
            traceback.print_exc()
            app.quit()
        return False
    GLib.idle_add(tick)
app=Application()
app.connect_after('activate',start)
app.run(['matrix-files'])
