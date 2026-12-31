// St resolves CSS px at the current theme scale. Keep the drawing and
// hit-testing offsets in the same logical units until they reach the stage.
export function panelMetrics(height) {
    const pill=Math.round(height*2/3);
    const top=Math.ceil((height-pill)/2);
    const px=value=>Math.round(value*height/54);
    return {height,top,bottom:height-pill-top,pill,inner:pill-2,px};
}

export function installPanelSize(owner,panel,theme,listen) {
    // GNOME replaces the panel's entire inline style on every Overview
    // transition. Request its height on the actor instead, in stage pixels.
    const oldMin=panel.min_height_set ? panel.min_height : null;
    const oldNatural=panel.natural_height_set ? panel.natural_height : null;
    let requested;
    const resizePanel=()=>{
        requested=owner.panelSize.height*theme.scale_factor;
        panel.set_height(requested);
    };
    // The three boxes and the native date bin outlive the extension.
    // Keep their existing styles and leave later changes alone on disable.
    const original=new Map(), applied=new Map();
    const style=(actor,rules)=>{
        if (!original.has(actor) || actor.style!==applied.get(actor))
            original.set(actor,actor.style);
        const before=original.get(actor);
        const value=before ? before+'; '+rules : rules;
        applied.set(actor,value);
        if (actor.style!==value) actor.style=value;
    };
    const resize=()=>{
        const size=panelMetrics(owner.config.get_int('island-panel-height'));
        owner.panelSize=size;
        const {top,bottom,pill,inner,px}=size;
        const square=n=>`width: ${n}px; height: ${n}px;`;
        resizePanel();
        const margin=`margin: ${top}px ${px(14)}px ${bottom}px;`;
        const rounded=`border-radius: ${Math.ceil(pill/2)}px;`;
        for (const box of owner.groups)
            style(box,margin+(box===owner.island ? `spacing: ${px(8)}px;` :
                `padding: 0 ${px(5)}px;`+rounded));
        style(owner.primaryPill,`padding: 0 ${px(14)}px; height: ${inner}px;`+rounded);
        owner.satellite.style=square(inner)+rounded;
        owner.phase.style=square(px(20));
        owner.satellite.child.style=square(px(19));
        owner.panelTime.style=`font-size: ${px(18)}px; spacing: ${px(11)}px; padding: 0 ${px(2)}px;`;
        owner.calendar.style=`max-width: ${px(218)}px;`;
        owner.launch.style=`padding: 0 ${px(9)}px;`;
        owner.launch.child.icon_size=px(21);
        owner.rail.style=`font-size: ${px(11)}px;`;
        if (owner.drawer?.opened) owner.drawer.place();
        if (owner.feedback?.busy) owner.feedback.update();
    };
    listen(owner.config,'changed::island-panel-height',resize);
    listen(theme,'notify::scale-factor',resizePanel);
    resize();
    return ()=>{
        if (panel.min_height===requested && panel.natural_height===requested) {
            panel.set_height(-1);
            if (oldMin!==null) panel.min_height=oldMin;
            if (oldNatural!==null) panel.natural_height=oldNatural;
        }
        for (const [actor,previous] of original)
            if (actor.style===applied.get(actor)) actor.style=previous;
        owner.panelSize=null;
    };
}
