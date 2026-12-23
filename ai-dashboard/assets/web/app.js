'use strict';

const $ = (s) => document.querySelector(s);
const view = $('#view');
const editor = $('#editor');
// Reattach the same file input when state polling redraws the settings.
const priceFile = document.createElement('input');
priceFile.type = 'file';
priceFile.accept = '.json,application/json';
priceFile.setAttribute('aria-label', '完整价格 JSON');
const tabs = ['总览', '账号', '用量', '路由', 'API'];
const vendors = {
  chat: 'OpenAI Chat',
  responses: 'OpenAI Responses',
  messages: 'Anthropic Messages',
  gemini: 'Google Gemini',
  xai: 'xAI Responses',
};
const roles = {invoke: '模型调用', stats: '只读统计', admin: '业务管理'};
const causes = {
  disabled: '账号停用',
  credential: '凭据失效',
  permission: '权限不足',
  limit: '限流',
  exhausted: '额度耗尽',
  spendLimit: '达到支出上限',
  billingUnknown: '计费待核实',
  upstream: '上游异常',
  gateway: '设备网关未就绪',
  cancelled: '调用已取消',
  unknown: '结果待核实',
  connection: '连接失败',
  budget: '月预算不足',
  price: '超过单价上限',
  unknownPrice: '费用上界未知',
  unapproved: '待确认费用',
  timeout: '超时',
};
const links = {
  ChatGPT: 'https://chatgpt.com/',
  Claude: 'https://claude.ai/',
  Antigravity: 'https://antigravity.google/',
  Grok: 'https://grok.com/',
};
let state,
  live,
  plot,
  draft,
  filter = {},
  historyPages = [null],
  epoch = 0,
  noticeTimer,
  pollTimer,
  appStopped = false,
  storageStarted = false,
  auditOffset = 0,
  auditData = null,
  selectedBatch = null,
  operation,
  sessionEpoch = 0;
const results = {
  requested: '已受理',
  ok: '已完成',
  denied: '已拒绝',
  conflict: '修订冲突',
  partial: '部分完成',
  failed: '失败',
  cancelled: '已取消',
  interrupted: '已中断',
  unknown: '结果未知',
};
const dialogOpeners = new WeakMap();
let tab = Math.max(0, tabs.indexOf(decodeURIComponent(location.hash.slice(1))));

const alertBanner = window.uiShell.createAlertBanner(() => openSettings('storage'));
$('#alertHost').append(alertBanner.el);

let drawer, runtimeSection, webPortHost, webUrlNode, storageHost, checksHost, featuresHost, maintenanceHost;

function openDialog(dialog) {
  dialogOpeners.set(dialog, document.activeElement);
  if (!dialog.open) dialog.showModal();
}

for (const d of [editor, $('#verify'), $('#issued'), $('#official')]) {
  d.addEventListener('close', () => {
    const opener = dialogOpeners.get(d);
    if (opener && typeof opener.focus === 'function' && opener.isConnected) {
      opener.focus();
    }
    dialogOpeners.delete(d);
  });
}
const num = (x) =>
  Number.isFinite(x)
    ? x.toLocaleString('zh-CN', {maximumFractionDigits: 2})
    : '未知';
const usd = (x) =>
  Number.isFinite(x)
    ? '$' +
      x.toLocaleString('en-US', {
        minimumFractionDigits: 2,
        maximumFractionDigits: 6,
      })
    : '未知';
const moneyUnits = {
  inputPriceMicros: 1e6,
  outputPriceMicros: 1e6,
  monthCents: 100,
  actualMicros: 1e6,
};
const when = (x) => (x ? new Date(x * 1000).toLocaleString('zh-CN') : '未取得');
const mb = (x) => (Number.isFinite(x) ? num(x / 1048576) + ' MiB' : '未知');
const on = (value) => (value ? '开启' : '关闭');
const node = (tag, text, cls) => {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (cls) el.className = cls;
  return el;
};
function add(parent, ...nodes) {
  parent.append(...nodes.filter((x) => x != null));
  return parent;
}
const box = (...children) => add(node('div'), ...children);
const row = (...children) => add(node('div', undefined, 'bar'), ...children);
const actions = (...children) =>
  add(node('div', undefined, 'actions'), ...children);
function button(label, fn, cls) {
  const el = node('button', label, cls);
  el.type = 'button';
  el.onclick = async () => {
    el.disabled = true;
    try {
      await fn();
    } catch (e) {
      notice(e.message);
    } finally {
      el.disabled = false;
    }
  };
  return el;
}
const badge = (value, ok = true) => node('span', value, ok ? 'tag' : 'tag off');
function card(title, action, parent = view) {
  const section = node('section');
  parent.append(section);
  return add(section, row(node('h2', title), action));
}
function empty(title, detail, action) {
  return add(
    node('div', undefined, 'empty'),
    node('h3', title),
    node('p', detail),
    action,
  );
}
function table(head, rows) {
  const t = node('table');
  t.append(
    add(node('thead'), add(node('tr'), ...head.map((x) => node('th', x)))),
  );
  const body = node('tbody');
  for (const cells of rows) {
    const tr = node('tr');
    cells.forEach((value, index) => {
      const td = add(node('td'), value ?? '未知');
      td.dataset.label = head[index];
      tr.append(td);
    });
    body.append(tr);
  }
  t.append(body);
  return add(node('div', undefined, 'scroll'), t);
}
function notice(message) {
  const el = $('.ui-settings-drawer[open] #drawerNotice') || $('#notice');
  clearTimeout(noticeTimer);
  el.hidden = !message;
  el.textContent = message;
  noticeTimer = setTimeout(() => {
    el.hidden = true;
  }, 8500);
}
async function request(path, data) {
  const response = await fetch(
    '/api/v1/' + path,
    data
      ? {
          method: 'POST',
          headers: {'X-Dashboard': '1', 'Content-Type': 'application/json'},
          body: JSON.stringify(data),
          cache: 'no-store',
          redirect: 'error',
        }
      : {cache: 'no-store'},
  );
  const json = await response.json();
  if (response.status === 401) {
    await login();
    throw Error('请先完成原厂登录');
  }
  if (!response.ok)
    throw Object.assign(Error(json.error || '操作未完成'), {status: response.status});
  return json;
}
const command = (data) => request('command', data);
async function login() {
  if (appStopped) return;
  document.querySelectorAll('dialog[data-desktop]').forEach(d => d.remove());
  sessionEpoch++;
  operation = selectedBatch = auditData = previousSnapshot = null;
  auditOffset = 0;
  filter = {};
  historyPages = [null];
  Object.assign(accountFilter, {supplier: '', kind: '', health: ''});
  epoch++;
  live?.close();
  window.waitForLogin?.(true);
  if (storageStarted) {
    window.storageView?.stop?.();
    storageStarted = false;
  }
  for (const d of document.querySelectorAll('dialog[open]')) d.close();
  for (const host of [featuresHost, maintenanceHost]) host?.replaceChildren();
  alertBanner.update([], false);
  plot?.destroy();
  plot = null;
  $('#notice').hidden = true;
  $('#drawerNotice').hidden = true;
  $('nav').replaceChildren();
  $('#settingsBtn').hidden = true;
  view.replaceChildren();
  state = null;
  drawOperation();
  priceFile.value = '';
  const {port} = await (await fetch('/access')).json();
  const dest = new URL(location.href);
  dest.port = String(port);
  dest.pathname = '/';
  dest.search = dest.hash = '';
  const a = node('a', '打开设备管理页');
  a.href = dest.href;
  a.target = '_blank';
  a.rel = 'noopener noreferrer';
  add(
    card('登录 AI Dashboard'),
    node('p', '在原厂页面登录后，返回这里重新验证。'),
    actions(a, button('重新验证', reload)),
  );
  $('#presence').textContent = '未登录';
}
function verify(summary) {
  const d = $('#verify');
  d.querySelector('pre').textContent = summary;
  d.querySelector('input').value = '';
  openDialog(d);
  d.querySelector('input').focus();
  return new Promise((resolve) => {
    let done = false;
    const finish = (val) => {
      if (done) return;
      done = true;
      d.querySelector('input').value = '';
      d.querySelector('pre').textContent = '';
      resolve(val);
    };
    d.addEventListener('close', () => finish(null), {once: true});
    $('#abort').onclick = () => d.close();
    d.querySelector('form').onsubmit = (e) => {
      e.preventDefault();
      const val = d.querySelector('input').value;
      d.querySelector('input').value = '';
      finish(val);
      d.close();
    };
  });
}
function readOperation(entry) {
  const label = results[entry.result] || '待回读';
  return label + ' · 操作编号 ' + entry.operationId;
}
async function operationStatus(id) {
  if (!id || !state || appStopped || document.hidden) return;
  const session = sessionEpoch;
  const item = await command({op: 'operationStatus', operationId: id});
  if (session !== sessionEpoch || appStopped || item.operationId !== id) return;
  operation = item;
  drawOperation();
  return item;
}
function drawOperation() {
  const host = $('#operation');
  host.hidden = !state || !operation;
  host.replaceChildren();
  if (host.hidden) return;
  const id = operation.operationId;
  add(host, node('span', readOperation(operation)), actions(
    button('查询结果', async () => {
      const current = await operationStatus(id);
      if (current) notice(readOperation(current));
    }),
    button('收起', () => {
      operation = null;
      drawOperation();
    }),
  ));
}
async function review(cmd, summary) {
  const session = sessionEpoch;
  const start = await command(cmd);
  if (!start.challenge || !state || session !== sessionEpoch)
    throw Error('未取得确认请求，请刷新');
  const impacts = Array.isArray(start.impact) ? start.impact : [];
  const otp = await verify([summary, ...impacts].join('\n'));
  if (!otp || !state || session !== sessionEpoch) return false;
  try {
    const result = await command({...cmd, challenge: start.challenge, otp});
    if (session !== sessionEpoch) return false;
    if (result.operationId) {
      operation = {operationId: result.operationId, result: 'requested'};
      drawOperation();
      if (cmd.op !== 'stop') await operationStatus(result.operationId).catch(() => {});
    }
    return result;
  } catch (e) {
    if (!state || session !== sessionEpoch || (e.status && e.status < 500)) throw e;
    if (start.operationId) {
      operation = {operationId: start.operationId, result: 'unknown'};
      drawOperation();
      const item = await operationStatus(start.operationId).catch(() => null);
      if (item?.result === 'ok') {
        await reload();
        if (cmd.op === 'grant' || cmd.op === 'rotateGrant') throw Error('签发已完成，凭据无法再次显示。请撤销后重新签发。');
        if (cmd.op === 'linkStart') throw Error('已发起授权，请在账号页查看或取消。');
        return item;
      }
      if (item) throw Error(readOperation(item) + '。请先核对设备状态。');
    }
    throw Error('提交结果未知，请查询操作记录，避免重复提交。');
  }
}
async function change(data, summary) {
  const cmd = {revision: state.revision, ...data};
  const result = await review(cmd, summary);
  if (!result) return false;
  if (result.verificationUrl) {
    const url = new URL(result.verificationUrl);
    if (url.protocol !== 'https:' || url.username || url.password || url.hash)
      throw Error('官网授权地址不可用');
    const d = $('#official');
    const link = d.querySelector('a');
    link.href = url.href;
    d.querySelector('button').onclick = () => d.close();
    d.onclose = () => link.removeAttribute('href');
    openDialog(d);
  }
  if (result.issued) {
    const d = $('#issued');
    d.querySelector('code').textContent = result.issued;
    d.querySelector('button').onclick = () => d.close();
    d.addEventListener(
      'close',
      () => {
        d.querySelector('code').textContent = '';
      },
      {once: true},
    );
    openDialog(d);
  }
  if (result.portProblem)
    throw Error(
      '端口不可用 · ' +
        result.portProblem +
        (result.suggestedPort ? '，建议 ' + result.suggestedPort : ''),
    );
  notice(
    result.revocation
      ? '本机已解绑，请另行在服务商处撤销凭据。'
      : result.started
        ? '任务已受理，请查看操作结果。'
        : cmd.op === 'clearLogs'
          ? window.storageView?.cleared?.(result) || '日志已清空'
          : result.operationId && operation
            ? readOperation(operation)
            : '已保存',
  );
  if (data.op !== 'stop') await reload().catch(() =>
    notice('提交已受理，未能回读设备状态，请重新查询。'));
  return result;
}
function field(
  parent,
  name,
  title,
  type = 'text',
  value = '',
  required = true,
) {
  const label = node('label', title);
  const select = typeof type === 'object';
  const el = node(select ? 'select' : 'input');
  if (select) {
    for (const [key, title] of Object.entries(type))
      el.add(new Option(title, key));
  } else el.type = type;
  if (type === 'checkbox') el.checked = !!value;
  else if (value !== undefined) el.value = value;
  el.name = name;
  el.autocomplete = 'off';
  el.required = required && type !== 'checkbox';
  if (type === 'number') {
    const [minimum, maximum] = {
      period: [60, 604800], budget: [0, 1e9], warn: [1, 100],
      days: [1, 365], priceUpdateHours: [1, 720], maxBytes: [1, 2 ** 40],
      actualMicros: [0, Number.MAX_SAFE_INTEGER / 1e6],
      inputPriceMicros: [0, 10000], outputPriceMicros: [0, 10000],
      monthCents: [0, 1e8],
    }[name] || [0, Number.MAX_SAFE_INTEGER];
    el.min = String(minimum);
    el.max = String(maximum);
    if (moneyUnits[name]) el.step = String(1 / moneyUnits[name]);
  }
  label.append(el);
  parent.append(label);
  return el;
}
// Keep exact integer money units all the way up to the service limits.
function moneyAmount(el) {
  const multiplier = moneyUnits[el.name];
  const decimals = Math.log10(multiplier);
  const [whole, fraction = ''] = el.value.split('.');
  if (!/^\d*(\.\d+)?$/.test(el.value) || fraction.length > decimals)
    throw Error('请按标示单位输入，最多 ' + decimals + ' 位小数');
  const amount = Number(whole + fraction.padEnd(decimals, '0'));
  if (!Number.isSafeInteger(amount)) throw Error('金额超过允许范围');
  return amount;
}
const parts = (input) => input.value.split(',').map((s) => s.trim()).filter(Boolean);

// Values submitted to the existing API are aliases. Hold the original
// revision until save so an intervening rename cannot silently rebind them.
function memberPicker(el, choices, selected = null, bindings = {}) {
  const chosen = {...bindings};
  function bindingSelect(name) {
    const a = state.accounts[name];
    if (!selected || !a?.models?.length) return null;
    const select = node('select');
    select.dataset.accountRef = a.ref;
    select.setAttribute('aria-label', name + ' 的路由模型');
    for (const m of a.models) select.add(new Option(
      vendors[m.target] + ' · ' + m.model + (m.enabled ? '' : ' · 已停用'), m.ref));
    select.value = chosen[a.ref] || a.defaultModelRef;
    select.onchange = () => { chosen[a.ref] = select.value; };
    return select;
  }
  const panel = node('div', undefined, 'picker');
  const source = node('select');
  source.setAttribute('aria-label', selected ? '选择账号' : '选择路由组');
  const addItem = button('加入', () => {
    if (!source.value) return;
    el.value = [...parts(el), source.value].join(',');
    refresh();
  });
  const list = node('ol');
  function refresh() {
    const names = parts(el);
    const namesSet = new Set(names);
    const previous = selected?.value;
    source.replaceChildren();
    for (const choice of choices)
      if (!namesSet.has(choice)) source.add(new Option(choice, choice));
    source.disabled = !source.length || names.length >= (selected ? 32 : 64);
    addItem.hidden = source.disabled;
    if (selected) {
      selected.replaceChildren();
      for (const name of names) selected.add(new Option(name, name));
      if (namesSet.has(previous)) selected.value = previous;
    }
    function move(i, shift) {
      const [name] = names.splice(i, 1);
      if (shift) names.splice(i + shift, 0, name);
      el.value = names.join(',');
      refresh();
    }
    list.replaceChildren(...names.map((name, i) =>
      add(node('li'), node('span', (i + 1) + ' · ' + name), bindingSelect(name), actions(
        selected && i > 0 ? button('上移', () => move(i, -1)) : null,
        selected && i + 1 < names.length ? button('下移', () => move(i, 1)) : null,
        button('移出', () => move(i, 0)),
      ))));
  }
  add(panel, row(source, addItem), list);
  el.parentElement.after(panel);
  el.oninput = refresh;
  refresh();
  return panel;
}
function showConflict() {
  if (!draft || !state || draft.revision === state.revision) return;
  const {op, original, ref, fields, controls} = draft;
  const currentName = op === 'account'
    ? Object.keys(state.accounts).find((key) => state.accounts[key].ref === ref)
    : original;
  const target = op === 'account' ? state.accounts[currentName]
    : op === 'group' ? state.groups[original]
    : op === 'runtime' ? state : null;
  const rows = [];
  const display = (v) => typeof v === 'boolean' ? on(v) : String(v ?? '—');
  controls.forEach((el, i) => {
    if (el.type === 'password') {
      el.value = '';
      return;
    }
    if (el.disabled) return;
    const [key, label, type, before] = fields[i];
    const value = el.type === 'checkbox' ? el.checked : el.value;
    let current = key === 'name' || key === 'newName' ? currentName : target?.[key];
    if (moneyUnits[key] && Number.isFinite(current)) current /= moneyUnits[key];
    if (display(value) === display(current) && display(before) === display(current))
      return;
    const format = (v) => typeof type === 'object' ? type[v] ?? display(v) : display(v);
    rows.push([label, format(before), format(value), format(current)]);
  });
  $('#warning').textContent = '设备配置已变更。已保留非敏感草稿，旧修订无法保存。请核对差异后重新编辑。';
  const host = $('#conflict');
  host.hidden = false;
  host.replaceChildren(table(['设置', '原值', '草稿', '设备当前值'], rows));
}
function edit(title, op, fields, extra = {}, tip = '') {
  const parent = $('#fields');
  parent.replaceChildren();
  editor.querySelector('h2').textContent = title;
  $('#warning').textContent = '';
  $('#conflict').hidden = true;
  $('#conflict').replaceChildren();
  if (tip) parent.append(node('p', tip));
  const controls = fields.map((args) => field(parent, ...args));
  const revision = state.revision;
  const inputs = Object.fromEntries(controls.map((e) => [e.name, e]));
  draft = {op, revision, original: extra.name || inputs.name?.value,
           ref: extra.ref, fields, controls};
  $('#cancel').onclick = () => editor.close();
  editor.onclose = () => {
    parent.replaceChildren();
    $('#conflict').replaceChildren();
    draft = null;
  };
  editor.querySelector('form').onsubmit = async (e) => {
    e.preventDefault();
    if (revision !== state.revision) return showConflict();
    $('#save').disabled = true;
    const cmd = {op, ...extra, revision};
    const summary = [title];
    try {
      controls.forEach((el, i) => {
        if (el.disabled) return;
        const [key, label, type, old] = fields[i];
        let value = el.type === 'checkbox' ? el.checked : el.value;
        if (type === 'number') value = Number(value);
        if (['groups', 'members'].includes(key)) value = parts(el);
        cmd[key] = moneyUnits[key] ? moneyAmount(el) : value;
        if (type === 'password') {
          if (value) summary.push(label + ' · 将更新');
        } else if (String(old) !== String(value) || key === 'name') {
          const describe = (v) => typeof type === 'object' ? type[v] || '—'
            : typeof v === 'boolean' ? on(v) : v ?? '—';
          summary.push(label + ' · ' + describe(old) + ' → ' + describe(value));
        }
      });
      if (op === 'account') prepareAccount(cmd, summary);
      if (op === 'group') {
        cmd.bindings = Object.fromEntries(
          [...parent.querySelectorAll('select[data-account-ref]')].map(
            (el) => [el.dataset.accountRef, el.value]));
        for (const key of cmd.members) {
          const account = state.accounts[key];
          const a = account?.models?.find((m) => m.ref === cmd.bindings[account.ref]) || account;
          if (!a) throw Error('账号不存在，请重新选择');
          summary.push(
            key + ' / ' + vendors[a.target] + ' / ' + a.model +
            (a.rates ? ' · 预占上限 ' +
              usd((a.rates[0] * (a.rates[1] + a.rates[2])) / 1e12)
              : ' · 缺价，暂停调用'));
        }
      }
      if (op === 'reconcile') {
        if (!cmd.verified) throw Error('请先对照厂商记录核实');
        summary.push(tip, '实付合计 ' + usd(cmd.actualMicros / 1e6));
      }
      if (await change(cmd, summary.join('\n'))) editor.close();
    } catch (e) {
      if (e.status === 409) await reload().catch(() => {});
      if (state && revision !== state.revision) showConflict();
      else $('#warning').textContent = e.message;
    } finally {
      for (const el of controls) if (el.type === 'password') el.value = '';
      $('#save').disabled = false;
    }
  };
  openDialog(editor);
  return inputs;
}
const identityProviders = {
  responses: 'OpenAI', messages: 'Claude', gemini: 'Antigravity', xai: 'Grok',
};
const exportFields = ['project', 'queryProject', 'table', 'location', 'serviceId', 'maxBytes'];

function prepareAccount(cmd, summary) {
  if (cmd.newName === cmd.name) delete cmd.newName;
  if (!cmd.identityRef) {
    if (state.accounts[cmd.name]?.identityRef) {
      if (!cmd.call && !cmd.billing) throw Error('改用开发者接口须另行提供凭据');
      cmd.identityRef = '';
    } else delete cmd.identityRef;
  }
  else {
    summary.push('仅使用订阅权益，授权失效时停止调用。');
    return;
  }
  if (cmd.target === 'gemini') {
    if (cmd.exportApproved) {
      if (cmd.clearBilling) throw Error('请分别操作解除授权和启用查询');
      if (!cmd.billing || /[\s{}]/.test(cmd.billing))
        throw Error('请输入短时只读访问令牌，不接受密钥文件或授权头');
      cmd.exportBilling = Object.fromEntries(exportFields.map((k) => [k, cmd[k]]));
      summary.push('同意查询指定导出表，每次最多扫描 ' + cmd.maxBytes +
        ' 字节。查询可能单独计费。');
    }
    for (const key of exportFields) delete cmd[key];
  }
  delete cmd.exportApproved;
  if (cmd.billing && cmd.clearBilling) throw Error('请分别操作轮换和解除授权');
  summary.push(cmd.monitor ? '周期查询间隔 ' + cmd.period + ' 秒' : '仅手动查询');
}

function account(name = '') {
  const a = state.accounts[name] || {};
  const preferred = Object.keys(supplierName).find((key) =>
    supplierName[key] === accountFilter.supplier && key !== 'chat');
  const form = edit(
    name ? '编辑账号 · ' + name : '添加开发者账号',
    'account',
    [
      [name ? 'newName' : 'name', '账号别名', 'text', a.alias || name],
      ['target', '开发者接口', vendors, a.target || preferred || 'responses'],
      ['model', '上游模型名（仅查账可留空）', 'text', a.model, false],
      ['scope', '共享额度范围别名', 'text', a.scope],
      ['identityRef', '订阅授权', {'': '开发者密钥'}, a.identityRef || '', false],
      ['call', '调用凭据', 'password', '', false],
      ['exportApproved', '确认启用或替换 BigQuery 查账，查询可能额外计费', 'checkbox', false],
      ['billing', '独立查账凭据', 'password', '', false],
      ['project', '账单项目、工作区或团队标识', 'password', '', false],
      ['queryProject', '查询执行项目', 'password', '', false],
      ['table', '导出表（项目.数据集.表）', 'password', '', false],
      ['location', '数据集所在区域', 'password', '', false],
      ['serviceId', '指定服务 ID', 'password', '', false],
      ['maxBytes', '单次扫描上限（字节，最多 1 TiB）', 'number', a.exportBilling?.maxBytes ?? ''],
      ['enabled', '启用账号', 'checkbox', a.enabled ?? true],
      ['monitor', '定期查询', 'checkbox', a.monitor],
      [
        'multiPeriod',
        '额外查询本周、本月开发者用量和费用',
        'checkbox',
        a.multiPeriod,
      ],
      ['period', '查询周期（秒）', 'number', a.period ?? 300],
      ['budget', '本机累计预算（美元，0 关闭）', 'number', a.budget ?? 0],
      ['warn', '预算提醒线（%）', 'number', a.warn ?? 80],
      ...(name
        ? [
            ['clearBilling', '解除查账授权', 'checkbox', false],
            ['clearCall', '解除调用授权', 'checkbox', false],
          ]
        : []),
    ],
    name ? {ref: a.ref, name} : {},
    '凭据留空保留已有值。共享项目请用同一额度别名。查账凭据可能具有组织管理权限，请按需提供。',
  );
  const config = node('p', a.exportBilling?.enabled
    ? '已启用 BigQuery，每次上限 ' + a.exportBilling.maxBytes +
      ' 字节。更换时须重新填写全部参数。'
    : 'BigQuery 默认关闭。需有已启用的导出表及短时只读授权，不上传账号文件。');
  form.exportApproved.parentElement.before(config);
  const show = (input, visible, required = false) => {
    input.disabled = !visible;
    input.parentElement.hidden = !visible;
    if (!visible && input.type === 'password') input.value = '';
    input.required = visible && required;
  };
  function syncFields() {
    const gemini = form.target.value === 'gemini';
    const subscription = !!form.identityRef.value;
    const exporting = !subscription && gemini && form.exportApproved.checked;
    config.hidden = subscription || !gemini;
    show(form.exportApproved, !subscription && gemini);
    show(form.billing, !subscription && (!gemini || exporting), exporting);
    form.billing.parentElement.firstChild.textContent = gemini
      ? 'BigQuery 短时只读访问令牌（不含 Bearer 前缀）' : '独立查账凭据';
    show(form.project, !subscription && (!gemini || exporting), exporting);
    form.project.parentElement.firstChild.textContent = gemini
      ? '被查账的项目' : '账单项目、工作区或团队标识';
    for (const key of exportFields.slice(1)) show(form[key], exporting, exporting);
    show(form.call, !subscription);
    if (form.clearBilling) show(form.clearBilling, !subscription && !exporting);
    if (form.clearCall) show(form.clearCall, !subscription);
    show(form.multiPeriod, !subscription);
    const identity = Object.values(state.identities || {}).find(
      (item) => item.ref && item.ref === form.identityRef.value);
    models.hidden = !subscription;
    models.textContent = identity
      ? '授权模型 ' + (identity.models?.join('、') || '未确认') : '';
  }
  const models = node('p');
  form.identityRef.parentElement.after(models);
  function selectTarget() {
    const provider = identityProviders[form.target.value];
    const id = form.identityRef;
    id.replaceChildren(new Option('开发者密钥', ''));
    for (const [alias, identity] of Object.entries(state.identities || {})) {
      if (provider && identity.provider === provider &&
          ((['invoke', 'usage'].some((kind) =>
            state.subscriptions?.[provider]?.[kind] && identity.permissions?.includes(kind)) &&
            ['valid', 'expiring'].includes(identity.status)) || a.identityRef === identity.ref)) {
        id.add(new Option(alias, identity.ref));
        if (identity.ref === a.identityRef) id.value = identity.ref;
      }
    }
    show(id, id.length > 1);
    form.exportApproved.checked = false;
    syncFields();
  }
  form.target.onchange = () => {
    for (const input of $('#fields').querySelectorAll('input[type=password]'))
      input.value = '';
    selectTarget();
  };
  form.identityRef.onchange = syncFields;
  form.exportApproved.onchange = syncFields;
  selectTarget();
}
function group(name = '') {
  const g = state.groups[name] || {};
  const form = edit(
    name ? '编辑路由 · ' + name : '新建路由',
    'group',
    [
      ['name', '客户端模型别名', 'text', name],
      [
        'members',
        '账号顺序（英文逗号分隔）',
        'text',
        g.members?.join(',') || '',
      ],
      [
        'selected',
        '手动锁定账号',
        Object.fromEntries(Object.keys(state.accounts).map((k) => [k, k])),
        g.selected || Object.keys(state.accounts)[0],
      ],
      ['auto', '自动切换后续新请求', 'checkbox', g.auto],
      [
        'inputPriceMicros',
        '输入单价上限（美元 / 百万 Token）',
        'number',
        (g.inputPriceMicros || 0) / 1e6,
      ],
      [
        'outputPriceMicros',
        '输出单价上限（美元 / 百万 Token）',
        'number',
        (g.outputPriceMicros || 0) / 1e6,
      ],
      [
        'monthCents',
        '每月支出上限（美元 · UTC）',
        'number',
        (g.monthCents || 0) / 100,
      ],
      [
        'mappingApproved',
        '确认跨平台、模型映射、数据去向与费用',
        'checkbox',
        false,
      ],
    ],
    name ? {groupRef: g.id} : {},
    '选择账号后可调整顺序。三项均为零时暂停调用。按完整上下文和价目最高档预占，每次请求只尝试一次。',
  );
  if (name) form.name.readOnly = true;
  memberPicker(form.members, Object.keys(state.accounts), form.selected, g.bindings);
}
function grant() {
  const form = edit(
    '签发访问凭据',
    'grant',
    [
      ['name', '用途别名'],
      ['role', '授权类型', roles, 'invoke'],
      ['groups', '路由组（英文逗号分隔，管理授权留空）', 'text', '', false],
      [
        'accountTotals',
        '允许只读密钥查看共享账号的跨组汇总',
        'checkbox',
        false,
      ],
      ['officialReadings', '允许只读密钥查看共享官方读数', 'checkbox', false],
      ['days', '有效天数', 'number', 30],
    ],
    {},
    '新凭据只显示一次。统计默认限制在所选组内，扩大读取范围须分别确认。',
  );
  const picker = memberPicker(form.groups, Object.keys(state.groups));
  form.role.onchange = () => {
    const admin = form.role.value === 'admin';
    picker.hidden = form.groups.parentElement.hidden = form.groups.disabled = admin;
    form.groups.required = !admin;
    for (const field of [form.accountTotals, form.officialReadings]) {
      field.disabled = field.parentElement.hidden = form.role.value !== 'stats';
      if (field.disabled) field.checked = false;
    }
  };
  form.role.onchange();
}
async function refresh(name) {
  const r = await command({op: 'refresh', name});
  selectedBatch = r;
  notice('已受理 ' + r.total + ' 个账号，新增 ' + r.started + ' 项任务');
  await reload();
}
async function updateBatch(snap) {
  const batch = selectedBatch;
  if (!batch?.batchId) return;
  if (batch.batchId === snap.refreshBatch?.batchId) {
    selectedBatch = snap.refreshBatch;
    return;
  }
  if (batch.expired || (!batch.running && !batch.waiting)) return;
  try {
    const status = await command({op: 'refreshStatus', batchId: batch.batchId});
    if (selectedBatch === batch) selectedBatch = status;
  } catch (e) {
    if (e.status !== 400) throw e;
    if (selectedBatch === batch) selectedBatch = {...batch, expired: true};
  }
}
function batchProgress(batch, parent) {
  const summary = card(
    '账号刷新',
    badge(batch.expired ? '批次已失效' :
      batch.unfinished ? '未完成 ' + batch.unfinished : '已结束',
      !batch.failed && !batch.unfinished && !batch.expired),
    parent,
  );
  const statuses = {
    waiting: '等待', running: '执行', ok: '成功', failed: '失败',
    skipped: '跳过', changed: '配置变更', interrupted: '中断',
  };
  summary.append(node('p', ['共 ' + batch.total,
    ...Object.entries(statuses).map(([k, v]) => v + ' ' + batch[k])].join(' · ')));
  if (selectedBatch && batch.batchId !== state.refreshBatch?.batchId)
    summary.append(button('查看设备最新批次', () => {
      selectedBatch = null;
      showBatch();
    }));
  const details = node('details');
  add(details, node('summary', '逐项结果'), table(
    ['账号', '状态', '原因', '下次可查'],
    Object.entries(batch.items).map(([name, status]) => {
      const entry = batch.details?.[name];
      return [name, statuses[status] || status,
        causes[entry?.reason] || entry?.reason || '—', when(entry?.next)];
    }),
  ));
  summary.append(details);
}
function showBatch() {
  const parent = $('#batch');
  if (!parent) return;
  const batch = selectedBatch || state.refreshBatch;
  const opened = parent.querySelector('details')?.open;
  parent.replaceChildren();
  if (batch) {
    batchProgress(batch, parent);
    parent.querySelector('details').open = !!opened;
  }
}
function go(i) {
  tab = i;
  history.replaceState(null, '', '#' + tabs[i]);
  render();
}
function routeBoard() {
  const rail = card(
    '模型路由',
    tab === 3 ? null : button('管理路由', () => go(3)),
  );
  rail.className = 'rail';
  const names = Object.keys(state.groups);
  if (!names.length) {
    add(
      rail,
      node('p', '还没有路由。先添加开发者账号，再为客户端分配一个模型别名。'),
      button('添加账号', () => account()),
    );
  }
  for (const active of state.active || []) {
    if (active.retired) rail.append(node('p', '在途 · 已删除路由组 ' +
      active.group + ' · ' + active.model));
  }
  for (const [name, g] of Object.entries(state.groups)) {
    const wanted = g.auto ? g.members[0] : g.selected;
    const last = g.recent && [
      Object.keys(state.accounts).find(
        (k) => state.accounts[k].ref === g.recent.account,
      ) || '已解绑',
      g.recent,
    ];
    const live = (state.active || []).filter((r) => r.groupRef && r.groupRef === g.id);
    const selected = live
      .map((r) =>
        Object.keys(state.accounts).find(
          (k) => state.accounts[k].ref === r.ref,
        ),
      )
      .filter(Boolean);
    const cell = (caption, title, detail) =>
      box(node('small', caption), node('b', title), node('p', detail));
    const line = () => node('div', undefined, 'track');
    add(
      rail,
      add(
        node('div', undefined, 'flow'),
        add(cell('客户端模型', name, g.auto ? '按优先级切换' : '手动锁定'),
          button('切换账号', () => switchDialog(null, name))),
        line(),
        cell(g.auto ? '首选账号' : '锁定账号', wanted, routeModel(g, wanted)),
        line(),
        selected.length
          ? cell(
              '正在使用',
              [...new Set(selected)].join('、'),
              live.length + ' 个请求进行中',
            )
          : cell(
              '最近实际使用',
              last?.[0] || '尚无调用',
              last
                ? last[1].model +
                    (last[1].stamp ? ' · ' + when(last[1].stamp) : '')
                : '等待新请求',
            ),
      ),
    );
  }
}
const sourceTitles = {
  model: '模型目录', usage: '用量', cost: '费用', invoices: '上月发票',
  balance: '预付余额', export: 'BigQuery 导出', subscription: '订阅额度',
};
function sourceDetails(name, reading) {
  const lines = node('details');
  lines.dataset.reading = name;
  lines.append(node('summary', '来源与刷新记录'));
  for (const [key, item] of Object.entries(reading)) {
    if (!item || typeof item !== 'object' || Array.isArray(item)) continue;
    const kind = key.split('.')[0].replace(/Week$|Month$/, '');
    const title = (key.endsWith('Week') ? '本周' : key.endsWith('Month') ? '本月' : '') +
      (sourceTitles[kind] || kind) + (item.modelName ? ' · ' + item.modelName : '');
    const blocked = item.blockedUntil || reading.blockedUntil;
    const problem = item.error || item.skipped;
    const access = blocked > Date.now() / 1000
      ? '限流至 ' + when(blocked)
      : '下次可查 ' + when(item.next ?? reading.next);
    add(lines, node('strong', title + (item.stale ? ' · 已过期' : '')),
      node('small', '最近成功 ' + when(item.success)),
      node('small', '最近尝试 ' + when(item.attempt)),
      node('small', access),
      problem ? node('small', causes[problem] || String(problem), 'bad') : null);
  }
  if (lines.childElementCount === 1) lines.append(node('small', '尚无来源读数'));
  return lines;
}
function windows(a) {
  const out = box();
  const limits = a.windows || [];
  if (a.reading.subscription?.plan)
    out.append(node('small', '套餐 ' + a.reading.subscription.plan));
  const now = Math.floor(Date.now() / 1000);
  const valid = limits.filter((w) => !w.stale && !w.waiting &&
    (!w.reset || w.reset > now));
  const highest = valid.filter((w) => Number.isFinite(w.usedPercent))
    .sort((x, y) => y.usedPercent - x.usedPercent)[0];
  const earliest = valid.filter((w) => w.reset)
    .sort((x, y) => x.reset - y.reset)[0];
  for (const item of limits) {
    const left = item.resetIn ?? (item.reset - now);
    const next = state.clockValid === false ? '设备时间待同步' : item.waiting || (item.reset && left <= 0)
      ? '等待刷新' : !item.reset ? '重置时间未知' : left + ' 秒后重置';
    const flags = [
      item === highest && '最紧张', item === earliest && '最近重置',
      item.exhausted ? '已耗尽' : item.warning && '临界',
      item.stale && '已过期',
    ].filter(Boolean);
    const units = {requests: '请求', tokens: 'Token', 'input-tokens': '输入 Token',
      'output-tokens': '输出 Token'};
    const origin = item.source === 'responseHeader' ? '调用限流' : '订阅';
    const caption = [origin, item.model, item.period, item.bucket, units[item.unit] || item.unit]
      .filter(Boolean).join(' · ');
    const values = [];
    if (Number.isFinite(item.remaining)) {
      values.push('剩余 ' + num(item.remaining) +
        (Number.isFinite(item.limit) ? ' / ' + num(item.limit) : ''));
    }
    if (Number.isFinite(item.usedPercent)) values.push('已用 ' + num(item.usedPercent) + '%');
    out.append(node('small',
      [caption, ...values, next, ...flags].join(' · '),
      item.warning || item.exhausted || item.stale ? 'bad' : ''));
  }
  for (const [key, label] of [
    ['export', '今日'], ['exportWeek', '本周'], ['exportMonth', '本月'],
  ]) {
    const item = a.reading[key];
    if (!item) continue;
    const currency = item.currency || '未知币种';
    out.append(node('small', label + ' BigQuery 导出 · 费用 ' +
      num(item.cost) + ' ' + currency + ' · 抵扣 ' + num(item.credits) +
      ' · ' + num(item.billedBytes) + ' 计费字节' +
      (item.exported ? ' · 最近导出 ' + when(item.exported) : '') +
      (item.stale ? ' · 已过期' : '')));
  }
  for (const [label, suffix] of [
    ['本周', 'Week'],
    ['本月', 'Month'],
  ]) {
    const usage = a.reading['usage' + suffix];
    const cost = a.reading['cost' + suffix];
    if (usage || cost)
      out.append(
        node(
          'small',
          label +
            ' · ' +
            num(usage?.tokens) +
            ' Token · ' +
            (a.target === 'xai'
              ? '目录计价 ' + usd(usage?.listedUsd)
              : usd(cost?.usd)) +
            (usage?.stale || cost?.stale ? ' · 已过期' : ''),
        ),
      );
  }
  if (a.reading.invoices) {
    const bills = a.reading.invoices;
    out.append(
      node(
        'small',
        '上月已付月结发票 ' +
          usd(bills.paidUsd) +
          (bills.stale ? ' · 已过期' : ''),
      ),
    );
  }
  if (a.reading.balance)
    out.append(
      node(
        'small',
        '团队预付余额 ' +
          usd(a.reading.balance.prepaidUsd) +
          (a.reading.balance.stale ? ' · 已过期' : ''),
      ),
    );
  for (const [key, item] of Object.entries(a.reading)) {
    if (item?.error)
      out.append(
        node(
          'small',
          key + ' · ' + item.error + ' · 上次成功 ' + when(item.success),
          'bad',
        ),
      );
  }
  if (!limits.length) out.append(node('small', a.identityRef ? '未获订阅额度' : '未取得限流窗口'));
  return out;
}
function routeModel(group, name) {
  const a = state.accounts[name];
  const m = a?.models?.find((m) => m.ref === group.bindings?.[a.ref]);
  return m ? vendors[m.target] + ' / ' + m.model : a?.model || '未配置模型';
}

function accounts(full) {
  if (full) supplierPanel();
  const section = card(
    full ? '账号与模型' : '账号状态',
    button(
      full ? '添加账号' : '全部账号',
      () => (full ? account() : go(1)),
      full ? 'primary' : '',
    ),
  );
  section.className = 'accounts';
  const rows = Object.entries(state.accounts).filter(([, a]) => {
    if (!full) return true;
    const h = a.health;
    const health = a.availability || (!a.enabled ? 'disabled' :
      (h.blocked || h.billing || !a.callable) ? 'abnormal' :
      h.until > Date.now() / 1000 ? 'cooling' : 'available');
    return (!accountFilter.supplier || a.provider === accountFilter.supplier) &&
      (!accountFilter.kind || accountFilter.kind === a.credentialType) &&
      (!accountFilter.health || accountFilter.health === health);
  }).map(([k, a]) => {
    const u = a.usage,
      r = a.reading;
    const status = !a.enabled
      ? '已停用'
      : a.health.billing
        ? causes[a.health.reason] || '计费待核实'
        : a.health.blocked
          ? '需重新授权'
          : a.health.until > Date.now() / 1000
            ? '冷却中'
            : state.refreshing.includes(k)
              ? '刷新中'
              : r.stale
                ? '读数已过期'
                : a.accessStatus === 'authorized' ? '已授权'
                : r.model?.available
                  ? '模型可见'
                  : '待验证';
    const budget = box(node('span', usd(u.estimatedUsd)));
    if (a.budget > 0 && Number.isFinite(u.estimatedUsd)) {
      const meter = node('meter');
      meter.max = a.budget;
      meter.value = u.estimatedUsd;
      budget.append(
        meter,
        node(
          'small',
          num((u.estimatedUsd / a.budget) * 100) + '% · 预算 $' + a.budget,
          u.estimatedUsd * 100 >= a.warn * a.budget ? 'bad' : '',
        ),
      );
    }
    const b = a.budgetSummary;
    if (b?.limitUsd) {
      budget.append(node('small', '参考剩余 ' + usd(b.remainingUsd) +
        ' · 未估价 ' + b.unpriced + ' 次'));
      if (['warning', 'exceeded'].includes(b.status))
        budget.append(node('strong', b.status === 'exceeded' ?
          '达到累计预算' : '预算提醒', 'bad'));
    }
    const cells = [
      box(
        node('strong', a.alias || k),
        node('small', vendors[a.target] + ' · ' + (a.model || '仅查账')),
        full && a.models ? node('small', a.models.length + ' 个模型 · ' +
          a.models.map((m) => m.model).join('、')) : null,
        full ? node('small', (a.identityRef ? '订阅授权' : '开发者接口') +
          ' · ' + (a.callable ? '已配调用' : '调用未授权') +
          ' · ' + (a.identityRef ? (a.canReadQuota ? '订阅查额已授权' : '订阅查额未授权') :
            (a.billable ? '已配查账' : '查账未授权'))) : null,
        full ? node('small', '路由组 ' + (Object.entries(state.groups)
          .filter(([, g]) => g.members.includes(k)).map(([n]) => n).join('、') || '无')) : null,
      ),
      box(
        badge(status, ['模型可见', '已授权'].includes(status)),
        node(
          'small',
          a.rates
            ? '输入 / 输出最高 ' +
                usd(a.rates[1] / 1e6) +
                ' / ' +
                usd(a.rates[2] / 1e6) +
                ' 每百万 Token 计'
            : '无可核验价格',
        ),
      ),
      box(
        num(u.requests ?? 0),
        node('small', num(u.input) + ' 输入 / ' + num(u.output) + ' 输出'),
      ),
      budget,
    ];
    if (full)
      cells.push(
        box(
          a.target === 'xai' ? '目录计价 ' + usd(r.usage?.listedUsd)
            : a.exportBilling?.enabled ? '按导出表读取' : usd(r.cost?.usd),
          node('small', num(r.usage?.tokens) + ' Token · ' + a.scope),
          node('small', '最近完整更新 ' + when(r.success)),
          windows(a),
          sourceDetails(k, r),
          node(
            'small',
            [r.model?.error, r.usage?.error, r.cost?.error]
              .filter(Boolean)
              .join(' / '),
            'bad',
          ),
        ),
      );
    cells.push(
      actions(
        button('刷新', () => refresh(k)),
        button('编辑', () => account(k)),
        full ? button('模型管理', () => manageModels(k)) : null,
        full && a.callable ? button('切换到此账号', () => switchDialog(k)) : null,
        a.health.billing
          ? button('核实计费', () =>
              change(
                {op: 'verifyBilling', name: k, ref: a.ref, verified: true,
                  billingRevision: a.health.billingRevision},
                '已在厂商确认 ' + k + ' 恢复可用，请核对全部关联账号并解除整组计费暂停。',
              ),
            )
          : null,
        full
          ? button(
              '解绑',
              () => change({op: 'deleteAccount', name: k}, '仅从设备解绑 ' + k),
              'danger',
            )
          : null,
      ),
    );
    return cells;
  });
  section.append(
    rows.length
      ? table(
          [
            '别名 / 模型',
            '状态',
            '本机请求',
            '本机估价',
            ...(full ? ['官方读数 · UTC'] : []),
            '操作',
          ],
          rows,
        )
      : empty(
          '尚未添加账号',
          '调用和账单可分别授权。个人订阅不会自动转为付费调用。',
          button('添加账号', () => account(), 'primary'),
        ),
  );
  if (full) subscriptions();
}
function desktopClients(panel) {
  const section = node('details');
  section.dataset.reading = 'desktop-session';
  section.append(node('summary', '配对电脑 · Codex 对话'));
  section.append(node('p', '只连接打开本网页的局域网电脑。请在电脑端完成 ChatGPT 登录并选择工作目录。使用已有受信任 TLS 的 Codex App Server，操作权限由电脑端决定。连接闲置 15 分钟或关闭最后一个管理页面后断开。'));
  const run = async (op, fields) => {
    const result = await request('desktop', {op, ...fields});
    await reload();
    return result;
  };
  for (const client of state.desktopClients || []) {
    section.append(row(node('strong', client.name),
      badge(client.connect ? '可配对 · 待实测' : '暂不可配对')),
      node('p', client.reason));
  }
  const peers = state.desktop || [];
  for (const peer of peers) {
    const ref = peer.ref;
    const limits = peer.windows.map(w =>
      w.bucket + ' · ' + w.minutes + ' 分钟已用 ' + w.used + '% · ' + when(w.reset) + ' 重置');
    section.append(
      row(node('strong', peer.alias), badge(peer.busy ? '回复中' :
        peer.selected ? '当前会话' : '已连接')),
      node('p', limits.join(' / ') || '尚无有效的额度读数'),
      actions(
        button('查额度', () => run('usage', {ref})),
        button('选择会话', () => run('select', {ref})),
        button('断开', () => run('disconnect', {ref}), 'danger'),
      ),
    );
    if (peer.selected) {
      const input = node('textarea');
      input.maxLength = 4096;
      input.placeholder = '给 ' + peer.alias + ' 发送一条消息';
      input.setAttribute('aria-label', '电脑端对话');
      input.style.width = '100%';
      section.append(input, button('发送到电脑', async () => {
        const text = input.value.trim();
        if (!text) return;
        input.value = '';
        const epoch = sessionEpoch;
        const reply = await run('turn', {ref, text});
        if (epoch === sessionEpoch && state?.desktop?.some(p => p.ref === ref)) {
          const dialog = node('dialog');
          dialog.dataset.desktop = ref;
          const body = node('p', reply.text);
          body.style.whiteSpace = 'pre-wrap';
          body.style.overflowWrap = 'anywhere';
          dialog.append(node('h2', peer.alias + ' · 电脑端回复'), body,
            button('关闭', () => dialog.close()));
          dialog.addEventListener('close', () => dialog.remove(), {once:true});
          document.body.append(dialog);
          openDialog(dialog);
        }
      }, 'primary'));
    }
  }
  if (!state.otpBound) {
    section.append(node('p', '连接前请在触屏绑定验证器。'));
  } else if (peers.length < 4) {
    const alias = field(section, 'clientAlias', '电脑连接别名');
    alias.maxLength = 12;
    const port = field(section, 'clientPort', '电脑上的安全连接端口', 'number');
    port.min = '1024';
    port.max = '65535';
    const key = field(section, 'clientKey', '客户端专用连接凭据', 'password');
    section.append(node('p', '仅填写 App Server 连接令牌。请勿输入账号密码、登录文件或 API Key。'),
      button('连接官方客户端', async () => {
        const fields = {client:'codex', alias:alias.value.trim(), port:port.valueAsNumber};
        const otp = await verify('连接此电脑的 Codex 会话 ' + fields.alias +
          '，端口 ' + fields.port + '。在此网页发出的消息可能触发所选工作目录内的操作。');
        if (!otp) { key.value = ''; return; }
        const connectionProof = key.value;
        key.value = '';
        await run('pair', {...fields, connectionProof, otp});
      }));
  }
  panel.append(section);
}
function subscriptions() {
  const panel = card('个人订阅');
  panel.append(node('p', '在电脑上的官方客户端使用订阅。设备不向内网程序提供个人订阅模型。'));
  desktopClients(panel);
  const providers = node('div', undefined, 'plans');
  for (const [label, url] of Object.entries(links)) {
    const provider = label === 'ChatGPT' ? 'OpenAI' : label;
    const item = state.subscriptions?.[provider] || {};
    const link = node('a', label + ' ↗');
    link.href = url;
    link.rel = 'noopener noreferrer';
    link.target = '_blank';
    const plan = box(link);
    if (!item.canLogin) {
      plan.append(node('small', item.reason || '未取得设备授权'));
    } else {
      const allowed = [
        ['canLogin', '登录'], ['usage', '查额'], ['invoke', '调用'], ['switch', '切换'],
      ].map(([key, title]) => title + (item[key] ? '可用' : '受限'));
      add(plan, node('small', allowed.join(' · ')),
        item.reason ? node('small', item.reason) : null,
        button('发起授权', () => edit('授权 ' + label, 'linkStart',
          [['name', '新授权别名']], {provider},
          '仅在服务商官方页面完成本人确认。请勿填写登录口令或复制会话材料。')));
    }
    providers.append(plan);
  }
  panel.append(providers);
  const status = {
    valid: '有效', failed: '续期失败', revoked: '已撤销', unknown: '撤销待核对',
    expired: '已失效', expiring: '即将到期', pending: '等待确认',
  };
  for (const [name, item] of Object.entries(state.identities || {})) {
    const provider = state.subscriptions?.[item.provider];
    const controls = actions();
    function action(op, title) {
      controls.append(button(title, () => change(
        {op, name, ref: item.ref}, title + ' · ' + name +
          (op === 'linkRevoke' ? '。上游确认后这份授权将无法继续使用。' : '')),
        ['linkRevoke', 'linkForget'].includes(op) ? 'danger' : ''));
    }
    if (item.pending) action('linkCancel', '取消登录');
    else if (provider?.canLogin) {
      action('linkStart', '重新授权');
      if (['valid', 'expiring', 'failed'].includes(item.status)) action('linkRenew', '续期');
      if (item.status !== 'revoked') action('linkRevoke', '上游撤销');
    }
    if (!item.pending && item.ref) action('linkForget', '移除本机登记');
    const rowBox = add(node('div', undefined, 'box'),
      row(node('strong', name + ' · ' + (item.provider || '授权中')), controls),
      node('p', (item.pending ? '等待确认' : status[item.status] || '未验证') +
        ' · 到期 ' + when(item.expires)));
    if (item.permissions) {
      const perms = {usage: '查额', invoke: '调用', switch: '切换'};
      rowBox.append(node('p', '已授予 ' +
        (item.permissions.map((p) => perms[p]).join('、') || '无') +
        ' · 模型 ' + (item.models?.join('、') || '未确认')));
    }
    panel.append(rowBox);
  }
}
function metrics(obj) {
  const data = [
    ['本机请求', num(obj.requests)],
    [
      '成功率',
      obj.requests ? num((obj.successes * 100) / obj.requests) + '%' : '无样本',
    ],
    ['输入 Token', num(obj.input)],
    ['输出 Token', num(obj.output)],
  ];
  view.append(
    add(
      node('section', undefined, 'metrics'),
      ...data.map(([title, value]) =>
        box(node('small', title), node('b', value)),
      ),
    ),
  );
}
function overview() {
  routeBoard();
  const totals = {requests: 0, successes: 0};
  for (const {usage} of Object.values(state.accounts)) {
    for (const key of ['requests', 'successes', 'input', 'output']) {
      if (Number.isFinite(usage[key]))
        totals[key] = (totals[key] || 0) + usage[key];
    }
  }
  metrics(totals);
  accounts(false);
  const cols = add(node('div', undefined, 'columns'));
  view.append(cols);
  const left = card('最近切换', null, cols);
  for (const evt of state.switches.slice(0, 4)) {
    const reason = {
      preferredUnavailable: '首选不可用，已使用备用账号',
      preferred: '重新选用首选账号',
      manual: '按手动锁定切换',
    };
    const alias = Object.keys(state.accounts).find(
      (k) => state.accounts[k].ref === evt.actual,
    );
    left.append(
      node(
        'p',
        (evt.stamp ? when(evt.stamp) : '合成示例') +
          ' · ' +
          evt.group +
          ' · ' +
          (reason[evt.reason] || causes[evt.reason] || evt.reason) +
          ' · ' +
          (alias || '已解绑'),
      ),
    );
  }
  if (!state.switches.length) left.append(node('p', '尚无自动切换记录。'));
  const right = card(
    '内网访问',
    badge(on(state.externalEnabled), state.externalEnabled),
    cols,
  );
  add(
    right,
    node(
      'p',
      state.grants.length +
        ' 项授权 · ' +
        (state.otpBound ? '验证器已绑定' : '请先在设备上绑定验证器'),
    ),
    node('code', location.origin),
  );
}
function utc(value) {
  return Number.isFinite(value)
    ? new Date(value * 1000).toISOString().slice(0, 19).replace('T', ' ') : '未知';
}
async function downloadUsage(kind, filters) {
  const session = sessionEpoch;
  const cmd = {
    op: 'historyExport', kind, filters,
    revision: state.revision, historyEpoch: state.historyEpoch,
  };
  const send = async () => {
    const reply = await fetch('/api/v1/history/export', {
      method: 'POST', cache: 'no-store', redirect: 'error',
      headers: {'X-Dashboard': '1', 'Content-Type': 'application/json'},
      body: JSON.stringify(cmd),
    });
    if (reply.status === 401) await login();
    if (reply.status === 409) throw Error('导出忙或留存已变化，请重新查询。');
    if (!reply.ok || session !== sessionEpoch) throw Error('导出未完成，请核对权限和动态码。');
    return reply;
  };
  if (kind === 'details') {
    const preview = await (await send()).json();
    if (!preview.challenge || session !== sessionEpoch) return;
    const otp = await verify(preview.impact.join('\n'));
    if (!otp || !state || session !== sessionEpoch) return;
    Object.assign(cmd, {challenge: preview.challenge, otp});
  }
  const reply = await send();
  delete cmd.otp;
  if (!reply.headers.get('Content-Type')?.startsWith('text/csv'))
    throw Error('未收到统计文件');
  const blob = await reply.blob();
  if (appStopped || session !== sessionEpoch || !state) return;
  const a = node('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'usage-' + kind + '.csv';
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);
}
async function usage(generation) {
  const selectors = card(
    '历史筛选',
    badge('统计留存' + on(state.historyEnabled), state.historyEnabled),
  );
  const form = node('form', undefined, 'filters');
  const all = {'': '全部'};
  field(
    form,
    'account',
    '账号',
    {
      ...all,
      ...Object.fromEntries(
        Object.entries(state.accounts).map(([k, a]) => [a.ref, k]),
      ),
    },
    filter.account || '',
    false,
  );
  field(
    form,
    'vendor',
    '供应商',
    {...all, ...vendors},
    filter.vendor || '',
    false,
  );
  field(form, 'model', '上游模型', 'text', filter.model || '', false);
  field(
    form,
    'groupRef',
    '路由组',
    {
      ...all,
      ...Object.fromEntries(
        Object.entries(state.groups).map(([name, g]) => [g.id, name]),
      ),
    },
    filter.groupRef || '',
    false,
  );
  field(form, 'project', '额度范围别名', 'text', filter.project || '', false);
  field(
    form,
    'priceVersion',
    '价目版本',
    'text',
    filter.priceVersion || '',
    false,
  );
  field(form, 'start', '开始日期', 'date', filter.start || '', false);
  field(form, 'end', '结束日期', 'date', filter.end || '', false);
  field(
    form,
    'bucket',
    '时间粒度',
    {hour: '小时', day: '日', week: '周', month: '月'},
    filter.bucket || 'hour',
  );
  field(form, 'reason', '失败原因', {...all, ...causes, request: '请求无效',
    incomplete: '流中断', loss: '计量不完整'}, filter.reason || '', false);
  const dimensions = new Map([['account', '账号'], ['model', '模型']]);
  const choices = {'': '不展开'};
  for (const [key, label] of dimensions) choices[key] = '按' + label;
  field(form, 'breakdown', '展开明细', choices, filter.breakdown || '', false);
  form.append(node('button', '查询', 'primary'));
  form.append(button('重置', () => { filter = {}; historyPages = [null]; render(); }));
  form.onsubmit = (e) => {
    e.preventDefault();
    filter = Object.fromEntries(new FormData(form));
    historyPages = [null];
    render();
  };
  add(
    selectors,
    form,
    node(
      'p',
      '日期按 UTC 计算，包含结束日。官方账单与本机估价独立，缺少价格的请求不计入估价。',
    ),
  );
  const query = {...filter};
  for (const k of ['start', 'end']) {
    if (query[k])
      query[k] = Date.parse(query[k]) / 1000 + (k === 'end' ? 86400 : 0);
    else delete query[k];
  }
  const cursor = historyPages.at(-1);
  let page;
  try {
    page = await command({
      op: 'history', filters: cursor ? {...query, cursor} : query,
    });
  } catch (error) {
    if (cursor && generation === epoch && error.status === 409) {
      historyPages = [null];
      render();
      notice('历史分页已变化，已回到第一页。');
      return;
    }
    throw error;
  }
  const {points, summary, width, breakdown = [], gaps = [], nextCursor} = page;
  if (generation !== epoch || !state || appStopped || document.hidden) return;
  if (summary.requests || gaps.length) {
    selectors.append(
      node('p', '按已查询的完整范围导出。逐次明细仅含脱敏编号和计量数据，需验证动态码。'),
      actions(
        button('导出汇总 CSV', () => downloadUsage('summary', query)),
        state.otpBound ? button('导出逐次明细 CSV', () => downloadUsage('details', query)) : null,
      ),
    );
  }
  if (cursor || nextCursor) {
    selectors.append(actions(
      cursor ? button('上一批', () => { historyPages.pop(); render(); }) : null,
      node('span', '第 ' + historyPages.length + ' 批 · 汇总覆盖全范围'),
      nextCursor ? button('下一批', () => { historyPages.push(nextCursor); render(); }) : null,
    ));
  }
  if (gaps.length) {
    const warning = card('留存缺口', badge('以下范围记录不完整', false));
    warning.append(table(['开始（UTC）', '结束（UTC）', '缺失记录'], gaps.map((gap) =>
      [utc(gap.start), utc(gap.end), gap.paused ? '留存已关闭' : num(gap.count)])));
  }
  if (!points.length && !breakdown.length) {
    view.append(
      empty(
        '该时段没有统计记录',
        '启用留存后可查看新请求的趋势和耗时。',
        button('打开留存设置', () => openSettings('features')),
      ),
    );
    return;
  }
  metrics(summary);
  if (query.breakdown && breakdown.length) {
    const byAccount = query.breakdown === 'account';
    const title = dimensions.get(query.breakdown);
    const list = card('按' + title + '展开');
    const aliases = new Map(Object.entries(state.accounts).map(([k, a]) => [a.ref, k]));
    list.append(table([title, '请求', '成功率', '平均耗时 ms', 'Token/s',
      '输入', '输出', '估价 USD', '已计价', '缺样'], breakdown.map((item) => [
      byAccount ? aliases.get(item.key) || '已解绑 · ' + item.key : item.key,
      num(item.requests), item.requests ? num(item.successes * 100 / item.requests) + '%' : '无样本',
      num(item.latencyMs), num(item.tokensPerSecond), num(item.input), num(item.output),
      usd(item.estimatedUsd), num(item.priced), num(item.missing),
    ])));
  }
  if (!points.length) return;
  const section = card(
    'Token 趋势',
    badge('缺样 ' + summary.missing, !summary.missing),
  );
  const chart = node('div');
  chart.id = 'plot';
  section.append(chart);
  const series = [[], [], []];
  let prev = null;
  for (const p of points) {
    const boundary = new Date(p.bucket * 1000);
    boundary.setUTCMonth(boundary.getUTCMonth() + 1);
    const end = query.bucket === 'month' ? boundary.getTime() / 1000 : p.bucket + width;
    if (prev !== null && p.bucket > prev) {
      series[0].push(prev);
      series[1].push(null);
      series[2].push(null);
    }
    const gap = gaps.some((g) => g.start < end && g.end > p.bucket);
    series[0].push(p.bucket);
    series[1].push(gap ? null : p.input ?? null);
    series[2].push(gap ? null : p.output ?? null);
    prev = end;
  }
  if (window.uPlot && points.length > 1) {
    plot = new uPlot(
      {
        width: chart.clientWidth,
        height: 240,
        tzDate: (ts) => uPlot.tzDate(new Date(ts * 1000), 'Etc/UTC'),
        series: [
          {label: 'UTC'},
          {label: '输入', stroke: '#08746b', width: 2, spanGaps: false},
          {label: '输出', stroke: '#6e56b7', width: 2, spanGaps: false},
        ],
      },
      series,
      chart,
    );
  } else chart.replaceWith(node('p', '当前数据可在下表查看。'));
  section.append(
    node(
      'p',
      '平均总耗时 ' +
        num(summary.latencyMs) +
        ' ms · 首字 ' +
        num(summary.firstMs) +
        ' ms · ' +
        num(summary.tokensPerSecond) +
        ' Token/s（首字至结束） · 上游尝试 ' + num(summary.attempts) + ' 次 · 估价 ' +
        usd(summary.estimatedUsd) +
        ' · 已计价 ' +
        summary.priced +
        '/' +
        summary.requests,
    ),
  );
  section.append(
    table(
      [
        'UTC',
        '请求',
        '成功',
        '输入',
        '输出',
        '缓存读',
        '缓存写',
        '推理',
        '缺样',
        '估价 USD',
      ],
      [...points]
        .reverse()
        .map((p) => [
          new Date(p.bucket * 1000)
            .toISOString()
            .slice(0, 16)
            .replace('T', ' '),
          ...[
            'requests',
            'successes',
            'input',
            'output',
            'cacheRead',
            'cacheWrite',
            'reasoning',
            'missing',
          ].map((k) => num(p[k])),
          usd(p.estimatedUsd),
        ]),
    ),
  );
}
function unsettled() {
  const items = state.unsettled ?? Object.entries(state.groups)
    .filter(([, g]) => g.spending?.unknownMicros)
    .map(([name, g]) => ({name, groupRef: g.id, ...g.spending}));
  if (!items.length) return;
  const panel = card('待核账记录', badge(items.length + ' 项', false));
  panel.append(node('p', '按请求受理时的路由组和 UTC 月份核对，清除统计历史不影响账本。'));
  for (const {name, groupRef, period, unknownMicros, usedMicros} of items) {
    const label = (name || '已删除路由组') + ' · ' + groupRef;
    const text = period + ' UTC · 已结算 ' + usd(usedMicros / 1e6) +
      ' · 待核实 ' + usd(unknownMicros / 1e6);
    const reconcile = () => edit('核对未知支出 · ' + label, 'reconcile', [
      ['actualMicros', '合计实付（美元，最多六位小数）', 'number', ''],
      ['verified', '已对照厂商记录核实本组该月所有待结算请求', 'checkbox', false],
    ], {groupRef, period, unknownMicros}, text + '。本次仅解除上述待核实金额的预占。');
    panel.append(add(node('div', undefined, 'box'), row(
      box(node('strong', label), node('p', text)), button('核对未知支出', reconcile))));
  }
}
function routes() {
  routeBoard();
  unsettled();
  const changes = card('切换记录', button('更多记录', switchLog));
  for (const entry of (state.audit || []).filter((a) => a.op === 'switchAccount').slice(0, 4))
    changes.append(node('p', switchLabel(entry)));
  for (const evt of (state.switches || []).slice(0, 4))
    changes.append(node('p', switchLabel(evt)));
  const grid = card(
    '授权组与选择顺序',
    button('新建路由', () => group(), 'primary'),
  );
  for (const [k, g] of Object.entries(state.groups)) {
    const b = g.spending;
    add(
      grid,
      add(
        node('div', undefined, 'box'),
        row(
          node('strong', k),
          actions(
            button('编辑', () => group(k)),
            button(
              '删除',
              () => change({op: 'deleteGroup', name: k}, '删除路由 ' + k),
              'danger',
            ),
          ),
        ),
        node(
          'p',
          g.members
            .map((name) => name + ' · ' + routeModel(g, name))
            .join(' → '),
        ),
        b
          ? node(
              'p',
              b.limitMicros
                ? b.period +
                    ' · 月预算 ' +
                    usd(b.limitMicros / 1e6) +
                    ' · 已结算 ' +
                    usd(b.usedMicros / 1e6) +
                    ' · 在途 ' +
                    usd(b.heldMicros / 1e6) +
                    ' · 待核实 ' +
                    usd(b.unknownMicros / 1e6) +
                    ' · 可用 ' +
                    usd(b.remainingMicros / 1e6)
                : '未批准单价和月预算，调用暂停',
            )
          : null,
      ),
    );
  }
}
function access() {
  const api = card(
    '客户端入口',
    badge('内网访问' + on(state.externalEnabled), state.externalEnabled),
  );
  api.append(
    node('code', location.origin),
    node('p', '授权凭据仅在签发时显示。调用、只读和管理权限分别签发。'),
  );
  api.append(
    table(
      ['用途', '路径'],
      [
        ['模型列表', '/v1/models'],
        ['OpenAI', '/v1/chat/completions · /v1/responses'],
        ['Anthropic', '/v1/messages'],
        [
          'Gemini',
          '/v1beta/models/{model}:generateContent · :streamGenerateContent',
        ],
        ['只读', '/stats/v1/state · /stats/v1/history'],
        ['管理', '/manage/v1/state · /manage/v1/command'],
      ],
    ),
  );
  const c = card('访问授权', button('签发凭据', grant, 'primary'));
  c.classList.add('grants');
  c.append(
    table(
      ['用途', '权限', '范围', '到期时间', '操作'],
      state.grants.map((g) => [
        g.name,
        roles[g.role],
        (g.groups.join('、') || '业务管理') +
          (g.role === 'stats'
            ? (g.accountTotals ? ' · 跨组累计' : ' · 仅组内') +
              (g.officialReadings ? ' · 官方读数' : '')
            : ''),
        when(g.expires),
        actions(
          button('轮换', () => change(
            {op: 'rotateGrant', ref: g.ref},
            '轮换 ' + g.name + '，新凭据仅显示一次。',
          )),
          button('撤销', () => change({op: 'revoke', ref: g.ref}, '撤销授权 ' + g.name), 'danger'),
        ),
      ]),
    ),
  );
}
async function offline(file) {
  if (!file || !file.size || file.size > 4 * 1024 * 1024)
    throw Error('请选择单个不超过 4 MiB 的完整价格 JSON 文件');
  const response = await fetch('/api/v1/prices', {
    method: 'POST',
    redirect: 'error',
    headers: {'X-Dashboard': '1', 'Content-Type': 'application/json'},
    body: file,
  });
  if (response.status === 401) await login();
  if (!response.ok) throw Error('暂存失败，请检查登录和价格文件格式');
  const offer = await response.json();
  priceFile.value = '';
  await approvePrices(offer);
}
function approvePrices(offer) {
  const {uploadId, sha256, models} = offer;
  return change(
    {op: 'importPrices', uploadId, sha256, revision: offer.revision ?? state.revision},
    '请与可信来源核对价格文件 SHA-256\n' + sha256 +
      '\n可计价模型 ' + models + ' 个。导入成功后暂停定期更新。' +
      '也可取消后在触屏确认，暂存有效期为 5 分钟。',
  );
}
function restorePrices(sha256, bundled) {
  return change(
    {op: 'rollbackPrices', sha256, bundled},
    (bundled ? '恢复随包价目' : '恢复上一价目') +
      '，成功后暂停定期更新。请核对 SHA-256\n' + sha256,
  );
}
function enterStopped(detail = '') {
  if (appStopped) return;
  appStopped = true;
  clearInterval(pollTimer);
  clearTimeout(noticeTimer);
  window.waitForLogin?.(false);
  if (live) {
    live.onclose = live.onmessage = null;
    live.close();
    live = null;
  }
  if (storageStarted) {
    window.storageView?.stop?.();
    storageStarted = false;
  }
  for (const d of document.querySelectorAll('dialog[open]')) d.close();
  $('#presence').textContent = '已完全退出';
  window.uiShell.showStopped('AI Dashboard', detail);
}

async function requestQuit() {
  if (!state || appStopped) return;
  const {revision, serviceInstance} = state;
  const activeCalls = state.active?.length || 0;
  const activeScans = state.refreshing?.length || 0;
  const activeTask = activeCalls || activeScans || state.priceUpdate?.busy
    ? `在途调用 ${activeCalls} 个 · 刷新中 ${activeScans} 个` +
      (state.priceUpdate?.busy ? ' · 价格更新中' : '')
    : '空闲';
  const confirmed = await window.uiShell.confirm({
    title: '确认完全退出 AI Dashboard',
    summary: '主动停止本次服务并进入动态码复核，跳过 30 秒等待和后台常驻规则。',
    impacts: [
      `当前任务：${activeTask}`,
      `在线网页：${state.webClients ?? 1} 个（所有网页将断开并停止自动重连）`,
      '停止接收新调用，结束在途连接和网关进程，保留审计记录。',
      '保留开机自启、后台偏好、账号、路由与历史统计数据。',
    ],
    confirmText: '下一步验证动态码',
    danger: true,
  });
  if (!confirmed) return;
  try {
    const res = await change(
      {op: 'stop', serviceInstance, revision},
      '完全退出 AI Dashboard 服务\n停止接收新调用，结束在途连接和网关进程，保留审计记录与配置。',
    );
    if (res) enterStopped();
  } catch (e) {
    notice(e.message);
  }
}

function initSettingsDrawer() {
  drawer = window.uiShell.createSettingsDrawer({
    appName: 'AI Dashboard',
    onQuit: () => requestQuit(),
    onTabChange(group) {
      if (group === 'web' && state) renderWebAccessCard();
      if (group === 'storage' || group === 'startup') {
        window.storageView?.refresh?.();
      }
      if (group === 'maintenance') {auditOffset = 0; auditData = null;}
      if (group === 'features' || group === 'maintenance') {
        updateDrawer();
      }
    },
  });

  const feedback = node('p');
  feedback.id = 'drawerNotice';
  feedback.hidden = true;
  feedback.setAttribute('role', 'status');
  $('.ui-settings-drawer .ui-drawer-foot').prepend(feedback);
  runtimeSection = window.uiShell.createRuntimeSection({
    exitRuleText:
      '关闭后台运行后，无触屏且最后网页关闭或断开 30 秒后停服。修改需经验证器动态码复核。',
    onToggle: (fieldName, nextVal, meta) => {
      if (!state || appStopped) return;
      const revision = state.revision;
      (async () => {
        const ok = await window.uiShell.confirm({
          ...meta,
          confirmText: '下一步验证动态码',
        });
        if (!ok) {
          updateDrawer();
          return;
        }
        try {
          await change(
            {op: 'runtime', [fieldName]: nextVal, revision},
            `${meta.before} → ${meta.after}\n${meta.impacts.join('\n')}`,
          );
        } catch (e) {
          notice(e.message);
        } finally {
          updateDrawer();
        }
      })();
    },
  });
  drawer.panels.runtime.append(runtimeSection.el);

  const webCard = node('div', undefined, 'ui-drawer-card');
  webCard.append(node('h3', '访问地址与端口'));
  webUrlNode = node('p', '当前访问地址：' + location.origin);
  webPortHost = document.createElement('div');
  webPortHost.id = 'webPort';
  webCard.append(
    webUrlNode,
    webPortHost,
    node('p', '管理界面使用 NanoKVM 原厂登录鉴权；敏感写操作须核验 6 位动态码。'),
  );
  drawer.panels.web.append(webCard);

  storageHost = document.createElement('div');
  storageHost.id = 'storageBox';
  drawer.panels.storage.append(storageHost);

  checksHost = document.createElement('div');
  checksHost.id = 'startupBox';
  const services = node('div', undefined, 'ui-drawer-card');
  services.id = 'systemChecks';
  services.hidden = true;
  drawer.panels.startup.append(checksHost, services);

  featuresHost = node('div', undefined, 'ui-drawer-card');
  drawer.panels.features.append(featuresHost);

  maintenanceHost = node('div', undefined, 'ui-drawer-card');
  drawer.panels.maintenance.append(maintenanceHost);
}

function renderWebAccessCard() {
  if (!state || !webPortHost) return;
  webUrlNode.textContent = '当前访问地址：' + location.origin;
  if (state.webAccess?.shortcut) {
    const shortcut = new URL('/ai/', location.origin);
    shortcut.port = state.port || 443;
    webUrlNode.append(document.createElement('br'),
      '快捷入口（跳转到实际端口）：' + shortcut.href);
  }
  window.webPortEditor?.(
    state.webAccess,
    async (_path, body) => {
      const cmd = {revision: state.revision, op: 'webport', ...body};
      const result = await review(cmd, '修改网页首选端口为 ' + body.port + '（下次启动生效）');
      if (!result) throw Error('已取消修改');
      if (!result.portProblem) await reload();
      return result;
    },
    webPortHost,
  );
}

function renderAuditSection(container) {
  const items = auditData?.items ?? state.audit ?? [];
  const total = auditData?.total ?? state.auditCount ?? items.length;
  const pageSize = 30;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const curPage = Math.min(Math.floor(auditOffset / pageSize), totalPages - 1);
  auditOffset = curPage * pageSize;
  const title = totalPages > 1 ? '最近操作 ' + (curPage + 1) + '/' + totalPages : '最近操作';
  const wrap = node('div', undefined, 'audit');
  wrap.append(node('h3', title));
  if (totalPages > 1) {
    const turn = async (delta) => {
      const nextPage = window.uiShell.wrapPage(curPage, totalPages, delta);
      const offset = nextPage * pageSize;
      const session = sessionEpoch;
      const result = await command({op: 'audit', offset});
      if (session !== sessionEpoch || !state || appStopped) return;
      auditOffset = offset;
      auditData = result;
      updateDrawer();
    };
    wrap.append(actions(
      button('上一页', () => turn(-1)), button('下一页', () => turn(1))));
  }
  if (!items.length) wrap.append(node('p', '暂无操作'));
  for (const item of items) {
    const label = results[item.result] || item.result;
    const owner = item.by === 'panel' ? '触屏' :
      item.by === 'scheduler' ? '定时任务' : item.by;
    const header = row(node('strong', item.op + ' · ' + owner),
      badge(label, item.result === 'ok'));
    const record = add(node('div', undefined, 'box'), header,
      node('p', '对象 ' + item.objectRef + ' · 修订 ' +
        (item.revision ?? '—') + ' → ' + (item.finalRevision ?? '—')),
      node('p', '开始 ' + when(item.at) + ' · 结束 ' + when(item.completed)));
    if (item.operationId)
      record.append(row(node('code', item.operationId), button('回读结果', async () => {
        const latest = await operationStatus(item.operationId);
        if (latest) notice(readOperation(latest));
      })));
    wrap.append(record);
  }
  container.append(wrap);
}

function updateDrawer() {
  if (!state || !drawer) return;
  runtimeSection.update({
    autoStartEnabled: state.autoStartEnabled,
    backgroundEnabled: state.backgroundEnabled,
    webClients: state.webClients,
    panelOpen: state.panelOpen,
    disabled: appStopped,
  });
  renderWebAccessCard();

  const services = $('#systemChecks');
  const system = state.systemChecks;
  services.hidden = !system;
  if (system) {
    const names = {ip: '网络地址工具', ca: '系统证书', sqlite: 'SQLite'};
    const labels = {verified: '正常', missing: '缺失', broken: '不可用'};
    services.replaceChildren(node('h3', '系统能力'));
    for (const [key, status] of Object.entries(system))
      services.append(node('p', (names[key] || key) + ' · ' + (labels[status] || '待核验')));
  }
  const u = state.priceUpdate;
  const sourceLabels = {
    bundled: '随包内置',
    official: '官方在线',
    offline: '手动导入',
  };
  const featNodes = [
    node('h3', '验证器、授权与留存'),
    node(
      'p',
      state.otpBound
        ? '已绑定验证器。请在触屏「功能设置 → 验证器」换绑或解绑。解绑将撤销管理授权，保留调用和统计授权。'
        : '请在设备触屏「设置 → 功能设置 → 验证器」中绑定验证器，之后可远程确认变更。',
    ),
    node(
      'p',
      '统计留存：' +
        on(state.historyEnabled) +
        ' · 内网程序访问：' +
        on(state.externalEnabled),
    ),
    add(
      node('div', undefined, 'ai-drawer-actions'),
      button(
        state.externalEnabled ? '关闭内网访问' : '开启内网访问',
        () =>
          change(
            {op: 'runtime', externalEnabled: !state.externalEnabled},
            '内网程序访问 · ' +
              on(state.externalEnabled) +
              ' → ' +
              on(!state.externalEnabled),
          ),
      ),
      button(
        state.historyEnabled ? '关闭统计留存' : '开启统计留存',
        () =>
          change(
            {op: 'runtime', historyEnabled: !state.historyEnabled},
            '统计留存 · ' +
              on(state.historyEnabled) +
              ' → ' +
              on(!state.historyEnabled),
          ),
      ),
      button('管理访问授权', () => {
        drawer.close();
        go(4);
      }),
      button('管理模型路由', () => {
        drawer.close();
        go(3);
      }),
    ),
    node('h3', '价格数据库'),
    node(
      'p',
      sourceLabels[u.source] +
        ' · 可计价模型 ' +
        u.models +
        ' 个 · 每 ' +
        state.priceUpdateHours +
        ' 小时检查 · ' +
        (u.busy
          ? '更新中'
          : state.pricePaused
            ? '定期更新已暂停'
            : '定期更新' + on(state.priceAutoUpdate)),
    ),
    node('code', 'SHA-256 ' + u.sha256),
    node('p', '官方数据源 ' + u.url),
    node(
      'p',
      '上次检查 ' +
        when(u.last) +
        ' · 上次成功 ' +
        when(u.success) +
        ' · 下次 ' +
        (u.next === 0 ? '首次使用后' : u.next ? when(u.next) : '未安排'),
    ),
    u.problem ? node('p', u.problem, 'bad') : null,
    state.pricePaused
      ? node('p', '保留手动选择。可在更新设置中重新开启定期更新。')
      : null,
    actions(
      button('立即更新价格', () =>
        change(
          {op: 'updatePrices'},
          '从官方数据源获取价目，验证通过后空闲生效。',
        ),
      ),
      button('更新设置', () =>
        edit('价格更新设置', 'runtime', [
          ['priceAutoUpdate', '定期更新价格', 'checkbox', state.priceAutoUpdate],
          [
            'priceUpdateHours',
            '周期（1 至 720 小时）',
            'number',
            state.priceUpdateHours,
          ],
        ]),
      ),
      u.previous ? button('回退上一价目', () => restorePrices(u.previous, false)) : null,
      u.sha256 !== u.bundled && u.previous !== u.bundled
        ? button('恢复随包价目', () => restorePrices(u.bundled, true))
        : null,
    ),
    node(
      'p',
      '仅接受完整的 GenAI Prices v2 JSON，最多 4 MiB。导入或回退后暂停定期更新。',
    ),
    priceFile,
    actions(
      button('核对并导入价格', () => offline(priceFile.files[0])),
      u.pending ? button('确认暂存价目', () => approvePrices(u.pending)) : null,
    ),
    node(
      'p',
      '程序随安装包升级。RelayKit v0.3.9 · GenAI Prices Go v0.4.1 · uPlot 1.6.32',
    ),
  ].filter(Boolean);
  const sourceLink = node('a', 'New API · AGPL-3.0');
  sourceLink.href = 'https://github.com/QuantumNous/new-api';
  sourceLink.target = '_blank';
  sourceLink.rel = 'noreferrer';
  featNodes.push(
    node('p', '协议转换采用原版 RelayKit。上游声明如下。'),
    sourceLink,
    node('p', 'Frontend design and development by New API contributors.'),
  );
  featuresHost.replaceChildren(...featNodes);

  maintenanceHost.replaceChildren(
    node('h3', '历史数据与系统维护'),
    node(
      'p',
      `统计缺口：${state.gaps}。清空统计历史仅删除留存的聚合数据，不影响账号、路由与配置。`,
    ),
    actions(
      button(
        '删除统计历史',
        async () => {
          const ok = await window.uiShell.confirm({
            title: '永久删除统计历史',
            summary: '永久删除已留存的统计历史？需验证 6 位动态码。',
            confirmText: '下一步验证动态码',
            danger: true,
          });
          if (ok) await change({op: 'clearHistory'}, '永久删除已留存的统计历史');
        },
        'danger',
      ),
    ),
    node(
      'p',
      '验证器绑定、应用卸载与离线系统恢复请在设备触屏「设置 → 应用维护 / 功能设置」执行。',
    ),
  );
  renderAuditSection(maintenanceHost);
}

function openSettings(group = 'runtime') {
  if (!drawer || appStopped) return;
  drawer.open(group);
  updateDrawer();
}

function render() {
  if (!state || appStopped || editor.open || $('#verify').open) return;
  const opened = new Set(Array.from(
    document.querySelectorAll('details[data-reading][open]'),
    (el) => el.dataset.reading,
  ));
  const batchOpen = $('#batch details')?.open;
  const generation = ++epoch;
  plot?.destroy();
  plot = null;
  $('#settingsBtn').hidden = false;
  $('nav').replaceChildren(
    ...tabs.map((t, i) => {
      const b = button(t, () => go(i));
      if (i === tab) b.setAttribute('aria-current', 'page');
      return b;
    }),
  );
  $('#presence').textContent =
    '已连接 · ' + (state.backgroundEnabled ? '后台运行' : '按需运行');
  view.replaceChildren(
    row(
      box(
        node(
          'h1',
          ['服务总览', '账号管理', '用量与费用', '模型路由', 'API 访问'][tab],
        ),
        node('p', state.urls?.[0] || location.origin),
      ),
      tab < 2 ? button('全部刷新', () => refresh(), 'primary') : null,
    ),
  );
  if (tab <= 2) {
    const holder = node('div');
    holder.id = 'batch';
    view.append(holder);
    showBatch();
    const details = holder.querySelector('details');
    if (batchOpen && details) details.open = true;
  }
  if (state.clockValid === false || state.storageUncertain)
    view.append(node('p', state.storageUncertain
      ? '持久状态待复核，暂缓写入。请检查存储和服务状态。'
      : '设备时钟异常，读数可能过期。请先核对设备时间。', 'bad'));
  if (!state.otpBound)
    view.append(
      add(
        node('section'),
        node('strong', '先在设备上绑定验证器'),
        node('p', '依次打开触屏「设置 → 功能设置 → 验证器」，绑定后即可远程确认配置。'),
      ),
    );
  updateDrawer();
  if (tab === 2) usage(generation).catch((e) => notice(e.message));
  else [overview, () => accounts(true), null, routes, access][tab]();
  for (const el of document.querySelectorAll('details[data-reading]'))
    el.open = opened.has(el.dataset.reading);
}
let pending = false;
let pendingRefresh = false;
let previousSnapshot;
async function reload() {
  if (document.hidden || appStopped) return;
  if (pending) {
    pendingRefresh = true;
    return;
  }
  pendingRefresh = false;
  pending = true;
  try {
    const session = sessionEpoch;
    const snap = await request('state');
    if (appStopped || session !== sessionEpoch || document.hidden) return;
    await updateBatch(snap);
    if (appStopped || session !== sessionEpoch || document.hidden) return;
    if (operation) {
      const current = snap.audit?.find((item) => item.operationId === operation.operationId);
      if (current) operation = current;
      else if (operation.result === 'unknown')
        await operationStatus(operation.operationId).catch(() => {});
    }
    if (appStopped || session !== sessionEpoch || document.hidden) return;
    window.waitForLogin?.(false);
    const serialized = JSON.stringify(snap);
    const changed = previousSnapshot !== serialized;
    previousSnapshot = serialized;
    state = snap;
    drawOperation();
    if (!storageStarted) {
      window.storageView.checks((force) =>
        force ? command({op: 'startupRecheck'}) : request('startup'),
      );
      window.storageView.start(
        () => request('storage'),
        async (text) => {
          const ok = await window.uiShell.confirm({
            title: '清空运维日志',
            summary: text || '清除本应用的运维日志？需验证 6 位动态码。',
            confirmText: '下一步验证动态码',
            danger: true,
          });
          if (ok) await change({op: 'clearLogs'}, '清除本应用的运维日志');
        },
        {
          storageContainer: storageHost,
          checksContainer: checksHost,
          onAlert: (messages, critical) => alertBanner.update(messages, critical),
        },
      );
      storageStarted = true;
    }
    showConflict();
    if (auditOffset === 0) auditData = null;
    else if (drawer.panels.maintenance.closest('dialog[open]') &&
             !drawer.panels.maintenance.hidden) {
      const offset = auditOffset;
      const page = await command({op: 'audit', offset});
      if (!state || session !== sessionEpoch || appStopped || document.hidden) return;
      if (offset === auditOffset) auditData = page;
    }
    if (
      (changed || tab === 1) &&
      !(tab === 2 && view.querySelector('.filters'))
    )
      render();
    else {
      showBatch();
      updateDrawer();
    }
    if (!live || live.readyState > 1) {
      live = new WebSocket('wss://' + location.host + '/api/v1/live');
      live.onmessage = (ev) => {
        if (ev.data === 'refresh') {
          sync();
          return;
        }
        try {
          const msg = JSON.parse(ev.data);
          if (msg?.type === 'quit') {
            enterStopped(msg.quitDetail || '');
            return;
          }
        } catch {}
        sync();
      };
      live.onclose = (ev) => {
        if (appStopped || ev?.code === 4000) {
          enterStopped();
          return;
        }
        if (!state || ev.target !== live || document.hidden) return;
        previousSnapshot = null;
        if (ev.code === 1008) sync();
        $('#presence').textContent = '连接已断开';
      };
    }
  } finally {
    pending = false;
    if (pendingRefresh && !document.hidden && !appStopped) queueMicrotask(sync);
  }
}
initSettingsDrawer();
$('#settingsBtn').onclick = () => openSettings('runtime');
const sync = () => reload().catch((e) => { if (!appStopped) notice(e.message); });
document.addEventListener('visibilitychange', () => {
  if (appStopped) return;
  if (document.hidden) {
    live?.close();
    for (const dialog of ['#issued', '#official', '#verify']) $(dialog).close();
    for (const el of document.querySelectorAll('input[type=password]')) el.value = '';
  } else {
    previousSnapshot = null;
    sync();
  }
});
window.addEventListener('pagehide', () => live?.close());
window.addEventListener('resize', () => {
  if (plot && $('#plot'))
    plot.setSize({width: $('#plot').clientWidth, height: 240});
});
editor.addEventListener('close', render);
pollTimer = setInterval(() => {
  if (!document.hidden && state && !appStopped) sync();
}, 10000);
sync();

const supplierName = {
  chat: 'OpenAI', responses: 'OpenAI', messages: 'Anthropic',
  gemini: 'Google', xai: 'xAI',
};
const accountFilter = {supplier: '', kind: '', health: ''};
function supplierPanel() {
  const section = card('供应商与账号');
  const controls = add(node('div', undefined, 'filters'));
  const options = {'': '全部供应商'};
  for (const name of Object.keys(state.providerSummary || {})) options[name] = name;
  if (!options[accountFilter.supplier]) accountFilter.supplier = '';
  for (const [key, label, data] of [
    ['supplier', '供应商', options],
    ['kind', '授权类型', {'': '全部类型', ['apiKey']: '开发者', subscription: '个人订阅'}],
    ['health', '调用状态', {'': '全部状态', available: '可用', disabled: '停用',
      cooling: '冷却', abnormal: '受限或未授权'}],
  ]) {
    const el = field(controls, key, label, data, accountFilter[key], false);
    el.onchange = () => { accountFilter[key] = el.value; render(); };
  }
  section.append(controls);
  for (const [name, stats] of Object.entries(state.providerSummary || {})) {
    if (accountFilter.supplier && name !== accountFilter.supplier) continue;
    const u = stats.usage;
    const details = node('details', undefined, 'supplier');
    details.dataset.reading = 'vendor-' + name;
    details.append(node('summary', name + ' · ' + stats.accounts + ' 个账号 · 可用 ' +
      stats.available + ' · 冷却 ' + stats.cooling + ' · 异常 ' + stats.abnormal +
      ' · 停用 ' + stats.disabled));
    details.append(node('p', '模型绑定 ' + stats.models + ' · 去重 ' + stats.distinct +
      ' · 本机请求 ' + (u.requests ?? 0) + ' · 成功率 ' +
      (u.requests ? num(u.successes * 100 / u.requests) + '%' : '无样本')));
    details.append(node('p', '输入 ' + num(u.input) + ' · 输出 ' + num(u.output) +
      ' · 缓存读 / 写 ' + num(u.cacheRead) + ' / ' + num(u.cacheWrite) +
      ' · 推理 ' + num(u.reasoning) + ' · 估价 ' + usd(u.estimatedUsd) +
      ' · 已计价 ' + (u.priced ?? 0) + ' / ' + (u.requests ?? 0)));
    details.append(node('p', '近期记录 · 手动 ' + stats.manual +
      ' · 自动 ' + stats.automatic + ' · 恢复 ' + stats.recovered));
    if (stats.bills.length) {
      details.append(node('p', '官方账单按来源分列，范围可能重叠。'));
      for (const item of stats.bills) {
        details.append(node('p', item.name + ' · ' + item.period + ' · ' +
          num(item.value) + ' ' + item.currency +
          (item.credits == null ? '' : ' · 抵扣 ' + num(item.credits))));
      }
    }
    section.append(details);
  }
}

function accountDialog(title) {
  const d = node('dialog', undefined, 'account-dialog');
  const close = button('返回', () => d.close());
  add(d, row(node('h2', title), close));
  document.body.append(d);
  d.addEventListener('close', () => d.remove(), {once: true});
  openDialog(d);
  return d;
}

function manageModels(name) {
  const a = state.accounts[name];
  const revision = state.revision;
  const d = accountDialog('模型管理 · ' + (a.alias || name));
  const error = node('p', '', 'bad');
  const addNew = button('添加模型', () => {
    if (revision !== state.revision) {
      error.textContent = '配置已变化，请重开。';
      return;
    }
    d.close();
    const choices = Object.fromEntries(Object.entries(vendors).filter(
      ([target]) => supplierName[target] === a.provider &&
        (!a.identityRef || target === a.target)));
    edit('添加模型绑定', 'addModel', [
      ['target', '上游接口', choices, a.target],
      ['model', '模型名称'], ['default', '设为默认模型', 'checkbox', false],
    ], {ref: a.ref}, '使用此账号已有授权。现有路由保持原模型。');
  }, 'primary');
  add(d, error, row(node('p', '模型共用本账号凭据。修改默认值只影响新建路由。'), addNew));
  for (const m of a.models || []) {
    const action = (label, op, args, cls) => button(label, async () => {
      try {
        if (await change({op, revision, ref: a.ref, modelRef: m.ref, ...args},
          label + ' · ' + m.model)) d.close();
      } catch (e) { error.textContent = e.message; }
    }, cls);
    const linked = Object.entries(state.groups)
      .filter(([, g]) => g.bindings?.[a.ref] === m.ref).map(([k]) => k);
    add(d, add(node('div', undefined, 'model-row'),
      node('strong', vendors[m.target] + ' / ' + m.model),
      node('p', (m.enabled ? '启用' : '停用') +
        (m.ref === a.defaultModelRef ? ' · 默认模型' : '') +
        ' · 路由 ' + (linked.join('、') || '无') +
        (m.cooldownUntil > Date.now() / 1000 ? ' · 冷却至 ' + when(m.cooldownUntil) : '')),
      actions(m.ref !== a.defaultModelRef ? action('设为默认', 'updateModel', {default: true}) : null,
        action(m.enabled ? '停用模型' : '启用模型', 'updateModel', {enabled: !m.enabled}),
        action('移除模型', 'removeModel', {}, 'danger'))));
  }
}

async function switchDialog(targetName, routeName) {
  const snapshot = state;
  const one = routeName && snapshot.groups[routeName];
  const current = one ? (one.auto ? one.members[0] : one.selected) : targetName;
  const base = snapshot.accounts[current];
  const peers = Object.entries(snapshot.accounts).filter(([k, a]) => k !== current &&
    a.provider === base.provider && a.credentialType === base.credentialType);
  const d = accountDialog(one ? '切换账号 · ' + routeName : '批量切换 · ' + base.provider);
  if (!peers.length) {
    d.append(node('p', '请先添加同供应商、同类型的其他账号。'));
    return;
  }
  const section = node('div', undefined, 'filters');
  add(d, node('p', (one ? '原账号 ' : '目标账号 ') + (base.alias || current)), section);
  const other = field(section, 'peer', one ? '目标账号' : '原账号',
    Object.fromEntries(peers.map(([name,a]) => [name, a.alias || name])), peers[0][0]);
  const mode = field(section, 'mode', '切换方式',
    {lock: '锁定此账号', prefer: '设为首选并自动切换'}, one?.auto ? 'prefer' : 'lock');
  const rows = node('div', undefined, 'switch-rows');
  const error = node('p', '', 'bad');
  const status = node('p');
  let previewId = 0, args, chosen;
  const commit = button('复核切换', async () => {
    try {
      if (!chosen?.length || !args) return;
      const selected = chosen.filter(([, el]) => el.checked);
      if (!selected.length) throw Error('请先勾选路由');
      const commandData = {...args, op: 'switchAccount',
        groupRefs: selected.map(([r]) => r.groupRef),
        addRefs: selected.filter(([r]) => r.needsApproval).map(([r]) => r.groupRef)};
      if (await change(commandData, '切换 ' + selected.length +
          ' 条路由。仅在全部复核通过时生效。')) d.close();
    } catch (e) { error.textContent = e.message; }
  }, 'primary');
  add(d, node('p', '仅匹配相同接口及模型。勾选新增成员将授权现有路由使用目标账号。'),
      rows, error, add(node('footer'), status, commit));
  async function refreshPreview() {
    const requestNumber = ++previewId;
    commit.disabled = true;
    chosen = [];
    rows.replaceChildren();
    status.textContent = '正在复核';
    error.textContent = '';
    const peer = snapshot.accounts[other.value];
    args = {op: 'switchPreview', revision: snapshot.revision,
      fromRef: one ? base.ref : peer.ref, toRef: one ? peer.ref : base.ref,
      mode: mode.value};
    try {
      const result = await command(args);
      if (requestNumber !== previewId || !d.open) return;
      const update = () => {
        const count = chosen.filter(([, el]) => el.checked).length;
        status.textContent = '已选 ' + count + ' 条路由';
        commit.disabled = !count;
      };
      rows.append(node('p', result.source + ' → ' + result.target +
        ' · 目标额度范围 ' + result.scope));
      let count = 0;
      for (const r of result.items) {
        if (one && one.id !== r.groupRef) continue;
        count++;
        const entry = node('div', undefined, 'model-row');
        entry.append(node('strong', r.name + ' · ' + vendors[r.target] + ' / ' + r.model));
        entry.append(node('p', (r.auto ? '原为自动' : '原为锁定') +
          (base.credentialType === 'subscription' ? ' · 订阅' :
            ' · 月限 ' + usd(r.monthCents / 100) + ' · 输入 / 输出每百万 ' +
            usd(r.inputPriceMicros / 1e6) + ' / ' + usd(r.outputPriceMicros / 1e6))));
        if (!r.eligible) entry.append(node('p', r.reason, 'bad'));
        else {
          const el = field(entry, 'selectRoute',
            r.needsApproval ? '授权加入并切换' : '切换此路由', 'checkbox', !r.needsApproval);
          chosen.push([r, el]);
          el.onchange = update;
        }
        rows.append(entry);
      }
      if (!count) rows.append(node('p', '该账号没有作为首选或锁定目标的路由。'));
      update();
    } catch (e) {
      if (requestNumber === previewId) {
        error.textContent = e.message;
        status.textContent = '请重新核对';
      }
    }
  }
  mode.onchange = other.onchange = refreshPreview;
  await refreshPreview();
}


function switchLabel(item) {
  const display = (ref) => Object.entries(state.accounts)
    .find(([, a]) => a.ref === ref)?.[0] || '已解绑';
  if (item.op === 'switchAccount') return when(item.at) + ' · 配置 · ' +
    display(item.fromRef) + ' → ' + display(item.toRef) + ' · ' +
    (item.mode === 'lock' ? '锁定' : '首选') + ' · ' +
    (item.groupRefs?.length || 0) + ' 条 · ' + (results[item.result] || item.result);
  return when(item.stamp) + ' · 实际调用 · ' + item.group + ' · ' +
    display(item.previous) + ' → ' + display(item.actual) + ' · ' +
    (causes[item.reason] || ({preferred: '首选恢复', manual: '手动切换'})[item.reason] ||
      item.reason) + ' · ' + (results[item.outcome] || item.outcome);
}
async function switchLog() {
  const d = accountDialog('路由切换记录');
  const body = node('div');
  d.append(body);
  async function load(offset) {
    const data = await command({op: 'switchHistory', offset});
    if (!d.open) return;
    body.replaceChildren(node('h3', '配置变更'));
    for (const item of data.items) add(body, node('p', switchLabel(item)),
      node('small', item.operationId + ' · ' + item.by));
    if (data.total > 30) {
      const total = Math.ceil(data.total / 30);
      const turn = (delta) => load(30 * ((offset / 30 + delta + total) % total));
      body.append(actions(button('上一页', () => turn(-1)), button('下一页', () => turn(1))));
    }
    body.append(node('h3', '实际调用'));
    for (const item of data.selections) body.append(node('p', switchLabel(item)));
  }
  await load(0);
}
