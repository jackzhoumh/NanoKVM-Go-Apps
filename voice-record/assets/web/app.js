'use strict';

const $ = (id) => document.getElementById(id);
const modes = {mix: '立体声混音', stereo: '按来源分声道', dual: '按来源独立文件'};
const oldModes = {mix: '单声道混音', stereo: '播放声左、麦克风右', dual: '双文件'};
const states = {
  checking: ['检测中', '正在读取原厂服务状态。'],
  ready: ['已连接', ''],
  disabled: ['未开启', '开启原厂全局 MCP 服务后即可录音。仅在可信网络使用，停录后服务保持开启。', '一键开启'],
  initialize: ['需要首次授权', '首次启用需要原厂登录授权，无需复制密钥。', '完成初始化'],
  connecting: ['连接中', '正在核验原厂音频能力。'],
  unauthorized: ['授权失效', '请确认原厂 MCP 凭据有效后重试。', '重新核验'],
  offline: ['连接中断', '正在自动重连，请检查原厂服务。', '重试'],
  unsupported: ['不兼容', '请检查固件是否提供 MCP 纯音频接口。', '重试'],
};
const phases = {idle: '待机', preparing: '预检中', starting: '等待音频', recording: '录音中',
  reconnecting: '正在重连', saving: '保存中'};
const errors = {quota: '录音额度不足，请下载并清理历史录音', space: '空间不足，至少需预留 256 MiB', encode: '编码异常', partial: '部分格式保存失败，请查看详情',
  write: '写入失败，请检查存储', sourceLost: '被控端音频中断超时',
  overload: '设备繁忙，已停止录音', disabled: 'MCP 已关闭',
  unauthorized: '授权失效', initialize: '请完成首次授权'};
let live, state, feedbackTimer, retry, revision, page = 0, totalPages = 1, busy = false;
let saving = 0, saveQueue = Promise.resolve();
let quitted = false;
let settingsDrawer, runtimeSection, alertBanner, webPortHost, webInfoEl, storageHost, startupHost;
let sessionInterval;
function duration(ticks) {
  const seconds = Math.floor(ticks / 50);
  return [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
    .map((v) => String(v).padStart(2, '0')).join(':');
}

function size(bytes) {
  if (bytes < 1048576) return (bytes / 1024).toFixed(1) + ' KiB';
  if (bytes < 1073741824) return (bytes / 1048576).toFixed(1) + ' MiB';
  return (bytes / 1073741824).toFixed(2) + ' GiB';
}

function message(text) {
  $('feedback').hidden = false;
  $('feedback').textContent = text;
  clearTimeout(feedbackTimer);
  feedbackTimer = setTimeout(() => { $('feedback').hidden = true; }, 4800);
}

async function api(path, body) {
  const options = {cache: 'no-store', signal: AbortSignal.timeout(12000)};
  if (body) {
    options.method = 'POST';
    options.headers = {'X-Voice': '1', 'Content-Type': 'application/json'};
    options.body = JSON.stringify(body);
  }
  const res = await fetch('/api/' + path, options);
  if (res.status === 401) {
    signedOut();
    throw Error('请先登录原厂页面');
  }
  if (!res.ok) throw Error('操作未完成，请检查状态后重试');
  return res.json();
}

async function run(action) {
  if (busy) return;
  busy = true;
  try {
    await action();
  } catch (err) {
    message(err.message);
  } finally {
    busy = false;
  }
}

function ask(title, detail, initial = null, confirm = '确定') {
  const opener = document.activeElement;
  $('question').textContent = title;
  $('explain').textContent = detail;
  $('answer').hidden = initial === null;
  $('answer').value = initial ?? '';
  $('accept').textContent = confirm;
  $('dialog').showModal();
  if (initial !== null) $('answer').focus();
  else $('cancel').focus();
  return new Promise((resolve) => {
    $('cancel').onclick = () => $('dialog').close('cancel');
    $('accept').onclick = () => $('dialog').close('ok');
    $('dialog').onclose = () => {
      const value = $('answer').value.trim();
      $('answer').value = '';
      const ok = $('dialog').returnValue === 'ok';
      $('dialog').returnValue = '';
      if (opener && typeof opener.focus === 'function' && opener.isConnected) {
        opener.focus();
      }
      resolve(ok ? (initial === null || value) : null);
    };
  });
}

const inputs = new Map();
const preferred = new Map();
let devices = [];
let routeKey = '';
let previewKey = '';
const proof = (() => {
  const key = 'voice-record-origin';
  const fresh = Array.from(crypto.getRandomValues(new Uint8Array(32)),
    (n) => n.toString(16).padStart(2, '0')).join('');
  try {
    const value = localStorage.getItem(key);
    if (value && /^[a-f0-9]{64}$/.test(value)) return value;
    localStorage.setItem(key, fresh);
  } catch {
    // Private browsing may permit recovery only until the page closes.
  }
  return fresh;
})();

function send(data) {
  if (live?.readyState === WebSocket.OPEN) live.send(JSON.stringify(data));
}

function stopMic(mic) {
  mic.generation++;
  mic.recording = '';
  if (mic.node) mic.node.port.onmessage = null;
  mic.node?.disconnect();
  mic.source?.disconnect();
  mic.stream?.getTracks().forEach((track) => track.stop());
  mic.node = mic.stream = mic.source = null;
  if (mic.ctx.state === 'running') mic.ctx.suspend().catch(() => {});
}

function release(slot) {
  const mic = inputs.get(slot);
  if (!mic) return;
  stopMic(mic);
  mic.ctx.close().catch(() => {});
  inputs.delete(slot);
  send({op: 'release', slot});
}

async function inventory() {
  if (!navigator.mediaDevices?.enumerateDevices) return;
  try {
    devices = (await navigator.mediaDevices.enumerateDevices()).filter((device) =>
      device.kind === 'audioinput' && device.deviceId && device.deviceId !== 'default');
    routeKey = '';
  } catch {
    devices = [];
  }
}

function wire(slot, id, block) {
  if (live?.readyState !== WebSocket.OPEN || live.bufferedAmount > 98304) return;
  const packet = new ArrayBuffer(14 + block.samples.byteLength);
  new Uint8Array(packet).set(id);
  const view = new DataView(packet);
  view.setUint32(8, block.index, true);
  view.setUint8(12, Number(slot.slice(-1)));
  view.setUint8(13, block.width);
  new Int16Array(packet, 14).set(block.samples);
  live.send(packet);
}

function claim(mic) {
  send({op: 'arm', slot: mic.slot, ...mic.facts});
}

async function capture(mic, id) {
  const generation = ++mic.generation;
  mic.recording = id;
  const current = () => inputs.get(mic.slot) === mic && generation === mic.generation;
  try {
    await mic.ctx.resume();
    const options = {channelCount: {ideal: 2}, echoCancellation: {ideal: false},
      autoGainControl: {ideal: false}, noiseSuppression: {ideal: false}};
    if (mic.device) options.deviceId = {exact: mic.device};
    const stream = await navigator.mediaDevices.getUserMedia({audio: options, video: false});
    if (!current()) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }
    mic.stream = stream;
    const track = stream.getAudioTracks()[0];
    const settings = track.getSettings();
    const maximum = track.getCapabilities?.().channelCount?.max || 0;
    const actualDevice = settings.deviceId || mic.device;
    if ([...inputs.values()].some((other) => other !== mic && other.facts &&
        other.device === actualDevice)) {
      throw Error('本页已使用这只麦克风，请选择另一设备');
    }
    mic.device = actualDevice;
    if (!id) await inventory();
    if (!current()) return;
    mic.source = mic.ctx.createMediaStreamSource(stream);
    mic.node = new AudioWorkletNode(mic.ctx, 'pcm-blocks', {
      numberOfOutputs: 0, channelCountMode: 'max', channelInterpretation: 'discrete',
      processorOptions: {limit: maximum === 1 || settings.channelCount === 1 ? 1 : 2},
    });
    const prefix = id && new Uint8Array(id.match(/../g).map((v) => parseInt(v, 16)));
    const observed = new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(Error('未检测到输入通道')), 4000);
      mic.node.port.onmessage = ({data}) => {
        if (!current()) return;
        if (data.detected) {
          clearTimeout(timer);
          mic.facts = {maximum, track: settings.channelCount || 0,
            actual: maximum === 1 || settings.channelCount === 1 ? 1 : Math.min(data.detected, 2)};
          if (data.detected > 2) message('此输入超过两声道，只录前两路');
          if (id) claim(mic);
          resolve();
        } else if (id && state.id === id) {
          wire(mic.slot, prefix, data);
        }
      };
    });
    track.onended = () => {
      if (current()) {
        release(mic.slot);
        message('麦克风已断开，其他音源继续录制');
        inventory();
      }
    };
    mic.source.connect(mic.node);
    await observed;
    if (!current()) return;
    if (!id) {
      stopMic(mic);
      claim(mic);
    }
  } catch (error) {
    if (!current()) return;
    release(mic.slot);
    message(error.name === 'Error' ? error.message : '请检查麦克风权限和设备是否可用');
  }
}

async function toggleMic(slot) {
  if (inputs.has(slot)) return release(slot);
  if (!window.isSecureContext || !navigator.mediaDevices || !window.AudioWorkletNode) {
    throw Error('请使用浏览器信任的 HTTPS 地址并允许麦克风权限');
  }
  const ctx = new AudioContext({sampleRate: 48000});
  const mic = {slot, ctx, generation: 0, recording: '', device: preferred.get(slot) || ''};
  inputs.set(slot, mic);
  try {
    await ctx.resume();
    if (ctx.sampleRate !== 48000) throw Error();
    await ctx.audioWorklet.addModule('/mic.js');
    if (inputs.get(slot) === mic) await capture(mic, '');
  } catch {
    release(slot);
    throw Error('当前浏览器不支持 48 kHz 麦克风采集');
  }
}

function linkSources(data) {
  for (const [slot, mic] of inputs) {
    const info = data.inputs[slot];
    if (!info) {
      release(slot);
      continue;
    }
    if (info.mine && data.id && !['saving','preparing'].includes(data.phase)) {
      if (mic.recording !== data.id) {
        if (mic.recording) stopMic(mic);
        capture(mic, data.id);
      }
    } else if (mic.recording) stopMic(mic);
  }
}

const formatNames = {
  m4a: 'M4A · AAC', wav: 'WAV · PCM', flac: 'FLAC', mp3: 'MP3', opus: 'Opus',
  aac: 'AAC · ADTS', alac: 'M4A · ALAC', aiff: 'AIFF', wv: 'WavPack', caf: 'CAF',
};
const conversion = {duplicate: '单声道复制', downmix: '左右合并为单声道'};
for (const key of ['format', 'secondary']) {
  if (key === 'secondary') $(key).add(new Option('关闭', ''));
  for (const [value, label] of Object.entries(formatNames)) {
    $(key).add(new Option(label, value));
  }
}

function labelFor(name) {
  const [id, suffix] = name.split('.');
  const label = id === 'speaker' ? '被控端' : id === 'mix' ? '混音' :
    id === 'mic' ? '麦克风' : '麦克风 ' + id.slice(-1);
  return label + (suffix === 'L' ? ' 左' : suffix === 'R' ? ' 右' : '');
}

function modifyMic(slot, changes) {
  return update({mics: state.settings.mics.map((entry) =>
    entry.id === slot ? {...entry, ...changes} : entry)});
}

function countMics(count) {
  const mics = state.settings.mics.slice(0, count);
  if (state.settings.mics.slice(count).some((mic) => state.inputs[mic.id].armed)) {
    $('micCount').value = state.settings.mics.length;
    message('请先在原页面停用将移除的麦克风');
    return;
  }
  while (mics.length < count) {
    const id = ['mic1', 'mic2', 'mic3'].find((slot) => !mics.some((m) => m.id === slot));
    mics.push({id, channels: 0, swap: false});
  }
  update({mics});
}

function channelFacts(info, width) {
  const unit = (n) => n ? String(n) : '未知';
  return ['声明上限 ' + unit(info.maximum), '音轨 ' + unit(info.track),
    '实际输入 ' + unit(info.actual), '录制 ' + width,
    conversion[info.conversion]].filter(Boolean).join(' · ');
}

function routeRows(data) {
  const locked = Boolean(data.id);
  const sources = data.plan.sources;
  const key = JSON.stringify([sources, locked, data.settings,
    Object.values(data.inputs).map((x) => [x.armed, x.mine, x.canJoin, x.actual])]);
  if (routeKey !== key) {
    routeKey = key;
    $('routes').replaceChildren();
    $('meters').replaceChildren();
    for (const [i, route] of sources.entries()) {
      const slot = route.id;
      const info = data.inputs[slot];
      const row = item('div', '', 'route');
      const name = item('div', '', 'source-name');
      const tag = 'CH' + route.first + (route.width === 2 ? '–' + (route.first + 1) : '');
      name.append(item('b', labelFor(slot)), item('span', tag, 'tag'));
      row.append(name);
      for (const channel of route.channels) {
        const line = item('div', '');
        const bar = item('meter', '', i ? 'source-meter' : '');
        bar.id = 'level-' + channel;
        bar.max = 100;
        bar.setAttribute('aria-label', labelFor(channel));
        const db = item('small', '');
        db.id = 'db-' + channel;
        line.append(item('span', labelFor(channel)), bar, db);
        $('meters').append(line);
      }
      const cfg = i ? data.settings.mics[i - 1] : null;
      if (cfg) {
        const choice = item('select', '', 'device-picker');
        choice.setAttribute('aria-label', labelFor(slot) + ' 输入设备');
        choice.id = 'device-' + slot;
        choice.add(new Option(info.armed && !info.mine ? '其他页面输入' : '默认输入设备', ''));
        for (const [n, device] of devices.entries()) {
          choice.add(new Option(device.label || '音频输入 ' + (n + 1), device.deviceId));
        }
        choice.value = info.armed && !info.mine ? '' :
          inputs.get(slot)?.device || preferred.get(slot) || '';
        if (choice.selectedIndex < 0) choice.value = '';
        choice.disabled = info.armed || !info.canJoin;
        choice.onchange = () => preferred.set(slot, choice.value);
        const width = item('select', '');
        width.setAttribute('aria-label', labelFor(slot) + ' 录制声道');
        width.id = 'width-' + slot;
        width.add(new Option('自动', 0));
        width.add(new Option('单声道', 1));
        width.add(new Option('双声道', 2));
        width.options[2].disabled = info.actual !== 2;
        width.value = cfg.channels === 2 && route.width === 1 ? 0 : cfg.channels;
        width.disabled = locked;
        width.onchange = () => modifyMic(slot, {channels: Number(width.value)});
        row.append(choice, width);
      } else {
        row.append(item('span', '原厂播放声 · 固定立体声', 'pair'));
      }
      const swapped = cfg ? cfg.swap : data.settings.speakerSwap;
      const swap = action(swapped ? '已交换' : '交换左右', () =>
        cfg ? modifyMic(slot, {swap: !swapped}) : update({speakerSwap: !swapped}));
      swap.disabled = locked || route.width !== 2;
      swap.setAttribute('aria-pressed', String(swapped));
      row.append(swap);
      if (cfg) {
        const move = action('上移', () => {
          const mics = [...state.settings.mics];
          [mics[i - 2], mics[i - 1]] = [mics[i - 1], mics[i - 2]];
          return update({mics});
        });
        move.disabled = locked || i === 1;
        const button = action(info.mine ? '停用' : info.armed ? '已占用' :
          info.reserved && !info.canJoin ? '已保留' : '接入本页', () => toggleMic(slot), 'arm');
        button.id = 'arm-' + slot;
        button.disabled = !info.mine && !info.canJoin;
        row.append(move, button);
      }
      const facts = item('span', '', 'facts');
      facts.id = 'facts-' + slot;
      row.append(facts);
      $('routes').append(row);
    }
  }
  for (const route of sources) {
    const info = data.inputs[route.id];
    const hint = info.online ? '有输入' : info.armed ? '已待命' :
      info.reserved ? '断开，保留原位' : locked ? '等待输入' : '未接入';
    const facts = route.id === 'speaker' ?
      (info.actual ? '解码 ' + info.actual + ' 声道' : '等待播放声') +
        (info.conversion ? ' · ' + conversion[info.conversion] : '') :
      channelFacts(info, route.width);
    $('facts-' + route.id).textContent = hint + ' · ' + facts;
    for (const channel of route.channels) {
      const index = channel.endsWith('.R') ? 1 : 0;
      const level = route.width === 1 ? Math.max(0, ...info.levels) :
        (info.levels[index] ?? info.levels[0] ?? 0);
      const db = level ? Math.round(20 * Math.log10(level / 100)) : -Infinity;
      $('level-' + channel).value = Math.max(0, (60 + db) / 0.6);
      $('db-' + channel).textContent = (level ? db : '−∞') + ' dB';
    }
  }
}

function rateLabel(rate) {
  return (rate / 1000) + ' kHz';
}

function describeEncoding(file) {
  if (!file.encoder) return '';
  const options = file.codecOptions;
  const parts = [file.encoder, file.sampleFormat, rateLabel(file.sampleRateHz)];
  if (options.aac_coder) parts.push('LC ' + options.aac_coder);
  if (file.bitRate) parts.push(file.bitRate / 1000 + ' kbps');
  else parts.push(options.compression_level ?
    '无损 · 等级 ' + options.compression_level : '无损');
  if (file.decodedSampleRateHz !== file.sampleRateHz) {
    parts.push('解码 ' + rateLabel(file.decodedSampleRateHz));
  }
  return parts.join(' · ');
}

function showRates(data) {
  const cfg = data.settings;
  const {captureRateHz, sampleRateHz, resampling} = data.plan;
  const formats = [cfg.format, cfg.secondary].filter(Boolean);
  const el = $('sampleRateHz');
  const rates = [...new Set(Object.values(data.formatRates).flat())]
    .sort((a, b) => a - b);
  if (cfg.sampleRateHz && !rates.includes(cfg.sampleRateHz)) rates.push(cfg.sampleRateHz);
  const key = rates.join(',');
  if (el.dataset.key !== key) {
    el.options.length = 1;
    for (const hz of rates) el.add(new Option(rateLabel(hz), String(hz)));
    el.dataset.key = key;
  }
  for (const option of el.options) {
    const hz = Number(option.value) || captureRateHz;
    option.disabled = formats.some((fmt) => !data.formatRates[fmt]?.includes(hz));
  }
  const conflicts = data.formats.filter((fmt) => !data.formatRates[fmt].includes(sampleRateHz));
  $('rateInfo').textContent = '采集 ' + rateLabel(captureRateHz) +
    ' → 输出 ' + rateLabel(sampleRateHz) + (resampling ? ' · 重采样' : ' · 同频直通') +
    (!data.id && conflicts.length ?
      '。如需 ' + conflicts.map((fmt) => formatNames[fmt]).join('、') + '，请更换采样率。' : '');
}

function showPlan(data) {
  const cfg = data.settings;
  const active = Boolean(data.id);
  const plan = data.plan;
  const valid = !plan.unavailable.length && plan.outputs.length > 0;
  window.storageView.show(data.storage);
  $('space').textContent = '可录 ' + size(data.storage.writableBytes);
  $('record').textContent = active ? '停止并保存' : '开始录音';
  $('record').classList.toggle('stop', active);
  $('record').disabled = active ? data.phase === 'saving' :
    data.mcp !== 'ready' || !valid || !data.spaceReady;
  const first = cfg.mics[0].id;
  const entry = data.inputs[first];
  $('microphone').textContent = (entry.mine ? '停用' : '启用') + labelFor(first);
  $('microphone').disabled = !entry.mine && !entry.canJoin;
  const mics = cfg.mics.map(({id}) => data.inputs[id]);
  $('micNote').textContent = active ?
    '麦克风输入 ' + mics.filter((m) => m.online).length + ' / ' + mics.length +
    ' · 空位将保留静音' : mics.some((m) => m.armed) ? '麦克风已待命，请保持接入页面打开' :
    '可直接录制被控端，或在下方接入麦克风';
  $('liveError').hidden = !data.failedFormats.length;
  $('liveError').textContent = data.failedFormats.map((fmt) => formatNames[fmt]).join('、') +
    ' 编码失败，其他格式继续录制';
  showRates(data);
  for (const name of ['format','secondary','minutes','micCount','sampleRateHz']) {
    const el = $(name);
    if (!saving || active) el.value = name === 'micCount' ? cfg.mics.length : cfg[name];
    el.disabled = active;
  }
  for (const name of ['format','secondary']) {
    const other = name === 'format' ? cfg.secondary : cfg.format;
    for (const option of $(name).options) {
      option.disabled = Boolean(option.value) &&
        (option.value === other ||
          !data.formatRates[option.value]?.includes(plan.sampleRateHz));
    }
  }
  document.querySelectorAll('[data-mode]').forEach((el) => {
    el.disabled = active;
    el.setAttribute('aria-pressed', String(el.dataset.mode === cfg.mode));
  });
  const tips = {mix: '将麦克风混入被控端左右声道', stereo: '各音源保持独立，不支持的布局自动拆分',
    dual: '被控端保留立体声，每只麦克风单独保存'};
  $('settingNote').textContent = data.ratePending ? '正在检查编码器和声道布局…' :
    !valid ? '当前组合不可用，请更换采样率或格式' :
    data.storage.unknown ? '无法核实存储用量' :
    !data.spaceReady ? (data.storage.productLow ? errors.quota : errors.space) : tips[cfg.mode];
  $('estimate').textContent = valid ? '每小时约 ' + size(plan.bytesPerHour) +
    ' · 约可录 ' + Math.floor(data.secondsLeft / 60) + ' 分钟' +
    (plan.estimated ? '（压缩格式按 PCM 估算）' : '') :
    data.ratePending ? '等待自检' : '请检查格式';
  const key = JSON.stringify(plan);
  if (key !== previewKey) {
    previewKey = key;
    $('previewTitle').textContent = plan.channelCount + ' 个输入声道 · 每段 ' + plan.outputs.length + ' 份文件';
    $('preview').replaceChildren();
    for (const file of plan.outputs) {
      const line = item('div', '', 'mapping');
      line.append(item('code', file.leaf), item('span', file.channels.map(labelFor).join('   /   ')));
      line.append(item('small', describeEncoding(file)));
      $('preview').append(line);
    }
  }
  routeRows(data);
  linkSources(data);
}

function initSettingsUi() {
  if (settingsDrawer) return;
  alertBanner = window.uiShell.createAlertBanner(() => settingsDrawer.open('storage'));
  $('alertHost').replaceChildren(alertBanner.el);

  settingsDrawer = window.uiShell.createSettingsDrawer({
    appName: 'Voice Record',
    onTabChange(group) {
      if (group === 'startup') window.storageView.refreshChecks();
    },
    onQuit: async () => {
      if (!state) return;
      const taskDesc = state.id
        ? (state.temporaryBackground ? '正在进行倒计时/定时录制（将保存已有音频并记为用户取消）' : '正在录音（将排空并封存当前录音）')
        : '当前空闲';
      await window.uiShell.confirm({
        title: '确认完全退出 Voice Record',
        summary: '跳过后台常驻与 30 秒等待，立即完成封存并结束本次服务。',
        impacts: [
          '当前任务：' + taskDesc,
          '在线网页数量：' + (state.webClients ?? 1) + ' 个',
          '未来预约、开机自启、后台偏好、配置与历史录音均保留。',
        ],
        confirmText: '确认完全退出',
        danger: true,
        onConfirm: async () => {
          await api('quit', {
            confirm: true,
            serviceInstance: state.serviceInstance,
          });
          handleStopped();
        },
      });
    },
  });

  runtimeSection = window.uiShell.createRuntimeSection({
    exitRuleText: '关闭后台运行后，无触屏且最后网页离开 30 秒后自动停服。倒计时与已触发预约会临时保活至封存结束。',
    onToggle(field, enabled, cfg) {
      if (!state) return;
      window.uiShell.confirm({
        ...cfg,
        confirmText: '确认修改',
        onConfirm: async () => {
          paint(await api('runtime', {
            field,
            enabled,
            runRevision: state.runRevision,
          }));
          message('运行设置已更新');
        },
      });
    },
  });
  settingsDrawer.panels.runtime.append(runtimeSection.el);

  webInfoEl = item('div', '', 'ui-kv-list');
  webPortHost = document.createElement('div');
  const webCard = item('div', '', 'ui-drawer-card');
  webCard.append(item('h3', '访问信息'), webInfoEl);
  settingsDrawer.panels.web.append(webCard, webPortHost);

  storageHost = document.createElement('div');
  settingsDrawer.panels.storage.append(storageHost);

  startupHost = document.createElement('div');
  settingsDrawer.panels.startup.append(startupHost);

  const jumpBtn = (text, targetId, openDetails = false) => {
    const b = item('button', text);
    b.type = 'button';
    b.onclick = () => {
      settingsDrawer.close();
      const target = $(targetId);
      if (openDetails && target) target.open = true;
      target?.scrollIntoView({behavior: 'smooth', block: 'start'});
    };
    return b;
  };
  const featCard = item('div', '', 'ui-drawer-card');
  const featBtns = item('div', '', 'ui-btn-row');
  featBtns.append(
    jumpBtn('录音参数与格式', 'recordingSettingsCard'),
    jumpBtn('输入与声道', 'sourcesCard'),
    jumpBtn('录制计划', 'calendar', true),
  );
  featCard.append(
    item('h3', '专属功能直达'),
    item('p', '与录音台共用同一份配置，录制期间参数自动锁定。'),
    featBtns,
  );
  settingsDrawer.panels.features.append(featCard);

  const maintCard = item('div', '', 'ui-drawer-card');
  const maintBtns = item('div', '', 'ui-btn-row');
  maintBtns.append(action('刷新录音库', async () => {
    settingsDrawer.close();
    await load();
    message('已刷新录音文件列表');
  }));
  maintCard.append(
    item('h3', '诊断与卸载'),
    item('p', '卸载应用须在设备触屏「设置 → 应用维护」确认，卸载过程保留已有录音。'),
    maintBtns,
  );
  settingsDrawer.panels.maintenance.append(maintCard);

  window.storageView.configure({
    app: 'voice',
    storageContainer: storageHost,
    checksContainer: startupHost,
    onAlert: (messages, critical) => alertBanner.update(messages, critical),
  });
  $('settingsBtn').onclick = () => settingsDrawer.open();
}

function handleStopped(detail = '') {
  if (quitted) return;
  quitted = true;
  clearTimeout(retry);
  clearInterval(sessionInterval);
  window.waitForLogin(false);
  window.storageView.stop();
  for (const slot of inputs.keys()) release(slot);
  if (live) live.onclose = null;
  live?.close();
  live = null;
  settingsDrawer?.close();
  if ($('dialog').open) $('dialog').close('cancel');
  $('settingsBtn').hidden = true;
  $('studio').hidden = true;
  $('login').hidden = true;
  $('connection').textContent = '已完全退出';
  $('connection').classList.remove('ready');
  window.uiShell.showStopped('Voice Record', detail);
}

const updateCalendar = window.recordCalendar(data => api('schedule',data),
    async () => paint(await api('status')));
function paint(data) {
  initSettingsUi();
  window.webPortEditor(data.webAccess, api, webPortHost);
  updateCalendar(data);
  $('scheduleNotice').textContent = data.unreadFailures ? '' : data.scheduleNotice || '';
  $('recordSeconds').disabled = !!data.id;
  const previous = state;
  state = data;
  runtimeSection?.update(data);
  if (webInfoEl) {
    const fp = data.fingerprint || '—';
    const row1 = item('div', '', 'ui-kv-row');
    row1.append(item('span', '当前地址'), item('code', location.origin + '/'));
    const row2 = item('div', '', 'ui-kv-row');
    row2.append(item('span', '证书指纹'), item('code', fp.length > 24 ? fp.slice(0, 16) + '…' + fp.slice(-8) : fp));
    webInfoEl.replaceChildren(row1, row2);
  }
  $('runtimeHint').hidden = data.backgroundEnabled || data.temporaryBackground;
  const active = Boolean(data.id);
  const mcp = states[data.mcp] || states.offline;
  $('connection').textContent = 'MCP ' + mcp[0];
  $('connection').classList.toggle('ready', data.mcp === 'ready');
  $('banner').hidden = data.mcp === 'ready';
  $('problem').textContent = 'MCP ' + mcp[0];
  $('tip').textContent = mcp[1];
  $('resolve').hidden = !mcp[2];
  $('resolve').textContent = mcp[2] || '';
  $('elapsed').textContent = duration(data.ticks);
  $('phase').textContent = phases[data.phase] + (data.remaining ? ' · 剩余 ' + duration(data.remaining*50) : '');
  $('phase').classList.toggle('active', active);
  showPlan(data);
  if (data.error && data.error !== previous?.error) message(errors[data.error] || data.error);
  if (revision !== data.revision) {
    revision = data.revision;
    load().catch((err) => message(err.message));
  }
}

function item(tag, text, css = '') {
  const el = document.createElement(tag);
  el.className = css;
  el.textContent = text;
  return el;
}

function action(text, callback, css) {
  const btn = item('button', text, css);
  btn.onclick = () => run(callback);
  return btn;
}

function download(id, name) {
  const a = item('a', name ? '下载' : '整组下载', name ? '' : 'button');
  a.href = '/download/' + id + (name ? '/' + name : '');
  a.download = '';
  return a;
}

async function expand(id, details, cursor = 0) {
  if (!details.hidden && !cursor) {
    details.hidden = true;
    return;
  }
  const record = await api('detail?id=' + id + '&cursor=' + cursor);
  details.replaceChildren();
  if (record.pendingFragments) details.append(item('p',
    record.pendingFragments + ' 份未能解码的片段保留待处理', 'danger'));
  for (const file of record.files) {
    if (file.recovered) details.append(item('p',
      '恢复片段，尾部可能缺失 · ' + file.decodedSamples + ' 个采样', 'danger'));
    const line = item('div', '', 'file');
    line.append(item('span', file.name), item('span', size(file.bytes)), download(id, file.name));
    details.append(line);
    if (file.channels) {
      details.append(item('p', formatNames[file.format] + ' · ' + file.channels.map(labelFor).join(' / ')));
      if (file.encoder) details.append(item('p', describeEncoding(file)));
    }
  }
  if (!record.files.length) details.append(item('p', '没有可下载的完整片段'));
  for (const problem of record.errors || []) {
    details.append(item('p', formatNames[problem.format] + ' 编码异常 · ' +
      (problem.from / 50).toFixed(2) + ' – ' + ((problem.to ?? record.ticks) / 50).toFixed(2) + ' 秒', 'danger'));
  }
  for (const span of record.inputs || []) {
    details.append(item('p', labelFor(span.channel) + ' · 输入 ' + span.actual +
      ' 声道 → 录制 ' + span.stored + ' 声道 ' + (conversion[span.conversion] || '') +
      ' · ' + (span.from / 50).toFixed(2) + ' – ' + (span.to / 50).toFixed(2) + ' 秒'));
  }
  for (const gap of record.gaps) {
    const label = labelFor(gap.channel);
    details.append(item('p', label + '缺失 · ' + (gap.from / 50).toFixed(2) +
      ' – ' + (gap.to / 50).toFixed(2) + ' 秒'));
  }
  if (cursor) details.append(action('上一页区间', () => {
    details.hidden = true;
    return expand(id, details, cursor - 1);
  }));
  if (record.nextCursor != null) details.append(action('下一页区间',
    () => expand(id, details, record.nextCursor)));
  details.hidden = false;
}

async function load() {
  const info = await api('recordings?page=' + page);
  if (!info.rows.length && page) {
    --page;
    return load();
  }
  $('count').textContent = '· ' + info.total;
  $('rows').replaceChildren();
  if (!info.total) $('rows').append(item('p', '停止录音后，文件会保存在这里。', 'empty'));
  for (const row of info.rows) {
    const entry = item('article', '', 'entry');
    const line = item('div', '', 'row');
    const details = item('div', '', 'details');
    details.hidden = true;
    const about = item('div', '');
    const description = [new Date(row.start * 1000).toLocaleString(), duration(row.ticks),
      [row.options.format, row.options.secondary].filter(Boolean).map((f) => formatNames[f]).join(' + '),
      (row.legacy ? oldModes : modes)[row.options.mode], size(row.size)];
    if (row.failed) description.push('部分编码异常');
    if (row.state === 'interrupted') description.push('异常中断');
    if (row.missing) description.push('有音源缺失');
    about.append(item('b', row.name, 'title'), item('p', description.join(' · '), 'meta'));
    const tools = item('div', '', 'actions');
    tools.append(action('详情', () => expand(row.id, details)));
    if (row.parts) tools.append(download(row.id));
    tools.append(action('重命名', async () => {
      const name = await ask('重命名录音', '名称最多 64 个字符', row.name, '保存');
      if (name) await api('rename', {id: row.id, name});
    }), action('删除', async () => {
      if (await ask('删除整次录音？', row.name + ' 的所有分段都将永久删除。', null, '删除')) {
        await api('delete', {id: row.id, confirm: true});
      }
    }, 'danger'));
    line.append(about, tools);
    entry.append(line, details);
    $('rows').append(entry);
  }
  totalPages = Math.max(1, Math.ceil(info.total / 12));
  $('paging').hidden = totalPages <= 1;
  $('page').textContent = (page + 1) + ' / ' + totalPages;
  $('prev').disabled = $('next').disabled = false;
}

document.addEventListener('visibilitychange', () => send({op:'visibility', visible:!document.hidden}));
function signedOut() {
  if (quitted) return;
  window.waitForLogin(true);
  window.storageView.stop();
  for (const slot of inputs.keys()) release(slot);
  devices = [];
  preferred.clear();
  routeKey = '';
  live?.close();
  settingsDrawer?.close();
  $('settingsBtn').hidden = true;
  $('studio').hidden = true;
  $('login').hidden = false;
  $('connection').textContent = '等待登录';
  $('connection').classList.remove('ready');
  $('rows').replaceChildren();
  $('dialog').close('cancel');
  revision = undefined;
  $('refreshLogin')?.focus();
}

async function connect() {
  clearTimeout(retry);
  if (quitted) return;
  if (live && live.readyState < WebSocket.CLOSING) return;
  try {
    initSettingsUi();
    const {port} = await (await fetch('/access')).json();
    const original = new URL(location.origin);
    original.port = port;
    $('original').href = original.href;
    const initial = await api('status');
    if (quitted) return;
    $('login').hidden = true;
    $('studio').hidden = false;
    $('settingsBtn').hidden = false;
    window.storageView.checks(force => force
      ? api('startupRecheck', {}) : api('startup'));
    window.storageView.start(() => api('storage'), detail => run(async () => {
      const ok = await window.uiShell.confirm({
        title: '清空日志',
        summary: detail,
        confirmText: '确认清空',
        danger: true,
        onConfirm: async () => {
          const result = await api('clearlogs', {confirm: true});
          message(window.storageView.cleared(result));
        },
      });
      return ok;
    }));
    window.waitForLogin(false);
    paint(initial);
    live = new WebSocket('wss://' + location.host + '/live');
    live.onopen = () => {
      send({op: 'hello', proof, visible: !document.hidden});
      for (const mic of inputs.values()) if (mic.facts) claim(mic);
      inventory();
    };
    live.onmessage = (event) => {
      const data = JSON.parse(event.data);
      if (data.type === 'quit' || data.quitPhase === 'draining' || data.quitPhase === 'completed') {
        handleStopped(data.quitDetail || '');
        return;
      }
      if (data.notice) {
        release(data.slot);
        message('麦克风位置已占用或保留给原浏览器');
      } else paint(data);
    };
    live.onclose = (e) => {
      for (const mic of inputs.values()) stopMic(mic);
      if (e.code === 4000 || quitted) {
        handleStopped();
        return;
      }
      $('connection').textContent = '正在重连';
      $('record').disabled = true;
      if (e.code === 4001) signedOut();
      retry = setTimeout(connect, 2000);
    };
  } catch {
    if (quitted) return;
    $('login').hidden = false;
    $('studio').hidden = true;
    $('settingsBtn').hidden = true;
    window.storageView.stop();
    window.waitForLogin(true);
    $('loginNote').textContent = '请确认原厂已开启认证，使用相同设备地址登录。';
    retry = setTimeout(connect, 4000);
  }
}

$('resolve').onclick = () => run(async () => {
  if (!['disabled', 'initialize'].includes(state.mcp)) return api('retry', {});
  let response = await api('enable', {});
  if (response.result === 'challenge') {
    const code = await ask('原厂二次认证', '输入原厂验证码以开启 MCP 服务。', '', '验证并开启');
    if (!code) return;
    response = await api('enable', {code});
  }
  if (response.result !== 'connecting') message('开启失败，请检查原厂授权');
});
$('record').onclick = () => run(async () => {
  if (state.id) return api('stop', {id: state.id});
  if (saving && !await saveQueue) return;
  if (!$('recordSeconds').reportValidity()) return;
  return api('start', {duration: Number($('recordSeconds').value)});
});
$('microphone').onclick = () => run(() => toggleMic(state.settings.mics[0].id));
function update(patch) {
  ++saving;
  const apply = async () => {
    const previous = state.settings;
    const settings = {...previous, ...patch};
    settings.mics = settings.mics.map((m) => m.channels === 2 && state.inputs[m.id]?.actual !== 2 ?
      {...m, channels: 0} : m);
    const result = await api('settings', {settings, previous});
    state.settings = result.settings;
    return true;
  };
  saveQueue = saveQueue.then(apply).catch((err) => {
    routeKey = '';
    message(err.message);
    return false;
  }).finally(() => { --saving; });
  return saveQueue;
}
$('format').onchange = (e) => update({format: e.target.value});
$('secondary').onchange = (e) => update({secondary: e.target.value});
$('micCount').onchange = (e) => countMics(Number(e.target.value));
$('minutes').onchange = (e) => update({minutes: Number(e.target.value)});
$('sampleRateHz').onchange = (e) => update({sampleRateHz: Number(e.target.value)});
document.querySelectorAll('[data-mode]').forEach((el) => {
  el.onclick = () => update({mode: el.dataset.mode});
});
$('prev').onclick = () => run(() => {
  page = window.uiShell.wrapPage(page, totalPages, -1);
  return load();
});
$('next').onclick = () => run(() => {
  page = window.uiShell.wrapPage(page, totalPages, 1);
  return load();
});
$('refresh').onclick = () => run(load);
$('refreshLogin').onclick = connect;
window.addEventListener('focus', () => { if (!quitted && !$('login').hidden) connect(); });
window.addEventListener('pagehide', () => {
  for (const slot of inputs.keys()) release(slot);
  live?.close();
});
navigator.mediaDevices?.addEventListener('devicechange', inventory);
// A WebSocket upgrade carries only the cookies present at the handshake.
// Recheck with the browser's current cookies after logout in the OEM tab.
sessionInterval = setInterval(async () => {
  if (!quitted && !$('studio').hidden) {
    try { await api('session'); } catch { live?.close(); }
  }
}, 5000);
connect();
