/** View-scoped telemetry. Never persist connection data in the browser. */
import { bytes } from './dashboard.js';
import { library, table } from './components.js';
import {
  button,
  el,
  input,
  job,
  label,
  line,
  note,
  panel,
  request,
  review,
  select,
  stack,
  state,
  toast,
  wrap,
} from './app.js';

let socket, retry, paint, destroy;
let epoch = 0,
  lastSequence = 0;
let records = [],
  series = [[], [], [], [], []],
  events = [];
const prior = new Map();

function closeFeed() {
  clearTimeout(retry);
  if (socket) {
    socket.onclose = null;
    socket.close();
    socket = null;
  }
  prior.clear();
}

export function stop(clear = false) {
  epoch++;
  closeFeed();
  destroy?.();
  destroy = paint = null;
  if (clear) {
    records = [];
    series = [[], [], [], [], []];
    events = [];
    lastSequence = 0;
  }
}

function consume(packet) {
  const rows = packet.connections;
  const now = Date.now() / 1000;
  const sample = [
    now,
    packet.traffic?.up,
    packet.traffic?.down,
    packet.memory?.inuse,
    rows?.count,
  ];
  sample.forEach((value, i) => {
    series[i].push(value ?? null);
    if (series[i].length > 180) series[i].shift();
  });
  while (series[0][0] < now - 180) for (const points of series) points.shift();
  const latest = new Set();
  for (const row of rows?.connections || []) {
    const old = prior.get(row.id);
    if (old && old.upload <= row.upload && old.download <= row.download) {
      const up = row.upload - old.upload,
        down = row.download - old.download;
      if (up || down)
        records.push({
          now,
          up,
          down,
          chain: row.chains.join(' → '),
          rule: row.rule,
          entry: row.metadata.type,
          limited: rows.limited,
        });
    }
    prior.set(row.id, { upload: row.upload, download: row.download });
    latest.add(row.id);
  }
  for (const id of prior.keys()) if (!latest.has(id)) prior.delete(id);
  if (records.length > 8192) records = records.slice(-8192);
  const fresh = packet.logs.slice(-Math.max(0, packet.sequence - lastSequence));
  if (packet.sequence > lastSequence) {
    events.push(...fresh.map((l) => l.payload));
    events = events.slice(-512);
    lastSequence = packet.sequence;
  }
}

function listen() {
  closeFeed();
  if (!paint || !state || document.hidden) return;
  const id = epoch;
  const ws = new WebSocket(
    'wss://' + location.host + '/api/v1/' + paint.kind + '/events',
  );
  socket = ws;
  ws.onmessage = (event) => {
    if (ws !== socket || id !== epoch) return;
    const packet = JSON.parse(event.data);
    consume(packet);
    paint.render(packet);
  };
  ws.onclose = () => {
    if (socket === ws && id === epoch && state)
      retry = setTimeout(listen, 2500);
  };
}

document.addEventListener('visibilitychange', listen);
window.addEventListener('pagehide', closeFeed);
window.addEventListener('pageshow', (e) => {
  if (e.persisted) listen();
});

export function logsCleared() {
  events = [];
  paint?.clear?.();
}

function indicators() {
  const root = wrap('telemetry');
  const values = ['上传速率', '下载速率', '活动连接', '内核内存'].map(
    (title) => {
      const value = el('strong', '—');
      root.append(wrap('metric', el('small', title), value));
      return value;
    },
  );
  function render(p) {
    values[0].textContent = p.traffic ? bytes(p.traffic.up) + '/s' : '—';
    values[1].textContent = p.traffic ? bytes(p.traffic.down) + '/s' : '—';
    values[2].textContent = p.connections?.count ?? '—';
    values[3].textContent = bytes(p.memory?.inuse);
  }
  return { root, render, kind: 'summary' };
}

export function summary() {
  const root = wrap('live-summary');
  root.dataset.live = 'summary';
  return root;
}

function chart() {
  const stats = indicators();
  const graphs = wrap('plots');
  const defs = [
    ['上传 / 下载', [1, 2], ['上传', '下载']],
    ['内核内存', [3], ['占用']],
    ['活动连接', [4], ['连接']],
  ];
  const plots = [];
  let observer;
  const total = note('等待首个有效读数');
  const root = panel('近 3 分钟', stats.root, total, graphs);
  library('uplot', 'uPlot').then((Plot) => {
    if (!root.isConnected || !Plot) return;
    const colors = ['#087d82', '#9b5823'];
    for (const [title, ids, labels] of defs) {
      const box = wrap('plot');
      graphs.append(stack(el('strong', title), box));
      const opts = {
        width: Math.max(180, box.clientWidth),
        height: 165,
        scales: { x: { time: false } },
        cursor: { sync: { key: 'clash' } },
        series: [
          {
            label: '距今',
            value: (_, v) => (v == null ? '—' : Math.abs(v).toFixed(1) + ' 秒'),
          },
          ...labels.map((label, i) => ({
            label,
            stroke: colors[i],
            width: 2,
            value: (_, n) =>
              n == null
                ? '—'
                : ids[0] === 4
                  ? String(n)
                  : bytes(n) + (ids[0] === 1 ? '/s' : ''),
          })),
        ],
        axes: [
          {
            stroke: '#577085',
            values: (_, ticks) => ticks.map((n) => n + 's'),
          },
          {
            stroke: '#577085',
            size: 82,
            values: (_, ticks) =>
              ticks.map((n) => (ids[0] === 4 ? n : bytes(n))),
          },
        ],
      };
      const u = new Plot(opts, [[], ...ids.map(() => [])], box);
      plots.push({ u, box, ids });
    }
    observer = new ResizeObserver(() => {
      for (const { u, box } of plots)
        u.setSize({ width: Math.max(180, box.clientWidth), height: 165 });
    });
    observer.observe(graphs);
  });
  destroy = () => {
    observer?.disconnect();
    for (const { u } of plots) u.destroy();
  };
  return {
    root,
    kind: 'monitor',
    render(p) {
      stats.render(p);
      total.textContent =
        '累计上传 ' +
        bytes(p.connections?.uploadTotal) +
        ' · 累计下载 ' +
        bytes(p.connections?.downloadTotal) +
        ' · 内存优先 PSS，缺失时使用 RSS';
      for (const { u, ids } of plots)
        u.setData([
          series[0].map((x) => x - series[0].at(-1)),
          ...ids.map((i) => series[i]),
        ]);
    },
  };
}

function connections() {
  const message = note('等待连接快照');
  const close = (id) =>
    review(
      id === 'all' ? '断开全部受管连接' : '断开此连接',
      [note('当前传输可能中断。')],
      async () => {
        await job('monitor/disconnect', { connection: id });
        modal.close();
        toast('断开请求已完成');
        return 'stay';
      },
      '确认断开',
    );
  const detail = stack();
  async function inspect(id) {
    const data = await request('monitor/detail', {
      connection: id,
      baseRevision: state.activeRevision,
    });
    if (!detail.isConnected || document.hidden) return;
    detail.replaceChildren(
      line(
        el('strong', '仅本次查看', 'grow'),
        button('收起详情', () => detail.replaceChildren()),
      ),
      ...Object.entries({
        host: '域名',
        sourceIP: '来源 IP',
        sourcePort: '来源端口',
        destinationIP: '目标 IP',
        destinationPort: '目标端口',
        rulePayload: '命中内容',
      }).map(([key, title]) => line(note(title), el('code', data[key] || '—'))),
    );
  }
  function hide() {
    detail.replaceChildren();
  }
  document.addEventListener('visibilitychange', hide);
  destroy = () => {
    hide();
    document.removeEventListener('visibilitychange', hide);
  };
  const grid = table([
    ['protocol', '协议'],
    ['inbound', '入站'],
    ['chain', '代理链'],
    ['rule', '规则'],
    ['upload', '上传', (r) => bytes(r.upload)],
    ['download', '下载', (r) => bytes(r.download)],
    [
      'action',
      '操作',
      (r) =>
        line(
          button('详情', () => inspect(r.id)),
          button('断开', () => close(r.id), 'warn'),
        ),
    ],
  ]);
  const all = button('断开全部连接', () => close('all'), 'warn');
  all.disabled = true;
  return {
    root: panel('活动连接', message, all, detail, grid.root),
    kind: 'monitor',
    render(p) {
      const data = p.connections;
      message.textContent = data
        ? '共 ' +
          data.count +
          ' 条，显示 ' +
          data.connections.length +
          ' 条' +
          (data.limited ? ' · 明细已截断' : '')
        : '内核未就绪或采样不可用';
      all.disabled = !data?.count;
      grid.update(
        (data?.connections || []).map((r) => ({
          ...r,
          protocol: r.metadata.network,
          inbound: r.metadata.type,
          chain: r.chains.join(' → '),
        })),
      );
    },
  };
}

function usage() {
  const dim = select(
    { chain: '代理链', rule: '命中规则', entry: '入站类型' },
    'chain',
  );
  const range = select(
    {
      60: '最近一分钟',
      600: '最近十分钟',
      3600: '最近一小时',
      all: '当前会话',
    },
    'all',
  );
  const noteLine = note('');
  const grid = table([
    ['key', '分类'],
    ['up', '上传', (r) => bytes(r.up)],
    ['down', '下载', (r) => bytes(r.down)],
  ]);
  const render = () => {
    const totals = new Map();
    const start =
      range.value === 'all' ? 0 : Date.now() / 1000 - Number(range.value);
    for (const r of records) {
      if (r.now < start) continue;
      const key = r[dim.value] || '未知';
      const row = totals.get(key) || { key, up: 0, down: 0 };
      row.up += r.up;
      row.down += r.down;
      totals.set(key, row);
    }
    grid.update([...totals.values()]);
    noteLine.textContent =
      '本会话已观察到的连接增量 · ' +
      records.length +
      ' / 8192 条。仅统计连续采样的明细，截断、断线和短连接可能使结果偏小。';
  };
  dim.onchange = range.onchange = render;
  render();
  return {
    root: panel(
      '内核流量与用量',
      line(label('统计维度', dim), label('时间范围', range)),
      noteLine,
      grid.root,
    ),
    kind: 'monitor',
    render,
  };
}

function logs() {
  const text = input();
  text.placeholder = '搜索运行日志';
  const filter = select(
    { all: '全部', fault: '异常', ok: '恢复与成功' },
    'all',
  );
  const list = wrap('event-list');
  let paused = false;
  function render() {
    if (paused) return;
    const lines = events.filter(
      (s) =>
        s.includes(text.value) &&
        (filter.value === 'all' ||
          (filter.value === 'fault'
            ? /失败|未|错误|冲突/
            : /恢复|成功|已/
          ).test(s)),
    );
    list.replaceChildren(
      ...lines
        .slice()
        .reverse()
        .map((s) => el('p', s)),
    );
    if (!lines.length) list.append(note('暂无匹配事件'));
  }
  text.oninput = filter.onchange = render;
  const pause = button('暂停滚动', () => {
    paused = !paused;
    pause.textContent = paused ? '继续滚动' : '暂停滚动';
    render();
  });
  const clear = button(
    '清空运行日志',
    () =>
      review(
        '清空运行日志',
        [note('清空本应用的持久日志和内存事件，无法恢复。')],
        async () => {
          const result = await job('logs/clear', { confirm: true });
          modal.close();
          logsCleared();
          toast(window.storageView.cleared(result));
          return 'stay';
        },
        '确认清空',
      ),
    'warn',
  );
  request('monitor/logs')
    .then((data) => {
      if (!list.isConnected || data.sequence < lastSequence) return;
      lastSequence = data.sequence;
      events = data.logs;
      render();
    })
    .catch((e) => toast(e.message));
  return {
    root: panel('脱敏应用事件', line(filter, text, pause, clear), list),
    kind: 'monitor',
    render,
    clear() {
      list.replaceChildren();
    },
  };
}

export function diagnostics(content) {
  const tabs = wrap('subnav');
  const body = stack(...content);
  const sections = {
    内核管理: null,
    运行监控: chart,
    连接管理: connections,
    流量与用量: usage,
    运行日志: logs,
  };
  function choose(name) {
    stop();
    for (const b of tabs.children)
      b.setAttribute('aria-pressed', String(b.textContent === name));
    const create = sections[name];
    if (!create) {
      body.replaceChildren(...content);
      return;
    }
    paint = create();
    body.replaceChildren(paint.root);
    listen();
  }
  for (const title of Object.keys(sections))
    tabs.append(button(title, () => choose(title)));
  tabs.firstElementChild.setAttribute('aria-pressed', 'true');
  return [tabs, body];
}

export function ready() {
  const root = document.querySelector('[data-live=summary]');
  if (!root) return;
  paint = indicators();
  root.append(paint.root);
  listen();
}
