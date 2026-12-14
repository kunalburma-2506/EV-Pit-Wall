"""car3d.py - a spinning 3D model of the car, drawn with three.js.

The car shapes come from Kenney's free "Car Kit" (CC0 licence, kenney.nl), saved in
static/models/. The body is repainted racing red, and a battery gauge on top of the
view shows the starting charge.
three.js is loaded from a CDN, so this view needs internet; without it a short
message is shown instead and the rest of the app still works.
"""
import os

import streamlit as st

CDN = "https://cdn.jsdelivr.net/npm/three@0.170.0"
LIBS = {
    "three": CDN + "/+esm",
    "gltf": CDN + "/examples/jsm/loaders/GLTFLoader.js/+esm",
    "room": CDN + "/examples/jsm/environments/RoomEnvironment.js/+esm",
    # The real car models are compressed (meshopt) to load fast; this unpacks them.
    "meshopt": CDN + "/examples/jsm/libs/meshopt_decoder.module.js/+esm",
}

# The body colour of each Kenney model (a hue on the colour wheel, 0-360).
# Pixels of that colour are repainted racing red. None = already red.
BODY_HUE = {"hatchback-sports": 150, "suv": 150, "suv-luxury": 40, "sedan-sports": None}

HTML = """
<div class="car3d" role="img">
  <canvas></canvas>
  <div class="hud">
    <div class="hud-label">BATTERY</div>
    <div class="hud-value"></div>
    <div class="cells"></div>
  </div>
  <p class="msg">Loading 3D car...</p>
  <p class="hint">Drag to turn the car</p>
</div>
"""

CSS = """
.car3d { position: relative; width: 100%; height: 300px; cursor: grab; touch-action: pan-y;
  font-family: var(--st-font); color: var(--st-text-color); }
.car3d canvas { width: 100%; height: 100%; display: block; }
.car3d .hud { position: absolute; left: 10px; top: 8px; padding: 6px 10px; border-left: 3px solid #5fa8e8;
  background: rgba(10, 31, 68, 0.75); }
.car3d .hud-label { font-size: 11px; letter-spacing: 0.15em; opacity: 0.7; }
.car3d .hud-value { font-size: 18px; font-weight: 700; }
.car3d .cells { display: flex; gap: 3px; margin-top: 4px; }
.car3d .cells span { width: 12px; height: 8px; background: #163a72; }
.car3d .msg { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center;
  margin: 0; opacity: 0.7; }
.car3d .hint { position: absolute; right: 8px; bottom: 4px; margin: 0; font-size: 12px; opacity: 0.5; }
"""

JS = """
const scenes = new WeakMap();

function batteryColor(soc) {
  if (soc > 0.5) return "#00d26a";
  if (soc > 0.2) return "#ffd400";
  return "#e10600";
}

// Repaint the body colour of the shared colour-palette texture to glacier blue (#5FA8E8, hue 208).
function repaint(THREE, texture, hue) {
  if (hue === null || hue === undefined) return texture;
  const img = texture.image;
  const canvas = document.createElement("canvas");
  canvas.width = img.width; canvas.height = img.height;
  const ctx = canvas.getContext("2d");
  ctx.drawImage(img, 0, 0);
  const pixels = ctx.getImageData(0, 0, canvas.width, canvas.height);
  const d = pixels.data;
  const c = new THREE.Color();
  const hsl = {};
  for (let i = 0; i < d.length; i += 4) {
    c.setRGB(d[i] / 255, d[i + 1] / 255, d[i + 2] / 255);
    c.getHSL(hsl);
    const diff = Math.abs(hsl.h * 360 - hue);
    if (hsl.s > 0.25 && Math.min(diff, 360 - diff) < 28) {
      c.setHSL(0.578, Math.min(1, hsl.s + 0.1), Math.max(0.42, Math.min(0.62, hsl.l)));
      d[i] = c.r * 255; d[i + 1] = c.g * 255; d[i + 2] = c.b * 255;
    }
  }
  ctx.putImageData(pixels, 0, 0);
  const out = new THREE.CanvasTexture(canvas);
  out.flipY = texture.flipY;
  out.colorSpace = texture.colorSpace;
  out.magFilter = texture.magFilter;
  out.minFilter = texture.minFilter;
  return out;
}

async function setup(state) {
  const libs = state.data.libs;
  const [THREE, { GLTFLoader }, { RoomEnvironment }, { MeshoptDecoder }] = await Promise.all(
    [import(libs.three), import(libs.gltf), import(libs.room), import(libs.meshopt)]);
  state.THREE = THREE;
  state.loader = new GLTFLoader();
  state.loader.setMeshoptDecoder(MeshoptDecoder);
  const { root, canvas } = state;

  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  const scene = new THREE.Scene();
  // Soft studio reflections make the paint look glossy.
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
  pmrem.dispose();

  const camera = new THREE.PerspectiveCamera(32, 1, 0.1, 100);
  camera.position.set(5.6, 2.4, 5.6);
  camera.lookAt(0, 0.55, 0);

  const sun = new THREE.DirectionalLight(0xffffff, 2.2);
  sun.position.set(4, 7, 3);
  scene.add(sun);
  const redRim = new THREE.PointLight(0x5fa8e8, 30, 12);  // glacier-blue rim light
  redRim.position.set(-3, 2, -3);
  scene.add(redRim);

  // Pit-lane floor: dark disc, red grid, and a glow under the car in the battery colour.
  const floor = new THREE.Mesh(new THREE.CircleGeometry(3.4, 64),
    new THREE.MeshStandardMaterial({ color: 0x0a1f44, roughness: 0.35, metalness: 0.6 }));
  floor.rotation.x = -Math.PI / 2;
  scene.add(floor);
  const grid = new THREE.GridHelper(6.8, 17, 0x5fa8e8, 0x163a72);
  grid.position.y = 0.002;
  scene.add(grid);
  state.glow = new THREE.Mesh(new THREE.CircleGeometry(1.6, 48),
    new THREE.MeshBasicMaterial({ color: 0x00d26a, transparent: true, opacity: 0.18, depthWrite: false }));
  state.glow.rotation.x = -Math.PI / 2;
  state.glow.position.y = 0.004;
  state.glow.scale.set(1.5, 0.85, 1);
  scene.add(state.glow);

  state.turntable = new THREE.Group();
  scene.add(state.turntable);

  const resize = () => {
    const w = root.clientWidth || 300, h = root.clientHeight || 300;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    // Narrow box (phone, small window): widen the view so the whole car fits.
    camera.fov = camera.aspect < 1.4 ? 32 + (1.4 - camera.aspect) * 30 : 32;
    camera.updateProjectionMatrix();
  };
  state.observer = new ResizeObserver(resize);
  state.observer.observe(root);
  resize();

  // Drag to turn; slow automatic spin unless the user prefers reduced motion.
  const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let dragging = false, lastX = 0, angle = -0.7;
  root.onpointerdown = (e) => { dragging = true; lastX = e.clientX; root.setPointerCapture(e.pointerId); };
  root.onpointermove = (e) => { if (dragging) { angle += (e.clientX - lastX) * 0.01; lastX = e.clientX; } };
  root.onpointerup = () => { dragging = false; };

  const loop = () => {
    if (!dragging && !still) angle += 0.004;
    state.turntable.rotation.y = angle;
    if (!still) for (const w of state.wheels || []) w.rotation.x += 0.06;
    renderer.render(scene, camera);
    state.frame = requestAnimationFrame(loop);
  };
  loop();

  state.renderer = renderer;
  state.scene = scene;
}

async function loadCar(state) {
  const { THREE, loader } = state;
  const model = state.data.model_path;
  if (!model || state.shown === model) return;
  state.shown = model;
  state.msg.style.display = "flex";
  state.msg.textContent = "Loading 3D car...";
  const url = new URL(model, window.location.href).href;
  const gltf = await loader.loadAsync(url);
  if (state.shown !== model) return;  // the user picked another car meanwhile
  const real = !!state.data.real;

  const car = gltf.scene;
  const wheels = [];
  car.traverse((o) => {
    if (!real && o.name.startsWith("wheel")) wheels.push(o);
    if (o.isMesh && !real) {  // only the Kenney stand-ins get our paint; real models keep theirs
      const m = o.material;
      if (m.map) m.map = repaint(THREE, m.map, state.data.body_hue);
      m.metalness = 0.35;
      m.roughness = 0.32;
      m.envMapIntensity = 1.2;
      m.needsUpdate = true;
    }
  });
  // Scale the car to about 4 units long and stand it on the floor, centred.
  const box = new THREE.Box3().setFromObject(car);
  const size = box.getSize(new THREE.Vector3());
  const scale = 4 / Math.max(size.x, size.z);
  car.scale.setScalar(scale);
  const box2 = new THREE.Box3().setFromObject(car);
  const centre = box2.getCenter(new THREE.Vector3());
  car.position.set(-centre.x, -box2.min.y, -centre.z);

  state.turntable.clear();
  state.turntable.add(car);
  state.wheels = wheels;
  state.msg.style.display = "none";
}

function applyData(state) {
  const d = state.data;
  const soc = d.soc ?? 0.9;
  state.root.setAttribute("aria-label", d.label ?? "3D model of the car");
  const color = batteryColor(soc);
  state.hudValue.textContent = `${Math.round(soc * d.battery_kwh)} / ${d.battery_kwh} kWh`;
  const lit = Math.round(soc * 10);
  state.cells.innerHTML = "";
  for (let i = 0; i < 10; i++) {
    const cell = document.createElement("span");
    if (i < lit) cell.style.background = color;
    state.cells.appendChild(cell);
  }
  if (state.glow) state.glow.material.color.set(color);
  if (state.loader) loadCar(state).catch(() => { state.msg.textContent = "Could not load the 3D car."; });
}

export default function (component) {
  const { data, parentElement } = component;
  let state = scenes.get(parentElement);
  if (!state) {
    const root = parentElement.querySelector(".car3d");
    state = {
      root, canvas: root.querySelector("canvas"), msg: root.querySelector(".msg"),
      hudValue: root.querySelector(".hud-value"), cells: root.querySelector(".cells"),
      data: data || {},
    };
    scenes.set(parentElement, state);
    setup(state).then(() => applyData(state)).catch(() => {
      state.msg.textContent = "3D car needs internet (the details on the left still work).";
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


HERE = os.path.dirname(os.path.abspath(__file__))


def model_for(car):
    """(web path, is_real, credit, credit_url) of the 3D model to show for a car.

    A lookalike model in static/models/real/ wins; otherwise the Kenney stand-in."""
    real = car.get("real_model")
    if real and os.path.exists(os.path.join(HERE, "static", "models", "real", real + ".glb")):
        return f"app/static/models/real/{real}.glb", True, car.get("credit"), car.get("credit_url")
    return f"app/static/models/{car['model']}.glb", False, "Kenney Car Kit (CC0), stand-in shape", None


def car_3d(car_name, car, soc, *, key="car_3d"):
    """Show the 3D car. soc (0-1) sets the battery gauge and the glow under the car."""
    path, real, _, _ = model_for(car)
    label = (f"3D model of the {car_name}. Battery of {car['battery_kwh']} kWh, "
             f"starting {soc * 100:.0f}% charged.")
    data = {"model_path": path, "real": real, "body_hue": None if real else BODY_HUE.get(car["model"]),
            "battery_kwh": car["battery_kwh"], "soc": soc, "label": label, "libs": LIBS}
    return _CAR_3D(data=data, key=key, height=300)
