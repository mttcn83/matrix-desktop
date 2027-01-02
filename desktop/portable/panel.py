# SPDX-License-Identifier: GPL-2.0-or-later
"""Matrix activity island, launcher entry point and system menu for portable sessions."""
import calendar
from datetime import date, datetime, timedelta
import math
import time

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk

import snapshot
from panel_art import face, led, smooth
from panel_player import Players
from panel_system import System, run
from panel_workspaces import Workspaces
from clock import draw_time
from surface import Surface, icon, rounded, source, text, text_width

RED = '#ff4235'
WHITE = '#f5f4ef'
GREY = '#bcbbba'
PRESETS = (1,5,10,15,20,25,30,45,60,90,120)
HEIGHTS = dict(home=148, media=188, focus=188, calendar=344, system=242)


def clock(seconds):
    m,s = divmod(max(0,int(seconds)),60)
    return f'{m}:{s:02}'


def contains(box,x,y):
    tx,ty,w,h = box
    return tx<=x<tx+w and ty<=y<ty+h


class Motion:
    """Each reversal starts at the last visible position, including mid-frame changes."""
    def __init__(self, value=0):
        self.value = self.goal = self.start = value
        self.stamp = self.duration = 0

    def to(self, goal, duration, now):
        if self.goal == goal:
            return
        self.stamp, self.duration = now, duration
        self.start, self.goal = self.value, goal

    def tick(self, now, animated, opening=False):
        if self.value == self.goal:
            return False
        t = max(0,min(1,(now-self.stamp)/self.duration)) if animated and self.duration else 1
        # Same two easing curves as tubes@local/display.js.
        q = 1-(1-t)**4*(1+4*t) if opening else smooth(t)
        self.value = self.goal if t>=1 else self.start+(self.goal-self.start)*q
        return t<1


class Focus:
    def __init__(self):
        self.minutes = 25
        self.stop()

    def adjust(self, direction):
        idx = PRESETS.index(self.minutes)+direction
        if not self.remaining and 0<=idx<len(PRESETS):
            self.minutes = PRESETS[idx]

    def toggle(self, now):
        if self.deadline:
            self.remaining, self.deadline = max(1, self.deadline-now), 0
        else:
            self.remaining = self.remaining or self.minutes*60
            self.deadline = now+self.remaining

    def stop(self):
        self.deadline = self.remaining = 0

    def tick(self, now):
        if self.deadline:
            self.remaining = self.deadline-now
            if self.remaining<=0:
                self.stop()
                return True
        return False

    def fraction(self):
        return self.remaining/(self.minutes*60)

    def label(self):
        return clock(math.ceil(self.remaining)) if self.remaining else f'{self.minutes} min'


class Panel(Surface):
    def __init__(self, app):
        super().__init__(app, 'panel', app.width, min(369,app.height), anchor='top', layer='top')
        self.app = app
        self.timer = Focus()
        self.opened = self.pinned = False
        self.sheet = Motion()
        self.reveal = Motion(1)
        self.body = Motion(HEIGHTS['home'])
        self.menu = Motion()
        self.page = 'home'
        self.point = (-1,-1)
        self.buttons = []
        self.hit = {}
        self.hover = self.dismiss = None
        self.month = date.today().replace(day=1)
        self.previous_digits = self.digits = ''
        self.roll = self.switch = -1
        self.time = datetime.now()
        self.compact = 184
        self.measured_caption = None
        self.players = Players(self._player_changed)
        self.system = System(self)
        self.workspaces = Workspaces(self)
        self.settings = Gtk.Settings.get_default()
        self.notice = self.notice_timeout = None
        self.capture_pending = False
        self.closed = False
        self._clock_tick = GLib.timeout_add(1000,self._on_second)
        self.win.connect('destroy',lambda *_: self.shutdown())

    def shutdown(self):
        if not self.closed:
            self.closed = True
            if getattr(self,'capture_handler',None):
                self.win.get_frame_clock().disconnect(self.capture_handler)
                self.capture_handler = None
            self._cancel('hover')
            self._cancel('dismiss')
            self._cancel('notice_timeout')
            GLib.source_remove(self._clock_tick)
            self.system.close()
            self.workspaces.close()
            self.players.close()

    def clock_mode(self):
        if self.timer.remaining:
            return 'focus', self.timer.fraction()
        if self.players.current:
            return ('playing' if self.players.current.playing else 'paused'), 1.
        return None

    def _sync_clock(self):
        if getattr(self.app,'clock',None):
            self.app.clock.redraw()
        self.redraw()

    def _main_page(self):
        return 'focus' if self.timer.remaining else 'media' if self.players.current else 'home'

    def _player_changed(self):
        if self.closed:
            return
        if self.page in ('media','home'):
            self._set_page(self._main_page())
        self._sync_clock()

    def _on_second(self):
        now = datetime.now()
        changed = (now.day,now.hour,now.minute) != (self.time.day,self.time.hour,self.time.minute)
        self.time = now
        if self.timer.tick(time.monotonic()):
            self._set_page(self._main_page())
            self.notify('Focus complete', 'Time for a break')
            self._sync_clock()
        elif self.timer.deadline:
            self._sync_clock()
        if now.second%30 == 0:
            self.system.read_battery()
        if self.opened and self.page == 'system':
            self.system.read_usage()
            changed = True
        if self.menu.goal:
            self.system.read_audio()
            changed = True
        player = self.players.current
        if self.opened and self.page == 'media' and player and player.playing:
            changed = True
            if now.second%5 == 0:
                player.refresh_position()
        if changed:
            self.redraw()
        return not self.closed

    def _set_page(self, page):
        if page == 'system':
            self.system.read_usage()
        if page == 'calendar' and self.page != 'calendar':
            self.month = date.today().replace(day=1)
        now = time.monotonic()
        self.body.to(HEIGHTS[page], .22 if self.opened else 0, now)
        if self.page != page:
            self.digits = ''
            self.switch = now
        self.page = page
        self.redraw()

    def _calendar_move(self, offset):
        year, month = divmod(self.month.year*12+self.month.month-1+offset,12)
        if 1<=year<=9999:
            self.month = self.month.replace(year=year,month=month+1)
            self.switch = time.monotonic()
            self.redraw()

    def _cancel(self, name):
        token = getattr(self,name)
        if token:
            GLib.source_remove(token)
            setattr(self,name,None)

    def _after(self, name, delay, fn):
        def fire():
            setattr(self,name,None)
            fn()
            return False

        if not getattr(self,name):
            setattr(self,name,GLib.timeout_add(delay,fire))

    def open(self):
        self._cancel('hover')
        self._cancel('dismiss')
        if self.opened or self.capture_pending:
            return
        self.menu.to(0,.15,time.monotonic())
        self._set_page(self._main_page())
        if self.page == 'media':
            self.players.current.refresh_position()
        self.opened = True
        self.sheet.to(1,.330*math.sqrt(1-self.sheet.value),time.monotonic())
        self.redraw()

    def close(self):
        self._cancel('hover')
        self._cancel('dismiss')
        self.opened = self.pinned = False
        self.sheet.to(0,.260*math.sqrt(self.sheet.value),time.monotonic())
        self.menu.to(0,.17,time.monotonic())
        self.redraw()

    def _pin(self):
        self.pinned = not self.pinned
        self.redraw()

    def _timer(self):
        self.timer.toggle(time.monotonic())
        self._set_page('focus')
        self._sync_clock()

    def _stop_timer(self):
        self.timer.stop()
        self._set_page(self._main_page())
        self._sync_clock()

    def _toggle_menu(self):
        if self.capture_pending:
            return
        before = self.menu.goal
        self.close()
        if not before:
            self.system.read_audio()
            self.menu.to(1,.22,time.monotonic())

    def _launch(self):
        self.close()
        self.app.toggle_launcher()

    def notify(self, title, detail):
        if self.closed:
            return
        self._cancel('notice_timeout')
        self.notice = title, detail
        self._after('notice_timeout', 2400, self._clear_notice)
        self.redraw()

    def _clear_notice(self):
        self.notice = None
        self.redraw()

    def screenshot(self):
        if self.capture_pending or self.closed:
            return
        if not snapshot.available(self.app):
            self.notify('Screenshot unavailable', 'Requires grim on Wayland')
            return
        self._cancel('notice_timeout')
        self._clear_notice()
        self.close()
        self.capture_pending = True
        # Wait for the menu and any previous acknowledgement to be painted
        # out before capturing. No guessed delays or background monitoring.
        clock = self.win.get_frame_clock()
        submitted = False
        def ready(*_):
            nonlocal submitted
            if self.sheet.value or self.menu.value:
                return
            if not submitted:
                # after-paint marks submission. The X11 compositor may still
                # be displaying the last translucent frame until the next flip.
                submitted = True
                self.redraw()
                return
            clock.disconnect(self.capture_handler)
            self.capture_handler = None
            def finished(title, detail):
                self.capture_pending = False
                self.notify(title, detail)
            snapshot.capture(self.app, finished)
        self.capture_handler = clock.connect('after-paint', ready)

    def _spot(self,x,y):
        return next((key for key,bounds in self.hit.items() if contains(bounds,x,y)),None)

    def pointer(self,x,y):
        zone = self._spot(x,y)
        if zone == "left" and self._spot(*self.point) != "left" and self.workspaces.wm:
            self.workspaces.refresh()
        self.point = x,y
        if zone == 'center':
            self._cancel('dismiss')
            if not self.opened:
                self._after('hover',145,self.open)
        else:
            self._cancel('hover')
            if self.opened and not self.pinned:
                self._after('dismiss',300,self.close)
            if zone in ('right','menu'):
                self._cancel('dismiss')
            elif self.menu.goal:
                self._after('dismiss',320,self.close)
        self.redraw()

    def leave(self):
        self.point = -1,-1
        self._cancel('hover')
        if self.opened and not self.pinned or self.menu.goal:
            self._after('dismiss',320,self._dismiss_if_outside)
        self.redraw()

    def _dismiss_if_outside(self):
        point = self.pointer_position()
        if point and self._spot(*point):
            self.pointer(*point)
        else:
            self.close()

    def click(self,x,y,button):
        zone = self._spot(x,y)
        if button == 3:
            self.close()
            return
        if button!=1:
            return
        if zone=='right':
            self._toggle_menu()
            return
        for area, handler in reversed(self.buttons):
            if contains(area,x,y):
                handler((x-area[0])/area[2])
                self.redraw()
                return
        if zone=='center':
            if not self.opened:
                self.open()
                self.pinned = True
            elif self.page in ('system','calendar'):
                self._set_page(self._main_page())
            elif self.sheet.value<.95:
                self.pinned = True
            else:
                self._pin()

    def scroll(self,x,y,dy):
        zone = self._spot(x,y)
        offset = 1 if dy>0 else -1
        if zone=='center':
            if self.page=='calendar':
                self._calendar_move(offset)
            elif not self.timer.remaining:
                self.open()
                self.timer.adjust(-offset)
        elif zone in ('menu','right') and self.system.volume is not None:
            self.system.audio(self.system.volume-.05*offset)
        elif zone=='left':
            self.workspaces.switch(self.workspaces.active+offset)
        self.redraw()

    def _button(self,cr,x,y,w,h,fn,*,hover=True,active=False,scale=1,left=0,top=0):
        rect = (left+(x-w/2)*scale,top+(y-h/2)*scale,w*scale,h*scale)
        self.buttons.append((rect,fn))
        if active or (hover and contains(rect,*self.point)):
            rounded(cr,x-w/2,y-h/2,w,h,min(w,h)/2,'#3b1714' if active else '#252525')

    def _sides(self, cr, w, now):
        system = self.system
        rail = self.workspaces
        count = min(3, len(rail.ids)) if w>510 else 1
        start = min(len(rail.ids)-count,max(0,rail.active-1))
        self.hit['left'] = (14,0,51+26*count,46)
        if rail.overlap:
            rounded(cr,14.5,9.5,self.hit['left'][2]-1,35,18,'#0a0a0a','#373737')
        self._button(cr,39,27,36,36,lambda _: self._launch())
        source(cr, WHITE)
        for x in (33,39,45):
            for y in (21,27,33):
                cr.new_sub_path()
                cr.arc(x,y,1.8,0,math.tau)
        cr.fill()
        for i in range(count):
            index = start+i
            active = rail.active==index
            def workspace(_,target=index):
                if target==rail.active:
                    self._launch()
                else:
                    rail.switch(target)
            x = 71+i*26
            self._button(cr,x,27,25,30,workspace)
            source(cr,RED if active else '#878787')
            cr.arc(x,27,5.6 if active else 3.5,0,math.tau)
            cr.fill()

        available = system.monitor.get_network_available()
        symbols = ['network-wired-symbolic' if available else 'network-offline-symbolic']
        if system.volume is not None:
            symbols.append('audio-volume-muted-symbolic' if system.muted else 'audio-volume-high-symbolic')
        if system.battery is not None:
            symbols.append('battery-level-'+str(round(system.battery/10)*10)+'-symbolic')
        symbols.append('preferences-system-symbolic')
        if w<=510:
            symbols = symbols[-1:]
        edge = w-16-len(symbols)*28
        self.hit['right'] = (edge-6,0,w-edge-7,47)
        if rail.overlap:
            rounded(cr,edge-5.5,9.5,w-edge-8,35,18,'#0a0a0a','#373737')
        if self.menu.goal or contains(self.hit['right'],*self.point):
            rounded(cr,edge-6,9,w-edge-7,36,18,'#252525')
        for idx,symbol in enumerate(symbols):
            x = edge+14+idx*28
            if not icon(cr,symbol,x,27,16):
                led(cr,'system' if idx==0 else 'plus',x,27,16)

    def _quick(self,cr,w,now):
        q = self.menu.value
        if q<=0:
            return
        sys = self.system
        width = min(346,w-24)
        left, top = w-width-14, 51
        online = sys.monitor.get_network_available()
        actions = [('Calendar','calendar',lambda: self._quick_page('calendar')),
                   ('System','system',lambda: self._quick_page('system')),
                   ('Applications','music',self._launch)]
        if sys.settings:
            actions.append(('Settings','plus',lambda: (self.close(),run([sys.settings]))))
        if snapshot.available(self.app):
            actions.append(('Screenshot','camera',self.screenshot))
        rows = (len(actions)+1)//2
        height = 60+rows*56+(48 if sys.volume is not None else 0)
        self.hit['menu'] = (left,42,width,height+10)
        cr.save()
        cr.rectangle(left,top,width,height)
        cr.clip()
        cr.translate(left,top-10*(1-q))
        cr.push_group()
        rounded(cr,.5,.5,width-1,height-1,23,'#0b0b0b','#393939')
        text(cr,'Connected' if online else 'Offline',19,26,14,WHITE,580)
        info = f'{sys.battery}%' if sys.battery is not None else self.time.strftime('%H:%M')
        text(cr,info,width-19,26,17,WHITE,900,'right',family='Doto')
        y = 76
        if sys.volume is not None:
            ico = 'audio-volume-muted-symbolic' if sys.muted else 'audio-volume-high-symbolic'
            self._button(cr,34,y,38,38,lambda _:sys.audio(),left=left,top=top)
            icon(cr,ico,34,y,19)
            rounded(cr,63,y-2,width-90,4,2,'#333333')
            rounded(cr,63,y-2,(width-90)*sys.volume,4,2,RED)
            rounded(cr,56+(width-90)*sys.volume,y-7,14,14,7,WHITE)
            self._button(cr,63+(width-90)/2,y,width-90,32,sys.audio,hover=False,left=left,top=top)
            y += 48
        cell = (width-40)/2
        for i,(name,glyph,action) in enumerate(actions):
            x = 16+(i%2)*(cell+8)
            cy = y+i//2*56
            span = width-32 if i==len(actions)-1 and i%2==0 else cell
            highlight = contains((left+x,top+cy-24,span,48),*self.point)
            rounded(cr,x,cy-24,span,48,16,'#353535' if highlight else '#232323')
            self._button(cr,x+span/2,cy,span,48,lambda _,cb=action:cb(),hover=False,left=left,top=top)
            if name=='Screenshot':
                icon(cr,'camera-photo-symbolic',x+23,cy,18)
            elif name=='Applications':
                icon(cr,'view-app-grid-symbolic',x+23,cy,18)
            elif name=='Settings':
                icon(cr,'preferences-system-symbolic',x+23,cy,18)
            else:
                led(cr,glyph,x+23,cy,17)
            text(cr,name,x+43,cy,14,WHITE,560,max_width=span-51)
        cr.pop_group_to_source()
        cr.paint_with_alpha(q)
        cr.restore()

    def _quick_page(self,page):
        self.open()
        self.pinned = True
        self._set_page(page)

    def _control(self,cr,x,y,width,callback,active=False,hover=True):
        if self.sheet.value>=.90 and self.opened:
            self._button(cr,x,y,width,38,callback,active=active,hover=hover,
                         scale=self.scale,left=self.left,top=9)

    def _calendar(self,cr):
        year,month = self.month.year,self.month.month
        today = date.today()
        self._control(cr,44,36,36,lambda _: self._calendar_move(-1))
        self._control(cr,432,36,36,lambda _: self._calendar_move(1))
        for x,angle in ((44,0),(432,math.pi)):
            cr.save()
            cr.translate(x,36)
            cr.rotate(angle)
            led(cr,'back',0,0,19)
            cr.restore()
        self._control(cr,238,36,208,lambda _:self._set_today())
        text(cr,self.month.strftime('%B %Y'),238,36,20,WHITE,640,'center')
        for i,day in enumerate(calendar.day_abbr):
            text(cr,day,58+i*60,75,12,GREY,550,'center')
        for row,week in enumerate(calendar.Calendar().monthdayscalendar(year,month)):
            for col,day in enumerate(week):
                if not day:
                    continue
                x, y = 58+60*col,105+row*34
                selected = (year,month,day)==(today.year,today.month,today.day)
                if selected:
                    rounded(cr,x-15,y-15,30,30,15,'#db2d21')
                text(cr,str(day),x,y,15,WHITE,650 if selected else 500,'center')

    def _set_today(self):
        self.month = date.today().replace(day=1)

    def _monitor(self,cr):
        text(cr,'System',30,32,19,WHITE,640)
        for i,(label,frac,info) in enumerate(self.system.loads):
            y = 66+48*i
            text(cr,label,30,y,14,WHITE,550)
            text(cr,info,445,y,14,GREY,480,'right')
            for col in range(83):
                source(cr, RED if col==int(frac*83) else WHITE if col<frac*83 else '#393939')
                cr.rectangle(30+col*5,y+15,3,6)
                cr.fill()

    def _footer(self,cr):
        y = HEIGHTS[self.page]-29
        timer = self.timer
        if self.page in ('calendar','system'):
            self._control(cr,75,y,110,lambda _:self._set_page(self._main_page()))
            led(cr,'back',39,y)
            text(cr,'Back',58,y,14)
        else:
            self._control(cr,76,y,112,lambda _:self._set_page('calendar'))
            led(cr,'calendar',39,y)
            text(cr,'Calendar',58,y,14)
        if timer.remaining:
            self._control(cr,260,y,46,lambda _:self._timer(),hover=False)
            self._control(cr,305,y,38,lambda _:self._stop_timer())
            rounded(cr,239,y-21,42,42,21,'#e62d23')
            led(cr,'pause' if timer.deadline else 'play',260,y)
            led(cr,'stop',305,y)
        elif self.page not in ('calendar','system'):
            for x,name,step in ((212,'minus',-1),(352,'plus',1)):
                allowed = 0<=PRESETS.index(timer.minutes)+step<len(PRESETS)
                if allowed:
                    self._control(cr,x,y,37,lambda _,delta=step:timer.adjust(delta))
                cr.push_group()
                led(cr,name,x,y)
                cr.pop_group_to_source()
                cr.paint_with_alpha(1 if allowed else .25)
            self._control(cr,283,y,100,lambda _:self._timer())
            led(cr,'timer',255,y)
            text(cr,timer.label(),274,y,14)
        if self.page!='system':
            self._control(cr,394,y,38,lambda _:self._set_page('system'))
            led(cr,'system',394,y)
        self._control(cr,437,y,38,lambda _:self._pin(),active=self.pinned)
        led(cr,'pin',437,y,20,self.pinned)

    def _readout(self,cr,now,animated):
        focus = self.page=='focus' and self.timer.remaining
        if focus:
            value = self.timer.label().zfill(5)
            label = 'Focus timer' if self.timer.deadline else 'Timer paused'
        else:
            value = self.time.strftime('%-I:%M' if self.app.clock.twelve else '%H:%M')
            label = self.time.strftime('%a %d %b').upper()
            if self.app.clock.twelve:
                label += self.time.strftime('  %p')
        if value!=self.digits:
            self.previous_digits,self.digits = self.digits or value,value
            self.roll = now if animated and self.previous_digits!=value else -1
        t = (now-self.roll)/.290
        text(cr,label,110,30,14,GREY)
        draw_time(cr,188,68,6 if len(value)<=5 else 4.86,self.previous_digits,value,t,led=True)
        if not focus:
            # The week stays aligned across month and year boundaries.
            today = self.time.date()
            monday = today-timedelta(days=today.weekday())
            if self.opened and self.sheet.value >= .90:
                self._button(cr,367,54,182,64,lambda _:self._quick_page('calendar'),
                             hover=False, scale=self.scale,left=self.left,top=9)
            for i in range(7):
                day = monday+timedelta(days=i)
                x = 289+26*i
                text(cr,day.strftime('%a')[:1].upper(),x,36,11,GREY,550,'center')
                if day == today:
                    rounded(cr,x-12,54,24,24,12,'#db2d21')
                text(cr,str(day.day),x,66,13,WHITE,640 if day == today else 500,'center')
        elif self.players.current:
            self._control(cr,432,54,38,lambda _:self._set_page('media'))
            led(cr,'music',432,54,23)
        return t<1

    def _transport(self,cr,player):
        text(cr,player.title,110,42,18,WHITE,630,max_width=211)
        text(cr,player.artist or player.name,110,69,14,GREY,400,max_width=211)
        for x,action,symbol in ((351,'Previous','prev'),(395,'PlayPause','pause' if player.playing else 'play'),
                                (438,'Next','next')):
            is_play = action=='PlayPause'
            area = (self.left+(x-21)*self.scale,9+33*self.scale,42*self.scale,42*self.scale)
            self._control(cr,x,54,41,lambda _,op=action:player.command(op),hover=not is_play)
            if is_play:
                rounded(cr,x-22,32,44,44,22,'#ff4c40' if contains(area,*self.point) else '#e62d23')
            led(cr,symbol,x,54,23)

    def _track(self,cr,player,now):
        if self.page=='focus':
            t = 1-self.timer.fraction()
            for i in range(60):
                count=3 if i%5==0 else 1
                source(cr,RED if i==int(60*t) else '#484848' if i<60*t else '#e7e7e7')
                for j in range(count):
                    cr.new_sub_path()
                    cr.arc(24+i*7.25,112+(j-(count-1)*.5)*4.94,1.7,0,math.tau)
                cr.fill()
        elif player and self.page=='media':
            now = player.elapsed(now)
            duration=player.duration
            text(cr,clock(now),20,112,12,'#d2d2d2')
            text(cr,clock(duration) if duration else 'Live',455,112,12,'#d2d2d2',500,'right')
            if player.seekable:
                self._control(cr,238,112,352,player.seek,hover=False)
            fraction = now/duration if duration else 0
            for i in range(67):
                source(cr,WHITE if i/66<=fraction else '#454545')
                cr.new_sub_path()
                cr.arc(62+352*i/66,112,1.5,0,math.tau)
                cr.fill()
            if duration:
                x = 62+352*fraction
                source(cr,RED)
                cr.arc(x,112,3.6,0,math.tau)
                cr.fill()

    def _island(self,cr,w,now,animated):
        q = self.sheet.value
        player = self.players.current
        media = player and self.page=='media'
        timing = self.timer.remaining>0
        token = 'timer' if timing else 'wave' if player and player.playing else 'pause' if player else 'night'
        if self.time.hour in range(6,18) and not timing and not player:
            token = 'day'
        if timing:
            caption = self.timer.label() + (' FOCUS' if self.timer.deadline else ' PAUSED')
        elif player:
            caption = player.title
        else:
            caption = self.time.strftime('%a %d %b').upper()
        # Outside the drawer, the input target extends right to the monitor edge.
        if caption != self.measured_caption:
            self.caption_width = text_width(cr, caption, 18, 900, 'Doto')
            self.measured_caption = caption
        self.compact = min(300, max(136, 62+self.caption_width))
        self.compact = min(self.compact, max(90,w-2*max(self.hit['left'][0]+self.hit['left'][2],
                                                       w-self.hit['right'][0])-18))
        self.scale = min(1,(w-24)/476,(self.height-16)/344)
        self.left = w/2-238*self.scale
        expanded = self.opened or self.sheet.value>.94
        target_w = 476*self.scale if expanded else self.compact
        target_h = self.body.value*self.scale if expanded else 36
        self.hit['center'] = (w/2-target_w/2,0,target_w,target_h+9)
        active = False
        cr.save()
        cr.translate(self.left,9)
        cr.scale(self.scale,self.scale)
        start = self.compact/self.scale
        width = 476-(476-start)*(1-q)**5
        height = self.body.value-(self.body.value-36)*(1-q)**1.45
        radius = 18+16*math.sqrt(q)+6*math.sin(q*math.pi)
        rounded(cr,238-width/2+.5,.5,width-1,height-1,radius,'#060606','#373737')
        cr.rectangle(239-width/2,1,width-2,height-2)
        cr.clip()
        # Carry the red LED into the large picture; dimensions and timing mirror
        # the shell's Vessel: width moves first, controls trail the lower edge.
        activity = self.page not in ('calendar','system')
        label_width = min(self.caption_width, start-62)
        origin = 238-(label_width+30)/2+10
        rise = smooth(q/.57)
        mix = smooth((q-.05)/.20)
        x = origin+(57.5-origin)*(1-(1-q)**7)
        y = 18+36.5*rise
        if mix<1:
            cr.push_group()
            led(cr,token,x,y,20*(1+mix*.65),True,now if animated else 0)
            cr.pop_group_to_source()
            cr.paint_with_alpha(1-mix)
            active |= token=='wave'
        if q<.14:
            exit_ = smooth((q-.015)/.125)
            cr.push_group()
            text(cr,caption,origin+20,18-6*exit_,18,WHITE,900,
                 max_width=label_width,family='Doto')
            cr.pop_group_to_source()
            cr.paint_with_alpha(1-exit_)
        if activity and mix>0:
            mode = ('playing' if player.playing else 'paused') if media else (
                'focus' if self.page=='focus' else 'night' if self.time.hour>=18 or self.time.hour<6 else 'day')
            self._control(cr,57.5,54.5,75,lambda _: self.players.cycle() if media and len(self.players.clients)>1
                          else self._set_page('calendar'),hover=False)
            cr.push_group()
            face(cr,x,y,75*(.28+.72*rise),mode,now if animated else 0,self.timer.fraction())
            cr.pop_group_to_source()
            cr.paint_with_alpha(mix)
            active |= mode=='playing'
        if q>.14:
            entry = smooth((now-self.switch)/.195) if animated else 1
            active |= entry<1
            def reveal(t,dy,callback):
                cr.save()
                cr.push_group()
                cr.translate(0,-dy*(1-t)-6*(1-entry))
                moving = callback()
                cr.pop_group_to_source()
                cr.paint_with_alpha(t*entry)
                cr.restore()
                return bool(moving)
            progress = smooth((q-.14)/.18)
            if self.page=='calendar':
                reveal(progress,10,lambda:self._calendar(cr))
            elif self.page=='system':
                reveal(progress,10,lambda:self._monitor(cr))
            elif media:
                reveal(progress,10,lambda:self._transport(cr,player))
            else:
                active |= reveal(progress,10,lambda:self._readout(cr,now,animated))
            if self.page in ('media','focus'):
                reveal(smooth((q-.31)/.25),16,lambda:self._track(cr,player,now))
            reveal(smooth((q-.53)/.33),24,lambda:self._footer(cr))
        cr.restore()
        return active

    def paint(self,cr,w,h,now):
        self.buttons.clear()
        self.hit.clear()
        animated = self.settings.get_property('gtk-enable-animations')
        motion = self.sheet.tick(now,animated,opening=self.opened)
        motion |= self.body.tick(now,animated)
        motion |= self.menu.tick(now,animated,opening=self.menu.goal>0)
        hidden = (self.workspaces.covered and getattr(self.app, 'autohide', False)
                  and self.point == (-1, -1) and not self.opened and not self.menu.goal)
        self.reveal.to(0 if hidden else 1, .22 if hidden else .19, now)
        motion |= self.reveal.tick(now, animated)
        cr.save()
        cr.translate(0, -54*(1-self.reveal.value))
        self._sides(cr,w,now)
        motion |= self._island(cr,w,now,animated)
        self._quick(cr,w,now)
        cr.restore()
        if self.notice:
            title, detail = self.notice
            size = min(w-24, max(224, self.compact+8, text_width(cr,detail,13,500,'Geist')+84))
            x = (w-size)/2
            top = 16+self.body.value*self.scale if self.opened and self.page != 'calendar' else 9
            cr.translate(0,top-9)
            rounded(cr,x+.5,9.5,size-1,61,28,'#090909','#393939')
            led(cr,'check' if title=='Screenshot taken' else 'timer' if title=='Focus complete'
                else 'warning',x+29,40,20,True)
            text(cr,title,x+51,30,15,WHITE,640,max_width=size-66)
            text(cr,detail,x+51,50,13,GREY,500,max_width=size-66)
        if hidden:
            self.region([(x, 0, width, 2) for x, _, width, _ in self.hit.values()])
        else:
            self.region(self.hit.values())
        return animated and motion
