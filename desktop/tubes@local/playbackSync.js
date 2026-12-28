import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

const time=()=>GLib.get_monotonic_time()/1e6;
const runtime=GLib.build_filenamev([GLib.get_user_data_dir(),'tubes-matrix','pico']);

// The local helper independently checks the audio node against this allowlist.
// A D-Bus object, URL or arbitrary app title cannot become a capture target.
const players=new Set(['spotify','brave','firefox','chromium','chrome','edge','vivaldi',
    'vlc','rhythmbox','elisa','strawberry','clementine','lollypop','audacious','mpv']);

export function playbackApp(entry) {
    const match=/^org\.mpris\.MediaPlayer2\.([a-z0-9_-]+)(?:\.|$)/i.exec(entry?.name);
    if (!match) return null;
    let app=match[1].toLowerCase();
    if (app==='microsoftedge' || app==='msedge') app='edge';
    if (app==='google-chrome') app='chrome';
    if (app==='brave-browser') app='brave';
    return players.has(app) ? app : null;
}

export const outputKeys=['lyrics-spotify-output','lyrics-brave-output','lyrics-other-outputs'];
export function permitted(app,settings) {
    return !!app && settings.get_boolean(outputKeys[app==='spotify' ? 0 : app==='brave' ? 1 : 2]);
}

export class PlaybackSync {
    constructor(receive) {
        this.receive=receive;
    }

    sync(player,lines,settings) {
        const entry=player.selected;
        const app=playbackApp(entry);
        if (!lines?.length || !player.playing || entry?.rate!==1 || !permitted(app,settings)) {
            this.stop();
            return;
        }
        const base=player.position-time();
        if (entry===this.entry && lines===this.lines && Math.abs(this.base-base)<.4) return;
        this.stop();
        this.entry=entry;
        this.base=base;
        this.lines=lines;
        try {
            const cancel=this.cancel=new Gio.Cancellable();
            const job=this.job=Gio.Subprocess.new([runtime+'/.venv/bin/python','-IB',
                runtime+'/native/playback.py'],Gio.SubprocessFlags.STDIN_PIPE | Gio.SubprocessFlags.STDOUT_PIPE);
            this.exchange(job.get_stdin_pipe(),job.get_stdout_pipe(),cancel,app,player);
        } catch {
            this.disconnect();
        }
    }

    exchange(output,source,cancel,app,player) {
        const fail=()=>{if (cancel===this.cancel) this.disconnect()};
        const request=JSON.stringify({player:app,lines:this.lines.map(x=>[x.text,null]),
            anchor:time(),position:player.position})+'\n';
        const bytes=new TextEncoder().encode(request);
        if (bytes.length>384*1024) {fail();return}
        const input=new Gio.DataInputStream({base_stream:source});
        const read=()=>input.read_line_async(GLib.PRIORITY_DEFAULT,cancel,(src,r)=>{
            try {
                const [line]=src.read_line_finish_utf8(r);
                if (cancel!==this.cancel) return;
                if (!line || line.length>128) {fail();return}
                const {line:index,start}=JSON.parse(line);
                if (Number.isInteger(index) && index>=0 && index<this.lines.length &&
                    (start===undefined || (Number.isSafeInteger(start) && start>=0 &&
                        start<86400000 && start<=player.position*1000+1000)))
                    this.receive(index,start);
                if (cancel===this.cancel) read();
            } catch {fail()}
        });
        output.write_all_async(bytes,GLib.PRIORITY_DEFAULT,cancel,(out,result)=>{
            try {
                out.write_all_finish(result);
                if (cancel===this.cancel) read();
            } catch {fail()}
        });
    }

    disconnect() {
        this.cancel?.cancel();
        this.cancel=null;
        this.job?.force_exit();
        this.job=null;
    }

    stop() {
        this.disconnect();
        this.lines=this.entry=null;
    }
}
