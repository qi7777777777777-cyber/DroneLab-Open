import * as CANNON from 'cannon-es';

const DEG2RAD = Math.PI / 180;
const RAD2DEG = 180 / Math.PI;

export const FIXED_DT = 1 / 120;
export const CEILING_Y = 5.2;

// 掌心四轴物理碰撞包络（与 world.js 视觉尺寸一致）
const DRONE_HALF_W = 0.17;
const DRONE_HALF_H = 0.055;
const DRONE_HALF_D = 0.17;
const DRONE_MASS = 0.5;
const GRAVITY = 9.81;

// 两道穿越门结构（左右立柱同时收入 MAP.obstacles，顶部横梁用于 3D 渲染与空中碰撞）
export const GATES = Object.freeze([
  Object.freeze({
    id: 'G1',
    label: 'G1 主航道门',
    x: 0.0,
    z: 0.4,
    openingW: 2.4,
    openingH: 2.2,
    pillarW: 0.3,
    pillarD: 0.3,
    beamH: 0.35,
    color: '#F59E0B',
  }),
  Object.freeze({
    id: 'G2',
    label: 'G2 回航门',
    x: -4.6,
    z: -2.4,
    openingW: 2.4,
    openingH: 2.2,
    pillarW: 0.3,
    pillarD: 0.3,
    beamH: 0.35,
    color: '#0EA5E9',
  }),
]);

// 场景内带语义标签的障碍元数据（与 MAP.obstacles 一一对应）
export const OBSTACLE_PROPS = Object.freeze([
  // G1 左右立柱
  { id: 'G1-L', kind: 'gate_pillar', gateId: 'G1', x: -1.35, z: 0.4, w: 0.3, d: 0.3, h: 2.55 },
  { id: 'G1-R', kind: 'gate_pillar', gateId: 'G1', x: 1.35, z: 0.4, w: 0.3, d: 0.3, h: 2.55 },
  // G2 左右立柱
  { id: 'G2-L', kind: 'gate_pillar', gateId: 'G2', x: -5.95, z: -2.4, w: 0.3, d: 0.3, h: 2.55 },
  { id: 'G2-R', kind: 'gate_pillar', gateId: 'G2', x: -3.25, z: -2.4, w: 0.3, d: 0.3, h: 2.55 },
  // 橙黄工业安全柱与障碍箱
  { id: 'OB-1', kind: 'pillar', label: '01', x: -1.4, z: -3.2, w: 0.75, d: 0.75, h: 2.8 },
  { id: 'OB-2', kind: 'crate', label: '02', x: 1.8, z: -4.6, w: 1.2, d: 1.1, h: 1.2 },
  { id: 'OB-3', kind: 'cabinet', label: '03', x: -6.4, z: -8.4, w: 1.4, d: 1.4, h: 1.8 },
  { id: 'OB-4', kind: 'barrier', label: '04', x: 4.8, z: -6.8, w: 2.2, d: 0.55, h: 1.35 },
  // 工业检修桌
  { id: 'WB-1', kind: 'workbench', label: '检修台', x: 6.3, z: 3.6, w: 1.6, d: 3.2, h: 0.92 },
]);

// 导出固定地图契约，供外部小地图/轨迹回放绘制
export const MAP = Object.freeze({
  minX: -8,
  maxX: 8,
  minZ: -11,
  maxZ: 7,
  home: Object.freeze({ x: 0, z: 4.5 }),
  obstacles: Object.freeze(
    OBSTACLE_PROPS.map(({ x, z, w, d, h }) => Object.freeze({ x, z, w, d, h }))
  ),
  pads: Object.freeze([
    Object.freeze({ x: 0, z: 4.5, label: 'H1 起飞' }),
    Object.freeze({ x: 4.8, z: -0.6, label: 'P1 悬停' }),
    Object.freeze({ x: -0.6, z: -8.2, label: 'P2 折返' }),
  ]),
});

function clamp(v, lo, hi) {
  if (!Number.isFinite(v)) return 0;
  return v < lo ? lo : v > hi ? hi : v;
}

function wrapAngleDeg(deg) {
  let a = ((deg + 180) % 360 + 360) % 360 - 180;
  if (a === -180) a = 180;
  return a;
}

function angleDiffRad(target, current) {
  let d = target - current;
  while (d > Math.PI) d -= Math.PI * 2;
  while (d < -Math.PI) d += Math.PI * 2;
  return d;
}

/**
 * 将机体四元数解算为 (roll, pitch, yaw)（单位：度）
 * 约定（Three.js Y 向上，初始机头朝 -Z，+X 为右）：
 * - yaw: 顺时针为正（向右转增大）
 * - pitch: 抬头为正，低头前飞为负
 * - roll: 向右倾侧为正，向左倾侧为负
 * 对应旋转序列：Euler(pitchRad, -yawRad, -rollRad, 'YXZ')
 */
function quatToDroneEulerDeg(q) {
  const x = q.x;
  const y = q.y;
  const z = q.z;
  const w = q.w;

  // 从四元数提取 YXZ 欧拉角：R = Ry(ey) * Rx(ex) * Rz(ez)
  // 旋转矩阵第三列（local +Z）与第二列（local +Y）
  const m12 = 2 * (y * z - w * x); // -sin(ex)
  const m02 = 2 * (x * z + w * y); // sin(ey)*cos(ex)
  const m22 = 1 - 2 * (x * x + y * y); // cos(ey)*cos(ex)
  const m10 = 2 * (x * y + w * z); // cos(ex)*sin(ez)
  const m11 = 1 - 2 * (x * x + z * z); // cos(ex)*cos(ez)

  const sinEx = clamp(-m12, -1, 1);
  const ex = Math.asin(sinEx);

  let ey = 0;
  let ez = 0;
  if (Math.abs(sinEx) < 0.9999) {
    ey = Math.atan2(m02, m22);
    ez = Math.atan2(m10, m11);
  } else {
    const m20 = 2 * (x * z - w * y);
    const m00 = 1 - 2 * (y * y + z * z);
    ey = Math.atan2(-m20, m00);
    ez = 0;
  }

  return {
    pitch: ex * RAD2DEG,
    yaw: wrapAngleDeg(-ey * RAD2DEG),
    roll: -ez * RAD2DEG,
  };
}

export class FlightSim {
  constructor() {
    this._accumulator = 0;
    this._world = null;
    this._droneBody = null;
    this._floorBody = null;
    this._contactTimer = 0;
    this._obstacleContactNow = false;
    this._grounded = true;
    this._targetYawRad = 0;
    this._holdAltitude = 0;
    this._altHoldActive = false;
    this._tumbled = false;
    this._cmdForward = 0;
    this._cmdRight = 0;
    this._cmdUp = 0;
    this._cmdYaw = 0;

    this._initWorld();
    this.reset();
  }

  _initWorld() {
    const world = new CANNON.World({
      gravity: new CANNON.Vec3(0, -GRAVITY, 0),
    });
    world.broadphase = new CANNON.SAPBroadphase(world);
    world.solver.iterations = 10;

    const droneMat = new CANNON.Material('drone');
    const envMat = new CANNON.Material('env');
    const floorMat = new CANNON.Material('floor');

    world.addContactMaterial(
      new CANNON.ContactMaterial(droneMat, envMat, {
        friction: 0.35,
        restitution: 0.32,
      })
    );
    world.addContactMaterial(
      new CANNON.ContactMaterial(droneMat, floorMat, {
        friction: 0.65,
        restitution: 0.08,
      })
    );

    // 地面 y = 0
    const floorBody = new CANNON.Body({
      type: CANNON.Body.STATIC,
      material: floorMat,
    });
    floorBody.addShape(new CANNON.Plane());
    floorBody.quaternion.setFromEuler(-Math.PI / 2, 0, 0);
    world.addBody(floorBody);
    this._floorBody = floorBody;

    const addStaticBox = (cx, cy, cz, w, h, d) => {
      const body = new CANNON.Body({
        type: CANNON.Body.STATIC,
        material: envMat,
        position: new CANNON.Vec3(cx, cy, cz),
      });
      body.addShape(new CANNON.Box(new CANNON.Vec3(w / 2, h / 2, d / 2)));
      world.addBody(body);
      return body;
    };

    // 机库四面墙壁与天花板
    const wallT = 0.6;
    const spanX = MAP.maxX - MAP.minX;
    const spanZ = MAP.maxZ - MAP.minZ;
    const midX = (MAP.minX + MAP.maxX) / 2;
    const midZ = (MAP.minZ + MAP.maxZ) / 2;

    addStaticBox(midX, CEILING_Y + wallT / 2, midZ, spanX + wallT * 2, wallT, spanZ + wallT * 2);
    addStaticBox(MAP.minX - wallT / 2, CEILING_Y / 2, midZ, wallT, CEILING_Y, spanZ + wallT * 2);
    addStaticBox(MAP.maxX + wallT / 2, CEILING_Y / 2, midZ, wallT, CEILING_Y, spanZ + wallT * 2);
    addStaticBox(midX, CEILING_Y / 2, MAP.minZ - wallT / 2, spanX + wallT * 2, CEILING_Y, wallT);
    addStaticBox(midX, CEILING_Y / 2, MAP.maxZ + wallT / 2, spanX + wallT * 2, CEILING_Y, wallT);

    // 障碍物与门柱碰撞体（与 MAP.obstacles 严格一致）
    for (const ob of MAP.obstacles) {
      addStaticBox(ob.x, ob.h / 2, ob.z, ob.w, ob.h, ob.d);
    }

    // 两道穿越门顶部横梁碰撞体
    for (const gate of GATES) {
      const totalW = gate.openingW + gate.pillarW * 2;
      const beamCenterY = gate.openingH + gate.beamH / 2;
      addStaticBox(gate.x, beamCenterY, gate.z, totalW, gate.beamH, gate.pillarD + 0.06);
    }

    // 掌心四轴刚体
    const droneBody = new CANNON.Body({
      mass: DRONE_MASS,
      material: droneMat,
      linearDamping: 0.08,
      angularDamping: 0.18,
    });
    droneBody.addShape(new CANNON.Box(new CANNON.Vec3(DRONE_HALF_W, DRONE_HALF_H, DRONE_HALF_D)));
    droneBody.allowSleep = false;

    droneBody.addEventListener('collide', (event) => {
      const other = event.body;
      const impactVel = Math.abs(event.contact.getImpactVelocityAlongNormal());
      if (other === this._floorBody) {
        // 仅重摔地面时记为碰撞告警，平稳着陆不误报
        if (impactVel > 1.85) {
          this._contactTimer = Math.max(this._contactTimer, 0.18);
          if (impactVel > 4.2) {
            this._tumbled = true;
          }
        }
      } else {
        this._obstacleContactNow = true;
        this._contactTimer = Math.max(this._contactTimer, 0.16);
        if (impactVel > 3.6) {
          // 高速撞击障碍物可能引发翻滚失控
          this._tumbled = true;
        }
      }
    });

    world.addBody(droneBody);

    this._world = world;
    this._droneBody = droneBody;
  }

  reset() {
    const b = this._droneBody;
    b.position.set(MAP.home.x, DRONE_HALF_H, MAP.home.z);
    b.velocity.set(0, 0, 0);
    b.angularVelocity.set(0, 0, 0);
    b.quaternion.set(0, 0, 0, 1);
    b.force.set(0, 0, 0);
    b.torque.set(0, 0, 0);

    this._accumulator = 0;
    this._contactTimer = 0;
    this._obstacleContactNow = false;
    this._grounded = true;
    this._targetYawRad = 0;
    this._holdAltitude = 0;
    this._altHoldActive = false;
    this._tumbled = false;
    this._cmdForward = 0;
    this._cmdRight = 0;
    this._cmdUp = 0;
    this._cmdYaw = 0;
  }

  step(dt, input = {}) {
    if (!Number.isFinite(dt) || dt <= 0) return;
    const safeDt = Math.min(dt, 0.1);
    const forward = clamp(input?.forward ?? 0, -1, 1);
    const right = clamp(input?.right ?? 0, -1, 1);
    const up = clamp(input?.up ?? 0, -1, 1);
    const yaw = clamp(input?.yaw ?? 0, -1, 1);

    // 若调用方传入标准 1/120 秒，直接精确走一步，避免浮点累积抖动
    if (Math.abs(safeDt - FIXED_DT) < 1e-6) {
      this._stepFixed(FIXED_DT, forward, right, up, yaw);
      return;
    }

    this._accumulator += safeDt;
    let guard = 0;
    while (this._accumulator >= FIXED_DT - 1e-9 && guard < 16) {
      this._stepFixed(FIXED_DT, forward, right, up, yaw);
      this._accumulator -= FIXED_DT;
      guard++;
    }
    if (this._accumulator < 0) this._accumulator = 0;
  }

  _stepFixed(dt, rawForward, rawRight, rawUp, rawYaw) {
    const b = this._droneBody;

    // 操纵平滑低通，水平保留柔和过渡感，垂直/偏航响应更干脆
    const horizSmooth = 1 - Math.exp(-14 * dt);
    const vertSmooth = 1 - Math.exp(-26 * dt);
    this._cmdForward += (rawForward - this._cmdForward) * horizSmooth;
    this._cmdRight += (rawRight - this._cmdRight) * horizSmooth;
    this._cmdUp += (rawUp - this._cmdUp) * vertSmooth;
    this._cmdYaw += (rawYaw - this._cmdYaw) * vertSmooth;

    const fwdCmd = Math.abs(this._cmdForward) < 0.01 ? 0 : this._cmdForward;
    const rgtCmd = Math.abs(this._cmdRight) < 0.01 ? 0 : this._cmdRight;
    const upCmd = Math.abs(this._cmdUp) < 0.01 ? 0 : this._cmdUp;
    const yawCmd = Math.abs(this._cmdYaw) < 0.01 ? 0 : this._cmdYaw;

    const altitude = Math.max(0, b.position.y - DRONE_HALF_H);
    const euler = quatToDroneEulerDeg(b.quaternion);

    // 检测当前机体局部 +Y 轴在世界 Y 轴上的投影（判断倾覆程度）
    const bodyUp = b.quaternion.vmult(new CANNON.Vec3(0, 1, 0));
    const uprightDot = bodyUp.y;
    if (uprightDot < 0.35) {
      this._tumbled = true;
    }

    // 地面状态判定
    const nearFloor = altitude <= 0.028 && Math.abs(b.velocity.y) < 0.22;
    if (nearFloor && upCmd <= 0.04) {
      this._grounded = true;
    } else if (altitude > 0.045 || (upCmd > 0.05 && !this._tumbled)) {
      this._grounded = false;
    }

    if (this._tumbled) {
      // 失控状态：飞控停止有效自稳，保留残余空气阻尼与自然坠落，需 reset() 恢复
      b.force.set(-b.velocity.x * 0.25, 0, -b.velocity.z * 0.25);
      b.torque.set(0, 0, 0);
    } else if (this._grounded && upCmd <= 0.05) {
      // 地面待机态：平稳停放，水平/角速度收敛，支持原地待命
      this._altHoldActive = false;
      this._holdAltitude = 0;
      this._targetYawRad = euler.yaw * DEG2RAD;

      const groundDamp = 6.0;
      b.force.set(
        -b.velocity.x * DRONE_MASS * groundDamp,
        upCmd < -0.05 ? upCmd * 1.5 : 0,
        -b.velocity.z * DRONE_MASS * groundDamp
      );
      this._applyAttitudeControl(0, this._targetYawRad, 0, 0.65);
    } else {
      // 空中辅助自稳飞行模式
      const MAX_HORIZ_SPEED = 4.6;
      const MAX_CLIMB_SPEED = 2.6;
      const MAX_DESCENT_SPEED = 2.1;
      const MAX_YAW_RATE_RAD = 135 * DEG2RAD;
      const MAX_TILT_DEG = 23;

      // 1. 航向角目标积分（yawCmd > 0 顺时针右转）
      if (Math.abs(yawCmd) > 0.02) {
        this._targetYawRad = wrapAngleDeg((this._targetYawRad + yawCmd * MAX_YAW_RATE_RAD * dt) * RAD2DEG) * DEG2RAD;
      } else {
        // 无偏航输入时平滑锁住当前航向，防止碰撞后持续偏转
        const yawErr = angleDiffRad(this._targetYawRad, euler.yaw * DEG2RAD);
        if (Math.abs(yawErr) > 0.35) {
          this._targetYawRad = euler.yaw * DEG2RAD;
        }
      }

      const yawRad = euler.yaw * DEG2RAD;
      const sinY = Math.sin(yawRad);
      const cosY = Math.cos(yawRad);

      // 水平前向 (-Z 经顺时针 yaw 旋转) 与右向 (+X 经顺时针 yaw 旋转)
      const fwdX = sinY;
      const fwdZ = -cosY;
      const rgtX = cosY;
      const rgtZ = sinY;

      // 2. 水平惯性控制：有输入时柔和加速，松手时低阻尼自然滑行后平稳悬停
      const hasHorizInput = Math.abs(fwdCmd) > 0.02 || Math.abs(rgtCmd) > 0.02;
      const targetVx = (fwdX * fwdCmd + rgtX * rgtCmd) * MAX_HORIZ_SPEED;
      const targetVz = (fwdZ * fwdCmd + rgtZ * rgtCmd) * MAX_HORIZ_SPEED;

      const horizGain = hasHorizInput ? 3.4 : 1.75;
      let ax = (targetVx - b.velocity.x) * horizGain;
      let az = (targetVz - b.velocity.z) * horizGain;

      const maxHorizAccel = 11.5;
      const aMag = Math.hypot(ax, az);
      if (aMag > maxHorizAccel) {
        const s = maxHorizAccel / aMag;
        ax *= s;
        az *= s;
      }

      // 3. 垂直高度控制 + 平稳定高悬停
      let ay = 0;
      if (Math.abs(rawUp) > 0.03) {
        this._altHoldActive = false;
        const targetVy = upCmd > 0 ? upCmd * MAX_CLIMB_SPEED : upCmd * MAX_DESCENT_SPEED;
        ay = (targetVy - b.velocity.y) * 5.2;
      } else {
        if (!this._altHoldActive) {
          this._holdAltitude = Math.max(0.15, altitude + b.velocity.y * 0.12);
          this._altHoldActive = true;
        }
        const altErr = this._holdAltitude - altitude;
        const targetVy = clamp(altErr * 2.6, -1.8, 1.8);
        ay = (targetVy - b.velocity.y) * 5.8;
      }
      ay = clamp(ay, -10.0, 14.0);

      // 根据当前机体竖直度调制升力效率，保持物理一致性
      const liftEfficiency = clamp((uprightDot - 0.3) / 0.7, 0.25, 1.0);
      const totalFy = DRONE_MASS * (GRAVITY + ay) * liftEfficiency;

      b.force.set(DRONE_MASS * ax, totalFy, DRONE_MASS * az);

      // 4. 目标姿态（俯仰/滚转反映真实加减速倾角）
      const localAx = ax * rgtX + az * rgtZ;
      const localAf = ax * fwdX + az * fwdZ;
      const targetPitchDeg = clamp(-fwdCmd * MAX_TILT_DEG - localAf * 1.15, -28, 28);
      const targetRollDeg = clamp(rgtCmd * MAX_TILT_DEG + localAx * 1.15, -28, 28);

      this._applyAttitudeControl(targetPitchDeg * DEG2RAD, this._targetYawRad, targetRollDeg * DEG2RAD, 1.0);
    }

    // 推进物理引擎一步
    this._obstacleContactNow = false;
    this._world.step(dt);

    if (this._contactTimer > 0) {
      this._contactTimer = Math.max(0, this._contactTimer - dt);
    }

    // 更新接地状态
    const postAlt = b.position.y - DRONE_HALF_H;
    if (postAlt <= 0.025 && Math.abs(b.velocity.y) < 0.2 && upCmd <= 0.04) {
      this._grounded = true;
    } else if (postAlt > 0.045) {
      this._grounded = false;
    }
  }

  _applyAttitudeControl(targetPitchRad, targetYawRad, targetRollRad, gainScale) {
    const b = this._droneBody;
    const euler = quatToDroneEulerDeg(b.quaternion);

    const pitchErr = targetPitchRad - euler.pitch * DEG2RAD;
    const rollErr = targetRollRad - euler.roll * DEG2RAD;
    const yawErr = angleDiffRad(targetYawRad, euler.yaw * DEG2RAD);

    // 将世界角速度转换到机体局部系做精确阻尼
    const localOmega = b.quaternion.inverse().vmult(b.angularVelocity);

    // Three.js / Cannon 局部轴约定：
    // +X 轴正向旋转 = 抬头（pitch+）
    // +Y 轴正向旋转 = 逆时针（yaw-），故顺时针右转需 -Y 力矩
    // +Z 轴正向旋转 = 左倾（roll-），故向右倾侧需 -Z 力矩
    const kpTilt = 0.24 * gainScale;
    const kdTilt = 0.042 * gainScale;
    const kpYaw = 0.18 * gainScale;
    const kdYaw = 0.036 * gainScale;

    const tauX = clamp(pitchErr * kpTilt - localOmega.x * kdTilt, -0.35, 0.35);
    const tauY = clamp(-yawErr * kpYaw - localOmega.y * kdYaw, -0.28, 0.28);
    const tauZ = clamp(-rollErr * kpTilt - localOmega.z * kdTilt, -0.35, 0.35);

    const worldTorque = b.quaternion.vmult(new CANNON.Vec3(tauX, tauY, tauZ));
    b.torque.set(worldTorque.x, worldTorque.y, worldTorque.z);
  }

  state() {
    const b = this._droneBody;
    const euler = quatToDroneEulerDeg(b.quaternion);
    const rawY = b.position.y - DRONE_HALF_H;
    const y = Math.abs(rawY) < 1e-4 ? 0 : Math.max(0, rawY);

    return {
      x: b.position.x,
      y,
      z: b.position.z,
      vx: b.velocity.x,
      vy: b.velocity.y,
      vz: b.velocity.z,
      roll: euler.roll,
      pitch: euler.pitch,
      yaw: euler.yaw,
      contact: this._obstacleContactNow || this._contactTimer > 0,
      grounded: this._grounded,
      tumbled: this._tumbled,
    };
  }
}
