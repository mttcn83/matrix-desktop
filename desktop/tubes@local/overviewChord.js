import Clutter from 'gi://Clutter';
import Shell from 'gi://Shell';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const option = 'overview-modifier-chord';
const legacy = new Set(['<Super>Control_L', '<Super>Control_R', '<Control>Super_L', '<Control>Super_R']);
const {CONTROL_MASK, MOD4_MASK, SUPER_MASK, SHIFT_MASK, MOD1_MASK, MOD3_MASK, MOD5_MASK} = Clutter.ModifierType;
const otherModifiers = SHIFT_MASK | MOD1_MASK | MOD3_MASK | MOD5_MASK;
const pair = CONTROL_MASK | MOD4_MASK;
const {KEY_STATE, KEY_PRESS, BUTTON_PRESS, SCROLL, TOUCH_BEGIN} = Clutter.EventType;

// Mutter activates modifier-only bindings on press. That steals the opening
// keys of shortcuts like Super+Ctrl+Q. Keep ordinary Overview bindings intact.
function migrate(settings) {
    const keys = settings.get_strv('tubes-overview');
    const keep = keys.filter(key => !legacy.has(key));
    if (keys.length === keep.length) return;
    if (!settings.get_user_value(option))
        settings.set_boolean(option, true);
    settings.set_strv('tubes-overview', keep);
}

export function installOverviewChord(settings, sticky, open) {
    migrate(settings);
    let previous = 0, pressedAt = null;
    const cancel = () => {
        pressedAt = null;
        return Clutter.EVENT_PROPAGATE;
    };
    const onDesktop = () => Main.actionMode === Shell.ActionMode.NORMAL &&
        !Main.sessionMode.isLocked && !sticky.get_boolean('stickykeys-enable');

    // Mutter forwards modifier state even when a Wayland client owns the keys.
    // Its last user time advances on a new press, but not on modifier release.
    // This catches extra app shortcuts without observing what the user typed.
    function observe(event) {
        const type = event.type();
        if (type !== KEY_STATE) {
            if (type === BUTTON_PRESS || type === SCROLL || type === TOUCH_BEGIN || type === KEY_PRESS)
                return cancel();
            return Clutter.EVENT_PROPAGATE;
        }
        const mask = event.get_state();
        const state = (mask & (CONTROL_MASK | otherModifiers)) |
            (mask & (SUPER_MASK | MOD4_MASK) ? MOD4_MASK : 0);
        const prior = previous;
        previous = state;

        if (state === pair && (prior === CONTROL_MASK || prior === MOD4_MASK) && onDesktop())
            pressedAt = global.display.get_last_user_time();
        else if (pressedAt !== null) {
            if ((state & otherModifiers) || pressedAt !== global.display.get_last_user_time())
                return cancel();
            if (state === 0) {
                cancel();
                if (onDesktop()) open();
            }
        }
        return Clutter.EVENT_PROPAGATE;
    }

    let filter = 0, binding = 0;
    function stop() {
        if (!filter) return;
        Clutter.event_remove_filter(filter);
        global.window_manager.disconnect(binding);
        filter = binding = previous = 0;
        cancel();
    }
    function sync() {
        stop();
        if (!settings.get_boolean(option)) return;
        filter = Clutter.event_add_filter(global.stage, observe);
        // WM shortcuts are handled before Clutter receives their key press.
        // Returning false leaves the original Shell decision untouched.
        binding = global.window_manager.connect('filter-keybinding', cancel);
    }
    const handler = settings.connect('changed::' + option, sync);
    sync();
    return () => {
        settings.disconnect(handler);
        stop();
    };
}
