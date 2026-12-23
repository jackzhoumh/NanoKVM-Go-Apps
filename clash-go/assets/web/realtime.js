/** One Web Lock owner, one read-only socket, up to four visible consumers. */
import { button, el, line, note, request, stack, toast } from './app.js';
import * as monitor from './monitor.js';
import { seconds } from './accounts.js';

const $ = (selector) => document.querySelector(selector);
const fallback = !navigator.locks || !window.BroadcastChannel;

export function coordinate(session, hooks) {
  const page = crypto.randomUUID();
  const room = 'clash-' + session.ref;
  const channel = fallback ? null : new BroadcastChannel(room);
  const indicator = $('#liveMode');
  const hint = $('#liveHint');
  const clock = $('#expiry');
  const box = $('#modes');
  const events = new AbortController();
  let seq = 0,
    applied = 0,
    live = false,
    stopped = false,
    hidden = document.hidden;
  let grant = '',
    menu = '总览',
    last = null,
    shown = false;
  let cancelLock,
    unlock,
    socket,
    retry,
    attempts = 0;
  let idle,
    absolute,
    lastActivity = -Infinity,
    trailing,
    previousWarning = '';
  let checked = false,
    checking = false;
  const on = (target, name, fn) =>
    target.addEventListener(name, fn, { signal: events.signal, passive: true });
  const post = (data) => channel?.postMessage(data);
  const canStream = () => live && !stopped && !hidden && !document.hidden;

  function deadlines(data) {
    if (stopped || data.ref !== session.ref) return;
    const now = performance.now();
    const hard = now + data.absoluteMs;
    absolute = absolute ? Math.min(absolute, hard) : hard;
    idle = Math.max(idle || 0, now + data.idleMs);
  }
  deadlines(session);

  function activity() {
    if (stopped || hidden || !checked) return;
    const due = 4000 - (performance.now() - lastActivity);
    clearTimeout(trailing);
    if (due > 0 && Math.min(idle, absolute) - performance.now() > 6000) {
      trailing = setTimeout(activity, due);
      return;
    }
    lastActivity = performance.now();
    request('session/activity', {})
      .then((result) => {
        if (stopped) return;
        deadlines(result);
        post({ type: 'expiry', data: result });
        warn();
      })
      .catch(() => {});
  }

  function warn() {
    if (stopped) return;
    const now = performance.now();
    const remaining = Math.min(idle, absolute) - now;
    if (remaining <= 0) {
      if (checking) return;
      checking = true;
      $('#shell').classList.add('checking-auth');
      request('session')
        .then((data) => {
          if (stopped) return;
          if (data.ref !== session.ref) return hooks.expire('replaced');
          deadlines(data);
          if (!hidden) $('#shell').classList.remove('checking-auth');
        })
        .catch(() => {
          if (!stopped) hooks.expire(absolute <= idle ? 'absolute' : 'idle');
        })
        .finally(() => {
          checking = false;
        });
      return;
    }
    const value =
      remaining > 300000
        ? ''
        : (absolute <= idle ? '本次登录即将满 48 小时' : '即将因空闲退出') +
          (remaining <= 60000
            ? ' · ' + Math.ceil(remaining / 1000) + ' 秒'
            : ' · 5 分钟内') +
          '，请保存修改。';
    if (value !== previousWarning) {
      clock.hidden = !value;
      clock.replaceChildren(note(value));
      if (value && idle < absolute) clock.append(button('继续使用', activity));
      previousWarning = value;
    }
  }

  function mark() {
    const lastSample = Date.now();
    $('#updatedAt').textContent = live
      ? ''
      : '更新于 ' + new Date(lastSample).toLocaleTimeString();
  }

  function consume(msg) {
    if (stopped) return;
    if (msg.type === 'expire') return hooks.expire(msg.reason, false);
    if (msg.type === 'quit') return hooks.stopped(msg.quitDetail);
    if (msg.type === 'expiry') return deadlines(msg.data);
    if (msg.type === 'resync') {
      if (!hidden) sync('beat').catch(() => {});
      return;
    }
    if (!canStream() || msg.grant !== grant) return;
    if (msg.type === 'state') hooks.status(msg.data);
    if (msg.type === 'sample') monitor.deliver(msg.data);
    if (msg.type === 'ready') {
      attempts = 0;
      indicator.textContent = '实时更新';
    }
  }
  if (channel) channel.onmessage = (e) => consume(e.data);

  function release() {
    clearTimeout(retry);
    cancelLock?.abort();
    cancelLock = null;
    if (socket) {
      socket.onclose = socket.onmessage = null;
      socket.close();
      socket = null;
    }
    unlock?.();
    unlock = null;
  }

  function connect() {
    if (!canStream()) return;
    const ws = (socket = new WebSocket('wss://' + location.host + '/api/v1/events'));
    let accepted = false;
    ws.onmessage = (e) => {
      if (socket !== ws || !canStream()) return;
      const msg = JSON.parse(e.data);
      if (msg.type === 'ready') {
        if (msg.ref !== session.ref || msg.grant !== grant) return ws.close();
        attempts = 0;
        accepted = true;
      }
      if (!accepted && msg.type !== 'quit') return;
      msg.grant = grant;
      post(msg);
      consume(msg);
    };
    ws.onclose = (e) => {
      if (socket !== ws || stopped) return;
      socket = null;
      if (e.code === 4000) return consumeQuit();
      if (e.code === 4001) return hooks.expire(e.reason || 'signed_out');
      if (!canStream()) return;
      if (e.code === 4002) {
        post({ type: 'resync' });
        if (fallback && e.reason === 'duplicate') {
          sync('manual').catch(() => {});
          return;
        }
        sync('beat').catch(() => {});
      }
      if (attempts >= 4) {
        indicator.textContent = '连接异常';
        hint.textContent = '未能恢复实时更新，请重试或切换手动刷新。';
        attempts = 5;
        release();
        return;
      }
      indicator.textContent = '正在重连';
      retry = setTimeout(connect, 1000 * 2 ** attempts++);
    };
  }
  function consumeQuit() {
    post({ type: 'quit' });
    hooks.stopped();
  }
  function elect() {
    if (!canStream() || cancelLock || attempts >= 5) return;
    const control = (cancelLock = new AbortController());
    if (fallback) return connect();
    navigator.locks
      .request(room, { signal: control.signal }, async () => {
        if (control !== cancelLock || !canStream()) return;
        await new Promise((resolve) => {
          unlock = resolve;
          connect();
        });
      })
      .catch((err) => {
        if (err.name !== 'AbortError' && !stopped) sync('manual').catch(() => {});
      });
  }

  async function snapshot() {
    const view = menu;
    if (monitor.active()) {
      const data = await request('monitor/snapshot');
      if (!stopped && view === menu && !hidden) monitor.deliver(data);
    }
    if (!stopped && !hidden) mark();
  }

  async function sync(op, extra = {}) {
    if (stopped || (hidden && op !== 'hide')) return;
    const entering = op === 'join';
    if (entering && ['manual', 'taken'].includes(last?.reason) && !last?.pending)
      op = 'manual';
    const order = ++seq;
    const result = await request(
      'realtime',
      { op, seq: order, page, ref: session.ref, menu, ...extra },
      op === 'hide',
    );
    if (stopped || hidden || op === 'hide' || order < applied || !result.session) return;
    applied = order;
    if (result.session.ref !== session.ref) return hooks.expire('replaced');
    checked = true;
    $('#shell').classList.remove('checking-auth');
    deadlines(result.session);
    const first = !last;
    const changed = live !== result.live || grant !== result.grant;
    if (changed || op === 'retry') {
      release();
      attempts = 0;
      monitor.gap();
    }
    last = result;
    live = result.live;
    grant = result.grant;
    if (first || changed || !live || op === 'retry') {
      indicator.textContent = live ? '实时更新' : '手动刷新';
      if (live) $('#updatedAt').textContent = '';
    }
    hint.textContent =
      result.reason === 'taken'
        ? '实时更新已由其他页面或浏览器接管。'
        : result.reason === 'pages'
          ? '本浏览器的 4 个实时页面已满。'
          : result.reason === 'sessions'
            ? '设备的 3 条实时连接已满。'
            : '';
    if (result.notice) hint.textContent += ' ' + result.notice;
    if (attempts >= 5) hint.textContent = '未能恢复实时更新，请重试或切换手动刷新。';
    const countdown = $('#wifi-countdown');
    if (!live && countdown) {
      countdown.textContent = result.trialId
        ? '已核对管理回程 · 剩余 ' + result.trialRemaining + ' 秒'
        : '试连已结束，请刷新';
    }
    if (live) elect();
    else if (first || changed || entering) snapshot().catch(() => {});
    if (!shown && ['pages', 'sessions'].includes(result.reason)) {
      shown = true;
      if (!document.querySelector('dialog[open]'))
        open().catch((err) => toast(err.message));
    }
    if (['replace', 'retry', 'manual'].includes(op)) post({ type: 'resync' });
    return result;
  }

  async function open() {
    const data = await request('realtime');
    if (stopped) return;
    const heading = el(
      'h2',
      live
        ? '实时连接管理'
        : last?.reason === 'pages'
          ? '实时页面数量已达上限'
          : last?.reason === 'sessions'
            ? '实时连接已达到上限'
            : '手动刷新模式',
    );
    heading.id = 'modeHeading';
    const contents = stack(
      heading,
      note(
        '设备实时连接 ' +
          data.sessions.length +
          '/3 · 本浏览器实时页面 ' +
          data.pages.length +
          '/4',
      ),
    );
    const choose = async (op, extra = {}) => {
      const value = await sync(op, extra);
      if (!value) return;
      box.close();
      if (op === 'retry' && !value.live) await open();
    };
    contents.append(
      button('手动刷新模式', () => choose('manual'), 'primary'),
      note('保留管理权限，按需刷新运行数据。'),
    );
    if (!live || attempts >= 4) {
      contents.append(button('重试连接', () => choose('retry')));
    }
    const targets = !live && data.pages.length >= 4 ? data.pages : data.sessions;
    for (const [i, row] of targets.entries()) {
      const local = !!row.id;
      const labels = new Map();
      for (const name of row.menus || []) labels.set(name, (labels.get(name) || 0) + 1);
      const menus = Array.from(labels, ([name, n]) =>
        n === 1 ? name : name + ' × ' + n,
      );
      const title = local
        ? '页面 ' + (i + 1) + ' · ' + row.menu
        : row.name +
          ' · ' +
          row.ref.slice(-6) +
          ' · ' +
          (menus.join(' / ') || '无实时页面');
      const card = stack(
        el('strong', title),
        note(
          '连接 ' +
            seconds(row.seconds) +
            (row.releaseSeconds ? ' · ' + row.releaseSeconds + ' 秒后释放' : ''),
        ),
      );
      if (
        !live &&
        (local || (!data.pages.length && data.sessions.length === 3)) &&
        row.ref !== session.ref
      ) {
        card.append(
          button(local ? '接管此页面' : '申请接管实时连接', async () => {
            const yes = await window.uiShell.confirm({
              title: local ? '确认切换实时页面' : '申请接管实时连接',
              summary: title,
              impacts: [
                local
                  ? '选中的页面将改为手动刷新，保留草稿。'
                  : '目标浏览器所有页面将改为手动刷新。请在 120 秒内由设备触屏批准。',
              ],
              confirmText: local ? '确认接管' : '提交接管申请',
            });
            if (yes)
              await choose(
                local ? 'replace' : 'takeover',
                local ? { target: row.id } : { target: row.ref, grant: row.grant },
              );
          }),
        );
      }
      contents.append(card);
    }
    contents.append(button('关闭', () => box.close()));
    box.replaceChildren(contents);
    if (!box.open) box.showModal();
    box.querySelector('button').focus();
  }

  function visibility(hide) {
    if (stopped || hide === hidden) return;
    hidden = hide;
    checked = false;
    $('#shell').classList.add('checking-auth');
    if (hide) {
      clearTimeout(trailing);
      applied = seq + 1;
      shown = false;
      release();
      monitor.gap();
      sync('hide').catch(() => {});
    } else {
      attempts = 0;
      sync('join').catch(() => {
        if (!stopped) hooks.expire('offline');
      });
    }
  }
  on(document, 'visibilitychange', () => visibility(document.hidden));
  on(window, 'pagehide', () => visibility(true));
  on(window, 'pageshow', () => visibility(document.hidden));
  for (const type of ['pointerdown', 'keydown', 'wheel', 'touchstart', 'input']) {
    on(document, type, (e) => {
      if (e.isTrusted) activity();
    });
  }
  on(indicator, 'click', () => open().catch((err) => toast(err.message)));
  let missing = 0;
  const heartbeat = setInterval(() => {
    if (hidden || stopped) return;
    sync('beat')
      .then(() => (missing = 0))
      .catch(() => {
        if (stopped) return;
        indicator.textContent = '连接异常';
        if (++missing >= 3) hooks.expire('offline', false);
      });
  }, 5000);
  const timer = setInterval(() => {
    warn();
    if (last?.pending && !hidden) sync('beat').catch(() => {});
  }, 1000);
  return {
    open,
    snapshot,
    isLive: () => live,
    mark,
    menu(name) {
      menu = name;
      sync('join').catch((err) => {
        if (!stopped) hint.textContent = err.message;
      });
    },
    close(reason, broadcast) {
      if (stopped) return;
      stopped = true;
      if (broadcast)
        post(reason === 'quit' ? { type: 'quit' } : { type: 'expire', reason });
      clearInterval(heartbeat);
      clearInterval(timer);
      clearTimeout(trailing);
      events.abort();
      release();
      channel?.close();
      box.close();
      box.replaceChildren();
      clock.hidden = true;
      clock.replaceChildren();
      hint.textContent = '';
      $('#updatedAt').textContent = '';
    },
  };
}
