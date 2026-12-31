'use strict';

/* 白银账簿 — 前端（原生 JS，无外部依赖） */

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (ch) => (
  { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]
));
const fmt = (n) => (n === null || n === undefined ? '—' : Number(n).toLocaleString('zh-CN', {maximumFractionDigits:4}));

function pct(p) {
  if (p > 0 && p < .000001) return '<0.0001%';
  if (p < 1 && p > .999999) return '>99.9999%';
  return fmt(Number((p * 100).toFixed(p > 0 && (p < .01 || p > .99) ? 4 : 2))) + '%';
}

let state = null;
let busy = false;
let loading = false;
let requestNo = 0;
let filterPool = '';
let filterSearch = '';
const PAGE_SIZE = 200;
let recordPage = 1;
let noticeTimer = null;

// --------------------------------------------------------------------------- utils

function showNotice(text, kind = 'info', autoHide = 0) {
  const el = $('#notice');
  if (!text) { el.hidden = true; el.textContent = ''; return; }
  el.hidden = false;
  el.className = 'notice ' + (kind === 'info' ? '' : kind);
  el.textContent = text;
  if (noticeTimer) { clearTimeout(noticeTimer); noticeTimer = null; }
  if (autoHide > 0) noticeTimer = setTimeout(() => { el.hidden = true; }, autoHide);
}

function toast(text) {
  const el = $('#toast');
  el.textContent = text;
  el.hidden = false;
  clearTimeout(el._timer);
  el._timer = setTimeout(() => { el.hidden = true; }, 2400);
}

async function postJson(url, body) {
  let res;
  try {
    res = await fetch(url, {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Write-Token': state.writeToken }, body: JSON.stringify(body || {}),
    });
  } catch (e) {
    return { ok: false, error: '账簿连接已断开，请重新打开白银账簿。' };
  }
  let data;
  try { data = await res.json(); } catch (e) { return { ok: false, error: '无法读取结果，请刷新后重试。' }; }
  return data;
}

function nowText() {
  return new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 19).replace('T', ' ');
}

// --------------------------------------------------------------------------- data loading

function lockActions() {
  const locked = loading || busy || !state;
  $('#account-select').disabled = locked || !state?.accounts.length;
  $('#sync-btn').disabled = locked;
  $('#exit-btn').disabled = locked;
  $('#refresh-btn').disabled = loading || busy;
  $('#event-page').inert = locked;
  $('#settings').inert = locked;
  $('#data-block').inert = locked;
  $('#records-block').inert = locked;
}

async function loadState(accountId) {
  const seq = ++requestNo;
  loading = true;
  lockActions();
  try {
    const q = accountId ? '?accountId=' + encodeURIComponent(accountId) : '';
    const res = await fetch('/api/state' + q);
    if (!res.ok) {
      if (!state && accountId && res.status === 404) return await loadState(null);
      throw new Error('无法打开档案，请刷新后重试。');
    }
    const next = await res.json();
    if (seq !== requestNo) return false;
    if (accountId && next.activeAccountId !== accountId) throw new Error('档案已变更，请刷新页面');
    if (state?.activeAccountId !== next.activeAccountId) {
      filterPool = ''; filterSearch = ''; recordPage = 1;
      $('#record-search').value = '';
      for (const id of filters) $('#' + id).value = '';
      $('#more-five').setAttribute('aria-expanded', 'false');
      $('#more-five').textContent = '展开五星历史';
      $('#manual-form').reset();
    }
    state = next;
    try { localStorage.setItem('spe_active_account', String(state.activeAccountId || '')); } catch {}
    render();
    return true;
  } finally {
    if (seq === requestNo) {
      loading = false;
      $('#account-select').value = String(state?.activeAccountId || '');
      lockActions();
    }
  }
}

// --------------------------------------------------------------------------- rendering

const compactAccounts = matchMedia('(max-width: 1100px)');
function updateAccountLabels() {
  const select = $('#account-select');
  for (const option of select.options) {
    option.label = compactAccounts.matches ? option.dataset.name || option.text : option.text;
  }
  select.title = select.selectedOptions[0]?.text || '';
}

function render() {
  if (!state) return;
  if (typeof applyDisplay === 'function') applyDisplay(state.display);
  const accounts = state.accounts || [];
  const select = $('#account-select');
  select.innerHTML = accounts.length
    ? accounts.map((a) => `<option value="${a.id}" data-name="${esc(a.displayName)}">${esc(a.displayName)} · 破幕 ${a.pulls} 抽</option>`).join('')
    : '<option value="">尚未创建档案</option>';
  select.disabled = accounts.length === 0;
  if (state.activeAccountId !== null && state.activeAccountId !== undefined) {
    select.value = String(state.activeAccountId);
  }

  updateAccountLabels();
  const hasAccount = state.activeAccountId !== null && state.activeAccountId !== undefined;
  $('#empty-state').hidden = hasAccount;
  $('#dashboard').hidden = !hasAccount;

  if (typeof renderEventPage === 'function') renderEventPage();
  renderBackups();
  renderManualPools();
  updateUp();
  renderAccountButtons();
  setExportsEnabled(hasAccount);

  if (hasAccount) {
    renderHero();
    renderPools();
    renderFiveStars();
    renderDataLinks();
  }
  renderPoolFilter();
  if (!$('#records-block').hidden) renderRecords();
}

function renderAccountButtons() {
  const has = state.activeAccountId !== null && state.activeAccountId !== undefined;
  $('#rename-account-btn').disabled = !has;
  $('#delete-account-btn').disabled = !has;
}

function setExportsEnabled(enabled) {
  $('#export-spgf').disabled = !enabled;
  for (const sel of ['#export-json', '#export-csv']) {
    const a = $(sel);
    if (!a) continue;
    if (enabled) a.removeAttribute('aria-disabled');
    else {
      a.removeAttribute('href');
      a.setAttribute('aria-disabled', 'true');
    }
  }
}

function poolStatus(st) {
  const attempt = state.poolAttempts?.[st.poolId];
  const synced = state.poolSync?.[st.poolId];
  const debut = st.poolId === '4001';
  if (attempt?.error) {
    if (debut) return st.total ? '首演历史未更新，保留已有记录' : '首演历史暂未获取';
    if (st.total) return synced ? '同步失败，保留上次同步结果' : '同步失败，保留本地记录';
    return attempt.error === '本次未读取' ? '本次未读取' : '同步失败';
  }
  if (!attempt && !synced) return st.total ? '仅有本地记录' : '尚未同步';
  if (attempt?.fetched === 0 && st.total) return '本次未返回记录，保留已有历史';
  if (!st.total) return debut ? '暂未返回首演历史' : '暂无记录';
  return '记录已更新';
}

function renderSyncDetails() {
  const pools = state.stats.pools;
  const attempts = state.poolAttempts || {};
  const visible = Object.keys(attempts).length || Object.keys(state.poolSync || {}).length;
  $('#sync-details').hidden = !visible;
  if (!visible) return;
  const missing = pools.some(st => st.poolId !== '4001' &&
    (attempts[st.poolId]?.error || !state.poolSync?.[st.poolId]));
  const debut = attempts['4001'];
  const pending = debut?.error || debut?.fetched === 0;
  const label = missing ? '统计范围不完整，部分常规卡池未更新' :
    pending ? '常规卡池已同步，首演历史未更新' : '同步详情';
  $('#sync-details').className = missing ? 'notice warn' : '';
  $('#sync-summary').textContent = label + (missing || pending ? ' · 查看同步详情' : '');
  $('#sync-list').innerHTML = pools.map(st => {
    const attempt = attempts[st.poolId];
    const note = attempt?.error || (attempt?.fetched ? `读取 ${attempt.fetched} 条` : '');
    return `${esc(st.poolName)} · ${esc(poolStatus(st))}${note ? ' · ' + esc(note) : ''}`;
  }).join('<br>') + (pending ? '<br>首演剧目完成后会从游戏中消失。未取得历史不代表未抽取。' : '');
}

function renderHero() {
  renderSyncDetails();
  const o = state.stats.overall;
  const total = o.total || 0;
  const five = o.counts?.['5'] || 0;
  const four = o.counts?.['4'] || 0;
  const last = state.accounts.find(a => a.id === state.activeAccountId)?.lastSyncAt;
  if (last && $('#sync-summary').textContent === '同步详情') {
    $('#sync-summary').textContent = '上次全池同步　' + last + '　查看详情';
  }
  const metrics = [
    ['破幕总抽数',fmt(total),'全部卡池'],
    ['五星',fmt(five),total ? '占比 ' + pct(five/total) : '—'],
    ['平均五星抽数',fmt(o.avg5),'含未出五星的抽数'],
    ['限时五星 UP 占比',o.limitedUpRate == null ? '—' : fmt(o.limitedUpRate) + '%',
      `UP ${fmt(o.limitedUp || 0)} 次，非 UP ${fmt(o.limitedOff || 0)} 次`],
    ['四星',fmt(four),total ? '占比 ' + pct(four/total) : '—'],
    ['折合晶体',fmt(o.spentCrystals || 0),`每抽 ${state.crystalsPerPull}，含免费抽`],
  ];
  $('#hero').innerHTML = metrics.map(([label,value,note]) =>
    `<div><span>${label}</span><strong>${value}</strong><small>${note}</small></div>`).join('');
}

function renderPools() {
  const grid = $('#pool-grid');
  grid.innerHTML = state.stats.pools.map(st => {
    const status = poolStatus(st);
    const latest = st.fiveStars?.at(-1);
    const complete = st.poolId === '4001' && st.pityStatus === 'debut_limit' &&
      st.total === st.hardPity && !st.historyError && !st.coverage?.hasUnverifiedBoundary;
    const warning = {
      continuity_unknown:'记录未衔接，点此查看', order_unknown:'同秒顺序待核对', up_unknown:'五星 UP 待核对',
      invalid:'保底未重置，请核对记录', debut_limit:'已达首演上限，请核对记录',
    }[st.pityStatus];
    const ratio = Math.min(100, 100 * st.currentPity / st.hardPity);
    let progress = '';
    if (st.total === 0) progress = `<span class="muted">${esc(status)}</span>`;
    else if (complete) progress = '<span class="complete">已完成</span><small>已记录全部 50 抽</small>';
    else if (warning || st.currentPity == null) progress = `<span class="warning">暂无法确定</span><small>${warning || '请核对记录'}</small>`;
    else progress = `<div class="progress-label"><span>${st.basis === 'up' ? 'UP' : '五星'}保底</span>
      <strong>${st.pityStatus === 'lower_bound' ? '至少 ' : ''}${fmt(st.currentPity)} / ${st.hardPity}</strong></div>
      <div class="bar"><i style="width:${ratio}%"></i></div>
      <small>最多再抽 ${fmt(st.remaining)} 次</small>`;
    const notices = [];
    if (st.total && status !== '记录已更新' && state.poolAttempts?.[st.poolId]) notices.push(status);
    if (st.historyError) notices.push('历史保底异常，请核对');
    if (st.coverage?.hasUnverifiedBoundary && st.pityStatus !== 'continuity_unknown') notices.push('部分历史未衔接');
    const details = [`五星 ${st.counts['5']} 次`, `四星 ${st.counts['4']} 次`];
    if (!state.poolSync?.[st.poolId] && !state.poolAttempts?.[st.poolId]) details.push('仅有本地记录');
    if (st.avg5 != null) details.push('平均五星抽数 ' + fmt(st.avg5));
    if (st.rate) details.push(`综合概率 ${pct(st.rate)}，期望 ${fmt(st.expectedAvg)} 抽`);
    if (st.unknownUp) details.push(`另有 ${st.unknownUp} 个五星 UP 待核对`);
    if (st.hasUp) details.push(`UP ${st.upCount} 次，非 UP ${st.offCount} 次`);
    if (st.remainingCrystals != null) details.push(`保底还需至多 ${fmt(st.remainingCrystals)} 晶体`);
    if (state.poolSync?.[st.poolId]) details.push('更新于 ' + state.poolSync[st.poolId]);
    return `<button class="pool-row" data-pool="${esc(st.poolId)}" title="查看该卡池记录">
      <span><b>${esc(st.poolName)}</b><small>${st.total ? fmt(st.total) + ' 抽' : st.kind === 'motive' ? '动机' : '角色'}</small></span>
      <span>${progress}</span>
      <span class="latest">${latest ? `<small>最近五星</small>${esc(latest.name)}${latest.isUp ? ' <em>UP</em>' : ''}` : ''}</span>
      <span class="arrow">›</span>
      ${notices.length ? `<span class="warning">${esc(notices.join('，'))}</span>` : ''}
      ${st.total ? `<small class="more">${esc(details.join('　'))}</small>` : ''}
    </button>`;
  }).join('');
  $$('[data-pool]', grid).forEach(b => b.onclick = () => focusPool(b.dataset.pool));
}

function renderFiveStars() {
  const el = $('#five-stars');
  const all = state.stats.fiveStars;
  const five = $('#more-five').getAttribute('aria-expanded') === 'true' ? all : all.slice(0,5);
  $('#more-five').hidden = state.stats.fiveStars.length <= 5;
  el.innerHTML = five.map(f => {
    const limited = state.stats.pools.find(p => p.poolId === f.poolId)?.hasUp;
    const interval = f.pity == null ? '抽数待核对' : (f.first ? '首个五星' : `距上次五星 ${f.pity} 抽`);
    const count = f.upPity == null ? '' : `，UP 保底 ${f.upPity} 抽${f.isUp ? '' : '（未重置）'}`;
    return `<button class="five-row" data-pool="${esc(f.poolId)}">
      <span class="gem">✦</span>
      <span><b>${esc(f.name)}</b> ${limited ? (f.isUp === null ? '<small>UP 待核对</small>' : f.isUp ? '<em>UP</em>' : '<small>非 UP</small>') : ''}
      <small>${esc(f.poolName)}　${esc(f.date)}</small></span>
      <span class="interval" title="${interval}${count}">第 ${fmt(f.pullNo)} 抽<small>${interval}</small></span>
    </button>`;
  }).join('') || '<p class="muted">还没有五星记录</p>';
  $$('[data-pool]', el).forEach(b => b.onclick = () => focusPool(b.dataset.pool));
}

const filters = ['stars-filter','type-filter','up-filter','source-filter','sort-time'];
function focusPool(poolId, stars = '') {
  filterSearch = $('#record-search').value = '';
  filterPool = $('#record-pool-filter').value = poolId;
  for (const id of filters) $('#' + id).value = '';
  $('#stars-filter').value = stars;
  recordPage = 1;
  if ($('#records-block').hidden && typeof navigate === 'function') navigate('records-block');
  else renderRecords();
}

function renderPoolFilter() {
  const sel = $('#record-pool-filter');
  const defs = state.poolDefs || [];
  sel.innerHTML = '<option value="">全部卡池</option>' + defs.map((d) => `<option value="${esc(d.poolId)}">${esc(d.name)}</option>`).join('');
  if (filterPool && !defs.some((d) => String(d.poolId) === filterPool)) filterPool = '';
  sel.value = filterPool;
}

const sourceText = { official: '游戏同步', import: '导入', manual: '手动' };

function renderRecords() {
  const body = $('#records-body');
  const all = state.records || [];
  const search = filterSearch.trim().toLowerCase();
  const [stars,type,up,source,sort] = filters.map(id => $('#' + id).value);
  const limited = new Set(state.poolDefs.filter(d => d.up).map(d => d.poolId));
  const list = all.filter((r) => {
    if (stars && Number(stars) !== r.rarity || type && type !== r.itemType || source && source !== r.source) return false;
    if (up && (!limited.has(r.poolId) || r.rarity < 4 || r.isUp === null || (up === 'UP') !== Boolean(r.isUp))) return false;
    if (filterPool && r.poolId !== filterPool) return false;
    if (search && !(r.itemName || '').toLowerCase().includes(search)
      && !(r.poolName || '').toLowerCase().includes(search)
      && !(r.itemType || '').toLowerCase().includes(search)) return false;
    return true;
  });
  // Stable sort keeps the original order within each second.
  if (sort === 'asc') list.sort((a,b) => a.pulledAt.localeCompare(b.pulledAt));
  const pages = Math.max(1, Math.ceil(list.length / PAGE_SIZE));
  recordPage = Math.min(Math.max(1, recordPage), pages);
  const start = (recordPage - 1) * PAGE_SIZE;
  const shown = list.slice(start, start + PAGE_SIZE);
  $('#record-count').textContent = list.length === all.length ? `共 ${fmt(all.length)} 条记录` :
    `共 ${fmt(all.length)} 条记录，筛选后 ${fmt(list.length)} 条`;
  if (!shown.length) {
    body.innerHTML = '<tr><td colspan="8" class="muted" style="padding:22px 12px;text-align:center;">没有匹配的记录</td></tr>';
  } else {
    body.innerHTML = shown.map((r, i) => `
      <tr>
        <td class="date">${esc(r.pulledAt)}</td>
        <td>${esc(r.itemType || '—')}</td>
        <td class="rarity-${r.rarity}">${esc(r.itemName)}</td>
        <td class="pool-cell">${esc(r.poolName)}</td>
        <td class="rarity-${r.rarity}">${'★'.repeat(r.rarity || 3)}</td>
        <td>${r.isUp === null ? '待核对' : r.isUp ? '<span class="upmark">UP</span>' : (limited.has(r.poolId) && r.rarity >= 4 ? '非 UP' : '—')}</td>
        <td class="muted">${esc(sourceText[r.source] || r.source || '')}</td>
        <td><button class="del-btn" type="button" data-id="${r.id}" aria-label="删除本页第 ${i + 1} 行的${esc(r.itemName)}" title="删除本页第 ${i + 1} 行">删除</button></td>
      </tr>`).join('');
  }
  $('#pager').hidden = $('#pager-bottom').hidden = pages === 1;
  $('#page-number').max = pages;
  $('#page-number').value = recordPage;
  $('#page-total').textContent = '/ ' + pages + ' 页';
  $('#page-range').textContent = `第 ${fmt(start + 1)}–${fmt(start + shown.length)} 条`;
  $('#prev-page').disabled = $('#prev-bottom').disabled = recordPage === 1;
  $('#next-page').disabled = $('#next-bottom').disabled = recordPage === pages;
}

function turnPage(number) {
  if (Number.isInteger(number) && number > 0) recordPage = number;
  renderRecords();
  $('#records-block').scrollIntoView({block: 'start'});
}

function renderDataLinks() {
  const aid = state.activeAccountId;
  if (aid === null || aid === undefined) return;
  $('#export-json').href = '/api/export?format=json&accountId=' + encodeURIComponent(aid);
  $('#export-csv').href = '/api/export?format=csv&accountId=' + encodeURIComponent(aid);
  if (!$('#manual-time').value) $('#manual-time').value = nowText();
}

function updateUp(event) {
  const def = state?.poolDefs.find(d => d.poolId === $('#manual-pool').value);
  const up = $('#manual-up');
  up.disabled = !def?.up || $('#manual-rarity').value === '3';
  if (up.disabled || event) up.checked = false;
  if (event || !$('#manual-type').value) $('#manual-type').value = ($('#manual-rarity').value === '3' || def?.kind === 'motive') ? '动机' : '角色';
}

function renderManualPools() {
  const sel = $('#manual-pool');
  if (!sel) return;
  $('#known-items').innerHTML = (state.items || []).map(([name, code, stars]) =>
    `<option value="${esc(name)}">${stars} 星${code.startsWith('char_') ? '角色' : '动机'}</option>`).join('');
  const cur = sel.value;
  const defs = state.poolDefs || [];
  sel.innerHTML = defs.map((d) => `<option value="${esc(d.poolId)}">${esc(d.name)}</option>`).join('');
  if (cur && defs.some((d) => String(d.poolId) === cur)) sel.value = cur;
}

// --------------------------------------------------------------------------- actions

async function doSync() {
  if (busy || loading || !state) return;
  if (typeof allowLeaveEvent === 'function' && !allowLeaveEvent()) return;
  busy = true;
  lockActions();
  document.body.classList.add('busy');
  const btn = $('#sync-btn');
  const original = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = '<span class="spin">⟳</span> 同步中…';
  showNotice('正在同步破幕记录，服务繁忙时会自动重试。', 'info', 0);
  try {
    const res = await postJson('/api/sync', {});
    if (res.accountId) await loadState(res.accountId);
    if (res.ok) {
      const added = res.pools.reduce((n, p) => n + p.inserted, 0);
      const conflicts = res.pools.reduce((n, p) => n + p.conflicts, 0);
      const note = conflicts ? `，待核对 ${conflicts} 处` : '';
      showNotice(`已读取 ${res.totalFetched} 条，新增 ${added} 条${note}`, conflicts ? 'warn' : 'ok', 5000);
    } else {
      showNotice(res.error || '同步失败，请稍后再试', 'err');
    }
  } catch (err) {
    showNotice('同步失败：' + (err && err.message ? err.message : err), 'err', 0);
  } finally {
    busy = false;
    lockActions();
    document.body.classList.remove('busy');
    btn.innerHTML = original;
  }
}

async function reload(accountId) {
  try { return await loadState(accountId === undefined ? state?.activeAccountId : accountId); }
  catch (e) { showNotice('读取状态失败：' + e.message, 'err', 0); }
}

async function addManual(ev) {
  ev.preventDefault();
  if (busy || loading || !state?.activeAccountId) { showNotice('请先同步记录或在数据管理中新建档案。', 'warn'); return; }
  const body = {
    accountId: state.activeAccountId,
    poolId: $('#manual-pool').value,
    itemType: $('#manual-type').value,
    itemName: $('#manual-name').value.trim(),
    rarity: Number($('#manual-rarity').value),
    isUp: $('#manual-up').checked,
    pulledAt: $('#manual-time').value.trim(),
  };
  if (!body.itemName) { showNotice('请输入名称', 'warn'); return; }
  if (!/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}(:\d{2})?$/.test(body.pulledAt)) {
    showNotice('时间格式应为 YYYY-MM-DD HH:MM:SS', 'warn'); return;
  }
  if (body.pulledAt.length === 16) body.pulledAt += ':00';
  const res = await postJson('/api/records/add', body);
  if (res.ok) {
    showNotice('已添加 1 条记录', 'ok', 2000);
    $('#manual-up').checked = false;
    $('#manual-name').value = '';
    $('#manual-time').value = nowText();
    await reload();
  } else {
    showNotice('添加失败：' + (res.error || '未知错误'), 'err', 4000);
  }
}

async function deleteRecord(pullId, row) {
  if (busy || loading || !state) return;
  const rec = state.records.find((r) => r.id === pullId);
  if (!rec) return;
  const warning = rec.source === 'official' ? '下次官方同步可能恢复。' : '此操作不可撤销。';
  const details = [
    `确定删除本页第 ${row} 行的「${rec.itemName}」？`,
    `${rec.rarity} 星${rec.itemType || ''} · ${rec.poolName} · ${sourceText[rec.source] || rec.source || '来源未知'}`,
    rec.pulledAt,
    warning,
  ];
  if (!confirm(details.join('\n'))) return;
  const res = await postJson('/api/records/delete', { accountId: state.activeAccountId, id: pullId });
  if (res.ok) { showNotice('已删除 1 条记录', 'ok', 2000); await reload(); }
  else showNotice('删除失败：' + (res.error || '未知错误'), 'err', 4000);
}

function fillItem() {
  const item = state.items?.find(([name]) => name === $('#manual-name').value.trim());
  $('#manual-up').checked = false;
  if (!item) return;
  $('#manual-type').value = item[1].startsWith('char_') ? '角色' : '动机';
  $('#manual-rarity').value = String(item[2]);
  updateUp();
}

async function exportSpgf() {
  const account = state.accounts.find(a => a.id === state.activeAccountId);
  if (!account) return;
  const uid = account.hasUid ? '' : prompt('请填写此档案对应的国服 UID，仅用于本次导出。');
  if (!account.hasUid && !uid?.trim()) return;
  if (!confirm('导出当前国服档案的 SPGF 1.0？文件含 UID，不含珍宝和完整来源。其他工具可能忽略或删除历史缺口和顺序争议，导致保底显示不准。迁移破幕记录建议用账簿 JSON，迁移全部数据请用整本备份。')) return;
  const result = await postJson('/api/spgf', {accountId: account.id, uid});
  if (!result.ok) return showNotice(result.error, 'err');
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([JSON.stringify(result.file)], {type:'application/json'}));
  link.download = 'silver-ledger-spgf.json';
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

async function onImportFile(file) {
  if (busy || loading || !state || !state.activeAccountId) { showNotice('请先同步记录或在数据管理中新建档案，再导入。', 'warn', 4000); return; }
  if (file.size > 6 * 1024 * 1024) { showNotice('文件太大（最大 6 MB）', 'err'); return; }
  const target = state.accounts.find(a => a.id === state.activeAccountId);
  let text;
  try { text = await file.text(); } catch (e) { showNotice('无法读取文件', 'err'); return; }
  const format = file.name.toLowerCase().endsWith('.csv') ? 'csv' : 'json';
  const body = { accountId: target.id, format, text };
  if (format === 'json') {
    let blocks;
    try { blocks = JSON.parse(text)?.accounts; } catch { /* Server reports malformed JSON. */ }
    if (Array.isArray(blocks) && blocks.length > 1) {
      const choices = blocks.map((a, i) => `${i + 1}. ${a?.region === 'global' ? '国际服' : '国服'} · 尾号 ${String(a?.uid).slice(-4)}`);
      const answer = prompt('输入要导入的账号序号，每次只导入一个账号。\n' + choices.join('\n'));
      if (!answer) return;
      body.selection = Number(answer) - 1;
    }
  }
  const plan = await postJson('/api/import', { ...body, preview: true });
  if (!plan.ok) { showNotice('导入检查失败：' + plan.error, 'err'); return; }
  if (busy || loading || target.id !== state.activeAccountId) { showNotice('档案已变更，导入已取消', 'warn'); return; }
  if (!confirm(`${plan.label ? plan.label + "\n" : ""}导入到「${target.displayName}」？预计新增 ${plan.inserted} 条，更新 ${plan.updated} 条，跳过 ${plan.skipped} 条，同秒需核对 ${plan.conflicts} 条。请确认文件所属账号。`)) return;
  const res = await postJson('/api/import', body);
  if (res.ok) {
    showNotice(`导入完成：新增 ${res.inserted} 条，更新 ${res.updated} 条，跳过重复 ${res.skipped} 条` + (res.invalid ? `，无法解析 ${res.invalid} 条` : ''), 'ok', 5000);
    await reload();
  } else {
    showNotice('导入失败：' + (res.error || '未知错误'), 'err', 6000);
  }
}

async function newAccount() {
  const inp = $('#new-account-name');
  const name = inp.value.trim();
  if (!name) { showNotice('请输入新档案名称', 'warn', 2500); return; }
  const res = await postJson('/api/accounts', { displayName: name });
  if (res.ok) {
    inp.value = '';
    filterPool = ''; filterSearch = '';
    $('#record-search').value = '';
    await reload(res.accountId);
    showNotice('已创建空白档案：' + name, 'ok', 2500);
  } else showNotice('创建失败：' + (res.error || '未知错误'), 'err', 4000);
}

async function renameAccount() {
  if (busy || loading || !state?.activeAccountId) return;
  const cur = (state.accounts.find((a) => a.id === state.activeAccountId) || {}).displayName || '';
  const name = prompt('输入新的档案名称：', cur);
  if (name === null) return;
  if (!name.trim()) { showNotice('名称不能为空', 'warn', 2500); return; }
  const res = await postJson('/api/accounts/rename', { accountId: state.activeAccountId, displayName: name.trim() });
  if (res.ok) { await reload(); showNotice('已重命名', 'ok', 2000); }
  else showNotice('重命名失败：' + (res.error || '未知错误'), 'err', 4000);
}

async function deleteAccount() {
  if (loading || busy || !state?.activeAccountId) return;
  const acct = state.accounts.find(a => a.id === state.activeAccountId);
  if (!acct || $('#account-select').value !== String(acct.id)) return;
  if (!confirm(`确定删除档案「${acct.displayName}」及全部 ${acct.pulls} 抽（${acct.fiveStars} 个五星）？\n该档案的珍宝活动记录也将删除。删除前将自动备份整本账簿。`)) return;
  const res = await postJson('/api/accounts/delete', { accountId: acct.id });
  if (res.ok) {
    filterPool = ''; filterSearch = '';
    $('#record-search').value = '';
    await reload(null);
    showNotice('已删除当前档案', 'ok', 2500);
  } else showNotice('删除失败：' + (res.error || '未知错误'), 'err', 4000);
}

// --------------------------------------------------------------------------- events

function renderBackups() {
  const items = state.backups || [];
  $('#backup-time').textContent = (items.length ? '最近备份 ' + items[0].time : '尚无备份') +
    '。包含所有档案的破幕和珍宝活动记录。日常备份保留最近 10 份。' + (state.backupWarning || '');
  $('#backup-list').innerHTML = items.map(b =>
    `<option value="${esc(b.id)}">${esc(b.time)} · ${esc(b.kind)}</option>`).join('') || '<option>暂无备份</option>';
  $('#backup-restore').disabled = $('#backup-list').disabled = !items.length;
}

async function backupAction(action) {
  if (busy || loading || !state) return;
  const id = $('#backup-list').value;
  const result = $('#backup-result');
  result.textContent = '';
  busy = true;
  lockActions();
  try {
    const url = '/api/backups/' + action;
    let res = await postJson(url, {id});
    if (!res.ok) throw new Error(res.error);
    if (action === 'restore') {
      const item = state.backups.find(b => b.id === id);
      if (!confirm(`恢复 ${item.time} 的备份（${item.kind}）？\n备份含 ${res.accounts} 个档案、${res.pulls} 条破幕记录、${res.events} 条活动记录。\n将替换当前全部档案和记录。恢复前会自动备份当前账簿。`)) return;
      res = await postJson(url, {id, confirm: true});
      if (!res.ok) throw new Error(res.error);
      await loadState(null);
      result.textContent = '已恢复全部档案和统计。可从历史备份中选择「恢复前」撤回。';
    } else if (action === 'create') {
      state.backups = res.backups;
      renderBackups();
      result.textContent = '已备份全部档案。';
    }
  } catch (err) {
    result.textContent = err.message;
  } finally {
    busy = false;
    lockActions();
  }
}

function bindEvents() {
  compactAccounts.addEventListener('change', updateAccountLabels);
  $('#backup-now').addEventListener('click', () => backupAction('create'));
  $('#backup-open').addEventListener('click', () => backupAction('open'));
  $('#backup-restore').addEventListener('click', () => backupAction('restore'));
  $('#exit-btn').addEventListener('click', async () => {
    if (busy || loading || !state) return;
    if (typeof allowLeaveEvent === 'function' && !allowLeaveEvent()) return;
    const result = await postJson('/api/exit', {});
    if (!result.ok) return showNotice(result.error, 'warn');
    const message = document.createElement('p');
    message.className = 'notice';
    message.textContent = '白银账簿已退出，可以关闭此窗口。';
    document.body.replaceChildren(message);
  });
  $('#sync-btn').addEventListener('click', doSync);
  $('#refresh-btn').addEventListener('click', async () => {
    if (typeof allowLeaveEvent === 'function' && !allowLeaveEvent()) return;
    if (await reload()) toast('已刷新');
  });
  $('#account-select').addEventListener('change', async (ev) => {
    const id = Number(ev.target.value);
    if (typeof allowLeaveEvent === 'function' && !allowLeaveEvent()) {
      ev.target.value = String(state.activeAccountId);
      return;
    }
    if (id) await reload(id);
  });
  $('#record-pool-filter').addEventListener('change', (ev) => { filterPool = ev.target.value; recordPage = 1; renderRecords(); });
  $('#record-search').addEventListener('input', (ev) => { filterSearch = ev.target.value; recordPage = 1; renderRecords(); });
  $('#records-body').addEventListener('click', (ev) => {
    const btn = ev.target.closest('.del-btn');
    if (btn) deleteRecord(Number(btn.dataset.id), btn.closest('tr').sectionRowIndex + 1);
  });
  for (const id of ['prev-page', 'prev-bottom']) {
    $('#' + id).addEventListener('click', () => turnPage(recordPage - 1));
  }
  for (const id of ['next-page', 'next-bottom']) {
    $('#' + id).addEventListener('click', () => turnPage(recordPage + 1));
  }
  $('#pager').addEventListener('submit', ev => {
    ev.preventDefault();
    turnPage($('#page-number').valueAsNumber);
  });
  $('#export-spgf').addEventListener('click', exportSpgf);
  $('#manual-name').addEventListener('input', fillItem);
  $('#manual-rarity').addEventListener('change', updateUp);
  $('#manual-form').addEventListener('submit', addManual);
  $('#manual-pool').addEventListener('change', ev => { updateUp(ev); fillItem(); });
  $('#import-file').addEventListener('change', async (ev) => {
    const file = ev.target.files && ev.target.files[0];
    ev.target.value = '';
    if (file) await onImportFile(file);
  });
  $('#new-account-btn').addEventListener('click', newAccount);
  $('#rename-account-btn').addEventListener('click', renameAccount);
  $('#delete-account-btn').addEventListener('click', deleteAccount);
}

document.addEventListener('DOMContentLoaded', () => {
  // Let the launcher tag this specific window once, independent of the app name.
  if (/^#sl-[a-f0-9]{12}$/.test(location.hash)) {
    const title = document.title;
    document.title = title + ' ' + location.hash.slice(1);
    history.replaceState(null, '', location.pathname);
    setTimeout(() => { document.title = title; }, 3000);
  }
  if (location.hash === '#browser-tab') {
    history.replaceState(null, '', location.pathname);
    toast('关闭标签页后服务仍会运行，结束使用请点右上角「退出」。');
  }
  bindEvents();
  lockActions();
  let saved = null;
  try { saved = localStorage.getItem('spe_active_account'); } catch (e) { /* ignore */ }
  loadState(saved ? Number(saved) : null).catch((e) => showNotice('无法读取账簿，请重新打开白银账簿。', 'err', 0));
});
