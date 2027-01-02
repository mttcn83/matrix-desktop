# SPDX-License-Identifier: GPL-2.0-or-later
"""Cairo equivalents of Matrix's display.js LED masks and glyph.js faces."""
from functools import lru_cache
import math

MASKS = {
    'system': (0,4,4,20,21,85,85),
    'calendar': (34,127,65,127,85,73,127),
    'plus': (0,8,8,62,8,8,0),
    'minus': (0,0,0,62,0,0,0),
    'pin': (124,40,40,40,68,254,16,16,16),
    'timer': (62,34,20,8,20,34,62),
    'pause': (0,54,54,54,54,54,0),
    'play': (32,48,60,63,60,48,32),
    'stop': (0,62,62,62,62,62,0),
    'back': (8,16,32,127,32,16,8),
    'music': (7,31,17,17,19,51,48),
    'day': (8,42,28,119,28,42,8),
    'check': (0,1,2,68,40,16,0),
    'warning': (8,8,8,8,0,8,0),
    'night': (12,24,48,48,57,31,14),
    'prev': (65,67,79,127,79,67,65),
    'next': (65,97,121,127,121,97,65),
    'wave': (0,)*7,
}


def led(cr, name, x, y, size=20, red=False, now=0):
    mask = MASKS[name]
    n = len(mask)
    p = size / n
    color = (1, .22, .16) if red else (.95, .95, .95)
    cr.set_source_rgb(*color)
    for i in range(n):
        if name == 'wave':
            amp = 1.55+1.03*math.cos(5.2*now+i*1.3)+.67*math.sin(8*now-i*.7)
        for j, row in enumerate(mask):
            if name == 'wave':
                alpha = max(0, min(1, 1+amp-abs(j-3)))
                cr.set_source_rgba(*color, alpha)
            elif not row & (1 << (n-1-i)):
                continue
            cr.rectangle(x+(i+.13-n/2)*p, y+(j+.13-n/2)*p, p*.74, p*.74)
            if name == 'wave':
                cr.fill()
    cr.fill()


def smooth(value):
    t = max(0, min(1, value))
    return t*t*(3-2*t)


def _cell(x,y):
    r = math.hypot(x,y)
    a = math.atan2(x,-y) % math.tau
    u, v = .8944*x-.4472*y, .4472*x+.8944*y
    distance = math.hypot(u, v*3.1)
    near = v>0 and abs(distance-10)<2.9
    star = abs(x+6)+abs(y+7)<=1 or (x==7 and y==7)
    base = 3 if star else 0
    if abs(distance-10)<1.5 and (r>6.4 or near):
        base = 2.6
    elif r<5.9 and not near:
        base = 3 if r>4.9 or u+v<-.5 else .65
    return x,y,r,a,u,v,star,base


CELLS = tuple(_cell(x,y) for y in range(-12,13) for x in range(-12,13) if x*x+y*y<=153)


@lru_cache(maxsize=6)
def _static(mode):
    for_day = mode == 'day'
    out = []
    for x,y,r,angle,*_ in CELLS:
        if for_day:
            light = r < 4.65 or 6.5 <= r < 10.6 and abs(math.sin(angle*6))*r < 3
        elif mode == 'paused':
            light = 9.25 < r <= 10.4 or abs(x) in (1,2) and abs(y)<=3
        else:
            light = (abs(x-6)+abs(y+5)<=2 and (x==6 or y==-5) or
                     abs(x-2)+abs(y)<=1 or math.hypot(x+1,y-1)<=8.6<=math.hypot(x-3,y+3))
        out.append(3 if light else (2 if mode=='night' and x==8 and y==1 else 0))
    return tuple(out)


def _reflect(angle, center, width, radius):
    d = abs(angle-center)
    return smooth(.5+(width-min(d,math.pi-d))*radius*.55)


def _dynamic(mode, now, fraction):
    if mode == 'planet':
        turn = math.tau * now / 4.8
        mx,my = 10*math.cos(turn), 3.3*math.sin(turn)
        twinkle = 2+math.cos(3*turn)
        for x,y,r,a,u,v,star,base in CELLS:
            d = math.hypot(u-mx,v-my)
            moon = smooth(1.75-d) if my>0 or r>6.3 else 0
            yield min(3, (twinkle if star else base)*smooth(d-1.2)+3*moon)
    elif mode == 'focus':
        frac = max(0,min(1,fraction))
        remaining = math.tau*frac
        for x,y,r,angle,*_ in CELLS:
            u,v = abs(x),abs(y)
            if 10.45<r<11.8:
                delta = (angle-remaining)%math.tau
                yield 3 if min(delta,math.tau-delta)<.12 or angle<=remaining else 1
            elif (v==7 and u<=5) or (v<=6 and u==min(4,v)):
                yield 3
            elif -round(6*frac)<=y<-1 and u<min(4,v):
                yield 2
            elif 0<y<=6:
                sand = int((1-frac)*5)
                yield 3 if y>=6-sand and u<min(4,v) and u<=y-5+sand else 2 if x==0 and y%2==0 else 0
            else:
                yield 0
    elif mode == 'playing':
        turn = math.tau * now / 4.8
        for x,y,r,angle,*_ in CELLS:
            if r<=3.4 or r>9.25:
                yield 3 if 1.2<=r<=10.4 else 0
            else:
                arc = (angle-turn)%math.pi
                shine = _reflect(arc,.29,.285,r)
                echo = _reflect(arc,.91,.105,r)*smooth(r-5.1)
                yield smooth(r-4)*smooth(8.9-r)*(3*shine+2*echo)
    else:
        yield from _static(mode)


def face(cr, cx, cy, size, mode, now, fraction=1.0):
    """25×25 stationary LED matrix. Only the energy of each cell changes."""
    pitch = size/25
    radius = pitch*.371
    levels = {}
    for (x,y,*_), level in zip(CELLS, _dynamic(mode,now,fraction)):
        levels.setdefault(min(48,round(level*16)), []).append((x,y))
    for shade,coords in levels.items():
        white = .11+.89*shade/48
        cr.set_source_rgb(white,white,white)
        for x,y in coords:
            cr.rectangle(cx+x*pitch-radius,cy+y*pitch-radius,2*radius,2*radius)
        cr.fill()
