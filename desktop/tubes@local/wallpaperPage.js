import GObject from 'gi://GObject';
import Adw from 'gi://Adw?version=1';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Gtk from 'gi://Gtk?version=4.0';
import GdkPixbuf from 'gi://GdkPixbuf';
import {artwork,applyImage,background,collection,folder,imageKey,rotateFrom,selected} from './wallpapers.js';

// Sample only a thumbnail. Prefer dark, low-detail areas on either side,
// accounting for GNOME's centered zoom crop and the island above the clock.
export function quietSpot(image,aspect) {
    const w=image.width,h=image.height,scale=Math.min(w/aspect,h);
    const pixels=image.get_pixels();
    let best=Infinity,spot=[.76,.24];
    for (const y of [.24,.44,.64,.75]) {
        for (const x of [.77,.23]) {
            let total=0,square=0,n=0;
            for (let j=-4;j<=4;j++) {
                for (let i=-6;i<=6;i++) {
                    const u=Math.floor(w/2+(x-.5+i*.02)*scale*aspect);
                    const v=Math.floor(h/2+(y-.5+j*.02)*scale);
                    const a=v*image.rowstride+u*image.n_channels;
                    const light=.21*pixels[a]+.72*pixels[a+1]+.07*pixels[a+2];
                    total+=light;
                    square+=light*light;
                    n++;
                }
            }
            const mean=total/n;
            const score=mean+Math.sqrt(Math.max(0,square/n-mean*mean));
            if (score<best) { best=score; spot=[x,y]; }
        }
    }
    return spot;
}

export function useLocal(file,settings,bg,monitor,cancel,done) {
    if (!file?.is_native() || file.query_file_type(Gio.FileQueryInfoFlags.NONE,cancel)!==Gio.FileType.REGULAR) {
        done(Error('Choose a local picture.'));
        return;
    }
    file.read_async(GLib.PRIORITY_DEFAULT,cancel,(source,result)=>{
        let stream;
        try { stream=source.read_finish(result); }
        catch (error) { done(error); return; }
        GdkPixbuf.Pixbuf.new_from_stream_at_scale_async(stream,240,160,true,cancel,(_,res)=>{
            try {
                const image=GdkPixbuf.Pixbuf.new_from_stream_finish(res);
                if (cancel.is_cancelled()) return;
                const point=quietSpot(image,monitor.width/monitor.height);
                applyImage(bg,file);
                settings.set_value('wallpaper-custom',new GLib.Variant('(sdd)',[imageKey(file.get_uri()),...point]));
                rotateFrom(settings,0);
                done(null);
            } catch (error) { done(error); }
            finally { stream.close_async(GLib.PRIORITY_DEFAULT,null,null); }
        });
    });
}

export function addWallpapers(window,settings) {
    const page=new Adw.PreferencesPage({name:'wallpaper',title:'Wallpaper',icon_name:'preferences-desktop-wallpaper-symbolic'});
    window.add(page);
    const bg=background();
    const monitor=()=>window.get_display().get_monitor_at_surface(window.get_surface())?.get_geometry()
        ?? {width:1920,height:1080};
    const group=new Adw.PreferencesGroup();
    page.add(group);
    const modes=[0,1,7];
    const frequency=new Adw.ComboRow({title:'Change wallpaper',model:Gtk.StringList.new(['Keep fixed','Daily','Weekly'])});
    group.add(frequency);
    const local=new Adw.ActionRow({title:'Custom picture',use_markup:false,subtitle_lines:1});
    const browse=new Gtk.Button({label:'Choose…',valign:Gtk.Align.CENTER});
    local.add_suffix(browse);
    local.activatable_widget=browse;
    group.add(local);
    const gallery=new Adw.PreferencesGroup({title:'Nightshift',
        description:'Drag the desktop clock to save a position for each picture. Right-click the clock to reset it.'});
    page.add(gallery);
    const grid=new Gtk.Grid({column_homogeneous:true,column_spacing:10,row_spacing:10});
    gallery.add(grid);
    const choices=new Map();
    let syncing=false,cancel=null;
    const refresh=()=>{
        syncing=true;
        const active=selected(bg);
        const uri=bg.get_string('picture-uri');
        const period=settings.get_value('wallpaper-cycle').deepUnpack()[0];
        frequency.selected=active ? Math.max(0,modes.indexOf(period)) : 0;
        frequency.subtitle=period && active ? 'Rotates through Nightshift at midnight.' :
            'Daily and weekly rotation use the Nightshift collection.';
        local.subtitle=uri.startsWith('file:') && settings.get_value('wallpaper-custom').deepUnpack()[0]===imageKey(uri)
            ? Gio.File.new_for_uri(uri).get_basename() : 'Use an image on this computer.';
        for (const [item,button] of choices) button.active=item===active;
        syncing=false;
    };
    const report=()=>window.add_toast(new Adw.Toast({title:'Couldn’t set the wallpaper. Choose a readable local image.'}));
    const pick=item=>{
        cancel?.cancel();
        try { applyImage(bg,artwork(item,monitor())); }
        catch { report(); refresh(); return false; }
        return true;
    };
    collection.forEach((item,i)=>{
        const button=new Gtk.ToggleButton({css_classes:['night-tile'],tooltip_text:item.name});
        const tile=new Gtk.Box({orientation:Gtk.Orientation.VERTICAL,spacing:5});
        const picture=Gtk.Picture.new_for_file(folder.get_child(item.id+'.jpg'));
        picture.content_fit=Gtk.ContentFit.COVER;
        picture.can_shrink=true;
        picture.height_request=76;
        picture.add_css_class('night-photo');
        picture.overflow=Gtk.Overflow.HIDDEN;
        tile.append(picture);
        const caption=new Gtk.Box({spacing:6,margin_start:5,margin_end:5});
        caption.append(new Gtk.Label({label:item.id,css_classes:['dim-label','numeric']}));
        caption.append(new Gtk.Label({label:item.name,xalign:0,hexpand:true,ellipsize:3}));
        const mark=new Gtk.Image({icon_name:'object-select-symbolic',css_classes:['accent']});
        button.bind_property('active',mark,'visible',GObject.BindingFlags.SYNC_CREATE);
        caption.append(mark);
        tile.append(caption);
        button.child=tile;
        button.connect('clicked',()=>{
            if (syncing) return;
            if (pick(item)) rotateFrom(settings,settings.get_value('wallpaper-cycle').deepUnpack()[0]);
            refresh();
        });
        grid.attach(button,i%3,Math.floor(i/3),1,1);
        choices.set(item,button);
    });
    frequency.connect('notify::selected',()=>{
        if (syncing) return;
        const days=modes[frequency.selected];
        if (days && !selected(bg) && !pick(collection[0])) return;
        rotateFrom(settings,days);
        refresh();
    });
    browse.connect('clicked',()=>{
        cancel?.cancel();
        const job=new Gio.Cancellable();
        cancel=job;
        const filter=new Gtk.FileFilter({name:'Pictures'});
        filter.add_pixbuf_formats();
        const filters=Gio.ListStore.new(Gtk.FileFilter);
        filters.append(filter);
        const dialog=new Gtk.FileDialog({title:'Choose a wallpaper',filters});
        dialog.open(window,job,(picker,result)=>{
            let file;
            try { file=picker.open_finish(result); }
            catch (error) {
                if (!job.is_cancelled() && !error.matches(Gtk.DialogError,Gtk.DialogError.DISMISSED)) report();
                return;
            }
            useLocal(file,settings,bg,monitor(),job,error=>{
                if (job.is_cancelled()) return;
                if (error) report();
                refresh();
            });
        });
    });
    const signals=[[settings,settings.connect('changed::wallpaper-cycle',refresh)],
        [bg,bg.connect('changed::picture-uri',refresh)],[bg,bg.connect('changed::picture-uri-dark',refresh)]];
    window.connect('close-request',()=>{
        cancel?.cancel();
        for (const [obj,id] of signals.splice(0)) obj.disconnect(id);
        return false;
    });
    refresh();
}
