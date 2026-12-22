'use strict';

let draft = [], undo = [], selected = new Set(), revision = 0;
const mode = () => $('#event-mode').value;
const message = text => { $('#event-message').textContent = text; };
const dirty = () => JSON.stringify(draft) !== JSON.stringify(state.event.rows);
const pct = p => p > 0 && p < .000001 ? '<0.0001%' :
  p < 1 && p > .999999 ? '>99.9999%' : (p * 100).toFixed(4).replace(/\.?0+$/, '') + '%';
const options = name => state.event.prizes.map(n =>
  `<option ${n === name ? 'selected' : ''}>${esc(n)}</option>`).join('');

function switchPage(event) {
  if (!state || busy || loading || event === !$('#event-page').hidden) return;
  if (!event && !allowLeaveEvent()) return;
  $('#event-page').hidden = !event;
  $('#normal-page').hidden = $('#sync-btn').hidden = $('.footer').hidden = event;
  $('#normal-tab').setAttribute('aria-pressed', String(!event));
  $('#event-tab').setAttribute('aria-pressed', String(event));
  if (event) drawEvent();
  else renderEventPage();
}

function allowLeaveEvent() {
  return $('#event-page').hidden || !dirty() || confirm('有未保存的活动记录，确定放弃这些修改？');
}

function renderEventPage() {
  const e = state.event;
  draft = e.rows;
  undo = [];
  selected.clear();
  $('#event-mode').value = 'history';
  $('#event-title').textContent = e.title;
  $('#target-prize').innerHTML = options(e.limited.find(n => !draft.some(r => r.name === n)) || e.limited[0]);
  message('');
  if (!$('#event-page').hidden) drawEvent();
}

function updateDraft(rows, hint = '') {
  undo.push(draft);
  draft = rows;
  message(hint);
  drawEvent();
}

function drawEvent() {
  const trial = mode() !== 'history';
  const e = state.event;
  $('#event-status').textContent = (Date.now() < Date.parse(e.end) ? '进行中' : '已结束') +
    (trial ? ' · 试算' : dirty() ? ' · 待确认' : ' · 本地记录');
  $('#event-drop').disabled = trial;
  $('#event-hint').textContent = trial ? '点选较少的一组，试算不影响档案。' :
    '从第一抽开始按顺序点选奖品，时间可留空。多张截图请按先后顺序导入。';
  $('#draw-title').textContent = trial ? '快速试算' : dirty() ? '核对抽取记录' : '抽取记录';
  $('#event-actions').hidden = trial;
  $('#undo-event').disabled = !undo.length;
  $('#save-event').disabled = !dirty() || draft.some(r => !r.name);
  $('#event-rows').innerHTML = trial ? '<p>只根据奖品集合计算，不生成抽取顺序或时间。</p>' :
    draft.map((r, i) => `<div class="event-row" data-i="${i}">
      <span>${i+1}</span>
      <select aria-label="第${i+1}抽奖品">${r.name ? '' : '<option value="">请核对奖品</option>'}${options(r.name)}</select>
      <input type="text" aria-label="第${i+1}抽时间" placeholder="时间可留空" value="${esc(r.time)}">
      <button title="上移" ${i ? '' : 'disabled'}>↑</button>
      <button title="下移" ${i+1 === draft.length ? 'disabled' : ''}>↓</button>
      <button title="移除">×</button></div>`).join('') ||
    '<p class="muted">还没有记录。粘贴游戏截图，或从上方点选第一件奖品。</p>';
  analyzeEvent();
}

function renderPrizes(owned, odds) {
  const trial = mode() !== 'history';
  const e = state.event;
  $('#prizes').innerHTML = e.prizes.map((name,i) => {
    const got = owned.includes(name);
    const limited = e.limited.includes(name);
    const active = trial ? selected.has(name) : got;
    const text = got ? '已获得' : odds ? pct(odds[name]) : '—';
    return `<button data-prize="${i}" class="${limited ? 'rare' : ''} ${active ? 'marked' : ''}"
      ${!trial && (got || (!owned.length && limited)) ? 'disabled' : ''}>
      <span>${active ? '✓' : limited ? '✦' : '◇'}　${esc(name)}</span><b>${text}</b></button>`;
  }).join('');
}

async function analyzeEvent() {
  const id = ++revision;
  const e = state.event;
  const target = $('#target-prize').value;
  const trial = mode() !== 'history';
  const owned = trial ? e.prizes.filter(n => selected.has(n) === (mode() === 'owned')) : draft.map(r => r.name);
  renderPrizes(owned);
  $('#forecast').textContent = '';
  $('#event-totals').textContent = '';
  const r = await postJson('/api/event/analyze', {owned, target});
  if (id !== revision) return;
  if (!r.ok || (!trial && e.limited.includes(owned[0]))) {
    $('#forecast').textContent = r.error || '首抽不能获得限定奖励，请调整顺序。';
    return;
  }
  renderPrizes(owned, r.next);
  const n = owned.length;
  $('#event-totals').innerHTML = [['当前进度', n + ' / ' + e.costs.length], ['已用钥匙', r.spent],
    ['下一抽', e.costs[n] ?? '已清空'], ['清池还需', r.clear]].map(([label,v]) =>
      `<div>${label}<strong>${v}</strong></div>`).join('');
  let html = owned.includes(target) ? `<p>${esc(target)} 已获得，无需继续抽取该目标。</p>` :
    `<p>预计还需 <b>${r.expectedDraws.toFixed(2)}</b> 抽，平均消耗 <b>${r.expectedKeys.toFixed(2)}</b> 枚钥匙，最多 ${r.clear} 枚。</p>
     <small class="muted">从当前奖池出发，未来各抽内获得目标的累计概率</small>
     ${r.cumulative.map((p,i) => `<div class="chance"><span>${i+1} 抽内</span><div class="bar"><div style="width:${100*p}%"></div></div><span>${pct(p)}</span></div>`).join('')}`;
  if (!trial) for (const name of e.limited) {
    const i = owned.indexOf(name);
    if (i < 0) continue;
    const cost = e.costs.slice(0,i+1).reduce((a,b) => a+b,0);
    html += `<p class="won"><b>${esc(name)}</b> · 第 ${i+1} 抽获得，累计 ${cost} 枚钥匙<br>
      从首抽起，${i+1} 抽内获得的理论概率为 ${pct(r.initial[name][i])}。</p>`;
  }
  $('#forecast').innerHTML = html;
}

$('#normal-tab').onclick = () => switchPage(false);
$('#event-tab').onclick = () => switchPage(true);
$('#target-prize').onchange = analyzeEvent;
$('#event-mode').onchange = () => { selected.clear(); message(''); drawEvent(); };
$('#prizes').onclick = ev => {
  const card = ev.target.closest('button');
  if (!card || card.disabled) return;
  const name = state.event.prizes[card.dataset.prize];
  if (mode() === 'history') return updateDraft([...draft, {name, time:''}]);
  if (selected.has(name)) selected.delete(name);
  else selected.add(name);
  drawEvent();
};
$('#undo-event').onclick = () => { draft = undo.pop(); message(''); drawEvent(); };
// Keep the focused time input in place while editing.
$('#event-rows').oninput = ev => {
  const el = ev.target;
  const i = Number(el.parentElement.dataset.i);
  const rows = draft.slice();
  const field = el.tagName === 'SELECT' ? 'name' : 'time';
  rows[i] = {...rows[i], [field]:el.value.trim()};
  if (field === 'time') {
    if (!el.dataset.editing) undo.push(draft);
    el.dataset.editing = '1';
    draft = rows;
    $('#undo-event').disabled = false;
    $('#save-event').disabled = !dirty() || rows.some(r => !r.name);
    message(dirty() ? '时间已修改，请确认保存。' : '');
  } else updateDraft(rows);
};
$('#event-rows').onchange = ev => { delete ev.target.dataset.editing; };
$('#event-rows').onclick = ev => {
  const btn = ev.target;
  if (btn.tagName !== 'BUTTON') return;
  const i = Number(btn.parentElement.dataset.i);
  const rows = draft.slice();
  if (btn.title === '移除') rows.splice(i,1);
  else {
    const j = btn.title === '上移' ? i-1 : i+1;
    [rows[i],rows[j]] = [rows[j],rows[i]];
  }
  updateDraft(rows);
};
$('#save-event').onclick = async () => {
  let accountId = state.activeAccountId;
  const displayName = accountId ? '' : prompt('为活动记录新建档案，请输入名称', '我的档案')?.trim();
  if (!accountId && !displayName) return;
  if (state.event.rows.some(r => !draft.some(d => d.name === r.name)) &&
      !confirm('保存会移除已记录的奖品，确认修改？')) return;
  busy = true;
  lockActions();
  try {
    if (!accountId) {
      const created = await postJson('/api/accounts', {displayName});
      if (!created.ok) return message(created.error);
      accountId = created.accountId;
      const pending = draft;
      await loadState(accountId);
      updateDraft(pending);
    }
    const res = await postJson('/api/event/save', {accountId, rows:draft, previous:state.event.rows});
    if (!res.ok) return message(res.error);
    await loadState(state.activeAccountId);
    message(state.backupWarning || '活动记录已保存');
  } catch { message('请刷新后核对保存结果。'); }
  finally { busy = false; lockActions(); }
};

function mergeScreenshot(rows, incoming) {
  // Shared prizes anchor the relative order. A reversed overlap cannot locate new draws.
  const anchors = incoming.filter(r => r.name).map(r => rows.findIndex(old => old.name === r.name))
    .filter(i => i >= 0);
  if (anchors.some((value, i) => i && value < anchors[i-1])) {
    return {merged: rows, orderConflict: true};
  }
  const merged = rows.slice();
  let duplicates = 0, conflicts = 0;
  for (const [i, row] of incoming.entries()) {
    const index = row.name ? merged.findIndex(r => r.name === row.name) : -1;
    if (index >= 0) {
      const old = merged[index];
      if (!old.time && row.time) merged[index] = row;
      else if (old.time && row.time && old.time !== row.time) conflicts++;
      else duplicates++;
      continue;
    }
    // Preserve existing order, inserting before the next shared prize or later time.
    const ahead = incoming.slice(i+1).map(r => r.name).filter(Boolean);
    const before = merged.findIndex(r => ahead.includes(r.name) || (row.time && r.time > row.time));
    merged.splice(before < 0 ? merged.length : before, 0, row);
  }
  return {merged, duplicates, conflicts};
}

async function readScreenshot(file) {
  if (!file || busy || loading || $('#event-page').hidden || mode() !== 'history') return;
  busy = true;
  lockActions();
  message('正在本机识别…');
  try {
    const image = await createImageBitmap(file);
    const {width:w,height:h} = image;
    const full = Math.abs(w/h - 16/9) < .04;
    const [x,y,width,height] = full ? [.296*w,.423*h,.408*w,.37*h].map(Math.round) : [0,0,w,h];
    const canvas = document.createElement('canvas');
    const scale = Math.min(1567/width, 2000/height);
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(height * scale);
    canvas.getContext('2d').drawImage(image,x,y,width,height,0,0,canvas.width,canvas.height);
    image.close();
    const result = await postJson('/api/event/ocr', {image:canvas.toDataURL().split(',')[1]});
    if (!result.ok) return message(result.error);
    const {merged, duplicates, conflicts, orderConflict} = mergeScreenshot(draft, result.rows);
    if (orderConflict) return message('截图中的奖品顺序与已有记录不符，未合并。请核对后手动补录。');
    const note = `识别 ${result.rows.length} 行，重复 ${duplicates} 行。` +
      (conflicts ? `${conflicts} 行时间冲突，保留原时间。` : '') +
      (merged.some(r => !r.name || !r.time) ? '请核对空缺项。' : '请核对顺序和时间。');
    if (JSON.stringify(merged) === JSON.stringify(draft)) message(note);
    else updateDraft(merged,note);
  } catch { message('图片读取失败，请使用 PNG 或 JPG。'); }
  finally { busy = false; lockActions(); }
}
$('#event-drop').onclick = () => $('#event-file').click();
$('#event-file').onchange = ev => { readScreenshot(ev.target.files[0]); ev.target.value = ''; };
document.addEventListener('paste', ev => {
  if (ev.clipboardData.files.length) readScreenshot(ev.clipboardData.files[0]);
});
$('#event-page').ondragover = ev => ev.preventDefault();
$('#event-page').ondrop = ev => { ev.preventDefault(); readScreenshot(ev.dataTransfer.files[0]); };
