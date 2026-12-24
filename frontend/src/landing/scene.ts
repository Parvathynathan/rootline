import * as THREE from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import { END, FAIL, STAGES, clock, ease, stageAt, state, temp, travel, vib, type Tone } from "./script";

export type Label = { id: string; stage: number[]; text: (t: number) => [string, Tone] };
export const LABELS: Label[] = [
  { id: "temp", stage: [0, 2], text: (t) => [`Winding ${temp(t).toFixed(1)} °C`, temp(t) > 78 ? "bad" : "ok"] },
  { id: "vib", stage: [0, 2], text: (t) => [`Vibration ${vib(t).toFixed(1)} mm/s`, vib(t) > 5 ? "warn" : t > FAIL ? "info" : "ok"] },
  { id: "motor", stage: [0, 2], text: (t) => [`Motor M-204: ${state(t)[0]}`, state(t)[1]] },
  { id: "plc", stage: [1], text: () => ["PLC", "info"] },
  { id: "gateway", stage: [1], text: () => ["Edge gateway: sends out only", "ok"] },
];
type Vec = [number, number, number];
const CAMERA: [Vec, Vec][] = [
  [[3.0, 2.15, 4.7], [0.35, 0.85, -0.6]], [[5.3, 1.75, 2.35], [4.65, 1.3, -1.1]], [[-1.5, 1.55, 3.35], [0.35, 0.8, -0.4]],
  [[8.25, 1.75, 2.0], [8.6, 1.52, -0.9]], [[9.75, 1.5, 0.85], [9.5, 1.17, -0.45]],
];
const NAVY = "#001b66", BLUE = "#1747c7", CORAL = "#fc5356", GOOD = "#22a861";

const canvas = (w: number, h: number, draw?: (g: CanvasRenderingContext2D) => void) => {
  const c = document.createElement("canvas"); c.width = w; c.height = h;
  const g = c.getContext("2d")!; draw?.(g);
  const tex = new THREE.CanvasTexture(c); tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = 8;
  return { g, tex };
};
const seeded = (seed: number) => () => ((seed = (seed * 16807) % 2147483647) - 1) / 2147483646;

export function createScene(el: HTMLCanvasElement, labels: Map<string, HTMLElement>) {
  const renderer = new THREE.WebGLRenderer({ canvas: el, antialias: true, powerPreference: "high-performance" });
  renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.08;
  renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFShadowMap;
  const scene = new THREE.Scene(); scene.background = new THREE.Color("#04103a"); scene.fog = new THREE.Fog("#04103a", 9, 24);
  const pm = new THREE.PMREMGenerator(renderer), room = new RoomEnvironment(), env = pm.fromScene(room, 0.03);
  scene.environment = env.texture; scene.environmentIntensity = 0.42; pm.dispose(); room.dispose();
  const camera = new THREE.PerspectiveCamera(36, 1, 0.1, 60);
  const rnd = seeded(7);

  // ---- materials
  const std = (color: string, roughness = 0.6, metalness = 0, more: THREE.MeshStandardMaterialParameters = {}) => new THREE.MeshStandardMaterial({ color, roughness, metalness, ...more });
  const glow = (color: string, k = 1.6) => std("#000000", 0.6, 0, { emissive: new THREE.Color(color), emissiveIntensity: k });
  const M = {
    motor: new THREE.MeshPhysicalMaterial({ color: "#1d4bb8", roughness: 0.42, metalness: 0.25, clearcoat: 0.5, clearcoatRoughness: 0.35 }),
    steel: std("#b9c0cb", 0.28, 0.95), dull: std("#7d8797", 0.5, 0.8), dark: std("#1b2130", 0.7, 0.2), black: std("#0c0f17", 0.8), rubber: std("#20242d", 0.92),
    frame: std("#e3e7ee", 0.45, 0.25), grey: std("#c6ccd8", 0.5, 0.2), yellow: std("#f2b705", 0.5, 0.05), white: std("#f4f6fb", 0.5), red: std("#c8102e", 0.45), concrete: std("#8f98ab", 0.9),
  };
  const add = (geo: THREE.BufferGeometry, mat: THREE.Material, p: Vec, parent: THREE.Object3D = scene, rot?: Vec) => {
    const m = new THREE.Mesh(geo, mat); m.position.set(...p); if (rot) m.rotation.set(...rot); m.castShadow = m.receiveShadow = true; parent.add(m); return m;
  };
  const box = (s: Vec, mat: THREE.Material, p: Vec, parent?: THREE.Object3D, r = 0.012) => add(r ? new RoundedBoxGeometry(...s, 2, Math.min(r, ...s.map((x) => x / 2.1))) : new THREE.BoxGeometry(...s), mat, p, parent);
  const cyl = (r: number, h: number, mat: THREE.Material, p: Vec, axis: "x" | "y" | "z" = "y", parent?: THREE.Object3D, r2 = r, seg = 40) =>
    add(new THREE.CylinderGeometry(r, r2, h, seg), mat, p, parent, axis === "x" ? [0, 0, -Math.PI / 2] : axis === "z" ? [Math.PI / 2, 0, 0] : undefined);
  const many = (geo: THREE.BufferGeometry, mat: THREE.Material, n: number, place: (o: THREE.Object3D, i: number) => void, parent: THREE.Object3D = scene) => {
    const m = new THREE.InstancedMesh(geo, mat, n), o = new THREE.Object3D();
    for (let i = 0; i < n; i++) { o.position.set(0, 0, 0); o.rotation.set(0, 0, 0); o.scale.set(1, 1, 1); place(o, i); o.updateMatrix(); m.setMatrixAt(i, o.matrix); }
    m.castShadow = m.receiveShadow = true; parent.add(m); return m;
  };

  // ---- the building
  const floor = canvas(1024, 1024, (g) => {
    g.fillStyle = "#5d6883"; g.fillRect(0, 0, 1024, 1024);
    for (let i = 0; i < 5200; i++) { g.fillStyle = `rgba(${rnd() > 0.5 ? "255,255,255" : "0,8,40"},${rnd() * 0.05})`; const r = rnd() * 16; g.beginPath(); g.arc(rnd() * 1024, rnd() * 1024, r, 0, 7); g.fill(); }
    g.strokeStyle = "rgba(0,8,40,.4)"; g.lineWidth = 3; g.strokeRect(0, 0, 1024, 1024);
  });
  floor.tex.wrapS = floor.tex.wrapT = THREE.RepeatWrapping; floor.tex.repeat.set(10, 5);
  add(new THREE.PlaneGeometry(40, 20), std("#ffffff", 0.5, 0.1, { map: floor.tex }), [2, 0, 0], scene, [-Math.PI / 2, 0, 0]).castShadow = false;
  for (const z of [1.25, -3.15]) add(new THREE.PlaneGeometry(40, 0.09), M.yellow, [2, 0.004, z], scene, [-Math.PI / 2, 0, 0]).castShadow = false;
  const wall = std("#33487f", 0.75, 0.2);
  add(new THREE.PlaneGeometry(40, 8), wall, [2, 4, -5.4]).castShadow = false;
  many(new THREE.BoxGeometry(0.09, 8, 0.05), wall, 130, (o, i) => o.position.set(-17.5 + i * 0.3, 4, -5.37)).castShadow = false;
  many(new THREE.BoxGeometry(0.34, 6.4, 0.34), std("#1c2c60", 0.6, 0.3), 9, (o, i) => o.position.set(-14 + i * 4, 3.2, -4.9));
  many(new THREE.BoxGeometry(0.36, 0.16, 0.36), M.yellow, 18, (o, i) => o.position.set(-14 + (i >> 1) * 4, 0.25 + (i % 2) * 0.32, -4.9));
  many(new THREE.PlaneGeometry(2.9, 0.75), glow("#9cc0ff", 0.85), 9, (o, i) => o.position.set(-12 + i * 4, 3.75, -5.3)).castShadow = false;
  for (const [y, r, m] of [[2.75, 0.085, M.dull], [2.5, 0.055, M.red], [2.33, 0.04, M.steel]] as const) cyl(r, 40, m, [2, y, -4.6], "x").castShadow = false;
  many(new THREE.CylinderGeometry(0.1, 0.34, 0.26, 28), M.dark, 7, (o, i) => o.position.set(-6 + i * 3.2, 4.5, -1));
  many(new THREE.CircleGeometry(0.3, 28), glow("#eaf1ff", 4), 7, (o, i) => { o.position.set(-6 + i * 3.2, 4.36, -1); o.rotation.x = Math.PI / 2; }).castShadow = false;

  // ---- light
  scene.add(new THREE.HemisphereLight("#b9ceff", "#101a3d", 0.55));
  const key = new THREE.DirectionalLight("#fff3e2", 2.5); key.position.set(-2, 8, 6); key.target.position.set(3.4, 0, -1); key.castShadow = true;
  key.shadow.mapSize.set(2048, 2048); key.shadow.bias = -0.0004; key.shadow.normalBias = 0.025; key.shadow.radius = 5;
  Object.assign(key.shadow.camera, { left: -9, right: 9, top: 7, bottom: -7, far: 22 }); scene.add(key, key.target);
  const rim = new THREE.DirectionalLight("#5b8bff", 1.5); rim.position.set(6, 4, -5); scene.add(rim);
  const heat = new THREE.PointLight("#ff3a1c", 0, 4, 1.8); heat.position.set(0, 1.25, 0.95); scene.add(heat);

  // The finned body is painted like the rest, and shows its heat as colour.
  const body = M.motor.clone(), cool = body.color.clone(), warmColor = new THREE.Color("#66544c"), hotColor = new THREE.Color("#e2491f");
  // ---- motor M-204 (axis along x, shaft towards +x)
  box([3.1, 0.12, 1.15], M.dark, [0.55, 0.12, 0]); many(new THREE.CylinderGeometry(0.03, 0.03, 0.05, 6), M.steel, 8, (o, i) => o.position.set(-0.85 + (i >> 1) * 0.93, 0.2, i % 2 ? 0.47 : -0.47));
  const motor = new THREE.Group(); motor.position.set(0, 0.76, 0); scene.add(motor);
  cyl(0.37, 1.12, body, [0, 0, 0], "x", motor);
  many(new THREE.BoxGeometry(1.08, 0.085, 0.016), body, 44, (o, i) => { const a = (i / 44) * Math.PI * 2; o.position.set(0, Math.cos(a) * 0.4, Math.sin(a) * 0.4); o.rotation.x = a; }, motor);
  for (const [x, r, r2] of [[-0.6, 0.44, 0.42], [0.6, 0.42, 0.44]] as const) cyl(r, 0.13, M.motor, [x, 0, 0], "x", motor, r2);
  cyl(0.17, 0.1, M.motor, [0.71, 0, 0], "x", motor, 0.24); cyl(0.43, 0.3, M.dark, [-0.8, 0, 0], "x", motor, 0.41);
  many(new THREE.TorusGeometry(1, 0.045, 6, 36), M.black, 5, (o, i) => { o.position.x = -0.955; o.rotation.y = Math.PI / 2; o.scale.setScalar(0.08 + i * 0.075); }, motor);
  many(new THREE.CylinderGeometry(0.022, 0.022, 0.04, 6), M.steel, 12, (o, i) => { const a = ((i % 6) / 6) * Math.PI * 2; o.position.set(i < 6 ? 0.67 : -0.66, Math.cos(a) * 0.36, Math.sin(a) * 0.36); o.rotation.z = Math.PI / 2; }, motor);
  box([0.4, 0.2, 0.3], M.motor, [-0.12, 0.49, 0], motor, 0.03); box([0.42, 0.03, 0.32], M.dark, [-0.12, 0.6, 0], motor); cyl(0.03, 0.14, M.black, [-0.12, 0.47, 0.21], "z", motor);
  add(new THREE.TorusGeometry(0.06, 0.018, 10, 24), M.steel, [0.3, 0.47, 0], motor);
  for (const x of [-0.4, 0.4]) for (const z of [-0.3, 0.3]) box([0.2, 0.24, 0.16], M.motor, [x, -0.43, z], motor);
  const plate = canvas(512, 300, (g) => { g.fillStyle = "#dfe4ec"; g.fillRect(0, 0, 512, 300); g.fillStyle = NAVY; g.fillRect(0, 0, 512, 78); g.fillStyle = "#fff"; g.font = "700 46px sans-serif"; g.fillText("MOTOR M-204", 24, 55); g.fillStyle = "#26304a"; g.font = "600 33px sans-serif"; ["22 kW   400 V   50 Hz", "1470 rpm   41 A", "Class F   IP55"].forEach((s, i) => g.fillText(s, 24, 130 + i * 56)); });
  box([0.4, 0.25, 0.05], M.motor, [0.1, 0.02, 0.425], motor, 0.01); add(new THREE.PlaneGeometry(0.37, 0.22), std("#fff", 0.4, 0.3, { map: plate.tex }), [0.1, 0.02, 0.452], motor);
  const shaft = new THREE.Group(); motor.add(shaft); cyl(0.065, 0.3, M.steel, [0.86, 0, 0], "x", shaft); cyl(0.15, 0.1, M.steel, [0.92, 0, 0], "x", shaft); cyl(0.13, 0.05, M.red, [0.995, 0, 0], "x", shaft); cyl(0.15, 0.1, M.steel, [1.07, 0, 0], "x", shaft);
  many(new THREE.CylinderGeometry(0.018, 0.018, 0.27, 6), M.dark, 6, (o, i) => { const a = (i / 6) * Math.PI * 2; o.position.set(0.995, Math.cos(a) * 0.11, Math.sin(a) * 0.11); o.rotation.z = Math.PI / 2; }, shaft);
  // sensors on the motor
  const led = (color: string, p: Vec, parent: THREE.Object3D, r = 0.018) => { const m = glow(color, 3); const x = add(new THREE.SphereGeometry(r, 14, 10), m, p, parent); x.castShadow = false; return m; };
  box([0.13, 0.12, 0.13], M.white, [0.42, 0.47, 0.13], motor, 0.02); const ledV = led(GOOD, [0.42, 0.535, 0.13], motor);
  cyl(0.035, 0.12, M.steel, [-0.42, 0.45, 0.1], "y", motor); box([0.1, 0.09, 0.1], M.white, [-0.42, 0.53, 0.1], motor, 0.02); const ledT = led(GOOD, [-0.42, 0.585, 0.1], motor);

  // ---- gearbox and conveyor
  const gear = std("#4d5a75", 0.45, 0.45);
  box([0.62, 0.82, 0.66], gear, [1.55, 0.62, 0], scene, 0.05); cyl(0.2, 0.12, gear, [1.2, 0.76, 0], "x"); cyl(0.17, 0.08, M.dark, [1.55, 0.76, 0.35], "z"); cyl(0.05, 0.08, M.yellow, [1.4, 1.05, 0.12]);
  cyl(0.07, 1.2, M.steel, [1.55, 0.76, -0.7], "z");
  const cz = -1.85, top = 0.98, x0 = -8.5, x1 = 1.75, len = x1 - x0, mid = (x0 + x1) / 2;
  for (const z of [cz - 0.55, cz + 0.55]) box([len, 0.2, 0.06], M.frame, [mid, top - 0.12, z]);
  box([len - 0.1, 0.025, 1.0], M.rubber, [mid, top - 0.012, cz], scene, 0); cyl(0.13, 1.02, M.rubber, [x1 - 0.06, top - 0.13, cz], "z");
  for (const z of [cz - 0.62, cz + 0.62]) cyl(0.018, len, M.steel, [mid, top + 0.26, z], "x");
  many(new THREE.BoxGeometry(0.03, 0.4, 0.03), M.dull, 16, (o, i) => o.position.set(x0 + 0.6 + (i >> 1) * 1.36, top + 0.08, cz + (i % 2 ? 0.62 : -0.62)));
  many(new THREE.BoxGeometry(0.09, 0.8, 0.09), M.frame, 12, (o, i) => o.position.set(x0 + 0.5 + (i >> 1) * 1.92, 0.42, cz + (i % 2 ? 0.5 : -0.5)));
  const roll = many(new THREE.CylinderGeometry(0.05, 0.05, 1.04, 16), M.steel, 12, () => {}), ro = new THREE.Object3D();
  box([1.3, 0.9, 1.3], M.grey, [2.6, 0.45, cz], scene, 0.02); box([1.34, 0.05, 1.34], M.steel, [2.6, 0.93, cz], scene, 0.01);
  const card = canvas(512, 512, (g) => {
    g.fillStyle = "#bd8f5c"; g.fillRect(0, 0, 512, 512); for (let i = 0; i < 900; i++) { g.fillStyle = `rgba(80,45,10,${rnd() * 0.06})`; g.fillRect(0, rnd() * 512, 512, 1 + rnd() * 2); }
    g.fillStyle = "#d9bb8a"; g.fillRect(0, 226, 512, 60); g.fillStyle = "#fff"; g.fillRect(300, 320, 168, 120); g.fillStyle = "#222"; for (let i = 0; i < 24; i++) g.fillRect(314 + i * 6, 338, 1 + rnd() * 4, 56); g.font = "700 26px sans-serif"; g.fillText("LINE 2", 314, 428);
  });
  const cardMat = std("#ffffff", 0.85, 0, { map: card.tex }), parcels = Array.from({ length: 7 }, (_, i) => { const h = 0.42 + (i % 3) * 0.09; const m = box([0.62, h, 0.56], cardMat, [0, top + h / 2, cz], scene, 0.01); m.rotation.y = (rnd() - 0.5) * 0.16; return m; });
  // stack light
  cyl(0.022, 1.1, M.steel, [2.95, 1.45, cz + 0.55]); const lamps = [GOOD, "#ffb100", "#ff2435"].map((c, i) => { const m = std(c, 0.35, 0, { emissive: new THREE.Color(c), emissiveIntensity: 0 }); cyl(0.06, 0.13, m, [2.95, 2.05 + i * 0.14, cz + 0.55]); return m; }); cyl(0.065, 0.03, M.dark, [2.95, 2.45, cz + 0.55]);

  // ---- control cabinet with PLC and edge gateway
  const cab = new THREE.Group(); cab.position.set(4.6, 0, -1.35); scene.add(cab);
  box([1.2, 2.1, 0.05], M.grey, [0, 1.13, -0.27], cab); for (const x of [-0.6, 0.6]) box([0.05, 2.1, 0.55], M.grey, [x, 1.13, 0], cab); box([1.25, 0.05, 0.6], M.grey, [0, 2.2, 0], cab); box([1.25, 0.12, 0.6], M.dark, [0, 0.06, 0], cab); box([1.1, 1.95, 0.02], M.white, [0, 1.14, -0.23], cab, 0);
  const door = new THREE.Group(); door.position.set(-0.62, 1.13, 0.29); door.rotation.y = -2.7; cab.add(door); box([1.2, 2.08, 0.035], M.grey, [0.6, 0, 0], door); box([0.05, 0.2, 0.05], M.black, [1.12, 0, 0.035], door);
  for (const y of [1.78, 1.22, 0.66]) { box([1.0, 0.035, 0.03], M.steel, [0, y, -0.2], cab, 0); box([1.04, 0.075, 0.08], std("#a7aebd", 0.7), [0, y + 0.27, -0.18], cab, 0); }
  const io = canvas(128, 256, (g) => { g.fillStyle = "#e9edf4"; g.fillRect(0, 0, 128, 256); g.fillStyle = "#2b3550"; g.fillRect(0, 0, 128, 34); for (let i = 0; i < 8; i++) for (const x of [20, 70]) { g.fillStyle = "#454f68"; g.fillRect(x, 96 + i * 18, 38, 12); } });
  const ioMat = std("#ffffff", 0.5, 0, { map: io.tex }), blink: { m: THREE.MeshStandardMaterial; k: number }[] = [];
  for (let i = 0; i < 6; i++) { box([0.115, 0.32, 0.16], i ? ioMat : M.dark, [-0.38 + i * 0.125, 1.78, -0.1], cab, 0.006); for (let j = 0; j < 3; j++) if ((i + j) % 2 === 0) blink.push({ m: led(j ? GOOD : "#ffb100", [-0.4 + i * 0.125 + j * 0.02, 1.885, -0.018], cab, 0.007), k: i * 2.3 + j }); }
  const gwFace = canvas(400, 480, (g) => { g.fillStyle = "#f6f8fd"; g.fillRect(0, 0, 400, 480); g.fillStyle = NAVY; g.fillRect(0, 0, 400, 120); g.fillStyle = "#fff"; g.font = "700 44px sans-serif"; g.fillText("EDGE", 28, 54); g.fillText("GATEWAY", 28, 102); g.fillStyle = CORAL; g.fillRect(0, 120, 400, 9); g.fillStyle = "#26304a"; g.font = "600 30px sans-serif"; ["PWR", "IN", "OUT"].forEach((s, i) => g.fillText(s, 96, 206 + i * 62)); g.fillStyle = "#11182c"; for (const x of [40, 170]) g.fillRect(x, 392, 100, 66); });
  box([0.32, 0.38, 0.18], M.white, [-0.14, 1.22, -0.1], cab, 0.012); add(new THREE.PlaneGeometry(0.31, 0.37), std("#fff", 0.5, 0, { map: gwFace.tex }), [-0.14, 1.22, -0.008], cab); led(GOOD, [-0.25, 1.258, 0], cab, 0.009); const ledIn = led("#4d86ff", [-0.25, 1.21, 0], cab, 0.009), ledOut = led(CORAL, [-0.25, 1.162, 0], cab, 0.009);
  box([0.2, 0.34, 0.16], M.dark, [0.2, 1.22, -0.1], cab); many(new THREE.BoxGeometry(0.045, 0.19, 0.12), M.grey, 16, (o, i) => o.position.set(-0.4 + i * 0.053, 0.66, -0.12), cab); many(new THREE.BoxGeometry(0.022, 0.035, 0.125), std(BLUE, 0.5), 16, (o, i) => o.position.set(-0.4 + i * 0.053, 0.69, -0.116), cab);
  const wire = (pts: Vec[], color: string, r = 0.008) => add(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts.map((p) => new THREE.Vector3(...p)), false, "catmullrom", 0.35), 40, r, 7), std(color, 0.6), [0, 0, 0], cab);
  for (let i = 0; i < 7; i++) wire([[-0.4 + i * 0.12, 0.76, -0.06], [-0.42 + i * 0.13, 0.9, 0.0], [-0.42 + i * 0.13, 0.93, -0.14]], ["#c8102e", "#1747c7", "#222a3d", "#f2b705"][i % 4]!, 0.006);
  wire([[-0.13, 1.62, -0.03], [-0.02, 1.5, 0.05], [-0.1, 1.4, -0.03]], "#1747c7"); wire([[0.03, 1.05, -0.03], [0.3, 0.95, 0.04], [0.48, 0.5, 0], [0.5, 0.12, 0]], CORAL);

  // ---- server rack, desk, screen and phone
  const rack = new THREE.Group(); rack.position.set(6.55, 0, -2.6); scene.add(rack); box([0.85, 2.05, 0.8], M.black, [0, 1.03, 0], rack, 0.02);
  for (let i = 0; i < 12; i++) { box([0.72, 0.12, 0.03], M.dark, [0, 0.3 + i * 0.145, 0.405], rack, 0.008); for (let j = 0; j < 2; j++) blink.push({ m: led(j ? "#4d86ff" : GOOD, [-0.3 + j * 0.045, 0.3 + i * 0.145, 0.424], rack, 0.009), k: i * 1.7 + j * 3 }); }
  const wood = std("#e9edf5", 0.45); box([2.6, 0.05, 0.95], wood, [8.85, 0.82, -0.75], scene, 0.015); for (const x of [7.7, 10.0]) box([0.06, 0.8, 0.8], M.dark, [x, 0.4, -0.75]);
  const mon = canvas(1280, 800), monMat = new THREE.MeshBasicMaterial({ map: mon.tex, toneMapped: false });
  box([1.52, 0.97, 0.05], M.black, [8.6, 1.53, -0.95], scene, 0.02); add(new THREE.PlaneGeometry(1.46, 0.9125), monMat, [8.6, 1.53, -0.923]).castShadow = false; box([0.08, 0.32, 0.05], M.dull, [8.6, 0.98, -0.99]); box([0.5, 0.015, 0.25], M.dull, [8.6, 0.853, -0.95]);
  box([0.56, 0.02, 0.18], M.dark, [8.5, 0.856, -0.5]); many(new THREE.BoxGeometry(0.03, 0.012, 0.028), M.grey, 56, (o, i) => o.position.set(8.258 + (i % 14) * 0.037, 0.87, -0.56 + Math.floor(i / 14) * 0.038)); box([0.065, 0.03, 0.11], M.dark, [8.92, 0.86, -0.5], scene, 0.014);
  const ph = canvas(540, 1100), phone = new THREE.Group(); phone.position.set(9.5, 1.16, -0.5); phone.rotation.set(-0.16, 0.12, 0); scene.add(phone);
  box([0.31, 0.62, 0.026], M.black, [0, 0, 0], phone, 0.03); const phMat = new THREE.MeshBasicMaterial({ map: ph.tex, toneMapped: false }); const face = add(new THREE.PlaneGeometry(0.284, 0.5785), phMat, [0, 0, 0.0142], phone); face.castShadow = false;
  box([0.24, 0.03, 0.18], M.dull, [9.5, 0.86, -0.48], scene, 0.012); add(new RoundedBoxGeometry(0.12, 0.3, 0.02, 2, 0.008), M.dull, [9.5, 0.98, -0.53], scene, [-0.16, 0, 0]);
  cyl(0.045, 0.11, M.white, [7.95, 0.9, -0.55]); add(new THREE.TorusGeometry(0.03, 0.008, 8, 20), M.white, [7.9, 0.9, -0.55]);

  // ---- data on its way: always outwards, from sensor to screen
  const lane = (pts: Vec[]) => new THREE.CatmullRomCurve3(pts.map((p) => new THREE.Vector3(...p)), false, "catmullrom", 0.12);
  const lanes = [
    lane([[0.42, 1.23, 0.13], [0.6, 1.42, 0.3], [1.15, 1.2, 0.62], [1.35, 0.06, 0.8], [2.6, 0.05, 0.8], [3.8, 0.05, 0.3], [4.13, 0.05, -0.8], [4.09, 0.5, -1.38], [4.09, 1.35, -1.42], [4.24, 1.6, -1.42]]),
    lane([[-0.42, 1.3, 0.1], [-0.35, 1.4, 0.35], [-0.1, 0.9, 0.7], [0.2, 0.06, 0.78], [1.6, 0.05, 0.88], [2.7, 0.05, 0.88], [3.9, 0.05, 0.36], [4.2, 0.05, -0.8], [4.14, 0.5, -1.36], [4.14, 1.3, -1.4], [4.36, 1.6, -1.42]]),
    lane([[5.1, 0.12, -1.3], [5.2, 0.05, -0.95], [5.9, 0.05, -1.2], [6.35, 0.05, -1.9], [6.5, 0.4, -2.15]]),
    lane([[6.75, 0.35, -2.15], [6.9, 0.05, -1.8], [7.4, 0.05, -1.1], [8.3, 0.05, -1.1], [8.6, 0.4, -1.12], [8.6, 1.0, -1.03]]),
  ];
  lanes.forEach((c) => add(new THREE.TubeGeometry(c, 160, 0.016, 8), M.dark, [0, 0, 0]));
  const dot = canvas(64, 64, (g) => { const r = g.createRadialGradient(32, 32, 0, 32, 32, 32); r.addColorStop(0, "#fff"); r.addColorStop(0.25, "rgba(255,255,255,.85)"); r.addColorStop(1, "rgba(255,255,255,0)"); g.fillStyle = r; g.fillRect(0, 0, 64, 64); });
  const pulses = lanes.flatMap((c, l) => Array.from({ length: l < 2 ? 9 : 6 }, (_, i) => { const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: dot.tex, color: l === 1 ? "#ff8a65" : "#7fb0ff", blending: THREE.AdditiveBlending, depthWrite: false, transparent: true })); s.scale.setScalar(0.12); scene.add(s); return { s, c, o: i / (l < 2 ? 9 : 6), l }; }));

  // ---- what the screens show
  const F = (g: CanvasRenderingContext2D, size: number, weight = 500) => { g.font = `${weight} ${size}px "Mona Sans Variable", Arial, sans-serif`; };
  const text = (g: CanvasRenderingContext2D, s: string, x: number, y: number, size: number, color: string, weight = 500, align: CanvasTextAlign = "left") => { F(g, size, weight); g.fillStyle = color; g.textAlign = align; g.fillText(s, x, y); g.textAlign = "left"; };
  const card2 = (g: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, fill: string, stroke?: string) => { g.beginPath(); g.roundRect(x, y, w, h, 14); g.fillStyle = fill; g.fill(); if (stroke) { g.strokeStyle = stroke; g.lineWidth = 2; g.stroke(); } };
  const plot = (g: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, f: (t: number) => number, lo: number, hi: number, limit: number, name: string, value: string, bad: boolean, t: number) => {
    card2(g, x, y, w, h, "#fff", "#e0e5f1"); text(g, name, x + 22, y + 40, 24, "#4f5b70", 560); text(g, value, x + w - 22, y + 42, 30, bad ? "#c8102e" : "#0a1a4f", 700, "right");
    const px = (a: number) => x + 22 + (a / END) * (w - 44), py = (v: number) => y + h - 24 - ((v - lo) / (hi - lo)) * (h - 90);
    g.setLineDash([10, 8]); g.strokeStyle = "#c8102e"; g.lineWidth = 2; g.beginPath(); g.moveTo(x + 22, py(limit)); g.lineTo(x + w - 22, py(limit)); g.stroke(); g.setLineDash([]);
    if (t >= FAIL) { g.fillStyle = "rgba(200,16,46,.07)"; g.fillRect(px(FAIL), y + 62, x + w - 22 - px(FAIL), h - 84); }
    g.strokeStyle = "#1747c7"; g.lineWidth = 5; g.lineJoin = "round"; g.beginPath(); for (let a = 0; a <= t; a += 0.2) g.lineTo(px(a), py(f(a))); g.stroke();
  };
  const EVID = [["Vibration rose first, 5 min before the trip", 28.5], ["Winding temperature followed and reached 85 °C", 30.3], ["PLC recorded THERMAL_TRIP at the limit", 32.1], ["The drive stopped one second later", 33.7]] as const;
  const drawMonitor = (t: number) => {
    const g = mon.g; g.fillStyle = "#f3f5fb"; g.fillRect(0, 0, 1280, 800); g.fillStyle = NAVY; g.fillRect(0, 0, 1280, 74); const line = g.createLinearGradient(0, 0, 1280, 0); line.addColorStop(0, BLUE); line.addColorStop(1, CORAL); g.fillStyle = line; g.fillRect(0, 74, 1280, 6);
    text(g, t < 37 ? "Motor M-204" : "Report: Motor M-204 stopped", 34, 50, 32, "#fff", 700); text(g, clock(t), 1246, 49, 28, "#cfd8f5", 560, "right");
    if (t < 27) {
      const [s, tone] = state(t); card2(g, 34, 108, 1212, 84, tone === "ok" ? "#def3e6" : tone === "warn" ? "#fdeadd" : "#c8102e"); text(g, t >= FAIL + 0.6 ? "Incident opened: Motor M-204 stopped" : s, 64, 162, 34, tone === "ok" ? "#14713f" : tone === "warn" ? "#b84500" : "#fff", 700);
      plot(g, 34, 216, 594, 550, vib, 0, 8.6, 5, "Vibration", `${vib(t).toFixed(2)} mm/s`, vib(t) > 5, t); plot(g, 652, 216, 594, 550, temp, 54, 92, 85, "Winding temperature", `${temp(t).toFixed(1)} °C`, temp(t) > 78, t);
    } else if (t < 37) {
      card2(g, 34, 108, 560, 658, "#fff", "#e0e5f1"); plot(g, 54, 128, 520, 300, vib, 0, 8.6, 5, "Vibration", "7.1 mm/s", true, t); plot(g, 54, 446, 520, 300, temp, 54, 92, 85, "Winding", "85.0 °C", true, t);
      text(g, "Evidence", 634, 152, 30, "#0a1a4f", 700); EVID.forEach(([s, at], i) => { const on = ease((t - at) / 0.7); if (!on) return; g.globalAlpha = on; card2(g, 634, 178 + i * 98, 612, 82, "#e6edfc"); card2(g, 652, 199 + i * 98, 56, 40, "#0a2c8c"); text(g, `E${i + 1}`, 680, 228 + i * 98, 24, "#fff", 700, "center"); text(g, s, 726, 228 + i * 98, 22, "#0a1a4f", 560); g.globalAlpha = 1; });
      const on = ease((t - 34.8) / 0.8); if (on) { g.globalAlpha = on; card2(g, 634, 584, 612, 182, NAVY); text(g, "Likely cause", 662, 628, 24, "#ffb3b4", 640); text(g, "Excessive mechanical load", 662, 676, 36, "#fff", 700); text(g, "Not yet confirmed on site", 662, 728, 26, "#cfd8f5", 540); g.globalAlpha = 1; }
    } else {
      [["What happened", "The motor stopped on a thermal trip at 85 °C."], ["Likely cause", "Excessive mechanical load. Not yet confirmed."], ["Check first", "Look for a jam, then check cooling and the sensor."], ["Evidence", "4 records, each linked to its source."]].forEach(([a, b], i) => { card2(g, 34, 112 + i * 166, 1212, 146, "#fff", "#e0e5f1"); g.fillStyle = i === 1 ? CORAL : BLUE; g.fillRect(34, 130 + i * 166, 8, 110); text(g, a!, 72, 166 + i * 166, 28, "#4f5b70", 640); text(g, b!, 72, 220 + i * 166, 36, "#0a1a4f", 640); });
    }
    mon.tex.needsUpdate = true;
  };
  const drawPhone = (t: number) => {
    const g = ph.g, bg = g.createLinearGradient(0, 0, 540, 1100); bg.addColorStop(0, "#1747c7"); bg.addColorStop(0.6, NAVY); bg.addColorStop(1, "#5c1240"); g.fillStyle = bg; g.fillRect(0, 0, 540, 1100);
    text(g, clock(t).slice(0, 5), 270, 190, 120, "#fff", 640, "center"); const on = ease((t - 38) / 0.7); if (on) {
      g.globalAlpha = on; const y = 270 + (1 - on) * -60; card2(g, 26, y, 488, 520, "#fff"); g.fillStyle = "#c8102e"; g.beginPath(); g.roundRect(26, y, 488, 78, [14, 14, 0, 0]); g.fill(); text(g, "Critical incident", 52, y + 51, 32, "#fff", 700);
      text(g, "Motor M-204 stopped", 52, y + 136, 37, "#0a1a4f", 700); text(g, "Likely cause", 52, y + 196, 27, "#4f5b70", 600); text(g, "Excessive mechanical load", 52, y + 234, 31, "#0a1a4f", 640); text(g, "Check first", 52, y + 294, 27, "#4f5b70", 600); text(g, "Look for a jam on the line", 52, y + 332, 31, "#0a1a4f", 640);
      const done = t > 42.5; card2(g, 52, y + 398, 436, 88, done ? "#def3e6" : NAVY); text(g, done ? "Acknowledged" : "Acknowledge", 270, y + 454, 34, done ? "#14713f" : "#fff", 700, "center"); g.globalAlpha = 1; }
    ph.tex.needsUpdate = true;
  };

  // ---- each frame
  const anchors: Record<string, THREE.Vector3> = { temp: new THREE.Vector3(-0.42, 1.42, 0.1), vib: new THREE.Vector3(0.5, 1.52, 0.13), motor: new THREE.Vector3(0.1, 0.42, 0.62), plc: new THREE.Vector3(4.55, 1.98, -1.3), gateway: new THREE.Vector3(4.46, 0.98, -1.2) };
  const V = new THREE.Vector3(), pos = new THREE.Vector3(), tgt = new THREE.Vector3(), a = new THREE.Vector3(), good = new THREE.Color(GOOD), warn = new THREE.Color("#ffb100"), bad = new THREE.Color("#ff2435");
  let W = 1, H = 1, wide = true, drawn = -9, yaw = 0, pitch = 0, yawT = 0, pitchT = 0;
  const lampColor = (m: THREE.MeshStandardMaterial, over: boolean, stop: boolean) => m.emissive.copy(over ? (stop ? bad : warn) : good);

  const render = (t: number, real: number, snap = false) => {
    const v = vib(t), hot = ease((temp(t) - 64) / 21), stage = stageAt(t), shake = (Math.max(0, v - 2) / 5) * 0.007;
    motor.position.set(Math.sin(real * 71) * shake * 0.5, 0.76 + Math.sin(real * 93) * shake, Math.sin(real * 83 + 1) * shake); shaft.rotation.x = travel(t) * 17;
    if (hot < 0.45) body.color.lerpColors(cool, warmColor, hot / 0.45); else body.color.lerpColors(warmColor, hotColor, (hot - 0.45) / 0.55); heat.intensity = hot * 2.2;
    lampColor(ledV, v > 5, false); lampColor(ledT, temp(t) > 74, temp(t) > 82);
    const flash = 0.55 + 0.45 * Math.sin(real * 7), st = state(t)[1]; lamps[0]!.emissiveIntensity = st === "ok" ? 2.4 : 0; lamps[1]!.emissiveIntensity = st === "warn" ? 2.4 * flash : 0; lamps[2]!.emissiveIntensity = st === "bad" ? 3 * flash : 0;
    const d = travel(t) * 0.62, gap = 1.46; parcels.forEach((p, i) => { p.position.x = x0 + 0.5 + ((i * gap + d) % (parcels.length * gap)); p.visible = p.position.x < x1 + 0.2; });
    for (let i = 0; i < 12; i++) { ro.position.set(x0 + 0.5 + i * 0.86, top - 0.09, cz); ro.rotation.set(Math.PI / 2, d * 12, 0); ro.updateMatrix(); roll.setMatrixAt(i, ro.matrix); } roll.instanceMatrix.needsUpdate = true;
    blink.forEach(({ m, k }) => { m.emissiveIntensity = Math.sin(real * (3 + (k % 4)) + k * 5) > -0.2 ? 3 : 0.25; }); ledIn.emissiveIntensity = Math.sin(real * 13) > 0 ? 3.4 : 0.3; ledOut.emissiveIntensity = Math.sin(real * 13 + 1.4) > 0 ? 3.4 : 0.3;
    pulses.forEach(({ s, c, o, l }) => { const u = (o + real * (l < 2 ? 0.11 : 0.24)) % 1; s.position.copy(c.getPointAt(u)); s.material.opacity = Math.min(1, u * 9, (1 - u) * 9); });
    if (Math.abs(t - drawn) > 0.09) { drawMonitor(t); drawPhone(t); drawn = t; }

    // camera: hold on each station with a slow drift, and travel at the start of the next
    const cur = CAMERA[stage]!, prev = CAMERA[Math.max(0, stage - 1)]!, since = t - STAGES[stage]!.at, k = stage ? ease(since / 2.1) : 1, drift = Math.sin(since * 0.22) * 0.16;
    pos.set(...prev[0]).lerp(a.set(...cur[0]), k); tgt.set(...prev[1]).lerp(a.set(...cur[1]), k); if (stage) { const arc = Math.sin(k * Math.PI); pos.z += arc * 1.1; pos.y += arc * 0.35; }
    yaw += (yawT - yaw) * (snap ? 1 : 0.09); pitch += (pitchT - pitch) * (snap ? 1 : 0.09); pos.sub(tgt); pos.applyAxisAngle(a.set(0, 1, 0), yaw + drift); pos.y += pitch * pos.length(); if (!wide) pos.multiplyScalar(stage < 3 ? 1.3 : 1.12); pos.add(tgt); pos.y = Math.max(0.35, pos.y);
    camera.position.copy(pos); camera.lookAt(tgt); renderer.render(scene, camera);

    for (const { id, stage: on, text: say } of LABELS) {
      const e = labels.get(id); if (!e) continue;
      const show = on.includes(stage) && k > 0.8; e.classList.toggle("on", show); if (!show) continue;
      V.copy(anchors[id]!).project(camera); e.style.transform = `translate(${(((V.x + 1) / 2) * W).toFixed(1)}px,${(((1 - V.y) / 2) * H).toFixed(1)}px)`;
      const [s, tone] = say(t); if (e.lastChild!.textContent !== s) e.lastChild!.textContent = s; e.dataset.tone = tone;
      // On a narrow screen, keep the words inside the picture.
      const b = e.lastChild as HTMLElement, x = ((V.x + 1) / 2) * W, w = wide ? 0 : b.offsetWidth + 20; b.style.marginInline = wide ? "" : id === "temp" ? `0 ${Math.min(0, x - w)}px` : `${Math.min(0, W - x - w)}px 0`;
    }
  };
  return {
    render,
    /** Turn the view with a drag; it stays within a comfortable range. */
    turn(dx: number, dy: number) { yawT = THREE.MathUtils.clamp(yawT - dx * 0.005, -0.75, 0.75); pitchT = THREE.MathUtils.clamp(pitchT + dy * 0.003, -0.18, 0.4); },
    recentre() { yawT = pitchT = 0; },
    size(w: number, h: number, ratio: number) {
      W = w; H = h; wide = w > 1000; renderer.setPixelRatio(ratio); renderer.setSize(w, h, false); camera.aspect = w / h;
      // On a wide page the text sits on the left, so the subject moves to the right half.
      if (wide) camera.setViewOffset(w, h, -w * 0.2, h * 0.03, w, h); else camera.clearViewOffset(); camera.updateProjectionMatrix();
    },
    dispose() {
      scene.traverse((o) => { const m = o as THREE.Mesh; m.geometry?.dispose(); for (const x of [m.material].flat()) if (x) { (x as THREE.MeshStandardMaterial).map?.dispose(); x.dispose(); } });
      env.dispose(); renderer.dispose();
    },
  };
}
export type PlantScene = ReturnType<typeof createScene>;
