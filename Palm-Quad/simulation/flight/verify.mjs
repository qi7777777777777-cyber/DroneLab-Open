import assert from 'node:assert/strict';
import {FlightSim, MAP, CEILING_Y} from './physics.js';
import {parseTrack,Track,LIMIT,heading,clock} from './telemetry.js';
const sim = new FlightSim();
function advance(seconds,input={}){
  let hit=false;
  for(let n=0;n<Math.round(seconds*120);n++){
    sim.step(1/120,input);
    const f=sim.state();
    assert.ok([f.x,f.y,f.z,f.vx,f.vy,f.vz,f.roll,f.pitch,f.yaw].every(Number.isFinite));
    assert.ok(f.x>=MAP.minX && f.x<=MAP.maxX && f.z>=MAP.minZ && f.z<=MAP.maxZ && f.y>=0 && f.y<=CEILING_Y+.01);
    hit ||= f.contact;
  }
  return {...sim.state(),hit};
}
let f=advance(1);assert.ok(f.grounded && Math.abs(f.y)<.005);
const rest=f;const before=sim.state();for(const dt of [0,-1,NaN,Infinity])sim.step(dt,{up:1});assert.deepEqual(sim.state(),before);advance(1,{up:.4});f=advance(2);
console.log('Hover', f.y, 'm');
assert.ok(f.y>.7 && f.y<1.4 && Math.abs(f.vy)<.1);
assert.ok(Math.abs(advance(4).y-f.y)<.1);
f=advance(2.5,{forward:.4});const stop=advance(3);
assert.ok(!f.hit&&!stop.hit&&stop.z<0.4&&Math.abs(stop.vz)<.06);
f=advance(2.5,{up:-.4});assert.ok(advance(1).grounded);
sim.reset();advance(1,{up:.4});advance(1);advance(1.65,{yaw:.4});
f=advance(2);assert.ok(heading(f.yaw)>70&&heading(f.yaw)<110);
assert.ok(advance(1,{forward:.4}).x>f.x+.4);
sim.reset();advance(1,{up:.4});advance(1);
assert.ok(advance(7,{right:.4}).hit,'lateral wall or obstacle contact');
sim.reset();advance(1,{up:.4});advance(1);
assert.ok(advance(6,{up:1}).y<=CEILING_Y+.01);
sim.reset();assert.ok(Math.abs(sim.state().z-rest.z)<.01);
const t=new Track();
for(let i=0;i<LIMIT+3;i++)t.push({...rest,t:i/20});
assert.equal(t.length,LIMIT);assert.equal(t.at(0).t,.15);
assert.equal(t.at(LIMIT-1).t,(LIMIT+2)/20);
assert.equal(heading(-90),270);assert.equal(clock(61.2),'01:01.2');
const csv=t.export(MAP.home).trim().split('\r\n');
assert.equal(csv.length,LIMIT+1);assert.deepEqual(csv[1].split(',').slice(0,4),['SIM_LOCAL','0.15000','0.00000','0.00000']);
const data=t.export(MAP.home);
assert.equal(parseTrack(data,MAP).length,LIMIT);
for(const changed of [data.replace('SIM_LOCAL','GPS'),data.replace('0.15000','1.25000'),data.replace('0.15000','NaN')]){
  assert.throws(()=>parseTrack(changed,MAP));
}
console.log('PASS: hover, G1 traverse, braking, touchdown, heading, collision, ceiling, reset, buffer and CSV');
