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
  epoch = 0,
  noticeTimer,
  pollTimer,
  appStopped = false,
  storageStarted = false,
  auditOffset = 0,
  auditData = null;
const dialogOpeners = new WeakMap();
let tab = Math.max(0, tabs.indexOf(decodeURIComponent(location.hash.slice(1))));

const alertBanner = window.uiShell.createAlertBanner(() => openSettings('storage'));
$('#alertHost').append(alertBanner.el);

let drawer, runtimeSection, webPortHost, webUrlNode, storageHost, checksHost, featuresHost, maintenanceHost;

function openDialog(dialog) {
  dialogOpeners.set(dialog, document.activeElement);
  if (!dialog.open) dialog.showModal();
}

for (const d of [editor, $('#verify'), $('#issued')]) {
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
    for (const v of cells) tr.append(add(node('td'), v ?? '未知'));
    body.append(tr);
  }
  t.append(body);
  return add(node('div', undefined, 'scroll'), t);
}
function notice(message) {
  const el = $('#notice');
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
        }
      : {cache: 'no-store'},
  );
  const json = await response.json();
  if (response.status === 401) {
    await login();
    throw Error('请先完成原厂登录');
  }
  if (!response.ok) throw Error(json.error || '操作未完成');
  return json;
}
const command = (data) => request('command', data);
async function login() {
  if (appStopped) return;
  live?.close();
  window.waitForLogin?.(true);
  if (storageStarted) {
    window.storageView?.stop?.();
    storageStarted = false;
  }
  for (const d of document.querySelectorAll('dialog[open]')) d.close();
  $('nav').replaceChildren();
  $('#settingsBtn').hidden = true;
  view.replaceChildren();
  state = null;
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
async function change(data, summary) {
  const cmd = {revision: state.revision, ...data};
  const start = await command(cmd);
  if (!start.challenge) throw Error('未取得确认请求，请刷新');
  const otp = await verify(summary);
  if (!otp) return false;
  const result = await command({...cmd, challenge: start.challenge, otp});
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
      : ['updatePrices', 'importPrices', 'rollbackPrices'].includes(cmd.op)
        ? '任务已受理，请查看更新状态。'
        : cmd.op === 'clearLogs'
          ? window.storageView?.cleared?.(result) || '日志已清空'
          : '已保存',
  );
  if (data.op !== 'stop') await reload();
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
    el.min = '0';
    if (moneyUnits[name]) el.step = String(1 / moneyUnits[name]);
  }
  label.append(el);
  parent.append(label);
  return el;
}
function edit(title, op, fields, extra = {}, tip = '') {
  const parent = $('#fields');
  parent.replaceChildren();
  editor.querySelector('h2').textContent = title;
  $('#warning').textContent = '';
  if (tip) parent.append(node('p', tip));
  const controls = fields.map((args) => field(parent, ...args));
  const revision = state.revision;
  draft = {title, revision};
  $('#cancel').onclick = () => editor.close();
  editor.onclose = () => {
    parent.replaceChildren();
    draft = null;
  };
  editor.querySelector('form').onsubmit = async (e) => {
    e.preventDefault();
    $('#save').disabled = true;
    const cmd = {op, ...extra, revision};
    const summary = [title];
    controls.forEach((el, i) => {
      const [k, label, type, old] = fields[i];
      let value = el.type === 'checkbox' ? el.checked : el.value;
      if (type === 'number') value = Number(value);
      if (['groups', 'members'].includes(k)) {
        value = value
          .split(',')
          .map((x) => x.trim())
          .filter(Boolean);
      }
      cmd[k] = moneyUnits[k] ? Math.round(value * moneyUnits[k]) : value;
      if (type === 'password') {
        if (value) summary.push(label + ' · 将更新');
      } else if (String(old) !== String(value) || k === 'name') {
        summary.push(label + ' · ' + (old || '—') + ' → ' + value);
      }
    });
    if (op === 'group')
      for (const key of cmd.members) {
        const a = state.accounts[key];
        if (a)
          summary.push(
            key +
              ' / ' +
              vendors[a.target] +
              ' / ' +
              a.model +
              (a.rates
                ? ' · 预占上限 ' +
                  usd((a.rates[0] * (a.rates[1] + a.rates[2])) / 1e12)
                : ' · 缺价，暂停调用'),
          );
      }
    try {
      if (await change(cmd, summary.join('\n'))) editor.close();
    } catch (e) {
      $('#warning').textContent =
        revision !== state.revision
          ? e.message + '。保留了本次草稿，请与当前值核对后重新编辑。'
          : e.message;
    } finally {
      $('#save').disabled = false;
    }
  };
  openDialog(editor);
}
function account(name = '') {
  const a = state.accounts[name] || {};
  edit(
    name ? '编辑账号 · ' + name : '添加开发者账号',
    'account',
    [
      ['name', '账号别名', 'text', name],
      ['target', '开发者接口', vendors, a.target || 'responses'],
      ['model', '上游模型名', 'text', a.model],
      ['scope', '共享额度范围别名', 'text', a.scope],
      ['call', '调用凭据', 'password', '', false],
      ['billing', '独立查账凭据', 'password', '', false],
      ['project', '账单项目、工作区或团队标识', 'password', '', false],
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
    name ? {ref: a.ref} : {},
    '密钥只写入设备，留空保留已有值。同一项目请使用相同额度别名。查账凭据可能具有组织管理权限，请按需提供。',
  );
  if (name) $('#fields input').readOnly = true;
}
function group(name = '') {
  const g = state.groups[name] || {};
  edit(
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
    {},
    '三项均为零时暂停调用。按完整上下文和价目最高档预占。只尝试一次。可选账号有 ' +
      Object.keys(state.accounts).join('、'),
  );
  if (name) $('#fields input').readOnly = true;
}
function grant() {
  edit(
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
    '可选组有 ' + Object.keys(state.groups).join('、') + '。新凭据只显示一次。',
  );
}
async function refresh(name) {
  const r = await command({op: 'refresh', name});
  notice('已受理 ' + r.total + ' 个账号，新增 ' + r.started + ' 项任务');
  await reload();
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
  for (const [name, g] of Object.entries(state.groups)) {
    const wanted = g.auto ? g.members[0] : g.selected;
    const last = g.recent && [
      Object.keys(state.accounts).find(
        (k) => state.accounts[k].ref === g.recent.account,
      ) || '已解绑',
      g.recent,
    ];
    const live = (state.active || []).filter((r) => r.group === name);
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
        cell('客户端模型', name, g.auto ? '按优先级切换' : '手动锁定'),
        line(),
        cell('首选账号', wanted, state.accounts[wanted]?.model),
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
function windows(a) {
  const out = box();
  const limits = a.windows || [];
  for (const item of limits) {
    const left = item.reset - Math.floor(Date.now() / 1000);
    const next = !item.reset
      ? '重置时间未知'
      : left <= 0
        ? '等待刷新'
        : left + ' 秒后重置';
    add(
      out,
      node(
        'small',
        item.unit +
          ' 剩余 ' +
          num(item.remaining) +
          ' / ' +
          num(item.limit) +
          ' · ' +
          next,
      ),
    );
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
  if (!limits.length) out.append(node('small', '未取得限流窗口'));
  return out;
}
function accounts(full) {
  const section = card(
    full ? '开发者账号' : '账号状态',
    button(
      full ? '添加账号' : '全部账号',
      () => (full ? account() : go(1)),
      full ? 'primary' : '',
    ),
  );
  section.className = 'accounts';
  const rows = Object.entries(state.accounts).map(([k, a]) => {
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
    const cells = [
      box(
        node('strong', k),
        node('small', vendors[a.target] + ' · ' + a.model),
      ),
      box(
        badge(status, status === '模型可见'),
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
          a.target === 'xai'
            ? '目录计价 ' + usd(r.usage?.listedUsd)
            : usd(r.cost?.usd),
          node('small', num(r.usage?.tokens) + ' Token · ' + a.scope),
          node('small', '最近完整更新 ' + when(r.success)),
          windows(a),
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
        a.health.billing
          ? button('核实计费', () =>
              change(
                {op: 'verifyBilling', name: k, ref: a.ref, verified: true},
                '已在厂商确认 ' + k + ' 恢复可用，解除本账号的计费暂停。',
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
  if (full) {
    const linkPanel = card('个人订阅');
    add(
      linkPanel,
      node('p', '仅可在官方页面查看。此设备未获得个人订阅查账及转发授权。'),
    );
    const linksBox = node('div', undefined, 'plans');
    for (const [k, v] of Object.entries(links)) {
      const a = node('a', k + ' ↗');
      a.href = v;
      a.rel = 'noreferrer';
      a.target = '_blank';
      const item = state.subscriptions?.[k === 'ChatGPT' ? 'OpenAI' : k];
      linksBox.append(box(a, node('small', item?.reason || '未取得设备授权')));
    }
    linkPanel.append(linksBox);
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
  form.append(node('button', '查询', 'primary'));
  form.onsubmit = (e) => {
    e.preventDefault();
    filter = Object.fromEntries(new FormData(form));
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
  const {points, summary, width} = await command({
    op: 'history',
    filters: query,
  });
  if (generation !== epoch) return;
  if (!points.length) {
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
  const section = card(
    'Token 趋势',
    badge('缺样 ' + summary.missing, !summary.missing),
  );
  const chart = node('div');
  chart.id = 'plot';
  section.append(chart);
  const series = [[], [], []];
  let prev = 0;
  for (const p of points) {
    if (prev && p.bucket > prev + width) {
      series[0].push(prev + width);
      series[1].push(null);
      series[2].push(null);
    }
    series[0].push(p.bucket);
    series[1].push(p.input);
    series[2].push(p.output);
    prev = p.bucket;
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
        ' Token/s · 估价 ' +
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
        '估价',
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
          ].map((k) => num(p[k])),
          usd(p.estimatedUsd),
        ]),
    ),
  );
}
function routes() {
  routeBoard();
  const grid = card(
    '授权组与选择顺序',
    button('新建路由', () => group(), 'primary'),
  );
  for (const [k, g] of Object.entries(state.groups)) {
    const b = g.spending;
    const reconcile = () =>
      edit(
        '核对本月未知支出 · ' + k,
        'reconcile',
        [
          ['actualMicros', '核实的合计支出（美元）', 'number', 0],
          ['verified', '已对照厂商记录核实所有待结算请求', 'checkbox', false],
        ],
        {name: k, period: b.period, unknownMicros: b.unknownMicros},
        '本次将解除 ' + usd(b.unknownMicros / 1e6) + ' 的预占。',
      );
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
            .map((name) => name + ' · ' + state.accounts[name].model)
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
        b?.unknownMicros ? button('核对未知支出', reconcile) : null,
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
        button(
          '撤销',
          () => change({op: 'revoke', ref: g.ref}, '撤销授权 ' + g.name),
          'danger',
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
  if (!response.ok) throw Error('暂存失败，请检查登录和价格文件格式');
  const offer = await response.json();
  priceFile.value = '';
  await approvePrices(offer);
}
function approvePrices(offer) {
  const {uploadId, sha256, models} = offer;
  return change(
    {op: 'importPrices', uploadId, sha256},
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
      {op: 'stop', serviceInstance: state.serviceInstance},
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
      if (group === 'features' || group === 'maintenance') {
        updateDrawer();
      }
    },
  });

  runtimeSection = window.uiShell.createRuntimeSection({
    exitRuleText:
      '关闭后台运行后，无触屏且最后网页关闭或断开 30 秒后停服。修改需经验证器动态码复核。',
    onToggle: (fieldName, nextVal, meta) => {
      if (!state || appStopped) return;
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
            {op: 'runtime', [fieldName]: nextVal},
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
  drawer.panels.startup.append(checksHost);

  featuresHost = node('div', undefined, 'ui-drawer-card');
  drawer.panels.features.append(featuresHost);

  maintenanceHost = node('div', undefined, 'ui-drawer-card');
  drawer.panels.maintenance.append(maintenanceHost);
}

function renderWebAccessCard() {
  if (!state || !webPortHost) return;
  webUrlNode.textContent = '当前访问地址：' + (state.urls?.[0] || location.origin);
  window.webPortEditor?.(
    state.webAccess,
    async (_path, body) => {
      const cmd = {revision: state.revision, op: 'webport', ...body};
      const start = await command(cmd);
      if (!start.challenge) throw Error('未取得确认请求，请刷新');
      const otp = await verify(
        `修改网页首选端口为 ${body.port}（下次启动生效）`,
      );
      if (!otp) throw Error('已取消修改');
      const result = await command({...cmd, challenge: start.challenge, otp});
      if (!result.portProblem) await reload();
      return result;
    },
    webPortHost,
  );
}

function renderAuditSection(container) {
  const wrap = node('div');
  const items = auditData ? auditData.items : state.audit || [];
  const total = auditData ? auditData.total : state.auditCount || items.length;
  const pageSize = 30;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const curPage = Math.min(Math.floor(auditOffset / pageSize), totalPages - 1);
  auditOffset = curPage * pageSize;

  wrap.append(
    node('h3', totalPages > 1 ? `最近操作 ${curPage + 1}/${totalPages}` : '最近操作'),
    table(
      ['开始', '操作者', '操作', '对象', '结果', '结束', '操作编号'],
      items.map((a) => [
        when(a.at),
        a.by,
        a.op,
        a.objectRef,
        a.result,
        when(a.completed),
        a.operationId,
      ]),
    ),
  );
  if (totalPages > 1) {
    const turn = async (delta) => {
      const nextPage = window.uiShell.wrapPage(curPage, totalPages, delta);
      const nextOffset = nextPage * pageSize;
      const result = await command({op: 'audit', offset: nextOffset});
      auditOffset = nextOffset;
      auditData = result;
      updateDrawer();
    };
    wrap.append(
      actions(
        button('上一页', () => turn(-1)),
        button('下一页', () => turn(1)),
      ),
    );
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
        ? '已绑定验证器。敏感写操作需要一次有效的 6 位动态码。'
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
      '程序随安装包升级。RelayKit v0.3.9 · GenAI Prices Go v0.4.0 · uPlot 1.6.32',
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
  const batch = state.refreshBatch;
  if (batch && tab <= 2) {
    const summary = card(
      '账号刷新',
      badge(
        batch.unfinished ? '尚未完成 ' + batch.unfinished : '已结束',
        !batch.failed && !batch.unfinished,
      ),
    );
    summary.append(
      node(
        'p',
        '共 ' +
          batch.total +
          ' · 等待 ' +
          batch.waiting +
          ' · 执行 ' +
          batch.running +
          ' · 成功 ' +
          batch.ok +
          ' · 失败 ' +
          batch.failed +
          ' · 跳过 ' +
          batch.skipped +
          ' · 配置变更 ' +
          batch.changed +
          ' · 中断 ' +
          batch.interrupted,
      ),
    );
    for (const [k, v] of Object.entries(batch.items))
      if (!['waiting', 'running', 'ok'].includes(v))
        summary.append(node('small', k + ' · ' + v));
  }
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
    const snap = await request('state');
    if (appStopped) return;
    window.waitForLogin?.(false);
    const serialized = JSON.stringify(snap);
    const changed = previousSnapshot !== serialized;
    previousSnapshot = serialized;
    state = snap;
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
    if (draft && draft.revision !== state.revision) {
      const differences = [];
      const name = $('#fields [name=name]')?.value;
      const target = state.accounts[name] || state.groups[name] || state;
      for (const fieldEl of $('#fields').querySelectorAll('[name]')) {
        if (fieldEl.type === 'password' || !(fieldEl.name in target)) continue;
        const proposed =
          fieldEl.type === 'checkbox' ? fieldEl.checked : fieldEl.value;
        const current = moneyUnits[fieldEl.name]
          ? target[fieldEl.name] / moneyUnits[fieldEl.name]
          : target[fieldEl.name];
        if (String(current) !== String(proposed))
          differences.push(
            fieldEl.parentElement.firstChild.textContent +
              ' · 设备 ' +
              current +
              ' / 草稿 ' +
              proposed,
          );
      }
      $('#warning').textContent =
        '设备配置已变更。已保留草稿，请核对当前值。' + differences.join('。');
    }
    if (auditOffset === 0) auditData = null;
    if (
      (changed || tab === 1) &&
      !(tab === 2 && view.querySelector('.filters'))
    )
      render();
    else updateDrawer();
    if (!live || live.readyState > 1) {
      live = new WebSocket('wss://' + location.host + '/api/v1/live');
      live.onmessage = (ev) => {
        if (ev.data === 'refresh') {
          reload();
          return;
        }
        try {
          const msg = JSON.parse(ev.data);
          if (msg?.type === 'quit') {
            enterStopped(msg.quitDetail || '');
            return;
          }
        } catch {}
        reload();
      };
      live.onclose = (ev) => {
        if (appStopped || ev?.code === 4000) {
          enterStopped();
          return;
        }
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
  document.hidden ? live?.close() : sync();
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
