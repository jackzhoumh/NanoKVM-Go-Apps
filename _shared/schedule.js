/** Device calendar, execution history and explicit failure acknowledgement. */
(() => {
  const labels = {once: '单次', daily: '每天', weekly: '每周'};
  const outcomes = {completed:'已完成', cancelled:'已取消', missed:'定时失败',
    failed:'录制失败', interrupted:'录制中断'};
  const reasons = {offline:'开始时服务未运行', expired:'已过结束时间', busy:'已有录制任务',
    denied:'授权或音源不可用', storage:'存储不可用', unavailable:'准备失败',
    empty:'没有有效数据', stopped:'服务中断', quit:'完全退出取消',
    legacy:'旧倒计时未续录', media:'录制或封存失败'};
  const wall = value => value.replace('T', ' ');
  const seconds = value => value.length === 16 ? value + ':00' : value;
  function next(time, minutes) {
    const date = new Date(time + 'Z');
    date.setUTCSeconds(0);
    date.setUTCMinutes(date.getUTCMinutes() + minutes);
    return date.toISOString().slice(0, 19);
  }
  window.recordCalendar = (save, reload) => {
    const root = document.getElementById('calendar');
    root.innerHTML = `
      <summary>定时录制与执行记录</summary>
      <p data-clock></p>
      <p>预约按设备时间保存。停服不唤醒，错过不补录。已开始的定时或倒计时录制可在退出界面后继续到结束。</p>
      <form>
        <label>开始时间<input type="datetime-local" name="start" step="1" required></label>
        <label>结束时间<input type="datetime-local" name="end" step="1" required></label>
        <label>重复<select name="repeat"><option value="once">单次</option>
          <option value="daily">每天</option><option value="weekly">每周</option></select></label>
        <button class="primary" type="submit">添加预约</button>
        <button type="button" data-reset hidden>取消编辑</button>
      </form>
      <p role="alert"></p><div data-list></div>
      <details data-results>
        <summary>执行记录</summary>
        <p data-older hidden></p>
        <button type="button" data-ack hidden>确认全部已读</button>
        <div data-log></div>
      </details>`;
    const status = document.createElement('div');
    status.className = 'timer-status';
    status.hidden = true;
    status.setAttribute('role', 'status');
    const hint = document.createElement('span');
    const review = document.createElement('button');
    review.textContent = '查看执行记录';
    review.type = 'button';
    status.append(hint, review);
    const studio = document.getElementById('studio');
    if (studio) studio.prepend(status);
    else root.before(status);
    const get = s => root.querySelector(s);
    const form = get('form'), fields = form.elements;
    let loaded, fetching = false;
    const records = get('[data-results]');
    review.onclick = () => {
      root.open = records.open = true;
      records.scrollIntoView({block:'nearest'});
      readHistory();
    };
    records.ontoggle = () => { if (records.open) readHistory(); };
    get('[data-ack]').onclick = async () => {
      if (loaded && loaded === current.scheduleRevision) {
        await commit({acknowledge:true, scheduleRevision:loaded});
      } else {
        await readHistory();
      }
    };
    function showHistory(data) {
      loaded = data.scheduleRevision;
      const container = get('[data-log]');
      container.replaceChildren();
      get('[data-ack]').hidden = !data.unreadFailures;
      get('[data-older]').hidden = !data.olderUnread;
      get('[data-older]').textContent = '更早未读失败共 ' + data.olderUnread + ' 次';
      for (const item of data.scheduleHistory) {
        const row = document.createElement('div');
        const title = document.createElement('strong');
        const mode = item.mode === 'scheduled' ? '预约' : '倒计时';
        title.textContent = mode + ' · ' + outcomes[item.state] +
          (item.count > 1 ? ' × ' + item.count : '') + (item.unread ? ' · 未读' : '');
        const text = document.createElement('span');
        text.textContent = (item.count > 1 ? '首场 ' : '') +
          wall(item.start) + ' 至 ' + wall(item.end) +
          (item.reason ? ' · ' + reasons[item.reason] : '');
        row.append(title,text);
        container.append(row);
      }
      if (!container.childElementCount) container.textContent = '暂无执行记录';
    }
    async function readHistory() {
      if (fetching || !current || !records.open || !root.open ||
          loaded === current.scheduleRevision) return;
      fetching = true;
      try {
        const data = await save({history:true});
        if (data.scheduleRevision === current.scheduleRevision) showHistory(data);
      } catch {
        get('[role=alert]').textContent = '读取执行记录失败，请重试';
      } finally {
        fetching = false;
      }
    }
    let current, editing = '', base, pending = false;
    const reset = () => {
      editing = '';
      base = current.scheduleRevision;
      fields.start.value = next(current.deviceTime, 5);
      fields.end.value = next(current.deviceTime, 35);
      fields.repeat.value = 'once';
      get('[type=submit]').textContent = '添加预约';
      get('[data-reset]').hidden = true;
    };
    get('[data-reset]').onclick = reset;
    root.ontoggle = () => { if (root.open) readHistory(); };
    get('summary').addEventListener('click', () => {
      if (!root.open && !editing && current) reset();
    });
    async function commit(change) {
      if (pending) return;
      pending = true;
      try {
        const result = await save(change);
        if (result?.error === 'refused') throw Error('请检查设备时间和预约是否重叠');
        if (result?.scheduleRevision) update(result);
        if (result?.scheduleHistory) showHistory(result);
        await reload();
        if (!change.acknowledge) reset();
        get('[role=alert]').textContent = '';
      } catch (e) {
        get('[role=alert]').textContent = e.message;
      } finally {
        pending = false;
      }
    }
    form.onsubmit = e => {
      e.preventDefault();
      commit({id:editing, start:seconds(fields.start.value), end:seconds(fields.end.value),
        repeat:fields.repeat.value, scheduleRevision:editing ? base : current.scheduleRevision});
    };
    function update(data) {
      if (!data.windows) return;
      const revision = current?.scheduleRevision;
      current = data;
      const notices = [];
      if (data.temporaryBackground) {
        const mode = data.timerMode === 'scheduled' ? '定时录制' : '倒计时录制';
        notices.push(mode + ' · 临时后台 · 剩余 ' + data.remaining + ' 秒' +
          (data.timerEnd ? ' · 预计结束 ' + wall(data.timerEnd) : ''));
      }
      if (data.unreadFailures) notices.push('定时失败或中断 ' + data.unreadFailures + ' 次');
      hint.textContent = notices.join(' · ');
      review.hidden = !data.unreadFailures;
      status.hidden = !notices.length;
      readHistory();
      get('[data-clock]').textContent = '设备时间 ' + wall(data.deviceTime) + ' ' + data.zone;
      if (!revision) reset();
      if (revision === data.scheduleRevision) return;
      const list = get('[data-list]');
      list.replaceChildren();
      for (const item of data.windows) {
        const row = document.createElement('div');
        const text = document.createElement('span');
        text.textContent = labels[item.repeat] + ' · ' + wall(item.start) + ' 至 ' + wall(item.end);
        const edit = document.createElement('button');
        edit.textContent = '修改';
        edit.onclick = () => {
          editing = item.id;
          base = revisionOfRow;
          fields.start.value = item.start;
          fields.end.value = item.end;
          fields.repeat.value = item.repeat;
          get('[type=submit]').textContent = '保存修改';
          get('[data-reset]').hidden = false;
          fields.start.focus();
        };
        const revisionOfRow = data.scheduleRevision;
        const drop = document.createElement('button');
        drop.textContent = '取消预约';
        drop.type = 'button';
        edit.type = 'button';
        drop.onclick = async () => {
          const ok = window.uiShell
            ? await window.uiShell.confirm({
                title: '取消这条预约',
                summary: '确认取消这条预约及其后续重复？',
                impacts: [labels[item.repeat] + ' · ' + wall(item.start) + ' 至 ' + wall(item.end)],
                confirmText: '确认取消',
                danger: true,
              })
            : confirm('取消这条预约及其后续重复？');
          if (ok) {
            commit({id:item.id, cancel:true, scheduleRevision:revisionOfRow});
          }
        };
        row.append(text,edit,drop);
        list.append(row);
      }
    }
    return update;
  };
})();
