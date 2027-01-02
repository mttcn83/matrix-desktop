import GObject from 'gi://GObject';
import {appGrid,led} from './display.js';
import {Logos} from './logos.js';
import {Glyph} from './glyph.js';
import Meta from 'gi://Meta';
import {Launcher} from './launcher.js';
import {installOverviewChord} from './overviewChord.js';
import {installGuard} from './guard.js';
import {Feedback} from './feedback.js';
import {Island} from './island.js';
import {installPanelSize} from './panelSize.js';
import {ClockPlacement, matrixClock} from './matrix.js';
import Gio from 'gi://Gio';
import {Player} from './player.js';
import {installSettingsButton} from './settingsButton.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import {appTitle, canCoverDock, DockApps} from './dock.js';
import {DockVisibility} from './dockVisibility.js';
import St from 'gi://St';
import Shell from 'gi://Shell';
import GLib from 'gi://GLib';
import Clutter from 'gi://Clutter';

const center = Clutter.ActorAlign.CENTER;
export default class Tubes extends Extension {
    enable() {
        this.config = this.getSettings();
        this.signals = [];
        const listen = (obj, signal, callback) =>
            this.signals.push([obj, obj.connect(signal, callback)]);
        this.preferences = new Gio.Settings({schema_id:'org.gnome.desktop.interface'});
        this.logos = new Logos(this,listen);
        this.apps = Shell.AppSystem.get_default();
        this.dockApps = new DockApps(this.config,this.apps,Shell.AppUsage.get_default());
        this.launcher = new Launcher(this);
        this.groups = [Main.panel._leftBox, Main.panel._centerBox, Main.panel._rightBox];
        for (const group of this.groups)
            group.add_style_class_name('alpine-group');

        this.activities = Main.panel.statusArea.activities;
        this.wasVisible = this.activities.visible;
        this.activities.hide();
        this.launch = new St.Button({style_class:'peak-launch',accessible_name:'Search applications and windows',
            can_focus:true, child:new St.Icon({gicon:new Gio.FileIcon({
                file:this.dir.get_child('summit.svg')}),icon_size:21})});
        this.launch.connect('clicked',()=>this.toggleLauncher());
        this.groups[0].insert_child_at_index(this.launch,0);
        this.rail = new St.BoxLayout({style_class:'peak-rail'});
        this.groups[0].insert_child_at_index(this.rail,1);
        const manager = global.workspace_manager;
        listen(manager,'active-workspace-changed',()=>this.workspaces());
        listen(manager,'notify::n-workspaces',()=>this.workspaces());
        this.workspaces();
        this.nativeClock = Main.panel.statusArea.dateMenu._clockDisplay;
        this.panelTime = new St.BoxLayout({style_class:'ridge-clock',y_align:center});
        this.phase = led('night',20,true);
        this.satellite = new St.Button({child:led('timer',19),style_class:'matrix-side',visible:false,
            y_align:center,can_focus:true,accessible_name:'Switch activity'});
        this.groups[1].add_child(this.satellite);
        this.satellite.connect('clicked',()=>{
            this.drawer.select(this.secondary);
            if (this.drawer.opened && !this.drawer.pinned) this.drawer.togglePin();
        });
        this.time = new St.Label({style_class:'ridge-time',y_align:center});
        this.calendar = new St.Label({style_class:'ridge-calendar',y_align:center});
        for (const part of [this.phase,this.time,this.calendar]) this.panelTime.add_child(part);
        this.nativeClock.get_parent().insert_child_above(this.panelTime,this.nativeClock);
        this.nativeClock.hide();
        listen(this.nativeClock,'notify::text',()=>this.tick());
        listen(this.preferences,'changed::clock-format',()=>this.tick());

        this.desktopClock = new St.BoxLayout({style_class:'matrix-widget'});
        this.glyph = new Glyph();
        this.glyph.actor.y_align = center;
        this.glyph.actor.connect('button-press-event',(_,event)=>{
            if (event.get_button()===2) {
                this.glyph.visit();
                return true;
            }
            if (event.get_button()!==1) return false;
            this.glyph.cycle();
            return true;
        });
        this.desktopClock.add_child(this.glyph.actor);
        const digits = new St.BoxLayout({orientation:Clutter.Orientation.VERTICAL,y_align:center});
        this.matrix = matrixClock();
        this.caption = new St.Label({style_class:'matrix-date', x_align:center});
        digits.add_child(this.matrix);
        digits.add_child(this.caption);
        this.desktopClock.add_child(digits);
        Main.layoutManager._backgroundGroup.add_child(this.desktopClock);
        this.placement = new ClockPlacement(this.desktopClock,this.matrix,this.config,this.glyph.actor,listen);
        this.player = new Player();
        this.island = this.groups[1];
        this.island.add_style_class_name('matrix-center');
        this.primaryPill=this.nativeClock.get_parent();
        this.primaryPill.add_style_class_name('matrix-primary');
        this.restorePanelSize=installPanelSize(this,Main.panel,St.ThemeContext.get_for_stage(global.stage),listen);
        this.oldPillOpacity=this.primaryPill.opacity;
        this.oldPanelX=this.island.translation_x;
        // GNOME normally centres *all* the children, including the inbox.
        // Align the main pill using actual allocations. The translated group
        // keeps the satellite's hit target and the animated panel together.
        const align=()=>{
            if (!this.primaryPill.width || !Main.panel.width) return;
            let x=0;
            for (let a=this.primaryPill;a!==Main.panel;a=a.get_parent()) {
                if (!a) return;
                x+=a.x;
            }
            this.island.translation_x=Math.round((Main.panel.width-this.primaryPill.width)/2)-x;
            this.drawer?.syncTarget();
        };
        for (const actor of [Main.panel,this.island,this.primaryPill])
            listen(actor,'notify::allocation',align);
        this.oldHover = this.island.track_hover;
        this.oldReactive = this.island.reactive;
        this.island.reactive = true;
        this.island.track_hover = true;
        this.installEdge(listen);
        this.feedback = new Feedback(this,listen);
        this.stopGuard = installGuard(this.config,listen,Main.notifyError);
        this.drawer = new Island(this,listen);
        listen(this.drawer.target,'enter-event',(_,event)=>{
            this.anchorEdge(...event.get_coords());
            return Clutter.EVENT_PROPAGATE;
        });
        // Intercept presses before PanelMenu.Button can toggle GNOME's date
        // menu. The detached activity keeps its own click handler.
        const pressIsland=(_,event)=>{
            const type=event.type();
            const touch=type===Clutter.EventType.TOUCH_BEGIN;
            if (!touch && type!==Clutter.EventType.BUTTON_PRESS &&
                type!==Clutter.EventType.BUTTON_RELEASE) return Clutter.EVENT_PROPAGATE;
            const target=global.stage.get_event_actor(event);
            if (target && this.satellite.contains(target)) return Clutter.EVENT_PROPAGATE;
            if (type===Clutter.EventType.BUTTON_RELEASE) return Clutter.EVENT_STOP;
            const button=touch ? 1 : event.get_button();
            if (button===1) {
                this.drawer.cancel('hover');
                this.drawer.open();
            } else if (button===2 && this.player.actor.visible && this.player.toggle.reactive) {
                this.player.toggle.perform();
            } else if (button===3) this.drawer.calendar();
            return Clutter.EVENT_STOP;
        };
        listen(this.island,'captured-event',pressIsland);
        listen(this.drawer.target,'captured-event',pressIsland);
        // Mutter emits overlay-key only for a standalone Super tap. Leave
        // accelerators, including Super+Tab and workspace chords, to Mutter.
        this.sticky=new Gio.Settings({schema_id:'org.gnome.desktop.a11y.keyboard'});
        // Mutter can still emit seat events after Shell starts disposing JS.
        // Logout does not always call disable() before the last event.
        listen(global,'shutdown',()=>{
            this.panelStopping=true;
            this.releaseEdge();
            this.composePanel(false);
            this.removeOverviewChord?.();
            this.removeOverviewChord=null;
        });
        const original=GObject.signal_handler_find(global.display,{signalId:'overlay-key'});
        if (original) {
            // In Overview mode GNOME owns the tap, including its double-tap
            // behavior. Only balance blocks created by this extension.
            let blocked=false;
            const useLauncher=enabled=>{
                if (blocked===enabled || !GObject.signal_handler_is_connected(global.display,original)) return;
                if (enabled) GObject.signal_handler_block(global.display,original);
                else GObject.signal_handler_unblock(global.display,original);
                blocked=enabled;
            };
            const syncOverlay=()=>useLauncher(!this.config.get_boolean('super-opens-overview'));
            this.restoreOverlay=()=>useLauncher(false);
            listen(this.config,'changed::super-opens-overview',syncOverlay);
            syncOverlay();
            listen(global.display,'overlay-key',()=>{
                if (!blocked) return;
                if (this.sticky.get_boolean('stickykeys-enable') || Main.sessionMode.isLocked) return;
                if (Main.overview.visibleTarget) Main.overview.hide();
                else if (Main.actionMode===Shell.ActionMode.NORMAL || this.launcher.isOpen)
                    this.toggleLauncher();
            });
        }
        this.bindings = new Set();
        const bind = (key,fn)=>{
            const action = Main.wm.addKeybinding(key,this.config,Meta.KeyBindingFlags.IGNORE_AUTOREPEAT,
                Shell.ActionMode.NORMAL,fn);
            if (action !== Meta.KeyBindingAction.NONE) this.bindings.add(key);
            else console.warn('Matrix shortcut unavailable: '+key);
        };
        this.removeOverviewChord=installOverviewChord(this.config,this.sticky,()=>this.openOverview());
        bind('tubes-overview',()=>this.openOverview());
        bind('tubes-launcher',()=>this.toggleLauncher());
        bind('tubes-monitor',()=>{
            const d=this.drawer;
            if (d.opened && (d.nextPage ?? d.currentPage())==='monitor') {
                d.close();
                return;
            }
            d.lyrics.temporaryPin=false;
            d.select('monitor');
            if (d.opened && !d.pinned) d.togglePin();
        });
        const toggleLyrics=()=>{
            if (!this.drawer.lyricsEnabled) return;
            if (this.drawer.lyrics.root.visible) this.drawer.close();
            else if (this.player.selected) this.drawer.lyrics.enter();
            else Main.notify('Lyrics','Start playing a song first.');
        };
        const syncLyrics=()=>{
            const enabled=this.config.get_boolean('lyrics-enabled');
            this.drawer.setLyricsEnabled(enabled);
            // Release the accelerator to other apps when the reader is off.
            const key='tubes-lyrics';
            if (enabled && !this.bindings.has(key)) bind(key,toggleLyrics);
            else if (!enabled && this.bindings.delete(key)) Main.wm.removeKeybinding(key);
        };
        listen(this.config,'changed::lyrics-enabled',syncLyrics);
        syncLyrics();
        bind('tubes-island',()=>{
            if (this.drawer.opened) this.drawer.close();
            else {
                this.drawer.open();
                if (this.drawer.opened) this.drawer.togglePin();
            }
        });
        listen(Main.overview,'showing',()=>{
            this.drawer.close(false,true);
            this.launcher.close();
            this.updateCenter();
        });
        listen(Main.layoutManager,'monitors-changed',()=>{
            this.releaseEdge();
            this.drawer.close(true);
        });
        listen(global.display,'in-fullscreen-changed',()=>{
            // Mutter sends this for every monitor, including secondary video.
            if (Main.layoutManager.primaryMonitor?.inFullscreen) this.drawer.close(true);
            this.syncVisibility();
        });
        this.tick();

        this.tip = new St.Label({style_class:'tube-tip',visible:false,opacity:0});
        Main.layoutManager.addChrome(this.tip);
        this.dock = new St.BoxLayout({style_class:'alpine-dock',reactive:true,track_hover:true});
        // Display restacks can still arrive in GNOME's shutdown main loop
        // after the stage and the entire panel have been destroyed.
        this.dock.connect('destroy',()=>{this.dock=null;});
        Main.layoutManager.addChrome(this.dock, {affectsStruts:false,trackFullscreen:false});
        listen(this.dock,'notify::visible',()=>{if (!this.dock.visible) this.hideTip(true);});
        this.dockMenus = new PopupMenu.PopupMenuManager(this.dock);
        this.dockVisibility = new DockVisibility(this,listen);
        const rank=()=>this.queueDock();
        listen(this.apps,'app-state-changed',rank);
        listen(this.apps,'installed-changed',rank);
        listen(global.display,'notify::focus-window',rank);
        listen(this.dockApps.privacy,'changed::remember-app-usage',()=>this.queueDock(true));
        for (const key of ['dock-pins','dock-excluded'])
            listen(this.config,'changed::'+key,()=>this.queueDock(true));
        listen(this.dock,'notify::allocation',this.dockVisibility.recheck);
        listen(this.dock,'notify::hover',()=>{
            if (!this.dock.hover && this.dockPending) this.queueDock();
        });
        listen(global.stage,'notify::key-focus',()=>{
            if (this.dockPending) this.queueDock();
        });
        listen(Main.layoutManager,'monitors-changed',()=>this.populate());
        const sync = ()=>{this.updateCenter();this.syncVisibility();};
        for (const signal of ['showing','hiding','hidden']) listen(Main.overview,signal,sync);
        listen(manager,'active-workspace-changed',sync);
        listen(global.display,'restacked',sync);
        listen(global.display,'notify::focus-window',sync);
        for (const signal of ['map','destroy','minimize','unminimize'])
            listen(global.window_manager,signal,sync);
        this.populate();
        this.installDesktopIcons(listen);
        this.removeSettings=installSettingsButton(this);
        // Network and Bluetooth imports can finish after startup-complete.
        // Watch for the system row itself so the first menu has both buttons.
        const quick=Main.panel.statusArea.quickSettings;
        if (!this.removeSettings && quick?._indicators)
            listen(quick._indicators,'child-added',(_box,indicator)=>{
                if (indicator===quick._system && !this.removeSettings)
                    this.removeSettings=installSettingsButton(this);
            });
    }

    installDesktopIcons(listen) {
        // Ubuntu's Desktop Icons NG accepts margins independently of the
        // workspace. Keep desktop files clear without shrinking app windows.
        const area=()=>Main.extensionManager.lookup('ding@rastersoft.com')
            ?.stateObj?.DesktopIconsUsableArea;
        const layout=Main.layoutManager;
        const sync=()=>{
            const icons=area(), m=layout.primaryMonitor;
            if (!icons?.setMarginsForExtension || !m || !this.dock) return;
            const top=Math.ceil(this.box.height);
            const bottom=this.config.get_boolean('dock-enabled') ?
                Math.max(0,Math.ceil(m.y+m.height-this.dock.y)) : 0;
            icons.setMarginsForExtension(this.uuid,{[m.index]:{top,bottom,left:0,right:0}});
        };
        const update=()=>{
            // DING's transparent desktop window receives clicks across the
            // whole background. Put the clock just above it, below Shell UI.
            const clock=this.desktopClock;
            if (!clock?.get_stage() || global.window_group.get_parent()!==Main.uiGroup) return;
            const active=!!area();
            if (active && clock.get_parent()===layout._backgroundGroup) {
                layout._backgroundGroup.remove_child(clock);
                layout.addChrome(clock,{affectsStruts:false});
                Main.uiGroup.set_child_above_sibling(clock,global.window_group);
            } else if (!active && clock.get_parent()===Main.uiGroup) {
                layout.removeChrome(clock);
                layout._backgroundGroup.add_child(clock);
                this.glyph.actor.reactive=clock.reactive=true;
            }
            sync();
        };
        // Disabling any earlier extension can reload DING without a signal
        // for DING itself. Recheck its current instance on each state change.
        listen(Main.extensionManager,'extension-state-changed',update);
        listen(layout,'monitors-changed',sync);
        listen(this.box,'notify::height',sync);
        listen(this.dock,'notify::y',sync);
        listen(this.config,'changed::dock-enabled',sync);
        update();
        this.removeIconMargins=()=>area()?.setMarginsForExtension?.(this.uuid,null);
    }

    syncVisibility() {
        const monitor = Main.layoutManager.primaryMonitor;
        if (!monitor || !this.dock?.get_stage()) return;
        const windows = global.workspace_manager.get_active_workspace().list_windows();
        const occupied = monitor.inFullscreen || windows
            .some(win=>win.get_monitor()===monitor.index && !win.skip_taskbar &&
                !win.minimized && win.showing_on_its_workspace());
        const overlap = windows.some(win=>{
            if (win.skip_taskbar || win.minimized || !win.showing_on_its_workspace()) return false;
            const r = win.get_frame_rect();
            return r.x < monitor.x + monitor.width && r.x+r.width > monitor.x &&
                r.y < monitor.y + this.box.height && r.y+r.height > monitor.y;
        });
        if (this.overlap !== overlap) {
            this.overlap = overlap;
            for (const box of [this.groups[0],this.groups[2]]) {
                if (overlap) box.add_style_class_name('over-app');
                else box.remove_style_class_name('over-app');
            }
        }
        this.slide();
        this.occupied=occupied;
        this.showDesktop(!this.launcher.isOpen,windows);
        this.compact();
    }

    showDesktop(available,windows=null) {
        if (!this.dock) return;
        this.dockVisibility?.sync(windows);
        const item=this.desktopClock;
        const on=available && !this.occupied && !Main.overview.visibleTarget && this.clockRoom;
        if (item.matrixShown===on) return;
        const first=item.matrixShown===undefined;
        item.matrixShown=on;
        const scale=St.ThemeContext.get_for_stage(global.stage).scale_factor;
        // Release input immediately while fading over a new window.
        if (item.get_parent()===Main.uiGroup)
            this.glyph.actor.reactive=item.reactive=on;
        this.glyph.covered=!on;
        this.glyph.motion();
        if (on) item.show();
        item.ease({opacity:on ? 255 : 0,translation_y:on ? 0 : -10*scale,
            duration:first ? 0 : on ? 350 : 174,
            mode:on ? Clutter.AnimationMode.EASE_OUT_CUBIC : Clutter.AnimationMode.EASE_IN_QUAD,
            onComplete:()=>{if (!item.matrixShown) item.hide();}});
    }

    openOverview() {
        if (Main.sessionMode.isLocked) return;
        this.drawer.close(false,true);
        if (this.launcher.isOpen) this.launcher.close();
        Main.overview.show();
    }

    toggleLauncher() {
        this.drawer.close(false,true);
        if (Main.overview.visibleTarget) Main.overview.hide();
        this.launcher.toggle();
    }

    syncPanelMotion() {
        this.drawer?.syncTarget();
        // Auto-hide translates the native panel offscreen but keeps it mapped.
        const active=!this.centerHidden && !this.target && !this.drawer?.opened;
        this.phase.setActive(active);
        this.satellite.child.setActive(active);
    }

    updateCenter() {
        const hide=!!((this.feedback?.coversIsland && !this.feedback?.banner?.returning) ||
            Main.overview.visibleTarget);
        if (hide===this.centerHidden) return;
        this.centerHidden=hide;
        this.syncPanelMotion();
        if (!hide) this.island.show();
        this.island.ease({opacity:hide?0:255,duration:hide?130:230,
            translation_y:hide && Main.overview.visibleTarget ? -15 : 0,
            mode:Clutter.AnimationMode.EASE_OUT_CUBIC,
            onComplete:()=>{
                // A transparent actor would still take clicks meant for Search.
                if (this.centerHidden && Main.overview.visibleTarget) this.island.hide();
            }});
    }

    compact() {
        if (!this.drawer) return;
        const p = this.player;
        const timing = this.drawer.remaining>0;
        const desk = !this.occupied && this.clockRoom;
        this.glyph.sync({night:this.night,playing:p.playing,media:p.actor.visible,
            count:this.feedback.count,remaining:this.drawer.remaining,quiet:this.feedback.quiet,
            total:this.config.get_int('timer-minutes')*60,paused:timing && !this.drawer.deadline});
        const track = desk && p.actor.visible && !timing;
        const idle = desk && !track && !timing;
        const inbox = idle && this.feedback.count > 0 && !this.feedback.quiet;
        this.time.visible = timing || !desk;
        this.time.text = timing ? this.drawer.timerText.text : this.timeText ?? '';
        this.secondary = timing && p.actor.visible ? 'media' :
            !inbox && this.feedback.count && !this.feedback.quiet ? 'inbox' : null;
        const secondary = !!this.secondary && this.showDate;
        if (secondary && !this.satellite.visible) {
            this.satellite.set_pivot_point(0,.5);
            this.satellite.set_scale(.64,.64);
            this.satellite.ease({scale_x:1,scale_y:1,duration:305,mode:Clutter.AnimationMode.EASE_OUT_CUBIC});
        }
        this.satellite.visible=secondary;
        this.satellite.accessible_name=this.secondary==='media'?'Show media player':'Show inbox';
        this.satellite.child.setSymbol(this.secondary==='media'?(p.playing?'wave':'pause'):'mail',true);
        this.calendar.visible = desk || this.showDate;
        const summary = timing ? (this.drawer.deadline ? 'FOCUS' : 'PAUSED') :
            track ? p.title.text || p.sourceName :
            inbox ? 'INBOX '+this.feedback.count :
            idle && this.feedback.quiet ? 'DO NOT DISTURB' :
            this.dateText ?? '';
        if (this.calendar.text!==summary) {
            this.calendar.text = summary;
            if (this.calendar.mapped && !this.centerHidden) {
                this.calendar.translation_y=6;
                this.calendar.opacity=80;
                this.calendar.ease({translation_y:0,opacity:255,duration:220,mode:Clutter.AnimationMode.EASE_OUT_CUBIC});
            }
        }
        if (track) this.calendar.add_style_class_name('track');
        else this.calendar.remove_style_class_name('track');
        this.phase.setSymbol(timing ? 'timer' : this.feedback.quiet ? 'quiet' : inbox ? 'mail' :
            p.actor.visible ? (p.playing?'wave':'pause') : 'night',true);
    }

    installEdge(listen) {
        const layout = Main.layoutManager;
        this.panelStopping=false;
        this.box = layout.panelBox;
        // Remove the reserved top strip so maximized apps can reach the edge.
        this.edge = new St.Widget({reactive:true,track_hover:true});
        this.edge.connect('destroy',()=>{
            this.edge=null;
            this.composePanel(false);
        });
        layout.addChrome(this.edge,{affectsStruts:false});
        layout.untrackChrome(this.box);
        layout.trackChrome(this.box,{affectsStruts:false,trackFullscreen:true});
        // Both modes share the same overlay. Moving only the panel leaves
        // maximized windows and the workspace's usable rectangle untouched.
        this.hideMaximized=this.config.get_boolean('island-hide-maximized');
        this.fullRedraw=this.config.get_boolean('island-full-redraw');
        listen(this.config,'changed::island-full-redraw',()=>{
            this.fullRedraw=this.config.get_boolean('island-full-redraw');
            this.slide();
        });
        listen(this.config,'changed::island-hide-maximized',()=>{
            this.hideMaximized=this.config.get_boolean('island-hide-maximized');
            this.slide();
        });
        this.windows = new Map();
        this.menus = new Set();
        for (const item of Object.values(Main.panel.statusArea)) {
            const menu = item.menu;
            if (!menu?.connect) continue;
            listen(menu,'open-state-changed',(_,open)=>{
                if (open) { this.menus.add(menu); this.drawer?.close(false,true); }
                else { this.menus.delete(menu); this.syncReveal(); }
                this.slide();
            });
        }
        listen(this.box,'notify::height',()=>this.syncVisibility());
        listen(global.stage,'notify::key-focus',()=>this.slide());
        const enter=(_,event)=>{
            this.anchorEdge(...event.get_coords());
            this.holdPanel();
            this.slide();
            return Clutter.EVENT_PROPAGATE;
        };
        listen(this.edge,'enter-event',enter);
        listen(Main.panel,'enter-event',enter);
        listen(Main.panel,'leave-event',()=>{
            this.checkLeave();
            return Clutter.EVENT_PROPAGATE;
        });
        // A single resize can emit position, size and maximize changes.
        // Check both edges once per frame against the settled geometry.
        const geometryChanged = () => {
            if (this.geometryLater || this.panelStopping) return;
            this.geometryLater = global.compositor.get_laters().add(Meta.LaterType.BEFORE_REDRAW, () => {
                this.geometryLater = 0;
                this.syncVisibility();
                return GLib.SOURCE_REMOVE;
            });
        };
        const watch = win=>{
            if (this.windows.has(win) || !canCoverDock(win)) return;
            const ids = ['position-changed','size-changed','notify::minimized',
                'notify::maximized-horizontally','notify::maximized-vertically'].map(signal=>
                win.connect(signal,geometryChanged));
            ids.push(win.connect('unmanaged',()=>{
                this.windows.delete(win);
                this.syncVisibility();
            }));
            this.windows.set(win,ids);
        };
        for (const actor of global.get_window_actors()) watch(actor.meta_window);
        listen(global.display,'window-created',(_,win)=>watch(win));
    }

    // The trigger disappears when the panel takes over. Its synthetic leave
    // and subsequent repicks are not pointer movement. Keep the physical
    // edge anchored until the seat reports movement away from the strip.
    anchorEdge(x,y) {
        const m=Main.layoutManager.primaryMonitor;
        if (!m || m.inFullscreen || !this.edge || x<m.x || x>=m.x+m.width ||
            y<m.y || y>=m.y+this.edge.height) return false;
        this.edgeX=x;
        if (!this.edgeMotion) {
            this.edgeTracker=global.backend.get_cursor_tracker();
            this.edgeMotion=this.edgeTracker.connect('position-invalidated',()=>{
                const [px,py]=global.get_pointer();
                if (this.anchorEdge(px,py)) return;
                this.releaseEdge();
                this.checkLeave();
                this.drawer?.maybeClose();
            });
        }
        return true;
    }

    releaseEdge() {
        if (this.edgeMotion) this.edgeTracker.disconnect(this.edgeMotion);
        this.edgeMotion=0;
        this.edgeTracker=this.edgeX=null;
    }

    holdPanel() {
        if (this.leaveId) GLib.Source.remove(this.leaveId);
        this.leaveId=0;
        this.revealed=true;
    }

    checkLeave() {
        if (this.leaveId || !this.revealed) return;
        this.leaveId = GLib.timeout_add(GLib.PRIORITY_DEFAULT,160,()=>{
            this.leaveId = 0;
            this.syncReveal();
            this.slide();
            return GLib.SOURCE_REMOVE;
        });
    }

    pointerInPanel(height) {
        if (this.edgeX!=null) return true;
        const m=Main.layoutManager.primaryMonitor;
        const [x,y]=global.get_pointer();
        return m && x>=m.x && x<m.x+m.width && y>=m.y && y<m.y+height;
    }

    syncReveal() {
        // A menu or the drawer can take the panel's enter/leave events.
        // Rebuild the hold in both directions when that surface goes away.
        if (this.pointerInPanel(this.box.height)) this.holdPanel();
        else this.revealed=false;
    }

    // Shell holds compositing during ease(), then drops that hold as soon as
    // the animation stops. Keep our own, like the volume OSD, for the whole
    // time we're showing controls over a window, including a paused player.
    composePanel(active, source='panel') {
        // An island close must not release a dock or screenshot that is
        // still on screen. A single hold also balances nested transitions.
        this.overlayHolds ??= new Set();
        if (this.panelStopping || !this.edge) this.overlayHolds.clear();
        else if (active) this.overlayHolds.add(source);
        else this.overlayHolds.delete(source);
        active = this.overlayHolds.size > 0;
        // Some displays keep presenting old pixels even though the stage
        // capture contains the panel. Release the flag when controls hide.
        // This changes damage handling, never schedules a continuous repaint.
        const full=Clutter.DrawDebugFlag.DISABLE_CLIPPED_REDRAWS;
        if (active && this.fullRedraw) {
            if (!this.ownsFullRedraw && !(Clutter.get_debug_flags()[1] & full)) {
                Clutter.add_debug_flags(0,full,0);
                this.ownsFullRedraw=true;
            }
        } else if (this.ownsFullRedraw) {
            Clutter.remove_debug_flags(0,full,0);
            this.ownsFullRedraw=false;
        }
        if (active === !!this.panelCompositor) return;
        if (active) {
            const compositor=global.compositor;
            compositor.disable_unredirect();
            this.panelCompositor=compositor;
        } else {
            this.panelCompositor.enable_unredirect();
            this.panelCompositor=null;
        }
        if (!this.panelStopping && this.edge)
            global.stage.queue_redraw();
    }

    slide() {
        if (!this.edge || this.panelStopping) return;
        const focus = global.stage.get_key_focus();
        const fullscreen=Main.layoutManager.primaryMonitor?.inFullscreen;
        // Never start a hide underneath a stationary pointer. While hidden,
        // only the thin trigger belongs to us, not the app's title bar.
        if (fullscreen) {
            this.releaseEdge();
            this.revealed=false;
        } else if (this.hideMaximized && this.overlap &&
            this.pointerInPanel(this.target===0 ? this.box.height : this.edge.height))
            this.holdPanel();
        const hide = !Main.overview.visibleTarget && (fullscreen ||
            (this.hideMaximized && this.overlap && !this.revealed && !this.drawer?.opened &&
                !this.drawer?.surface.visible &&
                !this.menus.size && !(focus && this.box.contains(focus))));
        const target = hide ? -this.box.height : 0;
        this.composePanel(!!(this.overlap && !hide && !fullscreen && !Main.overview.visibleTarget &&
            (this.hideMaximized || this.revealed || this.drawer?.opened || this.drawer?.surface.visible)));
        this.edge.visible = !!hide && !fullscreen;
        if (this.target === target) {
            this.drawer?.syncTarget();
            return;
        }
        // Keep an already hidden panel flush with the edge when resizing.
        const resizedHidden=hide && this.target<0;
        this.target = target;
        this.syncPanelMotion();
        if (resizedHidden) {
            this.box.remove_transition('translation-y');
            this.box.translation_y=target;
            return;
        }
        const distance=Math.min(1,Math.abs(this.box.translation_y-target)/Math.max(1,this.box.height));
        this.box.ease({translation_y:target,duration:Math.round((hide?165:170)*Math.sqrt(distance)),
            mode:hide?Clutter.AnimationMode.EASE_IN_OUT_CUBIC:Clutter.AnimationMode.EASE_OUT_CUBIC});
        if (this.revealed) this.checkLeave();
    }

    removeEdge() {
        if (this.geometryLater) global.compositor.get_laters().remove(this.geometryLater);
        this.geometryLater = 0;
        this.releaseEdge();
        this.composePanel(false);
        if (this.leaveId) GLib.Source.remove(this.leaveId);
        this.leaveId = 0;

        this.target = null;
        this.revealed = false;
        for (const [win,ids] of this.windows) for (const id of ids) win.disconnect(id);
        this.windows.clear();
        this.menus.clear();
        const layout = Main.layoutManager;
        layout.removeChrome(this.edge);
        this.edge.destroy();
        this.box.remove_transition('translation-y');
        this.box.translation_y = 0;
        layout.untrackChrome(this.box);
        layout.trackChrome(this.box,{affectsStruts:true,trackFullscreen:true});
        this.box = this.edge = null;
        this.overlap = this.wide = false;
    }

    workspaces() {
        const manager = global.workspace_manager;
        const active = manager.get_active_workspace_index();
        const start = Math.max(0,Math.min(active-1,manager.n_workspaces-3));
        const count = Math.min(3,manager.n_workspaces);
        const slots = this.rail.get_children();
        // Preserve hit targets and keyboard focus. A fast reversal continues
        // from the current dot size instead of rebuilding the row.
        for (const extra of slots.slice(count)) extra.destroy();
        for (let k=0;k<count;k++) {
            let button=slots[k];
            if (!button) {
                const dot=new St.Widget({style_class:'ridge-dot',x_align:center,y_align:center});
                dot.set_pivot_point(.5,.5);
                button=new St.Button({child:dot,can_focus:true,style_class:'peak-workspace'});
                button.connect('clicked',()=>{
                    const i=button.workspaceIndex;
                    if (i===manager.get_active_workspace_index()) {
                        if (Main.overview.visibleTarget) Main.overview.hide();
                        else this.openOverview();
                    } else manager.get_workspace_by_index(i)?.activate(global.get_current_time());
                });
                this.rail.add_child(button);
            }
            const i=button.workspaceIndex=start+k;
            const selected=i===active;
            button.accessible_name='Workspace '+(i+1)+(selected?', show overview':'');
            if (button.selectedSlot===selected) continue;
            button.selectedSlot=selected;
            if (selected) button.add_style_class_name('peak-selected');
            else button.remove_style_class_name('peak-selected');
            const scale=selected ? 1 : 7/11;
            button.child.ease({scale_x:scale,scale_y:scale,duration:slots[k] ? 215 : 0,
                mode:Clutter.AnimationMode.EASE_OUT_CUBIC});
        }
    }

    tick() {
        // Reuse the native clock's notifications, including resume.
        this.placement.calendarTick();
        const now = GLib.DateTime.new_now_local();
        const hour12 = this.preferences.get_string('clock-format')==='12h';
        const hour = now.get_hour();
        const time = now.format(hour12?'%l:%M':'%H:%M').trim();
        this.matrix.showTime(time);
        this.placement.date = now.format('%a   %d   %b').toUpperCase();
        this.placement.hint();
        this.timeText = time + (hour12 ? now.format(' %p') : '');
        this.night = hour<6 || hour>=18;
        this.dayIcon = this.night ? 'weather-clear-night-symbolic':'weather-clear-symbolic';
        this.dateText = now.format('%a %d %b').toUpperCase();
        this.compact();
        this.drawer?.refresh();
    }

    hideTip(immediate=false) {
        // A popup takes the pointer grab before the button receives leave.
        // Put the entire group back even when a menu or launcher took over.
        if (this.tipOwner) this.liftDock(-1);
        this.tipOwner=null;
        this.tip.remove_all_transitions();
        if (immediate) {
            this.tip.opacity=0;
            this.tip.hide();
        } else if (this.tip.visible) {
            this.tip.ease({opacity:0,translation_y:4,duration:125,
                mode:Clutter.AnimationMode.EASE_OUT_QUAD,
                onComplete:()=>{if (!this.tipOwner) this.tip.hide();}});
        }
    }

    liftDock(index) {
        const scale=St.ThemeContext.get_for_stage(global.stage).scale_factor;
        // Keep hit targets still. Move whole discs, never magnify the grid
        // inside its border. Neighbouring discs lift by a smaller amount.
        this.discs.forEach((item,i)=>{
            const lift=index<0 ? 0 : i===index ? 6 : Math.abs(index-i)===1 ? 1 : 0;
            item.child.ease({translation_y:-lift*scale,duration:lift?195:240,
                mode:Clutter.AnimationMode.EASE_OUT_CUBIC});
        });
    }

    dockHover(btn,name) {
        if (!btn.hover || !this.dock.matrixShown || this.dockMenu?.isOpen) {
            if (this.tipOwner===btn) this.hideTip();
            return;
        }
        const scale=St.ThemeContext.get_for_stage(global.stage).scale_factor;
        const m=Main.layoutManager.primaryMonitor;
        if (!m) return;
        this.liftDock(this.discs.indexOf(btn));
        this.tipOwner=btn;
        const follow=this.tip.visible && this.tip.opacity>48;
        this.tip.remove_all_transitions();
        const oldCenter=this.tip.x+this.tip.width/2+this.tip.translation_x;
        this.tip.text=name;
        const [x,y]=btn.get_transformed_position();
        const width=this.tip.get_preferred_width(-1)[1];
        const height=this.tip.get_preferred_height(width)[1];
        const left=Math.round(Math.clamp(x+(btn.width-width)/2,m.x+6,m.x+m.width-width-6));
        this.tip.set_position(left,Math.round(y-height-15*scale));
        this.tip.translation_x=follow ? Math.clamp(oldCenter-left-width/2,-22*scale,22*scale) : 0;
        this.tip.translation_y=follow ? 0 : 5*scale;
        this.tip.opacity=follow ? 190 : 0;
        this.tip.show();
        this.tip.ease({opacity:255,translation_y:0,translation_x:0,delay:follow?0:200,
            duration:175,mode:Clutter.AnimationMode.EASE_OUT_CUBIC});
    }

    populate() {
        const m = Main.layoutManager.primaryMonitor;
        // App changes can arrive between removal from the stage and the
        // destroy signal. An unparented St widget cannot measure its theme.
        if (!m || !this.dock?.get_stage() || !this.edge?.get_stage()) return;
        const scale = St.ThemeContext.get_for_stage(global.stage).scale_factor;
        const w = m.width / scale;
        this.clockRoom = w >= 780 && m.height/scale >= 510;
        this.placement.place(m);
        this.edge.set_position(m.x,m.y);
        this.edge.set_size(m.width,2);
        this.showDate = w >= 950;
        this.rail.visible = w >= 850;

        this.dockLimit = Math.max(1,Math.floor((w-91)/64));
        this.syncDock(true);
        this.syncVisibility();
    }

    placeDock(m) {
        // Hidden docks have no reliable allocation. Measure the same
        // resting rectangle for placement, collision tests and edge input.
        const scale=St.ThemeContext.get_for_stage(global.stage).scale_factor;
        const width=Math.min(m.width,Math.ceil(this.dock.get_preferred_width(-1)[1]));
        const height=Math.ceil(this.dock.get_preferred_height(width)[1]);
        const x=m.x+Math.round((m.width-width)/2);
        const y=m.y+m.height-height-12*scale;
        if (this.dock.x!==x || this.dock.y!==y) this.dock.set_position(x,y);
        return {x,y,width,height};
    }

    queueDock(explicit=false) {
        if (!this.dock?.matrixShown) return;
        this.dockEdit ||= explicit;
        if (this.dockIdle) return;
        this.dockIdle=GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE,()=>{
            this.dockIdle=0;
            if (this.dock?.matrixShown) this.syncDock();
            return GLib.SOURCE_REMOVE;
        });
    }

    dockOptions(btn,app) {
        this.dockMenu?.destroy();
        this.hideTip(true);
        const pinned=this.dockApps.pinIds().has(app.get_id());
        const menu=new PopupMenu.PopupMenu(btn,.5,St.Side.BOTTOM);
        this.dockMenu=menu;
        Main.uiGroup.add_child(menu.actor);
        menu.actor.hide();
        this.dockMenus.addMenu(menu);
        const windows = app.get_windows().filter(win => !win.skip_taskbar);
        // Keep the menu usable on short displays. The Windows tab lists all
        // matches if there are more than four open windows.
        for (const win of windows.slice(0, 4)) {
            const title = (win.get_title() || appTitle(app)).replace(/\s+/gu, ' ').trim();
            const row = menu.addAction(title, () => {
                if (app.get_windows().includes(win)) Main.activateWindow(win);
            });
            row.label.set_style('max-width: 300px;');
            if (win === global.display.focus_window) row.setOrnament(PopupMenu.Ornament.DOT);
        }
        if (windows.length > 4)
            menu.addAction('All windows…', () => {
                menu.close(false);
                this.toggleLauncher();
                if (this.launcher.isOpen) this.launcher.changeMode(2);
            });
        if (windows.length) menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        if (app.can_open_new_window())
            menu.addAction('New window', () => app.open_new_window(-1));
        menu.addAction(pinned ? 'Unpin from dock' : 'Pin to dock',
            ()=>this.dockApps.setPinned(app,!pinned));
        if (!pinned)
            menu.addAction('Hide from dock',()=>this.dockApps.setPinned(app,false));
        menu.connect('menu-closed',()=>{
            this.dockVisibility?.recheck();
            if (this.dockPending || this.dockEdit) this.queueDock();
        });
        menu.open();
    }

    clearDock() {
        this.dockOrder=null;
        this.dockMenu?.destroy();
        this.dockMenu=null;
        this.hideTip(true);
        this.discs=[];
        this.dock.destroy_all_children();
    }

    syncDock(layout=false) {
        if (!this.dock?.get_stage() || !this.dockLimit || !this.dockVisibility?.enabled) return;
        // Don't change a target under a pointer or an open context menu.
        const focus=global.stage.get_key_focus();
        if (!layout && (this.dockMenu?.actor.visible || (!this.dockEdit &&
            (this.dock.hover || (focus && this.dock.contains(focus)))))) {
            this.dockPending=true;
            return;
        }
        this.dockPending=this.dockEdit=false;
        const all=this.dockApps.list(this.dockLimit);
        const running=app=>app.state===Shell.AppState.RUNNING;
        if (this.dockOrder?.length===all.length && all.every((app,i)=>this.dockOrder[i]===app)) {
            all.forEach((app,i)=>{
                const disc=this.discs[i].child;
                if (running(app)) disc.add_style_class_name('alpine-running');
                else disc.remove_style_class_name('alpine-running');
            });
            return;
        }
        this.clearDock();
        this.dockOrder=all;
        const add = (icon, name, action, app=null) => {
            const disc=new St.Bin({style_class:'alpine-icon',child:icon,x_align:center,y_align:center});
            const btn = new St.Button({style_class:'matrix-target',accessible_name:name,
                can_focus:true,track_hover:true,child:disc});
            if (app) {
                if (running(app)) disc.add_style_class_name('alpine-running');
                btn.connect('button-press-event',(_,event)=>{
                    if (event.get_button()===2 && app.can_open_new_window()) {
                        app.open_new_window(-1);
                        return Clutter.EVENT_STOP;
                    }
                    if (event.get_button()!==3) return Clutter.EVENT_PROPAGATE;
                    this.dockOptions(btn,app);
                    return Clutter.EVENT_STOP;
                });
                btn.connect('key-press-event',(_,event)=>{
                    const key=event.get_key_symbol();
                    if (key!==Clutter.KEY_Menu && !(key===Clutter.KEY_F10 &&
                        event.get_state() & Clutter.ModifierType.SHIFT_MASK)) return Clutter.EVENT_PROPAGATE;
                    this.dockOptions(btn,app);
                    return Clutter.EVENT_STOP;
                });
            }
            if (icon.greet) {
                disc.add_style_class_name('matrix-grid');
                btn.connect('notify::hover',()=>icon.greet(btn.hover));
            }
            this.discs.push(btn);
            disc.set_pivot_point(.5,.5);
            btn.connect('notify::hover',()=>this.dockHover(btn,name));
            btn.connect('notify::pressed',()=>{
                const z=btn.pressed ? .92 : 1;
                disc.ease({scale_x:z,scale_y:z,duration:btn.pressed ? 75 : 195,
                    mode:Clutter.AnimationMode.EASE_OUT_CUBIC});
            });
            btn.connect('clicked',action);
            this.dock.add_child(btn);
        };
        for (const app of all)
            add(this.logos.actor(app,36),appTitle(app),()=>{
                const focused = global.display.focus_window;
                if (focused && focused.can_minimize() && app.get_windows().includes(focused))
                    focused.minimize();
                else app.activate();
            },app);
        if (all.length) this.dock.add_child(new St.Widget({style_class:'alpine-divider',y_align:center}));
        add(appGrid(),'Applications',()=>this.toggleLauncher());
        const monitor=Main.layoutManager.primaryMonitor;
        if (monitor) this.placeDock(monitor);
    }

    disable() {
        if (this.dockIdle) GLib.Source.remove(this.dockIdle);
        this.dockIdle=0;
        this.dockEdit=this.dockPending=false;
        this.dockMenu?.destroy();
        this.dockMenu=this.dockMenus=this.dockOrder=this.dockLimit=null;
        this.removeOverviewChord?.();
        this.removeOverviewChord=null;
        this.removeSettings?.();
        this.removeSettings=null;
        for (const [obj,id] of this.signals) obj.disconnect(id);
        this.dockVisibility?.destroy();
        this.dockVisibility=null;
        this.removeIconMargins?.();
        this.removeIconMargins=null;
        for (const key of this.bindings) Main.wm.removeKeybinding(key);
        this.bindings.clear();
        this.restoreOverlay?.();
        this.restoreOverlay=this.sticky=null;
        this.logos.destroy();
        this.launcher.destroy();
        this.placement.end();
        this.stopGuard?.();
        this.stopGuard = null;
        this.feedback.destroy();
        this.player.destroy();
        this.drawer.destroy();
        this.launcher = this.placement = this.drawer = this.feedback = this.config = null;
        this.removeEdge();
        this.restorePanelSize();
        this.restorePanelSize=null;
        this.island.remove_transition('opacity');
        this.island.remove_transition('translation-y');
        this.island.translation_y=0;
        this.island.translation_x=this.oldPanelX;
        this.island.show();
        this.island.opacity = 255;
        this.centerHidden = false;
        this.island.track_hover = this.oldHover;
        this.island.reactive = this.oldReactive;
        this.island.remove_style_class_name('matrix-center');
        this.island = null;
        this.desktopClock.destroy();
        this.matrix = this.caption = this.desktopClock = this.logos = this.glyph = null;
        this.panelTime.destroy();
        this.primaryPill.opacity=this.oldPillOpacity;
        this.primaryPill.remove_style_class_name('matrix-primary');
        this.primaryPill=null;
        this.satellite.destroy();
        this.satellite=null;
        this.nativeClock.show();
        this.preferences = this.nativeClock = this.panelTime = this.time = this.phase = this.calendar = null;
        for (const group of this.groups) {
            group.remove_style_class_name('alpine-group');
            group.remove_style_class_name('over-app');
        }

        this.launch?.destroy();
        this.rail?.destroy();
        if (this.wasVisible) this.activities.show();
        this.player = this.rail = this.launch = this.activities = null;


        if (this.dock) {
            Main.layoutManager.removeChrome(this.dock);
            this.dock.destroy();
        }

        Main.layoutManager.removeChrome(this.tip);
        this.tip.destroy();
        this.tipOwner = this.discs = this.tip = this.dock = null;
        this.groups = this.signals = this.apps = this.dockApps = null;
    }
}
