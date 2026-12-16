import assert from 'node:assert/strict';
import { FlightSim, MAP, FIXED_DT } from './physics.js';

function stepFor(sim, seconds, input) {
  const n = Math.round(seconds / FIXED_DT);
  let sawContact = false;
  for (let i = 0; i < n; i++) {
    sim.step(FIXED_DT, input);
    if (sim.state().contact) sawContact = true;
  }
  return { state: sim.state(), sawContact };
}

// 1. MAP 契约与几何完整性检查
assert.ok(MAP.minX < MAP.maxX && MAP.minZ < MAP.maxZ, 'MAP 边界应合法');
assert.ok(typeof MAP.home.x === 'number' && typeof MAP.home.z === 'number', 'MAP.home 需含 x/z');
assert.ok(Array.isArray(MAP.obstacles) && MAP.obstacles.length >= 6, 'MAP.obstacles 应含门柱与障碍');
assert.ok(Array.isArray(MAP.pads) && MAP.pads.length >= 3, 'MAP.pads 应含起降点');
for (const ob of MAP.obstacles) {
  assert.ok(ob.w > 0 && ob.d > 0 && ob.h > 0, '障碍物尺寸必须为正');
}

// 2. 初始状态与返回独立纯对象检查
const sim = new FlightSim();
const s0 = sim.state();
assert.equal(Math.round(s0.x * 1000), Math.round(MAP.home.x * 1000));
assert.equal(Math.round(s0.z * 1000), Math.round(MAP.home.z * 1000));
assert.ok(s0.y >= 0 && s0.y < 0.01, `初始应落地 y=${s0.y}`);
assert.equal(s0.grounded, true, '初始 grounded 应为 true');
assert.equal(s0.contact, false, '初始 contact 应为 false');
assert.ok(Math.abs(s0.yaw) < 0.1 && Math.abs(s0.roll) < 0.1 && Math.abs(s0.pitch) < 0.1);
s0.x = 999;
assert.notEqual(sim.state().x, 999, 'state() 必须返回独立纯对象');

// 3. 起飞与平稳悬停
stepFor(sim, 0.85, { forward: 0, right: 0, up: 0.85, yaw: 0 });
const afterClimb = sim.state();
assert.ok(afterClimb.y > 0.7 && afterClimb.y < 2.1, `起飞后高度应合理: ${afterClimb.y.toFixed(3)}`);
assert.equal(afterClimb.grounded, false, '离地后 grounded 应为 false');

const hoverRes = stepFor(sim, 2.0, { forward: 0, right: 0, up: 0, yaw: 0 });
assert.ok(Math.abs(hoverRes.state.vy) < 0.08, `悬停垂直速度应收敛: ${hoverRes.state.vy.toFixed(4)}`);
assert.ok(Math.abs(hoverRes.state.y - afterClimb.y) < 0.35, '悬停高度应稳定保持');
assert.ok(Math.abs(hoverRes.state.roll) < 1.5 && Math.abs(hoverRes.state.pitch) < 1.5, '悬停姿态应回平');

// 4. 前飞（朝 -Z）+ 持续惯性滑行 + 穿越 G1 门洞
const zBeforeFwd = hoverRes.state.z;
const fwdRes = stepFor(sim, 0.75, { forward: 0.9, right: 0, up: 0, yaw: 0 });
assert.ok(fwdRes.state.z < zBeforeFwd - 0.8, `forward>0 应朝 -Z 移动: ${zBeforeFwd.toFixed(2)} -> ${fwdRes.state.z.toFixed(2)}`);
assert.ok(fwdRes.state.pitch < -5, `前飞应低头(pitch<0): ${fwdRes.state.pitch.toFixed(2)}`);
assert.ok(fwdRes.state.vz < -1.2, `前飞速度应朝 -Z: ${fwdRes.state.vz.toFixed(2)}`);

// 松手后检查持续惯性（0.25s 后仍有明显前向速度，2.5s 后平稳刹停）
const coastEarly = stepFor(sim, 0.25, { forward: 0, right: 0, up: 0, yaw: 0 }).state;
assert.ok(coastEarly.vz < -0.5, `松手初期应有持续惯性滑行: vz=${coastEarly.vz.toFixed(2)}`);
const coastLate = stepFor(sim, 2.5, { forward: 0, right: 0, up: 0, yaw: 0 }).state;
assert.ok(Math.abs(coastLate.vz) < 0.15, `惯性滑行后应平稳悬停: vz=${coastLate.vz.toFixed(2)}`);

// 5. 右移（朝 +X）与顺时针偏航（yaw > 0）
sim.reset();
stepFor(sim, 0.7, { forward: 0, right: 0, up: 0.8, yaw: 0 });
const rightRes = stepFor(sim, 0.6, { forward: 0, right: 0.8, up: 0, yaw: 0 }).state;
assert.ok(rightRes.x > 0.45, `right>0 应朝 +X 移动: x=${rightRes.x.toFixed(2)}`);
assert.ok(rightRes.roll > 4, `右移应向右倾侧(roll>0): roll=${rightRes.roll.toFixed(2)}`);

sim.reset();
stepFor(sim, 0.7, { forward: 0, right: 0, up: 0.8, yaw: 0 });
const yawRes = stepFor(sim, 0.75, { forward: 0, right: 0, up: 0, yaw: 1.0 }).state;
assert.ok(yawRes.yaw > 50 && yawRes.yaw < 130, `yaw>0 应顺时针增大: yaw=${yawRes.yaw.toFixed(1)}`);
// 转向约 +90° 后前飞应主要朝 +X 移动
const xBeforeTurnFwd = yawRes.x;
const turnFwd = stepFor(sim, 0.6, { forward: 0.9, right: 0, up: 0, yaw: 0 }).state;
assert.ok(turnFwd.x > xBeforeTurnFwd + 0.5, `右转后前飞应朝 +X: ${xBeforeTurnFwd.toFixed(2)} -> ${turnFwd.x.toFixed(2)}`);

// 6. 穿过 G1 门洞无碰撞 vs 撞击障碍物触发 contact
sim.reset();
stepFor(sim, 0.65, { forward: 0, right: 0, up: 0.85, yaw: 0 });
const passGate = stepFor(sim, 1.8, { forward: 0.8, right: 0, up: 0, yaw: 0 });
assert.ok(passGate.state.z < 0.0, `应顺利穿过 G1(z=0.4): z=${passGate.state.z.toFixed(2)}`);
assert.equal(passGate.sawContact, false, '正中穿过 G1 门洞不应发生碰撞');

// 撞击右侧墙面或障碍物测试
sim.reset();
stepFor(sim, 0.65, { forward: 0, right: 0, up: 0.85, yaw: 0 });
const crashRes = stepFor(sim, 3.0, { forward: 0, right: 1.0, up: 0, yaw: 0 });
assert.equal(crashRes.sawContact, true, '持续右飞撞墙/检修台必须触发 contact=true');

// 7. 平稳降落与 reset 复位
sim.reset();
stepFor(sim, 0.65, { forward: 0, right: 0, up: 0.8, yaw: 0 });
const landRes = stepFor(sim, 1.8, { forward: 0, right: 0, up: -0.7, yaw: 0 }).state;
assert.ok(landRes.y < 0.03, `降落后应贴近地面: y=${landRes.y.toFixed(4)}`);
assert.equal(landRes.grounded, true, '降落后 grounded 应为 true');

sim.reset();
const resetState = sim.state();
assert.equal(Math.round(resetState.x * 1000), Math.round(MAP.home.x * 1000));
assert.equal(Math.round(resetState.z * 1000), Math.round(MAP.home.z * 1000));
assert.equal(resetState.y, 0);
assert.equal(resetState.grounded, true);
assert.equal(resetState.contact, false);

console.log('ALL PHYSICS TESTS PASSED', {
  afterClimbY: Number(afterClimb.y.toFixed(3)),
  hoverVy: Number(hoverRes.state.vy.toFixed(4)),
  fwdZ: Number(fwdRes.state.z.toFixed(3)),
  coastEarlyVz: Number(coastEarly.vz.toFixed(3)),
  coastLateVz: Number(coastLate.vz.toFixed(3)),
  yawDeg: Number(yawRes.yaw.toFixed(1)),
  passGateZ: Number(passGate.state.z.toFixed(3)),
  landY: Number(landRes.y.toFixed(4)),
});
