/** Offline, lazily loaded adapters. All text from the controller is inert. */
import {
  button,
  el,
  fold,
  input,
  job,
  label,
  line,
  note,
  preview,
  request,
  review,
  select,
  stack,
  state,
  toast,
  wrap,
} from './app.js';

const loads = new Map();

export function library(file, name) {
  if (!loads.has(file)) {
    loads.set(
      file,
      new Promise((resolve) => {
        const script = document.createElement('script');
        script.src = '/vendor/' + file + '.js';
        script.onload = () => resolve(window[name]);
        script.onerror = () => resolve(null);
        document.head.append(script);
      }),
    );
  }
  return loads.get(file);
}

export function comparison(diff) {
  const box = wrap('changes');
  if (!diff) return box;
  const result = el('pre', '正在整理变更…');
  box.append(fold('变更对照 · 脱敏摘要', result));
  library('diff', 'Diff').then((lib) => {
    const parts = lib?.diffLines(diff.before, diff.after, {
      timeout: 90,
      maxEditLength: 700,
    });
    result.replaceChildren();
    if (!parts) {
      result.textContent = '差异较大或组件不可用，请核对上方变更摘要。';
      return;
    }
    if (diff.limited) result.append('仅展示部分变更，完整范围请核对预览。\n');
    for (const part of parts) {
      const mark = part.added ? '+' : part.removed ? '−' : ' ';
      const text = part.value
        .trimEnd()
        .split('\n')
        .map((s) => mark + ' ' + s);
      result.append(
        el(
          'span',
          text.join('\n') + '\n',
          part.added ? 'added' : part.removed ? 'removed' : '',
        ),
      );
    }
  });
  return box;
}

export function sortable(cards, sources) {
  const root = stack(...cards);
  if (cards.length < 2) return root;
  library('sortable', 'Sortable').then((Sortable) => {
    if (!Sortable) return;
    for (const card of cards) {
      const handle = el('span', '⠿', 'drag');
      handle.title = '拖动调整优先级';
      card.firstElementChild.prepend(handle);
    }
    new Sortable(root, {
      handle: '.drag',
      animation: 120,
      onEnd: ({ oldIndex, newIndex }) => {
        root.replaceChildren(...cards);
        if (oldIndex === newIndex) return;
        const ids = sources.map((row) => row.sourceId);
        ids.splice(newIndex, 0, ...ids.splice(oldIndex, 1));
        preview({ kind: 'order', ids }).catch((e) => toast(e.message));
      },
    });
  });
  return root;
}

/** Column definitions are [key, caption, optional cell renderer]. */
export function table(columns, size = 20, { showPager = true } = {}) {
  const search = input();
  search.placeholder = '搜索当前列表';
  search.setAttribute('aria-label', '搜索当前列表');
  const head = el('thead');
  const body = el('tbody');
  const grid = el('table');
  grid.append(head, body);
  const count = el('small', '', 'grow');
  let totalPages = 1;
  const back = button('上一页', () => {
    page = window.uiShell ? window.uiShell.wrapPage(page, totalPages, -1) : (page - 1 + totalPages) % totalPages;
    render();
  });
  const next = button('下一页', () => {
    page = window.uiShell ? window.uiShell.wrapPage(page, totalPages, 1) : (page + 1) % totalPages;
    render();
  });
  const pager = line(count, back, next);
  pager.hidden = !showPager;
  const hidden = new Set();
  const choices = columns.slice(1).map(([id, title]) => {
    const check = input('', 'checkbox');
    check.checked = true;
    check.onchange = () => {
      if (check.checked) hidden.delete(id);
      else hidden.add(id);
      render();
    };
    return label(title, check);
  });
  const root = stack(
    wrap('list-tools', search, fold('显示列', line(...choices))),
    wrap('table-scroll', grid),
    pager,
  );
  let rows = [],
    page = 0,
    sorting = [],
    lib;
  function render() {
    let result = rows;
    const q = search.value.trim().toLowerCase();
    let totalRows = rows.length;
    if (lib) {
      const opts = {
        data: rows,
        columns: columns.map(([id]) => ({ accessorKey: id, id })),
        getCoreRowModel: lib.getCoreRowModel(),
        getSortedRowModel: lib.getSortedRowModel(),
        getFilteredRowModel: lib.getFilteredRowModel(),
        getPaginationRowModel: lib.getPaginationRowModel(),
        globalFilterFn: 'includesString',
        autoResetPageIndex: false,
        state: {
          sorting,
          globalFilter: q,
          columnFilters: [],
          pagination: { pageIndex: page, pageSize: size },
        },
      };
      const model = lib.createTable(opts);
      totalRows = model.getFilteredRowModel().rows.length;
      totalPages = Math.max(1, Math.ceil(totalRows / size));
      if (page >= totalPages) {
        page = totalPages - 1;
        return render();
      }
      result = model.getRowModel().rows.map((item) => item.original);
    } else {
      if (q)
        result = rows.filter((r) =>
          Object.values(r).join(' ').toLowerCase().includes(q),
        );
      totalRows = result.length;
      totalPages = Math.max(1, Math.ceil(totalRows / size));
      if (page >= totalPages) page = totalPages - 1;
      result = result.slice(page * size, page * size + size);
    }
    count.textContent =
      totalPages > 1
        ? totalRows + ' 条 · 第 ' + (page + 1) + '/' + totalPages + ' 页'
        : totalRows + ' 条';
    back.hidden = next.hidden = totalPages <= 1;
    back.disabled = next.disabled = false;
    const visible = columns.filter(([key]) => !hidden.has(key));
    const titles = el('tr');
    for (const [key, title] of visible) {
      const th = el('th');
      const selected = sorting[0]?.id === key;
      const mark = selected ? (sorting[0].desc ? ' ↓' : ' ↑') : '';
      if (lib && key !== 'action')
        th.append(
          button(title + mark, () => {
            sorting =
              selected && sorting[0].desc ? [] : [{ id: key, desc: selected }];
            page = 0;
            render();
          }),
        );
      else th.textContent = title;
      titles.append(th);
    }
    head.replaceChildren(titles);
    const fragment = document.createDocumentFragment();
    for (const row of result) {
      const tr = el('tr');
      for (const [key, , draw] of visible) {
        const cell = el('td');
        cell.append(draw ? draw(row) : el('bdi', row[key] ?? '—'));
        tr.append(cell);
      }
      fragment.append(tr);
    }
    body.replaceChildren(fragment);
  }
  search.oninput = () => {
    page = 0;
    render();
  };
  library('table', 'TableCore').then((data) => {
    lib = data;
    render();
  });
  return {
    root,
    update: (data) => {
      rows = data;
      render();
    },
  };
}

export function rules() {
  const search = input();
  search.maxLength = 160;
  search.placeholder = '搜索类型、来源、内容或目标';
  const filter = select(
    { all: '全部', enabled: '已启用', disabled: '已停用' },
    'all',
  );
  const records = table(
    [
      ['number', '顺序'],
      ['type', '类型'],
      ['sourceName', '来源'],
      ['payload', '匹配内容'],
      ['proxy', '策略'],
      ['hits', '命中'],
      ['last', '最近命中'],
      ['miss', '未命中'],
      [
        'action',
        '状态',
        (row) =>
          row.canToggle
            ? button(row.extra.disabled ? '启用' : '停用', () =>
                preview({
                  kind: 'rule',
                  index: row.index,
                  disabled: !row.extra.disabled,
                }),
              )
            : note('受保护'),
      ],
    ],
    100,
    { showPager: false },
  );
  const count = el('small', '', 'grow');
  const collections = note('');
  let offset = 0,
    totalCount = 0,
    generation = 0;
  const pageCount = () => Math.max(1, Math.ceil(totalCount / 100));
  const prev = button('上一页', () => {
    const pages = pageCount();
    const nextIdx = window.uiShell.wrapPage(Math.floor(offset / 100), pages, -1);
    return load(nextIdx * 100);
  });
  const next = button('下一页', () => {
    const pages = pageCount();
    const nextIdx = window.uiShell.wrapPage(Math.floor(offset / 100), pages, 1);
    return load(nextIdx * 100);
  });
  async function load(start) {
    const id = ++generation;
    const result = await request('rules/query', {
      search: search.value,
      filter: filter.value,
      offset: start,
    });
    if (id !== generation) return;
    if (result.revision !== state.activeRevision)
      throw Error('修订已变化，请刷新');
    totalCount = result.total;
    const pages = pageCount();
    const pageIdx = Math.min(Math.floor(start / 100), pages - 1);
    offset = pageIdx * 100;
    count.textContent =
      pages > 1
        ? '共 ' + totalCount + ' 条 · 第 ' + (pageIdx + 1) + '/' + pages + ' 页'
        : '共 ' + totalCount + ' 条';
    prev.hidden = next.hidden = pages <= 1;
    prev.disabled = next.disabled = false;
    collections.textContent =
      '规则集合 · ' + (result.collections.join('、') || '暂无');
    records.update(
      result.rows.map((r) => ({
        ...r,
        number: r.index + 1,
        hits: r.extra.hitCount,
        miss: r.extra.missCount,
        last:
          r.extra.hitAt && !r.extra.hitAt.startsWith('0001')
            ? new Date(r.extra.hitAt).toLocaleString()
            : null,
      })),
    );
  }
  const box = fold(
    '生效规则与启停',
    line(
      search,
      filter,
      button('查找规则', () => load(0)),
    ),
    collections,
    line(count, prev, next),
    records.root,
  );
  box.ontoggle = () => {
    if (box.open) load(0).catch((e) => toast(e.message));
  };
  return box;
}

const history = new Map();

export function clearHistory() {
  history.clear();
}

export function batch(items, labels, delays, target) {
  const choices = Object.fromEntries(
    items.map((g) => [g.id, labels[g.id]?.name || g.id]),
  );
  const group = select({ all: '所有策略组', ...choices }, 'all');
  const status = note('按成员去重，每批最多 32 个，串行执行。');
  const grid = table([
    ['node', '节点'],
    ['last', '最近结果'],
    ['samples', '近期延迟（ms）'],
  ]);
  const rows = new Map();
  function update(id, text) {
    const values = history.get(id) || [];
    rows.set(id, {
      node: labels[id].name,
      last: text,
      samples: values.join(' / '),
    });
  }
  const groups = new Set(items.map((row) => row.id));
  for (const id of Object.keys(labels)) {
    if (!groups.has(id))
      update(id, delays[id] ? delays[id].delay + ' ms' : '未测');
  }
  grid.update([...rows.values()]);
  let cancelled = false;
  const stop = button('停止测速', () => {
    cancelled = true;
  });
  stop.disabled = true;
  const run = button('开始测速', async () => {
    const ids = [
      ...new Set(
        items
          .filter((g) => group.value === 'all' || group.value === g.id)
          .flatMap((g) => g.members),
      ),
    ].filter((k) => labels[k] && !groups.has(k));
    if (!target || !ids.length) throw Error('请批准测速目标并选择有效成员');
    const rev = state.activeRevision;
    cancelled = false;
    stop.disabled = false;
    group.disabled = true;
    try {
      for (const [i, id] of ids.slice(0, 32).entries()) {
        if (cancelled || !run.isConnected || document.hidden || !state) break;
        status.textContent =
          '正在测速 ' + (i + 1) + ' / ' + Math.min(ids.length, 32);
        let delay;
        try {
          delay = (await job('probes', { node: id, target }, rev)).delay;
        } catch (e) {
          if (!state || e.message.includes('修订')) throw e;
        }
        if (!run.isConnected || !state) return;
        history.set(
          id,
          [...(history.get(id) || []), delay ?? '失败'].slice(-8),
        );
        update(id, delay != null ? delay + ' ms' : '失败');
        grid.update([...rows.values()]);
      }
      status.textContent = cancelled
        ? '已停止'
        : ids.length > 32
          ? '本次仅测试前 32 个成员，请缩小范围继续。'
          : '本批已完成';
    } finally {
      group.disabled = false;
      stop.disabled = true;
    }
  });
  return fold(
    '分组与批量测速',
    note('已批准目标 · ' + target),
    label('检测范围', group),
    line(run, stop),
    status,
    grid.root,
  );
}
