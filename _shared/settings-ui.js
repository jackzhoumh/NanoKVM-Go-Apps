'use strict';

/** Shared responsive settings drawer, confirmation dialog and pagination helpers. */
(() => {
  const GROUPS = [
    ['runtime', '运行设置'],
    ['web', '网页访问'],
    ['storage', '存储日志'],
    ['startup', '启动检查'],
    ['features', '功能设置'],
    ['maintenance', '应用维护'],
  ];

  let confirmDialog;
  let stoppedDialog;

  function make(tag, text = '', cls = '') {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text) node.textContent = text;
    return node;
  }

  function ensureConfirmDialog() {
    if (confirmDialog && confirmDialog.isConnected) return confirmDialog;
    confirmDialog = document.createElement('dialog');
    confirmDialog.className = 'ui-confirm-dialog';
    confirmDialog.setAttribute('aria-labelledby', 'ui-confirm-title');
    document.body.append(confirmDialog);
    return confirmDialog;
  }

  function confirm(options) {
    const {
      title = '确认操作',
      summary = '',
      before = '',
      after = '',
      impacts = [],
      extra = null,
      confirmText = '确认',
      cancelText = '取消',
      danger = false,
      onConfirm = null,
    } = options || {};
    const opener = document.activeElement;
    const dialog = ensureConfirmDialog();

    return new Promise(resolve => {
      let settled = false;
      const done = value => {
        if (settled) return;
        settled = true;
        if (dialog.open) dialog.close();
        if (opener && typeof opener.focus === 'function' && opener.isConnected) {
          opener.focus();
        }
        resolve(value);
      };

      const heading = make('h2', title);
      heading.id = 'ui-confirm-title';
      const nodes = [heading];
      if (summary) nodes.push(make('p', summary));
      if (before || after) {
        const diff = make('div', '', 'ui-diff-box');
        const left = make('div', '', 'ui-diff-cell');
        left.append(make('small', '变更前'), make('strong', before || '—'));
        const right = make('div', '', 'ui-diff-cell');
        right.append(make('small', '变更后'), make('strong', after || '—'));
        diff.append(left, right);
        nodes.push(diff);
      }
      if (impacts && impacts.length) {
        const list = make('ul', '', 'ui-impact-list');
        for (const item of impacts) {
          if (item) list.append(make('li', item));
        }
        if (list.childElementCount) nodes.push(list);
      }
      if (extra) nodes.push(extra);

      const errorBox = make('p', '', 'ui-confirm-error');
      errorBox.setAttribute('role', 'alert');
      errorBox.hidden = true;
      nodes.push(errorBox);

      const cancelBtn = make('button', cancelText);
      cancelBtn.type = 'button';
      const okBtn = make(
        'button',
        confirmText,
        danger ? 'ui-danger-solid' : 'ui-primary',
      );
      okBtn.type = 'button';
      const actions = make('div', '', 'ui-confirm-actions');
      actions.append(cancelBtn, okBtn);
      nodes.push(actions);
      dialog.replaceChildren(...nodes);

      cancelBtn.onclick = () => done(false);
      dialog.oncancel = e => {
        e.preventDefault();
        if (!okBtn.disabled) done(false);
      };
      okBtn.onclick = async () => {
        errorBox.hidden = true;
        errorBox.textContent = '';
        if (!onConfirm) {
          done(true);
          return;
        }
        okBtn.disabled = cancelBtn.disabled = true;
        try {
          const result = await onConfirm();
          if (result === false) {
            okBtn.disabled = cancelBtn.disabled = false;
            return;
          }
          done(result === undefined ? true : result);
        } catch (err) {
          errorBox.textContent = err?.message || '操作未完成，请核对后重试';
          errorBox.hidden = false;
          okBtn.disabled = cancelBtn.disabled = false;
        }
      };

      if (!dialog.open) dialog.showModal();
      const focusTarget =
        (extra && extra.querySelector && extra.querySelector('input,select,textarea')) ||
        cancelBtn;
      focusTarget.focus();
    });
  }

  function showStopped(appName, detail = '') {
    if (!stoppedDialog || !stoppedDialog.isConnected) {
      stoppedDialog = document.createElement('dialog');
      stoppedDialog.className = 'ui-stopped-dialog';
      stoppedDialog.setAttribute('aria-labelledby', 'ui-stopped-title');
      document.body.append(stoppedDialog);
    }
    const title = make('h2', `${appName} 已完全退出`);
    title.id = 'ui-stopped-title';
    const desc = make(
      'p',
      '本次服务已停止并已断开全部网页连接，浏览器不会自动重连或重新拉起服务。',
    );
    const guide = make(
      'p',
      '如需继续使用，请在设备触屏上重新打开本应用；开机自启、后台偏好、配置和历史数据均已保留。',
    );
    const nodes = [title, desc, guide];
    if (detail) {
      const note = make('p', detail, 'ui-confirm-error');
      note.hidden = false;
      nodes.push(note);
    }
    stoppedDialog.replaceChildren(...nodes);
    stoppedDialog.oncancel = e => e.preventDefault();
    if (!stoppedDialog.open) stoppedDialog.showModal();
  }

  function createAlertBanner(onOpenStorage) {
    const root = make('div', '', 'ui-alert-banner');
    root.setAttribute('role', 'status');
    root.hidden = true;
    const text = make('span', '');
    const openBtn = make('button', '查看存储日志');
    openBtn.type = 'button';
    openBtn.onclick = () => onOpenStorage?.();
    root.append(text, openBtn);
    return {
      el: root,
      update(messages, critical) {
        const list = (messages || []).filter(Boolean);
        root.hidden = !list.length;
        root.classList.toggle('is-critical', !!critical);
        text.textContent = list.join(' · ');
      },
    };
  }

  function createRuntimeSection(options) {
    const {
      exitRuleText = '关闭后台运行后，无触屏且最后网页关闭或隐藏 30 秒后自动停服。',
      onToggle,
    } = options || {};
    const card = make('div', '', 'ui-drawer-card');
    card.append(make('h3', '运行开关与状态'));

    function buildRow(field, title, onDesc, offDesc) {
      const row = make('div', '', 'ui-switch-row');
      const meta = make('div', '', 'ui-switch-meta');
      const name = make('strong', title);
      const status = make('span', '读取中…');
      meta.append(name, status);
      const btn = make('button', '切换');
      btn.type = 'button';
      btn.dataset.runtimeToggle = field;
      row.append(meta, btn);
      let currentVal = false;
      btn.onclick = () => {
        const nextVal = !currentVal;
        const beforeText = `${title}：${currentVal ? '开启' : '关闭'}`;
        const afterText = `${title}：${nextVal ? '开启' : '关闭'}`;
        const impact = nextVal ? onDesc : offDesc;
        onToggle?.(field, nextVal, {
          title: `确认修改${title}`,
          before: beforeText,
          after: afterText,
          impacts: [impact, '仅提交当前开关，不改变其他配置。'],
        });
      };
      return {
        el: row,
        set(val, disabled) {
          currentVal = !!val;
          status.textContent = currentVal ? '当前：已开启' : '当前：已关闭';
          btn.textContent = currentVal ? '关闭' : '开启';
          btn.disabled = !!disabled;
        },
      };
    }

    const autoRow = buildRow(
      'autoStartEnabled',
      '开机自启',
      '开启后，设备开机时自动拉起服务并等待首次使用。',
      '关闭后，设备开机时不再自动启动本应用。',
    );
    const bgRow = buildRow(
      'backgroundEnabled',
      '后台运行',
      '开启后，退出触屏和网页后服务继续保持后台运行。',
      exitRuleText,
    );

    const kv = make('div', '', 'ui-kv-list');
    const webRow = make('div', '', 'ui-kv-row');
    const webCount = make('strong', '—');
    webRow.append(make('span', '在线网页数量'), webCount);
    const panelRow = make('div', '', 'ui-kv-row');
    const panelState = make('strong', '—');
    panelRow.append(make('span', '触屏面板状态'), panelState);
    kv.append(webRow, panelRow);

    const rule = make('p', exitRuleText);
    card.append(autoRow.el, bgRow.el, kv, rule);

    return {
      el: card,
      update(data) {
        if (!data) return;
        const disabled = !!data.disabled;
        autoRow.set(data.autoStartEnabled, disabled);
        bgRow.set(data.backgroundEnabled, disabled);
        webCount.textContent = Number.isInteger(data.webClients)
          ? String(data.webClients)
          : '—';
        panelState.textContent = data.panelOpen ? '已打开' : '未打开';
      },
    };
  }

  function createSettingsDrawer(options) {
    const {
      appName = '应用',
      onQuit,
      onTabChange,
      onOpen,
      onClose,
    } = options || {};
    const dialog = document.createElement('dialog');
    dialog.className = 'ui-settings-drawer';
    dialog.setAttribute('aria-labelledby', 'ui-settings-title');

    const head = make('div', '', 'ui-drawer-head');
    const title = make('h2', `${appName} · 设置`);
    title.id = 'ui-settings-title';
    const closeBtn = make('button', '关闭');
    closeBtn.type = 'button';
    head.append(title, closeBtn);

    const tabBar = make('div', '', 'ui-drawer-tabs');
    tabBar.setAttribute('role', 'tablist');
    tabBar.setAttribute('aria-label', '设置分组');

    const body = make('div', '', 'ui-drawer-body');
    const panels = {};
    const tabs = {};
    let activeGroup = 'runtime';
    let opener = null;

    function select(group) {
      if (!panels[group]) return;
      activeGroup = group;
      for (const [id] of GROUPS) {
        const isCurrent = id === group;
        tabs[id].setAttribute('aria-selected', String(isCurrent));
        panels[id].hidden = !isCurrent;
      }
      onTabChange?.(group);
    }

    for (const [id, label] of GROUPS) {
      const tab = make('button', label);
      tab.type = 'button';
      tab.setAttribute('role', 'tab');
      tab.dataset.settingsTab = id;
      tab.onclick = () => select(id);
      tabBar.append(tab);
      tabs[id] = tab;

      const panel = make('div', '', 'ui-drawer-panel');
      panel.setAttribute('role', 'tabpanel');
      panel.dataset.settingsPanel = id;
      panel.hidden = id !== activeGroup;
      body.append(panel);
      panels[id] = panel;
    }

    const foot = make('div', '', 'ui-drawer-foot');
    const quitBtn = make('button', '完全退出', 'ui-danger-solid ui-quit-btn');
    quitBtn.type = 'button';
    quitBtn.dataset.settingsQuit = 'true';
    quitBtn.onclick = () => onQuit?.();
    foot.append(quitBtn);

    dialog.append(head, tabBar, body, foot);
    document.body.append(dialog);

    function close() {
      if (!dialog.open) return;
      dialog.close();
      onClose?.();
      if (opener && typeof opener.focus === 'function' && opener.isConnected) {
        opener.focus();
      }
      opener = null;
    }

    closeBtn.onclick = close;
    dialog.oncancel = e => {
      e.preventDefault();
      close();
    };
    dialog.addEventListener('click', e => {
      if (e.target === dialog) close();
    });

    select('runtime');

    return {
      dialog,
      panels,
      tabs,
      quitBtn,
      isOpen: () => dialog.open,
      active: () => activeGroup,
      select,
      open(group = activeGroup) {
        opener = document.activeElement;
        select(group || 'runtime');
        if (!dialog.open) dialog.showModal();
        onOpen?.(activeGroup);
        tabs[activeGroup].focus();
      },
      close,
    };
  }

  function wrapPage(page, total, delta) {
    if (!Number.isInteger(total) || total <= 1) return 0;
    const cur = Math.min(Math.max(0, page || 0), total - 1);
    return (cur + delta + total) % total;
  }

  window.uiShell = {
    GROUPS,
    confirm,
    showStopped,
    createAlertBanner,
    createRuntimeSection,
    createSettingsDrawer,
    wrapPage,
  };
})();
