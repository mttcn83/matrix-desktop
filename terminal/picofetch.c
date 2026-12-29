#define _GNU_SOURCE
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <locale.h>
#include <wchar.h>
#include <wctype.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/ioctl.h>
#include <sys/statvfs.h>
#include <sys/utsname.h>
#include <time.h>
#include <unistd.h>
#define RGB(s) "\033[38;2;" s "m"
#include "art.h"
static const char *reset="\033[m";
static char frame[32768];
static size_t used;
static bool color,mini;
static unsigned width;
static volatile sig_atomic_t interrupted, resized;
static void stop(int sig){interrupted=sig;}
static void resize(int sig){(void)sig;resized=1;}
static void put(const char *s) {
    size_t n=strlen(s);
    if(n<=sizeof(frame)-used){memcpy(frame+used,s,n);used+=n;}
}
static void output(void){
    size_t off=0;
    while(off<used){
        ssize_t n=write(1,frame+off,used-off);
        if(n<0&&errno==EINTR)continue;
        if(n<=0)break;
        off+=n;
    }
    used=0;
}
static void paint(int col){if(color)put(col?ink[col]:reset);}
static bool input(const char *path,char *buf,size_t cap) {
    buf[0]=0;
    int fd=open(path,O_RDONLY|O_CLOEXEC);
    if(fd<0)return false;
    ssize_t n=read(fd,buf,cap-1);close(fd);
    if(n<=0)return false;
    while(n&&isspace((unsigned char)buf[n-1]))--n;
    buf[n]=0;return n>0;
}
static void clean(char *s) {
    // A partial multibyte value, or a terminal control, must stay inert.
    mbstate_t state={0};
    while(*s){
        wchar_t ch;
        size_t n=mbrtowc(&ch,s,MB_CUR_MAX,&state);
        if(n==(size_t)-1||n==(size_t)-2){
            state=(mbstate_t){0};
            *s++='?';
        }else{
            if(!iswprint(ch))memset(s,'?',n);
            s+=n;
        }
    }
}
static bool field(const char *s,const char *name,char *dst,size_t cap){
    size_t n=strlen(name);
    for(const char *q=s;q&&*q;){
        if(strncmp(q,name,n)==0){
            q+=n;
            while(*q==' '||*q=='\t'||*q=='='||*q==':'||*q=='"')q++;
            size_t len=strcspn(q,"\n\"");
            if(len>=cap)len=cap-1;
            memcpy(dst,q,len);dst[len]=0;clean(dst);return len>0;
        }
        q=strchr(q,'\n');if(q)q++;
    }
    *dst=0;return false;
}
static unsigned long long kb(const char *s,const char *k){
    char txt[48];return field(s,k,txt,sizeof txt)?strtoull(txt,NULL,10)*1024ULL:0;
}
static void human(uint64_t n,char *out,size_t cap){
    const char *unit[]={"B","KiB","MiB","GiB","TiB","PiB","EiB"};
    unsigned i=0;double size=(double)n;
    while(size>=1024&&i<6){size/=1024;i++;}
    if(!i)snprintf(out,cap,"%llu B",(unsigned long long)n);
    else snprintf(out,cap,"%.1f %s",size,unit[i]);
}
typedef struct {const char *name;char value[192];int bars;} Row;
static Row rows[24];
static char login[96],host[128],arch[80];
static void line(int y,const char *key,const char *fmt,...){
    rows[y].name=key;va_list ap;va_start(ap,fmt);
    vsnprintf(rows[y].value,sizeof rows[y].value,fmt,ap);va_end(ap);
    clean(rows[y].value);
}
static void metric(int y,const char *key,uint64_t n,uint64_t total){
    char a[40],b[40];human(n,a,sizeof a);human(total,b,sizeof b);
    line(y,key,"%s / %s",a,b);
    rows[y].bars=(int)(14.0*n/total+0.5);
}
static const char *env(const char *k,const char *fallback){
    const char *s=getenv(k);return s&&*s?s:fallback;
}
static void graphics(void){
    // Read local PCI names in a single pass, without waking a GPU.
    char vendors[2][7],devices[2][8];
    int count=0;
    for(int i=0;i<8 && count<2;i++){
        char path[96],v[24],d[24];
        snprintf(path,sizeof path,"/sys/class/drm/card%d/device/vendor",i);
        if(!input(path,v,sizeof v))continue;
        snprintf(path,sizeof path,"/sys/class/drm/card%d/device/device",i);
        if(!input(path,d,sizeof d))continue;
        unsigned vendor=strtoul(v,NULL,0)&0xffff, device=strtoul(d,NULL,0)&0xffff;
        snprintf(vendors[count],sizeof vendors[count],"%04x  ",vendor);
        snprintf(devices[count],sizeof devices[count],"\t%04x  ",device);
        line(11+count,"GPU","PCI %04x:%04x",vendor,device);
        count++;
    }
    if(!count)return;
    FILE *db=fopen("/usr/share/hwdata/pci.ids","r");
    if(!db)db=fopen("/usr/share/misc/pci.ids","r");
    if(!db)return;
    char buf[512];
    bool match[2]={0},found[2]={0};
    int pending=count;
    while(pending&&fgets(buf,sizeof buf,db)){
        if(isxdigit((unsigned char)buf[0])){
            for(int i=0;i<count;i++)match[i]=!strncmp(buf,vendors[i],6);
        }else if(buf[0]=='\t'&&buf[1]!='\t'){
            for(int i=0;i<count;i++){
                if(found[i]||!match[i]||strncmp(buf,devices[i],7))continue;
                buf[strcspn(buf,"\r\n")]=0;
                line(11+i,"GPU","%s",buf+7);
                found[i]=true;
                pending--;
            }
        }
    }
    fclose(db);
}
static void read_system(void){
    char buf[8192],a[128],b[96];
    struct utsname u={0};uname(&u);
    snprintf(login,sizeof login,"%s",env("USER",env("LOGNAME","user")));clean(login);
    snprintf(host,sizeof host,"%s",u.nodename);clean(host);
    snprintf(arch,sizeof arch,"%s",u.machine);clean(arch);
    input("/etc/os-release",buf,sizeof buf);field(buf,"NAME=",a,sizeof a);field(buf,"VERSION_ID=",b,sizeof b);
    line(3,"SYSTEM","%s%s%s",*a?a:u.sysname,*b?" ":"",b);
    line(4,"KERNEL","%s",u.release);
    struct timespec up={0};clock_gettime(CLOCK_BOOTTIME,&up);
    long mins=up.tv_sec/60;
    if(mins>=1440)line(7,"UPTIME","%ldd %ldh %ldm",mins/1440,mins/60%24,mins%60);
    else line(7,"UPTIME","%ldh %ldm",mins/60,mins%60);
    if(!mini){
        const char *desktop=env("XDG_CURRENT_DESKTOP","Linux");
        // Ubuntu prefixes the desktop name with its session identifier.
        const size_t prefix=sizeof("ubuntu:GNOME")-1;
        if(!strncasecmp(desktop,"ubuntu:GNOME",prefix)&&(!desktop[prefix]||desktop[prefix]==':'))
            desktop="GNOME";
        snprintf(a,sizeof a,"%s",desktop);
        a[strcspn(a,":")]=0;
        line(5,"DESKTOP","%s",a);
        snprintf(b,sizeof b,"/proc/%ld/comm",(long)getppid());
        input(b,a,sizeof a);
        if(!strstr(a,"sh")&&strcmp(a,"nu")){
            const char *s=env("SHELL","sh"),*end=strrchr(s,'/');
            snprintf(a,sizeof a,"%s",end?end+1:s);
        }
        line(6,"SHELL","%s",a);
        if(input("/sys/class/dmi/id/product_family",a,sizeof a)||input("/sys/class/dmi/id/product_name",a,sizeof a))
            line(9,"MODEL","%s",a);
        if(input("/proc/cpuinfo",buf,sizeof buf)&&field(buf,"model name",a,sizeof a))line(10,"CPU","%s",a);
        graphics();
    }
    if(input("/proc/meminfo",buf,sizeof buf)){
        uint64_t t=kb(buf,"MemTotal:"),avail=kb(buf,"MemAvailable:");
        if(t>=avail&&t)metric(14,"RAM",t-avail,t);
        t=kb(buf,"SwapTotal:");avail=kb(buf,"SwapFree:");
        if(t>=avail&&t)metric(15,"SWAP",t-avail,t);
    }
    struct statvfs fs;
    if(statvfs("/",&fs)==0&&fs.f_blocks&&fs.f_frsize)metric(16,"DISK /",(fs.f_blocks-fs.f_bfree)*fs.f_frsize,fs.f_blocks*fs.f_frsize);
    if(!mini&&input("/sys/class/power_supply/BAT0/uevent",buf,sizeof buf)){
        char status[64];field(buf,"POWER_SUPPLY_STATUS=",status,sizeof status);
        bool ac=input("/sys/class/power_supply/ADP0/online",b,sizeof b)&&b[0]=='1';
        if(ac&&!strcmp(status,"Not charging"))strcpy(status,"AC Connected");
        else if(ac&&!strcmp(status,"Charging"))strcpy(status,"Charging, AC Connected");
        else if(ac&&!strcmp(status,"Full"))strcpy(status,"Full, AC Connected");
        if(field(buf,"POWER_SUPPLY_CAPACITY=",a,sizeof a)){
            line(17,"POWER","%s%%  %s",a,status);
            rows[17].bars=(int)((strtoul(a,NULL,10)*14+50)/100);
        }
    }
}
static void dots(unsigned bits){
    if(used+3>=sizeof frame)return;
    frame[used++]=(char)0xe2;frame[used++]=(char)(0xa0|(bits>>6));frame[used++]=(char)(0x80|(bits&63));
}
// Each pose only changes the dots that moved relative to the resting fish.
static void pose_frame(unsigned short *pixels,const void *model,size_t bytes,
                       const unsigned short changes[][2],const unsigned short *offset,int pose){
    memcpy(pixels,model,bytes);
    for(int j=offset[pose];j<offset[pose+1];j++)pixels[changes[j][0]]=changes[j][1];
}
static void sprite(const unsigned short *row,int count,int y,int phase,bool reveal){
    int last=0;
    for(int x=0;x<count;x++){
        int mask=row[x]&255,col=row[x]>>8;
        if(reveal){
            int age=phase-(y*19/count+(count-x)*3/count);
            if(age<0)mask=0;
            else if(age<4){
                static const int stipple[]={0x11,0x55,0xdd,0xff};
                mask&=stipple[age];
                col=col==2||col==5?(age<2?4:5):(age<2?8:6);
            }
        }
        if(mask&&col!=last){paint(col);last=col;}
        if(mask)dots(mask);else put(" ");
    }
    paint(0);
}
static void fit(const char *s,unsigned room){
    if(strlen(s)<=room){put(s);return;}
    if(!room)return;
    unsigned n=room-1;
    while(n&&((s[n]&0xc0)==0x80))n--;
    if(n<sizeof(frame)-used){memcpy(frame+used,s,n);used+=n;}
    put("…");
}
static void data(int n,unsigned space,int phase,bool reveal){
    if(n==1){
        if(strlen(login)+strlen(host)+1<=space){
            paint(1);put(login);paint(2);put("@");paint(1);put(host);
        }else{paint(1);fit(login,space);}
        paint(0);
    }else if(rows[n].name){
        if(space>12){
            paint(7);put(rows[n].name);paint(0);
            for(size_t i=strlen(rows[n].name);i<9;i++)put(" ");
            space-=9;
        }
        if(n>=14&&space>=16+strlen(rows[n].value)){
            int bars=rows[n].bars;
            if(reveal&&phase<14)bars=(bars*phase+7)/14;
            for(int i=0;i<14;i++){
                if(i==0||i==bars)paint(i<bars?2:8);
                put("▰");
            }
            paint(0);put("  ");space-=16;
        }
        paint(1);fit(rows[n].value,space);
        if(n==3&&strlen(rows[n].value)+2+strlen(arch)<=space){put("  ");paint(6);put(arch);}
        paint(0);
    }
}
typedef struct {
    int margin,height,lines;
    bool show,large,mid,art_only;
} Layout;

static Layout layout(bool tty,bool welcome,bool requested_mini,bool off){
    struct winsize ws={0};
    if(tty)ioctl(1,TIOCGWINSZ,&ws);
    width=ws.ws_col?ws.ws_col:180;
    mini=requested_mini||(welcome&&((ws.ws_row&&ws.ws_row<23)||width<66));
    Layout v={.lines=ws.ws_row};
    v.show=!off&&width>=(welcome?20u:58u);
    v.large=v.show&&!mini&&width>=99;
    v.mid=v.show&&!v.large&&width>=80&&(!mini||welcome);
    v.art_only=v.show&&width<43;
    v.margin=!v.show?2:v.large?52:v.mid?33:22;
    v.height=mini?(v.mid?12:9):19;
    return v;
}

int main(int argc,char **argv){
    setlocale(LC_CTYPE,"");
    bool tty=isatty(1),swim=false,animate=false,off=false,welcome=false;
    color=tty&&!getenv("NO_COLOR")&&strcmp(env("TERM",""),"dumb");
    for(int i=1;i<argc;i++){
        const char *s=argv[i];
        if(!strcmp(s,"--mini"))mini=true;
        else if(!strcmp(s,"--welcome"))welcome=animate=true;
        else if(!strcmp(s,"--animate")){animate=true;swim=false;}
        else if(!strcmp(s,"--swim")||!strcmp(s,"--orbit"))swim=animate=true;
        else if(!strcmp(s,"--static"))animate=false;
        else if(!strcmp(s,"--plain"))color=false;
        else if(!strcmp(s,"--color"))color=true;
        else if(!strcmp(s,"--no-logo"))off=true;
        else if(!strcmp(s,"--help")||!strcmp(s,"-h")){
            puts("picofetch  •  Matrix\n  --welcome    Adaptive animated greeting\n  --mini       Compact output\n  --animate    Reveal the koi and fill the meters\n  --swim      Swim through one full stroke\n  --static     Single frame (default)\n  --plain      Disable ANSI colors\n  --color      Force truecolor\n  --no-logo    Text only");return 0;
        }else{fputs("picofetch: unknown option, see --help\n",stderr);return 2;}
    }
    const bool requested_mini=mini;
    if(tty&&animate)signal(SIGWINCH,resize);
    Layout view=layout(tty,welcome,requested_mini,off);
    if(!color||!tty||!view.show||getenv("PICO_NO_MOTION")||
       (view.lines&&view.lines<=view.height))animate=false;
    read_system();
    int steps=animate?(swim&&(view.large||view.mid)?POSES:18):0;
    unsigned short pixels[19*46];
    bool keycheck=animate&&isatty(0);
    if(animate){signal(SIGINT,stop);signal(SIGTERM,stop);put("\033[?25l");}
    for(int tick=0;tick<=steps;tick++){
        if(interrupted&&tick)break;
        // Rewind the previous drawing, even if the new layout is shorter.
        if(tick){char up[24];snprintf(up,sizeof up,"\033[%dA\r",view.height);put(up);}
        if(resized){
            resized=0;
            bool was_mini=mini;
            unsigned old_width=width;
            Layout previous=view;
            view=layout(tty,welcome,requested_mini,off);
            if(was_mini&&!mini)read_system();
            if(tick&&(old_width!=width||view.height!=previous.height))put("\033[J");
            // A resize is not cancellation. Complete the reveal even if
            // the new terminal is too short to animate in place.
            if(!view.show||(view.lines&&view.lines<=view.height))tick=steps;
        }
        bool large=view.large,mid=view.mid,show=view.show;
        int height=view.height,margin=view.margin;
        int pose=(POSES+tick-steps)%POSES;
        bool reveal=animate&&(!swim||steps<POSES);
        if(large)pose_frame(pixels,koi,sizeof koi,koi_changes,koi_offset,pose);
        if(mid)pose_frame(pixels,medium,sizeof medium,medium_changes,medium_offset,pose);
        for(int i=0;i<height;i++){
            static const int compact[]={0,1,2,3,4,7,14,16,18};
            static const int short_map[]={0,1,2,3,4,7,8,14,16,18,18,18};
            int n=!mini?i:mid?short_map[i]:compact[i];
            if(view.art_only){
                for(unsigned pad=(width-17)/2;pad;pad--)put(" ");
                sprite(mini_art[i],17,i,tick,reveal);put("\n");
                continue;
            }
            if(width>3)put("  ");
            if(large){
                sprite(pixels+46*i,46,i,tick,reveal);put("    ");
            }else if(mid){
                int y=i-(mini?0:3);
                if(y>=0&&y<12)sprite(pixels+y*28,28,y,tick,reveal);
                else put("                            ");
                put("   ");
            }else if(show){
                int y=i-(mini?0:5);
                if(y>=0&&y<9)sprite(mini_art[y],17,y,tick,reveal);
                else put("                 ");
                put("   ");
            }
            data(n,width>(unsigned)margin+1?width-margin-1:0,tick,reveal);
            put("\n");
        }
        if(tick==steps&&animate)put("\033[?25h");
        output();
        if(tick<steps){
            struct pollfd keys={0,POLLIN,0};
            if(poll(&keys,keycheck?1:0,16)>0)tick=steps-1;
        }
    }
    if(interrupted){put("\033[m\033[?25h");output();}
    return interrupted?128+interrupted:0;
}
