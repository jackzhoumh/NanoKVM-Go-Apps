/** Only the non-exportable browser key and its random registration ID persist. */
import {
  button,
  el,
  input,
  label,
  line,
  note,
  request,
  stack,
  state,
  toast,
  wrap,
} from './app.js';

const bytes64 = (data) => btoa(String.fromCharCode(...new Uint8Array(data)));

async function credential(value) {
  const db = await new Promise((resolve, reject) => {
    const req = indexedDB.open('clash-browser', 1);
    req.onupgradeneeded = () => req.result.createObjectStore('identity');
    req.onsuccess = () => resolve(req.result);
    req.onerror = req.onblocked = reject;
  });
  try {
    return await new Promise((resolve, reject) => {
      const tx = db.transaction(
        'identity',
        value === undefined ? 'readonly' : 'readwrite',
      );
      const src = tx.objectStore('identity');
      const job =
        value === undefined
          ? src.get('device')
          : value === null
            ? src.delete('device')
            : src.put(value, 'device');
      tx.oncomplete = () => resolve(job.result);
      tx.onabort = tx.onerror = reject;
    });
  } finally {
    db.close();
  }
}

export async function showIdentity(message = '') {
  const entry = await credential().catch(() => null);
  const again = document.querySelector('#loginAgain');
  again.hidden = !entry;
  document.querySelector('#identityDetail').textContent = entry
    ? '配对已保留 · 浏览器 ' + entry.browser.slice(-6) + '。点击重新登录，进入总览。'
    : '';
  document.querySelector('#identityTitle').textContent =
    message || (entry ? '此浏览器已保存配对凭据' : '连接设备');
  document.querySelector('#codeFields').hidden = !!entry;
  document.querySelector('#code').required = !entry;
}

export async function forget() {
  await credential(null).catch(() => {});
  await showIdentity('配对已撤销，请重新配对');
}

// One pending registration/verification per origin. A second tab can reuse
// the login established by the first instead of overwriting its private key.
export async function authenticate(code) {
  async function run() {
    try {
      await request('session');
      return;
    } catch (err) {
      if (err.status !== 403) throw err;
    }
    return code === undefined ? login() : pair(code);
  }
  if (navigator.locks) return navigator.locks.request('clash-sign-in', run);
  return run();
}

async function pair(code) {
  let keys, browser, old;
  try {
    old = await credential();
    keys = await crypto.subtle.generateKey(
      { name: 'ECDSA', namedCurve: 'P-256' },
      false,
      ['sign', 'verify'],
    );
    browser = crypto.randomUUID().replaceAll('-', '');
    await credential({ browser, key: keys.privateKey });
  } catch {
    if (
      !window.confirm(
        '浏览器无法保存配对凭据。仅本次登录，退出或到期后需要新的触屏码。继续吗？',
      )
    ) {
      throw new Error('已取消临时登录');
    }
    return request('pair', { code });
  }
  try {
    const key = bytes64(await crypto.subtle.exportKey('raw', keys.publicKey));
    const name =
      document.querySelector('#browserName').value.trim() ||
      '浏览器 ' + browser.slice(-6);
    return await request('pair', { code, key, browser, name });
  } catch (err) {
    // A missing response can be a successful commit. Keep its key for recovery.
    if (err.status && err.status < 500) await credential(old || null);
    throw err;
  }
}

async function login() {
  const item = await credential();
  if (!item) throw new Error('未找到配对凭据，请重新配对');
  const { browser, key } = item;
  const { challenge } = await request('login/challenge', { browser });
  const data = new TextEncoder().encode(challenge);
  const signature = bytes64(
    await crypto.subtle.sign({ name: 'ECDSA', hash: 'SHA-256' }, key, data),
  );
  return request('login', { browser, signature });
}

export function seconds(value) {
  const n = Math.max(0, Math.ceil(value));
  return [Math.floor(n / 3600), Math.floor(n / 60) % 60, n % 60]
    .map((v) => String(v).padStart(2, '0'))
    .join(':');
}

const date = (n) => (n ? new Date(n * 1000).toLocaleString() : '—');

export function management(host, openLive, signOut) {
  let generation = 0;
  const draw = async (offset = 0) => {
    const here = ++generation;
    const data = await request('pairings', { offset });
    if (generation !== here || !state || !host.isConnected) return;
    const { hours, version, total, items } = data;
    const field = input(hours, 'number');
    field.min = 1;
    field.max = 48;
    field.step = 1;
    const save = button('保存有效期', async () => {
      if (!field.value || !field.reportValidity()) return;
      const result = await request('pairings/hours', {
        hours: Number(field.value),
        before: hours,
      });
      toast(result.message);
      await draw(offset);
    });
    const revoke = (target, title, own) =>
      window.uiShell.confirm({
        title: own ? '撤销本浏览器配对' : '申请撤销配对',
        summary: title,
        impacts: [
          own
            ? '立即退出所有标签页，下次须输入触屏码。'
            : '须在 120 秒内由设备触屏批准。批准后目标浏览器须重新配对。',
        ],
        danger: true,
        confirmText: own ? '确认撤销配对' : '提交撤销申请',
        onConfirm: async () => {
          const result = await request('pairings/revoke', {
            target,
            version,
            confirm: true,
          });
          if (result.selfRevoked) signOut('revoked');
          else toast(result.message);
        },
      });
    const list = stack();
    for (const row of items) {
      const title = row.name + ' · ' + row.id.slice(-6);
      const card = wrap(
        'account-item',
        el('strong', title + (row.current ? ' · 当前浏览器' : '')),
        note('配对 ' + date(row.created) + ' · 最近登录 ' + date(row.last)),
        note(row.state + ' · 可见 ' + row.visible + ' 页 · 实时 ' + row.live + '/4'),
      );
      if (row.session)
        card.append(
          note(
            '空闲剩余 ' +
              seconds(row.session.idleMs / 1000) +
              ' · 最长剩余 ' +
              seconds(row.session.absoluteMs / 1000),
          ),
        );
      if (row.current) {
        const editor = input(row.name);
        editor.maxLength = 32;
        card.append(
          label('浏览器名称', editor),
          button('保存名称', async () => {
            await request('pairings/rename', {
              target: row.id,
              name: editor.value,
              version,
            });
            await draw(offset);
          }),
        );
      }
      card.append(
        button(
          row.current ? '撤销自身配对' : '申请撤销配对',
          () => revoke(row.id, title, row.current),
          'warn',
        ),
      );
      list.append(card);
    }
    const pages = Math.max(1, Math.ceil(total / 8));
    const navigation = line(button('刷新列表', () => draw(offset)));
    if (pages > 1) {
      const flip = (n) => draw(((offset / 8 + n + pages) % pages) * 8);
      navigation.append(
        button('上页', () => flip(-1)),
        note(offset / 8 + 1 + ' / ' + pages),
        button('下页', () => flip(1)),
      );
    }
    if (total)
      navigation.append(
        button(
          '申请撤销全部',
          () => revoke('all', '全部 ' + total + ' 个配对（含本机）', false),
          'warn',
        ),
      );
    host.replaceChildren(
      el('h3', '登录有效期'),
      label('空闲超时（小时）', field),
      note('全设备共用，1～48 小时，下次登录生效。单次登录最长 48 小时。'),
      save,
      el('h3', '配对管理'),
      note(
        total +
          ' 个配对 · 已登录 ' +
          data.logins +
          '/8 · 实时连接 ' +
          data.connections +
          '/3',
      ),
      button('实时连接管理', openLive),
      navigation,
      list,
    );
  };
  return () =>
    draw().catch((err) => {
      if (state)
        host.replaceChildren(
          note(err.message),
          button('重试读取', () => draw()),
        );
    });
}
