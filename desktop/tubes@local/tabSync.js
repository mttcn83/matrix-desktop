import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

const time=()=>GLib.get_monotonic_time()/1e6;
const socket=Gio.File.new_for_path(GLib.build_filenamev([GLib.get_user_runtime_dir(),'matrix-spotify.sock']));

// The browser owns this local socket only after an explicit toolbar click.
// Disconnecting releases the model and stops the tab's analysis branch.
export class TabSync {
    constructor(receive) {
        this.receive=receive;
    }

    sync(player,lines) {
        const entry=player.selected;
        if (!lines?.length || !player.playing || entry?.rate!==1 ||
            !/^org\.mpris\.MediaPlayer2\.brave(?:\.|$)/i.test(entry.name)) {
            this.stop();
            return;
        }
        const base=player.position-time();
        if (entry===this.entry && lines===this.lines && Math.abs(this.base-base)<.4) return;
        this.stop();
        this.entry=entry;
        this.base=base;
        this.lines=lines;
        this.player=player;
        try {
            this.monitor=socket.monitor_file(Gio.FileMonitorFlags.NONE,null);
            this.monitor.connect('changed',(_m,_file,_other,event)=>{
                if (event===Gio.FileMonitorEvent.CREATED || event===Gio.FileMonitorEvent.MOVED_IN)
                    this.attach();
            });
            if (socket.query_exists(null)) this.attach();
        } catch {
            this.stop();
        }
    }

    attach() {
        if (this.cancel || !this.lines) return;
        const cancel=this.cancel=new Gio.Cancellable();
        const client=new Gio.SocketClient();
        const address=new Gio.UnixSocketAddress({path:socket.get_path()});
        const fail=()=>{if (cancel===this.cancel) this.disconnect()};
        client.connect_async(address,cancel,(obj,res)=>{
            try {
                const conn=obj.connect_finish(res);
                if (cancel!==this.cancel) {conn.close(null);return}
                this.conn=conn;
                const request=JSON.stringify({lines:this.lines.map(x=>[x.text,x.time]),
                    anchor:time(),position:this.player.position})+'\n';
                const stream=conn.get_output_stream();
                const bytes=new TextEncoder().encode(request);
                if (bytes.length>384*1024) {fail();return}
                stream.write_all_async(bytes,GLib.PRIORITY_DEFAULT,cancel,(out,result)=>{
                    try {
                        out.write_all_finish(result);
                        if (cancel!==this.cancel) return;
                        const input=new Gio.DataInputStream({base_stream:conn.get_input_stream()});
                        const read=()=>input.read_line_async(GLib.PRIORITY_DEFAULT,cancel,(src,r)=>{
                            try {
                                const [line]=src.read_line_finish_utf8(r);
                                if (cancel!==this.cancel) return;
                                if (!line || line.length>128) {fail();return}
                                const {line:index,offset}=JSON.parse(line);
                                if (Number.isInteger(index) && index>=0 && index<this.lines.length &&
                                    (offset===undefined || (Number.isInteger(offset) && Math.abs(offset)<=8000)))
                                    this.receive(index,offset);
                                if (cancel===this.cancel) read();
                            } catch {fail()}
                        });
                        read();
                    } catch {fail()}
                });
            } catch {fail()}
        });
    }

    disconnect() {
        this.cancel?.cancel();
        this.cancel=null;
        this.conn?.close_async(GLib.PRIORITY_DEFAULT,null,null);
        this.conn=null;
    }

    stop() {
        this.monitor?.cancel();
        this.monitor=null;
        this.disconnect();
        this.lines=this.player=this.entry=null;
    }
}
