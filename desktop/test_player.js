// gjs -m desktop/test_player.js on a GNOME installation. No session or audio required.
import GIRepository from 'gi://GIRepository?version=3.0';
import GLib from 'gi://GLib';

// Standalone GJS does not inherit Shell's private St and Clutter search paths.
const repo=GIRepository.Repository.dup_default();
for (const path of repo.get_search_path()) {
    const lib=GLib.path_get_dirname(path);
    const shell=GLib.build_filenamev([lib,'gnome-shell']);
    if (!GLib.file_test(shell,GLib.FileTest.IS_DIR)) continue;
    repo.prepend_search_path(shell);
    repo.prepend_library_path(shell);
    for (const version of repo.enumerate_versions('St')) {
        const mutter=GLib.build_filenamev([lib,'mutter-'+version]);
        repo.prepend_search_path(mutter);
        repo.prepend_library_path(mutter);
    }
}
const {Player}=await import('./tubes@local/player.js');

// Exercise the actual transition and readback paths without constructing
// Shell actors, subscribing to a session bus or waiting for a song to play.
const player=Object.create(Player.prototype);
const props={Rate:1,PlaybackStatus:'Playing',Metadata:{
    'mpris:trackid':new GLib.Variant('o','/first'),
    'mpris:length':new GLib.Variant('x',120000000),
    'xesam:title':new GLib.Variant('s','Test track'),
}};
const proxy={
    get_cached_property:key=>({deepUnpack:()=>props[key]}),
    call(method,args,flags,timeout,cancel,done) { done(this,{}); },
    call_finish() {},
};
const entry={name:'test',revision:0,stamp:0,base:0,rate:1,proxy};
let sample=0;
Object.assign(player,{selected:entry,players:new Map([[entry.name,entry]]),
    canSeek:true,length:120,update() {},
    property(_entry,_service,_key,receive) { receive(sample); },
});
function change(changed) {
    Object.assign(props,changed);
    player.refresh(entry,changed);
}
function expect(seconds,why) {
    const actual=player.position;
    if (!Number.isFinite(actual) || Math.abs(actual-seconds)>.2)
        throw new Error(why+': expected '+seconds+' seconds, got '+actual);
}

player.refresh(entry,null);
entry.stamp-=36;
change({PlaybackStatus:'Paused'});
expect(36,'zero Position readback on pause');
change({Position:0});
expect(36,'zero property while paused');
change({PlaybackStatus:'Playing'});
entry.stamp-=2;
player.resync(entry,true);
expect(38,'resume continues from the paused clock');
change({Rate:1.5,Position:0});
entry.stamp-=2;
expect(41,'rate changes preserve progress');
change({PlaybackStatus:'Paused',Position:0});
expect(41,'pause with bundled zero property');
sample=42000000;
player.resync(entry);
expect(42,'fresh paused readback');
change({PlaybackStatus:'Playing',Rate:1});
entry.stamp-=5;
change({PlaybackStatus:'Paused'});
expect(47,'repeated cached readback cannot rewind playback');
sample=0;
player.seekTo(0);
expect(0,'explicit seek to the beginning');
change({PlaybackStatus:'Playing'});
entry.stamp-=12;
change({Metadata:{...props.Metadata,'mpris:trackid':new GLib.Variant('o','/second')}});
expect(0,'new track with the same title');
entry.stamp-=8;
change({PlaybackStatus:'Stopped'});
change({PlaybackStatus:'Playing'});
expect(0,'replay starts a new clock');
print('Player clock checks passed');
