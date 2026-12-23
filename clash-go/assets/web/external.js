/** Paired administrator controls. Never put credentials into link URLs. */
import {
  button,
  el,
  input,
  label,
  line,
  modal,
  note,
  request,
  select,
  stack,
  toast,
  wrap,
} from './app.js';

const terms = {
  session: '本次运行',
  day: '24 小时',
  month: '30 天',
  forever: '长期',
};
const copy = (text) =>
  navigator.clipboard.writeText(text).then(() => toast('已复制'));
const link = (url, name) => {
  const a = el('a', name);
  a.href = url;
  a.rel = 'noopener noreferrer';
  a.target = '_blank';
  return a;
};

function choices(labels, enabled) {
  const root = wrap('permissions');
  for (const [key, title] of Object.entries(labels)) {
    const field = input('', 'checkbox');
    field.checked = enabled.includes(key);
    field.value = key;
    root.append(label(title, field));
  }
  return root;
}

function list(values, hint) {
  const rows = stack();
  const add = (v = '') => {
    const field = input(v);
    field.placeholder = hint;
    field.setAttribute('aria-label', hint);
    const row = wrap(
      'access-row',
      field,
      button('删除', () => row.remove(), 'warn'),
    );
    rows.append(row);
  };
  values.forEach(add);
  if (!values.length) add();
  return stack(
    rows,
    button('添加', () => add()),
  );
}

const readList = (root) =>
  [...root.querySelectorAll('input')].map((f) => f.value.trim());
const selected = (root) =>
  [...root.querySelectorAll(':checked')].map((f) => f.value);

export async function settings() {
  const view = await request('external');
  const cfg = view.config;
  const enabled = input('', 'checkbox');
  enabled.checked = view.enabled;
  const port = input(cfg.port, 'number');
  const term = select(terms, cfg.duration);
  const privateNet = input('', 'checkbox');
  privateNet.checked = cfg.private;
  const origins = list(cfg.origins, 'HTTPS 来源');
  const clients = list(cfg.clients, '客户端 IP 或 CIDR');
  const reads = choices(view.readLabels, cfg.read);
  const writes = choices(view.writeLabels, cfg.write);
  const result = stack();
  const container = document.getElementById('review');
  const action = (name, args = {}) =>
    request('external/' + name, { generation: view.generation, ...args });
  function status(update) {
    if (!result.isConnected) return;
    const rows = [
      el(
        'strong',
        update.waiting ? '等待触屏批准 · 120 秒内有效' : update.status,
      ),
    ];
    if (update.address)
      rows.push(
        line(
          el('code', update.address, 'grow'),
          button('复制地址', () => copy(update.address)),
        ),
      );
    if (update.expires)
      rows.push(
        note('到期 ' + new Date(update.expires * 1000).toLocaleString()),
      );
    if (update.waiting)
      rows.push(
        note('在「网页与配对 → 外部控制与授权」核对范围后批准。'),
        button('核对批准结果', settings),
      );
    if (update.claimable)
      rows.push(
        button(
          '一次性显示新密钥',
          async () => {
            const answer = await request('external/claim', {
              generation: update.generation,
            });
            const value = input(answer.key, 'password');
            value.readOnly = true;
            const clear = () => {
              value.value = '';
            };
            modal.addEventListener('close', clear, { once: true });
            setTimeout(clear, 60000);
            result.replaceChildren(
              note('仅显示一次，请妥善保管。60 秒后隐藏。'),
              value,
              line(
                button('显示或隐藏', () => {
                  if (value.type === 'text') value.type = 'password';
                  else value.type = 'text';
                }),
                button('复制密钥', () => copy(value.value)),
              ),
            );
          },
          'primary',
        ),
      );
    result.replaceChildren(...rows);
  }
  async function save() {
    if (!enabled.checked) {
      if (
        await window.uiShell.confirm({
          title: '关闭外部控制',
          summary: '撤销外部密钥并停止外部控制？',
          confirmText: '确认撤销',
          danger: true,
        })
      ) {
        await action('revoke');
        await settings();
      }
      return;
    }
    const config = {
      port: Number(port.value),
      origins: readList(origins),
      clients: readList(clients),
      duration: term.value,
      private: privateNet.checked,
      read: selected(reads),
      write: selected(writes),
    };
    const answer = await action('draft', { config });
    if (answer.waiting) {
      status(answer);
      modal.scrollTop = 0;
    } else await settings();
  }
  const basic = stack(
    note('使用管理页地址 · ' + location.hostname),
    label('启用外部控制 API', enabled),
    label('HTTPS 端口', port),
    label('授权期限', term),
    el('strong', '允许的客户端'),
    clients,
    note('仅限设备管理范围内的地址。外部访问不保持后台运行。'),
    link('/api/v1/external/certificate', '下载公开证书'),
    link('https://metacubex.github.io/metacubexd/', '打开官方 MetaCubeXD ↗'),
    note(
      '核对触屏证书指纹，使浏览器信任设备证书。使用独立密钥，关闭携带 Cookie。',
    ),
  );
  if (view.enabled || view.waiting)
    basic.append(
      line(
        ...(view.enabled
          ? [
              button('轮换密钥', async () => {
                if (
                  await window.uiShell.confirm({
                    title: '轮换外部密钥',
                    summary: '全部外部页面需要更换密钥，继续？',
                    confirmText: '确认轮换',
                  })
                ) {
                  await action('rotate');
                  await settings();
                }
              }),
            ]
          : []),
        button(
          '撤销授权',
          async () => {
            if (
              await window.uiShell.confirm({
                title: '撤销外部授权',
                summary: '立即撤销授权并关闭外部接口？',
                confirmText: '确认撤销',
                danger: true,
              })
            ) {
              await action('revoke');
              await settings();
            }
          },
          'warn',
        ),
      ),
    );
  const sections = {
    外部控制: basic,
    跨域设置: stack(
      label('允许专用网络访问', privateNet),
      note('从内网访问需要开启此项。浏览器可能另行询问本地网络权限。'),
      el('strong', '允许的来源'),
      origins,
      note('只填 HTTPS 来源，不带路径或通配符。整个站点共用权限。'),
    ),
    读取权限: stack(
      reads,
      note(
        '关闭节点原名时使用别名。网页可能保存访问历史并进行 IP 查询，撤销后无法清除对方的数据。',
      ),
    ),
    操作权限: stack(
      writes,
      note(
        '授权后直接执行。切换节点或模式时，原版网页可能自动请求断开连接。测速目标须与已批准地址一致。',
      ),
    ),
  };
  const tabs = wrap('subnav');
  const body = stack();
  function choose(title) {
    body.replaceChildren(sections[title]);
    for (const b of tabs.children)
      b.setAttribute('aria-pressed', String(b.textContent === title));
  }
  for (const title of Object.keys(sections))
    tabs.append(button(title, () => choose(title)));
  choose('外部控制');
  const heading = el('h2', '外部控制与授权');
  heading.id = 'review-title';
  container.replaceChildren(
    stack(
      heading,
      result,
      tabs,
      body,
      note('全部来源共用密钥及权限。开启或扩大范围须在触屏复核。'),
      line(
        button('取消', () => modal.close()),
        button('保存并审查', save, 'primary'),
      ),
    ),
  );
  if (!modal.open) modal.showModal();
  status(view);
  modal.scrollTop = 0;
}
