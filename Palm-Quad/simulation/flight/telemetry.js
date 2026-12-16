// Synthetic local frame, not sensor or geographic data.
export const RATE=20, LIMIT=600*RATE+1;
export class Track {
  constructor(){this.clear()}
  clear(){this.frames=[];this.first=0}
  push(frame){
    const copy={...frame};
    if(this.frames.length<LIMIT) this.frames.push(copy);
    else {this.frames[this.first]=copy; this.first=(this.first+1)%LIMIT}
  }
  get length(){return this.frames.length}
  at(i){return this.frames[(this.first+i)%LIMIT]}
  export(home={x:0,z:0}){
    const lines=['source,t_s,x_right_m,z_back_m,height_m,vx_mps,vz_mps,climb_mps,roll_deg,pitch_deg,heading_deg,contact,grounded,tumbled'];
    for(let i=0;i<this.length;i++){
      const f=this.at(i);
      lines.push(['SIM_LOCAL',...[f.t,f.x-home.x,f.z-home.z,f.y,f.vx,f.vz,f.vy,f.roll,f.pitch,heading(f.yaw)].map(n=>n.toFixed(5)),+f.contact,+f.grounded,+!!f.tumbled].join(','));
    }
    return lines.join('\r\n')+'\r\n';
  }
}
export const heading=v=>((v%360)+360)%360;
export function clock(t){
  const d=Math.floor(t*10+1e-6),pad=n=>String(n).padStart(2,'0');
  return pad(Math.floor(d/600))+':'+pad(Math.floor(d/10)%60)+'.'+(d%10);
}
function context(canvas){
  const w=canvas.clientWidth,h=canvas.clientHeight,d=Math.min(devicePixelRatio,2);
  if(canvas.width!==Math.round(w*d)||canvas.height!==Math.round(h*d)){
    canvas.width=Math.round(w*d);canvas.height=Math.round(h*d);
  }
  const c=canvas.getContext('2d');c.setTransform(d,0,0,d,0,0);c.clearRect(0,0,w,h);
  return [c,w,h]
}
export function mapDraw(el,map,track,index,f){
  const [c,w,h]=context(el),dx=map.maxX-map.minX,dz=map.maxZ-map.minZ;
  const scale=Math.min((w-10)/dx,(h-9)/dz);
  if(scale<=0)return;
  const x=v=>w/2+(v-(map.minX+map.maxX)/2)*scale,z=v=>h/2+(v-(map.minZ+map.maxZ)/2)*scale;
  c.fillStyle='#0b141e';c.fillRect(0,0,w,h);
  c.strokeStyle='#223240';c.lineWidth=1;c.beginPath();
  for(let i=Math.ceil(map.minX);i<=map.maxX;i++){c.moveTo(x(i),z(map.minZ));c.lineTo(x(i),z(map.maxZ))}
  for(let i=Math.ceil(map.minZ);i<=map.maxZ;i++){c.moveTo(x(map.minX),z(i));c.lineTo(x(map.maxX),z(i))}
  c.stroke();c.strokeStyle='#69808d';c.strokeRect(x(map.minX),z(map.minZ),dx*scale,dz*scale);
  c.fillStyle='#ae7950';
  for(const b of map.obstacles)c.fillRect(x(b.x-b.w/2),z(b.z-b.d/2),Math.max(1,b.w*scale),Math.max(1,b.d*scale));
  c.font='bold 10px monospace';c.textAlign='center';c.textBaseline='middle';
  for(const p of map.pads){
    c.fillStyle='#123e40';c.beginPath();c.arc(x(p.x),z(p.z),8,0,2*Math.PI);c.fill();
    c.strokeStyle='#4bafac';c.stroke();c.fillStyle='#bcfbec';c.fillText(p.label.split(" ")[0],x(p.x),z(p.z));
  }
  c.lineWidth=1.8;c.strokeStyle='#63e9c1';c.beginPath();
  for(let i=0;i<=index;i+=Math.max(1,Math.ceil(index/1500))){const p=track.at(i);c.lineTo(x(p.x),z(p.z))}
  c.lineTo(x(f.x),z(f.z));c.stroke();
  c.save();c.translate(x(f.x),z(f.z));c.rotate(f.yaw*Math.PI/180);
  c.fillStyle='#70ffdc';c.strokeStyle='#071b21';c.beginPath();c.moveTo(0,-9);c.lineTo(6,7);c.lineTo(0,4);c.lineTo(-6,7);c.closePath();c.stroke();c.fill();c.restore();
}
export function graphDraw(el,track,index){
  const [c,w,h]=context(el),start=Math.max(0,index-15*RATE);
  if(h<16)return;
  let top=1;for(let i=start;i<=index;i++)top=Math.max(top,Math.ceil(track.at(i).y*1.08));
  c.font='11px Consolas,monospace';c.fillStyle='#a6bbcc';c.strokeStyle='#2b4050';c.lineWidth=1;
  for(let i=0;i<=2;i++){let y=7+(h-14)*i/2;c.fillText(String(top*(2-i)/2),0,y+4);c.beginPath();c.moveTo(26,y);c.lineTo(w,y);c.stroke()}
  c.strokeStyle='#68ebcb';c.lineWidth=2;c.beginPath();
  for(let i=start;i<=index;i++){const p=track.at(i);c.lineTo(w-3-(index-i)/(15*RATE)*(w-29),h-7-(h-14)*p.y/top)}
  c.stroke();
}

// Accept only this lab's local simulation log. Never interpret a real GPS/IMU file as a simulated trajectory.
export function parseTrack(text,map){
  const lines=text.trim().split(/\r?\n/);
  const out=new Track();
  if(lines.shift()!==out.export().trim()||lines.length<2||lines.length>LIMIT)throw Error('仅支持本实验室导出的模拟 CSV（至少两帧）');
  for(const line of lines){
    const row=line.split(',');
    if(row.length!==14||row.shift()!=='SIM_LOCAL'||row.some(x=>!x.trim()||!Number.isFinite(+x)))throw Error('模拟记录格式有误');
    const [t,dx,dz,y,vx,vz,vy,roll,pitch,yaw,hit,land,tumbled]=row.map(Number);
    const x=dx+map.home.x,z=dz+map.home.z;
    if(t<0||t>1e9||(out.length&&Math.abs(t-out.at(out.length-1).t-1/RATE)>1e-5)
       ||x<map.minX||x>map.maxX||z<map.minZ||z>map.maxZ||y<0||y>20
       ||Math.max(Math.abs(vx),Math.abs(vz),Math.abs(vy))>100||Math.max(Math.abs(roll),Math.abs(pitch))>360
       ||yaw<0||yaw>360||![0,1].includes(hit)||![0,1].includes(land)||![0,1].includes(tumbled))throw Error('时间间隔或数值超出模拟范围');
    out.push({t,x,y,z,vx,vy,vz,roll,pitch,yaw,contact:Boolean(hit),grounded:Boolean(land),tumbled:Boolean(tumbled)});
  }
  return out
}
