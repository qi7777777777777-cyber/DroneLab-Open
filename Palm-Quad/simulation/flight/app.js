import {FlightSim,MAP} from './physics.js';
import {createWorld} from './world.js';
import {parseTrack,Track,RATE,clock,heading,mapDraw,graphDraw} from './telemetry.js';

const $=id=>document.getElementById(id);
const say=(id,text)=>{$(id).textContent=text};
const keys=new Set(),session=new Track();
let track=session;
const hz=120, step=1/hz;
let gain=0.4;
let sim,world,current,ticks=0,paused=false,view='chase',cursor=null,playing=false;
let last=0,acc=0,dirty=true,ui=true,lastUi=0,hitUntil=-1,wasFlying=false;
const replay=()=>cursor!==null;
const runningReplay=()=>replay()||ticks===0;
function sample(){
  const s=sim.state();
  if(![s.x,s.y,s.z,s.vx,s.vy,s.vz,s.roll,s.pitch,s.yaw].every(Number.isFinite))throw Error('数值异常，请重置');
  return {...s,t:ticks/hz,contact:!!s.contact,grounded:!!s.grounded};
}
function refresh(){dirty=ui=true}
function release(){keys.clear();acc=0;last=0;refresh()}
function reset(){
  sim.reset();track=session;cursor=null;paused=playing=wasFlying=false;ticks=0;hitUntil=-1;
  track.clear();current=sample();track.push(current);release();
}
function setView(v){
  view=v;document.querySelectorAll('[data-view]').forEach(b=>b.classList.toggle('on',b.dataset.view===view));
  $('sight').hidden=v!=='fpv';refresh()
}
function toggle(){
  if(replay()){
    if(cursor>=track.length-1)cursor=0;
    playing=!playing;
  }else paused=!paused;
  release()
}
function revisit(i,auto=false){
  cursor=Math.min(track.length-1,Math.max(0,i));playing=auto;release()
}
function live(){track=session;cursor=null;playing=false;paused=false;release()}
function play(){
  if(playing){playing=false;refresh();return}
  revisit(!replay()||cursor>=track.length-1?0:cursor,true)
}
function pauseForBlur(){paused=true;playing=false;release()}
function tick(){
  const held=k=>gain*Number(keys.has(k));
  sim.step(step,{forward:held('KeyW')-held('KeyS'),right:held('KeyD')-held('KeyA'),
    up:held('KeyE')-held('KeyQ'),yaw:held('ArrowRight')-held('ArrowLeft')});
  ticks++;current=sample();
  if(current.contact&&!current.grounded)hitUntil=current.t+0.5;
  if(current.y>.2)wasFlying=true;
  if(ticks%(hz/RATE)===0)track.push(current);
}
function renderUi(f,index){
  const r=replay(),hold=r?!playing:paused;
  const distance=Math.hypot(f.x-MAP.home.x,f.z-MAP.home.z);
  const warn=r?f.contact&&!f.grounded:f.t<hitUntil;
  say('status',f.tumbled?'失稳':r?'航迹回放':warn?'碰到障碍':f.grounded?'已着地':'飞行中');
  $('status').classList.toggle('warn',warn);say('pause',hold?'▶ 继续':'Ⅱ 暂停');
  $('notice').hidden=!paused||r;
  say('notice','已暂停 · 空格继续');say('source',track!==session?'文件回放':r?'回放数据':'模拟实时');
  say('play',playing?'Ⅱ 暂停回放':'▶ 回放');say('time',clock(f.t));
  $('csv').disabled=track.length<2;$('live').disabled=!r;$('play').disabled=$('seek').disabled=track.length<2;
  $('seek').max=track.length-1;$('seek').value=index;
  say('alt',Math.max(0,f.y).toFixed(2));say('speed',Math.hypot(f.vx,f.vz).toFixed(2));say('climb',f.vy.toFixed(2));
  say('hdg',String(Math.round(heading(f.yaw))%360).padStart(3,'0'));
  say('roll',f.roll.toFixed(1)+'°');say('pitch',f.pitch.toFixed(1)+'°');
  say('pos','X '+(f.x-MAP.home.x).toFixed(1)+'  Z '+(f.z-MAP.home.z).toFixed(1)+' m');
  say('distance','距起点 '+distance.toFixed(1)+' m');
  if(view==='fpv')$('horizon').style.transform='translate(-50%,-50%) translateY('+(f.pitch*2)+'px) rotate('+(-f.roll)+'deg)';
  say('hint',f.tumbled?'碰撞失稳 · 按 R 重置':r?'回放中 · 返回操控可继续飞行':warn?'松开按键，调整方向后再移动':!wasFlying?'按住 E 升至 1 米，松开悬停':f.grounded?'已落地 · 拖动时间轴复盘':'沿机头方向移动 · 松开按键减速');
  mapDraw($('map'),MAP,track,index,f);graphDraw($('chart'),track,index);
}
function frame(now){
  try{
    const dt=last?Math.min((now-last)/1000,.1):0;last=now;
    const active=replay()?playing:!paused;
    if(active){
      if(replay()){
        cursor=Math.min(track.length-1,cursor+dt*RATE);
        if(cursor>=track.length-1){playing=false;ui=true}
      }else{
        acc+=dt;while(acc>=step){tick();acc-=step}
      }
    }
    if(active||dirty||ui){
      const index=replay()?Math.floor(cursor):track.length-1,f=replay()?track.at(index):current;
      world.render(f,view,f.t,runningReplay());
      if(ui||now-lastUi>=50||!playing&&replay()){renderUi(f,index);lastUi=now;ui=false}
      dirty=false
    }
    requestAnimationFrame(frame)
  }catch(e){failure(e)}
}
function failure(e){
  $('notice').hidden=false;say('notice','模拟器暂停 · '+e.message+'。请使用开启硬件加速的 Chrome 或 Edge。');console.error(e);
}
function download(){
  const link=document.createElement('a'),url=URL.createObjectURL(new Blob([track.export(MAP.home)],{type:'text/csv'}));
  link.href=url;link.download='DroneLab_SIM_'+new Date().toISOString().replace(/[:.]/g,'-')+'.csv';
  link.click();setTimeout(()=>URL.revokeObjectURL(url),2000)
}
try{
  sim=new FlightSim();world=createWorld($('world'));reset();
  $('gain').onclick=()=>{gain=gain===1?0.4:1;say('gain',gain===1?'标准速度':'低速练习')};
  document.querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>setView(b.dataset.view));
  $('pause').onclick=toggle;$('reset').onclick=reset;$('play').onclick=play;$('live').onclick=live;$('csv').onclick=download;
  $('seek').oninput=()=>revisit(+$('seek').value);
  $('load').onclick=()=>{pauseForBlur();$('file').click()};
  $('file').onchange=async()=>{
    const file=$('file').files[0];if(!file)return;
    try{
      if(file.size>3000000)throw Error('模拟文件超过 3 MB');
      const loaded=parseTrack(await file.text(),MAP);
      track=loaded;revisit(0,true)
    }catch(e){alert(e.message)}finally{$('file').value=''}
  };
  $('help').onclick=()=>{pauseForBlur();$('guide').showModal()};
  $('close').onclick=()=>$('guide').close();
  $('guide').onclose=()=>{$('help').blur();refresh()};
  const controls=['KeyW','KeyA','KeyS','KeyD','KeyQ','KeyE','ArrowLeft','ArrowRight'];
  window.addEventListener('keydown',e=>{
    if(e.ctrlKey||e.metaKey||e.altKey||$('guide').open)return;
    const c=e.code;
    if(!controls.includes(c)&&!['Digit1','Digit2','Digit3','Space','KeyR'].includes(c))return;
    e.preventDefault();if(e.repeat)return;
    if(c==='Space')toggle();else if(c==='KeyR')reset();
    else if(c.startsWith('Digit'))setView(['chase','fpv','top'][+c.at(-1)-1]);
    else if(!replay()&&!paused)keys.add(c)
  });
  window.addEventListener('keyup',e=>keys.delete(e.code));
  window.addEventListener('blur',pauseForBlur);
  document.addEventListener('visibilitychange',()=>{if(document.hidden)pauseForBlur()});
  new ResizeObserver(refresh).observe($('scene'));
  requestAnimationFrame(frame);
}catch(e){failure(e)}
