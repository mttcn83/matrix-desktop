import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {captureScreenshot} from 'resource:///org/gnome/shell/ui/screenshot.js';
import {SwitcherPopup} from 'resource:///org/gnome/shell/ui/switcherPopup.js';

// Use the unlocked Shell modes supported by GNOME's window screenshot action.
// This includes open menus, the launcher and system dialogs.
const {NORMAL, OVERVIEW, POPUP, SYSTEM_MODAL, LOOKING_GLASS} = Shell.ActionMode;
const shotModes = NORMAL | OVERVIEW | POPUP | SYSTEM_MODAL | LOOKING_GLASS;

function closeUnderPointer() {
    // Pick the input surface, so Shell UI, window shadows and transparent
    // corners cannot cause a close to fall through to the focused window.
    const [x, y] = global.get_pointer();
    let actor = global.stage.get_actor_at_pos(Clutter.PickMode.REACTIVE, x, y);
    while (actor && !(actor instanceof Meta.WindowActor))
        actor = actor.get_parent();

    const win = actor?.get_meta_window();
    if (!win?.can_close() || !win.showing_on_its_workspace() ||
        !win.located_on_workspace(global.workspace_manager.get_active_workspace()) ||
        win.is_override_redirect() || win.has_attached_dialogs())
        return;

    const type = Meta.WindowType;
    if ([type.NORMAL, type.DIALOG, type.MODAL_DIALOG, type.UTILITY].includes(win.get_window_type()))
        win.delete(global.get_current_time());
}

function forceQuit() {
    const win = global.display.focus_window;
    if (win?.can_close() && win.get_pid() > 1 &&
        win.get_pid() !== new Gio.Credentials().get_unix_pid())
        win.kill();
}

async function monitorShot() {
    if (Main.sessionMode.isLocked || Main.sessionMode.isGreeter)
        return;
    const [px, py] = global.get_pointer();
    const monitor = Main.layoutManager.monitors.find(({x, y, width, height}) =>
        px >= x && px < x + width && py >= y && py < y + height)
        ?? Main.layoutManager.primaryMonitor;
    if (!monitor)
        return;
    // Clear the transient on press only, before the stage is read. A release
    // can arrive after a fast capture has already started its new animation.
    const shutter=Main.extensionManager.lookup('tubes@local')?.stateObj?.feedback?.capture;
    shutter?.clear();
    try {
        const shooter = new Shell.Screenshot();
        const [content, scale] = await shooter.screenshot_stage_to_content();
        if (Main.sessionMode.isLocked || Main.sessionMode.isGreeter)
            return;
        const {x, y, width, height} = monitor;
        const left = Math.round(x * scale);
        const top = Math.round(y * scale);
        const area = [left, top, Math.round((x + width) * scale) - left,
            Math.round((y + height) * scale) - top];
        // The pointer can already be on another monitor when PNG encoding
        // completes. Anchor confirmation to the rectangle we actually took.
        const done=shutter?.expect?.(monitor,area[2],area[3]);
        try {
            await captureScreenshot(content.get_texture(), area, scale, null);
            done?.(true);
        } finally {
            done?.();
        }
    } catch (error) {
        Main.notifyError('Screenshot failed', error.message);
    }
}

export default class Shortcuts extends Extension {
    // GNOME's switcher uses ActionMode.NONE and resolves keys itself. Handle
    // only the registered monitor binding, only while that popup has focus.
    onSwitcherKey(event) {
        if (Main.actionMode !== Shell.ActionMode.NONE ||
            !(global.stage.get_key_focus() instanceof SwitcherPopup) ||
            !this.shotAction || event.type() !== Clutter.EventType.KEY_PRESS)
            return Clutter.EVENT_PROPAGATE;
        const state = event.get_state();
        const code = event.get_key_code();
        const action = flags => global.display.get_keybinding_action(code, flags);
        // Alt remains depressed during Alt+Tab, even when it isn't a part of
        // the user's screenshot binding. Super+Tab already has the right mask.
        const mods = Clutter.ModifierType;
        const flags = state & ~mods.MOD1_MASK;
        const print = [Clutter.KEY_Print, Clutter.KEY_Sys_Req].includes(event.get_key_symbol());
        if (action(state) !== this.shotAction && action(flags) !== this.shotAction &&
            !(print && action(flags & ~(mods.MOD4_MASK | mods.SUPER_MASK)) === this.shotAction))
            return Clutter.EVENT_PROPAGATE;
        if (!(event.get_flags() & Clutter.EventFlags.FLAG_REPEATED))
            monitorShot();
        return Clutter.EVENT_STOP;
    }

    // Shared by the camera in the Quick Settings system row.
    captureMonitor() {
        if (this.shotAction) return monitorShot();
    }

    onScroll(event) {
        if (event.type() !== Clutter.EventType.SCROLL || Main.actionMode !== Shell.ActionMode.NORMAL)
            return Clutter.EVENT_PROPAGATE;
        const state = event.get_state();
        const mods = Clutter.ModifierType;
        if (!(state & (mods.MOD4_MASK | mods.SUPER_MASK)) || !(state & mods.MOD1_MASK) ||
            state & (mods.CONTROL_MASK | mods.SHIFT_MASK))
            return Clutter.EVENT_PROPAGATE;

        const win = global.display.focus_window;
        if (!win || win.is_on_all_workspaces())
            return Clutter.EVENT_PROPAGATE;
        // Mutter emits a companion scroll event for wheel and touchpad input.
        if (event.is_pointer_emulated())
            return Clutter.EVENT_STOP;
        const dir = event.get_scroll_direction();
        let step;
        if (dir === Clutter.ScrollDirection.SMOOTH) {
            const [dx, dy] = event.get_scroll_delta();
            if (Math.abs(dx) > Math.abs(dy))
                return Clutter.EVENT_PROPAGATE;
            const now = event.get_time();
            if (now - this.lastScroll > 250 || this.delta * dy < 0)
                this.delta = 0;
            this.lastScroll = now;
            this.delta += dy;
            if (Math.abs(this.delta) < 1)
                return Clutter.EVENT_STOP;
            step = Math.sign(this.delta);
            this.delta = 0;
        } else if (dir === Clutter.ScrollDirection.UP || dir === Clutter.ScrollDirection.DOWN) {
            step = dir === Clutter.ScrollDirection.UP ? -1 : 1;
        } else {
            return Clutter.EVENT_PROPAGATE;
        }
        const manager = global.workspace_manager;
        const index = manager.get_active_workspace_index() + step;
        if (index >= 0 && index < manager.n_workspaces) {
            const destination = manager.get_workspace_by_index(index);
            win.change_workspace(destination);
            destination.activate_with_focus(win, event.get_time());
        }
        return Clutter.EVENT_STOP;
    }

    enable() {
        this.settings = this.getSettings();
        this.delta = this.lastScroll = 0;
        this.scrollId = global.stage.connect('captured-event', (_,event)=>this.onScroll(event));
        this.focusId = global.stage.connect('notify::key-focus',()=>this.bindSwitcher());
        this.bindSwitcher();
        this.bindings = new Map([
            ['matrix-close-under-pointer', closeUnderPointer],
            ['matrix-force-quit', forceQuit],
            ['matrix-monitor-shot', monitorShot],
        ]);
        for (const [name, handler] of this.bindings) {
            const action = Main.wm.addKeybinding(name, this.settings, Meta.KeyBindingFlags.IGNORE_AUTOREPEAT,
                handler === monitorShot ? shotModes : Shell.ActionMode.NORMAL, handler);
            if (handler === monitorShot)
                this.shotAction = action;
        }
    }

    bindSwitcher() {
        this.switcher?.disconnectObject(this);
        const focus=global.stage.get_key_focus();
        this.switcher=focus instanceof SwitcherPopup ? focus : null;
        this.switcher?.connectObject('captured-event',(_,event)=>this.onSwitcherKey(event),
            'destroy',()=>{this.switcher=null;}, this);
    }

    disable() {
        global.stage.disconnect(this.focusId);
        this.switcher?.disconnectObject(this);
        this.switcher=null;
        global.stage.disconnect(this.scrollId);
        this.shotAction = null;
        for (const name of this.bindings.keys())
            Main.wm.removeKeybinding(name);
        this.bindings = this.settings = null;
    }
}
