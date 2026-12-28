import St from 'gi://St';
import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';

// A visitor in the empty results pane. No idle animation or pointer polling.
const outline = [
    '  #               #  ',
    '  ##             ##  ',
    '  # #           # #  ',
    '  #  #         #  #  ',
    '  #   #########   #  ',
    '  #               #  ',
    ' #                 # ',
    ' #                 # ',
    '#                   #',
    '#                   #',
    '#                   #',
    '#                   #',
    ' #                 # ',
    ' #                 # ',
    '  ##             ##  ',
    '    ###       ###    ',
    '       #######       ',
];
const heart = [0x36,0x7f,0x7f,0x3e,0x1c,0x08];

export function visitor(height) {
    const face=new St.DrawingArea({style:'width: '+height+'px; height: '+height+'px;'});
    const cat=new St.Button({child:face,x_align:Clutter.ActorAlign.CENTER,
        y_align:Clutter.ActorAlign.CENTER,y_expand:true,accessible_name:'Pet the cat'});
    const motion=new Clutter.Timeline({actor:face,duration:1350});
    let dx=0,dy=0,time=0,hold=0;
    const reset=()=>{
        time=0;
        motion.stop();
        if (hold) GLib.Source.remove(hold);
        hold=0;
        face.queue_repaint();
    };
    motion.connect('new-frame',(_,ms)=>{time=ms; face.queue_repaint();});
    motion.connect('completed',reset);
    face.connect('destroy',()=>{
        motion.stop();
        if (hold) GLib.Source.remove(hold);
    });
    cat.look=(x,y)=>{
        if (!face.mapped) return;
        const [left,top]=face.get_transformed_position();
        const step=v=>Math.abs(v)<.13 ? 0 : Math.sign(v);
        const a=step((x-left)/face.width-.5);
        const b=step((y-top)/face.height-.59);
        if (a===dx && b===dy) return;
        dx=a;
        dy=b;
        face.queue_repaint();
    };
    cat.pet=()=>{
        if (motion.is_playing() || hold) return;
        if (St.Settings.get().enable_animations) motion.start();
        else {
            time=600;
            face.queue_repaint();
            hold=GLib.timeout_add_once(GLib.PRIORITY_DEFAULT,1100,()=>{hold=0; reset();});
        }
    };
    cat.connect('clicked',cat.pet);
    face.connect('repaint',()=>{
        const cr=face.get_context();
        try {
            const [w,h]=face.get_surface_size();
            const pitch=Math.min(w,h)/31;
            const dot=(x,y)=>{
                cr.newSubPath();
                cr.arc(w/2+x*pitch,h/2+y*pitch,pitch*.37,0,2*Math.PI);
            };
            cr.setSourceRGB(.97,.965,.94);
            const happy=time>90 && time<1090;
            outline.forEach((row,j)=>{
                for (let i=0;i<row.length;i++)
                    if (row[i]==='#') dot(i-10,j-5);
            });
            for (const side of [-1,1]) {
                for (let i=0;i<4;i++) {
                    dot(side*(9+i),5);
                    dot(side*(9+i),7+Math.floor(i/2));
                }
                dot(side,7);
                dot(2*side,7);
                dot(3*side,6);
                if (happy) {
                    for (let i=-2;i<=2;i++) dot(5*side+i,3+Math.floor(Math.abs(i)/2));
                } else {
                    for (let i=-2;i<=2;i++) for (let j=-2;j<=2;j++) {
                        if (i*i+j*j>5 || (i-dx)**2+(j-dy)**2<1.1) continue;
                        dot(5*side+i,3+j);
                    }
                    dot(5*side+dx-.33,3+dy-.37);
                }
            }
            cr.fill();
            cr.setSourceRGB(1,.24,.19);
            dot(0,5);
            dot(0,6);
            dot(-1,5);
            dot(1,5);
            cr.fill();
            if (time) {
                const glow=Math.min(1,time/210,(1350-time)/290);
                const lift=4*(1-Math.min(1,time/670))**3;
                cr.setSourceRGBA(1,.24,.19,glow);
                heart.forEach((bits,j)=>{
                    for (let i=0;i<7;i++) if (bits & (1<<i)) dot(3-i,j-12+lift);
                });
                cr.fill();
            }
        } finally {
            cr.$dispose();
        }
    });
    return cat;
}
