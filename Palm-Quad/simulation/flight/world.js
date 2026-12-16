import * as THREE from 'three';
import { STLLoader } from 'three/addons/loaders/STLLoader.js';
import { MAP, GATES, OBSTACLE_PROPS, CEILING_Y } from './physics.js';

import cfBodyStl from '../lab/assets/parts_3d/third_party/bitcraze_crazyflie/stl/cf_body.stl';
import motorMountsStl from '../lab/assets/parts_3d/third_party/bitcraze_crazyflie/stl/4_motormounts.stl';
import pinHeadersStl from '../lab/assets/parts_3d/third_party/bitcraze_crazyflie/stl/2_pinheaders.stl';
import motorsStl from '../lab/assets/parts_3d/third_party/bitcraze_crazyflie/stl/4_motors.stl';
import batteryStl from '../lab/assets/parts_3d/third_party/bitcraze_crazyflie/stl/battery.stl';
import batteryHolderStl from '../lab/assets/parts_3d/third_party/bitcraze_crazyflie/stl/battery_holder.stl';
import cwPropStl from '../lab/assets/parts_3d/third_party/bitcraze_crazyflie/stl/cw_prop.stl';
import ccwPropStl from '../lab/assets/parts_3d/third_party/bitcraze_crazyflie/stl/ccw_prop.stl';

const DEG2RAD = Math.PI / 180;
const DRONE_VISUAL_SCALE = 3.6; // ~0.33 m 视觉翼展，与物理包络匹配且在机库镜头中清晰可辨
const DRONE_BASE_OFFSET_Y = 0.055; // 对应 physics.js DRONE_HALF_H，保证 y=0 时机脚紧贴地面

function parseStlGeometry(loader, rawBytes) {
  let arrayBuffer = null;
  if (rawBytes instanceof ArrayBuffer) {
    arrayBuffer = rawBytes;
  } else if (ArrayBuffer.isView(rawBytes)) {
    arrayBuffer = rawBytes.buffer.slice(rawBytes.byteOffset, rawBytes.byteOffset + rawBytes.byteLength);
  }
  if (!arrayBuffer) return null;
  try {
    const geom = loader.parse(arrayBuffer);
    geom.computeVertexNormals();
    return geom;
  } catch {
    return null;
  }
}

function makeCanvasTexture(width, height, drawFn, options = {}) {
  const c = document.createElement('canvas');
  c.width = width;
  c.height = height;
  const ctx = c.getContext('2d');
  drawFn(ctx, width, height);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  if (options.repeatX || options.repeatY) {
    tex.wrapS = THREE.RepeatWrapping;
    tex.wrapT = THREE.RepeatWrapping;
    tex.repeat.set(options.repeatX || 1, options.repeatY || 1);
  }
  tex.anisotropy = options.anisotropy || 4;
  tex.needsUpdate = true;
  return tex;
}

function createConcreteTexture() {
  return makeCanvasTexture(
    512,
    512,
    (ctx, w, h) => {
      ctx.fillStyle = '#CBD2D9';
      ctx.fillRect(0, 0, w, h);

      // 细腻混凝土颗粒与明暗层次（确定性伪随机，保证离线复现一致）
      let seed = 1337;
      const rand = () => {
        seed = (seed * 16807) % 2147483647;
        return (seed - 1) / 2147483646;
      };
      for (let i = 0; i < 3600; i++) {
        const x = rand() * w;
        const y = rand() * h;
        const r = 1 + rand() * 4.5;
        const v = 185 + Math.floor(rand() * 34);
        ctx.fillStyle = `rgba(${v},${v + 3},${v + 6},0.16)`;
        ctx.fillRect(x, y, r, r);
      }

      // 混凝土地坪伸缩缝细线
      ctx.strokeStyle = 'rgba(100, 116, 139, 0.32)';
      ctx.lineWidth = 2;
      ctx.strokeRect(1, 1, w - 2, h - 2);
      ctx.strokeStyle = 'rgba(100, 116, 139, 0.16)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(w / 2, 0);
      ctx.lineTo(w / 2, h);
      ctx.moveTo(0, h / 2);
      ctx.lineTo(w, h / 2);
      ctx.stroke();
    },
    { repeatX: 8, repeatY: 9, anisotropy: 8 }
  );
}

function createHazardStripeTexture(baseColor = '#F59E0B', stripeColor = '#1E293B') {
  return makeCanvasTexture(
    256,
    256,
    (ctx, w, h) => {
      ctx.fillStyle = baseColor;
      ctx.fillRect(0, 0, w, h);
      ctx.fillStyle = stripeColor;
      const step = 36;
      for (let i = -h; i < w + h; i += step * 2) {
        ctx.beginPath();
        ctx.moveTo(i, 0);
        ctx.lineTo(i + step, 0);
        ctx.lineTo(i + step - h, h);
        ctx.lineTo(i - h, h);
        ctx.closePath();
        ctx.fill();
      }
    },
    { repeatX: 1, repeatY: 1 }
  );
}

function createPadTexture(label, isHome) {
  return makeCanvasTexture(512, 512, (ctx, w, h) => {
    const cx = w / 2;
    const cy = h / 2;
    ctx.clearRect(0, 0, w, h);

    // 外圈深蓝绿底盘
    ctx.beginPath();
    ctx.arc(cx, cy, 240, 0, Math.PI * 2);
    ctx.fillStyle = isHome ? '#0F766E' : '#115E59';
    ctx.fill();

    // 亮青绿外环
    ctx.lineWidth = 18;
    ctx.strokeStyle = isHome ? '#2DD4BF' : '#5EEAD4';
    ctx.beginPath();
    ctx.arc(cx, cy, 222, 0, Math.PI * 2);
    ctx.stroke();

    // 虚线内环
    ctx.save();
    ctx.setLineDash([22, 16]);
    ctx.lineWidth = 6;
    ctx.strokeStyle = 'rgba(240, 253, 250, 0.8)';
    ctx.beginPath();
    ctx.arc(cx, cy, 175, 0, Math.PI * 2);
    ctx.stroke();
    ctx.restore();

    // 十字定位准星
    ctx.strokeStyle = 'rgba(204, 251, 241, 0.55)';
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.moveTo(cx - 195, cy);
    ctx.lineTo(cx - 115, cy);
    ctx.moveTo(cx + 115, cy);
    ctx.lineTo(cx + 195, cy);
    ctx.moveTo(cx, cy - 195);
    ctx.lineTo(cx, cy - 115);
    ctx.moveTo(cx, cy + 115);
    ctx.lineTo(cx, cy + 195);
    ctx.stroke();

    // 机头朝向小三角（-Z 朝上方）
    ctx.fillStyle = '#FDE047';
    ctx.beginPath();
    ctx.moveTo(cx, 54);
    ctx.lineTo(cx - 22, 94);
    ctx.lineTo(cx + 22, 94);
    ctx.closePath();
    ctx.fill();

    // 中心编号文字
    const parts = label.split(' ');
    const code = parts[0] || label;
    const sub = parts.slice(1).join(' ');
    ctx.fillStyle = '#F0FDFA';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.font = 'bold 104px "Segoe UI", "Microsoft YaHei", sans-serif';
    ctx.fillText(code, cx, sub ? cy - 12 : cy + 4);
    if (sub) {
      ctx.font = 'bold 42px "Segoe UI", "Microsoft YaHei", sans-serif';
      ctx.fillStyle = '#CCFBF1';
      ctx.fillText(sub, cx, cy + 72);
    }
  });
}

function createSignTexture(title, subtitle, bgColor, accentColor, textColor = '#F8FAFC') {
  return makeCanvasTexture(1024, 256, (ctx, w, h) => {
    ctx.fillStyle = bgColor;
    ctx.fillRect(0, 0, w, h);

    // 左侧色块条
    ctx.fillStyle = accentColor;
    ctx.fillRect(0, 0, 28, h);
    ctx.fillRect(w - 28, 0, 28, h);

    // 边框细线
    ctx.strokeStyle = 'rgba(255,255,255,0.22)';
    ctx.lineWidth = 6;
    ctx.strokeRect(10, 10, w - 20, h - 20);

    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillStyle = textColor;
    ctx.font = 'bold 74px "Segoe UI", "Microsoft YaHei", sans-serif';
    ctx.fillText(title, w / 2, subtitle ? h * 0.4 : h * 0.5);

    if (subtitle) {
      ctx.fillStyle = accentColor;
      ctx.font = 'bold 40px "Segoe UI", "Microsoft YaHei", sans-serif';
      ctx.fillText(subtitle, w / 2, h * 0.74);
    }
  });
}

function createFloorStencilTexture(text, subtext = '', color = '#334155') {
  return makeCanvasTexture(512, 256, (ctx, w, h) => {
    ctx.clearRect(0, 0, w, h);
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillStyle = color;
    ctx.font = 'bold 92px "Segoe UI", "Microsoft YaHei", sans-serif';
    ctx.fillText(text, w / 2, subtext ? h * 0.4 : h * 0.5);
    if (subtext) {
      ctx.font = 'bold 44px "Segoe UI", "Microsoft YaHei", sans-serif';
      ctx.fillText(subtext, w / 2, h * 0.76);
    }
  });
}

function createObstacleLabelTexture(code, bgHex = '#EA580C') {
  return makeCanvasTexture(256, 256, (ctx, w, h) => {
    ctx.fillStyle = bgHex;
    ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = '#0F172A';
    ctx.fillRect(0, 0, w, 34);
    ctx.fillRect(0, h - 34, w, 34);

    ctx.fillStyle = '#FFFFFF';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.font = 'bold 118px "Segoe UI", sans-serif';
    ctx.fillText(code, w / 2, h / 2 + 4);
  });
}

function createSoftShadowTexture() {
  return makeCanvasTexture(256, 256, (ctx, w, h) => {
    const cx = w / 2;
    const cy = h / 2;
    const grad = ctx.createRadialGradient(cx, cy, 12, cx, cy, 120);
    grad.addColorStop(0, 'rgba(15, 23, 42, 0.52)');
    grad.addColorStop(0.55, 'rgba(15, 23, 42, 0.22)');
    grad.addColorStop(1, 'rgba(15, 23, 42, 0.0)');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, w, h);
  });
}

/**
 * 构建掌心四轴主角模型（优先复用 Bitcraze Crazyflie STL 网格）
 */
function buildQuadcopter(registerResource) {
  const loader = new STLLoader();
  const root = new THREE.Group();
  const bodyPivot = new THREE.Group();
  bodyPivot.position.y = DRONE_BASE_OFFSET_Y;
  root.add(bodyPivot);

  const modelScaleGroup = new THREE.Group();
  modelScaleGroup.scale.setScalar(DRONE_VISUAL_SCALE);
  bodyPivot.add(modelScaleGroup);

  const bodyMat = registerResource(
    new THREE.MeshStandardMaterial({ color: '#1E293B', metalness: 0.35, roughness: 0.42 })
  );
  const mountMat = registerResource(
    new THREE.MeshStandardMaterial({ color: '#334155', metalness: 0.22, roughness: 0.48 })
  );
  const pinMat = registerResource(
    new THREE.MeshStandardMaterial({ color: '#94A3B8', metalness: 0.72, roughness: 0.3 })
  );
  const motorMat = registerResource(
    new THREE.MeshStandardMaterial({ color: '#CBD5E1', metalness: 0.82, roughness: 0.22 })
  );
  const batteryMat = registerResource(
    new THREE.MeshStandardMaterial({ color: '#10B981', metalness: 0.45, roughness: 0.32 })
  );
  const holderMat = registerResource(
    new THREE.MeshStandardMaterial({ color: '#475569', metalness: 0.25, roughness: 0.45 })
  );

  // 前桨亮橙/青高对比，后桨冷静天蓝，便于空中一眼辨认机头方向
  const frontPropMat = registerResource(
    new THREE.MeshStandardMaterial({
      color: '#F97316',
      emissive: '#9A3412',
      emissiveIntensity: 0.22,
      metalness: 0.15,
      roughness: 0.28,
    })
  );
  const rearPropMat = registerResource(
    new THREE.MeshStandardMaterial({
      color: '#0EA5E9',
      emissive: '#075985',
      emissiveIntensity: 0.18,
      metalness: 0.15,
      roughness: 0.28,
    })
  );

  // 机身共用坐标（与 PartsAtlas3DScene.qml 一致：绕 X 转 -90°，Y 偏移 -0.015 m）
  const chassisNode = new THREE.Group();
  chassisNode.position.set(0, -0.015, 0);
  chassisNode.rotation.x = -Math.PI / 2;
  modelScaleGroup.add(chassisNode);

  const stlParts = [
    [cfBodyStl, bodyMat],
    [motorMountsStl, mountMat],
    [pinHeadersStl, pinMat],
    [motorsStl, motorMat],
    [batteryStl, batteryMat],
    [batteryHolderStl, holderMat],
  ];

  let loadedCount = 0;
  for (const [bytes, mat] of stlParts) {
    const geom = parseStlGeometry(loader, bytes);
    if (geom) {
      registerResource(geom);
      const mesh = new THREE.Mesh(geom, mat);
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      chassisNode.add(mesh);
      loadedCount++;
    }
  }

  // 若环境未解析到 STL，兜底简明 X 型机身
  if (loadedCount === 0) {
    const armGeom = registerResource(new THREE.BoxGeometry(0.085, 0.006, 0.008));
    const arm1 = new THREE.Mesh(armGeom, bodyMat);
    arm1.rotation.y = Math.PI / 4;
    const arm2 = new THREE.Mesh(armGeom, bodyMat);
    arm2.rotation.y = -Math.PI / 4;
    const hub = new THREE.Mesh(registerResource(new THREE.BoxGeometry(0.03, 0.012, 0.036)), batteryMat);
    modelScaleGroup.add(arm1, arm2, hub);
  }

  // 醒目机头标识（-Z 朝前）：高亮青绿导航灯条 + 前向小箭头 + 红色机尾示廓灯
  const noseLedMat = registerResource(
    new THREE.MeshStandardMaterial({
      color: '#2DD4BF',
      emissive: '#14B8A6',
      emissiveIntensity: 1.5,
      roughness: 0.2,
    })
  );
  const noseBar = new THREE.Mesh(registerResource(new THREE.BoxGeometry(0.024, 0.0045, 0.005)), noseLedMat);
  noseBar.position.set(0, 0.003, -0.036);
  modelScaleGroup.add(noseBar);

  const noseArrowMat = registerResource(
    new THREE.MeshStandardMaterial({
      color: '#FB923C',
      emissive: '#F97316',
      emissiveIntensity: 0.75,
      roughness: 0.25,
    })
  );
  const noseCone = new THREE.Mesh(registerResource(new THREE.ConeGeometry(0.0065, 0.016, 4)), noseArrowMat);
  noseCone.rotation.x = -Math.PI / 2;
  noseCone.position.set(0, 0.005, -0.044);
  modelScaleGroup.add(noseCone);

  const tailLedMat = registerResource(
    new THREE.MeshStandardMaterial({
      color: '#EF4444',
      emissive: '#DC2626',
      emissiveIntensity: 1.3,
      roughness: 0.2,
    })
  );
  const tailBar = new THREE.Mesh(registerResource(new THREE.BoxGeometry(0.02, 0.004, 0.0045)), tailLedMat);
  tailBar.position.set(0, 0.003, 0.035);
  modelScaleGroup.add(tailBar);

  // 顶部状态指示灯（碰撞时高亮闪烁红灯）
  const beaconMat = registerResource(
    new THREE.MeshStandardMaterial({
      color: '#34D399',
      emissive: '#10B981',
      emissiveIntensity: 1.1,
      roughness: 0.25,
    })
  );
  const beacon = new THREE.Mesh(registerResource(new THREE.SphereGeometry(0.0048, 12, 10)), beaconMat);
  beacon.position.set(0, 0.0155, -0.006);
  modelScaleGroup.add(beacon);

  // 四枚旋翼（FR/FL/RL/RR 正反配对 + 动感桨盘虚影）
  const cwGeom = parseStlGeometry(loader, cwPropStl);
  const ccwGeom = parseStlGeometry(loader, ccwPropStl);
  if (cwGeom) registerResource(cwGeom);
  if (ccwGeom) registerResource(ccwGeom);

  const fallbackBladeGeom = registerResource(new THREE.BoxGeometry(0.045, 0.0014, 0.006));
  const discGeom = registerResource(new THREE.CircleGeometry(0.0235, 24));
  discGeom.rotateX(-Math.PI / 2);

  const frontDiscMat = registerResource(
    new THREE.MeshBasicMaterial({
      color: '#FDBA74',
      transparent: true,
      opacity: 0.22,
      side: THREE.DoubleSide,
      depthWrite: false,
    })
  );
  const rearDiscMat = registerResource(
    new THREE.MeshBasicMaterial({
      color: '#7DD3FC',
      transparent: true,
      opacity: 0.2,
      side: THREE.DoubleSide,
      depthWrite: false,
    })
  );

  const rotorSpecs = [
    { name: 'FR', x: 0.031, y: 0.007, z: -0.031, dir: 1, geom: ccwGeom, mat: frontPropMat, discMat: frontDiscMat },
    { name: 'FL', x: -0.031, y: 0.007, z: -0.031, dir: -1, geom: cwGeom, mat: frontPropMat, discMat: frontDiscMat },
    { name: 'RL', x: -0.031, y: 0.007, z: 0.031, dir: 1, geom: ccwGeom, mat: rearPropMat, discMat: rearDiscMat },
    { name: 'RR', x: 0.031, y: 0.007, z: 0.031, dir: -1, geom: cwGeom, mat: rearPropMat, discMat: rearDiscMat },
  ];

  const rotors = [];
  for (const spec of rotorSpecs) {
    const spinGroup = new THREE.Group();
    spinGroup.position.set(spec.x, spec.y, spec.z);

    if (spec.geom) {
      const bladeMesh = new THREE.Mesh(spec.geom, spec.mat);
      bladeMesh.rotation.x = -Math.PI / 2;
      bladeMesh.castShadow = true;
      spinGroup.add(bladeMesh);
    } else {
      const bladeMesh = new THREE.Mesh(fallbackBladeGeom, spec.mat);
      spinGroup.add(bladeMesh);
    }

    const disc = new THREE.Mesh(discGeom, spec.discMat);
    disc.position.y = 0.0012;
    spinGroup.add(disc);

    modelScaleGroup.add(spinGroup);
    rotors.push({ group: spinGroup, dir: spec.dir, disc });
  }

  return {
    root,
    bodyPivot,
    rotors,
    beaconMat,
    frontDiscMat,
    rearDiscMat,
  };
}

/**
 * 构建室内工业无人机测试机库场景
 */
function buildHangarScene(scene, registerResource) {
  const spanX = MAP.maxX - MAP.minX;
  const spanZ = MAP.maxZ - MAP.minZ;
  const midX = (MAP.minX + MAP.maxX) / 2;
  const midZ = (MAP.minZ + MAP.maxZ) / 2;

  // 1. 混凝土地板
  const concreteTex = registerResource(createConcreteTexture());
  const floorMat = registerResource(
    new THREE.MeshStandardMaterial({
      map: concreteTex,
      roughness: 0.86,
      metalness: 0.05,
    })
  );
  const floor = new THREE.Mesh(registerResource(new THREE.PlaneGeometry(spanX, spanZ)), floorMat);
  floor.rotation.x = -Math.PI / 2;
  floor.position.set(midX, 0, midZ);
  floor.receiveShadow = true;
  scene.add(floor);

  // 2. 地面分区细线、训练航线虚线与航向/区位喷涂
  const lineMatWhite = registerResource(
    new THREE.MeshBasicMaterial({ color: '#F8FAFC', transparent: true, opacity: 0.78 })
  );
  const lineMatAmber = registerResource(
    new THREE.MeshBasicMaterial({ color: '#F59E0B', transparent: true, opacity: 0.82 })
  );
  const lineMatTeal = registerResource(
    new THREE.MeshBasicMaterial({ color: '#0D9488', transparent: true, opacity: 0.68 })
  );

  const addFloorLine = (x1, z1, x2, z2, width, mat, y = 0.004) => {
    const dx = x2 - x1;
    const dz = z2 - z1;
    const len = Math.hypot(dx, dz);
    if (len < 1e-4) return;
    const mesh = new THREE.Mesh(registerResource(new THREE.PlaneGeometry(len, width)), mat);
    mesh.rotation.x = -Math.PI / 2;
    mesh.rotation.z = -Math.atan2(dz, dx);
    mesh.position.set((x1 + x2) / 2, y, (z1 + z2) / 2);
    scene.add(mesh);
  };

  const addDashedRoute = (points, dashLen, gapLen, width, mat) => {
    for (let i = 0; i < points.length - 1; i++) {
      const [x1, z1] = points[i];
      const [x2, z2] = points[i + 1];
      const dist = Math.hypot(x2 - x1, z2 - z1);
      const step = dashLen + gapLen;
      const ux = (x2 - x1) / dist;
      const uz = (z2 - z1) / dist;
      for (let d = 0; d < dist; d += step) {
        const segEnd = Math.min(dist, d + dashLen);
        addFloorLine(x1 + ux * d, z1 + uz * d, x1 + ux * segEnd, z1 + uz * segEnd, width, mat, 0.0045);
      }
    }
  };

  // 外围安全边界黄线
  const margin = 0.65;
  addFloorLine(MAP.minX + margin, MAP.minZ + margin, MAP.maxX - margin, MAP.minZ + margin, 0.07, lineMatAmber);
  addFloorLine(MAP.minX + margin, MAP.maxZ - margin, MAP.maxX - margin, MAP.maxZ - margin, 0.07, lineMatAmber);
  addFloorLine(MAP.minX + margin, MAP.minZ + margin, MAP.minX + margin, MAP.maxZ - margin, 0.07, lineMatAmber);
  addFloorLine(MAP.maxX - margin, MAP.minZ + margin, MAP.maxX - margin, MAP.maxZ - margin, 0.07, lineMatAmber);

  // 内部功能分区细白线（主航道 / 右侧悬停区 / 左侧回航道）
  addFloorLine(2.8, MAP.minZ + margin, 2.8, MAP.maxZ - margin, 0.045, lineMatWhite);
  addFloorLine(-2.7, MAP.minZ + margin, -2.7, MAP.maxZ - margin, 0.045, lineMatWhite);
  addFloorLine(MAP.minX + margin, 2.2, MAP.maxX - margin, 2.2, 0.045, lineMatWhite);

  // 清晰闭环训练航线虚线：H1 -> G1 -> 绕柱 -> P2 -> G2 -> H1
  addDashedRoute(
    [
      [0, 3.4],
      [0, -1.6],
      [0.45, -3.6],
      [-0.6, -7.1],
    ],
    0.45,
    0.35,
    0.065,
    lineMatTeal
  );
  addDashedRoute(
    [
      [-1.7, -8.2],
      [-4.6, -7.2],
      [-4.6, 3.8],
      [-1.2, 4.5],
    ],
    0.45,
    0.35,
    0.065,
    lineMatTeal
  );
  // 支线到 P1 悬停坪
  addDashedRoute(
    [
      [1.1, 4.5],
      [4.8, 1.8],
      [4.8, 0.5],
    ],
    0.38,
    0.32,
    0.05,
    lineMatWhite
  );

  // 地面编号与航向喷涂
  const addFloorDecal = (x, z, w, h, text, subtext, color = '#475569') => {
    const tex = registerResource(createFloorStencilTexture(text, subtext, color));
    const mat = registerResource(
      new THREE.MeshBasicMaterial({ map: tex, transparent: true, opacity: 0.72, depthWrite: false })
    );
    const plane = new THREE.Mesh(registerResource(new THREE.PlaneGeometry(w, h)), mat);
    plane.rotation.x = -Math.PI / 2;
    plane.position.set(x, 0.005, z);
    scene.add(plane);
  };
  addFloorDecal(0, 2.75, 1.8, 0.9, '000° N', '▲ 主航向', '#0F766E');
  addFloorDecal(4.8, -3.5, 2.3, 1.15, 'ZONE-B', '悬停校准区', '#475569');
  addFloorDecal(-4.6, 1.3, 2.2, 1.1, 'LANE-02', '回航通道', '#475569');
  addFloorDecal(0, -10.0, 2.0, 1.0, 'BAY-01', '180° S', '#64748B');

  // 3. 暖阳光斑（高窗投射到地坪的柔和暖光）
  const sunPatchMat = registerResource(
    new THREE.MeshBasicMaterial({
      color: '#FEF3C7',
      transparent: true,
      opacity: 0.14,
      depthWrite: false,
    })
  );
  for (const zPos of [3.0, -1.0, -5.0, -8.8]) {
    const patch = new THREE.Mesh(registerResource(new THREE.PlaneGeometry(4.4, 2.3)), sunPatchMat);
    patch.rotation.x = -Math.PI / 2;
    patch.position.set(-2.6, 0.0035, zPos);
    scene.add(patch);
  }

  // 4. 蓝绿色起降点（与 MAP.pads 严格一致）
  MAP.pads.forEach((pad, idx) => {
    const isHome = idx === 0;
    const radius = isHome ? 0.98 : 0.88;
    const padTex = registerResource(createPadTexture(pad.label, isHome));
    const padMat = registerResource(
      new THREE.MeshStandardMaterial({
        map: padTex,
        transparent: true,
        roughness: 0.55,
        metalness: 0.08,
      })
    );
    const padMesh = new THREE.Mesh(registerResource(new THREE.CircleGeometry(radius, 40)), padMat);
    padMesh.rotation.x = -Math.PI / 2;
    padMesh.position.set(pad.x, 0.007, pad.z);
    padMesh.receiveShadow = true;
    scene.add(padMesh);

    // 轻微凸起金属边环
    const ringMat = registerResource(
      new THREE.MeshStandardMaterial({
        color: isHome ? '#14B8A6' : '#2DD4BF',
        emissive: '#0F766E',
        emissiveIntensity: 0.35,
        roughness: 0.35,
      })
    );
    const ring = new THREE.Mesh(registerResource(new THREE.RingGeometry(radius - 0.03, radius + 0.025, 40)), ringMat);
    ring.rotation.x = -Math.PI / 2;
    ring.position.set(pad.x, 0.0085, pad.z);
    scene.add(ring);
  });

  // 5. 机库墙体、腰线与高窗
  const upperWallMat = registerResource(
    new THREE.MeshStandardMaterial({ color: '#E8EEF3', roughness: 0.88, metalness: 0.04 })
  );
  const lowerWallMat = registerResource(
    new THREE.MeshStandardMaterial({ color: '#BDC7D1', roughness: 0.82, metalness: 0.08 })
  );
  const stripeMat = registerResource(
    new THREE.MeshStandardMaterial({ color: '#334155', roughness: 0.65 })
  );
  const accentStripMat = registerResource(
    new THREE.MeshStandardMaterial({ color: '#F59E0B', roughness: 0.5 })
  );

  const buildWall = (cx, cz, length, rotY) => {
    const g = new THREE.Group();
    g.position.set(cx, 0, cz);
    g.rotation.y = rotY;

    const dadoH = 1.35;
    const lower = new THREE.Mesh(registerResource(new THREE.PlaneGeometry(length, dadoH)), lowerWallMat);
    lower.position.set(0, dadoH / 2, 0);
    lower.receiveShadow = true;
    g.add(lower);

    const upperH = CEILING_Y - dadoH;
    const upper = new THREE.Mesh(registerResource(new THREE.PlaneGeometry(length, upperH)), upperWallMat);
    upper.position.set(0, dadoH + upperH / 2, 0);
    upper.receiveShadow = true;
    g.add(upper);

    // 工业双色墙裙腰线
    const s1 = new THREE.Mesh(registerResource(new THREE.PlaneGeometry(length, 0.12)), stripeMat);
    s1.position.set(0, dadoH, 0.012);
    const s2 = new THREE.Mesh(registerResource(new THREE.PlaneGeometry(length, 0.055)), accentStripMat);
    s2.position.set(0, dadoH + 0.09, 0.014);
    g.add(s1, s2);

    scene.add(g);
  };

  buildWall(midX, MAP.minZ, spanX, 0); // 北墙 (-Z)
  buildWall(midX, MAP.maxZ, spanX, Math.PI); // 南墙 (+Z)
  buildWall(MAP.minX, midZ, spanZ, Math.PI / 2); // 西墙 (-X)
  buildWall(MAP.maxX, midZ, spanZ, -Math.PI / 2); // 东墙 (+X)

  // 玻璃高窗（西墙与北墙高处大面积采光窗，营造通透明亮的暖阳光感）
  const glassMat = registerResource(
    new THREE.MeshStandardMaterial({
      color: '#FFFBEB',
      emissive: '#FEF3C7',
      emissiveIntensity: 0.95,
      roughness: 0.12,
      metalness: 0.1,
    })
  );
  const frameMat = registerResource(
    new THREE.MeshStandardMaterial({ color: '#475569', metalness: 0.6, roughness: 0.38 })
  );

  const addClerestoryWindow = (x, y, z, w, h, rotY) => {
    const wg = new THREE.Group();
    wg.position.set(x, y, z);
    wg.rotation.y = rotY;

    const pane = new THREE.Mesh(registerResource(new THREE.PlaneGeometry(w, h)), glassMat);
    wg.add(pane);

    // 窗框与竖向格栅
    const barT = 0.06;
    const topBar = new THREE.Mesh(registerResource(new THREE.BoxGeometry(w + barT, barT, 0.08)), frameMat);
    topBar.position.y = h / 2;
    const botBar = new THREE.Mesh(registerResource(new THREE.BoxGeometry(w + barT, barT, 0.08)), frameMat);
    botBar.position.y = -h / 2;
    wg.add(topBar, botBar);

    const cols = Math.max(2, Math.round(w / 1.15));
    for (let i = 0; i <= cols; i++) {
      const mx = -w / 2 + (w * i) / cols;
      const mullion = new THREE.Mesh(registerResource(new THREE.BoxGeometry(barT, h, 0.08)), frameMat);
      mullion.position.x = mx;
      wg.add(mullion);
    }
    scene.add(wg);
  };

  for (const wz of [3.0, -1.0, -5.0, -8.8]) {
    addClerestoryWindow(MAP.minX + 0.04, 3.85, wz, 3.1, 1.35, Math.PI / 2);
  }
  for (const wx of [-4.4, 0.0, 4.4]) {
    addClerestoryWindow(wx, 3.95, MAP.minZ + 0.04, 3.2, 1.2, 0);
  }

  // 6. 钢结构立柱与屋顶结构梁（屋顶组件放在 roofGroup 中，top 俯视视角自动隐藏以免遮挡视线）
  const roofGroup = new THREE.Group();
  const steelMat = registerResource(
    new THREE.MeshStandardMaterial({ color: '#3B4754', metalness: 0.62, roughness: 0.42 })
  );
  const ceilingMat = registerResource(
    new THREE.MeshStandardMaterial({ color: '#DCE3EA', roughness: 0.92, metalness: 0.04 })
  );
  const ledLightMat = registerResource(
    new THREE.MeshBasicMaterial({ color: '#FFFDF7' })
  );

  // 顶板
  const ceiling = new THREE.Mesh(registerResource(new THREE.PlaneGeometry(spanX, spanZ)), ceilingMat);
  ceiling.rotation.x = Math.PI / 2;
  ceiling.position.set(midX, CEILING_Y, midZ);
  roofGroup.add(ceiling);

  // 侧墙钢柱 + 屋顶工字横梁 + 工业 LED 灯带
  const bayZs = [5.2, 1.2, -2.8, -6.8, -10.4];
  const colGeom = registerResource(new THREE.BoxGeometry(0.24, CEILING_Y, 0.24));
  const beamGeom = registerResource(new THREE.BoxGeometry(spanX, 0.28, 0.22));
  const lampGeom = registerResource(new THREE.BoxGeometry(3.6, 0.06, 0.16));

  for (const bz of bayZs) {
    const colL = new THREE.Mesh(colGeom, steelMat);
    colL.position.set(MAP.minX + 0.12, CEILING_Y / 2, bz);
    colL.castShadow = true;
    const colR = new THREE.Mesh(colGeom, steelMat);
    colR.position.set(MAP.maxX - 0.12, CEILING_Y / 2, bz);
    colR.castShadow = true;
    scene.add(colL, colR);

    const beam = new THREE.Mesh(beamGeom, steelMat);
    beam.position.set(midX, CEILING_Y - 0.18, bz);
    roofGroup.add(beam);
  }

  // 屋顶纵向檩条与工业长条灯
  const purlinGeom = registerResource(new THREE.BoxGeometry(0.14, 0.16, spanZ));
  for (const px of [-4.6, 0, 4.6]) {
    const purlin = new THREE.Mesh(purlinGeom, steelMat);
    purlin.position.set(px, CEILING_Y - 0.34, midZ);
    roofGroup.add(purlin);
  }
  for (const lz of [3.2, -0.8, -4.8, -8.6]) {
    for (const lx of [-3.2, 3.2]) {
      const lamp = new THREE.Mesh(lampGeom, ledLightMat);
      lamp.position.set(lx, CEILING_Y - 0.42, lz);
      roofGroup.add(lamp);
    }
  }
  scene.add(roofGroup);

  // 7. 墙面醒目标识牌
  const addWallBanner = (x, y, z, w, h, rotY, title, sub, bg, accent) => {
    const tex = registerResource(createSignTexture(title, sub, bg, accent));
    const mat = registerResource(new THREE.MeshStandardMaterial({ map: tex, roughness: 0.45 }));
    const board = new THREE.Mesh(registerResource(new THREE.BoxGeometry(w, h, 0.05)), mat);
    board.position.set(x, y, z);
    board.rotation.y = rotY;
    scene.add(board);
  };

  addWallBanner(
    0,
    2.45,
    MAP.minZ + 0.05,
    6.4,
    1.25,
    0,
    'PALM-QUAD TEST HANGAR · 01',
    '掌心四轴室内测试机库  ·  000° N',
    '#1E293B',
    '#14B8A6'
  );
  addWallBanner(
    MAP.maxX - 0.05,
    2.35,
    -0.6,
    4.2,
    0.95,
    -Math.PI / 2,
    'HOVER ZONE · P1',
    '悬停校准与侧飞训练区',
    '#0F172A',
    '#38BDF8'
  );
  addWallBanner(
    MAP.maxX - 0.05,
    2.1,
    3.6,
    3.2,
    0.72,
    -Math.PI / 2,
    'MAINTENANCE BAY',
    '设备检修台 · 禁飞区',
    '#1E293B',
    '#F59E0B'
  );
  addWallBanner(
    MAP.minX + 0.05,
    2.35,
    -2.4,
    4.0,
    0.9,
    Math.PI / 2,
    'RETURN GATE · G2',
    '回航穿越通道',
    '#0F172A',
    '#0EA5E9'
  );

  // 8. 两道穿越门（左右立柱 + 顶部横梁 + 双面门牌，与 physics.js 碰撞盒严格对齐）
  const hazardTex = registerResource(createHazardStripeTexture('#F59E0B', '#1E293B'));
  const hazardMat = registerResource(new THREE.MeshStandardMaterial({ map: hazardTex, roughness: 0.55 }));
  const gateFrameMat = registerResource(
    new THREE.MeshStandardMaterial({ color: '#334155', metalness: 0.55, roughness: 0.35 })
  );

  for (const gate of GATES) {
    const totalW = gate.openingW + gate.pillarW * 2;
    const totalH = gate.openingH + gate.beamH;
    const accentMat = registerResource(
      new THREE.MeshStandardMaterial({
        color: gate.color,
        emissive: gate.color,
        emissiveIntensity: 0.45,
        roughness: 0.3,
      })
    );

    const halfSpan = gate.openingW / 2 + gate.pillarW / 2;
    for (const side of [-1, 1]) {
      const px = gate.x + side * halfSpan;
      const pillar = new THREE.Mesh(
        registerResource(new THREE.BoxGeometry(gate.pillarW, totalH, gate.pillarD)),
        gateFrameMat
      );
      pillar.position.set(px, totalH / 2, gate.z);
      pillar.castShadow = true;
      pillar.receiveShadow = true;
      scene.add(pillar);

      // 立柱内侧高亮引导灯条
      const strip = new THREE.Mesh(
        registerResource(new THREE.BoxGeometry(0.035, gate.openingH - 0.15, 0.08)),
        accentMat
      );
      strip.position.set(px - side * (gate.pillarW / 2 + 0.005), gate.openingH / 2, gate.z);
      scene.add(strip);

      // 立柱底部警示底座
      const base = new THREE.Mesh(
        registerResource(new THREE.BoxGeometry(gate.pillarW + 0.04, 0.32, gate.pillarD + 0.04)),
        hazardMat
      );
      base.position.set(px, 0.16, gate.z);
      scene.add(base);
    }

    // 顶部横梁（与物理碰撞盒一致）
    const beamY = gate.openingH + gate.beamH / 2;
    const beam = new THREE.Mesh(
      registerResource(new THREE.BoxGeometry(totalW, gate.beamH, gate.pillarD + 0.06)),
      gateFrameMat
    );
    beam.position.set(gate.x, beamY, gate.z);
    beam.castShadow = true;
    beam.receiveShadow = true;
    scene.add(beam);

    // 横梁前后双面醒目门牌
    const signTex = registerResource(createSignTexture(gate.id, gate.label, '#0F172A', gate.color));
    const signMat = registerResource(new THREE.MeshStandardMaterial({ map: signTex, roughness: 0.4 }));
    const signGeom = registerResource(new THREE.PlaneGeometry(1.75, 0.31));

    const signFront = new THREE.Mesh(signGeom, signMat);
    signFront.position.set(gate.x, beamY, gate.z + (gate.pillarD + 0.06) / 2 + 0.005);
    const signBack = new THREE.Mesh(signGeom, signMat);
    signBack.position.set(gate.x, beamY, gate.z - (gate.pillarD + 0.06) / 2 - 0.005);
    signBack.rotation.y = Math.PI;
    scene.add(signFront, signBack);
  }

  // 9. 橙黄障碍物与工业检修桌（与 OBSTACLE_PROPS / MAP.obstacles 严格一致）
  const orangeMat = registerResource(
    new THREE.MeshStandardMaterial({ color: '#F59E0B', roughness: 0.48, metalness: 0.12 })
  );
  const deepOrangeMat = registerResource(
    new THREE.MeshStandardMaterial({ color: '#EA580C', roughness: 0.52, metalness: 0.1 })
  );
  const darkMetalMat = registerResource(
    new THREE.MeshStandardMaterial({ color: '#1E293B', metalness: 0.65, roughness: 0.36 })
  );
  const benchFrameMat = registerResource(
    new THREE.MeshStandardMaterial({ color: '#2563EB', metalness: 0.35, roughness: 0.45 })
  );
  const woodTopMat = registerResource(
    new THREE.MeshStandardMaterial({ color: '#D6B88C', roughness: 0.65, metalness: 0.05 })
  );
  const esdMat = registerResource(
    new THREE.MeshStandardMaterial({ color: '#0F766E', roughness: 0.72, metalness: 0.05 })
  );

  for (const ob of OBSTACLE_PROPS) {
    if (ob.kind === 'gate_pillar') continue;

    if (ob.kind === 'workbench') {
      // 检修桌：外观精确契合 (w, h, d) 碰撞盒
      const g = new THREE.Group();
      g.position.set(ob.x, 0, ob.z);

      const topThick = 0.08;
      const top = new THREE.Mesh(registerResource(new THREE.BoxGeometry(ob.w, topThick, ob.d)), woodTopMat);
      top.position.y = ob.h - topThick / 2;
      top.castShadow = true;
      top.receiveShadow = true;
      g.add(top);

      // 防静电绿色检修垫
      const pad = new THREE.Mesh(registerResource(new THREE.BoxGeometry(ob.w * 0.74, 0.012, ob.d * 0.62)), esdMat);
      pad.position.set(-0.08, ob.h + 0.006, 0.1);
      g.add(pad);

      // 四角重型钢桌腿与下层置物板
      const legGeom = registerResource(new THREE.BoxGeometry(0.1, ob.h - topThick, 0.1));
      const lx = ob.w / 2 - 0.12;
      const lz = ob.d / 2 - 0.14;
      for (const sx of [-1, 1]) {
        for (const sz of [-1, 1]) {
          const leg = new THREE.Mesh(legGeom, benchFrameMat);
          leg.position.set(sx * lx, (ob.h - topThick) / 2, sz * lz);
          leg.castShadow = true;
          g.add(leg);
        }
      }
      const shelf = new THREE.Mesh(
        registerResource(new THREE.BoxGeometry(ob.w - 0.24, 0.04, ob.d - 0.28)),
        darkMetalMat
      );
      shelf.position.y = 0.24;
      g.add(shelf);

      // 桌面小工具箱与测试电源装饰（位于桌面靠墙侧）
      const toolBox = new THREE.Mesh(
        registerResource(new THREE.BoxGeometry(0.38, 0.22, 0.62)),
        deepOrangeMat
      );
      toolBox.position.set(0.32, ob.h + 0.11, -0.95);
      toolBox.castShadow = true;
      g.add(toolBox);

      const scope = new THREE.Mesh(registerResource(new THREE.BoxGeometry(0.32, 0.24, 0.42)), darkMetalMat);
      scope.position.set(0.36, ob.h + 0.12, 0.95);
      scope.castShadow = true;
      g.add(scope);

      scene.add(g);
      continue;
    }

    // 橙黄障碍柱 / 测试箱 / 机柜 / 低障墙
    const g = new THREE.Group();
    g.position.set(ob.x, 0, ob.z);

    const baseH = Math.min(0.24, ob.h * 0.22);
    const bodyH = Math.max(0.1, ob.h - baseH - 0.08);

    const baseMesh = new THREE.Mesh(
      registerResource(new THREE.BoxGeometry(ob.w, baseH, ob.d)),
      hazardMat
    );
    baseMesh.position.y = baseH / 2;
    baseMesh.castShadow = true;
    baseMesh.receiveShadow = true;
    g.add(baseMesh);

    const mainMat = ob.kind === 'cabinet' ? darkMetalMat : ob.kind === 'crate' ? deepOrangeMat : orangeMat;
    const bodyMesh = new THREE.Mesh(
      registerResource(new THREE.BoxGeometry(ob.w * 0.96, bodyH, ob.d * 0.96)),
      mainMat
    );
    bodyMesh.position.y = baseH + bodyH / 2;
    bodyMesh.castShadow = true;
    bodyMesh.receiveShadow = true;
    g.add(bodyMesh);

    const capMesh = new THREE.Mesh(
      registerResource(new THREE.BoxGeometry(ob.w, 0.08, ob.d)),
      ob.kind === 'cabinet' ? orangeMat : darkMetalMat
    );
    capMesh.position.y = ob.h - 0.04;
    capMesh.castShadow = true;
    g.add(capMesh);

    // 障碍编号铭牌（前后可见）
    if (ob.label) {
      const badgeTex = registerResource(
        createObstacleLabelTexture(ob.label, ob.kind === 'cabinet' ? '#0284C7' : '#EA580C')
      );
      const badgeMat = registerResource(new THREE.MeshStandardMaterial({ map: badgeTex, roughness: 0.45 }));
      const badgeSize = Math.min(ob.w * 0.65, bodyH * 0.65, 0.56);
      const badgeGeom = registerResource(new THREE.PlaneGeometry(badgeSize, badgeSize));
      const badgeY = baseH + bodyH * 0.55;

      const bFront = new THREE.Mesh(badgeGeom, badgeMat);
      bFront.position.set(0, badgeY, (ob.d * 0.96) / 2 + 0.008);
      const bBack = new THREE.Mesh(badgeGeom, badgeMat);
      bBack.position.set(0, badgeY, -(ob.d * 0.96) / 2 - 0.008);
      bBack.rotation.y = Math.PI;
      g.add(bFront, bBack);
    }

    scene.add(g);
  }

  return { roofGroup };
}

export function createWorld(canvas) {
  const disposables = new Set();
  const registerResource = (res) => {
    if (res && typeof res.dispose === 'function') {
      disposables.add(res);
    }
    return res;
  };

  const renderer = new THREE.WebGLRenderer({
    canvas,
    antialias: true,
    powerPreference: 'high-performance',
  });
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.06;
  renderer.outputColorSpace = THREE.SRGBColorSpace;

  const scene = new THREE.Scene();
  scene.background = new THREE.Color('#DCE5EE');
  scene.fog = new THREE.Fog('#DCE5EE', 18, 44);

  const camera = new THREE.PerspectiveCamera(56, 16 / 9, 0.06, 80);

  // 明亮有层次的室内暖阳 + 天光反射照明
  const hemiLight = new THREE.HemisphereLight('#F8FAFC', '#B6C2CD', 0.98);
  hemiLight.position.set(0, CEILING_Y, 0);
  scene.add(hemiLight);

  const sunLight = new THREE.DirectionalLight('#FFF3DA', 1.85);
  sunLight.position.set(-11, 11.5, 5.5);
  sunLight.castShadow = true;
  sunLight.shadow.mapSize.width = 2048;
  sunLight.shadow.mapSize.height = 2048;
  sunLight.shadow.camera.near = 1;
  sunLight.shadow.camera.far = 36;
  sunLight.shadow.camera.left = -13;
  sunLight.shadow.camera.right = 13;
  sunLight.shadow.camera.top = 13;
  sunLight.shadow.camera.bottom = -13;
  sunLight.shadow.bias = -0.00045;
  scene.add(sunLight);

  const fillLight = new THREE.DirectionalLight('#D8ECFF', 0.52);
  fillLight.position.set(10, 8, -9);
  scene.add(fillLight);

  const { roofGroup } = buildHangarScene(scene, registerResource);
  const drone = buildQuadcopter(registerResource);
  scene.add(drone.root);

  // 机体下方高度投影阴影圆（增强离地高度与降落点对准的空间感）
  const shadowTex = registerResource(createSoftShadowTexture());
  const shadowMat = registerResource(
    new THREE.MeshBasicMaterial({
      map: shadowTex,
      transparent: true,
      opacity: 0.65,
      depthWrite: false,
    })
  );
  const groundShadow = new THREE.Mesh(registerResource(new THREE.PlaneGeometry(0.55, 0.55)), shadowMat);
  groundShadow.rotation.x = -Math.PI / 2;
  groundShadow.position.y = 0.011;
  scene.add(groundShadow);

  // 相机平滑跟随状态
  const camPos = new THREE.Vector3(MAP.home.x, 0.85, MAP.home.z + 1.5);
  const camTarget = new THREE.Vector3(MAP.home.x, 0.25, MAP.home.z - 0.8);
  const desiredPos = new THREE.Vector3();
  const desiredTarget = new THREE.Vector3();
  const droneEuler = new THREE.Euler(0, 0, 0, 'YXZ');
  const droneQuat = new THREE.Quaternion();
  const fpvOffset = new THREE.Vector3();
  const fpvLook = new THREE.Vector3();

  let lastView = null;
  let lastTime = null;
  let lastDronePos = new THREE.Vector3(MAP.home.x, 0, MAP.home.z);
  let lastW = 0;
  let lastH = 0;
  let disposed = false;

  function syncSize() {
    const w = Math.max(1, Math.floor(canvas.clientWidth || canvas.width || 640));
    const h = Math.max(1, Math.floor(canvas.clientHeight || canvas.height || 360));
    if (w !== lastW || h !== lastH) {
      lastW = w;
      lastH = h;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      renderer.setPixelRatio(dpr);
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
    }
  }

  function render(state, view = 'chase', time = 0, exact = false) {
    if (disposed || !state) return;
    syncSize();

    const t = Number.isFinite(time) ? time : 0;
    const seeked = lastTime !== null && (t < lastTime || t-lastTime > 0.12);
    const dt = lastTime === null ? 1 / 60 : Math.min(0.1, Math.max(0.001, t - lastTime));
    lastTime = t;

    const x = state.x ?? MAP.home.x;
    const y = Math.max(0, state.y ?? 0);
    const z = state.z ?? MAP.home.z;
    const roll = state.roll ?? 0;
    const pitch = state.pitch ?? 0;
    const yaw = state.yaw ?? 0;
    const grounded = Boolean(state.grounded);
    const contact = Boolean(state.contact);

    // 1. 更新掌心四轴位置与三轴姿态
    drone.root.position.set(x, y, z);
    droneEuler.set(pitch * DEG2RAD, -yaw * DEG2RAD, -roll * DEG2RAD, 'YXZ');
    droneQuat.setFromEuler(droneEuler);
    drone.bodyPivot.quaternion.copy(droneQuat);

    // 2. 更新地面高度阴影圆
    groundShadow.position.set(x, 0.011, z);
    const shadowScale = 1 + Math.min(y, 3.5) * 0.35;
    groundShadow.scale.setScalar(shadowScale);
    shadowMat.opacity = Math.max(0.12, 0.68 - y * 0.14);

    // 3. 旋翼旋转动画与状态灯反馈
    const speedMag = Math.hypot(state.vx ?? 0, state.vy ?? 0, state.vz ?? 0);
    const spinSpeed = grounded ? 6.5 : 46 + Math.min(speedMag * 4, 24);
    for (const r of drone.rotors) {
      r.group.rotation.y += r.dir * spinSpeed * dt;
      r.disc.visible = !grounded;
    }
    if (!grounded) {
      const discOp = Math.min(0.32, 0.16 + speedMag * 0.025);
      drone.frontDiscMat.opacity = discOp;
      drone.rearDiscMat.opacity = discOp * 0.9;
    }

    if (contact) {
      const pulse = 0.7 + 0.3 * Math.sin(t * 28);
      drone.beaconMat.color.set('#EF4444');
      drone.beaconMat.emissive.set('#DC2626');
      drone.beaconMat.emissiveIntensity = 2.0 * pulse;
    } else if (grounded) {
      drone.beaconMat.color.set('#38BDF8');
      drone.beaconMat.emissive.set('#0284C7');
      drone.beaconMat.emissiveIntensity = 0.85;
    } else {
      drone.beaconMat.color.set('#34D399');
      drone.beaconMat.emissive.set('#10B981');
      drone.beaconMat.emissiveIntensity = 1.25;
    }

    // 4. 镜头视角切换与平滑跟随
    const mode = view === 'fpv' || view === 'top' ? view : 'chase';
    const jumped = Math.hypot(x - lastDronePos.x, y - lastDronePos.y, z - lastDronePos.z) > 1.5;
    const snap = exact || lastView !== mode || jumped || seeked;
    lastView = mode;
    lastDronePos.set(x, y, z);

    // 俯视模式隐藏屋顶结构，保持机库内部完全通透
    roofGroup.visible = mode !== 'top';

    const targetFov = mode === 'fpv' ? 78 : mode === 'top' ? 50 : 56;
    if (Math.abs(camera.fov - targetFov) > 0.1) {
      camera.fov = targetFov;
      camera.updateProjectionMatrix();
    }

    const yawRad = yaw * DEG2RAD;
    const fwdX = Math.sin(yawRad);
    const fwdZ = -Math.cos(yawRad);

    if (mode === 'fpv') {
      // 第一人称机头视角：紧贴机头前上方，完整跟随滚转/俯仰/偏航
      fpvOffset.set(0, 0.085, -0.15).applyQuaternion(droneQuat);
      camera.position.set(x + fpvOffset.x, y + DRONE_BASE_OFFSET_Y + fpvOffset.y, z + fpvOffset.z);

      fpvLook.set(0, 0.04, -2.5).applyQuaternion(droneQuat);
      camera.up.set(0, 1, 0).applyQuaternion(droneQuat).normalize();
      camera.lookAt(
        camera.position.x + fpvLook.x,
        camera.position.y + fpvLook.y,
        camera.position.z + fpvLook.z
      );
    } else if (mode === 'top') {
      // 俯视视角：高空垂直俯瞰主角与周边航线，机头方向清晰
      camera.up.set(0, 1, 0);
      desiredPos.set(x * 0.65, 11.2, z * 0.65 + 2.4);
      desiredTarget.set(x * 0.78, 0.1, z * 0.78);
      if (snap) {
        camPos.copy(desiredPos);
        camTarget.copy(desiredTarget);
      } else {
        const k = 1 - Math.exp(-6.5 * dt);
        camPos.lerp(desiredPos, k);
        camTarget.lerp(desiredTarget, k);
      }
      camera.position.copy(camPos);
      camera.lookAt(camTarget);
    } else {
      // 第三人称跟随视角：主角清晰居中，兼顾前方穿越门与障碍视野，自动防穿墙
      camera.up.set(0, 1, 0);
      const distBack = 1.42;
      const heightUp = 0.56;
      desiredPos.set(
        THREE.MathUtils.clamp(x - fwdX * distBack, MAP.minX + 0.38, MAP.maxX - 0.38),
        THREE.MathUtils.clamp(y + heightUp, 0.28, CEILING_Y - 0.25),
        THREE.MathUtils.clamp(z - fwdZ * distBack, MAP.minZ + 0.38, MAP.maxZ - 0.38)
      );
      desiredTarget.set(x + fwdX * 0.72, y + 0.14, z + fwdZ * 0.72);

      if (snap) {
        camPos.copy(desiredPos);
        camTarget.copy(desiredTarget);
      } else {
        const kPos = 1 - Math.exp(-8.5 * dt);
        const kTgt = 1 - Math.exp(-11.0 * dt);
        camPos.lerp(desiredPos, kPos);
        camTarget.lerp(desiredTarget, kTgt);
      }
      camera.position.copy(camPos);
      camera.lookAt(camTarget);
    }

    renderer.render(scene, camera);
  }

  function dispose() {
    if (disposed) return;
    disposed = true;
    for (const res of disposables) {
      try {
        res.dispose();
      } catch {
        // 忽略重复释放
      }
    }
    disposables.clear();
    renderer.dispose();
  }

  return { render, dispose };
}
