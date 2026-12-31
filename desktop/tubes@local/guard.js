import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

const helper=GLib.build_filenamev([GLib.get_user_data_dir(),'matrix-apps','quietguard.py']);
export function guardMode() {
    const marker=GLib.build_filenamev([GLib.get_user_state_dir(),'matrix-setup','profile']);
    try {
        if (new TextDecoder().decode(GLib.file_get_contents(marker)[1]).trim()!=='full' ||
            !GLib.file_test(helper,GLib.FileTest.IS_REGULAR)) return null;
    } catch { return null; }
    const external=GLib.build_filenamev([GLib.get_user_config_dir(),'systemd/user/quietguard.service']);
    return GLib.file_test(external,GLib.FileTest.EXISTS) ? 'standalone' : 'matrix';
}

const warnings=new Map([
    ['opened','A hidden sample file was opened. Backup tools can also trigger this alert.'],
    ['changed','A hidden sample file changed or was removed.'],
    ['burst','Many files were moved or removed in a monitored folder.'],
    ['overflow','Some file activity was missed because the event queue filled up.'],
]);

// Only a Full install can start the helper. No polling, filenames or file
// content cross into Shell. Pipe lifetime also handles abrupt session exits.
export function installGuard(settings,listen,notify) {
    if (guardMode()!=='matrix') return null;
    let current=null;
    const stop=()=>{
        const process=current;
        current=null;
        process?.get_stdin_pipe().close(null);
    };
    const failed=()=>{
        stop();
        settings.set_boolean('quietguard-enabled',false);
        notify('QuietGuard stopped','Check the sample folder and your file permissions before turning alerts back on.');
    };
    const refresh=()=>{
        stop();
        if (!settings.get_boolean('quietguard-enabled')) return;
        try {
            const dirs=['DOCUMENTS','DOWNLOAD','PICTURES','DESKTOP'].map(key=>
                GLib.get_user_special_dir(GLib.UserDirectory['DIRECTORY_'+key])).filter(Boolean);
            const process=Gio.Subprocess.new(['/usr/bin/python3','-IB',helper,GLib.get_user_data_dir(),...dirs],
                Gio.SubprocessFlags.STDIN_PIPE | Gio.SubprocessFlags.STDOUT_PIPE);
            current=process;
            const stream=new Gio.DataInputStream({base_stream:process.get_stdout_pipe()});
            const read=()=>stream.read_line_async(GLib.PRIORITY_DEFAULT,null,(_,result)=>{
                if (current!==process) return;
                try {
                    const [kind]=stream.read_line_finish_utf8(result);
                    if (kind===null) return failed();
                    if (warnings.has(kind)) notify('QuietGuard',warnings.get(kind));
                    read();
                } catch { failed(); }
            });
            read();
        } catch { failed(); }
    };
    listen(settings,'changed::quietguard-enabled',refresh);
    refresh();
    return stop;
}
