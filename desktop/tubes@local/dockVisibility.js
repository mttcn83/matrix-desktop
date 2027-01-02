import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import St from 'gi://St';
import {PressureBarrier} from 'resource:///org/gnome/shell/ui/layout.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {dockObstructed, exposedEdges} from './dock.js';

// One visibility decision owns both directions of motion. Window events
// must neither restart a pending delay nor hide a menu under the pointer.
export class DockVisibility {
    constructor(owner, listen) {
        this.owner = owner;
        this.config = owner.config;
        this.edge = new St.Widget({reactive: true, track_hover: true, visible: false});
        Main.layoutManager.addChrome(this.edge, {affectsStruts: false, trackFullscreen: false});
        this.tracker = Shell.WindowTracker.get_default();
        this.barriers = [];
        this.readOptions();
        listen(this.config, 'changed', (_settings, key) => {
            if (!key.startsWith('dock-') || key === 'dock-pins' || key === 'dock-excluded') return;
            this.readOptions();
            this.cancel('delay');
            if (key === 'dock-enabled' && this.enabled) owner.syncDock(true);
            this.sync();
            if (key === 'dock-enabled' && !this.enabled) owner.clearDock();
        });
        // Repicking from the edge onto a button can deliver leave and
        // enter in either order. Decide once the current event finishes.
        this.recheck = () => {
            if (this.idle || !this.owner) return;
            this.idle = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
                this.idle = 0;
                this.sync();
                return GLib.SOURCE_REMOVE;
            });
        };
        listen(this.edge, 'notify::hover', this.recheck);
        listen(this.edge, 'enter-event', this.recheck);
        listen(owner.dock, 'notify::visible', () => this.compose());
        listen(owner.dock, 'notify::hover', this.recheck);
        listen(global.stage, 'notify::key-focus', this.recheck);
        for (const signal of ['window-marked-urgent', 'window-demands-attention'])
            listen(global.display, signal, () => this.attention());
        listen(Main.layoutManager, 'monitors-changed', () => this.clearPressure());
    }

    readOptions() {
        const s = this.config;
        this.enabled = s.get_boolean('dock-enabled');
        this.reveal = s.get_boolean('dock-autohide');
        this.fullscreen = s.get_boolean('dock-fullscreen');
        this.push = s.get_boolean('dock-pressure');
        this.threshold = s.get_int('dock-pressure-threshold');
        this.urgent = s.get_boolean('dock-urgent');
        this.mode = s.get_string('dock-dodge');
        this.animation = Math.round(1000 * s.get_double('dock-animation'));
        this.hideDelay = Math.round(1000 * s.get_double('dock-hide-delay'));
        this.showDelay = Math.round(1000 * s.get_double('dock-show-delay'));
    }

    cancel(name) {
        if (this[name]) GLib.Source.remove(this[name]);
        this[name] = 0;
    }

    attention() {
        if (!this.enabled || !this.urgent || this.owner.feedback.quiet) return;
        this.cancel('peek');
        this.peek = GLib.timeout_add_once(GLib.PRIORITY_DEFAULT, 3500, () => {
            this.peek = 0;
            this.sync();
        });
        this.sync();
    }

    clearPressure() {
        this.pressure?.destroy();
        for (const barrier of this.barriers) barrier.destroy();
        this.barriers = [];
        this.pressure = this.barrierKey = null;
        this.pushed = false;
    }

    setPressure(x, width, bottom) {
        const key = [x, width, bottom, this.threshold].join(',');
        if (key === this.barrierKey) return;
        this.clearPressure();
        const spans = exposedEdges(x, width, bottom, Main.layoutManager.monitors);
        if (spans.length) {
            try {
                this.pressure = new PressureBarrier(this.threshold, 1000, Shell.ActionMode.NORMAL);
                this.pressure.connect('trigger', () => {
                    this.pushed = true;
                    this.recheck();
                });
                for (const [x1, x2] of spans) {
                    const barrier = new Meta.Barrier({backend: global.backend,
                        x1, x2, y1: bottom, y2: bottom, directions: Meta.BarrierDirection.NEGATIVE_Y});
                    this.barriers.push(barrier);
                    this.pressure.addBarrier(barrier);
                    barrier.connect('left', () => {
                        this.pushed = false;
                        this.recheck();
                    });
                }
            } catch (error) {
                // Fall back to hover if the backend cannot provide pressure.
                this.clearPressure();
                console.warn('Matrix dock pressure unavailable', error);
            }
        }
        this.barrierKey = key;
    }

    trackGap(bounds = null, bottom = 0) {
        // The rest rectangle can hold the dock while neither actor has
        // hover during a slide. In that case there may be no leave signal.
        if (this.motionId) this.cursor.disconnect(this.motionId);
        this.motionId = 0;
        if (!bounds) return;
        this.cursor = global.backend.get_cursor_tracker();
        this.motionId = this.cursor.connect('position-invalidated', () => {
            const [x, y] = global.get_pointer();
            if (x >= bounds.x && x < bounds.x + bounds.width && y >= bounds.y && y < bottom) return;
            this.trackGap();
            this.recheck();
        });
    }

    compose() {
        // Keep compositing through the final fade, but don't hold it on
        // the idle desktop. The island shares the same compositor hold.
        this.owner?.composePanel(!!(this.owner.dock?.visible && this.owner.occupied), 'dock');
    }

    sync(windows = null, elapsed = null) {
        const {dock, dockMenu, launcher, dockLimit} = this.owner;
        const m = Main.layoutManager.primaryMonitor;
        if (!dock?.get_stage() || !dockLimit) return;
        this.trackGap();
        this.compose();
        const blocked = !this.enabled || !m || Main.sessionMode.isLocked ||
            (m.inFullscreen && !(this.reveal && this.fullscreen));
        if (blocked || launcher?.isOpen || Main.overview.visibleTarget) {
            this.cancel('delay');
            this.cancel('peek');
            this.edge.hide();
            if (this.barrierKey) this.clearPressure();
            this.animate(false, blocked);
            return;
        }

        if (!this.urgent) this.cancel('peek');
        const bottom = m.y + m.height;
        const bounds = this.owner.placeDock(m);
        const {x, width} = bounds;
        const obstructed = m.inFullscreen || (this.mode === 'edge' ? this.reveal :
            dockObstructed(this.mode, windows ?? global.workspace_manager.get_active_workspace().list_windows(),
                m, bounds, global.display.focus_window, win => this.tracker.get_window_app(win)));
        const edge = this.reveal && obstructed && width > 0;
        if (edge && this.push && !dock.matrixShown) this.setPressure(x, width, bottom);
        else if (this.barrierKey) this.clearPressure();
        // The dock floats 12 logical pixels above the edge. Bridge that
        // gap while revealed, even when the user chooses zero hide delay.
        this.edge.visible = edge;
        if (this.edge.visible) {
            const gap = dock.matrixShown ? bottom - bounds.y - bounds.height : 2;
            if (this.edge.x !== x || this.edge.y !== bottom - gap)
                this.edge.set_position(x, bottom - gap);
            if (this.edge.width !== width || this.edge.height !== gap)
                this.edge.set_size(width, gap);
        }

        const focus = global.stage.get_key_focus();
        const [px, py] = global.get_pointer();
        const inside = px >= x && px < x + width && py < bottom;
        // A moving actor can lose hover during a repick. Use the stationary
        // rest rectangle and the entire gap to the bottom until real exit.
        const inDock = dock.matrixShown && inside && py >= bounds.y;
        if (obstructed && inDock && !dock.hover && !this.edge.hover)
            this.trackGap(bounds, bottom);
        const held = dockMenu?.isOpen || inDock || dock.hover || (focus && dock.contains(focus));
        // Keep the strip mapped in pressure mode. Otherwise its hover
        // arrives one frame after the push and a zero-delay hide wins.
        const triggered = this.pushed || (!this.pressure && this.edge.visible &&
            inside && py >= bottom - this.edge.height);
        const show = !!(!obstructed || held || this.peek || triggered);
        const wait = show ? (obstructed && triggered && !this.peek ? this.showDelay : 0) : this.hideDelay;
        if (this.delay && this.pending === show && wait) return;
        this.cancel('delay');
        if (dock.matrixShown === show) return;
        if (!wait || elapsed === show || dock.matrixShown === undefined) {
            this.animate(show);
            return;
        }
        this.pending = show;
        this.delay = GLib.timeout_add_once(GLib.PRIORITY_DEFAULT, wait, () => {
            this.delay = 0;
            this.sync(null, show);
        });
    }

    animate(show, immediate = false) {
        const {dock} = this.owner;
        if (!dock?.get_stage()) return;
        const first = dock.matrixShown === undefined;
        if (dock.matrixShown === show && (!immediate || dock.visible === show)) return;
        dock.matrixShown = show;
        // A fading dock can still pick the pointer above a window. Release
        // the whole subtree at once so brushing a departing icon cannot
        // bypass edge pressure or restart the reveal without an edge hit.
        Shell.util_set_hidden_from_pick(dock, !show);
        if (show) {
            this.owner.syncDock();
            dock.show();
        } else {
            this.owner.hideTip(true);
            this.owner.dockMenu?.close();
        }
        const scale = St.ThemeContext.get_for_stage(global.stage).scale_factor;
        // Reverse in place on a fast return to the edge. A two-pixel
        // correction should not take as long as the entire reveal.
        const opacity = show ? 255 : 0;
        const remaining = Math.abs(dock.opacity - opacity) / 255;
        dock.ease({opacity, translation_y: show ? 0 : 18 * scale,
            duration: immediate || first ? 0 : Math.round(this.animation * Math.sqrt(remaining)),
            mode: show ? Clutter.AnimationMode.EASE_OUT_CUBIC : Clutter.AnimationMode.EASE_IN_QUAD,
            onComplete: () => { if (!dock.matrixShown) dock.hide(); }});
        this.recheck();
    }

    destroy() {
        this.trackGap();
        this.owner.composePanel(false, 'dock');
        this.owner = null;
        for (const timer of ['idle', 'delay', 'peek']) this.cancel(timer);
        this.clearPressure();
        Main.layoutManager.removeChrome(this.edge);
        this.edge.destroy();
    }
}
