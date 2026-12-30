import Clutter from 'gi://Clutter';
import St from 'gi://St';

const clamp = x => Math.max(0, Math.min(1, x));
const smooth = x => x * x * (3 - 2 * x);
const bell = x => Math.exp(-x * x);

// The real GNOME Slider owns focus, accessibility, drag, scroll and keyboard
// input. The LEDs are only a view of its value and never commit a seek.
export function ribbon(slider) {
    const root = new St.Widget({
        layout_manager: new Clutter.BinLayout(),
        style: 'height: 34px;', x_expand: true, y_align: Clutter.ActorAlign.CENTER,
    });
    const leds = new St.DrawingArea({reactive: false, x_expand: true, y_expand: true});
    slider.opacity = 0;
    slider.x_expand = slider.y_expand = true;
    slider.x_align = slider.y_align = Clutter.ActorAlign.FILL;
    root.add_child(leds);
    root.add_child(slider);

    const motion = new Clutter.Timeline({actor: leds, duration: 460});
    const feedback = new Clutter.Timeline({actor: leds, duration: 430});
    const hover = new Clutter.Timeline({actor: leds, duration: 150});
    const enabled = () => leds.mapped && St.Settings.get().enable_animations;
    const value = () => clamp(slider.value / slider.maximumValue);
    let playing = false, dragging = false;
    let start = value(), target = start, cursor = 0, heat = 0, fromHeat = 0;

    function position() {
        if (!motion.is_playing()) return target;
        const t = motion.get_progress();
        return start + (target - start) * t;
    }

    function pulse() {
        if (!enabled()) return;
        feedback.stop();
        feedback.start();
    }

    function updateHover() {
        const active = dragging || (slider.hover && slider.reactive);
        const next = active ? 1 : 0;
        if (next === heat) return;
        fromHeat = hover.is_playing()
            ? fromHeat + (heat - fromHeat) * smooth(hover.get_progress()) : heat;
        heat = next;
        hover.stop();
        if (enabled()) hover.start();
        leds.queue_repaint();
    }

    let a = null, b = null;
    root.setRange = (from, to) => {
        if (a === from && b === to) return;
        a = from;
        b = to;
        pulse();
        leds.queue_repaint();
    };
    root.setPlaying = state => {
        if (playing === state) return;
        playing = state;
        if (!playing) motion.stop();
        leds.queue_repaint();
    };

    // Interpolate ordinary half-second playback samples. Large jumps and
    // direct interaction follow the slider immediately without trailing it.
    slider.connect('notify::value', () => {
        const next = value();
        const step = next - target;
        start = position();
        target = next;
        motion.stop();
        if (playing && !dragging && step > 0 && step < 0.02 && enabled())
            motion.start();
        else if (!dragging && (slider.hover || slider.has_key_focus()))
            pulse();
        leds.queue_repaint();
    });
    slider.connect('drag-begin', () => {
        dragging = true;
        motion.stop();
        updateHover();
    });
    slider.connect('drag-end', () => {
        dragging = false;
        pointAt(global.get_pointer());
        updateHover();
        pulse();
    });
    function pointAt([stageX, stageY]) {
        const [ok, x] = slider.transform_stage_point(stageX, stageY);
        if (ok && slider.width > 0) {
            cursor = clamp(x / slider.width);
            leds.queue_repaint();
        }
    }
    for (const signal of ['enter-event', 'motion-event']) {
        slider.connect(signal, (_, event) => {
            pointAt(event.get_coords());
            return Clutter.EVENT_PROPAGATE;
        });
    }
    slider.connect('notify::hover', updateHover);
    slider.connect('notify::reactive', updateHover);
    for (const signal of ['key-focus-in', 'key-focus-out'])
        slider.connect(signal, () => leds.queue_repaint());

    const animations = [motion, feedback, hover];
    for (const timeline of animations) {
        timeline.connect('new-frame', () => leds.queue_repaint());
        timeline.connect('completed', () => leds.queue_repaint());
    }
    const stop = () => {
        for (const timeline of animations) timeline.stop();
        dragging = false;
        heat = fromHeat = 0;
    };
    root.connect('destroy', stop);
    leds.connect('notify::mapped', () => {
        if (!leds.mapped) stop();
        else leds.queue_repaint();
    });

    leds.connect('repaint', area => {
        const [width, height] = area.get_surface_size();
        const ctx = area.get_context();
        try {
            const scale = St.ThemeContext.get_for_stage(global.stage).scale_factor;
            const inset = slider.get_theme_node().get_length('-slider-handle-radius');
            const span = width - 2 * inset;
            if (span < 1 || height < 1) return;
            const count = Math.max(2, Math.round(span / (5.3 * scale)));
            const pitch = span / count;
            const cy = height / 2;
            const rtl = slider.get_text_direction() === Clutter.TextDirection.RTL;
            const head = inset + (rtl ? 1 - position() : position()) * span;
            const fade = hover.is_playing()
                ? fromHeat + (heat - fromHeat) * smooth(hover.get_progress()) : heat;
            const pulseTime = feedback.is_playing() ? feedback.get_progress() : 1;
            const wave = Math.sin(Math.PI * pulseTime);
            const focused = slider.has_key_focus();
            const strength = dragging || focused ? 1 : playing ? 0.77 : 0.4;
            const dot = (x, y, r) => {
                ctx.arc(x, y, r, 0, 2 * Math.PI);
                ctx.fill();
            };
            for (let i = 0; i <= count; i++) {
                const x = inset + i * pitch;
                const d = (x - head) / pitch;
                const distance = Math.abs(d);
                const near = bell(distance / 2.6) * strength;
                const aim = !dragging && fade ? fade * bell((x - cursor * width) / (pitch * 2.4)) : 0;
                const ripple = wave * bell((distance - 7 * pulseTime) / 1.45);
                const lift = Math.max(near, aim, ripple);
                const lit = smooth(clamp(0.5 + (rtl ? d : -d)));
                const alpha = 0.22 + 0.75 * Math.max(lit, lift);
                if (distance > 0.65) {
                    ctx.setSourceRGBA(0.97, 0.97, 0.95, alpha);
                    dot(x, cy, pitch * (0.265 + 0.065 * lift));
                }
                if (lift < 0.04 || distance < 0.35) continue;
                for (let row = 1; row <= 2; row++) {
                    const intensity = smooth(clamp(lift * 2.25 - row + 0.82));
                    if (intensity < 0.025) continue;
                    ctx.setSourceRGBA(1, 1, 0.98, intensity * 0.9);
                    const radius = pitch * (0.18 + 0.125 * intensity);
                    dot(x, cy - row * pitch, radius);
                    dot(x, cy + row * pitch, radius);
                }
            }
            if (a !== null) {
                const xAt = v => inset + span * (rtl ? 1 - v : v);
                const y = cy + 11 * scale;
                ctx.setSourceRGB(1, .31, .25);
                dot(xAt(a), y, scale * 2.3);
                if (b !== null) {
                    dot(xAt(b), y, scale * 2.3);
                    ctx.setLineWidth(1.5 * scale);
                    ctx.moveTo(xAt(a), y);
                    ctx.lineTo(xAt(b), y);
                    ctx.stroke();
                }
            }
            ctx.setSourceRGBA(1, 0.17, 0.13, 0.17 * (1 - pulseTime));
            dot(head, cy, pitch * (1 + 1.55 * pulseTime));
            ctx.setSourceRGB(1, 0.235, 0.19);
            dot(head, cy, pitch * (0.69 + 0.17 * wave));
            if (focused || dragging) {
                ctx.setLineWidth(scale);
                ctx.setSourceRGBA(1, 1, 1, 0.85);
                ctx.arc(head, cy, pitch, 0, 2 * Math.PI);
                ctx.stroke();
            }
        } finally {
            ctx.$dispose();
        }
    });
    return root;
}
