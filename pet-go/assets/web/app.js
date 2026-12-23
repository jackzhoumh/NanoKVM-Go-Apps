'use strict';

// The browser only submits intentions. No client clock advances a pet.
const $ = id => document.getElementById(id);
const tabs = {home:'家园', care:'照料', games:'娱乐', growth:'成长',
  items:'物品', chat:'陪伴'};
const pages = {...tabs, adopt:'领养伙伴', rules:'行为开关', memory:'长期记忆',
  connection:'对话服务', round:'小游戏'};
const hues = ['#04796b','#f59a3a','#407cca','#db6691','#8c5dbb'];
const places = ['草地','湖畔','黄昏'];
const groups = {manual:'手动操作', auto:'自主行为', needs:'需求计时'};
const autoNames = {wander:'游走', nap:'打盹', greet:'招呼'};
let state, catalog, socket, reconnect, gameTimer;
let view = 'home', chosen = 'fox', ruleGroup = 'manual', ruleScope = 'pet';
let epoch = 0, reading = false, again = false, busy = false, appStopped = false, savingRuntime = false;
let memory = null, difficulty = 'normal';
let modelKey = '', disposeModel, modelLoad, three = false, baked = false;
let poseOverride = null;
let storageStarted = false;
let drawer, runtimeSection, webPortHost, storageHost, checksHost, featuresHost, maintenanceHost;

const alertBanner = window.uiShell.createAlertBanner(() => openSettings('storage'));
$('alertHost').append(alertBanner.el);

function initSettingsDrawer() {
  drawer = window.uiShell.createSettingsDrawer({
    appName: 'Pet',
    onQuit: () => requestQuit(),
    onTabChange(group) {
      if (group === 'web' && state) {
        window.webPortEditor?.(state.webAccess, api, webPortHost);
      }
      if (group === 'storage' || group === 'startup') {
        window.storageView?.refresh?.();
      }
      if (group === 'features' || group === 'maintenance') {
        updateDrawer();
      }
    },
  });

  runtimeSection = window.uiShell.createRuntimeSection({
    exitRuleText:
      '关闭后台运行后，无触屏且最后网页离开 30 秒后停服，停服后请从设备触屏重新打开 Pet。',
    onToggle: (field, nextVal, meta) => {
      if (!state || savingRuntime || appStopped) return;
      window.uiShell.confirm({
        ...meta,
        confirmText: '确认保存',
        onConfirm: async () => {
          savingRuntime = true;
          updateDrawer();
          try {
            await api('runtime', {
              field,
              enabled: nextVal,
              requestId: requestId(),
              runRevision: state.runRevision,
            });
            await refresh(true);
            alertUser('运行设置已保存');
          } finally {
            savingRuntime = false;
            updateDrawer();
          }
        },
      }).then(ok => {
        if (!ok) updateDrawer();
      });
    },
  });
  drawer.panels.runtime.append(runtimeSection.el);

  const webCard = element('div', null, 'ui-drawer-card');
  webCard.append(
    element('h3', '访问与端口'),
    element('p', '当前访问地址：' + location.origin),
  );
  webPortHost = document.createElement('div');
  webPortHost.id = 'webPort';
  webCard.append(
    webPortHost,
    element('p', '使用 NanoKVM 原厂账号鉴权，修改首选端口后于下次启动生效。'),
  );
  drawer.panels.web.append(webCard);

  storageHost = document.createElement('div');
  storageHost.id = 'storageBox';
  drawer.panels.storage.append(storageHost);

  checksHost = document.createElement('div');
  checksHost.id = 'startupBox';
  drawer.panels.startup.append(checksHost);

  featuresHost = element('div', null, 'ui-drawer-card');
  drawer.panels.features.append(featuresHost);

  maintenanceHost = element('div', null, 'ui-drawer-card');
  drawer.panels.maintenance.append(maintenanceHost);
}

function updateDrawer() {
  if (!state || !drawer) return;
  window.webPortEditor?.(state.webAccess, api, webPortHost);
  runtimeSection.update({
    autoStartEnabled: state.autoStartEnabled,
    backgroundEnabled: state.backgroundEnabled,
    webClients: state.webClients,
    panelOpen: state.panelOpen,
    disabled: savingRuntime || appStopped,
  });
  const p = state.pets[state.current];
  const featNodes = [element('h3', '家园控制与直达入口')];
  if (p) {
    featNodes.push(
      toggle('家园休假', state.vacation, enabled => act('vacation', {enabled}), '暂停全部养成，结束当前对局'),
      toggle('暂停当前宠物', p.paused, enabled => act('pause', {enabled}), p.name),
      box('pet-shortcuts',
        button('行为开关', () => { drawer.close(); go('rules'); }),
        button('对话服务', () => { drawer.close(); go('connection'); }),
        button('长期记忆', () => { drawer.close(); go('memory'); }),
        button('装扮与场景', () => { drawer.close(); go('items'); }),
      ),
    );
  } else {
    featNodes.push(
      element('p', '领养伙伴后可在此管理行为开关、对话服务与家园休假。'),
      button('前往领养伙伴', () => { drawer.close(); go('adopt'); }, 'primary'),
    );
  }
  featuresHost.replaceChildren(...featNodes);

  maintenanceHost.replaceChildren(
    ...backupControls(),
    element('p', '卸载应用会保留家园存档；卸载、删除配置或离线恢复请在设备触屏「设置 → 应用维护」执行。'),
  );
}

function openSettings(group = 'runtime') {
  if (!drawer || appStopped) return;
  drawer.open(group);
  updateDrawer();
}

function enterStopped(detail = '') {
  if (appStopped) return;
  appStopped = true;
  epoch++;
  stopVoice();
  dropModel();
  clearTimeout(gameTimer);
  clearTimeout(reconnect);
  window.waitForLogin?.(false);
  if (socket) {
    socket.onclose = socket.onmessage = null;
    socket.close();
    socket = null;
  }
  if (storageStarted) {
    window.storageView?.stop?.();
    storageStarted = false;
  }
  for (const d of document.querySelectorAll('dialog[open]')) d.close();
  showStatus('已完全退出', false);
  window.uiShell.showStopped('Pet', detail);
}

async function requestQuit() {
  if (!state || appStopped) return;
  const activeTask = currentVoice
    ? '语音识别/播报进行中'
    : state.game?.id
      ? `小游戏「${state.game.name}」进行中`
      : state.companion?.grant
        ? '已授权外部对话服务'
        : '空闲';
  await window.uiShell.confirm({
    title: '确认完全退出 Pet',
    summary: '主动结束本次服务，跳过 30 秒等待和后台常驻规则。',
    impacts: [
      `当前任务：${activeTask}`,
      `在线网页：${state.webClients ?? 1} 个（所有网页将断开并停止自动重连）`,
      '保存家园状态和离开时间，撤销临时对话与语音授权，释放 3D 模型与语音资源。',
      '保留开机自启、后台偏好、宠物家园存档与历史记忆。',
    ],
    confirmText: '确认完全退出',
    danger: true,
    onConfirm: async () => {
      await api('quit', {
        confirm: true,
        serviceInstance: state.serviceInstance,
      });
      enterStopped();
    },
  });
}
function currentPose(p) {
  const pose=[...catalog.poses[poseOverride ?? p.pose ?? 0]];
  const [lift,speed]=catalog.movement[p.kind];
  pose[1]=Math.round(pose[1]*speed);
  pose[3]=Math.round(pose[3]*lift);
  return pose;
}

function dropModel() {
  modelLoad?.abort();
  modelLoad = null;
  modelKey = '';
  if (disposeModel) disposeModel();
  disposeModel = null;
  $('model')?.remove();
  $('poseFrames')?.remove();
  $('actors').hidden = false;
}

async function showFrames(p, key, pose, move) {
  const pending = modelLoad = new AbortController();
  modelKey = key;
  try {
    if (!window.DecompressionStream || !Object.hasOwn(catalog.species, p.kind)) {
      throw Error('unsupported');
    }
    const res = await fetch('/models/' + p.kind + '.frames', {
      signal: pending.signal, redirect:'error',
    });
    if (!res.ok) throw Error('frames');
    const text = await res.text();
    if (text.length > 2 * 1024 * 1024 || text.length % 2 ||
        !/^[0-9a-f]+$/.test(text) || !text.startsWith('50455431')) throw Error('bank');
    const read = (at, length) => {
      const target = new Uint8Array(length);
      for (let i=0; i<length; i++) {
        target[i] = parseInt(text.slice(2*(at+i), 2*(at+i+1)), 16);
      }
      return target;
    };
    const header = 4 + 385 * 4;
    const offsets = new DataView(read(4, header - 4).buffer);
    const frames = [];
    const first = (poseOverride ?? p.pose ?? 0) * 8;
    for (let n=first; n<first+8; n++) {
      if (pending.signal.aborted) return;
      const start = header + offsets.getUint32(n*4, true);
      const end = header + offsets.getUint32((n+1)*4, true);
      if (end <= start || end-start > 10000 || end*2 > text.length) throw Error('offset');
      const stream = new Blob([read(start, end-start)]).stream()
        .pipeThrough(new DecompressionStream('deflate'));
      const data = new Uint8Array(93+96*96);
      const reader = stream.getReader();
      let used = 0;
      try {
        for (;;) {
          const {value, done} = await reader.read();
          if (done) break;
          data.set(value, used);
          used += value.length;
        }
      } finally { await reader.cancel(); }
      if (used !== data.length) throw Error('size');
      const image = new ImageData(96, 96);
      for (let i=0; i<96*96; i++) {
        const index = data[93+i];
        if (index > 31) throw Error('color');
        if (!index) continue;
        image.data.set(data.subarray(3*index-3, 3*index), 4*i);
        image.data[4*i+3] = 255;
      }
      frames.push(image);
    }
    if (pending.signal.aborted || document.hidden) return;
    const canvas = element('canvas');
    canvas.id = 'poseFrames';
    canvas.width = canvas.height = 96;
    canvas.setAttribute('aria-label', '立体转帧 · ' + pose[0]);
    const ctx = canvas.getContext('2d');
    $('scene').append(canvas);
    let timer;
    const animate = move && !matchMedia('(prefers-reduced-motion: reduce)').matches;
    function draw() {
      const index = Math.floor(performance.now() * 8 / pose[1]) % 8;
      ctx.putImageData(frames[index], 0, 0);
      if (animate) timer = setTimeout(draw, Math.max(50, pose[1]/8));
    }
    draw();
    disposeModel = () => { clearTimeout(timer); canvas.remove(); };
  } catch {
    if (pending.signal.aborted) return;
    dropModel();
    baked = false;
    alertUser('转帧不可用，已切回二维家园。');
  }
}

function accent(p) {
  const finish = state?.theme?.materials?.[p.kind];
  return finish ? state.theme.palette[finish.accent] : hues[p.color];
}

async function showModel(p) {
  const move = !state.vacation && !p.paused && (p.policy?.auto.wander ?? true);
  const pose=currentPose(p);
  const outfit = state.decor?.outfits[state.current] || '';
  const finish = state.theme?.materials?.[p.kind];
  const key = [state.current, p.kind, accent(p), move, three ? 'live' : pose[0],
    p.activity?.stage, outfit, finish?.roughness, finish?.metalness].join('/');
  if ((three || baked) && key === modelKey) {
    if (three) disposeModel?.changePose?.(pose);
    return;
  }
  dropModel();
  if (baked && !three) return showFrames(p, key, pose, move);
  if (!three) return;
  modelKey = key;
  const canvas = element('canvas');
  canvas.id = 'model';
  canvas.tabIndex = 0;
  canvas.setAttribute('aria-label','立体主宠，拖动或按左右方向键旋转');
  $('scene').append(canvas);
  const fallback = () => {
    if (!canvas.isConnected) return;
    dropModel();
    three = false;
    baked = true;
    $('dimension').setAttribute('aria-pressed','false');
    alertUser('实时立体不可用，正在载入立体转帧。');
    showModel(p);
  };
  try {
    const pending = modelLoad = new AbortController();
    const module = await import('/model.js');
    if (!canvas.isConnected || document.hidden) return;
    const model = await module.load(p.kind, pending.signal);
    if (!canvas.isConnected || document.hidden || pending.signal.aborted) return;
    const active = state.pets[state.current] || p;
    disposeModel = module.mount(canvas, p.kind, accent(p), move, fallback,
      currentPose(active), p.activity?.stage, model, outfit, finish);
    $('actors').hidden = true;
  } catch { fallback(); }
}

function element(tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

function button(title, fn, cls = '', active) {
  const b = element('button', title, cls);
  b.type = 'button';
  if (active != null) b.setAttribute('aria-pressed', active);
  b.onclick = fn;
  return b;
}

function box(cls, ...children) {
  const node = element('div', null, cls);
  node.append(...children);
  return node;
}

function row(label, control, note = '') {
  const left = element('div');
  left.append(element('strong', label), element('small', note));
  return box('row', left, control);
}

function select(choices, selected, change, label) {
  const node = element('select');
  node.setAttribute('aria-label', label);
  for (const [value, text] of Object.entries(choices)) {
    node.add(new Option(text, value, false, String(selected) === value));
  }
  node.onchange = () => change(node.value);
  return node;
}

function field(label, node) {
  const wrap = element('label', label);
  wrap.append(node);
  return wrap;
}

function pixels(pack, rows) {
  const canvas = element('canvas');
  canvas.width = canvas.height = rows.length;
  const ctx = canvas.getContext('2d');
  rows.forEach((row, y) => Array.from(row).forEach((symbol, x) => {
    if (symbol === '.') return;
    ctx.fillStyle = pack.palette[parseInt(symbol, 16) - 1];
    ctx.fillRect(x, y, 1, 1);
  }));
  canvas.className = 'pixel-art';
  return canvas;
}

function sprite(p, animated = false) {
  const art = state?.theme?.actors[p.kind];
  if (art) {
    const canvas = pixels(state.theme, art);
    if (animated) canvas.classList.add('moving');
    canvas.setAttribute('aria-hidden', 'true');
    return canvas;
  }
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  const use = document.createElementNS(ns, 'use');
  svg.setAttribute('viewBox','0 0 160 160');
  svg.style.color = accent(p);
  if (animated) svg.classList.add('moving');
  use.setAttribute('href', '#' + p.kind);
  svg.setAttribute('aria-hidden','true');
  svg.append(use);
  return svg;
}

function explain(text) {
  return element('p', text, 'explain');
}

function showStatus(text, live = false) {
  $('status').textContent = text;
  $('status').classList.toggle('live', live);
}

function gate(text) {
  stopVoice();
  epoch++;
  dropModel();
  clearTimeout(gameTimer);
  clearTimeout(reconnect);
  if (socket) {
    socket.onclose = null;
    socket.close();
    socket = null;
  }
  window.storageView.stop();
  storageStarted = false;
  for (const d of document.querySelectorAll('dialog[open]')) d.close();
  state = catalog = memory = null;
  $('inside').hidden = $('options').hidden = true;
  for (const id of ['content','family','actors','name','notice','bubble','meters','alert']) {
    $(id).replaceChildren();
  }
  $('gate').hidden = false;
  $('hint').textContent = text;
  showStatus('未连接');
}

async function api(path, data) {
  const init = {cache:'no-store', signal:AbortSignal.timeout(20000)};
  if (data) {
    init.method = 'POST';
    init.headers = {'Content-Type':'application/json','X-Pet':'1'};
    init.body = JSON.stringify(data);
  }
  const response = await fetch('/api/v1/' + path, init);
  if (response.status === 401 || response.status === 403) {
    gate('请在同一浏览器登录原厂网页，再返回这里验证。');
    window.waitForLogin(true);
    throw Error('请重新登录');
  }
  const result = await response.json();
  if (!response.ok) throw Error(result.error || '请求未完成');
  return result;
}

function alertUser(text = '') {
  $('alert').textContent = text;
  $('alert').hidden = !text;
}

function target() {
  return {generation:state.generation, revision:state.revision, petId:state.current};
}

function requestId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)),
    byte => byte.toString(16).padStart(2,'0')).join('');
}

async function send(path, data, next) {
  if (busy || !state) return;
  const currentEpoch = epoch;
  busy = true;
  alertUser();
  try {
    const result = await api(path, data);
    if (epoch !== currentEpoch) return;
    if (next) view = next;
    if (path === 'storage/clear-logs') alertUser(window.storageView.cleared(result));
    if (path === 'memories') {
      if (state.current === data.petId && state.revision === data.revision) {
        memory = {items:result.items, revision:data.revision};
      }
    }
  } catch (error) {
    if (currentEpoch === epoch) alertUser(error.message || '请求未完成，请核对状态。');
  } finally {
    busy = false;
    if (currentEpoch === epoch) refresh(true);
  }
}

function act(op, args = {}, next) {
  send('command', {op, args, ...target(), requestId:requestId()}, next);
}

async function confirmAction(op, args, title, summary) {
  const snapshot = target();
  const accepted = await window.uiShell.confirm({title, summary, confirmText:'确认'});
  if (accepted) send('command', {
    op, args:{...args, confirm:true}, ...snapshot, requestId:requestId(),
  });
}

function go(page) {
  if (!state || busy || appStopped) return;
  if (page !== 'chat') stopVoice();
  poseOverride = null;
  view = page;
  memory = null;
  alertUser();
  render(true);
  if (page === 'round') refresh(true);
  if (innerWidth < 900 && page !== 'home') {
    $('heading').scrollIntoView({block:'nearest'});
  }
}

async function choose(uid) {
  if (uid === state.current) return;
  if (state.game.id) {
    const ok = await window.uiShell.confirm({
      title: '切换主宠',
      summary: '切换主宠会结束当前小游戏本局，继续切换吗？',
      confirmText: '确认切换',
    });
    if (!ok) return;
  }
  stopVoice();
  act('select', {target:uid}, 'home');
}

function habitat(p) {
  const focus = p || {name:catalog.species[chosen][1], kind:chosen, color:0};
  $('species').textContent = catalog.species[focus.kind][0] +
    (p ? ' · ' + (p.activity?.stage || '当前主宠') : ' · 等待领养');
  $('name').textContent = focus.name;
  $('coins').textContent = '✦ ' + state.coins + ' 星币';
  $('dimension').setAttribute('aria-pressed', three);
  $('dimension').onclick = () => {
    dropModel();
    if (baked) { baked = false; three = false; }
    else three = !three;
    habitat(p);
  };
  showModel(focus);
  $('scene').className = ['', 'lake', 'sunset'][state.scene];
  $('furniture')?.remove();
  $('outfit')?.remove();
  for (const [slot, item] of [['furniture',state.decor?.furniture],
                             ['outfit',state.decor?.outfits[state.current]]]) {
    if (!item) continue;
    const decoration = element('span', '', item);
    decoration.id = slot;
    decoration.setAttribute('role','img');
    decoration.setAttribute('aria-label',catalog.decor[item][0]);
    $('scene').append(decoration);
  }
  $('scenery')?.remove();
  if (state.theme) {
    const image = pixels(state.theme, state.theme.scenery);
    image.id = 'scenery';
    $('scene').append(image);
  }
  $('actors').replaceChildren();
  const all = Object.entries(state.pets);
  const friends = all.filter(([id]) => id !== state.current).slice(0, 2);
  const shown = [...friends, [state.current, focus]];
  for (const [i, [id, pet]] of shown.entries()) {
    const main = id === state.current;
    const actor = button('', () => main ? go(p ? 'growth' : 'adopt') : choose(id),
      'actor ' + (main ? 'big' : i ? 'right' : ''));
    actor.setAttribute('aria-label', (main ? '查看' : '切换到') + pet.name);
    actor.append(sprite(pet, !pet.paused && !state.vacation &&
      (pet.policy?.auto.wander ?? true)));
    $('actors').append(actor);
  }
  const caption=poseOverride===null?'':currentPose(focus)[0];
  const speech = state.speech.petId === state.current && state.speech.text;
  $('bubble').textContent = state.vacation ? '休假中' : focus.paused ? '暂停中' :
    caption || state.localPrompt || speech || (!p ? '一起回家吧！' : p.policy.auto.greet ? '今天一起玩吧！' : focus.name);
  $('family').replaceChildren();
  for (const [uid, pet] of all) {
    const b = button(pet.name, () => choose(uid), '', uid === state.current);
    b.prepend(sprite(pet));
    $('family').append(b);
  }
  if (all.length && all.length < 12) $('family').append(button('＋ 领养', () => go('adopt')));
  $('meters').replaceChildren();
  if (p?.state?.needs) {
    for (const [key, label] of Object.entries(catalog.needs)) {
      const v = p.state.needs[key];
      const meter = element('progress');
      meter.max = 100;
      meter.value = v;
      const tag = element('label', label);
      tag.prepend(element('span', Math.round(v)));
      tag.append(meter);
      $('meters').append(tag);
    }
  }
  const last = state.events[0];
  $('notice').textContent = last ?
    (last.source === 'touch' ? '触屏' : '网页') + ' · ' + last.note + ' · 修订 ' + last.revision :
    '在右侧或下方选择伙伴，触屏与网页共享同一个家园。';
  $('lifetime').textContent = (state.panelOpen ? '触屏已打开' : '触屏已退出') +
    ' · 在线网页 ' + state.webClients + ' · ' +
    (state.backgroundEnabled ? '后台运行已开启' : '最后网页离开 30 秒后停服，触屏可重新启动。');
}

function adopt() {
  const name = element('input');
  name.maxLength = 6;
  name.value = catalog.species[chosen][1];
  name.autocomplete = 'off';
  const grid = box('pets');
  for (const [kind, entry] of Object.entries(catalog.species)) {
    const b = button(entry[0], () => {
      chosen = kind;
      render();
    }, '', kind === chosen);
    b.prepend(sprite({kind, color:0}));
    grid.append(b);
  }
  return [grid, field('伙伴名字', name), button('带回家', async () => {
    if (state.game.id) {
      const ok = await window.uiShell.confirm({
        title: '领养伙伴',
        summary: '领养将结束当前小游戏本局，确定继续吗？',
        confirmText: '确认领养',
      });
      if (!ok) return;
    }
    act('adopt', {kind:chosen, name:name.value.trim()}, 'home');
  }, 'primary'), button('领养一枚蛋', async () => {
    const ok = await window.uiShell.confirm({
      title: '领养宠物蛋',
      summary: '开始 10 分钟孵化这枚伙伴蛋？',
      confirmText: '开始孵化',
    });
    if (ok) act('incubate', {kind:chosen, name:name.value.trim()}, 'home');
  })];
}

function toggle(label, enabled, fn, note) {
  const b = button(enabled ? '已开启' : '已关闭', () => fn(!enabled), '', enabled);
  return row(label, b, note);
}

function rulePanel(p) {
  const fields = p.policy[ruleGroup];
  const labels = {manual:catalog.actions, needs:catalog.needs, auto:autoNames}[ruleGroup];
  const result = [box('pair',
    select({pet:'当前宠物',home:'家园默认',batch:'批量设置'}, ruleScope, value => {
      ruleScope = value; render(true);
    }, '作用范围'),
    select(groups, ruleGroup, value => {
      ruleGroup = value; render(true);
    }, '行为分类'))];
  if (ruleScope === 'batch') {
    const chosen = new Set();
    for (const [id, pet] of Object.entries(state.pets)) {
      const check = element('input');
      check.type = 'checkbox';
      check.setAttribute('aria-label','选择'+pet.name);
      check.onchange = () => check.checked ? chosen.add(id) : chosen.delete(id);
      result.push(row(pet.name,check));
    }
    let field = Object.keys(fields)[0], enabled = null;
    result.push(select(labels, field, key => {field=key;}, '批量行为'),
      select({inherit:'恢复继承',on:'开',off:'关'}, 'inherit',
        v => {enabled=v==='inherit'?null:v==='on';}, '批量状态'),
      button('预览变更', () => {
        const targets = [...chosen], group = ruleGroup;
        if (!targets.length) return alertUser('请先选择伙伴。');
        const change = {scope:'pet',group,field,enabled};
        const diffs = targets.map(id => {
          const pet = state.pets[id];
          const before = pet.policy[group][field] ? '开' : '关';
          const after = (enabled ?? state.defaults[group][field]) ? '开' : '关';
          return pet.name+' '+before+' → '+after+(enabled===null?'（继承）':'（覆盖）');
        });
        confirmAction('batchPolicy', {targets,change}, '批量设置'+labels[field], diffs.join('、'));
      }));
    return result;
  }
  for (const key of Object.keys(fields)) {
    const local = p.overrides[ruleGroup]?.[key];
    const global = state.defaults[ruleGroup][key];
    const choices = {on:'开',off:'关'};
    if (ruleScope === 'pet') choices.inherit = '继承';
    const value = ruleScope === 'home' ? global : local;
    const choice = select(choices, value == null ? 'inherit' : value ? 'on' : 'off',
      value => act('policy', {group:ruleGroup, field:key, scope:ruleScope,
        enabled:value === 'inherit' ? null : value === 'on'}), labels[key]);
    result.push(row(labels[key], choice, '当前生效 · ' + (fields[key] ? '开' : '关') +
      (local == null ? ' · 继承' : ' · 单宠覆盖')));
  }
  return result;
}

function gamePanel() {
  const game = state.game;
  if (!game.id) return [explain('本局已结束。'), button('返回游戏列表', () => go('games'))];
  const grid = box('board');
  game.cells.forEach((value, cell) => {
    const b = button(value || '　', () => act('move', {id:game.id, step:game.step, cell}));
    b.disabled = !value || game.owner !== 'web';
    grid.append(b);
  });
  return [explain(game.note), grid, row('剩余 ' + game.seconds + ' 秒',
    game.owner==='web' ? button('结束本局', () => act('stopGame', {id:game.id}, 'games')) :
      button('接手本局', () => confirmAction('takeGame', {id:game.id,step:game.step},
        '接手本局', '保留当前进度和截止时间，触屏转为观看。')), '进度 ' + game.hits)];
}

function packControls() {
  const area = element('div');
  area.append(element('strong', '像素资源包'));
  const file = element('input');
  file.type = 'file';
  file.accept = '.json,application/json';
  file.setAttribute('aria-label', '选择像素资源包');
  const preview = element('div');
  file.onchange = async () => {
    preview.replaceChildren();
    const selected = file.files[0];
    if (!selected || selected.size > 16384) {
      alertUser('请选择不超过 16 KiB 的资源包');
      return;
    }
    const fixed = target();
    const ticket = epoch;
    try {
      const text = new TextDecoder('utf-8', {fatal:true})
        .decode(await selected.arrayBuffer());
      const data = await api('command', {op:'previewTheme', ...fixed, args:{text}});
      if (file.files[0] !== selected || ticket !== epoch || !file.isConnected) return;
      const pack = data.pack;
      preview.append(element('strong', pack.title + ' · ' + pack.license),
        pixels(pack, pack.scenery));
      for (const [kind, material] of Object.entries(pack.materials || {})) {
        preview.append(element('p', catalog.species[kind][0]+' · 配色 '+pack.palette[material.accent]+
          ' · 粗糙度 '+material.roughness+'% · 金属度 '+material.metalness+'%'));
      }
      for (const [kind, rows] of Object.entries(pack.actors)) {
        preview.append(element('span', catalog.species[kind][0]), pixels(pack, rows));
      }
      preview.append(button('应用资源包', async () => {
        const confirmed = await window.uiShell.confirm({
          title:'替换像素资源包',
          summary:'将家园像素主题切换为「' + pack.title + '」。已有主题会被替换，宠物及照料数据保留。',
          confirmText:'确认应用',
        });
        if (confirmed && ticket === epoch) {
          await send('command', {op:'applyTheme', ...fixed, requestId:requestId(),
            args:{text,ref:data.ref,confirm:true}});
        }
      }, 'primary'));
    } catch (e) { alertUser(e.message); }
  };
  area.append(explain('仅接受静态颜色和像素格。请核对资源许可，预览两分钟内有效。'),
    file, preview);
  if (state.theme) {
    area.append(button('恢复内置主题', async () => {
      const fixed = target();
      if (await window.uiShell.confirm({
        title:'恢复内置主题', summary:'移除当前像素包，保留伙伴和养成数据。', confirmText:'确认恢复',
      })) await send('command', {op:'removeTheme', ...fixed,
        requestId:requestId(), args:{confirm:true}});
    }));
  }
  return area;
}

function itemPanel(p) {
  const rows = [];
  for (const [key, [label, cost]] of Object.entries(catalog.shop)) {
    const b = button(cost + ' 星币购买', () => act('buy', {item:key}));
    b.disabled = state.coins < cost;
    rows.push(row(label + ' × ' + state.inventory[key], b));
  }
  const claim = button('领取 5 星币', () => act('claim'));
  claim.disabled = Math.floor(p.wins / 3) <= p.claimed;
  rows.push(row('三局挑战', claim, '完成 ' + (p.wins - 3 * p.claimed) + ' / 3 局'));
  rows.push(field('装扮色', select(catalog.colors, p.color,
    value => act('look',{color:Number(value)}), '装扮色')));
  rows.push(field('家园场景', select(places, state.scene,
    value => act('look',{scene:Number(value)}), '家园场景')));
  rows.push(element('h3','家具与服饰'));
  for (const [item,[title,slot,price]] of Object.entries(catalog.decor)) {
    const owned = state.decor?.owned.includes(item);
    const active = slot==='outfit' ? state.decor?.outfits[state.current] : state.decor?.furniture;
    const control = owned ? button(active===item?'收起':'使用', () => act('decorate',{item})) :
      button(price+' 星币购买', () => confirmAction('decorate',{item,price},
        '购买'+title, '花费 '+price+' 枚星币，购买后立即使用。'));
    control.disabled = !owned && state.coins < price;
    rows.push(row(title,control,slot==='outfit'?'当前伙伴佩戴':'全家共享'));
  }
  rows.push(packControls());
  return rows;
}

function connectionPanel() {
  const config = state.companion;
  if (config.grant) return [
    explain('本次已启用 ' + config.model + ' · ' + config.endpoint),
    button('断开并忘记服务凭据', () => send('companion', {args:{enabled:false}}), 'danger')];
  const endpoint = element('input');
  endpoint.placeholder = '填写完整 HTTPS 对话地址';
  endpoint.type = 'url';
  const model = element('input');
  const credential = element('input');
  credential.type = 'password';
  credential.autocomplete = 'off';
  const remember = element('input'), recall = element('input');
  const proactive = element('input'), journal = element('input');
  proactive.type = journal.type = remember.type = recall.type = 'checkbox';
  const allowed = state.pets[state.current]?.life.enabled ?? [];
  const choices = allowed.filter(key=>Object.hasOwn(catalog.actions,key)).map(key => {
    const input = element('input');
    input.type = 'checkbox';
    return {key, input};
  });
  return [
    explain('默认仅本地短句。可接自托管或云端兼容服务，地址以 /chat/completions 结尾。费用及留存由服务方决定。'),
    field('对话地址', endpoint), field('模型', model), field('服务凭据（可空）', credential),
    field('返回偏好后自动加密保存 ', remember),
    field('允许随消息发送最近三条记忆 ', recall),
    field('在场时允许模型主动陪伴（需先选本地模式）', proactive),
    field('日记模式每天加密保存一次本地活动摘要，占一个记忆名额', journal),
    explain('可选照料建议 · 先在照料计划启用。仅发送勾选的动作名，执行时共用库存、每日次数和 15 分钟间隔。'),
    ...choices.map(({key, input}) => field('允许建议并执行' + catalog.actions[key], input)),
    button('确认本次服务', async () => {
      const suggestions = choices.filter(c => c.input.checked).map(c => c.key);
      const address = endpoint.value.trim();
      const ok = await window.uiShell.confirm({
        title: '确认启用外部对话服务',
        summary: '向 ' + address + ' 发送消息、宠物物种' +
          (recall.checked ? '及最近三条记忆' : '') +
          (proactive.checked ? '。在场白天每 15 分钟最多自动发送一次本地提示，可能产生费用' : '') +
          (journal.checked ? '。加密保存当日活动摘要' : '') +
          (suggestions.length ? '。允许建议并执行' + suggestions.map(k => catalog.actions[k]).join('、') : '') +
          '。本次授权供两端使用，切换主宠或无人时失效。',
        confirmText: '确认授权',
      });
      if (!ok) return;
      send('companion', {...target(), args:{endpoint:address, model:model.value.trim(),
        credential:credential.value, remember:remember.checked, recall:recall.checked,
        proactive:proactive.checked, journal:journal.checked, suggestions, consent:true}}, 'chat');
      credential.value = '';
    }, 'primary')];
}

let currentVoice=null;
function stopVoice() {
  const turn=currentVoice;
  currentVoice=null;
  if(!turn)return;
  clearTimeout(turn.timer);
  if(turn.recorder?.state==='recording')turn.recorder.stop();
  turn.stream?.getTracks().forEach(track=>track.stop());
  turn.socket?.close();
  if(turn.audio)turn.audio.pause();
  if(turn.url)URL.revokeObjectURL(turn.url);
  turn.notice.textContent='已停止';
}

function voicePanel(input) {
  const region=element('details');
  region.append(element('summary','语音识别与播报'));
  const notice=element('p','仅本页授权，网页采音最长 10 秒，外置 USB 声卡限 6 秒。转写后请核对文字。');
  region.append(notice);
  const add=(direction,title)=>{
    const endpoint=element('input'),model=element('input'),key=element('input');
    endpoint.type='url';
    endpoint.placeholder=direction==='listen'?'/audio/transcriptions':'/audio/speech';
    key.type='password';key.autocomplete='off';
    const allow=element('input');
    allow.type='checkbox';
    const action=button(direction==='listen'?'按住说话':'播报最近回复',()=>{},'primary');
    const stop=button('停止',stopVoice);
    const card=button('授权触屏使用外置声卡',()=>begin(true));
    region.append(element('h3',title),field('HTTPS 地址',endpoint),field('模型',model),
      field('临时密钥',key),row('同意本次发送'+(direction==='listen'?'语音':'回复文字'),allow,
        '发送到上方指定服务，可能收费。原始录音不保存在设备上。'),box('pair',action,stop),card);
    const begin=async(useCard=false)=>{
      if(!allow.checked||!endpoint.value.trim()||!model.value.trim()) {
        notice.textContent='请填写服务并勾选本次授权。';return;
      }
      if(direction==='speak'&&!state.speech.text){notice.textContent='暂无回复';return;}
      if(!useCard&&direction==='listen'&&(!navigator.mediaDevices?.getUserMedia||
          !window.MediaRecorder?.isTypeSupported('audio/webm;codecs=opus'))) {
        notice.textContent='此浏览器不支持所需录音格式，请使用文字。';return;
      }
      stopVoice();
      const t=currentVoice={notice,seq:0,frames:[],target:target()};
      const fail=()=>{
        if(currentVoice!==t)return;
        stopVoice();
        notice.textContent='本次语音未完成，请检查授权和所选服务。仍可使用文字。';
      };
      const fields={...t.target,consent:true,card:useCard,direction,model:model.value.trim(),
        credential:key.value,endpoint:endpoint.value.trim()};
      if(direction==='speak')fields.text=state.speech.text;
      key.value='';allow.checked=false;
      t.timer=setTimeout(fail,30000);
      notice.textContent='正在核验本次语音授权…';
      try {
        const grant=await api('voice',fields);
        if(t!==currentVoice||document.hidden||!region.isConnected)return;
        const ws=t.socket=new WebSocket('wss://'+location.host+'/api/v1/voice/stream');
        ws.binaryType='arraybuffer';
        ws.onopen=()=>ws.send(grant.proof);
        ws.onclose=()=>{if(!t.received)fail();};
        ws.onerror=fail;
        ws.onmessage=async event=>{
          if(t!==currentVoice)return;
          try {
            if(event.data instanceof ArrayBuffer){
              t.received=true;
              t.url=URL.createObjectURL(new Blob([event.data],{type:'audio/wav'}));
              t.audio=new Audio(t.url);
              t.audio.onended=()=>{if(currentVoice===t)stopVoice();};
              t.audio.onerror=fail;
              await t.audio.play();
              notice.textContent='正在播报';return;
            }
            const value=JSON.parse(event.data);
            if(value.played) {
              t.received=true;stopVoice();notice.textContent='声卡播放完成';return;
            }
            if(value.text) {
              t.received=true;input.value=value.text;
              stopVoice();notice.textContent='已转写，请核对文字后发送。';return;
            }
            if(!value.ready)throw Error();
            if(useCard) {
              notice.textContent='请在 30 秒内从触屏陪伴页选择独立声卡并确认。保持本页可见。';
              return;
            }
            if(direction==='speak'){ws.send('finish');return;}
            const stream=await navigator.mediaDevices.getUserMedia({audio:true,video:false});
            if(currentVoice!==t||document.hidden||t.released) {
              stream.getTracks().forEach(track=>track.stop());return;
            }
            t.stream=stream;
            const recorder=t.recorder=new MediaRecorder(stream,{
              mimeType:'audio/webm;codecs=opus',audioBitsPerSecond:32000
            });
            recorder.onerror=fail;
            recorder.ondataavailable=e=>{
              if(currentVoice===t&&e.data.size)t.frames.push(e.data);
            };
            recorder.onstop=async()=>{
              stream.getTracks().forEach(track=>track.stop());
              if(currentVoice!==t)return;
              try {
                const blob=new Blob(t.frames);
                if(!blob.size||blob.size>192*1024)throw Error();
                const bytes=new Uint8Array(await blob.arrayBuffer());
                if(currentVoice!==t||document.hidden)return;
                for(let i=0;i<bytes.length;i+=16384) {
                  const part=bytes.subarray(i,i+16384);
                  const block=new Uint8Array(4+part.length);
                  new DataView(block.buffer).setUint32(0,t.seq++);
                  block.set(part,4);ws.send(block);
                }
                t.frames.length=0;
                ws.send('finish');notice.textContent='正在转写…';
              }catch{fail();}
            };
            recorder.start(250);
            notice.textContent='录音中，松开后转写';
            clearTimeout(t.timer);t.timer=setTimeout(release,10000);
          }catch{fail();}
        };
      }catch{fail();}
    };
    function release(){
      const t=currentVoice;
      if(!t||t.notice!==notice||t.released)return;
      t.released=true;
      if(t.recorder?.state!=='recording'){stopVoice();return;}
      clearTimeout(t.timer);
      t.recorder.stop();
    }
    if(direction==='listen'){
      action.style.touchAction='none';
      action.onpointerdown=event=>{
        action.setPointerCapture(event.pointerId);begin();
      };
      action.onpointerup=release;
      action.onpointercancel=stopVoice;
    } else action.onclick=()=>begin();
  };
  add('listen','语音识别');add('speak','合成语音');
  return region;
}

function chatPanel() {
  const input = element('textarea');
  input.maxLength = 500;
  input.placeholder = '和伙伴说句话…';
  const cfg = state.companion;
  const response = state.speech;
  return [
    explain(response.text ? (response.mode === 'offline' ? '服务不可用 · ' : '') +
      response.text : '今天想聊点什么？'),
    input,
    voicePanel(input),
    field('本地主动陪伴',select(catalog.prompts,state.pets[state.current].life.localPrompt,
      mode => confirmAction('localPrompt',{mode},'主动陪伴 · '+catalog.prompts[mode],
        '仅在场时显示文字，07 至 22 时每 15 分钟最多一次。不录音、不外发。')
        .then(()=>refresh(true)), '本地主动陪伴')),
    element('small', cfg.grant ? '本次发送至 ' + cfg.endpoint +
      (cfg.recall ? '，包含最近三条记忆' : '') : '仅本地短句，不发送数据'),
    button('发送', () => {
      if (input.value.trim()) send('chat', {...target(), grant:cfg.grant, text:input.value.trim()});
    }, 'primary'),
    box('grid',button('长期记忆', () => go('memory')), button('对话服务', () => go('connection')))];
}

function memoryPanel() {
  const result = [explain('记忆按宠物加密保存。清空只影响当前宠物，不删除其他家园数据。')];
  if (!state.memoryAvailable) return [explain('加密材料不可用，记忆功能已停用。')];
  if (memory?.revision !== state.revision) {
    result.push(button('查看本宠记忆', () => send('memories',target())));
  } else {
    memory.items.forEach((text, index) => {
      const input = element('input');
      input.value = text;
      input.maxLength = 120;
      result.push(box('pair', input, button('更新', () => act('remember', {text:input.value,index})),
        button('删除', async () => {
          const fixed = target();
          if (await window.uiShell.confirm({
            title:'删除这条记忆', summary:'仅移除当前伙伴的这一条记忆。', confirmText:'确认删除',
          })) send('command', {...fixed, op:'deleteMemory', requestId:requestId(),
            args:{index,confirm:true}});
        }, 'danger')));
    });
    if (!memory.items.length) result.push(element('p','还没有记忆'));
    if (memory.items.length) result.push(button('清空本宠记忆', async () => {
      const ok = await window.uiShell.confirm({
        title: '清空本宠记忆',
        summary: '确定清空这只宠物的全部记忆吗？不影响其他伙伴与家园数据。',
        confirmText: '确认清空',
        danger: true,
      });
      if (ok) act('clearMemory', {confirm:true});
    }, 'danger'));
  }
  const input = element('input');
  input.placeholder = '记录一条偏好';
  input.maxLength = 120;
  result.push(box('pair', input, button('记住', () => act('remember', {text:input.value}))));
  return result;
}

function growthPanel(p) {
  const a=p.activity, life=p.life, s=p.state;
  const input=element('input');
  input.maxLength=6;
  input.value=p.name;
  const preview=select(Object.fromEntries([['','跟随伙伴'],...catalog.poses.map((v,i)=>[String(i),v[0]])]),
    poseOverride===null?'':String(poseOverride),value=>{
      poseOverride=value===''?null:Number(value);
      if(poseOverride!==null)three=true;
      habitat(p);
    },'预览动作');
  const parents=life.parents.map(id=>state.pets[id].name);
  const children=Object.values(state.pets).filter(x=>x.life.parents.includes(state.current));
  const items=[
    box('pair',input,button('改名',()=>act('rename',{name:input.value.trim()}))),
    row('成长阶段',element('strong',a.stage+' '+a.branch),
      life.egg?'还有 '+life.egg+' 秒孵化':'有效年龄 '+Math.floor(s.ageSeconds/3600)+' 小时'),
    row('作息与健康',element('strong',!s.alive?'纪念':(s.asleep?'睡眠中':'清醒')+' · '+(s.sick?'生病':'正常')),
      a.period+' · '+a.weather+' · '+(s.light?'亮灯':'熄灯')+' · 待清扫 '+s.waste),
    row('动作预览',preview,'切换动作不会写入家园'),
    row('伙伴正在做什么', element('strong', catalog.poses[p.pose][0]), a.reason),
    row('性格与偏好',element('strong',a.nature+' · '+a.preference),'亲密度 '+s.affection+' · 训练 '+s.training+' · 错过照料 '+life.misses),
    row('亲缘',element('strong',children.length+' 个后代'),parents.length?'双亲 '+parents.join(' 和 '):'初代伙伴'),
    row('完成局数',element('strong',p.wins),'解锁徽章 '+p.medals.length+' / 8'),
    element('p',p.medals.map(k=>catalog.games[k]).join(' · ')||'去娱乐页赢得第一枚徽章吧。'),
  ];
  if (!s.alive) {
    items.push(button('重孵新伙伴', async () => {
      const ok = await window.uiShell.confirm({
        title: '重孵新伙伴',
        summary: '保留原伙伴纪念并创建新的宠物蛋？',
        confirmText: '确认重孵',
      });
      if (ok) act('rehatch', {confirm:true}, 'home');
    }, 'primary'));
    return items;
  }
  items.push(toggle('不死模式', s.immortal, async enabled => {
    const ok = await window.uiShell.confirm({
      title: '调整不死模式',
      before: '不死模式：' + (s.immortal ? '开启' : '关闭'),
      after: '不死模式：' + (enabled ? '开启' : '关闭'),
      impacts: ['疾病和照料规则仍会生效。'],
      confirmText: '确认调整',
    });
    if (ok) act('immortal', {enabled, confirm:true});
  }), toggle('学习偏好', life.learning, enabled => act('learning', {enabled, confirm:true})));
  if (life.egg) return items;
  for (const [id,peer] of Object.entries(state.pets)) {
    if(id===state.current||!peer.state.alive||peer.life.egg)continue;
    items.push(row(peer.name+' · '+peer.activity.stage,box('pair',
      button('一起玩',()=>act('social',{target:id})),
      button('赠零食',()=>confirmAction('gift',{target:id},'赠送零食',
        '消耗一份库存，送给'+peer.name+'。')),
      button('配对', async () => {
        const ok = await window.uiShell.confirm({
          title: '伙伴配对',
          summary: p.name + ' 与 ' + peer.name + ' 配对？需健康成年且无共同祖先，占用一个家园名额，不扣星币。',
          confirmText: '确认配对',
        });
        if (ok) act('pair', {target:id, confirm:true}, 'home');
      })), '互动 '+(life.bond[id]||0)+' 次'));
  }
  return items;
}

function carePanel(p) {
  const d=p.life, a=p.activity;
  const rows=[element('h3','日常任务与旅行')];
  rows.push(explain(a.season+'季 · '+a.weather+' · 已收集 '+d.keepsakes+' 份纪念品'));
  if (a.festival || a.birthday) {
    const celebrate=button(a.celebrated?'已参加':'领取纪念品',()=>act('celebrate'));
    celebrate.disabled=a.celebrated;
    rows.push(row(a.birthday?'伙伴生日':a.festival,celebrate));
  }
  const reward=button(a.claimed?'已领取':'领取 2 星币',()=>act('daily'));
  reward.disabled=a.claimed||a.task<3;
  rows.push(row('今日照料或游戏 '+a.task+' / 3',reward),
    row(a.birthday?'生日来信':'本地来信',button(a.mail?'阅读':'今日已读',()=>act('letter'))),
    explain(a.remaining?'前往'+a.location+'，剩余 '+a.remaining+' 秒':'已完成 '+d.returned+' 次旅行。每次耗费 15 点精力，30 分钟后返程。'));
  if(!a.remaining)rows.push(box('grid',...['河岸','林间','小屋'].map((name,destination)=>
    button('去'+name,()=>act('travel',{destination})))));
  const tripReward=button(a.explorationClaimed?'已领取':'领取一份零食',()=>act('explorationReward'));
  tripReward.disabled=!a.explored || a.explorationClaimed;
  rows.push(row('今日探索归来',tripReward));
  rows.push(element('h3','本地自动照料'),explain('每 15 分钟至多办理一项，仅使用已有物品，不自动购买。今日已执行 '+d.spent+' 次。'));
  const keys=Object.keys(catalog.plan);
  const controls={};
  for(const k of [...keys,'offline']) {
    const cb=element('input');
    cb.type='checkbox';
    cb.className='care-switch';
    cb.checked=k==='offline'?d.offline:d.enabled.includes(k);
    cb.setAttribute('aria-label',k==='offline'?'允许离线照料':'自动'+catalog.plan[k]);
    controls[k]=cb;
    rows.push(row(cb.getAttribute('aria-label'),cb));
  }
  const limit=element('input');
  limit.type='number';limit.min=0;limit.max=12;limit.value=d.limit;
  limit.setAttribute('aria-label','每日自动次数');
  const items=element('input');
  items.type='number';items.min=0;items.max=12;items.value=d.itemLimit;
  items.setAttribute('aria-label','每日物品上限');
  const coins=element('input');
  coins.type='number';coins.min=0;coins.max=12;coins.value=d.coinLimit;
  coins.setAttribute('aria-label','每日星币上限');
  rows.push(row('每日星币上限',coins,'每次日常训练用 1 星币，今日已用 '+d.usedCoins+'。只推进日常任务，不计人工胜场。'),
    row('每日物品上限',items,'今日消耗 '+d.usedItems+' 件，自动玩耍累计 '+d.autoPlays+' 次，不计入人工胜场。'),
    row('每日自动次数',limit,'0 至 12，关闭时不执行'),
    button('保存自动照料', async () => {
      const actions=keys.filter(k=>controls[k].checked);
      const snapshot=target();
      const args={actions, limit:limit.valueAsNumber, itemLimit:items.valueAsNumber, coinLimit:coins.valueAsNumber,
        offline:controls.offline.checked, confirm:true};
      const ok = await window.uiShell.confirm({
        title: '保存自动照料',
        summary: p.name+' · '+(actions.map(k=>catalog.plan[k]).join('、') || '全部关闭')+
          '。每日最多 '+args.limit+' 次、'+args.itemLimit+' 件物品、'+args.coinLimit+' 星币。'+(args.offline?'允许离线照料。':'仅在场执行。'),
        confirmText: '确认保存',
      });
      if (ok) send('command', {op:'autoCare',args,...snapshot,requestId:requestId()});
    }, 'primary'));
  return rows;
}

function backupControls() {
  const upload=element('input');
  upload.type='file';upload.accept='.json,application/json';
  upload.setAttribute('aria-label','导入家园 JSON');
  async function exchange(action,args={}) {
    if(busy||!state)return;
    const fixed=target(),ticket=epoch;
    const call=(op,args)=>api('command',{op,args,...fixed,requestId:requestId()});
    busy=true;
    try {
      const value=await call(action,args);
      if(epoch!==ticket)return;
      if(action==='export') {
        const url=URL.createObjectURL(new Blob([JSON.stringify(value)],{type:'application/json'}));
        const link=element('a');link.download='pet-home.json';link.href=url;link.click();
        setTimeout(()=>URL.revokeObjectURL(url),1000);
      } else {
        const commit = await window.uiShell.confirm({
          title: '确认替换家园',
          summary: '当前 ' + value.current + ' 只，将恢复 ' + value.incoming +
            ' 只，含本机记忆 ' + value.memories + ' 条。',
          impacts: ['将清除外发与自动授权，保留恢复点。'],
          confirmText: '确认替换',
          danger: true,
        });
        await call(commit?'commitImport':'cancelImport',{confirm:commit,id:value.id,digest:value.digest});
        if(commit){memory=null;view='home';drawer?.close();}
      }
    } catch(err){alertUser(err.message||'操作失败');}
    finally {busy=false;if(epoch===ticket)refresh(true);}
  }
  upload.onchange=async()=>{
    const file=upload.files[0];
    if(!file)return;
    if(file.size>192*1024){alertUser('备份文件超过 192 KiB');return;}
    const text=await file.text();
    await exchange('previewImport',{text});
    upload.value='';
  };
  return [element('h3','家园备份与恢复'),
    explain('本机备份保留加密记忆。下载文件排除记忆、密钥、会话与自动授权。'),
    box('grid',button('本机备份', async () => {
      const ok = await window.uiShell.confirm({
        title: '保存本机备份',
        summary: '用当前家园替换本机手动备份？',
        confirmText: '确认备份',
      });
      if (ok) act('backup', {confirm:true});
    }),button('预览本机备份',()=>exchange('previewImport',{slot:'manual'})),
    button('预览恢复点',()=>exchange('previewImport',{slot:'rollback'})),
    button('导出家园',()=>exchange('export'))),upload];
}

function tools(p) {
  if (view === 'adopt') return adopt();
  if (view === 'items') return itemPanel(p);
  if (view === 'rules') return rulePanel(p);
  if (view === 'connection') return connectionPanel();
  if (view === 'memory') return memoryPanel();
  if (view === 'chat') return chatPanel();
  if (view === 'round') return gamePanel();
  if (view === 'games') {
    if (state.game.id) return [button('继续 ' + state.game.name, () => go('round'), 'primary')];
    const grid = box('grid');
    for (const [key, name] of Object.entries(catalog.games)) {
      grid.append(button(name, () => act('startGame', {key,difficulty}, 'round')));
    }
    return [field('难度',select({easy:'入门 · 120 秒',normal:'普通 · 90 秒',hard:'挑战 · 60 秒'},
      difficulty, value=>{ difficulty=value; },'游戏难度')),
      explain('反应类游戏分别需连续命中 2、3、5 次。每局胜利可获 3 星币。'),grid];
  }
  if (view === 'growth') return growthPanel(p);
  if (p.life.egg || !p.state.alive) return [
    explain(p.life.egg?'蛋正在孵化 · 剩余 '+p.life.egg+' 秒':'已进入纪念册'),
    button('查看成长',()=>go('growth')),
  ];
  if (view === 'home' && !state.core) {
    return [box('grid',
      button('一起玩游戏', () => go('games'), 'honey'),
      button('换个装扮', () => go('items')),
      button('聊聊天', () => go('chat')),
      button('查看成长', () => go('growth'))),
      explain('养成核心不可用，喂养和进化暂不可用。游戏、物品和记忆会保存在设备上。'),
      ...state.events.slice(0,3).map(event =>
        element('p', (event.source === 'touch' ? '触屏' : '网页') + ' · ' + event.note))];
  }
  const labels = Object.entries(catalog.actions);
  const grid = box('grid');
  for (const [key,label] of (view === 'home' ? labels.slice(0,4) : labels)) {
    if(key==='travel') continue;
    const b = button(label, () => act(key), key === 'feed' ? 'honey' : '');
    b.disabled = !state.core || !p.policy.manual[key] || p.paused || state.vacation;
    if (!p.policy.manual[key]) b.textContent += ' · 关';
    grid.append(b);
  }
  const result = [grid];
  if (!state.core) result.unshift(explain('养成核心不可用，照料暂不可用。可管理伙伴、换装、玩游戏或聊天。'));
  if (view === 'care') result.push(button('行为开关', () => go('rules')),...carePanel(p));
  else result.push(button('一起玩游戏', () => go('games'), 'primary'),
    ...state.events.slice(0,3).map(event =>
      element('p', (event.source === 'touch' ? '触屏' : '网页') + ' · ' + event.note)));
  return result;
}

function render(forceContent = false) {
  if (!state || !catalog) return;
  const p = state.pets[state.current];
  if (!p) view = 'adopt';
  const menu = Object.entries(tabs).map(([key,title]) => {
    const b = button(title, () => go(key), '', view === key);
    b.disabled = !p && key !== 'home';
    return b;
  });
  $('tabs').replaceChildren(...menu);
  $('heading').textContent = pages[view] || '家园';
  $('back').hidden = !p || !!tabs[view];
  $('back').onclick = () => go(({round:'games',rules:'care',connection:'chat',memory:'chat'})[view] || 'home');
  habitat(p);
  updateDrawer();
  const activeEl = document.activeElement;
  const editingForm =
    !forceContent &&
    activeEl &&
    $('content').contains(activeEl) &&
    ['INPUT', 'TEXTAREA', 'SELECT'].includes(activeEl.tagName);
  if (!editingForm && (!currentVoice || forceContent)) {
    $('content').replaceChildren(...(state.dataError ?
      [explain('家园存档异常，请保留原文件并核对挂载。')] : tools(p)));
  }
}

async function refresh(force = false) {
  if (document.hidden || appStopped) return;
  if (reading) { again = true; return; }
  const ticket = epoch;
  reading = true;
  try {
    const snapshot = await api('state');
    if (epoch !== ticket || appStopped) return;
    if (!catalog) catalog = await api('actions');
    if (epoch !== ticket || document.hidden || appStopped) return;
    const changed = !state || state.revision !== snapshot.revision ||
      state.generation !== snapshot.generation ||
      state.pets[state.current]?.activity?.stage !== snapshot.pets[snapshot.current]?.activity?.stage ||
      state.runRevision !== snapshot.runRevision || state.current !== snapshot.current ||
      state.companion.grant !== snapshot.companion.grant ||
      (view === 'chat' && state.speech.text !== snapshot.speech.text);
    if (memory?.revision !== snapshot.revision ||
        state?.generation !== snapshot.generation) memory = null;
    if (state && state.current !== snapshot.current) {
      stopVoice();
      poseOverride = null;
      memory = null;
      view = 'home';
    }
    state = snapshot;
    $('inside').hidden = $('options').hidden = false;
    $('gate').hidden = true;
    window.waitForLogin(false);
    if (!socket) connect();
    if (force || changed || view === 'round') {
      render(force);
    } else {
      habitat(state.pets[state.current]);
      updateDrawer();
    }
    if (state.clockWarning) alertUser('时钟已回拨，已保留原进度。');
    if (!storageStarted) {
      window.storageView.checks(force => force
        ? api('startupRecheck', {}) : api('startup'));
      window.storageView.start(
        () => api('storage'),
        async text => {
          const ok = await window.uiShell.confirm({
            title: '清空诊断日志',
            summary: text || '清空本应用诊断日志？保留宠物家园存档与配置。',
            confirmText: '确认清空',
            danger: true,
          });
          if (ok) send('storage/clear-logs', {confirm:true});
        },
        {
          storageContainer: storageHost,
          checksContainer: checksHost,
          onAlert: (messages, critical) => alertBanner.update(messages, critical),
        },
      );
      storageStarted = true;
    }
    clearTimeout(gameTimer);
    if (view === 'round') gameTimer = setTimeout(refresh, 1000);
  } catch {
    if (ticket === epoch && !appStopped) {
      gate('暂时无法连接，请从设备触屏打开 Pet 后重试。');
      reconnect = setTimeout(refresh, 3500);
    }
  } finally {
    reading = false;
    if (again && !appStopped) { again = false; refresh(true); }
  }
}

function connect() {
  if (appStopped) return;
  const ws = new WebSocket('wss://' + location.host + '/api/v1/live');
  socket = ws;
  ws.onopen = () => showStatus('已连接', true);
  ws.onmessage = ev => {
    if (ev.data === 'refresh') {
      refresh();
      return;
    }
    try {
      const msg = JSON.parse(ev.data);
      if (msg?.type === 'quit') {
        enterStopped(msg.quitDetail || '');
        return;
      }
    } catch {}
    refresh();
  };
  ws.onclose = ev => {
    stopVoice();
    if (socket !== ws) return;
    socket = null;
    if (appStopped || ev?.code === 4000) {
      enterStopped();
      return;
    }
    showStatus('重新连接中');
    if (!document.hidden) reconnect = setTimeout(() => refresh(true), 1500);
  };
}

async function openApp() {
  if (appStopped) return;
  try {
    const access = await fetch('/access').then(r => r.json());
    const address = new URL('/',location.href);
    address.port = String(access.port);
    $('login').href = address.href;
    $('login').hidden = false;
  } catch { /* Manual retry remains available when offline. */ }
  await refresh(true);
}
initSettingsDrawer();
$('options').onclick = () => openSettings('runtime');
$('retry').onclick = openApp;
function hide() {
  if (appStopped) return;
  gate('返回后重新核对登录状态。');
  window.waitForLogin(false);
}
document.addEventListener('visibilitychange', () => {
  if (appStopped) return;
  document.hidden ? hide() : openApp();
});
window.addEventListener('pagehide', hide);
window.addEventListener('pageshow', event => { if (event.persisted && !appStopped) openApp(); });
openApp();
