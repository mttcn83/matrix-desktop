import Adw from 'gi://Adw?version=1';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Gtk from 'gi://Gtk?version=4.0';
import {describeBuild, latestRelease, localBuild, releaseLabel, runningBuild} from './updates.js';

const helper = Gio.File.new_for_uri(import.meta.url).get_parent().get_child('updater.py');
const middle = Gtk.Align.CENTER;
const row = (title, subtitle='') => new Adw.ActionRow({title, subtitle, use_markup:false});

function updateMark() {
    // A seven-dot arrow above a red tray, like the launcher’s app glyphs.
    const mark = new Gtk.DrawingArea({content_width:44, content_height:44, valign:middle});
    mark.set_draw_func((area, cr, width, height) => {
        const color = area.get_color();
        const cell = Math.min(width, height) / 9;
        for (let y=0; y<7; y++) {
            if (y === 6) cr.setSourceRGB(1, .29, .23);
            else cr.setSourceRGBA(color.red, color.green, color.blue, color.alpha);
            for (let x=-3; x<=3; x++) {
                if (y === 6 || (x === 0 && y < 5) || (y <= 2 && Math.abs(x) === y)) {
                    cr.newSubPath();
                    cr.arc(width/2 + x*cell, height/2 + (y-3)*cell, cell*.365, 0, 2*Math.PI);
                }
            }
            cr.fill();
        }
    });
    return mark;
}

function askToSignOut(window) {
    const dialog = new Adw.AlertDialog({heading:'Sign out to load Matrix?',
        body:'Save your work first. Signing out will close your apps.'});
    dialog.add_response('later', 'Later');
    dialog.add_response('logout', 'Sign out');
    dialog.default_response = dialog.close_response = 'later';
    dialog.connect('response', (_dialog, answer) => {
        if (answer !== 'logout') return;
        try {
            const proc = Gio.Subprocess.new(['gnome-session-quit', '--logout'], Gio.SubprocessFlags.NONE);
            proc.wait_check_async(null, (process, result) => {
                try { process.wait_check_finish(result); } catch { fallback(); }
            });
        } catch { fallback(); }
    });
    function fallback() {
        window.add_toast(new Adw.Toast({title:'Sign out from GNOME Quick Settings to finish.'}));
    }
    dialog.present(window);
}

function currentHighlights(version) {
    const list = new Adw.ExpanderRow({title:'What’s new in ' + version, use_markup:false});
    for (const [title, subtitle] of [
        ['Make room on a laptop', 'Try 42 px under Island → Panel height. Reset brings you back to 54 px.'],
        ['Give windows the right of way', 'Under Dock → Intelligent autohide, try All windows and Reveal at bottom edge.'],
        ['Start a timer from the launcher', 'Type timer 15m and press Enter. Type timer again to pause or cancel it.'],
        ['Play that line again', 'Ctrl + click a timed lyric to loop it. Click A–B × to stop.'],
    ]) list.add_row(row(title, subtitle));
    return list;
}

function notesText(markdown) {
    return markdown.replace(/!\[[^\]]*\]\([^)]+\)/g, '')
        .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1').replace(/^#{1,6} +/gm, '')
        .replace(/\*\*|`/g, '').replace(/\n{3,}/g, '\n\n').trim();
}

function startHelper(info, version) {
    return Gio.Subprocess.new(['/usr/bin/python3', '-IB', helper.get_path(), info.tag,
        info.bundle, String(info.size), info.digest, version],
    Gio.SubprocessFlags.STDIN_PIPE | Gio.SubprocessFlags.STDOUT_PIPE);
}

// The user can close the download pipe right up to the commit handshake.
// Once apply is sent, Setup must finish its transaction or roll itself back.
export function transfer(process, notify) {
    const input = process.get_stdin_pipe();
    const output = Gio.DataInputStream.new(process.get_stdout_pipe());
    let cancelled = false, applying = false, result = null;
    const complete = new Promise((resolve, reject) => {
        function read() {
            output.read_line_async(GLib.PRIORITY_DEFAULT, null, (source, response) => {
                try {
                    const [line] = source.read_line_finish_utf8(response);
                    if (line === null) {
                        process.wait_async(null, (proc, res) => {
                            try {
                                proc.wait_finish(res);
                                if (cancelled) resolve(null);
                                else if (result?.event === 'error') reject(Error(result.message));
                                else if (result?.event === 'done' && proc.get_successful()) resolve(result);
                                else reject(Error('Update interrupted. Check your installed version and retry.'));
                            } catch (e) { reject(e); }
                        });
                        return;
                    }
                    const msg = JSON.parse(line);
                    if (msg.event === 'ready' && !cancelled) {
                        applying = true;
                        notify(msg);
                        input.write_all(new TextEncoder().encode('apply\n'), null);
                        input.close(null);
                    } else if (msg.event === 'done' || msg.event === 'error') {
                        result = msg;
                    } else if (!cancelled) notify(msg);
                    read();
                } catch (e) {
                    if (!input.is_closed()) input.close(null);
                    reject(e);
                }
            });
        }
        read();
    });
    return {complete, cancel() {
        if (applying || cancelled) return;
        cancelled = true;
        input.close(null);
    }};
}

export function addUpdates(window, {check=latestRelease, start=startHelper, build=localBuild()}={}) {
    const page = new Adw.PreferencesPage({title:'Updates', icon_name:'software-update-available-symbolic'});
    window.add(page);
    const cancel = new Gio.Cancellable();
    const version = releaseLabel(build);
    const about = new Adw.PreferencesGroup({title:'About Matrix'});
    const installed = row('Matrix Desktop ' + version, 'Checking GNOME Shell…');
    const signOut = new Gtk.Button({label:'Sign out…', visible:false, valign:middle});
    signOut.connect('clicked', () => askToSignOut(window));
    installed.add_suffix(signOut);
    installed.add_prefix(updateMark());
    const highlights = currentHighlights(version);
    about.add(installed);
    about.add(highlights);
    page.add(about);

    const group = new Adw.PreferencesGroup({title:'Software updates'});
    page.add(group);
    const state = row('Check for updates', 'Matrix contacts GitHub only when you check.');
    const button = new Gtk.Button({label:'Check', valign:middle, css_classes:['suggested-action']});
    state.add_suffix(button);
    state.activatable_widget = button;
    group.add(state);
    const progress = new Gtk.ProgressBar({visible:false, margin_start:16, margin_end:16,
        margin_top:10, margin_bottom:10});
    group.add(progress);

    const details = new Adw.ExpanderRow({title:'Release notes', visible:false});
    const notes = new Gtk.Label({wrap:true, xalign:0, selectable:true, margin_start:16, margin_end:16,
        margin_top:12, margin_bottom:12, wrap_mode:2});
    details.add_row(notes);
    group.add(details);
    const link = new Gtk.Button({label:'View on GitHub', css_classes:['flat'], valign:middle});
    const more = row('Release page');
    more.add_suffix(link);
    more.activatable_widget = link;
    details.add_row(more);
    const foot = new Gtk.Label({wrap:true, xalign:0, margin_top:10, margin_start:6, margin_end:6,
        css_classes:['dim-label','caption'], label:'Matrix keeps your apps and settings. You choose when to sign out and load the update.'});
    group.add(foot);

    let current = null, work = null, busy = false, closing = false, action = 'check';
    const show = (title, subtitle, next, label) => {
        state.title = title;
        state.subtitle = subtitle;
        action = next;
        button.label = label;
        button.sensitive = Boolean(next);
        button.set_css_classes(next === 'cancel' ? ['flat'] : ['suggested-action']);
        progress.visible = next === 'cancel' || busy;
    };
    window.connect('close-request', () => {
        if (busy) {
            window.add_toast(new Adw.Toast({title:'Finishing the update. Keep Settings open for a moment.'}));
            return true;
        }
        closing = true;
        cancel.cancel();
        work?.cancel();
        return false;
    });
    runningBuild(build.uuid, cancel).catch(() => null).then(info => {
        if (!closing && !busy && action !== 'logout') {
            installed.subtitle = describeBuild(build, info);
            signOut.visible = info?.state === 1 && info.version !== build.version;
        }
    });

    function openRelease() {
        const launcher = new Gtk.UriLauncher({uri:current.url});
        launcher.launch(window, cancel, (source, response) => {
            try { source.launch_finish(response); }
            catch { if (!closing) window.add_toast(new Adw.Toast({title:'Could not open your browser.'})); }
        });
    }
    link.connect('clicked', openRelease);

    async function lookup() {
        details.visible = details.expanded = false;
        show('Checking GitHub…', 'Looking for the latest stable release.', null, 'Checking…');
        try {
            current = await check(build, cancel);
            if (closing) return;
            if (!current) {
                show('You’re up to date', 'Checked just now · Stable releases', 'check', 'Check again');
                return;
            }
            notes.label = notesText(current.notes) || 'See the release page for details.';
            details.visible = true;
            const title = releaseLabel(build, current.version) + ' is available';
            if (!current.digest)
                show(title, 'Automatic installation is unavailable for this release.', 'manual', 'View release');
            else
                show(title, GLib.format_size(current.size) + ' · Backed up before installation', 'install', 'Download & install');
        } catch {
            if (!closing) show('Couldn’t check for updates', 'Check your connection or try again later.', 'check', 'Retry');
        }
    }

    async function install() {
        details.expanded = false;
        progress.fraction = 0;
        show('Downloading ' + current.version, 'Connecting to GitHub…', 'cancel', 'Cancel');
        try {
            work = transfer(start(current, build['version-name']), msg => {
                if (closing) return;
                if (msg.event === 'download') {
                    progress.fraction = msg.received / current.size;
                    state.subtitle = GLib.format_size(msg.received) + ' of ' + GLib.format_size(current.size);
                } else if (msg.event === 'verify') {
                    state.title = 'Checking the update';
                    state.subtitle = 'Verifying the package and version…';
                } else if (msg.event === 'ready') {
                    busy = true;
                    show('Installing ' + current.version, 'Preparing the backup…', null, 'Installing…');
                } else if (msg.event === 'step') state.subtitle = msg.message;
            });
            const result = await work.complete;
            if (closing) return;
            busy = false;
            if (!result) {
                show('Download cancelled', 'Nothing was installed.', 'install', 'Try again');
                return;
            }
            signOut.visible = highlights.visible = foot.visible = false;
            installed.title = 'Matrix Desktop ' + releaseLabel(build, current.version);
            installed.subtitle = 'Build ' + result.build + ' installed. Your current session is still running.';
            details.visible = false;
            show('Update installed', 'Save your work first. You can also sign out later.', 'logout', 'Sign out…');
        } catch (e) {
            busy = false;
            if (!closing) show('Couldn’t install the update', e.message, 'check', 'Check again');
        } finally { work = null; }
    }

    button.connect('clicked', () => {
        if (action === 'cancel') {
            work?.cancel();
            show('Cancelling…', 'Discarding the download.', null, 'Cancel');
        } else if (action === 'install') install();
        else if (action === 'check') lookup();
        else if (action === 'manual') openRelease();
        else if (action === 'logout') askToSignOut(window);
    });
    return page;
}
