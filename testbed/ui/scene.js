// One Z-up camera and one renderer. Each half is a separate scene, drawn on demand.
import * as T from "./vendor/three.js";

const ink = 0x233348, steel = 0xe2eaf5, blue = 0x2874f5, mint = 0x27edac;
function part(parent, shape, color, x, y, z, flat = false) {
  const material = flat ? new T.MeshBasicMaterial({ color })
    : new T.MeshStandardMaterial({ color, roughness: 0.53, metalness: 0.18 });
  const mesh = new T.Mesh(shape, material);
  mesh.position.set(x, y, z);
  mesh.castShadow = mesh.receiveShadow = !flat;
  parent.add(mesh);
  return mesh;
}
function cylinder(parent, radius, height, color, ...at) {
  const mesh = part(parent, new T.CylinderGeometry(radius, radius, height, 48), color, ...at);
  mesh.rotation.x = Math.PI / 2;
  return mesh;
}
function box(parent, w, d, h, color, ...at) {
  return part(parent, new T.RoundedBoxGeometry(w, d, h, 2, Math.min(w, d, h) * 0.15), color, ...at);
}
function target(parent, radius) {
  const mark = new T.Group();
  parent.add(mark);
  cylinder(mark, radius, 0.002, ink, 0, 0, 0);
  for (const size of [0.5, 1]) {
    part(mark, new T.RingGeometry(radius * (size - 0.065), radius * size, 64), mint, 0, 0, 0.002, true);
  }
  for (const angle of [0, Math.PI / 2]) {
    part(mark, new T.BoxGeometry(radius * 2.3, 0.004, 0.001), mint, 0, 0, 0.003, true).rotation.z = angle;
  }
  return mark;
}

function arm(scene, lengths) {
  // Lengths follow the measured scene. All supplied angles are relative to the preceding link.
  const mark = target(scene, 0.071);
  cylinder(scene, 0.085, 0.027, ink, 0, 0, 0.014);
  cylinder(scene, 0.071, 0.034, steel, 0, 0, 0.036);
  const links = [], ghost = [];
  for (const length of lengths) {
    const link = new T.Group();
    links.push(link);
    scene.add(link);
    cylinder(link, 0.052, 0.064, ink, 0, 0, 0);
    box(link, length + 0.013, 0.078, 0.05, steel, length / 2, 0, 0);
    box(link, length / 2, 0.012, 0.004, blue, length / 2, 0, 0.025);
    cylinder(link, 0.044, 0.012, steel, 0, 0, 0.034);
    cylinder(link, 0.029, 0.007, blue, 0, 0, 0.043);
    for (let j = 0; j < 4; j++) {
      cylinder(link, 0.003, 0.002, ink, Math.cos(j * Math.PI / 2) * 0.036, Math.sin(j * Math.PI / 2) * 0.036, 0.041);
    }
    const guide = new T.Group();
    scene.add(guide);
    ghost.push(guide);
    for (let j = 0; j < 10; j++) {
      part(guide, new T.BoxGeometry(length / 16, 0.008, 0.003), 0xffb84d, (j + 0.5) * length / 10, 0, 0, true);
    }
  }
  const end = links.length - 1;
  cylinder(links[end], 0.033, 0.055, ink, lengths[end], 0, 0);
  const tip = cylinder(links[end], 0.019, 0.102, blue, lengths[end], 0, -0.015);
  const height = 0.078, rise = 0.055;
  if (end > 1) {
    const drop = height + end * rise - 0.014;
    cylinder(links[end], 0.006, drop, blue, lengths[end], 0, -drop / 2, true);
    cylinder(links[end], 0.017, 0.008, blue, lengths[end], 0, -drop, true);
  }
  function pose(parts, angles, base) {
    let x = 0, y = 0, rotation = 0;
    lengths.forEach((length, index) => {
      rotation += angles[index];
      if (parts) {
        parts[index].position.set(x, y, base + (parts === links || end === 1 ? rise * index : 0));
        parts[index].rotation.z = rotation;
      }
      x += length * Math.cos(rotation);
      y += length * Math.sin(rotation);
    });
    return [x, y];
  }
  return (s, initial) => {
    mark.position.set(...pose(null, s.target || initial), 0.004);
    pose(links, s.q, height);
    ghost.forEach(g => { g.visible = !!s.seen; });
    if (s.seen) pose(ghost, s.seen, end === 1 ? 0.13 : height);
    tip.material.color.setHex(s.violations.length ? 0xff5348 : blue);
  };
}

function gripper(scene) {
  const palm = new T.Group(), block = new T.Group(), mark = target(scene, 0.103);
  scene.add(palm, block);
  cylinder(palm, 0.036, 0.19, steel, 0, 0, 0.2);
  cylinder(palm, 0.042, 0.036, ink, 0, 0, 0.136);
  cylinder(palm, 0.043, 0.012, blue, 0, 0, 0.143);
  box(palm, 0.066, 0.212, 0.048, ink, 0, 0, 0.099);
  box(palm, 0.07, 0.2, 0.036, steel, 0, 0, 0.103);
  box(palm, 0.036, 0.19, 0.012, blue, 0, 0, 0.074);
  const fingers = [-1, 1].map(sign => {
    const finger = new T.Group();
    palm.add(finger);
    box(finger, 0.044, 0.03, 0.108, steel, 0, sign * 0.021, 0.019);
    box(finger, 0.046, 0.026, 0.034, blue, 0, sign * 0.02, 0.049);
    box(finger, 0.044, 0.01, 0.064, ink, 0, sign * 0.005, 0);
    cylinder(finger, 0.008, 0.004, ink, 0.023, sign * 0.02, 0.049).rotation.set(0, Math.PI / 2, 0);
    return finger;
  });
  box(block, 0.064, 0.064, 0.064, 0xff620c, 0, 0, 0);
  box(block, 0.042, 0.042, 0.001, 0xffbf44, 0, 0, 0.032);
  box(block, 0.001, 0.052, 0.006, 0xffd584, 0.032, 0, 0.012);
  const cue = cylinder(scene, 0.024, 0.006, blue, -0.045, 0.158, 0.796);
  function pose(body, xyz, [w, x, y, z]) {
    body.position.fromArray(xyz);
    body.quaternion.set(x, y, z, w).normalize();
  }
  return s => {
    const cell = s.workcell;
    pose(palm, cell.palm, cell.rotation);
    pose(block, cell.block, cell.orientation);
    mark.position.fromArray(cell.target);
    fingers[0].position.y = -cell.jaw;
    fingers[1].position.y = cell.jaw;
    cue.visible = s.active === true;
  };
}

function stage(workcell, lengths) {
  const scene = new T.Scene();
  const z = workcell ? 0.788 : 0;
  const floor = box(scene, 3.2, 3.2, 0.06, 0x233448, 0, 0, z - 0.03);
  floor.castShadow = false;
  const grid = new T.GridHelper(3.2, workcell ? 64 : 32, 0x526984, 0x384b61);
  grid.rotation.x = Math.PI / 2;
  grid.position.z = z + 0.0004;
  const key = new T.DirectionalLight(0xfff4e4, 2.4);
  key.position.set(1.1, -0.65, z + 2);
  key.target.position.z = z;
  key.castShadow = true;
  const size = workcell ? 0.5 : 1;
  Object.assign(key.shadow.camera, { left: -size, right: size, bottom: -size, top: size, near: 0.1, far: 5 });
  key.shadow.camera.updateProjectionMatrix();
  key.shadow.normalBias = 0.001;
  const rim = new T.DirectionalLight(0x9acfff, 2);
  rim.position.set(-1, 1, 1);
  scene.add(grid, new T.HemisphereLight(0xe2eeff, 0x99b6ee, 1.65), key, key.target, rim);
  return { scene, pose: workcell ? gripper(scene) : arm(scene, lengths), dispose() {
    key.shadow.dispose();
    scene.traverse(node => { node.geometry?.dispose(); node.material?.dispose(); });
  }};
}

export function createViewer(canvas, workcell, lengths) {
  const context = canvas.getContext("webgl2", { antialias: true, alpha: false });
  if (!context) throw new Error("WebGL 2 unavailable");
  const renderer = new T.WebGLRenderer({ canvas, context, antialias: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 1.75));
  renderer.setClearColor(new T.Color(0x132237));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = T.PCFSoftShadowMap;
  const camera = new T.PerspectiveCamera(34, 1, 0.01, 12);
  camera.up.set(0, 0, 1);
  const controls = new T.OrbitControls(camera, canvas);
  controls.enablePan = false;
  controls.minDistance = workcell ? 0.4 : 0.75;
  controls.maxDistance = workcell ? 2.4 : 5;
  controls.maxPolarAngle = Math.PI * 0.48;
  const stages = [stage(workcell, lengths), stage(workcell, lengths)];
  let frames = [];
  function draw() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!w || !h || !frames.length) return;
    const width = Math.floor(w / frames.length);
    camera.aspect = width / h;
    camera.fov = 2 * Math.atan(0.31 / Math.min(1, camera.aspect)) * 180 / Math.PI;
    camera.updateProjectionMatrix();
    renderer.setScissorTest(true);
    frames.forEach(([step], i) => {
      renderer.setViewport(i * width, 0, width, h);
      renderer.setScissor(i * width, 0, width, h);
      if (step) renderer.render(stages[i].scene, camera);
      else renderer.clear();
    });
  }
  function reset() {
    if (workcell) {
      controls.target.set(0, 0, 0.978);
      camera.position.set(0.92, -0.42, 1.38);
    } else if (lengths.length === 2 && lengths.every(length => length === 0.3)) {
      controls.target.set(0.09, 0.09, 0.065);
      camera.position.set(0.09, -1.15, 2.04);
    } else {
      const reach = lengths.reduce((sum, length) => sum + length, 0);
      controls.target.set(0, 0, 0.1);
      camera.position.set(2.1 * reach, -0.78 * reach, 3.48 * reach);
    }
    controls.update();
    draw();
  }
  reset();
  controls.addEventListener("change", draw);
  const size = new ResizeObserver(() => {
    renderer.setSize(canvas.clientWidth, canvas.clientHeight, false);
    draw();
  });
  size.observe(canvas);
  return {
    reset,
    show(next) {
      frames = next;
      frames.forEach(([step, target], i) => { if (step) stages[i].pose(step, target); });
      draw();
    },
    dispose() {
      size.disconnect();
      controls.dispose();
      stages.forEach(s => s.dispose());
      renderer.dispose();
    }
  };
}
