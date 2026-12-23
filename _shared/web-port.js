'use strict';

// Hosts supply their authenticated transport. Keep drafts out of unrelated forms.
window.webPortEditor = (() => {
  const root = document.createElement('section');
  root.className = 'web-port';
  root.setAttribute('aria-label', '网页端口设置');
  const make = (tag, text, parent = root) => {
    const node = document.createElement(tag);
    node.textContent = text;
    parent.append(node);
    return node;
  };
  const title = make('strong', '网页端口');
  const live = make('span', '');
  const address = make('code', '');
  const controls = make('div', '');
  const input = make('input', '', controls);
  input.type = 'text';
  input.inputMode = 'numeric';
  input.maxLength = 5;
  input.autocomplete = 'off';
  input.setAttribute('aria-label', '首选网页端口');
  const reset = make('button', '恢复默认', controls);
  const save = make('button', '保存端口', controls);
  reset.type = save.type = 'button';
  const note = make('small', '');
  const message = make('span', '');
  message.setAttribute('role', 'status');
  const useSuggestion = make('button', '');
  useSuggestion.type = 'button';
  useSuggestion.hidden = true;
  let suggestion;
  useSuggestion.onclick = () => {
    if (busy || !suggestion) return;
    input.value = String(suggestion);
    edit();
    input.focus();
    message.textContent = '请核对建议值，再点保存端口。';
  };
  let current, submit, editing = false, busy = false, revision;
  function edit() {
    suggestion = null;
    useSuggestion.hidden = true;
    if (!editing) revision = current.revision;
    editing = true;
    message.textContent = '';
  }
  input.oninput = edit;
  input.onkeydown = e => {
    if (e.key === 'Enter') {
      e.preventDefault();
      save.click();
    }
  };
  reset.onclick = () => {
    edit();
    input.value = String(current.defaultPort);
    input.focus();
  };
  function render(access, send, parent) {
    if (parent && root.parentElement !== parent) parent.append(root);
    if (send) submit = send;
    if (!access || (current && access.revision < current.revision)) return root;
    current = access;
    title.textContent = '网页端口 · 首选 ' + access.preferredPort;
    live.textContent = access.activePort ?
      '实际 ' + access.activePort + (access.shifted ? '（已自动偏移）' : '') :
      '等待监听';
    address.textContent = location.origin + '/';
    address.hidden = !access.activePort;
    note.textContent = '默认 ' + access.defaultPort + ' · 1024–65535 · ' +
        (access.pending ? '待重启服务后生效' : '保存后下次服务启动生效') +
        (access.activePort && !access.shortcut ? ' · 请使用端口直连' : '') +
        (access.previousPort ? ' · 已从原端口 ' + access.previousPort + ' 迁移' : '');
    if (!editing) {
      input.value = String(access.preferredPort);
      revision = access.revision;
    }
    input.disabled = save.disabled = reset.disabled = busy || !access.ready;
    return root;
  }
  save.onclick = async () => {
    if (busy) return;
    const port = Number(input.value);
    suggestion = null;
    useSuggestion.hidden = true;
    if (!/^[0-9]{1,5}$/.test(input.value) || port < 1 || port > 65535) {
      message.textContent = '请输入 1024 到 65535 之间的整数。';
      return;
    }
    busy = true;
    save.disabled = input.disabled = reset.disabled = true;
    message.textContent = '正在保存…';
    try {
      const result = await submit('webport', {port, portRevision: revision});
      const problem = result.portProblem;
      if (problem) {
        message.textContent = ({
          invalid: '此端口不适用于网页，请更换。',
          system: '此端口由系统保留。',
          registered: '此端口已在 IANA 登记或保留。',
          common: '此端口用于常见软件或已在设备上登记。',
          inUse: '本机 TCP 或 UDP 已占用此端口。',
          reserved: (result.portOwner || '其他应用') + ' 已预留此端口，请更换。',
          business: '与代理、DNS 或探测端口冲突，请更换。',
          stale: '端口配置已变化，请刷新后重试。',
          unavailable: '端口配置暂不可用。'
        })[problem] || '未保存，请重试。';
        if (Number.isInteger(result.suggestedPort)) {
          suggestion = result.suggestedPort;
          useSuggestion.textContent = '选用建议端口 ' + suggestion;
          useSuggestion.hidden = false;
        } else if (!['stale', 'unavailable'].includes(problem)) {
          message.textContent += '没有更高的可用端口。';
        }
      } else if (result.webAccess) {
        editing = false;
        render(result.webAccess);
        message.textContent = current.pending ?
            '已保存，下次服务启动生效。当前连接保持不变。' : '配置已保存。';
      } else {
        message.textContent = '保存结果未知，请刷新确认。';
      }
    } catch (error) {
      message.textContent = error.message || '未保存，请刷新确认。';
    } finally {
      busy = false;
      render(current);
    }
  };
  return render;
})();
