// 3D preview for STL / 3MF / OBJ / PLY / GLB. three.js comes from the CDN in the
// import map (index.html); when it cannot load, app.js shows a message instead.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const LOADERS = {
  stl: async () => new (await import('three/addons/loaders/STLLoader.js')).STLLoader(),
  ply: async () => new (await import('three/addons/loaders/PLYLoader.js')).PLYLoader(),
  obj: async () => new (await import('three/addons/loaders/OBJLoader.js')).OBJLoader(),
  '3mf': async () => new (await import('three/addons/loaders/3MFLoader.js')).ThreeMFLoader(),
  glb: async () => new (await import('three/addons/loaders/GLTFLoader.js')).GLTFLoader(),
  gltf: async () => new (await import('three/addons/loaders/GLTFLoader.js')).GLTFLoader(),
};
export const SUPPORTED = Object.keys(LOADERS);

function css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || '#888'; }

async function parse(ext, source) {
  const loader = await LOADERS[ext]();
  let data;
  if (source instanceof Blob) data = ext === 'obj' ? await source.text() : await source.arrayBuffer();
  else {
    const r = await fetch(source);
    if (!r.ok) throw new Error(`download failed (${r.status})`);
    data = ext === 'obj' ? await r.text() : await r.arrayBuffer();
  }
  if (ext === 'obj' && typeof source === 'string') {   // colours of our model_colored.obj live in its .mtl
    try {
      const r = await fetch(source.replace(/\.obj(\?|$)/i, '.mtl$1'));
      if (r.ok) {
        const { MTLLoader } = await import('three/addons/loaders/MTLLoader.js');
        const mats = new MTLLoader().parse(await r.text(), '');
        mats.preload();
        loader.setMaterials(mats);
      }
    } catch { /* no materials: plain grey */ }
  }
  if (ext === 'glb' || ext === 'gltf') {
    return await new Promise((res, rej) => loader.parse(data, '', g => res(g.scene), rej));
  }
  const out = loader.parse(data);
  if (out.isBufferGeometry) {
    if (!out.attributes.normal) out.computeVertexNormals();
    const mat = new THREE.MeshStandardMaterial({ color: 0xd8d4cc, roughness: .65, metalness: .05,
      vertexColors: !!out.attributes.color });
    return new THREE.Mesh(out, mat);
  }
  return out;
}

/** Show a model in `el`. `source` is a URL or a File/Blob. Returns {dispose()}. */
export async function mount(el, source, ext, opts = {}) {
  ext = ext.toLowerCase();
  el.classList.add('viewer');
  el.replaceChildren();
  const msg = document.createElement('div');
  msg.className = 'msg';
  msg.textContent = 'Loading 3D model…';
  el.append(msg);
  if (!LOADERS[ext]) { msg.textContent = `.${ext} files cannot be previewed in the browser`; return { dispose() {} }; }

  let obj;
  try { obj = await parse(ext, source); }
  catch (e) { msg.textContent = `Could not load the model: ${e.message || e}`; return { dispose() {} }; }
  msg.remove();

  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  el.append(renderer.domElement);
  const scene = new THREE.Scene();
  scene.add(new THREE.HemisphereLight(0xffffff, 0x555555, 1.6));
  const sun = new THREE.DirectionalLight(0xffffff, 1.6); sun.position.set(1, 2, 1.4); scene.add(sun);
  const back = new THREE.DirectionalLight(0xffffff, .6); back.position.set(-1.5, .8, -1); scene.add(back);

  // PrintForge meshes are Z-up (mm); three.js is Y-up. GLB/GLTF are already Y-up.
  const pivot = new THREE.Group();
  if (ext !== 'glb' && ext !== 'gltf') obj.rotation.x = -Math.PI / 2;
  pivot.add(obj);
  scene.add(pivot);
  pivot.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(pivot);
  const size = box.getSize(new THREE.Vector3());
  const c = box.getCenter(new THREE.Vector3());
  pivot.position.set(-c.x, -box.min.y, -c.z);

  const bed = opts.bed || 256;
  const grid = new THREE.GridHelper(bed, bed / 16, css('--muted'), css('--line'));
  grid.material.transparent = true; grid.material.opacity = .6;
  scene.add(grid);

  let tris = 0;
  obj.traverse(o => { if (o.isMesh) tris += (o.geometry.index ? o.geometry.index.count : o.geometry.attributes.position.count) / 3; });

  const camera = new THREE.PerspectiveCamera(38, 1, .1, 20000);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  function fit() {
    const m = Math.max(size.x, size.y, size.z, 10);
    camera.position.set(m * 1.3, m * 1.05, m * 1.6);
    controls.target.set(0, size.y / 2, 0);
    camera.near = m / 100; camera.far = m * 100; camera.updateProjectionMatrix();
    controls.update();
  }
  fit();

  const ov = document.createElement('div');
  ov.className = 'ov';
  const unit = ext === 'glb' || ext === 'gltf' ? 'units' : 'mm';
  // displayed in the model's own axes: X, Y (depth), Z (height)
  ov.textContent = `${size.x.toFixed(1)} × ${size.z.toFixed(1)} × ${size.y.toFixed(1)} ${unit} · ${Math.round(tris).toLocaleString()} triangles`;
  el.append(ov);
  const vb = document.createElement('div');
  vb.className = 'vb';
  const mk = (label, fn) => { const b = document.createElement('button'); b.className = 'small'; b.textContent = label; b.onclick = fn; vb.append(b); };
  mk('Reset', fit);
  let wire = false;
  mk('Wireframe', () => { wire = !wire; obj.traverse(o => { if (o.isMesh) [].concat(o.material).forEach(m => { m.wireframe = wire; }); }); });
  mk('Grid', () => { grid.visible = !grid.visible; });
  el.append(vb);

  function resize() {
    const w = el.clientWidth || 400, h = el.clientHeight || 300;
    renderer.setSize(w, h, false);
    renderer.domElement.style.width = w + 'px'; renderer.domElement.style.height = h + 'px';
    camera.aspect = w / h; camera.updateProjectionMatrix();
  }
  const ro = new ResizeObserver(resize); ro.observe(el); resize();
  let raf = 0, alive = true;
  (function loop() { if (!alive) return; controls.update(); renderer.render(scene, camera); raf = requestAnimationFrame(loop); })();

  return {
    dispose() {
      if (!alive) return;
      alive = false; cancelAnimationFrame(raf); ro.disconnect(); controls.dispose();
      obj.traverse(o => { if (o.isMesh) { o.geometry.dispose(); [].concat(o.material).forEach(m => m.dispose()); } });
      renderer.dispose(); renderer.domElement.remove();
    },
  };
}
