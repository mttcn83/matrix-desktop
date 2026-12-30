import {describeBuild, latestTag, localBuild, newerVersion, releases, runningBuild} from './updates.js';
import Adw from 'gi://Adw?version=1';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Gtk from 'gi://Gtk?version=4.0';

const css=`
@media (prefers-contrast: no-preference) {
  window.matrix-preferences {
    --window-bg-color: #0b0b0b; --window-fg-color: #f5f4ef;
    --card-bg-color: #191919; --card-fg-color: #f5f4ef;
    --headerbar-bg-color: #0b0b0b; --headerbar-fg-color: #f5f4ef;
    --accent-bg-color: #d82d20; --accent-color: #ff695d; --accent-fg-color: white;
    --view-bg-color: #111; --view-fg-color: #f5f4ef; --border-color: #303030;
    font-family: Geist, sans-serif;
  }
  .matrix-preferences .matrix-choice { background: #191919; border: 1px solid transparent; }
  .matrix-preferences .matrix-choice:hover { background: #252525; }
  .matrix-preferences .matrix-choice:checked { background: #202020; border-color: #ff5246; }
  .matrix-preferences .matrix-well { background: #070707; color: #f5f4ef; }
}
.matrix-preferences .matrix-choice { border-radius: 14px; padding: 12px 4px 10px; }
.matrix-preferences .matrix-well { border-radius: 99px; min-width: 52px; min-height: 52px; }
.matrix-preferences .matrix-choice label { font-weight: 550; }
.matrix-preferences .matrix-choice:checked label { font-weight: 700; }
`;

function terminalDots() {
    const icon=new Gtk.DrawingArea({content_width:36,content_height:36});
    icon.set_draw_func((_area,cr,w,h)=>{
        const step=Math.min(w,h)/15;
        cr.setSourceRGB(.97,.97,.95);
        for (let x=0;x<15;x++) {
            for (let y=1;y<=13;y++) {
                if (!(x===0 || x===14 || y===1 || y===13 ||
                    (x>=2 && x<=5 && Math.abs(y-7)===5-x) ||
                    (x>=7 && x<=11 && y===10))) continue;
                cr.newSubPath();
                cr.arc(w/2+(x-7)*step,h/2+(y-7)*step,.37*step,0,2*Math.PI);
            }
        }
        cr.fill();
    });
    return icon;
}

function iconPicker(page,settings) {
    const group=new Adw.PreferencesGroup({title:'Dock and launcher icons'});
    page.add(group);
    const actions=new Gio.SimpleActionGroup();
    actions.add_action(settings.create_action('icon-style'));
    group.insert_action_group('matrix',actions);
    const options=new Gtk.Box({homogeneous:true,spacing:10});
    group.add(options);
    let first=null;
    for (const [id,title,name] of [['matrix','Matrix',null],['mono','Mono','utilities-terminal-symbolic'],
        ['original','Original','org.gnome.Ptyxis']]) {
        const choice=new Gtk.ToggleButton({css_classes:['matrix-choice'],action_name:'matrix.icon-style',
            action_target:new GLib.Variant('s',id),tooltip_text:title});
        if (first) choice.set_group(first);
        first??=choice;
        const body=new Gtk.Box({orientation:Gtk.Orientation.VERTICAL,spacing:7});
        const well=new Gtk.CenterBox({css_classes:['matrix-well'],halign:Gtk.Align.CENTER});
        let icon;
        if (name) {
            const theme=Gtk.IconTheme.get_for_display(page.get_display());
            icon=new Gtk.Image({icon_name:theme.has_icon(name) ? name : 'utilities-terminal',pixel_size:34});
        } else icon=terminalDots();
        well.set_center_widget(icon);
        body.append(well);
        body.append(new Gtk.Label({label:title}));
        choice.child=body;
        options.append(choice);
    }
}

export function fillWindow(window,settings) {
    const provider=new Gtk.CssProvider();
    provider.load_from_string(css);
    const display=window.get_display();
    Gtk.StyleContext.add_provider_for_display(display,provider,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION);
    window.add_css_class('matrix-preferences');
    window.title='Matrix Settings';
    window.set_default_size(610,730);
    window.search_enabled=false;
    const icon='io.github.mttcn83.MatrixSettings';
    const page=new Adw.PreferencesPage({title:'Matrix',
        icon_name:Gtk.IconTheme.get_for_display(display).has_icon(icon) ? icon : 'preferences-system-symbolic'});
    window.add(page);
    const group=title=>{
        const result=new Adw.PreferencesGroup({title});
        page.add(result);
        return result;
    };
    const toggle=(parent,key,title,subtitle='',available=true)=>{
        const row=new Adw.SwitchRow({title,subtitle,use_markup:false,sensitive:available});
        if (available) settings.bind(key,row,'active',Gio.SettingsBindFlags.DEFAULT);
        parent.add(row);
        return row;
    };
    iconPicker(page,settings);
    const island=group('Island');
    toggle(island,'island-hide-maximized','Hide over maximized windows',
        'Reveal at the top edge. The island never resizes windows.');
    toggle(island,'island-full-redraw','Reduce island flicker',
        'Redrawing the full screen can use more power while the island is visible over apps.');
    const lyrics=group('Lyrics');
    const enabled=toggle(lyrics,'lyrics-enabled','Show lyrics','Open from the player or press Super + Shift + Y.');
    const lookup=toggle(lyrics,'lyrics-online','Find missing lyrics online',
        'Send song details to lyric providers. Audio stays local.');
    const runtime=GLib.build_filenamev([GLib.get_user_data_dir(),'tubes-matrix','pico']);
    const present=GLib.file_test(runtime+'/.venv/bin/python',GLib.FileTest.IS_EXECUTABLE) &&
        GLib.file_test(runtime+'/native/playback.py',GLib.FileTest.IS_REGULAR) &&
        GLib.file_test(runtime+'/Pico-Scribe-Song/dist/song/song-v1.zst',GLib.FileTest.IS_REGULAR);
    const model=toggle(lyrics,'lyrics-model','Match lyrics to the vocals',present ?
        'Use the English model with the audio sources below.' :
        'Select Pico Scribe Song in Matrix Setup to install the English model.',present);
    const check=toggle(lyrics,'lyrics-check-timing','Start with matching timestamps',
        'Match the intro and recheck later verses. Turn off to use audio alone.');
    const sources=group('Audio sources');
    sources.description='Live matching runs only while Lyrics is open. Browsers can mix sound from multiple tabs.';
    toggle(sources,'lyrics-local-worker','Matching local files','Use a trusted copy of the song to time every line.');
    toggle(sources,'lyrics-spotify-output','Spotify desktop');
    toggle(sources,'lyrics-brave-output','Brave','Includes all audible tabs sharing the same stream.');
    toggle(sources,'lyrics-other-outputs','Other supported players','Includes Firefox, Chromium, VLC and Rhythmbox.');
    buildRows(group('About Matrix'), window);
    const refresh=()=>{
        lookup.sensitive=enabled.active;
        model.sensitive=present && enabled.active;
        check.visible=sources.visible=present && enabled.active && model.active;
    };
    enabled.connect('notify::active',refresh);
    model.connect('notify::active',refresh);
    refresh();
    window.connect('close-request',()=>{
        Gtk.StyleContext.remove_provider_for_display(display,provider);
        return false;
    });
    return page;
}

function buildRows(group, window) {
    const local = localBuild();
    const cancel = new Gio.Cancellable();
    window.connect('close-request', () => {
        cancel.cancel();
        return false;
    });
    const status = new Adw.ActionRow({title: 'Matrix Desktop ' + local['version-name'],
        subtitle: 'Checking GNOME Shell…', use_markup: false});
    group.add(status);
    runningBuild(local.uuid, cancel).catch(() => null).then(info => {
        if (!cancel.is_cancelled()) status.subtitle = describeBuild(local, info);
    });

    const updates = new Adw.ActionRow({title: 'Check for updates', use_markup: false,
        subtitle: 'Contact GitHub only when you choose Check.'});
    const check = new Gtk.Button({label: 'Check', valign: Gtk.Align.CENTER});
    updates.add_suffix(check);
    updates.activatable_widget = check;
    group.add(updates);
    let available = null;
    check.connect('clicked', async () => {
        if (available) {
            const launcher = new Gtk.UriLauncher({uri: releases});
            launcher.launch(window, cancel, (source, response) => {
                try { source.launch_finish(response); }
                catch {
                    if (!cancel.is_cancelled()) updates.subtitle = 'Could not open the release page. Try again.';
                }
            });
            return;
        }
        check.sensitive = false;
        updates.subtitle = 'Checking GitHub…';
        try {
            const tag = await latestTag(cancel);
            if (cancel.is_cancelled()) return;
            available = newerVersion(local['version-name'], tag);
            updates.subtitle = available ? available + ' is available. Review changes and downloads.' :
                'No newer release available.';
            check.label = available ? 'View release' : 'Check again';
        } catch {
            if (!cancel.is_cancelled()) {
                updates.subtitle = 'Could not reach the release feed. Try again later.';
                check.label = 'Retry';
            }
        } finally {
            if (!cancel.is_cancelled()) check.sensitive = true;
        }
    });
}
