/** Same-origin control panel. Browser credentials live in accounts.js. */
import * as accounts from './accounts.js';
import {coordinate} from './realtime.js';
import {bytes, classifyLatency, nodeList} from './dashboard.js';

import * as monitor from './monitor.js';
import * as widgets from './components.js';
import {settings as externalSettings} from './external.js';

export {button, el, fold, input, job, label, line, modal, note, panel, preview,
        request, review, select, stack, state, toast, wrap};

const $ = (selector) => document.querySelector(selector);
const view = $('#view');
const modal = $('dialog');
const sides = {local: '本机', usb: 'USB', lan: '局域网'};
const modes = {rule: '规则', global: '全局', direct: '直连'};
const routes = {off: '不接管', tun: 'TUN', direct: '直连共享'};
const states = {stopped: '未启动', ready: '就绪', fault: '需恢复'};
let state;
let live;
let manageBrowser;
let activeUpload;
let notice;
let current = '总览';
let navigationId = 0;
let sessionId = 0;

let pairing = false;
let quitted = false;
let modalOpener = null;
let settingsDrawer;
let runtimeSection;
let alertBanner;
let webSummaryEl;
let webPortHost;
let storageHost;
let startupHost;
let usageInterval;

function el(tag, text = '', cls = '') {
  const node = document.createElement(tag);
  node.className = cls;
  node.textContent = text;
  return node;
}

function wrap(cls, ...items) {
  const node = el('div', '', cls);
  node.append(...items);
  return node;
}

const line = (...items) => wrap('line', ...items);
const stack = (...items) => wrap('stack', ...items);
const panel = (title, ...items) => wrap('panel', el('h2', title), ...items);
const note = (text) => el('p', text);
const pretty = (data) => el('pre', JSON.stringify(data, null, 2));
const values = (input) => input.value.trim().split(/[\s,，]+/).filter(Boolean);
const toBase64 = (array) => {
  let text = '';
  for (let n = 0; n < array.length; n += 8192) {
    text += String.fromCharCode(...array.subarray(n, n + 8192));
  }
  return btoa(text);
};

function toast(message) {
  clearTimeout(notice);
  const box = $('output');
  if (!state) return;
  (modal.open ? modal : document.body).append(box);
  box.textContent = message;
  box.hidden = false;
  notice = setTimeout(() => box.hidden = true, 4800);
}

function button(text, action, cls = '') {
  const node = el('button', text, cls);
  node.type = 'button';
  node.onclick = async () => {
    node.disabled = true;
    try {
      await action();
    } catch (err) {
      toast(err.message);
    } finally {
      node.disabled = false;
    }
  };
  return node;
}

function input(value = '', type = 'text') {
  const field = el(type === 'textarea' ? type : 'input');
  if (type !== 'textarea') field.type = type;
  if (type === 'checkbox') field.checked = !!value;
  else field.value = value;
  field.autocomplete = 'off';
  field.spellcheck = false;
  return field;
}

function select(items, value) {
  const field = el('select');
  for (const [id, title] of Object.entries(items)) {
    field.add(new Option(title, id, false, id === value));
  }
  return field;
}

function label(text, node) {
  const item = el('label', text);
  item.append(node);
  return item;
}

function fold(title, ...items) {
  const section = el('details');
  section.append(el('summary', title), stack(...items));
  return section;
}

function feedback(text = '', retry = false) {
  $('#pairFeedback').textContent = text;
  $('#pairFeedback').hidden = !text;
  $('#retrySession').hidden = !retry;
  $('#loginNow').disabled = pairing || retry;
  $('#pair button[type=submit]').disabled = pairing || retry;
}

const expiryMessages = {
  idle: '长时间未操作，登录已失效',
  absolute: '已达 48 小时登录上限',
  terminated: '设备已结束本次登录',
  logout: '已退出登录',
  revoked: '配对已撤销，请重新配对',
  replaced: '登录已更新，请刷新',
  offline: '暂时无法核验登录状态',
  signed_out: '登录已失效或服务已重新启动',
};

function expire(reason = 'signed_out', broadcast = true) {
  if (!state || quitted) return;
  logout(expiryMessages[reason] || expiryMessages.signed_out, reason, broadcast);
}

function logout(message = '', reason = '', broadcast = false) {
  ++sessionId;
  ++navigationId;
  pairing = false;
  activeUpload?.abort();
  live?.close(reason,broadcast);
  live = null;
  monitor.stop(true);
  widgets.clearHistory();
  if (!quitted && !reason) window.waitForLogin(true);
  else window.waitForLogin(false);
  window.storageView.stop();
  settingsDrawer?.close();
  settingsDrawer?.dialog.remove();
  settingsDrawer = runtimeSection = manageBrowser = null;
  webSummaryEl = webPortHost = startupHost = storageHost = alertBanner = null;
  modalOpener = null;
  for (const item of document.querySelectorAll('dialog[open]')) item.close();
  for (const item of document.querySelectorAll('.ui-confirm-dialog')) item.replaceChildren();
  $('output').hidden = true;
  $('output').textContent = '';
  document.body.append($('output'));
  $('#alertHost').replaceChildren();
  $('#shell').classList.remove('checking-auth');
  view.replaceChildren();
  $('#review').replaceChildren();
  state = null;
  $('#shell').hidden = true;
  $('#gate').hidden = quitted;
  $('#code').value = '';
  $('#browserName').value = '';
  $('#revision').textContent='';
  $('#title').textContent='';
  feedback(message);
  if (!quitted && reason) {
    history.replaceState(null,'',location.pathname);
    const reset=reason==='revoked'?accounts.forget():accounts.showIdentity();
    reset.then(()=>{
      if (state || quitted) return;
      $('#identityTitle').textContent = message;
      feedback('未提交的修改已清除。',reason==='offline');
      ($('#loginAgain').hidden?$('#code'):$('#loginNow')).focus();
    });
  } else if (!quitted) $('#code').focus();
}

function handleStopped(detail = '') {
  if (quitted) return;
  quitted = true;
  clearInterval(usageInterval);
  logout('', 'quit', true);
  for (const dialog of document.querySelectorAll('dialog[open]')) dialog.close();
  window.uiShell.showStopped('Clash', detail);
}

async function request(path, args, keepalive = false) {
  if (quitted) throw new Error('应用已退出');
  const session = sessionId;
  const options = {cache: 'no-store', redirect: 'error', keepalive};
  if (path==='monitor/snapshot' && current==='总览') {
    options.headers={'X-Clash-View':'summary'};
  }
  if (args) {
    options.method = 'POST';
    options.headers = {'Content-Type': 'application/json',
      'X-Clash-Proof': state?.proof || ''};
    options.body = JSON.stringify(args);
  }
  let response, result, timeout;
  if (['pair','status','session','login','login/challenge','realtime'].includes(path)) {
    const controller = new AbortController();
    timeout = setTimeout(() => controller.abort(), 12000);
    options.signal = controller.signal;
  }
  try {
    response = await fetch('/api/v1/' + path, options);
    result = await response.json().catch(() => null);
  } finally {
    clearTimeout(timeout);
  }
  if (quitted && path === 'stop' && response.ok) return result;
  if (session !== sessionId || quitted) throw new Error('请求已过期');
  if (!response.ok || !result) {
    if (response.status === 403 && state && result?.reason==='bad_proof') {
      const localRef = state.session?.ref;
      request('session').then(now=>{
        if (session===sessionId && now.ref!==localRef) expire('replaced',false);
      }).catch(()=>{});
    }
    if (response.status === 403 && state && Object.hasOwn(expiryMessages, result?.reason)) {
      expire(result.reason);
    }
    const error = new Error(result?.error || '服务暂时不可用，请重试');
    error.status = response.status;
    error.reason = result?.reason;
    throw error;
  }
  return result;
}

async function job(path, data = {}, revision = state.activeRevision) {
  const args = {...data, requestId: crypto.randomUUID(), baseRevision: revision};
  const ticket = await request(path, args);
  return await waitJob(ticket);
}

async function waitJob(ticket) {
  const owner = sessionId;
  for (let n = 0; n < 660; n++) {
    await new Promise((resolve) => setTimeout(resolve, n < 4 ? 90 : 550));
    if (owner!==sessionId || !state || quitted) throw new Error('登录已结束');
    const result = await request('jobs/' + ticket.jobId);
    if (result.stage === 'complete') return result.result;
    if (result.stage !== 'running') {
      throw new Error(result.error || '结果已过期，请核对实际状态');
    }
  }
  throw new Error('操作结果未知，请刷新状态');
}

function review(title, items, action, wording = '确认应用') {
  modalOpener = document.activeElement;
  const heading = el('h2', title);
  heading.id = 'review-title';
  const apply = button(wording, async () => {
    const next = await action();
    if (next === 'stay') return;
    modal.close();
    await show(current);
    toast('操作已完成');
  }, 'primary');
  $('#review').replaceChildren(stack(heading, ...items,
      line(button('取消', () => modal.close()), apply)));
  if (!modal.open) modal.showModal();
}

async function preview(data, path = 'plans') {
  const proposal = await job(path, data);
  return showProposal(proposal, data);
}

function showProposal(proposal,data) {
  if (proposal.metadata) return usageReview(proposal);
  const options = Object.fromEntries(proposal.groups.map((id) =>
    [id, proposal.labels[id].name + ' · ' + proposal.labels[id].sourceId]));
  const fallback = select(options);
  const rows = [
    note('基于修订 ' + proposal.baseRevision + '，确认后所有入口共用此策略。'),
    el('strong', modes[proposal.mode] + ' · ' + proposal.nodes +
        ' 个节点 · ' + proposal.rules + ' 条规则'),
    note('来源优先级按从上到下排列，停用的来源保留加密副本。'),
    ...proposal.sources.map((s) => el('bdi', s.name + ' · ' + s.sourceId +
      (s.enabled ? ' · 启用' : ' · 停用') + (s.host ? ' · ' + s.host : '') +
      (s.usageApi?.review ? ' · 用量查询需重新授权' : ''))),
    ...proposal.notes.map(note),
    proposal.needsFallback ? label('确认唯一兜底组', fallback) :
      note('兜底来源 ' + (proposal.default || '无')),
    pretty({地理库:proposal.geo,更新主机:proposal.updateHost,内核提醒间隔秒:proposal.reminderInterval,
      探测授权:proposal.media,预计请求数:(proposal.media.services?.length||0)*(proposal.media.members?.length||0),
      WebDAV:proposal.backup,当前接入: proposal.before, 变更后: proposal.after,
      过滤与路由步骤: proposal.networkActions, 覆写来源: proposal.origins, 探测目标: proposal.checks, 可选加速: proposal.features,
      自动选线与每轮预算: proposal.schedules, 已审集合: proposal.resources, 刷新结果: proposal.results, 节点主机: proposal.targets}),
    note('调整接入可能中断现有连接。彻底退出将撤销临时转发与监听。'),
  ];
  if (proposal.diff) rows.push(widgets.comparison(proposal.diff));
  if (data.kind === 'delete') rows.push(note('本机将清除旧版本，外部备份仍保留。'));
  if (proposal.requiresTouch) {
    modalOpener = document.activeElement;
    const heading = el('h2', '请在触屏确认');
    heading.id = 'review-title';
    $('#review').replaceChildren(stack(heading, ...rows,
      note('两分钟内打开「设置 → 网页访问 → 待审查变更」。确认后刷新此页。'),
      button('已完成，刷新', async()=>{modal.close();await show(current);})));
    if (!modal.open) modal.showModal();
    return;
  }
  review('核对变更', rows, () => job('plans/' + proposal.planId + '/apply',
      {fallback: fallback.value}, proposal.baseRevision));
}

function diagram() {
  const lanes = stack();
  const drawing = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  drawing.setAttribute('viewBox', '0 0 140 192');
  drawing.setAttribute('preserveAspectRatio', 'none');
  Object.entries(sides).forEach(([key, name], index) => {
    const active = state.appliedScopes?.[key];
    const labels = active ? Object.keys(active.ports || {}) : [];
    if (active?.path && active.path !== 'off') labels.push(routes[active.path]);
    const status = labels.join(' + ') || (state.appliedScopes ? '关闭' : '待核对');
    lanes.append(wrap('lane', el('strong', name),
        el('small', status, active ? 'on' : '')));
    const path = document.createElementNS(drawing.namespaceURI, 'path');
    path.setAttribute('d', 'M0 ' + (26 + index * 70) + ' H35 Q65 ' +
       (26 + index * 70) + ' 70 ' + (61 + index * 35) + ' T110 96 H140');
    if (active) path.setAttribute('class', 'on');
    drawing.append(path);
  });
  return wrap('lanes', lanes, drawing, wrap('hub', el('small', '转发内核'),
      el('h2', 'Mihomo'), el('strong', states[state.coreState]),
      note(modes[state.mode] + '模式'), el('small', '客户出口未验证')));
}

function syncRuntime(data) {
  if (!state || data.runRevision < state.runRevision) return;
  state.runRevision = data.runRevision;
  for (const field of ['autoStartEnabled', 'backgroundEnabled']) {
    if (field in data) state[field] = data[field];
  }
  if ('webClients' in data) state.webClients = data.webClients;
  if ('panelOpen' in data) state.panelOpen = data.panelOpen;
  runtimeSection?.update(state);
}

function updateSettingsContent() {
  if (!state || !settingsDrawer) return;
  runtimeSection.update(state);
  const fp = state.fingerprint || '—';
  webSummaryEl.replaceChildren(
    wrap('ui-kv-row', el('span', '管理地址'), el('code', state.address || '等待监听')),
    wrap('ui-kv-row', el('span', '证书指纹'), el('code', fp.length > 24 ? fp.slice(0, 16) + '…' + fp.slice(-8) : fp)),
  );
  if (state.webAccess) window.webPortEditor(state.webAccess, job, webPortHost);
}

function initSettingsUi() {
  if (settingsDrawer) return;
  alertBanner = window.uiShell.createAlertBanner(() => settingsDrawer.open('storage'));
  $('#alertHost').replaceChildren(alertBanner.el);

  settingsDrawer = window.uiShell.createSettingsDrawer({
    appName: 'Clash',
    onTabChange(group) {
      if (group === 'startup') window.storageView.refreshChecks();
      if (group === 'web') manageBrowser?.();
    },
    onQuit: async () => {
      if (!state) return;
      const scopes = Object.keys(state.appliedScopes || {}).map(k => sides[k] || k).join('、') || '未接管';
      const impacts = [
        '当前网络接管：' + scopes,
        state.trialId ? '存在待确认换网，将立即回切' : '无待确认换网',
        '在线网页数量：' + (state.webClients ?? 1) + ' 个',
        '将撤销临时网络接管、停止代理内核并核验恢复，跳过后台常驻与 30 秒等待。',
        '保留开机自启、后台偏好、配置与订阅数据。',
      ];
      await window.uiShell.confirm({
        title: '确认完全退出 Clash',
        summary: '主动结束本次服务运行并断开全部面板与网页。',
        impacts,
        confirmText: '确认完全退出',
        danger: true,
        onConfirm: async () => {
          await request('stop', {
            requestId: crypto.randomUUID(),
            baseRevision: state.activeRevision,
            serviceInstance: state.serviceInstance,
            confirm: true,
          });
          handleStopped();
        },
      });
    },
  });

  runtimeSection = window.uiShell.createRuntimeSection({
    exitRuleText: '开机恢复代理须在触屏授权。关闭后台运行后无人使用时将撤销临时接管，最后一个网页离开后保留 30 秒。',
    onToggle(field, enabled, cfg) {
      if (!state) return;
      window.uiShell.confirm({
        ...cfg,
        confirmText: '确认修改',
        onConfirm: async () => {
          const result = await job('runtime', {
            field,
            enabled,
            runRevision: state.runRevision,
          });
          syncRuntime(result);
          toast('运行设置已更新');
        },
      });
    },
  });
  settingsDrawer.panels.runtime.append(runtimeSection.el);

  webSummaryEl = wrap('ui-kv-list');
  webPortHost = el('div');
  const webCard = wrap('ui-drawer-card', el('h3', '访问地址与外部授权'), webSummaryEl,
    wrap('ui-btn-row', button('外部控制与授权', () => {
      settingsDrawer.close();
      return externalSettings();
    }, 'ui-primary')));
  const accountHost = wrap('ui-drawer-card');
  accountHost.classList.add('accounts');
  manageBrowser = accounts.management(accountHost, ()=>{
    settingsDrawer.close();
    return live?.open();
  },expire);
  settingsDrawer.panels.web.append(webCard, webPortHost, accountHost);

  storageHost = el('div');
  settingsDrawer.panels.storage.append(storageHost);

  startupHost = el('div');
  settingsDrawer.panels.startup.append(startupHost);

  const jump = (tabName) => button(tabName, async () => {
    settingsDrawer.close();
    await show(tabName);
  });
  settingsDrawer.panels.features.append(
    wrap('ui-drawer-card', el('h3', '专属功能直达'),
      note('与主页面共用同一配置与修订状态。'),
      wrap('ui-btn-row',
        jump('网络接入'), jump('订阅与规则'), jump('节点与策略组'),
        jump('自动选线'), jump('内核与诊断'), jump('资源管理'))));

  settingsDrawer.panels.maintenance.append(
    wrap('ui-drawer-card', el('h3', '恢复、备份与卸载'),
      note('卸载应用须在设备触屏「设置 → 应用维护」执行二次确认。'),
      wrap('ui-btn-row',
        button('查看残留与恢复', () => {
          settingsDrawer.close();
          review('撤销临时接管并恢复', [note('将停止当前代理并核验网络恢复状态。')],
            () => job('recover'));
        }),
        jump('配置与备份'), jump('内核与诊断'))));

  window.storageView.configure({
    app: 'clash',
    storageContainer: storageHost,
    checksContainer: startupHost,
    onAlert: (messages, critical) => alertBanner?.update(messages, critical),
  });
  $('#settingsBtn').onclick = () => settingsDrawer.open();
}

function overview() {
  const items = [diagram(),monitor.summary()];
  if (state.resumeNotice) items.push(panel('上次代理未恢复',
    note(state.resumeNotice), button('检查网络接入', () => show('网络接入'))));
  if (Number.isInteger(state.verifiedEntries))
    items.push(note('最近核验的自有网络条目 '+state.verifiedEntries+' 项'));
  if (state.remainingChanges.length) {
    items.push(panel('恢复未完成', note(state.remainingChanges.join('、')),
        button('重试恢复', async () => {
          await job('recover');
          await show('总览');
        })));
  }
  if (state.trialId) {
    const trialId = state.trialId;
    const finish = (keep) => async () => {
      await job('wifi/confirm', {trialId, keep});
      await show('总览');
    };
    const countdown = note('已核对管理回程 · 剩余 ' + state.trialRemaining + ' 秒');
    countdown.id = 'wifi-countdown';
    items.push(panel('无线网络待确认', countdown,
        line(button('保留当前连接', finish(true), 'primary'),
            button('立即回切', finish(false)))));
  }
  items.push(wrap('grid',
      panel('策略来源', el('div', state.sources.length, 'number'),
          note(state.nodeCount + ' 个节点 · ' + state.ruleCount + ' 条规则'),
          button('管理订阅', () => show('订阅与规则'))),
      panel('内核与版本', el('div', state.coreVersion || '待导入', 'number'),
          note(coreNotice()),
          button('管理内核', () => show('内核与诊断')))),
      panel('快捷操作', note('运行开关、网页端口、存储日志、启动检查与完全退出位于右上角「设置」。'),
          line(button('配置接入', () => show('网络接入'), 'primary'),
              button('打开设置', () => settingsDrawer?.open()))));
  return items;
}

function fontLibrary() {
  const url = input('', 'password');
  const hash = input();
  const file = input('', 'file');
  return fold('扩展字库与 Emoji',
    note('从可信渠道获取整包 SHA-256。在线地址和离线字库包任选一项，最大 32 MiB。'),
    label('字库 HTTPS 地址', url), label('离线字库包', file),
    label('字库包 SHA-256', hash),
    button('核验字体', async () => {
      const item = file.files[0];
      const address = url.value.trim();
      const expected = hash.value.trim().toLowerCase();
      if (Boolean(item) === Boolean(address)) throw new Error('请选择一种字库来源');
      if (!/^[a-f0-9]{64}$/.test(expected)) throw new Error('请填写 64 位十六进制摘要');
      if (item && item.size > 32 * 1024 * 1024) throw new Error('字库包过大');
      const data = await job('resources/font', item ?
        {expected, size: item.size} : {expected, url: address});
      review('确认字库来源和 SHA-256', [
        note(item ? '离线字库包 · ' + bytes(data.size) : '下载自 ' + data.host),
        el('code', data.digest), note('摘要和字形映射通过后安装，再次进入触屏后加载。'),
      ], () => item ? upload('fonts/file', item, {'X-Clash-Offer': data.offer}) :
        job('fonts/install', {offer: data.offer}));
    }));
}

function editor(operations) {
  const fields=stack();
  const queued=stack();
  const table=select({rules:'分流规则',proxies:'节点','proxy-groups':'策略组'});
  const action=select({prepend:'前置',append:'追加',delete:'从原列表删除'});
  let value;
  function refresh() {
    const name=input();
    const row=(title,field)=>label(title,field);
    if (action.value==='delete' || table.value==='rules') {
      fields.replaceChildren(row(table.value==='rules'?'完整规则':'来源内原名',name));
      value=()=>name.value;
    } else if (table.value==='proxy-groups') {
      const kind=select({select:'手动选择','url-test':'自动测速',
        fallback:'故障转移','load-balance':'负载均衡'});
      const members=input('', 'textarea');
      const target=input(state.checks[0]||'');
      fields.replaceChildren(wrap('grid',row('组名',name),row('策略',kind)),
        row('成员，每行一个原名',members),row('自动测速和故障转移的已批准目标',target));
      value=()=>({name:name.value,type:kind.value,
        proxies:members.value.split(/\r?\n/).map(x=>x.trim()).filter(Boolean),
        ...(['url-test','fallback'].includes(kind.value)?{url:target.value,interval:300}:{})});
    } else {
      const kind=select({socks5:'SOCKS5',http:'HTTP',ss:'Shadowsocks',trojan:'Trojan',
        vmess:'VMess',vless:'VLESS',hysteria2:'Hysteria2'});
      const host=input();
      const number=input(443,'number');
      const loginName=input();
      const key=input('','password');
      const cipher=input();
      const tls=input(false,'checkbox');
      fields.replaceChildren(wrap('grid',row('名称',name),row('协议',kind),
        row('主机',host),row('端口',number),row('可选用户名',loginName),
        row('凭据或 UUID',key),row('加密方法',cipher),row('TLS',tls)));
      value=()=>{
        const node={name:name.value,type:kind.value,server:host.value,
          port:Number(number.value)};
        if (key.value) node[['vmess','vless'].includes(kind.value)?'uuid':'password']=key.value;
        if (loginName.value) node["username"]=loginName.value;
        if (cipher.value) node.cipher=cipher.value;
        if (tls.checked) node.tls=true;
        return node;
      };
    }
  }
  function list() {
    queued.replaceChildren(...operations.map((op,index)=>line(
      el('bdi',[op.key,op.mode,typeof op.value==='string'?op.value:op.value.name].join(' · '),'grow'),
      button('撤销',()=>{operations.splice(index,1);list();}))));
  }
  table.onchange=action.onchange=refresh;
  refresh();
  return fold('可视化列表编辑',note('修改原条目时先删除再追加。节点归组需同步更新对应组。'),
    wrap('grid',label('类型',table),label('操作',action)),fields,
    button('加入本次编辑',()=>{
      const item=value();
      if (!item || (typeof item!=='string' && !item.name)) throw new Error('请补齐字段');
      operations.push({key:table.value,mode:action.value,value:item});
      list();
      refresh();
    }),queued);
}


function sourceForm(existing) {
  const operations=[];
  const via=select({'':'直连',...Object.fromEntries((state.media?.members||[]).map(id=>[id,id]))});

  const name = input(existing?.name);
  const link = input('', 'password');
  const file = input('', 'file');
  const body = input('', 'textarea');
  const headers = input('', 'textarea');
  const override = input('', 'textarea');
  const edits = input('', 'textarea');
  const minutes = input((existing?.interval || 0) / 60, 'number');
  const enabled = input(existing?.enabled ?? true, 'checkbox');
  const submit = async () => {
    const data = {sourceId: existing?.sourceId, name: name.value,operations,
      interval: Number(minutes.value) * 60, enabled: enabled.checked};
    if (file.files[0]) {
      if (file.files[0].size > 2097152) throw new Error('文件超过 2 MiB');
      data.body = await file.files[0].text();
    } else if (body.value) data.body = body.value;
    if (override.value) data.override = override.value;
    if (edits.value) data.edits = JSON.parse(edits.value);
    if (link.value) {
      const dest = new URL(link.value);
      if (dest.protocol !== 'https:') throw new Error('仅支持 HTTPS');
      data.url = link.value;
      data.viaProbe=via.value;
      data.headers = JSON.parse(headers.value || '{}');
      review('允许下载订阅', [note((via.value?'经审批代理 ':'直连 ') + dest.host +
          '，发送请求参数及自定义请求头。不会跟随跨站跳转。')],
          async () => {
            await preview({...data, confirmFetch: true}, 'sources/import');
            return 'stay';
          }, '获取并预览');
    } else await preview(data, 'sources/import');
  };
  return fold(existing ? '编辑 · ' + existing.name : '添加订阅或粘贴配置',
      label('来源名称', name), label('启用', enabled),
      label('HTTPS 订阅地址', link),label('下载出口',via),label('本地文件', file),
      label('粘贴 YAML、Base64 或节点链接', body),
      note('地址优先于文件和粘贴。留空可保留既有内容。'),
      label('定时刷新间隔（分钟，0 关闭，最短 15）', minutes),
      editor(operations),fold('请求头与策略覆写', label('请求头 JSON', headers),
          label('订阅 YAML 覆写', override),
          label('列表编辑 JSON · prepend / delete / append', edits)),
      line(button('预览合并',submit,'primary'), ...(!existing?[button('保存停用草稿',()=>{
        const draft={name:name.value,body:body.value,url:link.value,
          headers:JSON.parse(headers.value||'{}'),draft:true,
          enabled:false,interval:0,override:override.value};
        return preview(draft,'sources/import');
      })]:[])));
}

function resourceForm() {
  const url = input('', 'password');
  const kind = select({proxies: '代理集合', yaml: 'YAML 规则集', text: '文本规则集'});
  const file = input('', 'file');
  const perform = async (data) => {
    if (data.body || data.remove) return preview(data, 'resources/refresh');
    const host = data.url ? new URL(data.url).host :
        state.resources.find((item) => item.id === data.resourceId).host;
    review('批准获取单个集合', [note('通过 HTTPS 直连 ' + host +
        '。下载内容会进入加密候选，检查通过后才能使用。')], async () => {
      await preview({...data, confirmFetch: true}, 'resources/refresh');
      return 'stay';
    }, '获取并预览');
  };
  return fold('资源管理 · ' + state.resources.length,
      note('先批准订阅引用的集合。设备只使用已审内容，原始 URL 不会交给内核。'),
      ...state.resources.map((r) => stack(
          line(el('bdi', r.host + ' · ' + r.kind, 'grow'), el('code', bytes(r.bytes))),
          el('code', r.digest), line(
              button('重新获取', () => perform({resourceId: r.id})),
              button('移除', () => perform({resourceId: r.id, remove: true}))))),
      label('集合原始 HTTPS 地址', url), label('内容格式', kind),
      label('可选本地文件，选中后不联网', file),
      button('预览集合', async () => {
        if (file.files[0]?.size > 1048576) throw new Error('文件超过 1 MiB');
        await perform({url: url.value, resourceKind: kind.value,
          body: await file.files[0]?.text()});
      }));
}

const usageUnits = Object.fromEntries(
    ['B', 'KB', 'MB', 'GB', 'TB', 'KiB', 'MiB', 'GiB', 'TiB'].map(u => [u, u]));
const displayUnits = {auto: '自动', ...usageUnits};
const parsers = {
  auto: '自动识别', jms: 'Just My Socks', head: 'Subscription-Userinfo',
  json: '通用 JSON',
};
const busyUsage = new Set();

function usageTime(seconds, future = false) {
  if (!seconds) return '未知';
  const delta = future ? seconds - Date.now() / 1000 : Date.now() / 1000 - seconds;
  if (delta <= 0) return future ? '等待查询' : '刚刚';
  if (delta < 60) return future ? '1 分钟内' : '刚刚';
  const minutes = future ? Math.ceil(delta / 60) : Math.floor(delta / 60);
  return minutes + (future ? ' 分钟后' : ' 分钟前');
}

function usageData(s, previewing = false) {
  const api = s.usageApi;
  const info = s.usage;
  const result = s.usageDisplay;
  const busy = busyUsage.has(s.sourceId);
  const badge = busy ? '查询中' : api?.review ? '待重新授权' :
    api?.error ? '查询失败' : !api ? '未绑定 API' :
    previewing ? '识别成功' : !api.auto ? '仅手动' :
    api.lastSuccess ? '查询正常' : '等待查询';
  const status = el('span', badge, 'usage-badge' +
      (api?.error || api?.review ? ' warn' : api ? ' good' : ''));
  const percentage = result.percent == null ? '未知' : result.percent + '%';
  const amount = wrap('line', el('span', '已用'), el('strong', result.used),
      el('span', '/ ' + result.total, 'grow'),
      el('b', percentage, result.over ? 'warn' : 'good'));
  const bar = el('progress');
  bar.max = 100;
  bar.value = Math.min(100, result.percent || (result.over ? 100 : 0));
  bar.setAttribute('aria-label', '套餐使用率');
  bar.hidden = result.percent == null;
  const origin = s.usageOrigin === 'subscription' ? '订阅响应头' :
    s.usageOrigin ? parsers[s.usageOrigin] + ' API' : '暂无用量数据';
  const detail = (name, value, cls = '') =>
    wrap('usage-field', el('small', name), el('bdi', value, cls));
  const rows = [
    detail(result.over ? '超出额度' : '剩余流量', result.balance,
        result.over ? 'warn' : ''),
    ...(info.resetDay ? [detail('重置日', '每月 ' + info.resetDay + ' 日')] : []),
    ...(!info.resetDay || info.expire ? [detail('到期日', info.expire ?
      new Date(info.expire * 1000).toLocaleDateString('zh-CN', {timeZone: 'UTC'}) +
        ' UTC' : '未知')] : []),
    detail('最近更新', usageTime(s.usageAt)),
  ];
  if (!previewing && api && !api.review) {
    rows.push(detail('下次查询', api.auto ? usageTime(api.nextAt, true) : '仅手动'));
  }
  const content = wrap('usage-main', line(el('bdi', origin, 'grow'), status),
      amount, bar, wrap('usage-stats', ...rows));
  if (api?.error && !previewing) {
    content.append(el('small', api.error + '，显示最近可用数据。', 'warn'));
  }
  if (api?.review) content.append(note('请重新识别并确认查询出口。'));
  return content;
}

function updateUsage(snapshot) {
  if (!state || current !== '订阅与规则' ||
      state.activeRevision !== snapshot.activeRevision) return;
  for (const source of snapshot.sources) {
    const item = state.sources.find(s => s.sourceId === source.sourceId);
    const box = document.getElementById('usage-' + source.sourceId);
    if (!item || !box) continue;
    Object.assign(item, source);
    box.replaceChildren(usageData(item));
  }
}

async function queryUsage(source) {
  const id = source.sourceId;
  const revision = state.activeRevision;
  busyUsage.add(id);
  updateUsage(state);
  try {
    await job('sources/usage', {sourceId: id}, revision);
    toast('用量已更新');
  } finally {
    busyUsage.delete(id);
    if (state) updateUsage(await request('status'));
  }
}

function usageReview(proposal) {
  const s = proposal.source;
  const apply = () => job('plans/' + proposal.planId + '/apply', {},
      proposal.baseRevision);
  if (proposal.kind === 'refresh') {
    return review('订阅刷新结果', [pretty(proposal.results),
      note('保留当前策略，仅在收到有效用量时更新读数。')], apply, '完成');
  }
  if (!s) return review('全局流量显示单位', [
    note('跟随全局设置的订阅将显示为「' +
      displayUnits[proposal.usageDisplayUnit] + '」。查询周期保持不变。'),
  ], apply);
  const api = s.usageApi;
  const parts = [el('bdi', s.name + ' · ' + s.sourceId)];
  if (api) {
    parts.push(note(api.host + ' · ' + parsers[api.format] + ' · ' +
        (s.viaProbe ? '隔离代理 ' + s.viaProbe : '直连')),
        note(api.auto ? '每 ' + api.minutes + ' 分钟查询，服务重启后立即查询。' :
          '仅手动查询，重启时不自动外发。'));
    if (proposal.identified) parts.push(usageData(s, true));
    if (api.format === 'json') parts.push(pretty(api.mapping));
  } else if (state.sources.find(item => item.sourceId === s.sourceId)?.usageApi) {
    parts.push(note('将解除绑定，清除本机 API 凭据与查询缓存。已有外部备份仍保留。'));
  }
  parts.push(note('显示单位 · ' + (displayUnits[s.usageDisplayUnit] || '跟随全局')));
  review(proposal.identified ? '用量识别预览' : '核对用量设置', parts, apply, '确认保存');
}

function usageEditor(s) {
  const api = s.usageApi;
  const link = input('', 'password');
  link.placeholder = api ? '留空保留已保存地址' : '粘贴完整 HTTPS 查询链接';
  const headers = input('', 'password');
  headers.placeholder = api ? '留空保留，输入 {} 清空' : '可选的请求头 JSON';
  const mode = select(parsers, api?.format === 'json' ? 'json' : 'auto');
  const auto = input(api ? api.auto : true, 'checkbox');
  const minutes = input(api?.minutes || 10, 'number');
  minutes.min = 1;
  minutes.max = 10080;
  minutes.step = 1;
  const unit = select({inherit: '跟随全局', ...displayUnits}, s.usageDisplayUnit);
  const inputUnit = select(usageUnits, api?.inputUnit || 'B');
  const timeUnit = select({s: '秒', ms: '毫秒'}, api?.timeUnit);
  const fields = {
    total: '总量', used: '已用量', upload: '上传量', download: '下载量',
    expire: '到期时间', resetDay: '每月重置日',
  };
  const paths = {};
  const mapping = stack(note('按 JSON Pointer 填写。总量必填，已用量或上传与下载二选一。'),
      wrap('grid', ...Object.entries(fields).map(([key, title]) => {
        const field = input(api?.mapping?.[key]);
        field.placeholder = '/data/' + key;
        paths[key] = field;
        return label(title, field);
      }), label('输入流量单位', inputUnit), label('时间戳单位', timeUnit)));
  mode.onchange = () => { mapping.hidden = mode.value !== 'json'; };
  mode.onchange();
  const route = s.viaProbe ? '隔离代理 ' + s.viaProbe : '直连';
  const base = {kind: 'usage', sourceId: s.sourceId};
  const permission = input(false, 'checkbox');
  const approval = label('', permission);
  const permissionsText = el('span');
  approval.append(permissionsText);
  const format = () => {
    const options = {format: mode.value};
    if (mode.value === 'json') {
      options.mapping = Object.fromEntries(Object.entries(paths)
          .filter(([, field]) => field.value.trim())
          .map(([key, field]) => [key, field.value.trim()]));
      options.inputUnit = inputUnit.value;
      options.timeUnit = timeUnit.value;
    }
    return JSON.stringify(options);
  };
  const initial = format();
  const requiresProbe = () => !api || api.review || link.value.trim() ||
    headers.value.trim() || format() !== initial;
  const submit = async (identify) => {
    if (!minutes.checkValidity() || !minutes.value) {
      throw new Error('更新周期应为 1～10,080 整分钟');
    }
    const data = {...base, usageDisplayUnit: unit.value};
    if (!api && !identify && !link.value.trim()) return preview(data);
    const changes = {auto: auto.checked, minutes: Number(minutes.value)};
    if (identify || requiresProbe()) {
      if (!permission.checked || (!api && !link.value.trim())) {
        throw new Error('请填写查询地址并同意本次外发');
      }
      if (link.value.trim()) changes.url = link.value.trim();
      if (headers.value.trim()) {
        try {
          changes.headers = JSON.parse(headers.value);
        } catch {
          throw new Error('请求头 JSON 格式错误');
        }
      }
      Object.assign(changes, JSON.parse(format()));
      data.confirmFetch = true;
    }
    await preview({...data, usageApi: changes});
  };
  const save = button('预览设置', () => submit(false));
  const detect = button(api ? '重新识别' : '识别并预览', () => submit(true), 'primary');
  const controls = line(button('取消', () => modal.close()), save, detect);
  if (api) controls.append(button('解除绑定', () =>
    preview({...base, usageApi: null}), 'warn'));
  const refresh = () => {
    permission.checked = false;
    let host = api?.host;
    if (link.value.trim()) {
      try {
        const url = new URL(link.value.trim());
        host = url.protocol === 'https:' && !url.username && !url.password ?
          url.host : '';
      } catch { host = ''; }
    }
    permissionsText.textContent = '允许经' + route + '查询 ' +
        (host || '指定的 HTTPS 地址') + '，本次识别最多发出两次请求。';
    permission.disabled = !host;
    save.hidden = !!requiresProbe() && !!(api || link.value.trim());
    save.textContent = api ? '预览设置' : '仅设置显示单位';
  };
  for (const field of [link, headers, mode, inputUnit, timeUnit, ...Object.values(paths)]) {
    field.addEventListener('input', refresh);
  }
  refresh();
  const title = el('h2', '订阅用量设置');
  title.id = 'review-title';
  const editor = stack(title, el('bdi', s.name + ' · ' +
      (api ? api.host + ' · ' + parsers[api.format] : '未绑定 API')),
      label('用量查询 API', link),
      note('Just My Socks 请复制服务 API 页的 Bandwidth Counter 链接。更换地址须重填请求头。'),
      wrap('grid', label('解析方式', mode), label('显示单位', unit)),
      mapping, fold('独立请求头', label('请求头 JSON', headers)),
      wrap('grid', label('自动查询', auto), label('更新周期（分钟）', minutes)),
      note('1～10,080 分钟。停用节点后仍可查询，出口跟随订阅下载。'),
      approval, controls);
  editor.classList.add('usage-editor');
  $('#review').replaceChildren(editor);
  modal.showModal();
}

async function sources() {
  const list = state.sources;
  const unit = select(displayUnits, state.usageDisplayUnit);
  const defaults = wrap('line usage-defaults', el('h2', '订阅用量', 'grow'),
      label('全局显示单位', unit), button('保存单位', () =>
        preview({kind: 'usage', usageDisplayUnit: unit.value})));
  const rows = list.map((s, i) => {
    const move = (shift) => {
      const ids = list.map((item) => item.sourceId);
      [ids[i], ids[i + shift]] = [ids[i + shift], ids[i]];
      return preview({kind: 'order', ids});
    };
    const actions = [button('复制设置',()=>preview({kind:'copy',sourceId:s.sourceId}))];
    if (s.remote && s.draft) actions.push(button('下载并启用',()=>review(
      '批准下载',[note(s.host)],async()=>{
        await preview({sourceId:s.sourceId,enabled:true,confirmFetch:true},'sources/import');
        return 'stay';
      })));
    if (i > 0) actions.push(button('上移', () => move(-1)));
    if (i < list.length - 1) actions.push(button('下移', () => move(1)));
    if (s.remote && s.enabled) actions.push(button('刷新来源', () =>
      preview({ids: [s.sourceId]}, 'sources/refresh')));
    actions.push(button('删除', () => preview({kind: 'delete',
      sourceId: s.sourceId}), 'warn'));
    const readout = wrap('usage-readout', usageData(s));
    readout.id = 'usage-' + s.sourceId;
    const api = s.usageApi;
    const toolbar = line(button('用量设置', () => usageEditor(s)));
    if (api && !api.review) {
      toolbar.prepend(button('立即查询', () => queryUsage(s), 'primary'));
      toolbar.append(el('small', api.auto ? '每 ' + api.minutes + ' 分钟' : '仅手动'));
    }
    return wrap('panel usage-card',
        line(el('bdi', (i + 1) + '. ' + s.name, 'grow'),
          el('small', s.draft ? '待补充' : s.enabled ? '节点已启用' : '节点停用')),
        readout, toolbar,
        wrap('usage-actions', line(...actions),
          note(s.sourceId + (s.host ? ' · ' + s.host : '')), sourceForm(s)));
  });
  const settings = input('', 'textarea');
  const manual = input('', 'textarea');
  return [wrap('stack usage-section', defaults, widgets.sortable(rows,list)), sourceForm(), resourceForm(),
    fold('全局覆写与 DNS', note('留空保留已有值，填写 {} 清除该层。'),
      label('全局 YAML', settings), label('手动 DNS 与 hosts YAML', manual),
      button('预览覆写', () => {
        const data = {kind: 'settings'};
        if (settings.value) data.override = settings.value;
        if (manual.value) data.manual = manual.value;
        return preview(data);
      })),
    widgets.rules()];
}

async function groups() {
  const {items, labels, delays} = await request('groups');
  const search = input();
  const order = select({default: '原始顺序', latency: '延迟优先', name: '按名称'});
  const dest = input(state.checks[0] || '');
  const contents = stack();
  const title = (id) => labels[id]?.name || id || '未知';
  const render = () => {
    contents.replaceChildren();
    for (const row of items) {
      const members = nodeList(row.members, labels, delays, search.value, order.value);
      const list = panel(title(row.id), note(row.kind + ' · ' +
          (labels[row.id]?.sourceId || '全局') + ' · 实际 ' + title(row.now) +
          ' · 保存 ' + title(row.saved)));
      for (const id of members) {
        const delay = delays[id]?.delay;
        const tools = [el('bdi', title(id), 'grow'),
          el('small', delay ? delay + ' ms' : '未测',
             classifyLatency(delay, {medium: 200, high: 500}))];
        if (state.coreState === 'ready' && labels[id] && state.checks.length) {
          tools.push(button('测速', () => review('测量节点延迟',
              [note(title(id) + ' · 一次请求 · ' + state.checks[0])],
              () => job('probes', {node: id, target: state.checks[0]}))));
        }
        if (['select','url-test','fallback'].includes(row.kind) && state.coreState === 'ready') {
          tools.push(id === row.now ? el('strong', '已选', 'good') :
            button('选择', () => review('切换共享策略组',
                [note(title(row.id) + ' → ' + title(id)), note('人工选择后暂停该组自动选线 10 分钟。')],
                () => job('groups/' + row.id + '/select', {member: id}))));
        }
        list.append(line(...tools));
      }
      contents.append(list);
    }
  };
  search.oninput = order.onchange = render;
  render();
  return [...(state.checks.length ? [widgets.batch(items,labels,delays,state.checks[0])] : []),
    wrap('grid', label('筛选节点', search), label('排序', order)),
    fold('测速授权', label('HTTPS 测速目标，留空关闭', dest),
        button('预览授权', () => preview({kind: 'settings',
          checks: dest.value ? [dest.value] : []}))),
    items.length ? contents : panel('尚无策略组', note('导入订阅后在此选择节点。'))];
}

async function access() {
  const {items} = await request('interfaces');
  const mode = select(modes, state.mode);
  const nodes = [panel('共享分流模式', stack(label('对所有受管入口生效', mode),
      button('预览模式', () => preview({kind: 'settings', mode: mode.value})))),
    note('每次仅应用一侧，保留其他侧。外部入口需要独立认证，仅在受信网络使用。')];
  for (const [key, caption] of Object.entries(sides)) {
    const local = key === 'local';
    const prev = state.appliedScopes?.[key] || {};
    const links = items.filter((i) => i.usb === (key === 'usb'));
    const iface = select(Object.fromEntries(links.map((i) =>
      [i.address, i.device + ' · ' + i.address])), prev.address);
    const out = select(Object.fromEntries(items.map((i) =>
      [i.device, i.device])), prev.uplink);
    const path = select(local ? {off: '原网络', tun: 'TUN'} : routes, prev.path);
    const fields = [];
    const ports = {};
    for (const [kind, port] of Object.entries({mixed: 7890, http: 7891, socks: 7892})) {
      ports[kind] = input(prev.ports?.[kind] || '', 'number');
      ports[kind].placeholder = '关闭 · 建议 ' + port;
      fields.push(label(kind.toUpperCase(), ports[kind]));
    }
    const udp=input(prev.udp,'checkbox');
    const v6=input(prev.ipv6,'checkbox');
    const same=input(prev.singleArm,'checkbox');
    const masquerade=input(prev.masquerade ?? true,'checkbox');
    const dnsPort=input(prev.dnsPort,'number');
    const clients6=input(prev.gatewayAllow6?.join(' '));
    const id = input(prev.loginName);
    const pass = input('', 'password');
    const uid = input(prev.uid, 'number');
    const sets = {};
    const clients = [];
    for (const [name, text] of Object.entries({allow: '端口允许', deny: '端口拒绝',
      gatewayAllow: '网关允许', gatewayDeny: '网关拒绝'})) {
      sets[name] = input(prev[name]?.join(' '));
      clients.push(label(text + ' · CIDR', sets[name]));
    }
    const submit = (off) => {
      const scopes = structuredClone(state.appliedScopes || {});
      delete scopes[key];
      if (!off) {
        const entry = {path:path.value,ports:{},udp:udp.checked,ipv6:v6.checked};
        for (const [name, field] of Object.entries(ports)) {
          if (field.value) entry.ports[name] = Number(field.value);
        }
        if (!local) {
          const link = links.find((i) => i.address === iface.value);
          if (!link) throw new Error('没有可用接口');
          Object.assign(entry, {address: link.address, index: link.index,
            device: link.device, loginName: id.value, passphrase: pass.value,
            uplink:out.value,masquerade:masquerade.checked,
            singleArm:same.checked,network:link.network,nextHop:link.nextHop,
            gatewayAllow6:values(clients6),networks6:link.networks6});
          if (dnsPort.value) entry.dnsPort = Number(dnsPort.value);
          for (const k in sets) entry[k] = values(sets[k]);
        } else if (path.value === 'tun') entry.uid = Number(uid.value);
        scopes[key] = entry;
      }
      return preview({kind: 'network', scopes});
    };
    nodes.push(fold(caption + (state.appliedScopes?.[key] ? ' · 已启用' : ' · 关闭'),
        label('网关路径', path), note('Mixed 与独立端口互斥。留空关闭该端口。'),
        wrap('grid', ...fields),label('授权 SOCKS UDP',udp),label('同时启用 IPv6',v6),
        ...(local ? [label('TUN 限定普通应用 UID', uid)] :
          [label('下行接口', iface), label('上行接口', out), ...clients,label('IPv6 网关允许 CIDR',clients6),
            label('独立 DNS 高端口，仅限发往本机的查询，留空关闭',dnsPort),
            label('对允许的 IPv4 客户使用地址伪装',masquerade),
            label('单网卡旁路，仅 IPv4，需要触屏确认',same),
            label('代理用户名', id), label('独立口令，至少 12 位', pass)]),
        line(button('预览接入', () => submit(false), 'primary'),
            button('关闭该侧', () => submit(true)))));
  }
  const approveWifi = (title, path, args) => {
    const targets = state.wifiTargets || [];
    const revision = state.activeRevision;
    if (args.enabled !== false && !targets.length) {
      throw Error('请先在节点与策略组批准一个带域名的 HTTPS 目标');
    }
    const target = select(Object.fromEntries(targets.map((url, i) => [i, url])));
    const evidence = args.enabled === false ? [] : [
      label('本次换网直连验证目标', target),
      note('批准通过新无线出口进行 DNS 解析和 HTTPS 验证，试连和保留各一次。')];
    review(title, [note('原厂会更新持久设置，请在 60 秒内确认，否则回切。'),
      ...evidence], async () => {
      const probe = args.enabled === false ? {} :
        {probeIndex: Number(target.value), confirmProbe: true};
      await job(path, {...args, ...probe}, revision);
      current = '总览';
    }, '批准并执行');
  };
  nodes.push(fold('原厂 Wi-Fi', note('须有独立 USB 回程。先关闭 TUN 和网关共享，显式端口将在试连时暂停。'),
    line(...[true,false].map(enabled=>button(enabled?'开启 Wi-Fi':'关闭 Wi-Fi',()=>
      approveWifi('原厂无线开关', 'wifi/power', {enabled})))),
    button('扫描可用网络', async () => {
      const scan = await job('wifi/scan');
      const options = scan.targets.map((t) => {
        const control = button(t.name + ' · ' + t.frequency + ' MHz · ' + t.security,
            () => approveWifi('原厂持久换网 · ' + t.name, 'wifi/trial', {targetId:t.id}));
        control.disabled = !t.allowed;
        return control;
      });
      modalOpener = document.activeElement;
      const heading = el('h2', '选择已存或开放网络');
      heading.id = 'review-title';
      $('#review').replaceChildren(stack(heading, ...options,
          button('取消', () => modal.close())));
      modal.showModal();
    })));
  return nodes;
}

async function diagnostics() {
  const info = await request('diagnostics');
  const usage = info.export;
  const direct = stack();
  const showDirect = (sample) => {
    const rows = Object.entries(sample).map(([side, item]) => note(
      sides[side] + ' · 上传 ' + bytes(item?.upload) + ' · 下载 ' + bytes(item?.download) +
      ' · 上行 ' + bytes(item?.uploadPerSecond) + '/s · 下行 ' +
      bytes(item?.downloadPerSecond) + '/s'));
    direct.replaceChildren(...(rows.length ? rows : [note('未启用直连共享')]));
  };
  showDirect(info.directTraffic);
  const checks = {};
  const options = ['orjson', 'ijson', 'uvloop'].map((name) => {
    checks[name] = input(state.features.includes(name), 'checkbox');
    return label(name + (info.backends[name] ? ' 可用' : ' 不可用，沿用基础路径'),
                 checks[name]);
  });
  return monitor.diagnostics([coreUpdates(),
    note('应用目录 ' + bytes(usage.bytes) + ' · ' + usage.entries +
      ' 项' + (usage.risk ? ' · 原厂导出可能超限' : '')),
    panel('独立直连共享', direct, note('按自有转发规则单独计数，首次采样或计数重置后速率未知。'),
      button('刷新直连统计', async () => showDirect(await request('diagnostics/direct')))),
    fold('可选加速', ...options, note('事件循环设置在下次管理服务启动时生效。'),
      button('预览设置', () => preview({kind: 'settings',
        features: Object.keys(checks).filter((k) => checks[k].checked)})))]);
}

function save(raw, filename) {
  const anchor = el('a');
  anchor.download = filename;
  anchor.href = URL.createObjectURL(new Blob([raw]));
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(anchor.href), 10000);
}

function backups() {
  const key = input('', 'password');
  const file = input('', 'file');
  const url = input('', 'password');
  const auth = input('', 'password');
  const version = input();
  const hours=input((state.backup?.interval||86400)/3600,'number');
  const versions=stack();
  const target = () => ({collection: url.value, auth: auth.value,
    version: version.value});
  const selected = state.sources.map((s) => [s, input(false, 'checkbox')]);
  const include = () => selected.filter(([, field]) => field.checked)
      .map(([s]) => s.sourceId);
  const done = el('code');
  function checkKey() {
    if (!key.value || atob(key.value).length !== 32) {
      throw new Error('请输入独立的 32 字节恢复密钥');
    }
  }
  const exportTo = (remote) => {
    checkKey();
    review('确认备份范围', [
      note('已另存恢复密钥。含凭据的来源数量为 ' + include().length),
      note(remote ? '仅上传加密内容至 ' + new URL(url.value).host : '下载至当前浏览器'),
    ], async () => {
      const result = await job('backups', {include: include(),
        recoveryKey: key.value, dav: remote ? target() : undefined});
      if (remote) done.textContent = '远端版本 ' + result.version;
      else save(Uint8Array.from(atob(result.blob), (c) => c.charCodeAt(0)), 'clash.enc');
      modal.close();
      return 'stay';
    });
  };
  const restore = async (remote) => {
    checkKey();
    const data = {recoveryKey: key.value};
    if (remote) data.dav = target();
    else {
      const item = file.files[0];
      if (!item || item.size > 13000000) throw new Error('请选择加密备份');
      data.blob = toBase64(new Uint8Array(await item.arrayBuffer()));
    }
    await preview(data, 'restores');
  };
  return [panel('独立恢复密钥', stack(
      note('备份前另行保管密钥，丢失后无法解密。密钥不会随备份下载。'),
      label('恢复密钥', key), line(button('生成新密钥', () => {
        key.value = toBase64(crypto.getRandomValues(new Uint8Array(32)));
        key.type = 'text';
      }), button('显示 / 隐藏', () => {
        key.type = key.type === 'password' ? 'text' : 'password';
      })))),
    panel('加密导出', stack(note('默认仅含模式、显示单位和来源目录。勾选后包含对应订阅、用量 API、节点、覆写和认证头。'),
      ...selected.map(([s, field]) => label(s.name, field)),
      button('下载加密备份', () => exportTo(false), 'primary'))),
    fold('本地恢复', note('恢复会替换设置并关闭接入，所有来源需重新启用。'),
      label('选择密文文件', file), button('预览恢复', () => restore(false))),
    fold('WebDAV', note('使用 HTTPS 集合地址。请保留返回的版本标识。'),
      label('集合地址', url), label('认证信息（用户名与口令以冒号分隔）', auth),
      button('上传新版本', () => exportTo(true)), done,
      button('列举远端版本',async()=>{
        const result=await job('backups/list',{dav:target()});
        versions.replaceChildren(...result.versions.map(item=>button(
          item.version+' · '+bytes(item.bytes),()=>{version.value=item.version;})));
        if (!result.versions.length) versions.append(note('目录没有已识别的备份'));
      }),versions,label('已有版本标识', version),
      button('下载并预览恢复', () => restore(true))),
    fold('定时加密备份',note(state.backup?.host ?
      '已启用 · '+state.backup.host : '已关闭'),
      note('使用上方 WebDAV 集合与选中来源，凭据和恢复密钥由设备密钥封装。'),
      label('间隔（小时）',hours), line(
        button('预览定时任务',()=>{
          checkKey();
          return preview({kind:'dav',schedule:{collection:url.value,auth:auth.value,
            interval:Number(hours.value)*3600,include:include(),recoveryKey:key.value}});
        }),button('关闭并清除授权',()=>preview({kind:'dav',schedule:{}}))))];
}

function coreNotice() {
  if (state.coreNotice) return '发现官方稳定版 ' + state.coreNotice + '，请手动核对后安装';
  return state.updateBlocked || (state.reminderInterval ? '已启用版本提醒' : '版本提醒关闭');
}

function coreUpdates() {
  const interval = input((state.reminderInterval || 0) / 3600, 'number');
  const artifact = input('', 'file');
  const check = async () => {
    const result = await job('updates/check');
    if (!result.available) return toast('已是可用的最新稳定版');
    review('核对 Mihomo 官方稳定版', [
      note((result.active || '首次安装') + ' → ' + result.candidate),
      note(result.arch + ' · ' + bytes(result.size) + ' · 原始 gzip 的 SHA-256'),
      el('code', result.digest),
      note(result.unverified.length ? '仅恢复与现有内核完全匹配的记录。' :
        '从 GitHub 下载，校验通过后安装。运行中的内核会重启，失败时回退。'),
    ], () => job('updates/apply', {offer: result.offer}));
  };
  return panel('Mihomo 官方稳定版', stack(
    note(state.coreVersion ? '当前版本 ' + state.coreVersion : '尚无已核验的内核'),
    note(coreNotice()),
    note('在线查询 MetaCubeX 官方 GitHub 发布页。只接受匹配官方 SHA-256 的原始 gzip。'),
    line(button(state.coreVersion ? '检查官方更新' : '获取最新稳定版', check, 'primary'),
      button('回退上一版本', async () => {
        const data = await request('updates/status');
        if (!data.previous || !data.active) throw new Error('没有可切换的已核验版本');
        review('切回上一内核', [note(data.active + ' → ' + data.previous),
          note('将重启内核并暂停版本提醒，可手动重新开启。')],
          () => job('updates/rollback'));
      })),
    fold('离线安装或更新',
      note('支持内置 v1.19.36 和本机查过的官方版本。armhf 选 armv7，arm64 选 arm64。'),
      label('本地 gzip 文件', artifact),
      button('校验并安装', () => {
        const item = artifact.files[0];
        if (!item || item.size < 18 || item.size > 48 * 1024 * 1024)
          throw new Error('请选择不超过 48 MiB 的原始 gzip 文件');
        review('离线导入 Mihomo', [note(item.name + ' · ' + bytes(item.size)),
          note('使用本地保存的官方 SHA-256 核验。切换时将重启正在运行的内核。')],
          () => upload('cores/file', item));
      })),
    fold('定时版本提醒', note('每 1 至 168 小时查询官方版本信息。每次下载和安装都需要管理员确认。'),
      label('检查间隔（小时，0 关闭）', interval),
      button('预览提醒设置', () => preview({kind: 'coreReminder',
        interval: Number(interval.value) * 3600})))));
}

async function upload(path, file, extra={}) {
  const owner = sessionId;
  const controller = activeUpload = new AbortController();
  const response = await fetch('/api/v1/'+path,{
    signal:controller.signal,
    method:'PUT',redirect:'error',body:file,
    headers:{'Content-Type':'application/octet-stream',
      'X-Clash-Proof':state.proof,'X-Clash-Request':crypto.randomUUID(),
      'X-Clash-Revision':String(state.activeRevision),...extra},
  });
  if (controller===activeUpload) activeUpload=null;
  if (owner!==sessionId || quitted) throw new Error('登录已结束');
  if (!response.ok) throw new Error('上传未获批准，请检查文件、修订和授权');
  return waitJob(await response.json());
}

function libraries() {
  const picker = select({
    'geoip-lite.dat':'GeoIP · DAT 精简版','geoip.dat':'GeoIP · DAT 完整版',
    'geosite-lite.dat':'GeoSite · DAT 精简版','geosite.dat':'GeoSite · DAT 完整版',
    'country-lite.mmdb':'Country · MMDB 精简版','country.mmdb':'Country · MMDB 完整版',
    'custom':'自定义 HTTPS 或本地文件',
  });
  const format = select({geoip:'GeoIP DAT',geosite:'GeoSite DAT',mmdb:'Country MMDB',mrs:'MRS'});
  const url = input('','password');
  const behavior = select({domain:'域名',ipcidr:'IP 网段'});
  const file = input('','file');
  const hash = input();
  const license = input();
  const publish = input(false,'checkbox');
  const interval = input(0,'number');
  const user = stack(wrap('grid',label('格式',format),label('MRS 行为',behavior)),
    label('来源地址，MRS 填写订阅原地址',url),label('本地文件',file),
    label('已知 SHA-256（如有）',hash));
  user.hidden = true;
  picker.onchange = () => { user.hidden=picker.value!=='custom'; };
  const rows = state.geo.map((r) => fold(r.id+' · '+r.format+' · '+bytes(r.bytes),
    note([r.host || '离线',r.public ? '公开' : '加密','分类 '+r.categories,
      r.upstreamHash ? '已对照摘要' : '本地指纹', r.license].join(' · ')),
    el('code',r.digest),line(...(r.host ? [button('重新获取',() =>
      review('更新资源',[note('直连 '+r.host+'，核对格式和引用。')],async () => {
        await preview({resourceId:r.id,confirmFetch:true},'resources/refresh');
        return 'stay';
      }))] : []),
      button('移除',()=>preview({resourceId:r.id,remove:true},'resources/refresh'),'warn'))));
  const submit = async () => {
    const official=picker.value==='custom'?null:picker.value;
    const data={kind:'resources',official,format:official ?
      (official.startsWith('geoip')?'geoip':official.startsWith('geosite')?'geosite':'mmdb') :
      format.value, url:official?'':url.value,behavior:behavior.value,expected:hash.value,
      interval:Number(interval.value)*3600,license:license.value,
      public:publish.checked,redistributable:publish.checked};
    if (!official && file.files[0]) {
      if (file.files[0].size>32*1024*1024) throw new Error('文件超过 32 MiB');
      const id = (await job('resources/prepare',data)).uploadId;
      return showProposal(await upload('resources/file',file.files[0],{'X-Clash-Offer':id}),data);
    }
    const host=official?'GitHub · MetaCubeX 官方数据集':new URL(url.value).host;
    review('批准获取资源',[note(host+' · '+data.format+' · 单文件上限 32 MiB'),
      note('下载后先检查，确认提交前不改活动版本。')], async () => {
      await preview({...data,confirmFetch:true},'resources/refresh');
      return 'stay';
    },'获取并预览');
  };
  return [panel('地理库与二进制规则',stack(
    note('每种地理库只启用一个版本。精简库缺少所需分类时将拒绝提交。'),
    label('来源与版本',picker),user,label('定时刷新间隔（小时，0 关闭）',interval),
    label('授权或许可说明',license),label('已核实许可，允许公开分发官方数据',publish),
    button('核对资源',submit,'primary'))),...rows,resourceForm(),fontLibrary()];
}

async function probes() {
  const [groups,catalog,report]=await Promise.all([
    request('groups'),request('probes/catalog'),request('probes/results')]);
  const saved=state.media||{};
  const speed=report.delayProbes||state.delayProbes;
  const why={unknown:'机型未确认，保持串行',base:'基础版串行',
    unverified:'增强版双并发待实机验证',pressure:'内存余量不足，暂停探测'};
  const summary=speed
    ? '节点测速并发上限 '+speed.limit+'，当前 '+speed.active+
      '，本次服务峰值 '+speed.peak+'。'+(why[speed.reason]||'')
    : '等待设备状态';
  const selectors=groups.items.filter(g=>g.kind==='select' && groups.labels[g.id]);
  const names=id=>groups.labels[id]?.name || id;
  const group=select(Object.fromEntries(selectors.map(g =>
    [g.id,names(g.id)+' · '+groups.labels[g.id].sourceId])),saved.group);
  const nodes=stack();
  let members=[];
  const populate=()=>{
    const list=selectors.find(g=>g.id===group.value)?.members||[];
    members=list.filter(n=>groups.labels[n] && !groups.items.some(x=>x.id===n))
        .map(n=>[n,input(saved.members?.includes(n),'checkbox')]);
    nodes.replaceChildren(...members.map(([n,field])=>label(names(n),field)));
  };
  populate();
  group.onchange=populate;
  const targets=Object.entries(catalog.items).map(([id,t])=>
    [id,t,input(saved.services?.includes(id),'checkbox')]);
  const regions=input((saved.regions||[]).join(' '));
  const frequency=input((saved.interval||0)/60,'number');
  const budget=input(saved.budget||32,'number');
  const port=input(saved.port||17893,'number');
  const exitURL=input(saved.exitURL || '');
  const exitNode=select(Object.fromEntries((saved.members||[]).map(id=>[id,names(id)])));
  const evidence=el('p', state.egressChecks ? state.egressChecks.masked : '尚未核验');
  const exitPanel=fold('出口核验',note('使用已授权的地址回显服务。每次只查询一个候选，结果遮蔽。'),
    label('候选出口',exitNode),evidence, button('核验出口',()=>{
      if (!saved.exitURL || !exitNode.value) throw new Error('请先批准回显地址和候选节点');
      review('一次出口核验',[note(names(exitNode.value)+' · '+new URL(saved.exitURL).host)],
        async()=>{
          const result=await job('probes/exit',{node:exitNode.value});
          evidence.textContent='IPv'+result.family+' · '+result.masked;
          modal.close();
          return 'stay';
        });
    }));
  const auto=input(saved.autoSelect,'checkbox');
  const configure=()=>{
    const selected=members.filter(([,v])=>v.checked).map(([n])=>n);
    const services=targets.filter(([,,v])=>v.checked).map(([id])=>id);
    return preview({kind:'media',media:{group:group.value,members:selected,services,exitURL:exitURL.value,
      regions:values(regions).map(r=>r.toUpperCase()),budget:Number(budget.value),
      interval:Number(frequency.value)*60,port:Number(port.value),autoSelect:auto.checked}});
  };
  const results=[];
  const meanings={unknown:'未知',available:'公开区域匹配',outside:'地区不符',unavailable:'不可用'};
  for (const [node,data] of Object.entries(report.results)) {
    for (const [id,value] of Object.entries(data)) {
      results.push(line(el('bdi',names(node),'grow'),el('small',catalog.items[id].label),
          el('strong',meanings[value.state]+' '+(value.region||'')),
          el('code',value.elapsedMs+' ms')));
    }
  }
  return [panel('服务与地区检测',stack(
    note(summary),
    note('只核对公开响应。缺少可靠区域信号时保留当前成员。每个服务每个节点最多发送一次请求。'),
    label('手选策略组',group),fold('候选节点 · '+members.length,nodes),
    fold('检测服务 · '+targets.length,...targets.map(([,t,v])=>label(t.label+' · '+t.host,v))),
    wrap('grid',label('地区代码，留空接受全部',regions),label('回环探测端口',port),
      label('周期（分钟，0 仅手动）',frequency),label('每轮请求上限',budget)),
    label('可选 HTTPS 地址回显服务',exitURL),label('连续两轮符合条件后自动选线',auto),
    line(button('预览探测授权',configure,'primary'),
       button('停用并关闭探测入口',()=>preview({kind:'media',media:{}}))))),
    exitPanel,panel('检测结果',line(el('strong','剩余 '+report.pending+' 项','grow'),
       button('开始一轮',()=>review('开始受控检测',
        [note('按已保存的候选和服务执行。检测使用独立入口。')],()=>job('probes/run'))),
       button('取消',async()=>{await job('probes/cancel');await show(current);})),
      ...results)];
}


const routesByHash = {sources:'订阅与规则',groups:'节点与策略组',network:'网络接入',
  resources:'资源管理',probes:'自动选线',kernel:'内核与诊断',backup:'配置与备份'};
const landing = () => routesByHash[location.hash.slice(1)] || '总览';
const tabs = {

  '总览': [overview, 'M3 4h7v7H3z M14 4h7v7h-7z M3 15h7v5H3z M14 15h7v5h-7z'],
  '订阅与规则': [sources, 'M3 6h18 M3 12h18 M3 18h12'],
  '节点与策略组': [groups, 'M4 6h5v5H4z M15 3h5v5h-5z M15 16h5v5h-5z M9 9l6-3 M9 9l6 9'],
  '网络接入': [access, 'M2 12h20 M12 2v20 M2 12a10 10 0 1 0 20 0a10 10 0 1 0-20 0'],
  '资源管理': [libraries,'M3 6l9-4 9 4-9 4z M3 12l9 4 9-4 M3 17l9 4 9-4'],
  '自动选线': [probes,'M3 12h5L12 3l4 18 3-9h2'],
  '内核与诊断': [diagnostics, 'M2 12h5l3-8 4 16 3-8h5'],
  '配置与备份': [backups, 'M5 3h14v17H5z M9 3v6h6V3 M9 20v-6h6v6'],
};

async function show(name) {
  if (quitted) return;
  initSettingsUi();
  const seq = ++navigationId;
  const fresh = await request('status');
  if (seq !== navigationId || quitted) return;
  if (state && state.session?.ref !== fresh.session?.ref) {
    expire('replaced', false);
    return;
  }
  state = fresh;
  const rows = await tabs[name][0]();
  if (seq !== navigationId || !state || quitted) return;
  current = name;
  $('#title').textContent = name;
  $('#revision').textContent = '修订 ' + fresh.activeRevision;
  for (const tab of document.querySelectorAll('nav button')) {
    if (tab.textContent === name) tab.setAttribute('aria-current', 'page');
    else tab.removeAttribute('aria-current');
  }
  monitor.stop();
  view.replaceChildren(...rows);
  monitor.ready();
  $('#gate').hidden = true;
  $('#shell').hidden = false;
  window.waitForLogin(false);
  updateSettingsContent();
  window.storageView.checks(force => force
    ? request('startupRecheck', {}) : request('startup'));
  window.storageView.start(() => request('storage'), detail =>
    window.uiShell.confirm({
      title: '清空日志',
      summary: detail,
      confirmText: '确认清空',
      danger: true,
      onConfirm: async () => {
        const result = await job('logs/clear', {confirm: true});
        monitor.logsCleared();
        toast(window.storageView.cleared(result));
      },
    }));
  window.storageView.show(fresh.storage);
  if (fresh.session) {
    live ??= coordinate(fresh.session,{status:applyStatus,expire,stopped:handleStopped});
    live.menu(current);
  }
}

export function monitorMenu(name) {
  live?.menu(name==='内核管理'?'内核与诊断':name);
}

function applyStatus(data) {
    if (!state || quitted) return;
    if (state && data.storage?.logGeneration !== state.storage?.logGeneration) {
      monitor.logsCleared();
      state.storage=data.storage;
    }
    window.storageView.show(data.storage);
    syncRuntime(data);
    if (state && data.webAccess) window.webPortEditor(data.webAccess, job, webPortHost);
    updateUsage(data);
    const countdown = $('#wifi-countdown');
    if (countdown && state?.trialId === data.trialId) {
      countdown.textContent = '已核对管理回程 · 剩余 ' + data.trialRemaining + ' 秒';
    } else if (countdown) {
      show('总览');
    }
    if (state && data.activeRevision !== state.activeRevision) {
      $('#revision').textContent = '已变化，请刷新';
    }
}

usageInterval = setInterval(() => {
  if (!document.hidden && state && !quitted) updateUsage(state);
}, 15000);

for (const [name, [, path]] of Object.entries(tabs)) {
  const tab = button(name, () => show(name));
  const icon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  icon.setAttribute('viewBox', '0 0 24 24');
  const stroke = document.createElementNS(icon.namespaceURI, 'path');
  stroke.setAttribute('d', path);
  icon.append(stroke);
  tab.prepend(icon);
  $('nav').append(tab);
}

async function resumeSession(initial = false) {
  const session = sessionId;
  $('#retrySession').disabled = true;
  try {
    await show(landing());
    if (session !== sessionId || quitted) return;
    feedback();
  } catch (err) {
    if (session !== sessionId || quitted) return;
    if (initial && err.status === 403) {
      feedback(err.reason==='signed_out' ? '' : (expiryMessages[err.reason] || ''));
      if (err.reason==='revoked') await accounts.forget();
      return;
    }
    logout();
    if (err.status === 403) {
      if (!initial) feedback('未取得有效会话，请检查浏览器 Cookie 和访问地址，再重新配对。');
    } else {
      feedback('管理页面加载失败，请检查连接后重试。无需重复提交配对码。', true);
    }
  } finally {
    if (session === sessionId || !pairing) $('#retrySession').disabled = false;
  }
}

$('#retrySession').onclick = () => resumeSession();
$('#pair').onsubmit = async (event) => {
  event.preventDefault();
  if (pairing || quitted || !$('#retrySession').hidden) return;
  pairing = true;
  const session = ++sessionId;
  ++navigationId;
  feedback('正在配对…');
  try {
    await accounts.authenticate($('#code').value);
    if (session !== sessionId || quitted) return;
    $('#code').value = '';
    feedback('配对成功，正在读取设备状态…');
    await resumeSession();
  } catch (err) {
    if (session !== sessionId || quitted) return;
    if (err.status || err.message==='已取消临时登录') {
      logout(err.message);
    } else {
      logout();
      feedback('未收到配对结果，请先重试连接以核实当前会话。', true);
    }
  } finally {
    if (session === sessionId) pairing = false;
  }
};
$('#refresh').onclick = async () => {
  try {
    if (monitor.active() && current === '内核与诊断') await live?.snapshot();
    else await show(current);
  } catch (err) {toast(err.message);}
};
$('#useCode').onclick = () => {
  $('#loginAgain').hidden=true;
  $('#codeFields').hidden=false;
  $('#code').required=true;
  $('#code').focus();
};
$('#loginNow').onclick = async () => {
  if (pairing || quitted) return;
  const session=++sessionId;
  ++navigationId;
  pairing=true;
  feedback('正在验证此浏览器…');
  try {
    await accounts.authenticate();
    if (session!==sessionId) return;
    history.replaceState(null,'',location.pathname);
    await resumeSession();
  } catch(err) {
    if (session!==sessionId) return;
    if (err.reason==='unpaired') await accounts.forget();
    feedback(err.message || '未收到登录结果，请重试连接',!err.status);
  } finally {
    pairing=false;
    $('#loginNow').disabled=false;
    $('#pair button').disabled=false;
  }
};
$('#logout').onclick = async () => {
  try {
    await request('logout', {});
    expire('logout');
  } catch (err) {
    toast(err.message);
  }
};
modal.addEventListener('close', () => {
  $('#review').replaceChildren();
  if (modalOpener && typeof modalOpener.focus === 'function' && modalOpener.isConnected) {
    modalOpener.focus();
  }
  modalOpener = null;
});
window.addEventListener('hashchange',()=>{if(state && !quitted) show(landing()).catch(e=>toast(e.message));});
window.waitForLogin(true);
accounts.showIdentity().finally(()=>{
  feedback();
  resumeSession(true);
});
