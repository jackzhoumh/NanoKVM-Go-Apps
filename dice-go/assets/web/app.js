import * as tray from './tray.js';

const $ = (id) => document.getElementById(id);
const all = (query) => [...document.querySelectorAll(query)];
const main = document.querySelector('main');
const copy = (x) => structuredClone(x);
const newId = () => crypto.randomUUID().replaceAll('-', '');
const suffix = (side) => (side === 'custom' ? '加权' : 'd' + side);
const label = (r) =>
  r.groups
    .map(
      (g) =>
        g.count +
        suffix(g.sides) +
        (g.keep || '') +
        (g.amount || '') +
        (g.explode ? '!' : '') +
        (g.reroll ? 'r' : '') +
        (g.success ? '✓' : '')
    )
    .join(' + ') +
  (r.modifier ? (r.modifier > 0 ? ' + ' : ' − ') + Math.abs(r.modifier) : '');
const options = (list) =>
  list.map(([v, n]) => '<option value="' + v + '">' + n + '</option>').join('');
const common = [2, 4, 6, 8, 10, 12, 20, 100, 'F'];
let snapshot,
  draft,
  base,
  mode,
  motion,
  socket,
  retry,
  cursor = 0;
let page = 'details',
  busy = false,
  dirty = false,
  editConflict = false;
let plotted = null;
let loginWait,
  reconnectTimer,
  savingBackground = false,
  appStopped = false,
  presetsOpener = null;
let tabEpoch = 0,
  pageEpoch = 0,
  shown = null,
  entering,
  pendingRoll,
  pendingSave,
  toast;

const alertBanner = window.uiShell.createAlertBanner(() => openSettings('storage'));
$('alertHost').append(alertBanner.el);

let drawer, runtimeSection, webPortHost, webAddrNode, storageHost, checksHost, motionInput;

function initSettingsDrawer() {
  drawer = window.uiShell.createSettingsDrawer({
    appName: 'Dice',
    onQuit: () => run(requestQuit),
    onTabChange(group) {
      if (group === 'web' && snapshot) {
        window.webPortEditor?.(snapshot.webAccess, api, webPortHost);
      }
      if (group === 'storage' || group === 'startup') {
        window.storageView?.refresh?.();
      }
    },
  });

  runtimeSection = window.uiShell.createRuntimeSection({
    exitRuleText:
      '关闭后，若没有网页，退出触屏即停服。若网页仍在使用，最后一个网页关闭、隐藏或断线 30 秒后停服。停服后请从触屏重新打开 Dice。',
    onToggle: (field, nextVal, meta) => {
      if (!snapshot || savingBackground || appStopped) return;
      run(async () => {
        const ok = await window.uiShell.confirm({
          ...meta,
          confirmText: '确认保存',
          onConfirm: async () => {
            savingBackground = true;
            showBackground();
            try {
              await api('background', {
                field,
                enabled: nextVal,
                backgroundRevision: snapshot.backgroundRevision,
                requestId: newId(),
              });
              await refresh();
              flash('运行设置已保存');
            } finally {
              savingBackground = false;
              showBackground();
            }
          },
        });
        if (!ok) showBackground();
      });
    },
  });
  drawer.panels.runtime.append(runtimeSection.el);

  const webCard = element('div', '', 'ui-drawer-card');
  webCard.append(element('h3', '访问与端口'));
  webAddrNode = element('p', '当前访问地址：' + location.origin);
  webPortHost = document.createElement('div');
  webPortHost.id = 'webPort';
  const authNote = element('p', '使用 NanoKVM 原厂账号鉴权，修改端口后于下次启动生效。');
  webCard.append(webAddrNode, webPortHost, authNote);
  drawer.panels.web.append(webCard);

  storageHost = document.createElement('div');
  storageHost.id = 'storageBox';
  drawer.panels.storage.append(storageHost);

  checksHost = document.createElement('div');
  checksHost.id = 'startupBox';
  drawer.panels.startup.append(checksHost);

  const displayCard = element('div', '', 'ui-drawer-card');
  displayCard.append(element('h3', '本机显示与快捷入口'));
  const motionLabel = element('label', '', 'ui-check-row');
  motionInput = document.createElement('input');
  motionInput.type = 'checkbox';
  motionInput.id = 'motion';
  motionLabel.append(motionInput, document.createTextNode(' 开启动画'));
  displayCard.append(
    motionLabel,
    element('p', '3D 骰桌最多显示 20 个实体。百分骰占两个实体。特殊骰型使用 2D 展示。'),
    element('p', '点数由设备 Icepool 生成。只有点数由自然落地方向决定时，历史才标记使用精确物理模型。'),
  );
  const shortcuts = element('div', '', 'dice-shortcuts');
  shortcuts.append(
    action('调整投掷规则', () => {
      drawer.close();
      document.querySelector('.controls')?.scrollIntoView({ behavior: 'smooth' });
      $('expression')?.focus();
    }),
    action('打开我的预设', () => {
      drawer.close();
      openPresetsDialog();
    }),
    action('查看概率分析', () => {
      drawer.close();
      openPage('analysis');
      document.querySelector('.lower')?.scrollIntoView({ behavior: 'smooth' });
    }),
    action('查看投掷历史', () => {
      drawer.close();
      openPage('history');
      document.querySelector('.lower')?.scrollIntoView({ behavior: 'smooth' });
    }),
  );
  displayCard.append(shortcuts);
  drawer.panels.features.append(displayCard);

  const maintCard = element('div', '', 'ui-drawer-card');
  maintCard.append(
    element('h3', '数据清理与维护'),
    element('p', '清空历史仅删除本设备掷骰记录，保留配置、预设与诊断日志。'),
    action('清空掷骰历史', clearHistoryWithConfirm, 'danger'),
    element('p', '卸载应用、删除配置或离线恢复请在设备触屏「设置 → 应用维护」中执行。'),
  );
  drawer.panels.maintenance.append(maintCard);
}

function openSettings(group = 'runtime') {
  if (!drawer || appStopped) return;
  drawer.open(group);
  showBackground();
}

function enterStopped(detail = '') {
  if (appStopped) return;
  appStopped = true;
  tabEpoch++;
  pageEpoch++;
  disconnect();
  endLoginWait();
  serviceNotice();
  tray.release();
  window.storageView?.stop?.();
  all('dialog[open]').forEach(d => d.close());
  window.uiShell.showStopped('Dice', detail);
}

async function requestQuit() {
  if (!snapshot || appStopped) return;
  const activeTask = table || snapshot.interactive
    ? '同桌追加投掷进行中（将取消未结算骰局）'
    : busy
      ? '有已受理操作正在收尾'
      : '空闲';
  await window.uiShell.confirm({
    title: '确认完全退出 Dice',
    summary: '主动结束本次服务，跳过 30 秒等待和后台常驻规则。',
    impacts: [
      `当前任务：${activeTask}`,
      `在线网页：${snapshot.webClients ?? 1} 个（全部页面将停止自动重连）`,
      '完成已受理的写入和计算，取消未结算骰局。',
      '保留开机自启、后台运行偏好、规则预设和历史数据。',
    ],
    confirmText: '确认完全退出',
    danger: true,
    onConfirm: async () => {
      await api('quit', {
        confirm: true,
        serviceInstance: snapshot.serviceInstance,
      });
      enterStopped();
    },
  });
}

function serviceNotice(text = '', running = false) {
  const banner = $('serviceNotice');
  banner.textContent = text;
  banner.hidden = !text;
  banner.classList.toggle('running', running);
}

function showBackground() {
  if (!snapshot || !drawer) return;
  window.webPortEditor?.(snapshot.webAccess, api, webPortHost);
  runtimeSection.update({
    autoStartEnabled: snapshot.autoStartEnabled,
    backgroundEnabled: snapshot.backgroundEnabled,
    webClients: snapshot.webClients,
    panelOpen: snapshot.panelOpen,
    disabled: savingBackground || appStopped,
  });
  const enabled = snapshot.backgroundEnabled;
  if (socket?.readyState !== WebSocket.OPEN) return;
  if (enabled) serviceNotice('后台运行已开启。', true);
  else if (snapshot.panelOpen) serviceNotice();
  else
    serviceNotice(
      '触屏已退出，后台运行已关闭。最后一个网页关闭、隐藏或断线 30 秒后，Dice 将停止运行。可在设置中开启后台运行。'
    );
}

function reconnecting() {
  if (reconnectTimer || !snapshot || document.hidden) return;
  $('link').className = '';
  $('link').textContent = '重新连接中';
  serviceNotice(
    snapshot.backgroundEnabled
      ? '连接已断开，正在重新连接 Dice。'
      : '正在重新连接。若触屏已退出且没有其他可见网页，服务将在确认断开 30 秒后停止。'
  );
  reconnectTimer = setTimeout(() => {
    if (!snapshot || document.hidden) return;
    $('link').textContent = '连接中断';
    serviceNotice(
      '无法连接 Dice，服务可能已停止。请检查网络，或从设备触屏重新打开 Dice。'
    );
  }, 30000);
}

function endLoginWait() {
  if (loginWait) {
    loginWait.onclose = null;
    loginWait.close();
    loginWait = null;
  }
  $('loginWait').hidden = true;
}

function waitForLogin() {
  if (loginWait || document.hidden) return;
  loginWait = new WebSocket('wss://' + location.host + '/login-wait');
  $('loginWait').hidden = false;
  loginWait.onclose = () => {
    if (!snapshot) {
      $('loginWait').hidden = true;
      $('loginText').textContent = '请重新验证。若服务已停止，请从触屏打开 Dice。';
    }
    loginWait = null;
  };
}

function flash(message) {
  $('alert').textContent = message;
  $('alert').hidden = false;
  clearTimeout(toast);
  toast = setTimeout(() => ($('alert').hidden = true), 4000);
}

function element(tag, text, cls = '') {
  const e = document.createElement(tag);
  e.textContent = text;
  e.className = cls;
  return e;
}

function action(title, fn, cls = '') {
  const b = element('button', title, cls);
  b.onclick = () => run(fn);
  return b;
}

async function run(fn) {
  try {
    await fn();
  } catch (e) {
    const message = e.message || '操作失败，请重试';
    if ($('presets').open) $('presetMsg').textContent = message;
    else if (!main.hidden) flash(message);
  }
}

async function api(path, body) {
  const args = { cache: 'no-store', signal: AbortSignal.timeout(16000) };
  if (body) {
    args.method = ['config', 'background'].includes(path) ? 'PUT' : 'POST';
    args.headers = { 'Content-Type': 'application/json', 'X-Dice': '1' };
    args.body = JSON.stringify(body);
  }
  const res = await fetch('/api/v1/' + path, args);
  if (res.status === 401 || res.status === 403) {
    signedOut();
    throw Error('请先登录原厂管理页面');
  }
  const data = await res.json();
  if (!res.ok) throw Error(data.error || '请求失败');
  return data;
}

function disconnect() {
  releaseTable();
  clearTimeout(retry);
  clearTimeout(reconnectTimer);
  reconnectTimer = null;
  if (socket) {
    socket.onopen = socket.onmessage = socket.onclose = null;
    socket.close();
    socket = null;
  }
  $('link').className = '';
  $('link').textContent = '未连接';
}

function signedOut() {
  tabEpoch++;
  pageEpoch++;
  disconnect();
  serviceNotice();
  waitForLogin();
  tray.release();
  storageView.stop();
  main.hidden = true;
  $('prefs').hidden = true;
  $('login').hidden = false;
  $('loginText').textContent = '请使用同一浏览器登录原厂管理页，返回后重新验证。';
  all('dialog[open]').forEach((d) => d.close());
  plotted = null;
  snapshot = draft = shown = pendingRoll = pendingSave = null;
  dirty = false;
  ['entries', 'list', 'details', 'groups', 'chart', 'summary', 'exact'].forEach(
    (k) => $(k).replaceChildren()
  );
}

function connect() {
  if (appStopped || socket || document.hidden || !snapshot) return;
  socket = new WebSocket('wss://' + location.host + '/live');
  socket.onopen = () => {
    clearTimeout(retry);
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
    endLoginWait();
    $('link').textContent = '骰桌已连接';
    $('link').className = 'live';
    showBackground();
  };
  socket.onmessage = ({ data }) => {
    if (data === 'refresh') {
      run(refresh);
      return;
    }
    try {
      const msg = JSON.parse(data);
      if (msg?.type === 'quit') {
        enterStopped(msg.quitDetail || '');
        return;
      }
      if (pendingTable && msg?.table) pendingTable(msg.table);
    } catch {}
  };
  socket.onclose = ev => {
    releaseTable();
    tabEpoch++;
    socket = null;
    if (appStopped || ev?.code === 4000) {
      enterStopped();
      return;
    }
    reconnecting();
    retry = setTimeout(() => run(refresh), 2500);
  };
}

async function refresh() {
  if (appStopped) return;
  const version = ++tabEpoch;
  let state;
  try {
    state = await api('state');
  } catch (e) {
    if (appStopped) return;
    if (!snapshot && !loginWait && version === tabEpoch)
      $('loginText').textContent = '无法连接 Dice，请检查网络或从触屏重新打开。';
    else if (version === tabEpoch && !document.hidden) {
      if (socket?.readyState !== WebSocket.OPEN) reconnecting();
      clearTimeout(retry);
      retry = setTimeout(() => run(refresh), 3500);
    }
    throw e;
  }
  if (version !== tabEpoch || appStopped) return;
  const first = !snapshot;
  const changed = first || snapshot.revision !== state.revision;
  const cleared = first || snapshot.generation !== state.generation;
  snapshot = state;
  tableControls();
  showBackground();
  $('login').hidden = true;
  $('prefs').hidden = main.hidden = false;
  if (first) {
    $('alert').hidden = true;
    window.storageView.checks(force => force
      ? api('startupRecheck', {}) : api('startup'));
    window.storageView.start(
      () => api('storage'),
      () =>
        run(async () => {
          const ok = await window.uiShell.confirm({
            title: '清空诊断日志',
            summary: '清空本应用诊断日志？保留掷骰历史和配置。',
            confirmText: '确认清空',
            danger: true,
          });
          if (!ok) return;
          flash(
            window.storageView.cleared(
              await api('storage/clear-logs', { confirm: true })
            )
          );
        }),
      {
        storageContainer: storageHost,
        checksContainer: checksHost,
        onAlert: (messages, critical) => alertBanner.update(messages, critical),
      }
    );
  }
  if (cleared) {
    $('entries').replaceChildren();
    pageEpoch++;
    pendingRoll = null;
  }
  if (changed) {
    if (!dirty) resetDraft();
    else if (
      base !== state.revision &&
      pendingSave?.requestId !== state.revision
    ) {
      editConflict = true;
      controls();
    }
    renderPresets();
  }
  present();
  if (page === 'history' && (cleared || !cursor)) run(() => history(0));
  connect();
}

function resetDraft() {
  plotted = null;
  $('chart').replaceChildren();
  $('summary').textContent = '分析编辑区的规则，不会触发投掷。';
  $('exact').textContent = '';
  base = snapshot.revision;
  draft = copy(snapshot.config);
  dirty = editConflict = false;
  pendingSave = null;
  $('expression').value = '';
  renderEditor();
  controls();
}

function controls() {
  $('roll').disabled = busy || editConflict || !!table || !!snapshot?.interactive;
  $('save').disabled = busy || !dirty || editConflict;
  $('editMsg').textContent = editConflict
    ? '另一端已修改规则，请还原后再编辑。'
    : dirty
      ? '草稿未同步，掷骰时会应用到共享骰桌。'
      : '';
  $('roll').firstChild.textContent = dirty ? '同步并掷骰 ' : '掷骰子 ';
}

function mark() {
  dirty = true;
  pendingSave = pendingRoll = null;
  plotted = null;
  $('chart').replaceChildren();
  $('summary').textContent = '规则已更改，请重新计算。';
  $('exact').textContent = '';
  controls();
}

function facesText(faces) {
  return faces.map((f) => f.value + ':' + f.weight).join(', ');
}

function readEditor() {
  const groups = all('.group').map((block) => {
    const el = (key) => block.querySelector('[data-key="' + key + '"]');
    const value = (key) => el(key).value;
    const number = (key) => {
      if (!value(key).trim()) throw Error('请填写数值');
      return Number(value(key));
    };
    const side = value('type');
    const g = {
      count: number('count'),
      sides:
        side === 'N'
          ? number('sides')
          : ['F', 'custom'].includes(side)
            ? side
            : Number(side),
    };
    if (side === 'custom') {
      g.faces = value('faces')
        .split(/[,，]/)
        .map((entry) => {
          const parts = entry.trim().split(/[:：]/);
          if (parts.length !== 2 || parts.some((s) => !s.trim()))
            throw Error('请按 面值:权重 填写');
          return { value: Number(parts[0]), weight: Number(parts[1]) };
        });
    }
    if (value('keep'))
      Object.assign(g, { keep: value('keep'), amount: number('amount') });
    for (const key of ['reroll', 'explode', 'success']) {
      if (!el(key).checked) continue;
      g[key] = { op: value(key + 'Op'), target: number(key + 'Target') };
      if (key !== 'success') g[key].depth = number(key + 'Depth');
    }
    return g;
  });
  if (!$('modifier').value.trim()) throw Error('请填写总修正值');
  return { groups, modifier: Number($('modifier').value) };
}

function renderEditor() {
  $('groups').replaceChildren();
  $('modifier').value = draft.rule.modifier;
  $('add').disabled = draft.rule.groups.length >= 8;
  draft.rule.groups.forEach((g, i) => {
    const node = element('div', '', 'group');
    const step =
      '<div class="step"><button data-delta="-1">−</button>' +
      '<input type="number" data-key="count" aria-label="颗数">' +
      '<button data-delta="1">＋</button></div>';
    const sides = common
      .map((v) => [v, suffix(v)])
      .concat([
        ['N', '其他面数'],
        ['custom', '加权骰'],
      ]);
    node.innerHTML =
      '<div class="line"><b>骰组 ' +
      (i + 1) +
      '</b></div>' +
      '<div class="line"><select data-key="type" aria-label="骰型">' +
      options(sides) +
      '</select>' +
      step +
      '</div>' +
      '<label>面数 <input type="number" data-key="sides"></label>' +
      '<label>面值:权重，用逗号分隔<input class="faces" data-key="faces"></label>' +
      '<details><summary>取舍、重投和成功判定</summary>' +
      '<div class="line"><select data-key="keep" aria-label="取舍">' +
      options([
        ['', '全部保留'],
        ['kh', '保留最高'],
        ['kl', '保留最低'],
        ['dh', '丢弃最高'],
        ['dl', '丢弃最低'],
      ]) +
      '</select><input type="number" aria-label="取舍颗数" data-key="amount"></div></details>';
    const el = (key) => node.querySelector('[data-key="' + key + '"]');
    const det = node.querySelector('details');
    if (draft.rule.groups.length > 1)
      node.firstChild.append(
        action('移除', () => {
          const rule = readEditor();
          rule.groups.splice(i, 1);
          applyDraft(rule);
        })
      );
    el('type').value =
      common.includes(g.sides) || g.sides === 'custom' ? g.sides : 'N';
    el('sides').value = typeof g.sides === 'number' ? g.sides : 6;
    el('faces').value = g.faces ? facesText(g.faces) : '1:1, 2:2, 3:1';
    el('count').value = g.count;
    el('keep').value = g.keep || '';
    el('amount').value = g.amount || 1;
    for (const [key, title] of [
      ['reroll', '重投'],
      ['explode', '爆炸'],
      ['success', '成功'],
    ]) {
      const line = element('div', '', 'row');
      line.innerHTML =
        '<label class="check"><input type="checkbox" data-key="' +
        key +
        '">' +
        title +
        '</label>' +
        '<select aria-label="' +
        title +
        '条件" data-key="' +
        key +
        'Op">' +
        options([
          ['=', '='],
          ['>=', '≥'],
          ['<=', '≤'],
        ]) +
        '</select>' +
        '<input aria-label="' +
        title +
        '阈值" type="number" data-key="' +
        key +
        'Target">' +
        (key === 'success'
          ? ''
          : '<label>上限 <input aria-label="' +
            title +
            '次数" type="number" data-key="' +
            key +
            'Depth"></label>');
      det.append(line);
      el(key).checked = !!g[key];
      el(key + 'Op').value = g[key]?.op || (key === 'success' ? '>=' : '=');
      el(key + 'Target').value = g[key]?.target ?? (key === 'reroll' ? 1 : 6);
      if (key !== 'success') el(key + 'Depth').value = g[key]?.depth ?? 1;
    }
    det.open = !!(g.keep || g.reroll || g.explode || g.success);
    const adjust = () => {
      el('sides').parentNode.hidden = el('type').value !== 'N';
      el('faces').parentNode.hidden = el('type').value !== 'custom';
      el('amount').hidden = !el('keep').value;
      for (const k of ['reroll', 'explode', 'success']) {
        for (const child of [...el(k).closest('.row').children].slice(1))
          child.hidden = !el(k).checked;
      }
    };
    adjust();
    node.onchange = adjust;
    $('groups').append(node);
  });
}

function applyDraft(rule) {
  draft.rule = copy(rule);
  mark();
  renderEditor();
}

async function save() {
  if (!dirty) return;
  if (editConflict) throw Error('请还原后重试');
  draft.rule = readEditor();
  const sent = (pendingSave ||= {
    requestId: newId(),
    revision: base,
    config: copy(draft),
  });
  await api('config', sent);
  if (pendingSave === sent) {
    dirty = false;
    pendingSave = null;
  }
  await refresh();
  if (!dirty && snapshot) resetDraft();
}

async function locked(fn) {
  if (busy) return;
  busy = true;
  controls();
  document.querySelector('.controls').inert = true;
  try {
    await fn();
  } finally {
    busy = false;
    document.querySelector('.controls').inert = false;
    controls();
  }
}

function renderPresets() {
  $('list').replaceChildren();
  snapshot.config.presets.forEach(({ name, rule }, i) => {
    const row = element('div', '', 'item');
    row.append(element('strong', name), element('span', label(rule), 'small'));
    row.append(
      action('使用', () => {
        applyDraft(rule);
        $('presets').close();
      }),
      action('覆盖', async () => {
        const ok = await window.uiShell.confirm({
          title: '覆盖预设',
          summary: `确定用当前编辑的规则覆盖预设「${name}」？`,
          confirmText: '确认覆盖',
        });
        if (ok) {
          draft.presets[i].rule = readEditor();
          mark();
          await locked(save);
        }
      }),
      action('复制', () => {
        applyDraft(rule);
        $('name').value = (name + ' 副本').slice(0, 32);
      }),
      action(
        '删除',
        async () => {
          const ok = await window.uiShell.confirm({
            title: '删除预设',
            summary: `确定删除预设「${name}」？此操作不可撤销。`,
            confirmText: '确认删除',
            danger: true,
          });
          if (ok) {
            draft.presets.splice(i, 1);
            mark();
            await locked(save);
          }
        },
        'danger'
      )
    );
    $('list').append(row);
  });
  if (!$('list').children.length)
    $('list').textContent = '将常用规则保存到设备，触屏也能直接使用。';
}

function physical(record) {
  return (
    '精确物理模型 ' +
    (record.usedPrecisePhysics ? '是' : '否') +
    ' · ' +
    (record.resultSource === 'icepool' ? 'Icepool' : '自然落地') +
    ' · ' +
    ({ device2d: '触屏 2D', web2d: '网页 2D', web3d: '网页 3D' }[
      record.renderMode
    ] || '') +
    (record.presentation === 'fallback'
      ? '（回退 2D）'
      : record.visualVariance
        ? '（可见面差异）'
        : '')
  );
}

function details(root, record) {
  root.replaceChildren();
  if (!record) {
    root.textContent = '投掷后会显示每颗骰子的点数和计分依据。';
    return;
  }
  root.append(
    element(
      'p',
      label(record.configSnapshot) + ' · ' + physical(record),
      'small'
    )
  );
  record.groups.forEach(({ dice, subtotal }, i) => {
    const g = record.configSnapshot.groups[i];
    const row = element('div', '', 'item');
    row.append(element('strong', '第 ' + (i + 1) + ' 组 · ' + suffix(g.sides)));
    for (const d of dice) {
      row.append(
        element(
          'span',
          (d.level ? '爆 ' : '') +
            d.attempts.join(' → ') +
            (d.kept ? (d.success === true ? ' ✓' : '') : ' 弃'),
          'chip ' + (!d.kept ? 'drop' : d.success ? 'good' : '')
        )
      );
    }
    row.append(element('strong', (g.success ? '成功 ' : '小计 ') + subtotal));
    root.append(row);
  });
}

function present(force = false) {
  if (table) return;
  const record = snapshot.latest;
  const changed = shown !== record?.roundId;
  $('formula').textContent = label(snapshot.config.rule);
  details($('details'), record);
  if (!changed && !force) return;
  shown = record?.roundId;
  $('total').textContent = record?.total ?? '—';
  $('scored').textContent = record ? label(record.configSnapshot) : '等待投掷';
  $('breakdown').textContent = record
    ? record.groups.map((g) => g.subtotal).join(' + ') +
      (record.configSnapshot.modifier
        ? ' + (' + record.configSnapshot.modifier + ')'
        : '')
    : '';
  $('notice').textContent = '';
  const generation = snapshot.generation;
  tray
    .show(record, mode, motion, $('notice'))
    .then((status) => {
      if (
        record &&
        entering === record.roundId &&
        record.renderMode === 'web3d' &&
        status
      ) {
        entering = null;
        run(() =>
          api('presentation', { generation, roundId: record.roundId, status })
        );
      }
    })
    .catch(() => flash('动画不可用，结果见明细'));
}

let table = null;
let pendingTable = null;

function tableControls() {
  const remote = snapshot?.interactive;
  const observed = remote && !table;
  const progress = $('tableProgress');
  $('settlement').disabled = !!table || !!remote;
  for (const modeButton of all('[data-mode]')) modeButton.disabled = !!table;
  $('appendBatch').textContent = table ? '追加' : '开始投掷';
  $('appendBatch').disabled = !!observed || !!table?.finishing;
  $('commitTable').disabled = !table?.batch || table.running;
  $('cancelTable').disabled = !table || table.finishing;
  $('tableHelp').textContent = $('settlement').value === 'icepool'
    ? '碰撞不改变设备点数，偏差记入历史。闲置 60 秒自动取消。'
    : '碰撞可改变旧骰点数。由控制浏览器模拟，不保证等概率。';
  progress.hidden = !remote && !table;
  if (observed) {
    const faces = remote.faces.join('、');
    progress.textContent = '另一端控制中 · 第 ' + remote.batch + ' 批 · ' +
      (remote.rolling ? '滚动中' : '可见面 ' + faces);
  } else if (table) {
    progress.textContent = table.running
      ? '同桌投掷中 · 排队 ' + table.queue.length + ' 批'
      : '第 ' + table.batch + ' 批已稳定 · 可见面 ' + table.faces.join('、') +
        (table.variance ? ' · 碰撞偏差按设备点数结算' : '');
  }
  controls();
}

function releaseTable() {
  if (!table) return;
  table = null;
  pendingTable?.({ error: '骰局已取消' });
  tray.release();
  tableControls();
  if (snapshot) present(true);
}

function tableRequest(action, fields = {}) {
  if (pendingTable || socket?.readyState !== WebSocket.OPEN) {
    throw Error('控制连接不可用');
  }
  const msg = { action, roundId: table.key, batch: table.batch, ...fields };
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      if (pendingTable) disconnect();
      run(refresh);
    }, 16000);
    pendingTable = (reply) => {
      clearTimeout(timer);
      pendingTable = null;
      if (reply.error) reject(Error(reply.error));
      else resolve(reply);
    };
    try {
      socket.send(JSON.stringify(msg));
    } catch {
      pendingTable({ error: '控制连接已关闭' });
    }
  });
}

function abandonTable() {
  // A closed transport invalidates even a simulation still awaiting a reply.
  if (!table) return;
  disconnect();
  run(refresh);
}

async function addBatch() {
  const count = $('batchCount').valueAsNumber;
  const sides = Number($('size').value.slice(1));
  const bodies = count * (sides === 100 ? 2 : 1);
  if (!Number.isInteger(count) || count < 1 || bodies + (table?.used || 0) > 20)
    throw Error('请核对数量，同桌最多 20 个实体');
  if (table?.queue.length >= 8) throw Error('已有 8 批等待投掷');
  table ??= {
    source: $('settlement').value, batch: 0, used: 0, dice: [], queue: [],
  };
  const current = table;
  current.queue.push({ sides, count });
  current.used += bodies;
  if (current.running) return tableControls();
  current.running = true;
  tableControls();
  try {
    if (!current.key) {
      const start = await tableRequest('begin', {
        generation: snapshot.generation,
        revision: snapshot.revision,
        source: current.source,
      });
      if (table !== current) return;
      current.key = start.roundId;
      current.scene = await tray.openTable();
    }
    while (current.queue.length && table === current) {
      const next = await tableRequest('add', current.queue.shift());
      if (table !== current) return;
      current.batch = next.batch;
      const result = await tray.settleBatch(
        current.scene, current.dice, next.addition, current.source
      );
      if (table !== current) return;
      const reply = await tableRequest('settle', { faces: result.faces });
      current.dice.push(...next.addition);
      current.variance ||= reply.different.length > 0;
      current.faces = result.faces;
    }
    current.running = false;
    tableControls();
  } catch (err) {
    if (table !== current) return;
    abandonTable();
    throw Error('未完成结算，骰局已取消。请检查 3D 支持及连接。');
  }
}

async function commitTable() {
  if (!table || table.running) return;
  table.finishing = table.running = true;
  tableControls();
  try {
    await tableRequest('finish');
  } finally {
    releaseTable();
    await refresh();
  }
  openPage('details');
}

$('appendBatch').onclick = () => run(addBatch);
$('commitTable').onclick = () => run(commitTable);
$('cancelTable').onclick = abandonTable;
$('settlement').onchange = tableControls;

async function roll() {
  if (table || snapshot?.interactive) return;
  await locked(async () => {
    await save();
    const req = (pendingRoll ||= {
      requestId: newId(),
      revision: snapshot.revision,
      generation: snapshot.generation,
      renderMode: mode,
    });
    entering = req.requestId;
    try {
      await api('roll', req);
      pendingRoll = null;
      await refresh();
      openPage('details');
    } catch (e) {
      if (e.message.includes('刷新')) pendingRoll = null;
      throw e;
    }
  });
}

async function history(start) {
  const epoch = ++pageEpoch;
  const result = await api('history?cursor=' + start);
  if (epoch !== pageEpoch || !snapshot) return;
  cursor = start;
  $('entries').replaceChildren();
  for (const r of result.items) {
    const row = element('div', '', 'item');
    row.append(
      element('strong', label(r.configSnapshot) + ' = ' + r.total),
      element('span', new Date(r.timestamp * 1000).toLocaleString(), 'small'),
      action('复用', () => {
        applyDraft(r.configSnapshot);
        window.scrollTo(0, 0);
      })
    );
    const d = document.createElement('details');
    const info = element('div', '');
    d.append(element('summary', physical(r)), info);
    d.ontoggle = () => {
      if (d.open) details(info, r);
    };
    row.append(d);
    $('entries').append(row);
  }
  if (!result.items.length) $('entries').textContent = '暂无记录';
  $('more').hidden = !result.next;
  $('more').onclick = () => run(() => history(result.next));
}

function openPage(name) {
  page = name;
  all('[data-page]').forEach((b) => {
    const active = b.dataset.page === page;
    $(b.dataset.page).hidden = !active;
    b.classList.toggle('on', active);
  });
  if (name === 'history') run(() => history(0));
  if (name === 'analysis') drawChart();
}

function drawChart() {
  if (!plotted || page !== 'analysis' || !snapshot) return;
  const r = plotted;
  const target = r.target;
  $('chart').replaceChildren();
  const width = Math.max($('chart').clientWidth, r.points.length * 8, 240);
  const chart = d3
    .select('#chart')
    .append('svg')
    .attr('width', width)
    .attr('height', 182);
  const x = d3
    .scaleBand(
      r.points.map((p) => p[0]),
      [0, width]
    )
    .padding(0.12);
  const y = d3.scaleLinear([0, d3.max(r.points, (d) => d[1])], [150, 6]);
  chart
    .selectAll('rect')
    .data(r.points)
    .join('rect')
    .attr('x', (d) => x(d[0]))
    .attr('y', (d) => y(d[1]))
    .attr('width', x.bandwidth())
    .attr('height', (d) => 150 - y(d[1]))
    .attr('rx', 2)
    .attr('fill', (d) => (d[0] >= target ? '#117b6c' : '#a8bec3'))
    .append('title')
    .text(
      (d) =>
        d[0] +
        ' · ' +
        (100 * d[1]).toFixed(4) +
        '% (' +
        d[2] +
        '/' +
        r.denominator +
        ')'
    );
  chart
    .append('g')
    .attr('transform', 'translate(0,150)')
    .call(
      d3
        .axisBottom(x)
        .tickValues(
          x
            .domain()
            .filter((_, i) => i % Math.max(1, Math.ceil(46 / x.step())) === 0)
        )
    );
}
if (window.ResizeObserver) new ResizeObserver(drawChart).observe($('chart'));

async function calculate() {
  plotted = null;
  const rule = readEditor();
  const target = Number($('target').value);
  $('calculate').disabled = true;
  $('summary').textContent = '正在计算…';
  $('chart').replaceChildren();
  $('exact').textContent = '';
  try {
    const r = await api('probability', { rule, target });
    if (!snapshot || JSON.stringify(rule) !== JSON.stringify(readEditor()))
      return;
    $('summary').textContent =
      '范围 ' +
      r.min +
      ' ～ ' +
      r.max +
      '　期望 ' +
      r.mean.toFixed(3) +
      '　达成率 ' +
      (100 * r.chance).toFixed(3) +
      '%';
    $('exact').textContent =
      '精确概率 ' + r.exact + '　精确期望 ' + r.meanExact;
    plotted = r;
    drawChart();
  } catch (e) {
    $('summary').textContent = e.message;
  } finally {
    $('calculate').disabled = false;
  }
}

function setMode(next) {
  mode = next === 'web3d' ? next : 'web2d';
  localStorage.setItem('dice-mode', mode);
  all('[data-mode]').forEach((b) =>
    b.classList.toggle('on', b.dataset.mode === mode)
  );
  if (snapshot) present(true);
}

$('groups').oninput = mark;
$('modifier').oninput = mark;
document.querySelector('.controls').addEventListener('click', (e) => {
  const button = e.target.closest('[data-delta]');
  if (!button) return;
  const input = button.parentElement.querySelector('input');
  input.value = Math.max(
    input.id === 'modifier' ? -10000 : 1,
    Math.min(
      input.id === 'modifier' ? 10000 : 100,
      Number(input.value) + Number(button.dataset.delta)
    )
  );
  mark();
});
$('shortcut').onsubmit = (e) => {
  e.preventDefault();
  run(async () =>
    applyDraft(await api('parse', { expression: $('expression').value }))
  );
};
$('add').onclick = () =>
  run(() => {
    const r = readEditor();
    r.groups.push({ count: 1, sides: 6 });
    applyDraft(r);
  });
function openPresetsDialog() {
  if (editConflict) {
    flash('请先还原以获取新配置');
    return;
  }
  presetsOpener = document.activeElement;
  $('presetMsg').textContent = '';
  $('presets').showModal();
  $('name').focus();
}

function closePresetsDialog() {
  if ($('presets').open) $('presets').close();
  if (presetsOpener && typeof presetsOpener.focus === 'function' && presetsOpener.isConnected) {
    presetsOpener.focus();
  }
  presetsOpener = null;
}

$('preset').onclick = openPresetsDialog;
$('presets').addEventListener('close', () => {
  if (presetsOpener && typeof presetsOpener.focus === 'function' && presetsOpener.isConnected) {
    presetsOpener.focus();
  }
  presetsOpener = null;
});
$('create').onsubmit = (e) => {
  e.preventDefault();
  run(() =>
    locked(async () => {
      const name = $('name').value.trim();
      if (!name || draft.presets.some((x) => x.name === name))
        throw Error('请填写不重复的名称');
      draft.presets.push({ name, rule: readEditor() });
      mark();
      try {
        await save();
      } catch (err) {
        draft.presets.pop();
        pendingSave = null;
        throw err;
      }
      $('name').value = '';
      closePresetsDialog();
    })
  );
};
$('save').onclick = () => run(() => locked(save));
$('reset').onclick = resetDraft;
$('roll').onclick = () => run(roll);
$('prefs').onclick = () => openSettings('runtime');

async function clearHistoryWithConfirm() {
  const ok = await window.uiShell.confirm({
    title: '永久清空掷骰历史',
    summary: '永久清空本设备的全部掷骰历史？配置、预设和日志会保留。',
    confirmText: '确认清空',
    danger: true,
  });
  if (!ok) return;
  await api('history/clear', {
    confirm: true,
    generation: snapshot.generation,
    last: snapshot.latest?.roundId,
  });
  await refresh();
  flash('历史已清空');
}

$('clear').onclick = () => run(clearHistoryWithConfirm);
$('calculate').onclick = calculate;
$('first').onclick = () => run(() => history(0));
$('retry').onclick = () => run(refresh);
all('[data-close]').forEach(
  (b) => (b.onclick = () => closePresetsDialog())
);
all('[data-mode]').forEach((b) => (b.onclick = () => setMode(b.dataset.mode)));
all('[data-page]').forEach((b) => (b.onclick = () => openPage(b.dataset.page)));
initSettingsDrawer();
motionInput.checked = motion =
  localStorage.getItem('dice-motion') === null
    ? !matchMedia('(prefers-reduced-motion:reduce)').matches
    : localStorage.getItem('dice-motion') === 'true';
motionInput.onchange = () => {
  motion = motionInput.checked;
  localStorage.setItem('dice-motion', String(motion));
  if (snapshot) present(true);
};
document.addEventListener('keydown', (e) => {
  if (
    e.code === 'Space' &&
    !e.repeat &&
    e.target === document.body &&
    snapshot &&
    !appStopped &&
    !document.querySelector('dialog[open]')
  ) {
    e.preventDefault();
    run(roll);
  }
});
document.addEventListener('visibilitychange', () => {
  if (appStopped) return;
  if (document.hidden) disconnect();
  else run(refresh);
});
window.addEventListener('pageshow', (e) => {
  if (e.persisted && !appStopped) run(refresh);
});
window.addEventListener('pagehide', () => {
  disconnect();
  endLoginWait();
  tray.release();
  shown = null;
});
setMode(localStorage.getItem('dice-mode'));
openPage('details');
fetch('/access')
  .then((r) => r.json())
  .then(({ port }) => {
    const url = new URL('/', location.origin);
    url.port = String(port);
    $('oem').href = url.href;
  })
  .catch(() => {});
run(refresh);
