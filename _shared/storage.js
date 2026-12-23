'use strict';

/** Visibility-scoped storage usage & startup check panels mounted in Settings. */
(() => {
  const scriptEl = document.currentScript;
  const PROFILES = {
    clash: {
      productLabel: '用户数据',
      productLow: '数据额度不足，请手动清理',
      clearKeep: '配置和订阅将保留。',
    },
    voice: {
      productLabel: '录音产物',
      productLow: '录音额度不足，请手动清理',
      clearKeep: '录音和配置将保留。',
    },
    dice: {
      productLabel: '投掷历史',
      productLow: '历史额度不足，请手动清理',
      clearKeep: '投掷历史和配置将保留。',
    },
    monitor: {
      productLabel: '监控记录',
      productLow: '历史额度不足，请手动清理',
      clearKeep: '监控记录和配置将保留。',
    },
    pet: {
      productLabel: '宠物家园',
      productLow: '家园额度不足，请检查存储',
      clearKeep: '家园、记忆和配置将保留。',
    },
    ai: {
      productLabel: '统计历史',
      productLow: '历史额度不足，请手动清理',
      clearKeep: '账号、审计和配置将保留。',
    },
  };

  function inferProfile() {
    const app = scriptEl?.dataset?.app;
    if (app && PROFILES[app]) return PROFILES[app];
    if (scriptEl?.dataset?.pet) return PROFILES.pet;
    if (scriptEl?.dataset?.monitor) return PROFILES.monitor;
    if (scriptEl?.dataset?.history) return PROFILES.dice;
    return PROFILES.voice;
  }

  let profile = inferProfile();
  let storageHost = null;
  let checksHost = null;
  let onAlert = null;
  const interval = 10000;
  let timer, instance, last, checkTimer, inspect, updateChecks;
  let epoch = 0;

  const phases = {
    waiting: '等待启动',
    checking: '检查中',
    done: '已完成',
    failed: '存在异常',
    timeout: '超时，检查未完成',
  };
  const results = {
    cached: '复用',
    verified: '通过',
    missing: '未安装',
    deferred: '按需检查',
    checking: '检查中',
    failed: '异常',
    timeout: '超时',
  };
  const reasons = {
    changed: '组件变化',
    new: '无可用缓存',
    manual: '手动重测',
    live: '实时检查',
    demand: '按需检查',
  };

  function bytes(n) {
    if (!Number.isFinite(n)) return '未知';
    const unit = Math.min(3, Math.floor(Math.log2(Math.max(1, n)) / 10));
    return (
      (n / 1024 ** unit).toFixed(unit === 3 ? 2 : unit ? 1 : 0) +
      ' ' +
      ['B', 'KiB', 'MiB', 'GiB'][unit]
    );
  }

  function storageRoot() {
    return storageHost || document.getElementById('storageBox');
  }

  function checksRoot() {
    return checksHost || document.getElementById('startupBox') || storageRoot();
  }

  function mountStartup() {
    const host = checksRoot();
    if (!inspect || !host) return;
    const request = inspect;
    const panel = document.createElement('div');
    panel.className = 'ui-startup-panel';
    const card = document.createElement('div');
    card.className = 'ui-startup-card';
    const head = document.createElement('div');
    head.className = 'ui-startup-head';
    const heading = document.createElement('h3');
    heading.textContent = '启动检查';
    const force = document.createElement('button');
    force.type = 'button';
    force.className = 'ui-recheck-btn';
    force.textContent = '强制复检';
    head.append(heading, force);

    const status = document.createElement('p');
    status.className = 'startup-status';
    status.textContent = '打开本页或点击强制复检查看最新结果。';
    const rows = document.createElement('div');
    rows.className = 'startup-rows';
    card.append(head, status, rows);
    panel.append(card);

    if (checksHost) host.replaceChildren(panel);
    else host.append(panel);

    let busy = false;
    async function update(recheck) {
      clearTimeout(checkTimer);
      if (busy || document.hidden || !panel.isConnected) return;
      busy = true;
      force.disabled = true;
      try {
        const reply = await request(recheck);
        const s = reply?.startup || reply;
        if (!panel.isConnected || !s || !s.items) return;
        const entries = Object.entries(s.items);
        const hits = entries.filter(([, v]) => v === 'cached').length;
        status.textContent =
          (phases[s.phase] || '未知') +
          ' · 已复用 ' +
          hits +
          ' 项' +
          (s.cacheWriteFailed ? ' · 缓存不可用' : '');
        rows.replaceChildren();
        for (const [name, result] of entries) {
          const item = document.createElement('div');
          item.className = 'startup-item';
          const why = reasons[s.reasons?.[name]];
          item.textContent =
            name + ' · ' + (results[result] || '未知') + (why ? ' · ' + why : '');
          rows.append(item);
        }
        force.disabled = s.phase === 'checking';
        if (force.disabled) {
          checkTimer = setTimeout(() => update(false), 800);
        }
      } catch {
        status.textContent = '读取失败，请重新打开';
        force.disabled = false;
      } finally {
        busy = false;
      }
    }
    updateChecks = () => update(false);
    force.onclick = () => update(true);
    update(false);
  }

  function show(info) {
    if (!info || !instance) return;
    const host = storageRoot();
    const panel = host?.querySelector('.ui-storage-panel');
    const messages = [];
    if (info.unknown) messages.push('存储用量未知，请检查目录和挂载');
    if (info.programFull) messages.push('程序数据已达上限，请清理');
    else if (info.warning) messages.push('程序数据超过 128 MiB');
    if (info.productFull || info.productLow) messages.push(profile.productLow);
    const critical = !!(
      info.programFull ||
      info.productFull ||
      info.productLow ||
      info.unknown
    );
    onAlert?.(messages, critical);
    last = info;
    if (!panel) return;
    const alert = panel.querySelector('[role=status]');
    alert.hidden = !messages.length;
    alert.textContent = messages.join(' · ');
    panel.classList.toggle('capacity-full', critical);
    for (const kind of ['program', 'product']) {
      const used = info[kind + 'Bytes'];
      const limit = info[kind + 'Limit'];
      const area = panel.querySelector('[data-meter=' + kind + ']');
      const rawPct = info[kind + 'Percent'];
      const percent = Number.isFinite(rawPct)
        ? rawPct
        : used != null && limit > 0
          ? (used / limit) * 100
          : null;
      area.querySelector('span').textContent =
        bytes(used) +
        ' / ' +
        bytes(limit) +
        (percent == null ? '' : ' · ' + percent.toFixed(1) + '%');
      const bar = area.querySelector('progress');
      if (used == null || percent == null) bar.removeAttribute('value');
      else bar.value = Math.max(0, Math.min(100, percent));
    }
    panel.querySelector('[data-free]').textContent =
      '系统可用 ' + bytes(info.freeBytes);
    panel.querySelector('[data-logs]').textContent =
      '其中日志 ' +
      bytes(info.logBytes) +
      ' · ' +
      (info.logFiles ?? '—') +
      ' 份';
  }

  async function poll() {
    clearTimeout(timer);
    const id = ++epoch;
    if (document.hidden || !instance) return;
    let delay = interval;
    try {
      const data = await instance.read();
      if (id !== epoch || !instance || document.hidden) return;
      show(data);
      delay = data.nextCheckMs || delay;
    } catch {
      if (id === epoch) show({ unknown: true });
    } finally {
      if (id === epoch && instance && !document.hidden) {
        timer = setTimeout(poll, delay);
      }
    }
  }

  function start(read, clear) {
    if (instance) return;
    instance = { read };
    const host = storageRoot();
    if (host) {
      const panel = document.createElement('div');
      panel.className = 'ui-storage-panel';
      const card = document.createElement('div');
      card.className = 'ui-storage-card';

      const head = document.createElement('div');
      head.className = 'ui-storage-head';
      const title = document.createElement('h3');
      title.textContent = '存储与日志用量';
      const free = document.createElement('span');
      free.dataset.free = '';
      head.append(title, free);

      const alert = document.createElement('div');
      alert.className = 'ui-storage-alert';
      alert.setAttribute('role', 'status');
      alert.hidden = true;

      const body = document.createElement('div');
      body.className = 'capacity-body';
      for (const [kind, labelText] of [
        ['program', '程序数据'],
        ['product', profile.productLabel],
      ]) {
        const meter = document.createElement('div');
        meter.className = 'capacity-meter';
        meter.dataset.meter = kind;
        const name = document.createElement('strong');
        name.textContent = labelText;
        const val = document.createElement('span');
        const bar = document.createElement('progress');
        bar.max = 100;
        meter.append(name, val, bar);
        body.append(meter);
      }

      const actions = document.createElement('div');
      actions.className = 'capacity-actions';
      const logs = document.createElement('span');
      logs.dataset.logs = '';
      const clearBtn = document.createElement('button');
      clearBtn.type = 'button';
      clearBtn.className = 'ui-clear-logs';
      clearBtn.textContent = '清空日志';
      clearBtn.onclick = () =>
        clear(
          '本应用有 ' +
            (last?.logFiles ?? '未知数量的') +
            ' 份日志，共 ' +
            bytes(last?.logBytes) +
            '。清空后无法恢复，' +
            profile.clearKeep,
        );
      actions.append(logs, clearBtn);

      card.append(head, alert, body, actions);
      panel.append(card);
      host.replaceChildren(panel);
    }
    mountStartup();
    poll();
  }

  window.storageView = {
    configure(opts) {
      if (opts?.app && PROFILES[opts.app]) {
        profile = { ...PROFILES[opts.app] };
      }
      if (opts?.productLabel) profile.productLabel = opts.productLabel;
      if (opts?.productLow) profile.productLow = opts.productLow;
      if (opts?.clearKeep) profile.clearKeep = opts.clearKeep;
      if ('storageContainer' in (opts || {})) {
        storageHost = opts.storageContainer;
      }
      if ('checksContainer' in (opts || {})) {
        checksHost = opts.checksContainer;
      }
      if ('onAlert' in (opts || {})) {
        onAlert = opts.onAlert;
      }
    },
    start,
    show,
    refreshChecks() {
      updateChecks?.();
    },
    refresh() {
      if (instance && !document.hidden) {
        poll();
        updateChecks?.();
      }
    },
    checks(read) {
      inspect = read;
    },
    stop() {
      updateChecks = null;
      clearTimeout(checkTimer);
      ++epoch;
      clearTimeout(timer);
      instance = last = null;
      onAlert?.([], false);
      if (storageHost) storageHost.replaceChildren();
      if (checksHost) checksHost.replaceChildren();
      const legacy = document.getElementById('storageBox');
      if (legacy) legacy.replaceChildren();
    },
    cleared(result) {
      ++epoch;
      clearTimeout(timer);
      show(result.storage);
      if (instance && !document.hidden) timer = setTimeout(poll, interval);
      if (window.BroadcastChannel) {
        const channel = new BroadcastChannel('storage-log-refresh');
        channel.postMessage('refresh');
        channel.close();
      }
      return (
        '已清空 ' +
        result.cleared +
        ' 份日志，释放 ' +
        bytes(result.freedBytes)
      );
    },
  };
  if (window.BroadcastChannel) {
    const channel = new BroadcastChannel('storage-log-refresh');
    channel.onmessage = () => {
      if (instance && !document.hidden) poll();
    };
  }
  document.addEventListener('visibilitychange', poll);
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) clearTimeout(checkTimer);
    else updateChecks?.();
  });
  window.addEventListener('pagehide', () => {
    ++epoch;
    clearTimeout(timer);
  });
  window.addEventListener('pageshow', e => {
    if (e.persisted) poll();
  });
})();

// Login waits carry no data and have a server-enforced deadline.
(() => {
  let wanted = false,
    socket;
  function sync() {
    if (!wanted || document.hidden) {
      socket?.close();
      socket = null;
    } else if (!socket) {
      socket = new WebSocket('wss://' + location.host + '/login-wait');
    }
  }
  window.waitForLogin = active => {
    wanted = active;
    sync();
  };
  document.addEventListener('visibilitychange', sync);
})();
