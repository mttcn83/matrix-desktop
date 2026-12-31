// Shared by the Shell and the standalone preferences process. Only read the
// short catalogue in Shell. GNOME owns decoding and displaying the artwork.
import GLib from 'gi://GLib';
import Gio from 'gi://Gio';

export const folder=Gio.File.new_for_uri(import.meta.url).get_parent().get_child('nightshift');
export const collection=JSON.parse(new TextDecoder().decode(folder.get_child('catalog.json').load_contents(null)[1]));
export const background=()=>new Gio.Settings({schema_id:'org.gnome.desktop.background'});
export const dayNumber=(date=new Date())=>Math.floor(Date.UTC(
    date.getFullYear(),date.getMonth(),date.getDate())/86400000);

export function artwork(item,monitor) {
    const height=monitor && monitor.width/monitor.height<1.69 ? 2400 : 2160;
    return folder.get_child(item.id+'-'+height+'.png');
}

export function selected(bg) {
    const uri=bg.get_string('picture-uri');
    if (bg.get_string('picture-uri-dark')!==uri || !uri.startsWith(folder.get_uri()+'/')) return null;
    return collection.find(item=>[2160,2400].some(h=>
        uri===folder.get_child(item.id+'-'+h+'.png').get_uri())) ?? null;
}

export function applyImage(bg,file) {
    if (!file.is_native() || !file.query_exists(null)) throw Error('Image unavailable');
    const keys=['picture-uri','picture-uri-dark','picture-options'];
    if (!keys.every(k=>bg.is_writable(k))) throw Error('Desktop background is locked');
    bg.delay();
    if (!keys.every(k=>bg.set_string(k,k==='picture-options' ? 'zoom' : file.get_uri()))) {
        bg.revert();
        throw Error('Could not change background');
    }
    bg.apply();
}

export function rotateFrom(settings,days,today=dayNumber()) {
    settings.set_value('wallpaper-cycle',new GLib.Variant('(ii)',[days,days ? today : 0]));
}

// Advance by elapsed local calendar days. Reopening Shell doesn't restart a
// week. Sleep, daylight saving and skipped days never trigger a burst of writes.
export function advance(settings,bg,monitor,today=dayNumber()) {
    const [period,start]=settings.get_value('wallpaper-cycle').deepUnpack();
    if (![1,7].includes(period)) return;
    const item=selected(bg);
    if (!item) {
        rotateFrom(settings,0);
        return;
    }
    if (today<start || !start) {
        rotateFrom(settings,period,today);
        return;
    }
    const steps=Math.floor((today-start)/period);
    if (steps===0) return;
    const next=collection[(collection.indexOf(item)+steps)%collection.length];
    applyImage(bg,artwork(next,monitor));
    rotateFrom(settings,period,start+steps*period);
}

export function layout(settings,bg) {
    const item=selected(bg);
    if (item) return item;
    const [id,x,y]=settings.get_value('wallpaper-custom').deepUnpack();
    const uri=bg.get_string('picture-uri');
    if (id && uri===bg.get_string('picture-uri-dark') && id===imageKey(uri))
        return {id,clock:[x,y]};
    return null;
}

export const imageKey=uri=>'file-'+GLib.compute_checksum_for_string(GLib.ChecksumType.SHA256,uri,-1);

export function position(settings,item) {
    if (!item) return settings.get_value('clock-position').deepUnpack();
    return settings.get_value('wallpaper-positions').deepUnpack()[item.id] ?? item.clock;
}

export function savePosition(settings,item,point) {
    if (!item) {
        if (point) settings.set_value('clock-position',new GLib.Variant('(dd)',point));
        else settings.reset('clock-position');
        return;
    }
    const saved=settings.get_value('wallpaper-positions').deepUnpack();
    if (point) saved[item.id]=point;
    else delete saved[item.id];
    settings.set_value('wallpaper-positions',new GLib.Variant('a{s(dd)}',saved));
}
