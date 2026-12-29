"""Linux PTY smoke tests. No graphics server or third-party modules required."""
import errno, fcntl, os, pty, re, signal, struct, subprocess, termios, time
from pathlib import Path
exe=str(Path(__file__).with_name('picofetch').resolve())
env=dict(os.environ,TERM='xterm-256color')
for k in ('NO_COLOR','PICO_NO_MOTION'):env.pop(k,None)
def fetch(cols,rows,*args,interrupt=None,options=None,resize_to=None):
    master,slave=pty.openpty()
    fcntl.ioctl(slave,termios.TIOCSWINSZ,struct.pack('HHHH',rows,cols,0,0))
    proc=subprocess.Popen([exe,*args],stdin=slave,stdout=slave,stderr=slave,env=env|(options or {}))
    os.close(slave)
    output=bytearray()
    try:
        while True:
            try:data=os.read(master,65536)
            except OSError as e:
                if e.errno==errno.EIO:break
                raise
            if not data:break
            output.extend(data)
            if interrupt and b'\x1b[?25l' in output:
                if resize_to:
                    new_cols,new_rows=resize_to
                    fcntl.ioctl(master,termios.TIOCSWINSZ,struct.pack('HHHH',new_rows,new_cols,0,0))
                proc.send_signal(interrupt)
                interrupt=None
    finally:
        os.close(master)
    return proc.wait(timeout=2),output.decode()
esc=re.compile(r'\033\[[?;\d]*[mAhl]')
for cols,rows in [(104,31),(99,27),(80,24),(80,18),(72,24),(68,15),(64,21),(58,32),(43,17),(42,16),(20,13),(19,12),(12,18),(160,52)]:
    _,text=fetch(cols,rows,'--welcome','--static')
    lines=esc.sub('',text).splitlines()
    assert len(lines)<rows, (cols,rows,len(lines))
    assert max(map(len,lines))<cols, (cols,rows,max(map(len,lines)),lines)
    if cols>=80:assert 'SYSTEM' in text
    print(f'{cols}x{rows}  {len(lines)} lines  {max(map(len,lines))} columns')
for flag in ('--welcome','--swim'):
    t=time.perf_counter()
    code,motion=fetch(104,31,flag)
    frames=re.split(r'\033\[19A\r',motion)
    assert code==0 and len(frames)==(55 if flag=='--swim' else 19)
    assert motion.startswith('\033[?25l') and motion.endswith('\033[?25h')
    assert len({esc.sub('',f) for f in frames})>=len(frames)-1
    end=esc.sub('',frames[-1]).splitlines()
    start=esc.sub('',frames[0]).splitlines()
    assert flag!='--swim' or start==end
    assert all(len(esc.sub('',f).splitlines())==19 for f in frames)
    print(flag,len(frames),'frames',round((time.perf_counter()-t)*1000),'ms')
for sig in (signal.SIGINT,signal.SIGTERM,signal.SIGWINCH):
    code,out=fetch(104,31,'--swim',interrupt=sig)
    assert out.endswith('\033[?25h') and (sig!=signal.SIGINT or code==130)
    print(sig.name,'cursor restored')
for opt in ({'NO_COLOR':'1'},{'TERM':'dumb'},{'PICO_NO_MOTION':'1'}):
    code,out=fetch(104,31,'--animate',options=opt)
    assert code==0 and '?25l' not in out
    assert 'PICO_NO_MOTION' in opt or '\033' not in out
assert b'\033' not in subprocess.check_output([exe,'--swim'],env=env)
assert subprocess.run([exe,'--invalid'],capture_output=True).returncode==2
print('Redirects, reduced motion, color options, invalid argument OK')

for session,expected in [('ubuntu:GNOME','GNOME'),('ubuntu:GNOME:Unity','GNOME'),
                         ('GNOME','GNOME'),('ubuntu:GNOME-like','ubuntu'),('KDE','KDE')]:
    code,text=fetch(104,31,'--no-logo','--plain',options={'XDG_CURRENT_DESKTOP':session})
    assert code==0 and re.search(r'DESKTOP\s+'+expected+r'\s*$',text,re.MULTILINE),session
print('Ubuntu GNOME and other desktop sessions OK')

# An early SIGWINCH used to exit successfully with only the first few dots.
def art(frame):
    return ''.join(c for c in frame if 0x2800<ord(c)<0x2900)
for start,finish in [((104,31),(104,31)),((104,31),(80,18)),((212,63),(55,20)),((212,63),(57,23)),
                     ((48,21),(140,38)),((104,31),(32,14)),((104,31),(43,9))]:
    code,out=fetch(*start,'--welcome',interrupt=signal.SIGWINCH,resize_to=finish)
    _,reference=fetch(*finish,'--welcome','--static')
    final=re.split(r'\033\[\d+A\r',out)[-1]
    assert code==0 and final.endswith('\033[?25h')
    assert art(reference) and art(final)==art(reference), (start,finish,len(art(final)))
    print(start,'->',finish,'complete koi',len(art(final)),'cells')

# Arbitrary values must never inject control sequences into plain output.
for value in ('a\033[32mb', 'a\x7fb', 'a\u009bb', 'a' * 94 + '中'):
    code,text=fetch(180,31,'--plain',options={'USER':value})
    assert code==0 and not re.search(r'[\x00-\x09\x0b\x0c\x0e-\x1f\x7f-\x9f]',text)
    assert '?' in text
bad=subprocess.run([exe,'--oops\033[31m'],capture_output=True)
assert bad.returncode==2 and b'\033' not in bad.stderr
print('Control characters and truncated UTF-8 handled')
