/** Draws supplied results only. The table service owns all scoring. */
const flat = document.querySelector('#flat');
const solid = document.querySelector('#solid');
const shapes = { 4: 3, 6: 4, 8: 4, 10: 5, 12: 6, 20: 6, 100: 8 };
const pips = [
  [],
  [4],
  [0, 8],
  [0, 4, 8],
  [0, 2, 6, 8],
  [0, 2, 4, 6, 8],
  [0, 2, 3, 5, 6, 8],
];
let epoch = 0;
let roller;
let timeout;
let focusFrame;

export function release() {
  epoch++;
  cancelAnimationFrame(focusFrame);
  clearTimeout(timeout);
  if (roller) roller.destroy();
  roller = null;
  solid.replaceChildren();
  solid.hidden = true;
  flat.hidden = false;
  d3.select(flat).selectAll('*').interrupt().remove();
}

function entries(record) {
  return record.groups.flatMap((g, i) =>
    g.dice.map((die) => ({
      ...die,
      sides: record.configSnapshot.groups[i].sides,
    }))
  );
}

function drawFace(node, die) {
  const face = d3.select(node);
  const count = shapes[die.sides] || 8;
  const ink = die.success === true ? '#167859' : '#10373a';
  const points = d3.range(count).map((i) => {
    const angle = (Math.PI * 2 * i) / count - Math.PI / 2;
    return [47 * Math.cos(angle), 47 * Math.sin(angle)];
  });
  if (die.sides === 6) {
    face
      .append('rect')
      .attr('x', -39)
      .attr('y', -35)
      .attr('width', 78)
      .attr('height', 78)
      .attr('rx', 15)
      .attr('fill', '#8eacac');
    face
      .append('rect')
      .attr('x', -39)
      .attr('y', -40)
      .attr('width', 78)
      .attr('height', 78)
      .attr('rx', 15)
      .attr('fill', 'url(#porcelain)');
    face
      .selectAll('circle')
      .data(pips[die.value])
      .join('circle')
      .attr('r', 5.6)
      .attr('fill', ink)
      .attr('cx', (d) => ((d % 3) - 1) * 20)
      .attr('cy', (d) => (Math.floor(d / 3) - 1) * 20);
  } else {
    face
      .append('polygon')
      .attr('points', points.join(' '))
      .attr('fill', 'url(#porcelain)')
      .attr('stroke', '#ecfbf4')
      .attr('stroke-width', 4)
      .attr('stroke-linejoin', 'round');
    const centerY = count === 3 ? 5 : 0;
    const inner = points.map(([x, y]) => [x * 0.64, y * 0.64 + centerY]);
    face
      .selectAll('path')
      .data(points)
      .join('path')
      .attr(
        'd',
        (d, i) => 'M' + d + 'L' + inner[i] + 'L' + inner[(i + 1) % count] + 'Z'
      )
      .attr('fill', '#447978')
      .attr('opacity', (_, i) => 0.08 + i * 0.024);
    face
      .append('text')
      .attr('text-anchor', 'middle')
      .attr('fill', ink)
      .attr('font-weight', 800)
      .attr('font-size', Math.min(28, 85 / String(die.value).length))
      .attr('y', centerY + 9)
      .text(die.value);
  }
  face.attr('opacity', die.kept ? 1 : 0.48);
  if (!die.kept) {
    face
      .append('path')
      .attr('d', 'M-35,35L35,-35')
      .attr('stroke', '#ffc36a')
      .attr('stroke-width', 4);
  }
  face
    .append('text')
    .attr('y', 65)
    .attr('text-anchor', 'middle')
    .attr('font-size', 15)
    .attr('fill', '#e8f9ef')
    .text(
      (die.sides === 'custom' ? '加权' : 'd' + die.sides) + ' · ' + die.value
    );
}

function draw2d(dice, animate) {
  const visible = dice.length > 12 ? dice.slice(0, 6) : dice;
  if (!visible.length) {
    flat.textContent = '选择骰组，开始投掷';
    return;
  }
  flat.replaceChildren();
  const columns = Math.min(
    6,
    Math.ceil(visible.length / (visible.length > 4 ? 2 : 1))
  );
  const svg = d3
    .select(flat)
    .append('svg')
    .attr(
      'viewBox',
      [0, 0, columns * 119, Math.ceil(visible.length / columns) * 134].join(' ')
    );
  const paint = svg
    .append('defs')
    .append('linearGradient')
    .attr('id', 'porcelain')
    .attr('x2', 0.45)
    .attr('y2', 1);
  paint.append('stop').attr('stop-color', '#fffef4');
  paint.append('stop').attr('offset', 1).attr('stop-color', '#cfe4dc');
  const groups = svg
    .selectAll('g')
    .data(visible)
    .join('g')
    .attr(
      'transform',
      (_, i) =>
        'translate(' +
        ((i % columns) * 119 + 59) +
        ',' +
        (Math.floor(i / columns) * 134 + 58) +
        ')'
    )
    .append('g');
  groups.each(function (d) {
    drawFace(this, d);
  });
  if (animate) {
    groups
      .transition()
      .duration(550)
      .delay((_, i) => i * 18)
      .ease(d3.easeCubicOut)
      .attrTween(
        'transform',
        (_, i) => (t) =>
          'translate(0,' +
          -18 * Math.sin(t * 3.14159) +
          ') rotate(' +
          (1 - t) * 240 * (i % 2 ? 1 : -1) +
          ') scale(' +
          (0.6 + 0.4 * t) +
          ')'
      );
  }
}

export function targets(record) {
  const data = entries(record);
  const bodies = data.reduce((n, d) => n + (d.sides === 100 ? 2 : 1), 0);
  if (bodies > 20 || data.some((d) => !shapes[d.sides])) return null;
  return data.map((d) => ({
    dice: 'd' + d.sides,
    rolled: d.value,
    diceColor: d.kept ? 0xf0e6bf : 0x709e98,
    backgroundColor: d.kept ? '#fff3ce' : '#94b5ad',
    textColor: '#143b3a',
  }));
}

export function agrees(config, result) {
  if (result.cancelled || result.variances.length) return false;
  const faces = result.results;
  let index = 0;
  for (const { dice, rolled } of config) {
    const size = dice === 'd100' ? 2 : 1;
    const batch = faces.slice(index, index + size);
    if (
      batch.length !== size ||
      batch.some(
        (d) => d.type !== dice || d.target !== rolled || d.visible !== d.value
      ) ||
      batch.reduce((n, d) => n + d.visible, 0) !== rolled
    )
      return false;
    index += size;
  }
  return index === faces.length;
}

// Frame the resting meshes using a separate camera. Simulation stays untouched.
async function focusTable(key) {
  const { Box3, Vector3 } = await import('three');
  if (key !== epoch) return;
  const { scene, camera, renderer, dice } = roller;
  const view = camera.clone();
  const bounds = new Box3();
  const pos = new Vector3();
  for (const die of dice) {
    const { min, max } = new Box3().setFromObject(die.mesh);
    for (const x of [min.x, max.x])
      for (const y of [min.y, max.y]) {
        for (const z of [min.z, max.z]) {
          bounds.expandByPoint(pos.set(x, y, z).project(camera));
        }
      }
  }
  const span = bounds.getSize(new Vector3());
  const center = bounds.getCenter(new Vector3());
  const zoom = Math.min(5, 1.54 / Math.max(span.x, span.y));
  if (!(zoom > 1.08)) return;
  const start = performance.now();
  function frame(now) {
    if (key !== epoch || !renderer.domElement.isConnected) return;
    const t = 1 - Math.pow(1 - Math.min(1, (now - start) / 360), 3);
    const size = 1 / (1 + (zoom - 1) * t);
    view.setViewOffset(
      1,
      1,
      (1 + center.x * t - size) / 2,
      (1 - center.y * t - size) / 2,
      size,
      size
    );
    renderer.render(scene, view);
    if (t < 1) focusFrame = requestAnimationFrame(frame);
  }
  focusFrame = requestAnimationFrame(frame);
}

export async function show(record, mode, animate, notice) {
  release();
  const key = epoch;
  const dice = record ? entries(record) : [];
  const simple = () => {
    draw2d(dice, animate);
    notice.textContent = dice.length > 12 ? '展示前 6 颗，全部结果见明细' : '';
  };
  if (!record || mode !== 'web3d' || !animate) {
    simple();
    return 'fallback';
  }
  const config = targets(record);
  let failure = 'resource';
  try {
    if (!config) throw Error('unsupported');
    flat.hidden = true;
    solid.hidden = false;
    notice.textContent = '正在演示落地轨迹…';
    const completed = await Promise.race([
      (async () => {
        const { DiceRoller } = await import('/open-dice-dnd.es.js');
        if (key !== epoch) return;
        failure = 'webgl';
        roller = new DiceRoller({
          container: solid,
          sounds: [],
          powerPreference: 'low-power',
        });
        roller.setPixelRatio(Math.min(devicePixelRatio, 1.5));
        failure = 'simulation';
        await roller.roll(config);
        if (key === epoch) return agrees(config, roller.getCurrentResults());
      })(),
      new Promise((_, reject) => {
        timeout = setTimeout(() => reject(Error('timeout')), 8500);
      }),
    ]);
    if (key !== epoch) return;
    clearTimeout(timeout);
    if (!completed) throw Error('variance');
    await focusTable(key);
    if (key !== epoch) return;
    notice.textContent = '3D 物理演示 · 点数由设备生成';
    return 'matched';
  } catch (e) {
    if (key !== epoch) return;
    release();
    simple();
    const reason = ['unsupported', 'timeout', 'variance'].includes(e?.message)
      ? e.message : failure;
    const messages = {
      unsupported: '骰型或数量不支持',
      timeout: '3D 演示超时',
      resource: '3D 资源加载失败',
      webgl: 'WebGL 初始化失败',
      simulation: '3D 模拟未完成',
      variance: '可见面偏差，已按设备点数显示',
    };
    notice.textContent = messages[reason] + '，已使用 2D';
    return reason === 'variance' ? 'variance' : 'fallback';
  }
}

/** Start a single physics scene and reuse it when adding batches. */
export async function openTable() {
  release();
  const key = epoch;
  const { DiceRoller } = await import('/open-dice-dnd.es.js');
  if (key !== epoch) throw Error('骰局已取消');
  flat.hidden = true;
  solid.hidden = false;
  roller = new DiceRoller({
    container: solid,
    sounds: [],
    powerPreference: 'low-power',
  });
  roller.setPixelRatio(Math.min(devicePixelRatio, 1.5));
  return roller;
}

/** Read all visible faces after every collision, including older dice. */
export async function settleBatch(scene, table, addition, source) {
  if (
    !['icepool', 'physicalLanding'].includes(source) ||
    scene.isRolling() ||
    !addition.length
  )
    throw Error('invalid transition');
  const natural = source === 'physicalLanding';
  const items = [...table, ...addition];
  const input = items.map(({ sides, rolled }) => {
    if (!Number.isInteger(sides) || !shapes[sides]) throw Error('invalid die');
    if (
      natural
        ? rolled !== undefined
        : !Number.isInteger(rolled) || rolled < 1 || rolled > sides
    )
      throw Error('invalid target');
    return natural ? { dice: 'd' + sides } : { dice: 'd' + sides, rolled };
  });
  if (items.reduce((n, d) => n + (d.sides === 100 ? 2 : 1), 0) > 20)
    throw Error('limit');
  let handle;
  try {
    const completion = table.length
      ? scene.addDice(input.slice(table.length))
      : scene.roll(input);
    const result = await Promise.race([
      completion,
      new Promise((_, reject) => {
        handle = setTimeout(() => reject(Error('timeout')), 10000);
      }),
    ]);
    if (result?.cancelled || scene.isRolling()) throw Error('cancelled');
    const current = scene.getCurrentResults();
    let k = 0;
    const faces = items.map(({ sides }) => {
      const read = () => {
        const face = current.results[k++];
        if (face?.type !== 'd' + sides || !Number.isInteger(face.visible))
          throw Error('missing');
        return face.visible;
      };
      let value = read();
      if (sides === 100) {
        const tens = read();
        if (value < 0 || value > 9 || tens < 0 || tens > 100 || tens % 10)
          throw Error('percentile');
        value = (value + tens) % 100 || 100;
      }
      if (value < 1 || value > sides) throw Error('range');
      return value;
    });
    if (k !== current.results.length) throw Error('invalid table');
    return { faces, variances: current.variances };
  } finally {
    clearTimeout(handle);
  }
}
