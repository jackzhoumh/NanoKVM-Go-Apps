import * as THREE from './three.module.js';

// Only the checked-in, uncompressed geometry emitted by pet_models.py is
// supported. No external URI, extension, animation script or user-supplied URL.
export async function load(kind, signal) {
  if (!/^[a-z]{1,12}$/.test(kind)) throw Error('species');
  const response = await fetch('/models/' + kind + '.glb', {
    signal, redirect: 'error', credentials: 'same-origin',
  });
  if (!response.ok) throw Error('model');
  const bytes = await response.arrayBuffer();
  const view = new DataView(bytes);
  const u32 = at => view.getUint32(at, true);
  if (bytes.byteLength > 1048576 || u32(0) !== 0x46546c67 || u32(4) !== 2 ||
      u32(8) !== bytes.byteLength || u32(16) !== 0x4e4f534a) throw Error('GLB');
  const length = u32(12), offset = 28 + length;
  if (u32(offset - 4) !== 0x004e4942 || offset + u32(offset - 8) !== bytes.byteLength) {
    throw Error('model size');
  }
  const doc = JSON.parse(new TextDecoder('utf-8', {fatal:true})
    .decode(new Uint8Array(bytes, 20, length)));
  if (doc.asset.version !== '2.0' || doc.buffers.length !== 1 ||
      doc.buffers[0].uri || doc.images || doc.extensionsRequired ||
      doc.nodes.length > 64 || doc.meshes.length > 32) throw Error('model limits');
  const root = doc.scenes[doc.scene].nodes[0];
  if (doc.nodes[root].extras.species !== kind) throw Error('wrong species');
  function attribute(i, indices = false) {
    const a = doc.accessors[i], b = doc.bufferViews[a.bufferView];
    const type = indices ? Uint16Array : Float32Array;
    const size = indices ? 1 : 3;
    if (a.type !== (indices ? 'SCALAR' : 'VEC3') || a.sparse || b.byteStride ||
        b.buffer !== 0 || a.componentType !== (indices ? 5123 : 5126) ||
        !Number.isInteger(a.count) || a.count < 1 || a.count > 32768 ||
        (a.byteOffset || 0) + a.count * size * type.BYTES_PER_ELEMENT > b.byteLength) {
      throw Error('geometry layout');
    }
    const start = offset + (a.byteOffset || 0) + (b.byteOffset || 0);
    return new THREE.BufferAttribute(new type(bytes, start, size * a.count), size);
  }
  const geometry = doc.meshes.map(mesh => {
    const part = mesh.primitives[0], result = new THREE.BufferGeometry();
    result.setAttribute('position', attribute(part.attributes.POSITION));
    result.setAttribute('normal', attribute(part.attributes.NORMAL));
    result.setIndex(attribute(part.indices, true));
    return result;
  });
  return {geometry, nodes:doc.nodes, root};
}

function makePet(model, scarf, outfit, finish) {
  const {geometry, nodes, root} = model;
  const paints = new Map(), arms = [], feet = [], eyes = [];
  const channels = {arms, feet, eyes};
  const all = nodes.map(node => {
    let part;
    if (node.mesh === undefined) part = new THREE.Group();
    else {
      const {tint, channel} = node.extras;
      const color = tint === 'scarf' ? scarf : '#' + tint;
      if (!paints.has(color)) {
        const surface = finish && tint === 'scarf'
          ? {roughness:finish.roughness/100, metalness:finish.metalness/100}
          : {roughness:.76};
        paints.set(color, new THREE.MeshStandardMaterial({color, ...surface}));
      }
      part = new THREE.Mesh(geometry[node.mesh], paints.get(color));
      if (channel !== 'fixed') channels[channel].push(part);
    }
    if (node.translation) part.position.fromArray(node.translation);
    if (node.scale) part.scale.fromArray(node.scale);
    if (node.rotation) part.quaternion.fromArray(node.rotation);
    part.name = node.name;
    return part;
  });
  nodes.forEach((node, i) => {
    for (const child of node.children || []) all[i].add(all[child]);
  });
  const group = all[root], face = all.find(item => item.name === 'head');
  const accessories = [];
  if (outfit) {
    const gold = new THREE.MeshStandardMaterial({color:0xf4ae32, metalness:.45});
    paints.set('gold',gold);
    function piece(shape, material, x, y, z) {
      const part = new THREE.Mesh(shape,material);
      part.position.set(x,y,z);
      accessories.push(shape);
      group.add(part);
      return part;
    }
    if (outfit==='crown') {
      piece(new THREE.CylinderGeometry(.39,.34,.13,16),gold,0,1.79,.08);
      for (let i=0;i<6;i++) {
        const t = i*Math.PI/3;
        piece(new THREE.ConeGeometry(.125,.25,6),gold,.32*Math.cos(t),1.96,.08+.32*Math.sin(t));
      }
    } else if (outfit==='bow') {
      const silk = new THREE.MeshStandardMaterial({color:0xc74167,roughness:.6});
      paints.set('silk',silk);
      for (const s of [-1,1]) {
        piece(new THREE.ConeGeometry(.18,.29,12),silk,s*.16,.12,.79).rotation.z=s*Math.PI/2;
      }
      piece(new THREE.SphereGeometry(.1,12,8),gold,0,.12,.81);
    }
  }
  for (const eye of eyes) eye.userData.height = eye.scale.y;
  for (const arm of arms) arm.userData.rest = arm.rotation.z;
  return {group, face, eyes, arms, feet, aquatic:nodes[root].extras.aquatic, release() {
    for (const mesh of geometry) mesh.dispose();
    for (const shape of accessories) shape.dispose();
    for (const material of paints.values()) material.dispose();
  }};
}

export function mount(canvas, kind, scarf, motion, failed, pose, stage, model, outfit, finish) {
  const gl = canvas.getContext('webgl2',{alpha:true,antialias:true});
  if (!gl) throw Error('WebGL 2');
  const renderer = new THREE.WebGLRenderer({canvas,context:gl,alpha:true,antialias:true});
  renderer.setSize(360,360,false);
  const scene = new THREE.Scene();
  const camera = new THREE.OrthographicCamera(-1.72,1.72,1.72,-1.72,.1,30);
  camera.position.set(0,.42,6);
  camera.lookAt(0,.04,0);
  scene.add(new THREE.HemisphereLight(0xfffefe,0xffebdc,2.05));
  const key = new THREE.DirectionalLight(0xfff9eb,2);
  key.position.set(-3,5,4);
  scene.add(key);
  const pet = makePet(model,scarf,outfit,finish);
  scene.add(pet.group);
  let yaw = -.28, drag, last = -1, frame, disposed = false;
  let previous, changed = 0;
  const animate = motion && !matchMedia('(prefers-reduced-motion: reduce)').matches;
  function draw(t) {
    if (disposed) return;
    const seconds = animate ? t / 1000 : 0;
    const [name, period] = pose;
    const mix = previous && animate ? Math.min(1, Math.max(0, (t-changed)/220)) : 1;
    if (mix === 1) previous = null;
    const channel = i => previous ? previous[i]+(pose[i]-previous[i])*mix : pose[i];
    const forward=channel(2), lift=channel(3), roll=channel(4), pitch=channel(5);
    const turn=channel(6), limb=channel(7), lid=channel(8);
    const phase=seconds*6283.185/period;
    const swing=Math.sin(phase), reach=(1-Math.cos(phase))*.5;
    const rad=Math.PI/180;
    const scale=({'蛋':.57,'幼年':.81,'少年':.9,'成年':1,'老年':.94})[stage]||.93;
    pet.group.scale.setScalar(scale*(name==='靠近'?1+.1*reach:1));
    pet.group.rotation.y = yaw+(name==='转身'?phase:0);
    pet.group.rotation.z=rad*roll*swing;
    pet.face.rotation.x=rad*pitch*reach;
    pet.face.rotation.y=rad*turn*swing;
    pet.face.rotation.z=rad*roll*.42*reach;
    pet.group.position.x=forward*.013*swing;
    pet.group.position.y=lift*.019*reach;
    if(pet.aquatic)pet.group.rotation.y+=.19*Math.sin(phase*2);
    const walking=['快跑','慢行','追逐','退让'].includes(name);
    for(const arm of pet.arms) {
      const side=Math.sign(arm.position.x);
      const beat=kind==='parrot'?Math.sin(phase*2):swing;
      arm.rotation.z=arm.userData.rest+side*rad*limb*(walking?beat:reach);
      arm.rotation.x=rad*limb*(walking?side*beat:reach)*.65;
    }
    for(const foot of pet.feet) {
      const side=Math.sign(foot.position.x);
      foot.position.y=-1+(walking?.14*Math.max(0,side*swing):.03*reach);
      foot.position.z=.28+(walking?.2*side*swing:0);
    }
    for(const eye of pet.eyes) {
      const close=name==='熟睡'?.96:lid/100*reach;
      eye.scale.y=eye.userData.height*(seconds%4.2>4.03?.14:1-close);
    }
    renderer.render(scene,camera);
  }
  function step(now) {
    if (disposed) return;
    if (now-last > 50) { draw(now); last = now; }
    frame = requestAnimationFrame(step);
  }
  canvas.onpointerdown = e => {
    drag = e.clientX;
    canvas.setPointerCapture(e.pointerId);
  };
  canvas.onpointermove = e => {
    if (drag == null) return;
    yaw += (e.clientX-drag)*.017;
    drag = e.clientX;
    draw(performance.now());
  };
  canvas.onlostpointercapture = () => { drag = null; };
  canvas.onkeydown = e => {
    if (['ArrowLeft','ArrowRight'].includes(e.key)) {
      e.preventDefault();
      yaw += e.key === 'ArrowLeft' ? -.24 : .24;
      draw(performance.now());
    }
  };
  canvas.addEventListener('webglcontextlost',failed);
  draw(0);
  if (animate) frame = requestAnimationFrame(step);
  const dispose = () => {
    disposed = true;
    cancelAnimationFrame(frame);
    canvas.removeEventListener('webglcontextlost',failed);
    pet.release();
    renderer.dispose();
    renderer.forceContextLoss();
    canvas.remove();
  };
  dispose.changePose = next => {
    if (disposed || next[0] === pose[0]) return;
    previous = pose;
    pose = next;
    changed = performance.now();
    draw(changed);
  };
  return dispose;
}
