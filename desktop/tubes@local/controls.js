import Cairo from 'cairo';
import Clutter from 'gi://Clutter';
import St from 'gi://St';

// Only decorate the transient system overlay. Quick Settings owns its
// audio and brightness controls, including their paint and hit targets.
function drawLevel(bar) {
    const [w,h]=bar.get_surface_size();
    const scale=St.ThemeContext.get_for_stage(global.stage).scale_factor;
    const max=bar.maximumValue;
    if (!max || w<48*scale || h<4*scale || St.Settings.get().high_contrast) return;
    const cr=bar.get_context();
    try {
        const r=2*scale;
        const length=w-2*r;
        const steps=Math.max(2,Math.round(length/(6*scale)));
        const overdrive=bar.overdriveStart/max;
        if (bar.get_text_direction()===Clutter.TextDirection.RTL) {
            cr.translate(w,0);
            cr.scale(-1,1);
        }
        cr.setOperator(Cairo.Operator.CLEAR);
        cr.paint();
        cr.setOperator(Cairo.Operator.OVER);
        for (let i=0;i<=steps;i++) {
            const p=i/steps;
            const active=p*max<=bar.value && bar.value>0;
            const boosted=p>overdrive;
            if (active) cr.setSourceRGB(1,boosted ? .66 : .24,boosted ? .24 : .19);
            else cr.setSourceRGB(.32,.32,.32);
            cr.arc(r+p*length,h/2,scale*(active?1.9:1.55),0,Math.PI*2);
            cr.fill();
        }
        if (overdrive<1) {
            cr.setSourceRGB(.85,.85,.85);
            cr.rectangle(r+overdrive*length-scale,0,2*scale,h);
            cr.fill();
        }
    } finally {
        cr.$dispose();
    }
}

export function osdLevelDisplay(bar,box) {
    if (!bar || !box) return null;
    const value=new St.Label({style_class:'matrix-level-value',y_align:Clutter.ActorAlign.CENTER});
    box.add_child(value);
    // The OSD can disappear during a monitor change or Shell teardown.
    let barAlive=true, valueAlive=true;
    value.connect('destroy',()=>{valueAlive=false;});
    const update=()=>{
        if (!valueAlive) return;
        value.visible=bar.visible;
        if (bar.visible) value.text=Math.round(100*bar.value)+'%';
    };
    const ids=[
        bar.connect('destroy',()=>{barAlive=false;}),
        bar.connect('notify::value',update),
        bar.connect('notify::visible',update),
        bar.connect_after('repaint',drawLevel),
    ];
    update();
    bar.queue_repaint();
    return ()=>{
        if (barAlive) {
            ids.forEach(id=>bar.disconnect(id));
            bar.queue_repaint();
        }
        if (valueAlive) value.destroy();
    };
}
