import * as THREE from './three.module.min.js';

// Original toy models built from a shared set of small meshes.
const coats = {
  fox: ['#ee702d','#fff1cf'], cat: ['#809bbe','#ebf7ff'],
  rabbit: ['#fff3ec','#ffc4ba'], dog: ['#f3b368','#964b30'],
  bear: ['#af7150','#ffe0b0'], parrot: ['#41b497','#ffd255'],
  fish: ['#ff9336','#ffeac0'], dolphin: ['#61b5dc','#ebfcff'],
  turtle: ['#85bc6b','#357665'], gecko: ['#b4d55e','#598739'],
  dragon: ['#ac85de','#ffcb71'], unicorn: ['#fff4ef','#ee94bc']
};

function makePet(kind, scarf) {
  const group = new THREE.Group();
  const face = new THREE.Group();
  group.add(face);
  const [coat, trim] = coats[kind];
  const cream = '#fff2df';
  const dark = '#392c35';
  const round = new THREE.SphereGeometry(1, 24, 16);
  const point = new THREE.ConeGeometry(1, 2, 16);
  const paints = new Map();
  function part(parent, color, at, scale, roll = 0, shape = round) {
    if (!paints.has(color)) {
      paints.set(color, new THREE.MeshStandardMaterial({color, roughness:.76}));
    }
    const mesh = new THREE.Mesh(shape, paints.get(color));
    mesh.position.set(...at);
    mesh.scale.set(...scale);
    mesh.rotation.z = roll;
    parent.add(mesh);
    return mesh;
  }
  const head = (...args) => part(face,...args);
  const body = (...args) => part(group,...args);
  const aquatic = ['fish','dolphin'].includes(kind);
  const tall = ['rabbit','unicorn','dragon'].includes(kind);
  face.position.y = tall ? .18 : .29;
  const eyes = [], arms = [], feet = [];
  if (aquatic) {
    face.position.y = 0;
    head(coat,[0,0,0],[.92,.8,.93]);
    head(trim,[0,-.37,.12],[.84,.47,.88]);
    head(kind === 'fish' ? '#e36238' : coat,[0,.81,-.17],[.08,.35,.39],0,point);
    for (const side of [-1,1]) {
      head(coat,[side*.26,.01,-1],[.24,.14,.58],side*.5);
      head(kind === 'fish' ? '#e36238' : coat,[side*.29,.04,-1.36],[.51,.11,.32]);
      arms.push(head(scarf,[side*.88,-.15,-.04],[.34,.09,.43],side*.54));
    }
    if (kind === 'dolphin') head(trim,[0,-.18,.84],[.31,.15,.43]);
    else head('#ed7039',[0,-.1,.92],[.16,.1,.09]);
  } else {
    body(coat,[0,-.52,0],[.67,.64,.55]);
    body(cream,[0,-.61,.23],[.47,.5,.37]);
    head(coat,[0,0,0],[.94,.78,.73]);
    if (kind === 'turtle') body(trim,[0,-.39,-.42],[.8,.74,.47]);
    if (kind === 'unicorn') {
      head('#f9bb44',[0,.93,.17],[.14,.46,.14],0,point);
      for(let i=0;i<5;i++) head(trim,[.21,.64-.19*i,-.62],[.32,.31,.31]);
      head(trim,[-.24,.6,.44],[.36,.15,.14],.36);
    }
    if (kind === 'fox' || kind === 'cat') {
      body(coat,[.69,-.55,-.34],[.24,.61,.24],-.7);
      body(trim,[.96,-.26,-.34],[.21,.25,.2],-.7);
    }
    for (const side of [-1,1]) {
      const x = side*.59;
      feet.push(body(kind === 'parrot' ? trim : cream,[side*.41,-1,.28],[.26,.17,.3]));
      arms.push(body(coat,[x,-.56,.3],[.17,.31,.18],side*.31));
      if (kind === 'bear') {
        head(coat,[x,.54,0],[.34,.34,.23]);
        head(trim,[x,.54,.11],[.23,.22,.17]);
      } else if (kind === 'rabbit' || kind === 'dog') {
        const flop = kind === 'dog';
        const y = flop ? .04 : .9;
        const ax = flop ? side*.91 : side*.43;
        head(flop ? trim : coat,[ax,y,.06],[.23,.53,.18],-side*.22);
        if(!flop) head(trim,[ax,y,.16],[.13,.4,.09],-side*.22);
      } else if (kind === 'parrot') {
        head(cream,[side*.39,.03,.54],[.38,.4,.18]);
        head(coat,[side*.14,.79,0],[.16,.31,.16],-side*.4);
        arms.push(body('#219783',[side*.68,-.55,.06],[.32,.38,.29],side*.5));
      } else if (kind === 'gecko') {
        head(coat,[x,.45,.14],[.35,.37,.35]);
        head(trim,[x*.55,.43,.52],[.11,.11,.09]);
      } else if (kind !== 'turtle') {
        const horn = kind === 'dragon';
        head(horn ? trim : coat,[x,.71,0],[.33,.49,.29],-side*.27,point);
        if (!horn) head('#f59b96',[x,.72,.14],[.2,.27,.17],-side*.27,point);
        if (horn) body('#825bb3',[side*.89,-.42,-.31],[.41,.15,.35],side*.8);
      }
      if (kind === 'fox' || kind === 'cat') {
        head(trim,[side*.34,-.31,.42],[.46,.3,.27],side*.22);
      }
    }
    if (kind === 'dog' || kind === 'bear' || kind === 'unicorn') {
      head(cream,[0,-.27,.61],[.38,.24,.21]);
    }
    if (kind === 'parrot') head('#ef7e32',[0,-.17,.76],[.17,.2,.14],Math.PI,point);
    else if (!['turtle','gecko'].includes(kind)) {
      head(dark,[0,-.18,.81],[.102,.069,.058]);
    }
    body(scarf,[0,-.39,.02],[.72,.16,.61]);
    body('#ffd16d',[0,-.47,.63],[.1,.1,.05]);
  }
  for (const side of [-1,1]) {
    const z = aquatic ? .84 : .69;
    const x = side*.36;
    eyes.push(head(dark,[x,.04,z],[.082,.118,.07]));
    eyes.push(head('#fffdf8',[x-.018,.09,z+.066],[.024,.024,.014]));
    head('#f49487',[side*.51,-.12,z-.064],[.117,.055,.046]);
  }
  for (const eye of eyes) eye.userData.height = eye.scale.y;
  for (const arm of arms) arm.userData.rest=arm.rotation.z;
  return {group, face, eyes, arms, feet, aquatic, release() {
    round.dispose();
    point.dispose();
    for (const material of paints.values()) material.dispose();
  }};
}

export function mount(canvas, kind, scarf, motion, failed, pose, stage) {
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
  const pet = makePet(kind,scarf);
  scene.add(pet.group);
  let yaw = -.28, drag, last = -1, frame, disposed = false;
  const animate = motion && !matchMedia('(prefers-reduced-motion: reduce)').matches;
  function draw(t) {
    if (disposed) return;
    const seconds = animate ? t / 1000 : 0;
    const [name,period,forward,lift,roll,pitch,turn,limb,lid] = pose;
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
  return () => {
    disposed = true;
    cancelAnimationFrame(frame);
    canvas.removeEventListener('webglcontextlost',failed);
    pet.release();
    renderer.dispose();
    renderer.forceContextLoss();
    canvas.remove();
  };
}
