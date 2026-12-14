"""car3d.py - a spinning 3D "x-ray" model of the car, drawn with three.js.

The battery pack inside the car lights up to show the starting charge.
The car is built from simple shapes in code (no model file to download).
three.js is loaded from a CDN, so this view needs internet; without it a short
message is shown instead and the rest of the app still works.
"""
import streamlit as st

THREE_URL = "https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js"

HTML = """
<div class="car3d" role="img">
  <canvas></canvas>
  <p class="msg">Loading 3D car...</p>
  <p class="hint">Drag to turn the car</p>
</div>
"""

CSS = """
.car3d { position: relative; width: 100%; height: 300px; cursor: grab; touch-action: pan-y; }
.car3d canvas { width: 100%; height: 100%; display: block; }
.car3d .msg { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center;
  margin: 0; color: var(--st-text-color); opacity: 0.7; font-family: var(--st-font); }
.car3d .hint { position: absolute; right: 8px; bottom: 4px; margin: 0; font-size: 12px;
  color: var(--st-text-color); opacity: 0.5; font-family: var(--st-font); }
"""

JS = """
const scenes = new WeakMap();

function batteryColor(soc) {
  if (soc > 0.5) return 0x00d26a;
  if (soc > 0.2) return 0xffd400;
  return 0xe10600;
}

async function build(state, threeUrl) {
  const THREE = await import(threeUrl);
  const { root, canvas } = state;

  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(35, 1, 0.1, 100);
  camera.position.set(6.0, 2.6, 6.0);
  camera.lookAt(0, 0.85, 0);

  scene.add(new THREE.AmbientLight(0xffffff, 0.6));
  const sun = new THREE.DirectionalLight(0xffffff, 1.6);
  sun.position.set(4, 6, 3);
  scene.add(sun);
  const rim = new THREE.PointLight(0xe10600, 18, 12);
  rim.position.set(-3, 2, -3);
  scene.add(rim);

  const car = new THREE.Group();
  scene.add(car);
  state.car = car;

  // Body: a side profile of a compact hatchback, pushed out to the car's width.
  const profile = new THREE.Shape();
  [[-1.95, 0.3], [-2.0, 0.55], [-1.95, 0.95], [-1.75, 1.4], [0.25, 1.48], [0.95, 1.05],
   [1.9, 0.85], [2.0, 0.6], [1.95, 0.3]].forEach(([x, y], i) => i ? profile.lineTo(x, y) : profile.moveTo(x, y));
  profile.closePath();
  const bodyGeo = new THREE.ExtrudeGeometry(profile, { depth: 1.7, bevelEnabled: true, bevelSize: 0.06, bevelThickness: 0.06 });
  bodyGeo.translate(0, 0, -0.85);
  const body = new THREE.Mesh(bodyGeo, new THREE.MeshStandardMaterial({
    color: 0xe10600, metalness: 0.6, roughness: 0.3, transparent: true, opacity: 0.42, depthWrite: false }));
  car.add(body);
  car.add(new THREE.LineSegments(new THREE.EdgesGeometry(bodyGeo, 20),
    new THREE.LineBasicMaterial({ color: 0xff5a4f })));

  // Windows: a darker band along the cabin.
  const glass = new THREE.Shape();
  [[-1.6, 1.0], [-1.55, 1.33], [0.15, 1.4], [0.75, 1.05]].forEach(([x, y], i) => i ? glass.lineTo(x, y) : glass.moveTo(x, y));
  glass.closePath();
  const glassGeo = new THREE.ExtrudeGeometry(glass, { depth: 1.84, bevelEnabled: false });
  glassGeo.translate(0, 0, -0.92);
  car.add(new THREE.Mesh(glassGeo, new THREE.MeshStandardMaterial({
    color: 0x0a1a2a, metalness: 0.9, roughness: 0.1, transparent: true, opacity: 0.75 })));

  // Wheels: black tyres with red rims.
  const tyreMat = new THREE.MeshStandardMaterial({ color: 0x111111, roughness: 0.9 });
  const rimMat = new THREE.MeshStandardMaterial({ color: 0xcccccc, metalness: 0.8, roughness: 0.3 });
  for (const x of [-1.3, 1.3]) {
    for (const z of [-0.85, 0.85]) {
      const tyre = new THREE.Mesh(new THREE.CylinderGeometry(0.34, 0.34, 0.24, 32), tyreMat);
      tyre.rotation.x = Math.PI / 2;
      tyre.position.set(x, 0.34, z);
      const hub = new THREE.Mesh(new THREE.CylinderGeometry(0.2, 0.2, 0.26, 24), rimMat);
      hub.rotation.x = Math.PI / 2;
      hub.position.set(x, 0.34, z);
      car.add(tyre, hub);
    }
  }

  // Battery pack: 10 modules in the floor. Lit modules = charge.
  state.modules = [];
  for (let i = 0; i < 10; i++) {
    const mat = new THREE.MeshStandardMaterial({ color: 0x22252d, emissive: 0x000000, roughness: 0.5 });
    const mod = new THREE.Mesh(new THREE.BoxGeometry(0.22, 0.14, 1.3), mat);
    mod.position.set(-1.2 + i * 0.26, 0.4, 0);
    car.add(mod);
    state.modules.push(mat);
  }

  // Pit-lane floor grid.
  const grid = new THREE.GridHelper(8, 16, 0xe10600, 0x2c2c38);
  scene.add(grid);

  const resize = () => {
    const w = root.clientWidth || 300, h = root.clientHeight || 300;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    // Narrow box (phone, small window): widen the view so the whole car fits.
    camera.fov = camera.aspect < 1.4 ? 34 + (1.4 - camera.aspect) * 30 : 34;
    camera.updateProjectionMatrix();
  };
  state.observer = new ResizeObserver(resize);
  state.observer.observe(root);
  resize();

  // Drag to turn; slow automatic spin unless the user prefers reduced motion.
  const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let dragging = false, lastX = 0, angle = -0.6;
  root.onpointerdown = (e) => { dragging = true; lastX = e.clientX; root.setPointerCapture(e.pointerId); };
  root.onpointermove = (e) => { if (dragging) { angle += (e.clientX - lastX) * 0.01; lastX = e.clientX; } };
  root.onpointerup = () => { dragging = false; };

  const loop = () => {
    if (!dragging && !still) angle += 0.004;
    car.rotation.y = angle;
    renderer.render(scene, camera);
    state.frame = requestAnimationFrame(loop);
  };
  loop();

  state.renderer = renderer;
  state.scene = scene;
  state.msg.style.display = "none";
  applyData(state);
}

function applyData(state) {
  const soc = state.data.soc ?? 0.9;
  state.root.setAttribute("aria-label", state.data.label ?? "3D model of the car");
  if (!state.modules) return;
  // Bigger cars are longer / taller. Width grows a little with height.
  const length = state.data.length ?? 1, height = state.data.height ?? 1;
  state.car.scale.set(length, height, 0.5 + height / 2);
  const lit = Math.round(soc * 10);
  const color = batteryColor(soc);
  state.modules.forEach((mat, i) => {
    if (i < lit) { mat.color.setHex(color); mat.emissive.setHex(color); mat.emissiveIntensity = 0.8; }
    else { mat.color.setHex(0x22252d); mat.emissive.setHex(0x000000); }
  });
}

export default function (component) {
  const { data, parentElement } = component;
  let state = scenes.get(parentElement);
  if (!state) {
    state = {
      root: parentElement.querySelector(".car3d"),
      canvas: parentElement.querySelector("canvas"),
      msg: parentElement.querySelector(".msg"),
      data: data || {},
    };
    scenes.set(parentElement, state);
    build(state, data.three_url).catch(() => {
      state.msg.textContent = "3D car needs internet (the details on the right still work).";
    });
    state.cleanup = () => {
      cancelAnimationFrame(state.frame);
      if (state.observer) state.observer.disconnect();
      if (state.scene) state.scene.traverse((o) => { if (o.geometry) o.geometry.dispose(); if (o.material) o.material.dispose(); });
      if (state.renderer) state.renderer.dispose();
      scenes.delete(parentElement);
    };
  }
  state.data = data || {};
  applyData(state);
  return state.cleanup;
}
"""

_CAR_3D = st.components.v2.component("ev_pit_wall_car_3d", html=HTML, css=CSS, js=JS)


def car_3d(car_name, battery_kwh, soc, *, length=1.0, height=1.0, key="car_3d"):
    """Show the 3D car. soc (0-1) sets how many battery modules light up.

    length and height stretch the model (1.0 = the compact EV)."""
    label = (f"3D x-ray model of the {car_name}. Battery pack of {battery_kwh} kWh, "
             f"shown {soc * 100:.0f}% charged.")
    return _CAR_3D(data={"soc": soc, "length": length, "height": height, "label": label, "three_url": THREE_URL}, key=key, height=300)
