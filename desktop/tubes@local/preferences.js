import {guardMode} from './guard.js';
import {addWallpapers} from './wallpaperPage.js';
import {hasSongWorker} from './playbackSync.js';
import {addUpdates} from './updatePage.js';
import Adw from 'gi://Adw?version=1';
import Gio from 'gi://Gio';
import GioUnix from 'gi://GioUnix';
import GLib from 'gi://GLib';
import Gtk from 'gi://Gtk?version=4.0';

const css=`
.night-tile { border-radius: 12px; border: 2px solid transparent; padding: 3px 3px 6px; font-size: 0.91em; }
.night-photo { border-radius: 8px; }
.night-tile:checked { border-color: var(--accent-color); }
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

function dockRows(group, window, settings, toggle) {
    const enabled=toggle(group,'dock-enabled','Show Matrix dock',
        'Turning this off keeps your launcher and pins.');
    const shell=new Gio.Settings({schema_id:'org.gnome.shell'});
    function conflict() {
        const others=shell.get_strv('enabled-extensions').filter(id=>!shell.get_strv('disabled-extensions').includes(id));
        const conflict=others.includes('dash-to-dock@micxgx.gmail.com') ? 'Dash to Dock' :
            others.includes('dash-to-panel@jderose9.github.com') ? 'Dash to Panel' : null;
        enabled.subtitle=conflict && !shell.get_boolean('disable-user-extensions') ?
            conflict+' is enabled. Turn off the Matrix dock to avoid overlap.' :
            'Turning this off keeps your launcher and pins.';
    }
    const monitors=['enabled-extensions','disabled-extensions','disable-user-extensions']
        .map(k=>shell.connect('changed::'+k,conflict));
    conflict();
    const options=new Adw.ExpanderRow({title:'Intelligent autohide'});
    group.add(options);
    const modes=[
        ['desktop','Desktop only','Hide when an app is visible on the main display.'],
        ['all','All windows','Hide when any window overlaps the dock.'],
        ['focused','Focused app','Hide for overlapping windows of the focused app.'],
        ['maximized','Maximized windows','Hide for maximized windows on the main display.'],
        ['always','Always on top','Keep visible outside fullscreen apps.'],
        ['edge','Edge only','Stay hidden until revealed at the bottom edge.'],
    ];
    const mode=new Adw.ComboRow({title:'Dodge windows',
        model:Gtk.StringList.new(modes.map(([,name])=>name))});
    options.add_row(mode);
    const reveal=toggle(options,'dock-autohide','Reveal at bottom edge',
        'Move the pointer to the bottom center of the main display.');
    const fullscreen=toggle(options,'dock-fullscreen','Allow in fullscreen');
    const pressure=toggle(options,'dock-pressure','Push to show',
        'Press against the edge instead of hovering.');
    const spin=(key,title,step=.05)=>{
        const [min,max]=settings.settings_schema.get_key(key).get_range().deep_unpack()[1].deep_unpack();
        const row=Adw.SpinRow.new_with_range(min,max,step);
        row.title=title;
        row.digits=step===1 ? 0 : 2;
        settings.bind(key,row,'value',Gio.SettingsBindFlags.NO_SENSITIVITY);
        options.add_row(row);
        return row;
    };
    const threshold=spin('dock-pressure-threshold','Pressure threshold',1);
    toggle(options,'dock-urgent','Show for urgent notifications',
        'Briefly reveal the dock when an app requests attention.');
    spin('dock-animation','Animation duration (s)');
    spin('dock-hide-delay','Hide delay (s)');
    const delay=spin('dock-show-delay','Show delay (s)');
    const timings=['dock-animation','dock-hide-delay','dock-show-delay','dock-pressure-threshold'];
    const reset=new Adw.ActionRow({title:'Reset timing and pressure',
        subtitle:'Keep the current reveal and window settings.'});
    const defaults=new Gtk.Button({label:'Reset',valign:Gtk.Align.CENTER});
    reset.add_suffix(defaults);
    reset.activatable_widget=defaults;
    options.add_row(reset);
    const different=k=>settings.is_writable(k) && !settings.get_value(k).equal(settings.get_default_value(k));
    const updateReset=()=>{ defaults.sensitive=timings.some(different); };
    const watches=timings.map(k=>settings.connect('changed::'+k,updateReset));
    updateReset();
    defaults.connect('clicked',()=>{
        const before=timings.filter(different).map(k=>[k,settings.get_value(k)]);
        for (const [key] of before) settings.reset(key);
        const toast=new Adw.Toast({title:'Restored dock timing and pressure',button_label:'Undo'});
        toast.connect('button-clicked',()=>{
            for (const [key,value] of before) {
                if (settings.get_user_value(key)===null) settings.set_value(key,value);
            }
        });
        window.add_toast(toast);
    });
    const refresh=()=>{
        options.sensitive=enabled.active;
        fullscreen.sensitive=reveal.active && settings.is_writable('dock-fullscreen');
        pressure.sensitive=reveal.active && settings.is_writable('dock-pressure');
        delay.sensitive=reveal.active && settings.is_writable('dock-show-delay');
        threshold.sensitive=reveal.active && pressure.active && settings.is_writable('dock-pressure-threshold');
        const [key,name,description]=modes[mode.selected];
        options.subtitle=name;
        mode.subtitle=key==='edge' && !reveal.active ?
            'Turn on edge reveal to hide the dock.' : description;
    };
    const read=()=>{
        const value=settings.get_string('dock-dodge');
        mode.selected=modes.findIndex(([key])=>key===value);
    };
    settings.bind_writable('dock-dodge',mode,'sensitive',false);
    read();
    const id=settings.connect('changed::dock-dodge',read);
    window.connect('close-request',()=>{
        settings.disconnect(id);
        for (const watch of watches) settings.disconnect(watch);
        for (const watch of monitors) shell.disconnect(watch);
        return false;
    });
    mode.connect('notify::selected',()=>{
        // Never echo a change from a different Settings window back to
        // the backend. Its next selection may already be in flight.
        const key=modes[mode.selected][0];
        if (settings.get_string('dock-dodge')!==key) {
            if (key==='edge' && !reveal.active && reveal.sensitive) reveal.active=true;
            settings.set_string('dock-dodge',key);
        }
        refresh();
    });
    for (const row of [enabled,reveal,pressure]) row.connect('notify::active',refresh);
    refresh();
}

function panelHeight(group,settings) {
    const key='island-panel-height';
    const [lower,upper]=settings.settings_schema.get_key(key).get_range().deep_unpack()[1].deep_unpack();
    const normal=settings.get_default_value(key).get_int32();
    const row=new Adw.ActionRow({title:'Panel height'});
    const adjustment=new Gtk.Adjustment({lower,upper,step_increment:1,page_increment:4});
    const slider=new Gtk.Scale({adjustment,round_digits:0,digits:0,width_request:170,
        valign:Gtk.Align.CENTER,tooltip_text:'Panel height in pixels'});
    slider.add_mark(normal,Gtk.PositionType.BOTTOM,null);
    const reset=new Gtk.Button({icon_name:'edit-undo-symbolic',css_classes:['flat','circular'],
        valign:Gtk.Align.CENTER,tooltip_text:'Reset panel height to '+normal+' px'});
    reset.connect('clicked',()=>settings.reset(key));
    const refresh=()=>{
        row.subtitle=adjustment.value+' px';
        reset.sensitive=adjustment.value!==normal && slider.sensitive;
    };
    adjustment.connect('value-changed',refresh);
    slider.connect('notify::sensitive',refresh);
    settings.bind(key,adjustment,'value',Gio.SettingsBindFlags.NO_SENSITIVITY);
    settings.bind_writable(key,slider,'sensitive',false);
    refresh();
    row.add_suffix(slider);
    row.add_suffix(reset);
    row.activatable_widget=slider;
    group.add(row);
}

export function fillWindow(window,settings,updateOptions) {
    const provider=new Gtk.CssProvider();
    provider.load_from_string(css);
    const display=window.get_display();
    Gtk.StyleContext.add_provider_for_display(display,provider,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION);
    window.add_css_class('matrix-preferences');
    window.title='Matrix Settings';
    // Leave room for the floating panel above a centered window on
    // small laptop displays, even at the tallest panel setting.
    const monitors=display.get_monitors();
    let height=730;
    for (let i=0;i<monitors.get_n_items();i++)
        height=Math.min(height,monitors.get_item(i).get_geometry().height-132);
    window.set_default_size(610,Math.max(460,height));
    window.search_enabled=true;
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
        if (parent instanceof Adw.ExpanderRow) parent.add_row(row);
        else parent.add(row);
        return row;
    };
    iconPicker(page,settings);
    dockRows(group('Dock'),window,settings,toggle);
    const island=group('Island');
    panelHeight(island,settings);
    toggle(island,'island-hide-maximized','Hide over maximized windows',
        'Reveal at the top edge. The island never resizes windows.');
    toggle(island,'island-full-redraw','Reduce overlay flicker',
        'Redraw full frames for the island, dock and screenshot confirmations. This can use more power.');
    const mode=guardMode();
    if (mode==='matrix')
        toggle(group('QuietGuard'),'quietguard-enabled','File activity alerts',
            'During desktop use, warn when a hidden sample opens or many files move or disappear in Documents, Downloads, Pictures or Desktop. Alerts stay local.');
    else if (mode==='standalone')
        group('QuietGuard').add(new Adw.ActionRow({title:'Managed by your existing QuietGuard installation',
            subtitle:'Matrix leaves your current protection in place.'}));
    const keyboard=GioUnix.DesktopAppInfo.new('io.github.mttcn83.ContextPC.desktop');
    if (keyboard) {
        const row=new Adw.ActionRow({title:'Context PC',subtitle:'Autocorrect, Backspace and typing preferences',activatable:true});
        row.add_suffix(new Gtk.Image({icon_name:'go-next-symbolic'}));
        row.connect('activated',()=>{
            try { keyboard.launch([],null); }
            catch (error) { window.add_toast(new Adw.Toast({title:error.message})); }
        });
        group('Keyboard').add(row);
    }
    const lyrics=group('Lyrics');
    const enabled=toggle(lyrics,'lyrics-enabled','Show lyrics','Open from the player or press Super + Shift + Y.');
    const lookup=toggle(lyrics,'lyrics-online','Find missing lyrics online',
        'Send song details to lyric providers. Audio stays local.');
    const present=hasSongWorker();
    const model=toggle(lyrics,'lyrics-model','Match lyrics to the vocals',present ?
        'Pico Scribe Song CPU runs locally with the audio sources below.' :
        'Install Pico Scribe Song in Matrix Setup. The CPU needs VNNI support.',present);
    const check=toggle(lyrics,'lyrics-check-timing','Start with matching timestamps',
        'Match the intro and recheck later verses. Turn off to use audio alone.');
    const sources=group('Audio sources');
    sources.description='Live matching runs only while Lyrics is open. Browsers can mix sound from multiple tabs.';
    toggle(sources,'lyrics-local-worker','Matching local files','Use a trusted copy of the song to time every line.');
    toggle(sources,'lyrics-spotify-output','Spotify desktop');
    toggle(sources,'lyrics-brave-output','Brave','Includes all audible tabs sharing the same stream.');
    toggle(sources,'lyrics-other-outputs','Other supported players','Includes Firefox, Chromium, VLC and Rhythmbox.');
    addWallpapers(window,settings);
    addUpdates(window,updateOptions);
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
