import Clutter from 'gi://Clutter';
import {advance, artwork, applyImage, background, layout, position, rotateFrom, savePosition, selected} from './wallpapers.js';
import St from 'gi://St';

// Seven scan lines per digit. The colon uses a narrower advance.
const digits = [
    [14,17,17,17,17,17,14],[4,12,20,4,4,4,14],
    [14,17,1,2,4,8,31],[30,1,1,14,1,1,30],
    [2,6,10,18,31,2,2],[31,16,16,30,1,1,30],
    [6,8,16,30,17,17,14],[31,1,2,4,8,8,8],
    [14,17,17,14,17,17,14],[14,17,17,15,1,2,12],
];

export function matrixClock(led=false) {
    const actor = new St.DrawingArea({accessible_name:'Clock'});
    const roll = new Clutter.Timeline({actor, duration:led ? 290 : 460});
    let previous = '', current = '';
    actor.showTime = (text,animate=true)=>{
        if (current===text) return;
        if (roll.is_playing()) roll.stop();
        previous = current;
        current = text;
        actor.accessible_name = text;
        if (animate && actor.mapped && previous && St.Settings.get().enable_animations)
            roll.start();
        actor.queue_repaint();
    };
    roll.connect('new-frame',()=>actor.queue_repaint());
    roll.connect('completed',()=>actor.queue_repaint());
    actor.connect('destroy',()=>roll.stop());
    actor.connect('repaint',area=>{
        const ctx=area.get_context();
        const [width,height]=area.get_surface_size();
        const pitch=Math.min(width/(current.length>5?32:26),height/7);
        const t=roll.is_playing() ? roll.get_progress() : 1;
        const count=Math.max(previous.length,current.length);
        const text=current.padStart(count);
        const old=previous.padStart(count);
        // Roll changed digits vertically. The rest stay fixed unless the hour
        // gains or loses a digit, when the whole display gently recenters.
        const progress=t*t*(3-2*t);
        const length=(previous.length||current.length)*(1-progress)+current.length*progress;
        let x=(width-((count-1)*6+2)*pitch)/2-3*(count-length)*pitch;
        const draw=(char,dy)=>{
            const separator=char===':';
            const grid=separator ? [0,0,1,0,1,0,0] : digits[Number(char)];
            if (char===' ' || !grid) return;
            ctx.setSourceRGB(...(led ? [1,1,1] : separator?[1,.235,.19]:[.96,.956,.93]));
            const columns=separator?1:5;
            for (let row=0;row<7;row++) {
                for (let column=0;column<columns;column++) {
                    if (!(grid[row] & (1<<(columns-1-column)))) continue;
                    ctx.newSubPath();
                    if (led) ctx.rectangle(x+(column+.13)*pitch,(row+.13+dy)*pitch,pitch*.74,pitch*.74);
                    else ctx.arc(x+(column+.5)*pitch,(row+.5+dy)*pitch,pitch*.403,0,Math.PI*2);
                }
            }
            ctx.fill();
        };
        for (let i=0;i<count;i++) {
            if (t===1 || old[i]===text[i]) draw(text[i],0);
            else {
                const phase=Math.clamp((t-.047*(count-i-1))/.80,0,1);
                const distance=8*phase*phase*(3-2*phase);
                draw(old[i],-distance);
                draw(text[i],8-distance);
            }
            x+=(text[i]===':'?2:6)*pitch;
        }
        ctx.$dispose();
    });
    return actor;
}
// Fractions of the primary monitor survive scale and resolution changes.
export class ClockPlacement {
    constructor(box, matrix, settings, glyph, listen) {
        this.box = box;
        box.track_hover = true;
        this.caption = box.get_last_child().get_last_child();
        this.glyph = glyph;
        glyph.track_hover = true;
        glyph.connect('notify::hover',()=>this.hint());
        box.connect('notify::hover',()=>this.hint());
        this.matrix = matrix;
        this.settings = settings;
        this.background=background();
        this.item=layout(settings,this.background);
        const changed=()=>{
            const next=layout(settings,this.background);
            if (!next && settings.get_value('wallpaper-cycle').deepUnpack()[0])
                rotateFrom(settings,0);
            if (next?.id===this.item?.id) return;
            this.item=next;
            if (this.monitor) this.place(this.monitor);
        };
        for (const key of ['picture-uri','picture-uri-dark'])
            listen(this.background,'changed::'+key,changed);
        listen(settings,'changed::wallpaper-custom',changed);
        box.reactive = true;
        box.connect('button-press-event', (_, event) => {
            if (event.get_button() === 3) {
                savePosition(settings,this.item,null);
                this.place(this.monitor);
                return true;
            }
            if (event.get_button() !== 1) return false;
            const [x, y] = event.get_coords();
            this.origin = [box.x - x, box.y - y];
            this.grab = global.stage.grab(box);
            this.hint();
            box.add_style_class_name('matrix-moving');
            box.ease({opacity:205,duration:100});
            return true;
        });
        box.connect('motion-event', (_, event) => {
            if (!this.grab) return false;
            const [x, y] = event.get_coords();
            this.move(x + this.origin[0], y + this.origin[1]);
            return true;
        });
        box.connect('button-release-event', (_, event) => {
            if (event.get_button() !== 1 || !this.grab) return false;
            const m = this.monitor;
            savePosition(settings,this.item,[
                (box.x + this.w / 2 - m.x) / m.width,
                (box.y + this.h / 2 - m.y) / m.height,
            ]);
            this.end();
            return true;
        });
        box.connect('notify::mapped', () => { if (!box.mapped) this.end(); });
    }

    hint() {
        const hint = this.box.hover && !this.glyph.hover && !this.grab;
        this.caption.text = hint ? 'Drag to move  ·  Right-click to reset' : this.date ?? '';
        if (hint) this.caption.add_style_class_name('hint');
        else this.caption.remove_style_class_name('hint');
    }

    end() {
        if (!this.grab) return;
        this.grab.dismiss();
        this.grab = null;
        this.hint();
        this.box.remove_style_class_name('matrix-moving');
        this.box.ease({opacity:255,duration:145});
    }

    move(x, y) {
        const m = this.monitor;
        const pad = 14 * this.scale;
        this.box.set_position(
            Math.round(Math.clamp(x,m.x+pad,m.x+m.width-this.w-pad)),
            Math.round(Math.clamp(y,m.y+60*this.scale,m.y+m.height-this.h-90*this.scale)));
    }

    calendarTick() {
        try {
            advance(this.settings,this.background,this.monitor);
        } catch (error) {
            rotateFrom(this.settings,0);
            console.warn('Matrix stopped wallpaper rotation: '+error.message);
        }
    }

    place(m) {
        this.end();
        this.monitor = m;
        this.scale = St.ThemeContext.get_for_stage(global.stage).scale_factor;
        const pitch = Math.max(5,Math.round(Math.min(m.width/175,m.height/98)));
        const dial = Math.round(11*pitch);
        this.glyph.set_size(dial,dial);
        this.caption.style = 'max-width: '+Math.floor(26*pitch/this.scale)+'px;';
        this.matrix.set_size(pitch*26, pitch*7);
        this.w = this.box.get_preferred_width(-1)[1];
        this.h = this.box.get_preferred_height(this.w)[1];
        const item=selected(this.background);
        if (item) {
            const file=artwork(item,m);
            if (file.get_uri()!==this.background.get_string('picture-uri')) {
                try { applyImage(this.background,file); }
                catch (error) { console.warn(error.message); }
            }
        }
        const [x,y] = position(this.settings,this.item);
        // Tubes Dark is square and zoom-cropped around the monitor center.
        // Keep the default clock clear of the 476px island plus a 26px gap.
        // Respect a saved position, including one on the left of the screen.
        const safeLeft = Math.min(m.width*.5+264*this.scale,m.width*.93-this.w);
        const left = x < 0 ? Math.max(.723*m.width-this.w/2,safeLeft) : m.width*x-this.w/2;
        const centerY = y < 0 ? .5 - .168 * m.width / m.height : y;
        this.move(m.x + left, m.y + m.height*centerY-this.h/2);
    }
}
