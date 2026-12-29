import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import Gio from 'gi://Gio';
import Shell from 'gi://Shell';
import St from 'gi://St';
import {led} from './display.js';

const center=Clutter.ActorAlign.CENTER;
const keys=['cpu','gpu','ram','vram'];
const box=(style_class,vertical=false)=>new St.BoxLayout({style_class,
    orientation:vertical ? Clutter.Orientation.VERTICAL : Clutter.Orientation.HORIZONTAL});
const text=(style_class,value='')=>new St.Label({style_class,text:value,y_align:center});
const add=(parent,...items)=>items.forEach(item=>parent.add_child(item));
const button=(child,name,style_class,fn)=>{
    const hit=new St.Button({child,style_class,accessible_name:name,can_focus:true,
        track_hover:true,x_expand:true});
    hit.connect('clicked',fn);
    return hit;
};
const now=()=>GLib.get_monotonic_time()/1e6;
const percent=v=>Number.isFinite(v) ? Math.round(v)+'%' : '—';
const gib=v=>(v/1073741824).toFixed(1);
const heat=(s,key)=>Number.isFinite(s[key+'Temp']) ? s[key+'Temp']+'°' : '';
const scale=()=>St.ThemeContext.get_for_stage(global.stage).scale_factor;

function details(s,key) {
    if (s[key+'Total']) return gib(s[key+'Used'])+' / '+gib(s[key+'Total'])+' GiB';
    if (key==='gpu' && s.sleeping) return 'Asleep';
    if (Number.isFinite(s[key+'Fan'])) return s[key+'Fan']+' rpm';
    return '';
}

// Fixed pitch lamps give small changes some weight without jittering text.
// The last partial dot fades in proportion to the measured fraction.
function meter(key,monitor) {
    const a=new St.DrawingArea({style_class:'sys-meter',x_expand:true,y_align:center});
    a.connect('repaint',()=>{
        const cr=a.get_context();
        try {
            const [w,h]=a.get_surface_size();
            const cols=Math.max(1,Math.floor(w/(5*scale())));
            const step=w/cols;
            const v=monitor.level(key);
            const count=v===null ? 0 : v*cols/100;
            const active=monitor.selected===key;
            const r=Math.min(h/2,step*.30);
            for (let i=0;i<cols;i++) {
                const fill=Math.clamp(count-i,0,1);
                const c=(v===null ? .095 : .21)+.76*fill;
                if (active && fill) cr.setSourceRGB(c,.21+.07*fill,.21);
                else cr.setSourceRGB(c,c,c);
                cr.arc((i+.5)*step,h/2,r,0,2*Math.PI);
                cr.fill();
            }
        } finally { cr.$dispose(); }
    });
    return a;
}

export class Monitor {
    constructor(drawer) {
        this.drawer=drawer;
        this.sample={};
        this.previous={};
        this.samples=[];
        this.progress=1;
        this.active=false;
        this.rows=[];
        this.fields={};
        this.selected=null;
        this.root=box('sys-detail',true);
        this.root.hide();
        this.root.reactive=this.root.can_focus=true;

        for (const key of keys) {
            const name=key.toUpperCase();
            const line=box('sys-line');
            const stat=text('sys-percent');
            const info=text('sys-info');
            const degrees=text('sys-degrees');
            const gauge=meter(key,this);
            add(line,text('sys-name',name),stat,gauge,info,degrees);
            const row=button(line,name+' history','sys-row',()=>this.explore(key));
            this.rows.push(row);
            this.root.add_child(row);
            this.fields[key]={row,stat,info,degrees,gauge};
        }

        this.chart=box('sys-chart',true);
        this.chart.hide();
        this.caption=text('sys-caption');
        this.graph=new St.DrawingArea({style_class:'sys-graph',x_expand:true});
        this.graph.connect('repaint',()=>this.draw());
        add(this.chart,this.graph,this.caption);
        this.root.add_child(this.chart);
        this.footer=box('sys-footer');
        this.footer.x_expand=true;
        this.back=button(led('back',19),'Back to island','tube-action',()=>this.leave());
        this.back.x_expand=false;
        this.heading=text('sys-heading','SYSTEM');
        this.heading.x_expand=true;
        add(this.footer,this.back,this.heading);
        // Ubuntu ships Resources. Its desktop ID changed between 26.04 and 26.10.
        const apps=Shell.AppSystem.get_default();
        const app=apps.lookup_app('org.gnome.SystemMonitor.desktop') ??
            apps.lookup_app('org.gnome.Resources.desktop') ??
            apps.lookup_app('net.nokyan.Resources.desktop');
        if (app) {
            const label=box('tube-inline');
            add(label,text('sys-process-label','Processes'),led('out',15));
            this.processes=button(label,'Open '+app.get_name(),'tube-inbox',()=>{
                drawer.close(false,true);
                app.activate();
            });
            this.processes.x_expand=false;
            this.footer.add_child(this.processes);
        }
        this.footer.hide();
        this.tween=new Clutter.Timeline({actor:drawer.surface,duration:265});
        this.tween.connect('new-frame',()=>{
            this.progress=1-(1-this.tween.get_progress())**3;
            this.repaint();
        });
        this.tween.connect('completed',()=>{this.progress=1;this.repaint();});
        this.root.connect('destroy',()=>this.stop());
    }

    leave() {
        this.drawer.select(this.returnPage ?? 'media',-1);
    }

    // Fade an entire line in over the last few pixels of travel. This keeps
    // the baseline intact even on a slow frame or a fast direction change.
    revealTo(bottom) {
        const s=scale();
        const reveal=(a,edge)=>{
            const t=Math.clamp(1+(bottom-edge)/(8*s),0,1);
            a.opacity=Math.round(255*t*t*(3-2*t));
        };
        for (const row of this.rows) reveal(row,row.y+row.height);
        if (this.chart.visible) reveal(this.caption,this.chart.y+this.caption.y+this.caption.height);
    }

    key(event) {
        const key=event.get_key_symbol();
        if (key===Clutter.KEY_BackSpace) {
            if (this.selected) this.explore(this.selected);
            else this.leave();
        } else if (key===Clutter.KEY_Up || key===Clutter.KEY_Down ||
            key===Clutter.KEY_Tab || key===Clutter.KEY_ISO_Left_Tab) {
            const reverse=key===Clutter.KEY_Up || !!(event.get_state() & Clutter.ModifierType.SHIFT_MASK);
            const items=[...this.rows,this.back,this.processes,this.drawer.pin].filter(a=>a?.mapped);
            const i=items.indexOf(global.stage.get_key_focus());
            if (items.length) items[(i===-1 ? reverse?items.length-1:0 :
                (i+(reverse?-1:1)+items.length)%items.length)].grab_key_focus();
        } else if (key===Clutter.KEY_Return && this.root.has_key_focus()) this.explore('cpu');
        else return false;
        return true;
    }

    sync(detail) {
        const was=this.root.visible;
        const focus=global.stage.get_key_focus();
        if (was && !detail) {
            if (focus && (this.root.contains(focus)||this.footer.contains(focus)))
                global.stage.set_key_focus(null);
            this.selected=null;
            this.chart.hide();
            this.chart.remove_all_transitions();
        }
        this.root.visible=this.footer.visible=detail;
        if (this.drawer.opened && detail) {
            if (!was) this.root.grab_key_focus();
            if (!this.active) this.start();
            if (!St.Settings.get().enable_animations && this.tween.is_playing()) {
                this.tween.stop();
                this.progress=1;
                this.repaint();
            }
        } else this.stop();
    }

    start() {
        this.active=true;
        this.samples=[];
        this.sample=this.previous={};
        this.failed=false;
        this.present();
        const file=this.drawer.owner.dir.get_child('sensors.py').get_path();
        try {
            const worker=this.worker=Gio.Subprocess.new(['/usr/bin/python3','-I','-B',file],
                Gio.SubprocessFlags.STDOUT_PIPE);
            const cancel=this.cancel=new Gio.Cancellable();
            const pipe=new Gio.DataInputStream({base_stream:worker.get_stdout_pipe()});
            const read=()=>pipe.read_line_async(GLib.PRIORITY_DEFAULT,cancel,(stream,res)=>{
                try {
                    const [line]=stream.read_line_finish_utf8(res);
                    if (this.worker!==worker) return;
                    if (!line || line.length>2048) throw Error('Missing system sample');
                    this.update(JSON.parse(line));
                    read();
                } catch (e) {
                    if (this.worker===worker) this.unavailable(e);
                }
            });
            read();
            this.watchdog();
        } catch (e) { this.unavailable(e); }
    }

    watchdog() {
        this.drawer.after('sensor-timeout',5000,()=>this.unavailable(Error('Sensor timeout')));
    }

    unavailable(e) {
        this.stop();
        this.active=this.failed=true;
        this.previous=this.sample={};
        this.present();
        console.warn('Matrix system monitor: '+e.message);
    }

    stop() {
        if (!this.active) return;
        this.active=false;
        this.drawer.cancel('sensor-timeout');
        this.tween.stop();
        this.progress=1;
        const worker=this.worker;
        this.worker=null;
        this.cancel?.cancel();
        this.cancel=null;
        worker?.force_exit();
    }

    update(sample) {
        this.watchdog();
        const t=now();
        this.samples.push({...sample,t});
        while (this.samples.length && this.samples[0].t<t-60) this.samples.shift();
        this.previous=this.sample;
        this.sample=sample;
        this.tween.stop();
        this.progress=1;
        if (St.Settings.get().enable_animations && keys.some(key=>
            Number.isFinite(sample[key]) && Math.abs(sample[key]-this.previous[key])>.4)) {
            this.progress=0;
            this.tween.start();
        }
        this.present();
    }

    level(key) {
        const end=this.sample[key], start=this.previous[key];
        if (!Number.isFinite(end)) return null;
        return Number.isFinite(start) ? start+(end-start)*this.progress : end;
    }

    repaint() {
        if (!this.active || !this.root.visible) return;
        for (const f of Object.values(this.fields)) f.gauge.queue_repaint();
    }

    present() {
        const s=this.sample;
        for (const key of keys) {
            const f=this.fields[key];
            const amount=percent(s[key]);
            const temp=heat(s,key);
            const info=details(s,key);
            f.stat.text=amount;
            f.degrees.text=temp ? temp+'C' : '';
            f.info.text=info;
            f.row.checked=key===this.selected;
            const summary=[key.toUpperCase(),amount,info,temp?temp+'C':''].filter(Boolean).join(' ');
            f.row.accessible_name=summary+', toggle history';
            // This hue is an indicator of relative warmth, never an alarm.
            const strength=Math.clamp((s[key+'Temp']-(key==='ram'?40:55))/(key==='ram'?25:40),0,1);
            if (temp) {
                const color='color: rgb('+Math.round(177+78*strength)+','+
                    Math.round(177-92*strength)+','+Math.round(177-107*strength)+');';
                if (color!==f.color) {
                    f.color=color;
                    f.degrees.style=color;
                }
            }
        }
        this.heading.text=this.failed?'NO DATA':'SYSTEM';
        this.repaint();
        if (this.selected) this.describe();
    }

    explore(key) {
        this.selected=key===this.selected ? null : key;
        const chart=this.chart;
        const visible=!!this.selected;
        chart.remove_all_transitions();
        if (visible) chart.show();
        this.present();
        if (St.Settings.get().enable_animations) {
            if (visible) {
                chart.translation_y=-5*scale();
                chart.opacity=0;
            }
            chart.ease({opacity:visible?255:0,translation_y:visible?0:-4*scale(),duration:visible?230:105,
                mode:Clutter.AnimationMode.EASE_OUT_CUBIC,
                onComplete:()=>{
                    if (!this.selected) {
                        chart.hide();
                        this.drawer.fit();
                    }
                }});
        } else {
            chart.visible=visible;
            chart.opacity=255;
            chart.translation_y=0;
        }
        this.drawer.fit();
    }

    describe() {
        const key=this.selected;
        const s=this.sample;
        const available=Number.isFinite(s[key]);
        if (available!==this.graph.visible) {
            this.graph.visible=available;
            this.drawer.fit();
        }
        if (!available) {
            this.caption.text=s.sleeping ? 'GPU asleep' : s.driver==='nouveau' && key==='gpu' ?
                'Nouveau isn’t reporting GPU load or temperature.' : 'Reading unavailable';
            return;
        }
        const values=this.samples.map(item=>item[key]).filter(Number.isFinite);
        const peak=Math.max(...values);
        const temps=this.samples.map(item=>item[key+'Temp']).filter(Number.isFinite);
        const elapsed=this.samples.at(-1).t-this.samples[0].t;
        this.span=Math.min(60,Math.max(10,elapsed));
        const legend=temps.length ? '    <span foreground="#ff6559">●  '+Math.max(...temps)+'°C</span>' : '';
        this.caption.clutter_text.set_markup(key.toUpperCase()+'   ·   '+Math.round(this.span)+
            ' s       Peak    <span foreground="#fafafa">●  '+percent(peak)+'</span>'+legend);
        this.graph.queue_repaint();
    }

    draw() {
        const a=this.graph, cr=a.get_context();
        try {
            if (!this.selected || !this.samples.length) return;
            const [w,h]=a.get_surface_size();
            const step=w/61;
            const baseline=h-3*scale();
            const end=this.samples.at(-1).t;
            const radius=Math.min(step*.24,1.7*scale());
            const dot=(x,y,r)=>{cr.arc(x,y,r,0,Math.PI*2);cr.fill();};
            cr.setSourceRGB(.23,.23,.23);
            for (let i=0;i<=60;i++) dot((i+.5)*step,baseline,radius*(i%10===0?1:.54));
            for (const item of this.samples) {
                const n=item[this.selected];
                if (!Number.isFinite(n)) continue;
                const x=(60.5+60*(item.t-end)/this.span)*step;
                const y=baseline-(baseline-3*scale())*n/100;
                cr.setSourceRGB(.35,.35,.35);
                for (let k=baseline-4*scale();k>y+3*scale();k-=4*scale())
                    dot(x,k,radius*.55);
                const head=item===this.samples.at(-1);
                const temp=item[this.selected+'Temp'];
                if (Number.isFinite(temp)) {
                    cr.setSourceRGB(1,.32,.25);
                    dot(x,baseline-(baseline-3*scale())*Math.min(temp/100,1),radius*(head?1.42:.85));
                }
                cr.setSourceRGB(.95,.95,.93);
                dot(x,y,radius*(head?1.55:1));
            }
        } finally { cr.$dispose(); }
    }
}
