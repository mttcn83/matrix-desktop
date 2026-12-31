// gjs -m desktop/test_panel_size.js
import {installPanelSize,panelMetrics} from './tubes@local/panelSize.js';

function check(condition,reason) {
    if (!condition) throw Error(reason);
}

let previous=0;
for (let h=36;h<=64;h++) {
    const {top,bottom,pill,inner,px}=panelMetrics(h);
    check(top+bottom+pill===h && Math.abs(top-bottom)<=1,'balanced margins at '+h);
    check(pill>=previous && inner+2===pill,'monotone pill at '+h);
    check(px(20)<=inner && px(18)>=12,'compact glyph and text at '+h);
    previous=pill;
}

let height=54, placements=0;
const panel={
    min_height_set:true,min_height:29,natural_height_set:false,
    set_height(value) {this.min_height=this.natural_height=value;},
};
const theme={scale_factor:1};
const owner={
    config:{get_int:key=>key==='island-panel-height' ? height : 0},
    groups:[{style:'color: white;'}, {}, {}],primaryPill:{style:null},
    satellite:{child:{}},phase:{},panelTime:{},calendar:{},launch:{child:{}},rail:{},
    drawer:{opened:false,place(){ placements++; }},
};
owner.island=owner.groups[1];
const signals=new Map();
const restore=installPanelSize(owner,panel,theme,(_obj,key,fn)=>signals.set(key,fn));
check(panel.natural_height===54 && owner.panelSize.top===9,'original height');
check(owner.primaryPill.style.includes('height: 34px') && owner.panelTime.style.includes('font-size: 18px'),'original style');
owner.drawer.opened=true;
height=36;
signals.get('changed::island-panel-height')();
check(panel.natural_height===36 && placements===1,'resize an open island');
check(owner.primaryPill.style.includes('height: 22px') && owner.satellite.style.includes('width: 22px'),'both pills');
check(owner.panelTime.style.includes('font-size: 12px') && owner.phase.style.includes('width: 13px'),'compact style');
theme.scale_factor=2;
signals.get('notify::scale-factor')();
check(panel.natural_height===72 && owner.panelSize.top===6,'stage scale and logical margins');
owner.island.style='color: red;';
restore();
check(panel.min_height===29 && panel.natural_height===-1,'restore size requests');
check(owner.primaryPill.style===null && owner.groups[0].style==='color: white;' &&
    owner.island.style==='color: red;','preserve native and external styles');
print('PASS: panel geometry, live resizing, scaling and restoration');
