'use strict';
const $ = id => document.getElementById(id);
const form = (id, key) => $(id).elements.namedItem(key);
const node = (tag, value, cls) => {
  const el = document.createElement(tag);
  if (value != null) el.textContent = value;
  if (cls) el.className = cls;
  return el;
};
const quality = {
  ok: '在线',
  fallback: '浏览器接管',
  offline: '离线',
  stale: '数据过期',
  waiting: '等待采样',
  denied: '未授权',
  unsupported: '不支持',
  invalid: '采样失败',
  timeout: '超时',
};
const platforms = {
  local: '本机',
  windows: 'Windows',
  linux: 'Linux',
  macos: 'macOS',
  ios: 'iOS',
  android: 'Android',
};
const labels = [
  'CPU',
  '内存',
  '磁盘空间',
  'GPU',
  'NPU',
  '温度',
  '网络接收',
  '网络发送',
  '磁盘读取',
  '磁盘写入',
];
let state,
  active = 'local',
  tab = 'overview',
  second = '',
  info = {},
  compare = {},
  replay = null;
let updating = false,
  socket,
  poll,
  signIn = false,
  storage = false,
  appStopped = false,
  savingRuntime = false,
  timer,
  sortKey = 'cpuPct',
  descending = true;
const charts = new Map();
const dialogOpeners = new WeakMap();

const alertBanner = window.uiShell.createAlertBanner(() => openSettings('storage'));
$('alertHost').append(alertBanner.el);

let drawer, runtimeSection, webPortHost, storageHost, checksHost, physicalSelect;

function openDialog(dialog) {
  dialogOpeners.set(dialog, document.activeElement);
  if (!dialog.open) dialog.showModal();
}

function closeDialog(dialog) {
  if (dialog.open) dialog.close();
}

for (const d of document.querySelectorAll('dialog')) {
  d.addEventListener('close', () => {
    const opener = dialogOpeners.get(d);
    if (opener && typeof opener.focus === 'function' && opener.isConnected) {
      opener.focus();
    }
    dialogOpeners.delete(d);
  });
}

function initSettingsDrawer() {
  drawer = window.uiShell.createSettingsDrawer({
    appName: 'Monitor',
    onQuit: () => guarded(requestQuit)(),
    onTabChange(group) {
      if (group === 'web' && state) {
        window.webPortEditor?.(state.webAccess, request, webPortHost);
      }
      if (group === 'storage' || group === 'startup') {
        window.storageView?.refresh?.();
      }
    },
  });

  runtimeSection = window.uiShell.createRuntimeSection({
    exitRuleText:
      '后台关闭时，普通监控在无触屏且最后网页断开 30 秒后停止。倒计时和已触发的定时录制临时保留后台至封存完成。',
    onToggle: (field, nextVal, meta) => {
      if (!state || savingRuntime || appStopped) return;
      guarded(async () => {
        const ok = await window.uiShell.confirm({
          ...meta,
          confirmText: '确认保存',
          onConfirm: async () => {
            savingRuntime = true;
            updateDrawerState();
            try {
              await request('settings', {
                revision: state.revision,
                [field]: nextVal,
              });
              await update();
              notice('运行设置已保存');
            } finally {
              savingRuntime = false;
              updateDrawerState();
            }
          },
        });
        if (!ok) updateDrawerState();
      })();
    },
  });
  drawer.panels.runtime.append(runtimeSection.el);

  const webCard = node('div', null, 'ui-drawer-card');
  webCard.append(
    node('h3', '访问与端口'),
    node('p', '当前管理地址：' + location.origin),
    node('p', '浏览器采集入口：' + location.origin + '/report'),
  );
  webPortHost = document.createElement('div');
  webPortHost.id = 'webPort';
  webCard.append(webPortHost);
  drawer.panels.web.append(webCard);

  storageHost = document.createElement('div');
  storageHost.id = 'storageBox';
  drawer.panels.storage.append(storageHost);

  checksHost = document.createElement('div');
  checksHost.id = 'startupBox';
  drawer.panels.startup.append(checksHost);

  const featCard = node('div', null, 'ui-drawer-card');
  featCard.append(node('h3', '监控配置与快捷入口'));
  const physBox = node('div', null, 'monitor-field');
  const physLabel = node('label', '当前物理连接的 KVM 设备');
  physicalSelect = document.createElement('select');
  physicalSelect.id = 'physicalSelect';
  physLabel.htmlFor = 'physicalSelect';
  const savePhysBtn = node('button', '保存物理连接', 'primary');
  savePhysBtn.type = 'button';
  savePhysBtn.onclick = guarded(async () => {
    if (!state) return;
    await request('settings', {
      revision: state.revision,
      physical: physicalSelect.value,
    });
    await update();
    notice('物理连接设备已更新');
  });
  physBox.append(physLabel, physicalSelect, savePhysBtn);
  featCard.append(physBox);

  const shortcuts = node('div', null, 'monitor-shortcuts');
  const mkBtn = (label, fn) => {
    const b = node('button', label);
    b.type = 'button';
    b.onclick = guarded(fn);
    return b;
  };
  shortcuts.append(
    mkBtn('编辑当前设备', () => {
      drawer.close();
      if (current()) edit(current());
    }),
    mkBtn('设备配对', () => {
      drawer.close();
      const d = current();
      if (!d || d.id === 'local') {
        notice('请先选择一台被控设备再配对');
        return;
      }
      openPairingDialog();
    }),
    mkBtn('添加被控设备', () => {
      drawer.close();
      edit({ platform: 'linux', intervalMs: 5000, processSeconds: 30 });
    }),
    mkBtn('录制计划与日历', () => {
      drawer.close();
      switchTab('history');
      const cal = $('calendar');
      if (cal) {
        cal.open = true;
        cal.scrollIntoView({ behavior: 'smooth' });
      }
    }),
  );
  featCard.append(shortcuts);
  drawer.panels.features.append(featCard);

  const maintCard = node('div', null, 'ui-drawer-card');
  maintCard.append(
    node('h3', '设备诊断与维护'),
    node('p', '重新采集当前设备的硬件与系统信息，或管理监控历史记录。'),
  );
  const maintBtns = node('div', null, 'monitor-shortcuts');
  maintBtns.append(
    mkBtn('重新采集硬件', async () => {
      await request('refresh', { id: active });
      notice('已请求重新采集');
    }),
    mkBtn('查看监控记录', () => {
      drawer.close();
      switchTab('history');
    }),
  );
  maintCard.append(
    maintBtns,
    node('p', '卸载应用会保留监控历史记录；卸载、删除配置或离线恢复请在设备触屏「设置 → 应用维护」执行。'),
  );
  drawer.panels.maintenance.append(maintCard);
}

function updateDrawerState() {
  if (!state || !drawer) return;
  window.webPortEditor?.(state.webAccess, request, webPortHost);
  runtimeSection.update({
    autoStartEnabled: state.autoStartEnabled,
    backgroundEnabled: state.backgroundEnabled,
    webClients: state.webClients,
    panelOpen: state.panelOpen,
    disabled: savingRuntime || appStopped,
  });
  choices(
    physicalSelect,
    [['', '未指定'], ...state.devices.slice(1).map(v => [v.id, v.name])],
    state.physical || '',
  );
}

function openSettings(group = 'runtime') {
  if (!drawer || appStopped) return;
  drawer.open(group);
  updateDrawerState();
}

function enterStopped(detail = '') {
  if (appStopped) return;
  appStopped = true;
  clearTimeout(poll);
  clearTimeout(timer);
  window.waitForLogin?.(false);
  if (socket) {
    socket.onclose = socket.onmessage = null;
    socket.close();
    socket = null;
  }
  if (storage) {
    window.storageView?.stop?.();
    storage = false;
  }
  for (const d of document.querySelectorAll('dialog[open]')) d.close();
  $('connection').textContent = '已完全退出';
  window.uiShell.showStopped('Monitor', detail);
}

async function requestQuit() {
  if (!state || appStopped) return;
  const timedActive = !!(state.remaining && state.recording);
  const activeTask = timedActive
    ? `${state.timerMode === 'scheduled' ? '定时录制' : '倒计时录制'}进行中（剩 ${state.remaining} 秒）`
    : state.recording
      ? '正在持续存储监控记录'
      : state.running
        ? '正在实时监控采集'
        : '空闲';
  const impacts = [
    `当前任务：${activeTask}`,
    `在线网页：${state.webClients ?? 1} 个（所有网页将断开并停止自动重连）`,
    '停止全部采集任务及被控设备连接，并封存当前监控记录。',
  ];
  if (timedActive) {
    impacts.push(
      '当前倒计时或已触发预约将提前结束并保存已有内容，执行记录标记为用户取消；未来预约继续保留。',
    );
  }
  impacts.push('保留开机自启、后台偏好、设备配置与历史监控记录。');
  await window.uiShell.confirm({
    title: '确认完全退出 Monitor',
    summary: '主动结束本次运行，跳过 30 秒等待和后台常驻规则。',
    impacts,
    confirmText: '确认完全退出',
    danger: true,
    onConfirm: async () => {
      await request('quit', {
        confirm: true,
        serviceInstance: state.serviceInstance,
      });
      enterStopped();
    },
  });
}

function stamp(ms) {
  return ms ? new Date(ms).toLocaleString('zh-CN', { hour12: false }) : '等待采样';
}
function bytes(x) {
  if (!Number.isFinite(x)) return '—';
  let i = 0;
  while (Math.abs(x) >= 1024 && i < 4) {
    i++;
    x /= 1024;
  }
  return x.toFixed(1) + ' ' + ['B', 'KiB', 'MiB', 'GiB', 'TiB'][i];
}
function unit(i, x) {
  if (!Number.isFinite(x)) return '—';
  return i < 6 ? x.toFixed(1) + (i === 5 ? ' °C' : '%') : bytes(x) + '/s';
}
function notice(text) {
  clearTimeout(timer);
  $('notice').textContent = text;
  $('notice').hidden = !text;
  if (text) timer = setTimeout(() => { $('notice').hidden = true; }, 6000);
}
async function request(op, data = {}) {
  const res = await fetch('/api/v1/' + op, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Monitor': '1' },
    body: JSON.stringify(data),
  });
  if (res.status === 401) {
    signIn = true;
    window.waitForLogin(true);
    document.querySelector('main').hidden = true;
    $('settingsBtn').hidden = true;
    for (const d of document.querySelectorAll('dialog[open]')) d.close();
    if (storage) {
      window.storageView.stop();
      storage = false;
    }
    $('connection').textContent = '等待登录';
    const endpoint = await (await fetch('/access')).json();
    const link = node('a', '在原厂页面登录');
    const target = new URL('/', location.href);
    target.port = endpoint.port;
    link.href = target.href;
    link.target = '_blank';
    link.rel = 'noopener';
    clearTimeout(timer);
    $('notice').replaceChildren(
      link,
      '，然后回到 Monitor。请核对触屏上的证书指纹。',
    );
    $('notice').hidden = false;
    throw new Error('登录失效');
  }
  if (!res.ok) throw new Error((await res.json()).error || '操作失败');
  if (op === 'export') return res;
  return res.json();
}
function guarded(fn) {
  return async ev => {
    ev?.preventDefault?.();
    try {
      await fn(ev);
    } catch (e) {
      if (!signIn && !appStopped) notice(e.message);
    }
  };
}
function click(id, fn) {
  $(id).onclick = guarded(fn);
}
function choices(el, values, selected) {
  const options = JSON.stringify(values);
  if (el.dataset.options !== options) {
    el.replaceChildren(...values.map(([k, v]) => new Option(v, k)));
    el.dataset.options = options;
  }
  el.value = selected;
}
function current() {
  return state.devices.find(d => d.id === active);
}
function select(key) {
  replay = null;
  info = {};
  active = key;
  if (key === second) second = '';
  switchTab('overview');
}
function switchTab(name) {
  tab = name;
  for (const btn of document.querySelectorAll('[data-tab]')) {
    const on = btn.dataset.tab === name;
    btn.setAttribute('aria-selected', on);
    $(btn.dataset.tab).hidden = !on;
  }
  if (tab === 'history') guarded(historyList)();
  render();
  update();
}
for (const b of document.querySelectorAll('[data-tab]')) {
  b.onclick = () => switchTab(b.dataset.tab);
}
for (const b of document.querySelectorAll('[data-close]')) {
  b.onclick = () => closeDialog(b.closest('dialog'));
}

function connect() {
  if (appStopped || document.hidden || (socket && socket.readyState <= 1)) return;
  socket = new WebSocket('wss://' + location.host + '/live');
  socket.onmessage = ev => {
    if (ev.data === 'refresh') {
      update();
      return;
    }
    try {
      const msg = JSON.parse(ev.data);
      if (msg?.type === 'quit') {
        enterStopped(msg.quitDetail || '');
        return;
      }
    } catch {}
    update();
  };
  socket.onclose = event => {
    if (socket === event.target) socket = null;
    if (appStopped || event?.code === 4000) enterStopped();
  };
}
let refreshPending = false;
async function update() {
  if (document.hidden || appStopped) return;
  if (updating) {
    refreshPending = true;
    return;
  }
  refreshPending = false;
  clearTimeout(poll);
  updating = true;
  try {
    const result = await request('state');
    if (appStopped) return;
    if (signIn) {
      signIn = false;
      notice('');
    }
    state = result;
    window.waitForLogin(false);
    if (!current()) {
      active = 'local';
      info = {};
    }
    if (!state.devices.some(x => x.id === second)) second = '';
    connect();
    if (!storage) {
      window.storageView.checks(force =>
        force ? request('startupRecheck', {}) : request('startup'),
      );
      window.storageView.start(
        () => request('storage'),
        guarded(async text => {
          const ok = await window.uiShell.confirm({
            title: '清空诊断日志',
            summary: text || '清空本应用诊断日志？保留监控历史和设备配置。',
            confirmText: '确认清空',
            danger: true,
          });
          if (ok) {
            notice(
              window.storageView.cleared(
                await request('clearLogs', { confirm: true }),
              ),
            );
          }
        }).bind(null),
        {
          storageContainer: storageHost,
          checksContainer: checksHost,
          onAlert: (messages, critical) => alertBanner.update(messages, critical),
        },
      );
      storage = true;
    }
    if (!replay && tab !== 'history') {
      const key = active,
        other = second,
        selectedView = tab;
      const [one, two] = await Promise.all([
        request('detail', { id: key, view: tab }),
        other && request('detail', { id: other, view: 'series' }),
      ]);
      if (
        key === active &&
        other === second &&
        selectedView === tab &&
        !replay
      ) {
        info = { ...info, ...one };
        compare = two || {};
      }
    }
    document.querySelector('main').hidden = false;
    $('settingsBtn').hidden = false;
    render();
  } catch (e) {
    if (!signIn && !appStopped) {
      $('connection').textContent = '等待重连';
      notice(e.message);
    }
  } finally {
    updating = false;
    if (!document.hidden && !appStopped) {
      poll = setTimeout(update, signIn ? 3500 : refreshPending ? 120 : 1500);
    }
  }
}
document.addEventListener('visibilitychange', () => {
  clearTimeout(poll);
  if (appStopped) return;
  if (document.hidden) socket?.close();
  else update();
});
window.addEventListener('pageshow', () => {
  if (!appStopped) update();
});
const updateCalendar = window.recordCalendar(
  data => request('schedule', data),
  update,
);
function render() {
  if (!state) return;
  updateDrawerState();
  updateCalendar(state);
  $('scheduleNotice').textContent = state.unreadFailures
    ? ''
    : state.scheduleNotice || '';
  const d = current(),
    playing = !!replay;
  $('count').textContent = state.devices.length + ' 台';
  $('add').disabled = state.devices.length >= 11;
  $('run').textContent = state.running ? '停止监控' : '启动监控';
  const mode = state.recordError
    ? '存储异常'
    : state.recording
      ? state.remaining
        ? (state.timerMode === 'scheduled' ? '定时录制 ' : '倒计时 ') +
          state.remaining +
          's'
        : '正在存储'
      : state.running
        ? '纯监控'
        : '已停止';
  $('rec').setAttribute('aria-checked', String(state.storeDataEnabled));
  $('rec').textContent =
    '存储监控数据 · ' + (state.storeDataEnabled ? '开' : '关');
  $('rec').classList.toggle('active', !!state.recording);
  $('connection').textContent = mode + ' · 错过 ' + state.missed + ' 次';
  if (state.recordError) notice(state.recordError);
  else if (state.storageReview)
    notice('旧版开机记录已关闭。请按需重新开启存储监控数据。');
  $('devices').replaceChildren(
    ...state.devices.map(v => {
      const peer = node(
        'button',
        null,
        'peer ' +
          (state.running ? v.quality : '') +
          (v.id === active ? ' chosen' : ''),
      );
      peer.type = 'button';
      peer.append(
        node('i'),
        node('b', v.name),
        node(
          'small',
          platforms[v.platform] +
            ' · ' +
            (state.running ? quality[v.quality] : '已停止') +
            (v.id === state.physical ? ' · KVM' : ''),
        ),
      );
      peer.onclick = () => select(v.id);
      return peer;
    }),
  );
  const now = info.latest || {};
  $('pair').hidden = d.id === 'local' || playing;
  $('edit').hidden = playing;
  $('name').textContent = playing ? now.name || '记录回放' : d.name;
  $('source').textContent =
    (playing ? '历史' : platforms[d.platform]) +
    '  /  ' +
    (now.source || d.source || '等待').toUpperCase() +
    '  ·  ' +
    (now.intervalMs || d.intervalMs) +
    ' ms';
  $('replay').hidden = !playing;
  $('refresh').hidden = playing;
  const status = playing ? now.quality : state.running ? d.quality : 'stopped';
  $('updated').textContent =
    stamp(now.timeMs) +
    '  ·  ' +
    (status === 'stopped' ? '已停止' : quality[status] || '—') +
    '  ·  ' +
    (now.durationMs ?? '—') +
    ' ms';
  const stats = playing ? now : d,
    evidence = [];
  if (stats.primaryError)
    evidence.push('主通道' + (quality[stats.primaryError] || '异常'));
  if (stats.lastSuccessMs)
    evidence.push('最近成功 ' + stamp(stats.lastSuccessMs));
  if (stats.recoveredAtMs) evidence.push('恢复 ' + stamp(stats.recoveredAtMs));
  if (stats.missedSamples != null)
    evidence.push('漏采 ' + stats.missedSamples + ' 次');
  if (stats.failedSamples != null)
    evidence.push('未取得样本 ' + stats.failedSamples + ' 次');
  $('sampleStatus').textContent = evidence.join(' · ');
  $('sampleStatus').hidden = !evidence.length;
  if ($('pairing').open) {
    $('pairProgress').textContent = state.iosPins[active]
      ? '请在设备输入 ' + state.iosPins[active]
      : {
          waiting: '等待设备确认',
          paired: '已完成配对',
          failed: '配对失败，请检查设备权限、端口和网络',
        }[state.pairing[active]] ||
        (state.pairedBrowser.includes(active) ? '浏览器已连接' : '');
  }
  const list = playing
    ? Object.entries(replay).map(([id, x]) => [id, x.latest?.name || id])
    : state.devices.map(v => [v.id, v.name]);
  if (playing)
    choices($('replayDevice'), list, info.latest?.device || list[0]?.[0]);
  choices(
    $('compare'),
    [
      ['', '不对比'],
      ...list.filter(([id]) => id !== (playing ? info.latest?.device : active)),
    ],
    second,
  );
  if (tab === 'overview') {
    drawCharts();
    pairs(
      $('metrics'),
      status === 'stale' ? { 状态: 'stale' } : { ...now.metrics, ...now.missing },
    );
  } else if (tab === 'hardware') hardware();
  else if (tab === 'process') processes();
}
function flatten(obj, prefix = '', result = []) {
  for (const [key, x] of Object.entries(obj || {})) {
    const name = prefix ? prefix + ' › ' + key : key;
    if (x && typeof x === 'object') flatten(x, name, result);
    else result.push([name, x]);
  }
  return result;
}
function pairs(el, obj, filter = '') {
  const entries = flatten(obj).filter(
    row => !filter || row.join(' ').toLowerCase().includes(filter),
  );
  el.replaceChildren(
    ...entries.flatMap(([k, v]) => [
      node('span', k),
      node(
        'code',
        { limited: '浏览器权限受限', unavailable: '当前未提供', ...quality }[
          v
        ] || String(v ?? '—'),
      ),
    ]),
  );
  if (!entries.length) el.append(node('span', '暂无数据'));
}
function hardware() {
  const h = info.inventory || {},
    filter = $('filter').value.toLowerCase();
  $('hardwareTime').textContent =
    stamp(h.timeMs) + ' · ' + (quality[h.quality] || '等待配置');
  const opened = new Set(
    [...document.querySelectorAll('#inventory details[open] summary')].map(
      n => n.textContent,
    ),
  );
  const rows = [];
  for (const [key, data] of Object.entries(h.hardware || {})) {
    const item = node('details'),
      panel = node('div', null, 'pairs');
    pairs(panel, typeof data === 'object' ? data : { [key]: data }, filter);
    if (filter && panel.childNodes.length === 1) continue;
    item.open = !!filter || opened.has(key) || (!opened.size && !rows.length);
    item.append(node('summary', key), panel);
    rows.push(item);
  }
  $('inventory').replaceChildren(
    ...(rows.length ? rows : [node('p', '没有可显示的硬件信息')]),
  );
}
$('filter').oninput = hardware;
$('window').onchange = drawCharts;
function processes() {
  const p = info.process || {},
    match = $('match').value.toLowerCase();
  const rows = (p.rows || []).filter(r =>
    [r.pid, r.name].join(' ').toLowerCase().includes(match),
  );
  $('procStatus').textContent = p.timeMs
    ? stamp(p.timeMs) + ' · ' + rows.length + ' 项 · ' + quality[p.quality]
    : '请在设备设置中开启进程采集';
  const keys = [
    ...new Set([
      'pid',
      'name',
      'cpuPct',
      'rssBytes',
      'state',
      'threads',
      ...rows.flatMap(Object.keys),
    ]),
  ];
  const tr = node('tr');
  for (const k of keys) {
    const th = node('th'),
      btn = node(
        'button',
        {
          name: '进程',
          cpuPct: 'CPU %',
          rssBytes: '内存',
          threads: '线程',
          state: '状态',
          pid: 'PID',
        }[k] || k,
      );
    btn.type = 'button';
    if (sortKey === k) btn.textContent += descending ? ' ↓' : ' ↑';
    btn.onclick = () => {
      descending = sortKey === k ? !descending : true;
      sortKey = k;
      processes();
    };
    th.append(btn);
    tr.append(th);
  }
  $('thead').replaceChildren(tr);
  const cmp = new Intl.Collator('zh-CN', { numeric: true });
  rows.sort(
    (a, b) => cmp.compare(a[sortKey] ?? '', b[sortKey] ?? '') * (descending ? -1 : 1),
  );
  $('tbody').replaceChildren(
    ...rows.map(r => {
      const tr = node('tr');
      for (const k of keys)
        tr.append(node('td', k.endsWith('Bytes') ? bytes(r[k]) : r[k] ?? '—'));
      return tr;
    }),
  );
}
$('match').oninput = processes;
$('compare').onchange = () => {
  second = $('compare').value;
  compare = replay?.[second] || {};
  drawCharts();
  update();
};

function chartPoints(rows, breaks) {
  const gaps = new Set(breaks || []),
    result = new Map();
  let prior;
  for (const row of rows) {
    if (gaps.has(row[0]) && row[0] > prior + 1)
      result.set(row[0] - 1, [row[0] - 1, ...labels.map(() => null)]);
    result.set(row[0], row);
    prior = row[0];
  }
  return result;
}
function drawCharts() {
  const first = info.series || [],
    other = second ? compare.series || [] : [];
  const a = chartPoints(first, info.breaks),
    b = chartPoints(other, compare.breaks);
  const xs = [...new Set([...a.keys(), ...b.keys()])]
    .sort((x, y) => x - y)
    .slice(-Number($('window').value));
  const times = xs.map(t => t / 1000);
  const sync = uPlot.sync('monitor');
  for (const i of [0, 1, 2, 5, 6, 7, 8, 9, 3, 4]) {
    let box = charts.get(i);
    if (!box) {
      const card = node('article', null, 'chart'),
        title = node('div', null, 'row');
      box = {
        plot: node('div', null, 'plot'),
        n: node('strong'),
        peer: node('em'),
        read: node('small', null, 'readout'),
      };
      title.append(node('h3', labels[i]), box.peer, box.n);
      card.append(title, box.plot, box.read);
      $('graphs').append(card);
      charts.set(i, box);
    }
    const stale = id =>
      !replay && state.devices.find(x => x.id === id)?.quality === 'stale';
    box.n.textContent = stale(active) ? '—' : unit(i, first.at(-1)?.[i + 1]);
    box.peer.textContent = second
      ? stale(second)
        ? '—'
        : unit(i, other.at(-1)?.[i + 1])
      : '';
    const data = [
      times,
      ...[a, b].map(rows => xs.map(t => (rows.has(t) ? rows.get(t)[i + 1] : undefined))),
    ];
    if (!data.slice(1).some(arr => arr.some(Number.isFinite))) {
      box.u?.destroy();
      box.u = null;
      box.plot.replaceChildren(node('p', '暂无有效采样'));
      continue;
    }
    const color = i === 0 ? '#74e0db' : '#205bc0',
      ink = i === 0 ? '#bdd1ec' : '#607895';
    const width = Math.max(180, box.plot.clientWidth);
    if (box.u) {
      box.u.setSize({ width, height: 125 });
      box.u.setData(data);
      continue;
    }
    box.plot.replaceChildren();
    const axes = {
      stroke: ink,
      font: '10px monospace',
      ticks: { show: false },
      grid: { stroke: i === 0 ? '#315176' : '#e7edf5', width: 1 },
    };
    box.u = new uPlot(
      {
        width,
        height: 125,
        padding: [8, 8, 0, 0],
        legend: { show: false },
        cursor: { sync: { key: sync.key }, drag: { x: false, y: false } },
        scales: { y: i < 5 ? { range: [0, 100] } : {} },
        axes: [
          {
            ...axes,
            space: 68,
            size: 24,
            grid: { show: false },
            values: (_, vals) =>
              vals.map(t =>
                new Date(t * 1000).toLocaleTimeString('zh-CN', {
                  hour12: false,
                }),
              ),
          },
          {
            ...axes,
            size: 45,
            values: (_, vals) =>
              vals.map(v => (i > 5 ? bytes(v).replace(' ', '') : Math.round(v))),
          },
        ],
        hooks: {
          setCursor: [
            u => {
              const j = u.cursor.idx;
              box.read.textContent =
                j == null
                  ? ''
                  : new Date(u.data[0][j] * 1000).toLocaleTimeString() +
                    '  ' +
                    unit(i, u.data[1][j]) +
                    (second ? ' / ' + unit(i, u.data[2][j]) : '');
            },
          ],
        },
        series: [
          {},
          { stroke: color, width: 1.8, fill: color + '19', points: { size: 4 } },
          { stroke: '#e19242', width: 1.7, points: { size: 4 } },
        ],
      },
      data,
      box.plot,
    );
  }
}
window.addEventListener('resize', () => {
  if (!document.hidden && tab === 'overview' && state) drawCharts();
});

click('settingsBtn', () => openSettings('runtime'));

click('run', async () => {
  if (state.running) {
    const ok = await window.uiShell.confirm({
      title: '停止监控',
      summary: '停止本次监控并封存正在写入的记录？',
      confirmText: '确认停止',
      danger: true,
    });
    if (!ok) return;
  }
  await request(state.running ? 'stop' : 'start');
  await update();
});

click('rec', async () => {
  if (!state.storeDataEnabled) {
    $('duration').dataset.revision = state.revision;
    openDialog($('record'));
    return;
  }
  const ok = await window.uiShell.confirm({
    title: '关闭存储监控数据',
    summary: '关闭存储并立即封存当前监控记录？',
    impacts: ['监控采集将继续运行，停止向磁盘写入新样本。'],
    confirmText: '确认关闭',
  });
  if (!ok) return;
  await request('finish', { revision: state.revision });
  await update();
  if (tab === 'history') await historyList();
});
$('duration').onsubmit = guarded(async () => {
  await request('record', {
    revision: +$('duration').dataset.revision,
    duration: +form('duration', 'duration').value,
  });
  closeDialog($('record'));
  await update();
});

const fields = k => form('editor', k);
function changePlatform(selected) {
  const p = fields('platform').value;
  const list =
    p === 'local'
      ? [['local', '本机']]
      : [
          [
            'auto',
            p === 'android'
              ? 'ADB 优先'
              : p === 'ios'
                ? '无线配对优先'
                : 'SSH 优先',
          ],
          ...(['android', 'ios'].includes(p)
            ? [
                [
                  p === 'android' ? 'adb' : 'ios',
                  p === 'android' ? '仅 ADB' : '仅无线配对',
                ],
              ]
            : [
                ['ssh', '仅 SSH'],
                ['prometheus', 'Prometheus'],
              ]),
          ['browser', '仅浏览器'],
        ];
  choices(fields('mode'), list, selected || list[0][0]);
  changeMode();
}
function changeMode() {
  const mode = fields('mode').value,
    p = fields('platform').value;
  const desktop = ['windows', 'linux', 'macos'].includes(p);
  const ssh = desktop && ['auto', 'ssh'].includes(mode);
  const prom = mode === 'prometheus';
  $('ssh').hidden = $('ssh').disabled = !ssh;
  $('prom').hidden = $('prom').disabled = !prom;
  $('endpoint').hidden = mode === 'browser' || p === 'local';
  $('portLabel').hidden = p === 'ios';
  fields('port').disabled = $('portLabel').hidden || $('endpoint').hidden;
  fields('port').value = ssh ? 22 : prom ? 9100 : '';
  $('portLabel').querySelector('span').textContent =
    p === 'android' ? '无线调试连接端口' : '端口';
  fields('intervalMs').min = p === 'local' ? 200 : 1000;
  fields('processes').disabled = prom || mode === 'browser';
  if (fields('processes').disabled) fields('processes').checked = false;
  $('hint').textContent =
    ssh && state?.sshIdentityBlocked
      ? '设备无法识别监控服务的本地用户，SSH 当前不可用。可使用浏览器上报或已配置的 Prometheus。'
      : mode === 'browser'
        ? '保存后进入配对，在被控端打开采集网页。'
        : p === 'android'
          ? '连接端口与配对端口不同。保存后进入配对。'
          : p === 'ios'
            ? '需要设备支持无线配对并开启开发者模式。'
            : ssh
              ? '请从被控端复制 SSH 主机公钥。密码加密保存，编辑时留空保留已有凭据。'
              : '';
}
fields('platform').onchange = () => changePlatform();
fields('mode').onchange = changeMode;
function edit(d) {
  $('editor').reset();
  $('editor').dataset.id = d.id || '';
  $('editor').dataset.revision = state.revision;
  fields('platform').disabled = !!d.id;
  fields('platform').options[0].disabled = d.id !== 'local';
  fields('platform').value = d.platform;
  changePlatform(d.mode);
  for (const k of [
    'name',
    'host',
    'port',
    'hostKey',
    'user',
    'path',
    'intervalMs',
    'processSeconds',
  ]) {
    if (d[k] != null) fields(k).value = d[k];
  }
  fields('processes').checked = !!d.processes;
  fields('tls').checked = d.tls !== false;
  fields('mapping').value = JSON.stringify(d.mapping || {});
  $('fp').textContent = d.fingerprint || '';
  $('public').hidden = !d.id;
  $('forget').hidden = !d.id || d.id === 'local';
  openDialog($('device'));
}
$('device').addEventListener('close', () => {
  fields('password').value = '';
  fields('bearer').value = '';
});
click('edit', () => edit(current()));
click('add', () =>
  edit({ platform: 'linux', intervalMs: 5000, processSeconds: 30 }),
);
function showKey(value) {
  if (!value) {
    notice('当前使用密码认证');
    return;
  }
  $('key').querySelector('textarea').value = value;
  openDialog($('key'));
}
click('public', async () =>
  showKey((await request('public', { id: $('editor').dataset.id })).public),
);
$('editor').onsubmit = guarded(async () => {
  const data = Object.fromEntries(new FormData($('editor')));
  const device = {
    ...data,
    platform: fields('platform').value,
    port: +data.port,
    processes: fields('processes').checked,
    intervalMs: +data.intervalMs,
    processSeconds: +data.processSeconds,
    tls: fields('tls').checked,
    mapping: JSON.parse(data.mapping || '{}'),
  };
  if (
    data.hostKey &&
    (data.hostKey !== current()?.hostKey ||
      fields('host').value !== current()?.host)
  ) {
    const ok = await window.uiShell.confirm({
      title: '核对 SSH 主机公钥',
      summary: '已通过受信渠道核对被控端 SSH 主机公钥？',
      confirmText: '已核对并保存',
    });
    if (!ok) return;
  }
  const target = $('editor').dataset;
  delete device.password;
  delete device.bearer;
  const reply = await request('device', {
    id: target.id,
    revision: +target.revision,
    device,
    ['password']: data.password,
    bearer: data.bearer,
    generateKey: fields('generateKey').checked,
  });
  closeDialog($('device'));
  active = reply.id;
  info = {};
  await update();
  if (data.hostKey && !data.password && (!target.id || data.generateKey)) {
    showKey((await request('public', { id: reply.id })).public);
  }
});
click('forget', async () => {
  const ok = await window.uiShell.confirm({
    title: '移除设备',
    summary: '移除设备和配对凭据？历史记录会保留。',
    confirmText: '确认移除',
    danger: true,
  });
  if (!ok) return;
  await request('removeDevice', {
    id: $('editor').dataset.id,
    revision: +$('editor').dataset.revision,
  });
  closeDialog($('device'));
  await update();
});
function openPairingDialog() {
  const d = current();
  $('url').textContent = location.origin + '/report';
  $('code').textContent = '';
  $('android').hidden = d.platform !== 'android' || d.mode === 'browser';
  $('ios').hidden = d.platform !== 'ios' || d.mode === 'browser';
  openDialog($('pairing'));
  render();
}
click('pair', openPairingDialog);
click('invite', async () => {
  $('code').textContent =
    (await request('invite', { id: active })).code + ' · 两分钟有效';
});
click('revoke', async () => {
  await request('revoke', { id: active });
  $('code').textContent = '已撤销';
});
$('android').onsubmit = guarded(async () => {
  await request('adbPair', {
    id: active,
    revision: state.revision,
    pairPort: +form('android', 'pairPort').value,
    code: form('android', 'code').value,
  });
  $('android').reset();
  await update();
});
click('ios', async () => {
  await request('iosPair', {
    id: active,
    revision: state.revision,
    local: location.hostname,
  });
  await update();
});
click('refresh', async () => {
  await request('refresh', { id: active });
  notice('已请求重新采集');
});

async function historyList() {
  const { sessions } = await request('history');
  choices(
    $('subset'),
    [['', '全部设备'], ...state.devices.map(d => [d.id, d.name])],
    '',
  );
  $('range').hidden = !sessions.length;
  $('sessions').replaceChildren(
    ...sessions.map((s, i) => {
      const item = node('label'),
        radio = node('input');
      radio.type = 'radio';
      radio.name = 'session';
      radio.value = s.id;
      radio.checked = i === 0;
      item.append(
        radio,
        node('span', stamp(s.startMs) + ' — ' + stamp(s.endMs)),
        node('small', bytes(s.bytes)),
      );
      return item;
    }),
  );
  if (!sessions.length)
    $('sessions').append(
      node('p', ' 暂无记录。开启“存储监控数据”保存当前监控。'),
    );
}
function query() {
  const params = {
    session: document.querySelector('[name=session]:checked').value,
    id: $('subset').value,
  };
  for (const field of ['startMs', 'endMs']) {
    const val = form('range', field).value;
    if (val) params[field] = new Date(val).getTime() + (field === 'endMs' ? 999 : 0);
  }
  return params;
}
click('delete', async () => {
  const ok = await window.uiShell.confirm({
    title: '永久删除记录',
    summary: '永久删除整次监控记录？此操作不可撤销。',
    confirmText: '确认删除',
    danger: true,
  });
  if (ok) {
    await request('delete', { session: query().session, confirm: true });
    await historyList();
  }
});
click('play', async () => {
  const data = await request('playback', query());
  const ids = Object.keys(data);
  if (!ids.length) {
    notice('所选时段没有数据');
    return;
  }
  replay = data;
  info = data[ids.includes(active) ? active : ids[0]];
  compare = {};
  second = '';
  $('replay').querySelector('span').textContent = '回放';
  switchTab('overview');
});
$('replayDevice').onchange = () => {
  info = replay[$('replayDevice').value];
  compare = {};
  second = '';
  render();
};
click('return', () => select(active));
$('range').onsubmit = guarded(async () => {
  const format = form('range', 'format').value;
  const response = await request('export', { ...query(), format });
  const link = node('a');
  link.download =
    'monitor.' + { jsonl: 'jsonl.gz', sqlite: 'sqlite', csv: 'zip' }[format];
  link.href = URL.createObjectURL(await response.blob());
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 60000);
});

initSettingsDrawer();
update();
