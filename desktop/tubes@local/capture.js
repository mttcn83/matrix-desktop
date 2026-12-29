import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Shell from 'gi://Shell';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {NotificationDestroyedReason} from 'resource:///org/gnome/shell/ui/messageTray.js';

// The stock camera closes the menu and starts selection. Keep the existing
// button, keyboard navigation and open menu, changing only its activation.
export function directCamera(shutter) {
    const shortcuts=()=>Main.extensionManager.lookup('shortcuts@matrix.local')?.stateObj;
    if (!shortcuts()?.captureMonitor || !shortcuts().shotAction) return null;
    const system=Main.panel.statusArea.quickSettings?._system;
    const button=system?.quickSettingsItems?.[0]?.child?.get_children()
        .find(child=>child.icon_name==='screenshooter-symbolic');
    if (!button) return null;
    const original=GObject.signal_handler_find(button,{signalId:'clicked'});
    if (!original) return null;
    let active=true;

    const handler=button.connect('clicked',()=>{
        if (!active || !shutter.allowed()) return;
        const service=shortcuts();
        if (service?.shotAction) service.captureMonitor();
        else Main.notifyError('Screenshot unavailable','Enable Matrix Shortcuts to capture this monitor.');
    });
    GObject.signal_handler_block(button,original);
    const destroyed=button.connect('destroy',()=>{active=false;});
    return ()=>{
        if (!active) return;
        active=false;
        button.disconnect(destroyed);
        button.disconnect(handler);
        if (GObject.signal_handler_is_connected(button,original))
            GObject.signal_handler_unblock(button,original);
    };
}

// GNOME 50 and 51 save the file and clipboard before constructing this thumbnail.
// Its screencast and error messages share the source, but have no image.
export function isCapturePreview(notification) {
    const icon=notification.source.icon;
    return notification.isTransient && notification.gicon instanceof St.ImageContent &&
        icon instanceof Gio.ThemedIcon && icon.get_names().includes('screenshooter-symbolic');
}

// MessageTray checks acknowledged immediately after notification-added. Defer
// expiry until addNotification finishes, so synchronous source callbacks stay safe.
export function watchCapturePreviews(tray,listen,onCaptured) {
    const watches=new Map();
    const pending=new Map();
    const expire=(source,notification)=>{
        if (!isCapturePreview(notification) || pending.has(notification)) return;
        // Leave GNOME's standard notification in place if the presentation
        // fails. Screenshot storage and other tray callbacks must still finish.
        try {
            if (!onCaptured(notification.gicon)) return;
        } catch (error) {
            console.error('Matrix screenshot confirmation failed',error);
            return;
        }
        notification.acknowledged=true;
        const id=GLib.idle_add_once(GLib.PRIORITY_HIGH_IDLE,()=>{
            pending.delete(notification);
            if (source.notifications.includes(notification))
                notification.destroy(NotificationDestroyedReason.EXPIRED);
        });
        pending.set(notification,{source,id});
    };
    const watch=source=>{
        if (source.icon instanceof Gio.ThemedIcon &&
            source.icon.get_names().includes('screenshooter-symbolic') && !watches.has(source))
            watches.set(source,source.connect('notification-added',expire));
    };
    const unwatch=source=>{
        if (watches.has(source)) source.disconnect(watches.get(source));
        watches.delete(source);
    };
    listen(tray,'source-added',(_,source)=>watch(source));
    listen(tray,'source-removed',(_,source)=>unwatch(source));
    tray.getSources().forEach(watch);
    return ()=>{
        for (const source of watches.keys()) unwatch(source);
        for (const [notification,{source,id}] of pending) {
            GLib.Source.remove(id);
            if (source.notifications.includes(notification))
                notification.destroy(NotificationDestroyedReason.EXPIRED);
        }
        pending.clear();
    };
}

// Also support earlier installs of the monitor shortcut that lack POPUP.
export function allowLauncherKeys() {
    const restore=['matrix-monitor-shot','overlay-key','tubes-overview'].map(allowInPopup);
    return ()=>restore.forEach(fn=>fn?.());
}

function allowInPopup(key) {
    const saved=Main.wm._allowedKeybindings?.[key];
    if (!saved || saved & Shell.ActionMode.POPUP) return null;
    const extended=saved | Shell.ActionMode.POPUP;
    Main.wm.allowKeybinding(key,extended);
    return ()=>{
        if (Main.wm._allowedKeybindings?.[key]===extended)
            Main.wm.allowKeybinding(key,saved);
    };
}
