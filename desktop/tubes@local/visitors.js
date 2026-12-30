import Clutter from 'gi://Clutter';
import St from 'gi://St';
import {visitor} from './cat.js';

const tau = 2 * Math.PI;
const ivory = [.97, .96, .93];
const signal = [1, .26, .21];
const soft = [.57, .56, .55];
const center = Clutter.ActorAlign.CENTER;
const smooth = t => {
    const u = Math.clamp(t, 0, 1);
    return u * u * (3 - 2 * u);
};

// Each column follows the last one through the water. The spot just
// behind the eye is the only red patch that moves with the head.
const fish = [
    '          ..         ',
    '   ..     ...        ',
    '   ...   ...###@@### ',
    '   .... .##@@##@@##o#',
    '    ...###@@@#######.',
    '   .... .###@@##@### ',
    '   ...   ...###@@##  ',
    '   ..     ...        ',
    '          ..         ',
];
function pond(dot, t) {
    const wave = Math.sin(t * Math.PI) ** 2;
    const rise = smooth(t / .37) - smooth((t - .44) / .52);
    const nose = 8 + 6 * rise;
    const level = 2 - 6 * rise;
    for (let i = 0; i < 21; i++) {
        const tail = (20 - i) / 20;
        const y = level + tail * Math.sin(12 * t - tail * 6) * (1 + wave * 2) +
            Math.sin(t * Math.PI * 2) * tail * 5;
        for (let j = 0; j < fish.length; j++) {
            const mark = fish[j][i];
            if (!mark || mark === ' ' || mark === 'o') continue;
            dot(nose - 20 + i, y + j - 4, mark === '@' ? signal : mark === '#' ? ivory : soft);
        }
    }
    for (const [x, y] of [[-18, -5], [-16, 4], [10, 7], [-9, 9], [4, -7]]) {
        const offset = wave * Math.sin(t * tau - x);
        dot(x, y + offset, soft);
        dot(x + 1, y + offset, soft);
        dot(x + 2, y + offset, soft);
    }
    if (t < .37) dot(15, -9 + 5 * smooth(t / .37), signal, .47);
    if (t > .37 && t < .86) {
        const splash = (t - .37) / .49;
        for (let i = 0; i < 12; i++)
            dot(15 + 6 * splash * Math.cos(i * tau / 12),
                -4 + splash * 6 * Math.sin(i * tau / 12), signal, .43 * (1 - splash));
    }
}

function orbit(dot, t) {
    const spin = smooth(t) * tau;
    const u = Math.cos(.4), v = Math.sin(.4);
    for (const [x, y] of [[-17, -4], [-7, -10], [-12, 9], [8, 8], [17, -7], [14, 4]]) {
        const r = .26 + .16 * Math.cos(2 * spin + x);
        dot(x, y, ivory, r);
        if (r > .35) for (const dir of [-1, 1]) {
            dot(x + dir, y, soft, r - .14);
            dot(x, y + dir, soft, r - .14);
        }
    }
    const project = (a, color, size) => {
        const x = 14 * Math.cos(a), y = 3.8 * Math.sin(a);
        dot(x * u + y * v, -x * v + y * u, color, size);
    };
    // Draw the far arc behind the globe to hide the satellite through transit.
    const ring = back => {
        for (let i = 0; i < 30; i++) {
            const a = i * Math.PI / 30 + (back ? Math.PI : 0);
            project(a, back ? soft : ivory, .37);
        }
        const a = spin + .96;
        if ((Math.sin(a) < 0) === back) {
            for (let i = 1; i <= 6; i++)
                project(a - i * .09, signal, .45 - .05 * i);
            project(a, signal, .82);
        }
    };
    ring(true);
    for (let y = -7; y <= 7; y++) for (let x = -7; x <= 7; x++) {
        if (x*x + y*y > 52) continue;
        const line = v * x + u * y;
        if (Math.abs(line - 3.8 * Math.sqrt(1 - ((u * x - v * y) / 14) ** 2)) < .95)
            continue;
        const lit = (x + 2) ** 2 + (y + 2) ** 2 < 57;
        dot(x, y, lit ? ivory : soft, lit ? .39 : .28);
    }
    ring(false);
}

export function scene(id, height, description) {
    if (id === 'cat') return visitor(height);
    const canvas = new St.DrawingArea({style: 'width: ' + Math.round(height * 1.58) +
        'px; height: ' + height + 'px;'});
    const button = new St.Button({child: canvas, x_align: center, y_align: center,
        y_expand: true, accessible_name: description});
    const paint = id === 'koi' ? pond : orbit;
    const motion = new Clutter.Timeline({actor: canvas, duration: id === 'koi' ? 1480 : 2210});
    let phase = 0;
    const settings = St.Settings.get();
    const show = t => {
        phase = t;
        canvas.queue_repaint();
    };
    motion.connect('new-frame', () => show(motion.get_progress()));
    motion.connect('completed', () => show(0));
    canvas.connect('destroy', () => motion.stop());
    settings.connectObject('notify::enable-animations', () => {
        if (!settings.enable_animations) {
            motion.stop();
            show(0);
        }
    }, canvas);
    canvas.connect('repaint', () => {
        const cr = canvas.get_context();
        try {
            const [w, h] = canvas.get_surface_size();
            const pitch = Math.min(w / 44, h / 28);
            cr.translate(w / 2, h / 2);
            cr.scale(pitch, pitch);
            paint((x, y, color, radius = .37) => {
                cr.setSourceRGB(...color);
                cr.arc(x, y, radius, 0, tau);
                cr.fill();
            }, phase);
        } finally {
            cr.$dispose();
        }
    });
    button.pet = () => {
        if (!settings.enable_animations) show(phase ? 0 : .4);
        else if (!motion.is_playing()) motion.start();
    };
    button.connect('clicked', button.pet);
    return button;
}
