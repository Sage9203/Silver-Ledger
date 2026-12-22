'use strict';

/* 白银之城 · 抽卡统计 — 前端（原生 JS，无外部依赖） */

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (ch) => (
  { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]
));
const fmt = (n) => (n === null || n === undefined ? '—' : Number(n).toLocaleString('zh-CN'));

let state = null;
let busy = false;
let loading = false;
let requestNo = 0;
let filterPool = '';
let filterSearch = '';
let recordLimit = 300;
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
    return { ok: false, error: '无法连接本地服务（窗口是否被关闭了？）' };
  }
  let data;
  try { data = await res.json(); } catch (e) { return { ok: false, error: '本地服务返回了无效响应 (HTTP ' + res.status + ')' }; }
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
      throw new Error('读取状态失败 (HTTP ' + res.status + ')');
    }
    const next = await res.json();
    if (seq !== requestNo) return false;
    if (accountId && next.activeAccountId !== accountId) throw new Error('档案已变更，请刷新页面');
    if (state?.activeAccountId !== next.activeAccountId) {
      filterPool = ''; filterSearch = ''; recordLimit = 300;
      $('#record-search').value = '';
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

function render() {
  if (!state) return;
  const accounts = state.accounts || [];
  const select = $('#account-select');
  select.innerHTML = accounts.length
    ? accounts.map((a) => `<option value="${a.id}">${esc(a.displayName)} · 破幕 ${a.pulls} 抽</option>`).join('')
    : '<option value="">尚未创建档案</option>';
  select.disabled = accounts.length === 0;
  if (state.activeAccountId !== null && state.activeAccountId !== undefined) {
    select.value = String(state.activeAccountId);
  }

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
    renderPoolFilter();
    renderRecords();
    renderDataLinks();
  }
}

function renderAccountButtons() {
  const has = state.activeAccountId !== null && state.activeAccountId !== undefined;
  $('#rename-account-btn').disabled = !has;
  $('#delete-account-btn').disabled = !has;
}

function setExportsEnabled(enabled) {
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
  if (!attempt && !synced) return st.total ? '本地记录 · 尚未同步' : '尚未同步';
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
  $('#sync-details').className = missing ? 'notice warn' : 'notice';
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
  const c = o.counts || {};
  const total = o.total || 0;
  const rate5 = total ? (c['5'] || 0) / total * 100 : null;
  const rate4 = total ? (c['4'] || 0) / total * 100 : null;
  const acct = (state.accounts || []).find((a) => a.id === state.activeAccountId) || {};
  const lastSync = acct.lastSyncAt ? ` · 上次全池同步 ${String(acct.lastSyncAt).slice(5, 16)}` : '';
  const cards = [
    { label: '总抽数', value: fmt(total), sub: '已保存记录合计' + lastSync, gold: false },
    { label: '5★ 数量', value: fmt(c['5'] || 0), sub: '出率 ' + (rate5 === null ? '—' : rate5.toFixed(2) + '%'), gold: true },
    { label: '每个 5★ 折合抽数', value: o.avg5 ? Number(o.avg5).toFixed(1) : '—', sub: '已保存记录，含未出金尾段', gold: false },
    { label: '限时五星 UP 占比', value: o.limitedUpRate === null || o.limitedUpRate === undefined ? '—' : o.limitedUpRate + '%',
      sub: `${o.limitedUp || 0} 次 UP · ${o.limitedOff || 0} 次非 UP`, gold: true },
    { label: '4★ 数量', value: fmt(c['4'] || 0), sub: '占比 ' + (rate4 === null ? '—' : rate4.toFixed(1) + '%'), gold: false },
    { label: '折算消耗', value: fmt(o.spentCrystals || 0), sub: '水晶 · ' + state.crystalsPerPull + ' / 抽', gold: false },
  ];
  $('#hero').innerHTML = cards.map((x) => `
    <div class="stat-card">
      <div class="label">${esc(x.label)}</div>
      <div class="value ${x.gold ? 'gold' : ''}">${esc(x.value)}</div>
      <div class="sub">${esc(x.sub)}</div>
    </div>`).join('');
}

function poolTag(st) {
  if (st.hasUp) return { text: '限时 UP', cls: 'pill gold' };
  if (st.poolId === '4001') return { text: '首演', cls: 'pill' };
  return { text: '固定', cls: 'pill' };
}

function renderPools() {
  const grid = $('#pool-grid');
  const pools = state.stats.pools || [];
  grid.innerHTML = pools.map((st) => {
    const tag = poolTag(st);
    const status = poolStatus(st);
    if (st.total === 0 && status !== '暂无记录') {
      return `<article class="pool-card" data-pool="${esc(st.poolId)}">
        <div class="pool-top"><div class="pool-name">${esc(st.poolName)}</div>
          <span class="${tag.cls}">${esc(tag.text)}</span></div>
        <div class="pool-headline">${esc(status)}</div>
        ${st.poolId === '4001' ? '<div class="muted">新手池结束后可能不再显示，已有历史会保留。</div>' : ''}
      </article>`;
    }
    const hard = st.hardPity || 0;
    const progress = st.pityStatus === 'empty' ? '暂无记录' :
      st.currentPity == null ? '暂无法确定' :
      (st.pityStatus === 'lower_bound' ? '至少 ' : '') + fmt(st.currentPity) + ' / ' + hard + ' 抽';
    const remaining = {
      empty: '暂无可用进度',
      continuity_unknown: '前后记录未衔接，无法确认保底进度',
      order_unknown: '同秒记录顺序有变，已保留原顺序',
      invalid: '已达到硬保底但未重置，请核对记录',
      debut_limit: '已记录至少 50 抽，后续开放情况以游戏为准',
    }[st.pityStatus] || `最多再抽 ${fmt(st.remaining)} 次 · 折合 ${fmt(st.remainingCrystals)} 水晶`;
    const width = hard ? Math.min(100, Math.round((st.currentPity || 0) / hard * 100)) : 0;
    const basisLabel = st.basis === 'up' ? '当前 UP 保底' : '当前 5★ 保底';
    const fiveRecent = (st.fiveStars || []).slice(-3).reverse();
    const fiveHtml = fiveRecent.length
      ? fiveRecent.map((f) => `<li title="${f.pity == null ? '抽数待核对' : `${f.first ? '记录起点至此' : '距上次 5★'} ${f.pity} 抽`}${f.upPity != null ? ` · UP 保底计数 ${f.upPity} 抽` : ''}"><span>${esc(f.name)}${st.hasUp && f.isUp ? ' <span class="up">UP</span>' : ''}</span><span class="when">${esc((f.date || '').slice(5, 16))} · 第 ${f.pullNo} 抽</span></li>`).join('')
      : '<li class="muted">暂无 5★ 记录</li>';
    const foot = [esc(status)];
    foot.push(`5★ <b>${st.counts['5']}</b>`);
    foot.push(`4★ <b>${st.counts['4']}</b>`);
    if (st.avg5 !== null && st.avg5 !== undefined) foot.push(`折合 <b>${st.avg5}</b> 抽/5★`);
    if (st.rate) foot.push(`综合 ${(st.rate * 100).toFixed(1)}% · 期望 <b>${st.expectedAvg}</b> 抽`);
    if (st.hasUp) foot.push(`UP <b>${st.upCount}</b> / <b>${st.upCount + st.offCount}</b>`);
    if (st.hasUp && st.total && st.sinceAny != null) foot.push((st.counts['5'] ? '距上次五星 ' : '已记录未出金 ') + fmt(st.sinceAny) + ' 抽');
    if (st.historyError) foot.push('⚠ 历史保底异常，请核对记录');
    const syncTime = state.poolSync?.[st.poolId];
    if (syncTime) foot.push('更新 ' + esc(syncTime.slice(5, 16)));
    const rating = st.rating && !st.historyError ? `<span class="rating ${st.rating === '欧' ? 'ou' : st.rating === '非' ? 'fei' : ''}" title="按官方综合期望的粗略评价">${esc(st.rating)}${st.counts['5'] < 5 ? ' · 小样本' : ''}</span>` : '';
    return `
      <article class="pool-card ${st.hasUp ? 'limited' : ''}" data-pool="${esc(st.poolId)}" title="点击查看该卡池全部记录">
        <div class="pool-top">
          <div class="pool-name">${esc(st.poolName)} ${rating}</div>
          <span class="${tag.cls}">${esc(tag.text)}</span>
        </div>
        <div class="pool-headline"><span class="big">${fmt(st.total)}</span><span class="unit">抽 · ${st.kind === 'motive' ? '动机' : '角色'}</span></div>
        <div>
          <div class="pool-progress-label"><span>${basisLabel}</span><span><strong>${progress}</strong></span></div>
          <div class="bar"><i style="width:${width}%"></i></div>
          <div class="pool-remaining">${remaining}</div>
        </div>
        <ul class="pool-five-list">${fiveHtml}</ul>
        <div class="pool-foot">${foot.map((x) => `<span>${x}</span>`).join('')}</div>
      </article>`;
  }).join('');

  $$('.pool-card', grid).forEach((card) => {
    card.addEventListener('click', () => focusPool(card.dataset.pool || ''));
  });
}

function renderFiveStars() {
  const el = $('#five-stars');
  const five = state.stats.fiveStars || [];
  if (!five.length) {
    el.innerHTML = '<div class="panel muted">还没有 5★ 记录。同步官方记录后这里会列出每个 5★ 及出货抽数。</div>';
    return;
  }
  el.innerHTML = five.map((f) => `
    <div class="five-card" data-pool="${esc(f.poolId)}" title="点击筛选该卡池的全部记录">
      <div class="medal">5★</div>
      <div class="info">
        <div class="name-line">
          <span class="name">${esc(f.name)}</span>
          ${(((state.stats.pools || []).find((p) => p.poolId === f.poolId) || {}).hasUp)
            ? (f.isUp ? '<span class="badge up">UP</span>' : '<span class="badge off">非 UP（歪）</span>')
            : ''}
          <span class="badge type">${esc(f.itemType || '')}</span>
        </div>
        <div class="meta">${esc(f.poolName)} · ${esc(f.date)}</div>
        <div class="meta">第 <b>${f.pullNo}</b> 抽 · ${f.pity == null ? '抽数待核对' : `${f.first ? '记录起点至此' : '距上次 5★'} ${f.pity} 抽`}${f.upPity != null ? ` · UP 保底 ${f.upPity} 抽${f.isUp ? '' : '（未重置）'}` : ''}</div>
      </div>
    </div>`).join('');
  $$('.five-card', el).forEach((card) => card.addEventListener('click', () => focusPool(card.dataset.pool || '')));
}

function focusPool(poolId) {
  filterSearch = '';
  $('#record-search').value = '';
  filterPool = poolId;
  recordLimit = 300;
  const sel = $('#record-pool-filter');
  if (sel) sel.value = poolId;
  renderRecords();
  const block = $('#records-block');
  if (block) block.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function renderPoolFilter() {
  const sel = $('#record-pool-filter');
  const defs = state.poolDefs || [];
  sel.innerHTML = '<option value="">全部卡池</option>' + defs.map((d) => `<option value="${esc(d.poolId)}">${esc(d.name)}</option>`).join('');
  if (filterPool && !defs.some((d) => String(d.poolId) === filterPool)) filterPool = '';
  sel.value = filterPool;
}

function renderRecords() {
  const body = $('#records-body');
  const all = state.records || [];
  const search = filterSearch.trim().toLowerCase();
  const list = all.filter((r) => {
    if (filterPool && r.poolId !== filterPool) return false;
    if (search && !(r.itemName || '').toLowerCase().includes(search)
      && !(r.poolName || '').toLowerCase().includes(search)
      && !(r.itemType || '').toLowerCase().includes(search)) return false;
    return true;
  });
  const shown = list.slice(0, recordLimit);
  $('#record-count').textContent = `共 ${all.length} 条记录 · 筛选后 ${list.length} 条`;
  const sourceText = { official: '官方同步', import: '导入', manual: '手动' };
  if (!shown.length) {
    body.innerHTML = '<tr><td colspan="8" class="muted" style="padding:22px 12px;text-align:center;">没有匹配的记录</td></tr>';
  } else {
    body.innerHTML = shown.map((r) => `
      <tr>
        <td class="date">${esc(r.pulledAt)}</td>
        <td>${esc(r.itemType || '—')}</td>
        <td class="rarity-${r.rarity}">${esc(r.itemName)}</td>
        <td class="pool-cell">${esc(r.poolName)}</td>
        <td class="rarity-${r.rarity}">${'★'.repeat(r.rarity || 3)}</td>
        <td>${r.isUp ? '<span class="upmark">UP</span>' : '<span class="muted">—</span>'}</td>
        <td class="muted">${esc(sourceText[r.source] || r.source || '')}</td>
        <td><button class="del-btn" type="button" data-id="${r.id}" title="删除这一条记录">✕</button></td>
      </tr>`).join('');
  }
  $('#load-more').hidden = list.length <= shown.length;
  $('#records-more').textContent = list.length > shown.length
    ? `当前显示前 ${shown.length} 条，共 ${list.length} 条。可以按卡池或名称筛选。`
    : '';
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
  const cur = sel.value;
  const defs = state.poolDefs || [];
  sel.innerHTML = defs.map((d) => `<option value="${esc(d.poolId)}">${esc(d.name)}</option>`).join('');
  if (cur && defs.some((d) => String(d.poolId) === cur)) sel.value = cur;
}

// --------------------------------------------------------------------------- actions

async function doSync() {
  if (busy || loading || !state) return;
  busy = true;
  lockActions();
  document.body.classList.add('busy');
  const btn = $('#sync-btn');
  const original = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = '<span class="spin">⟳</span> 正在同步官方记录…';
  showNotice('正在同步卡池记录，服务繁忙时会自动重试，请稍候…', 'info', 0);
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
    showNotice('✘ 同步失败：' + (err && err.message ? err.message : err), 'err', 0);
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
  if (busy || loading || !state?.activeAccountId) { showNotice('请先同步官方记录或新建一个空白档案。', 'warn'); return; }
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

async function deleteRecord(pullId) {
  if (busy || loading || !state) return;
  const rec = state.records.find((r) => r.id === pullId);
  if (!rec || !confirm('确定删除「' + rec.itemName + '」？' + (rec.source === 'official' ? '下次官方同步可能恢复。' : '此操作不可撤销。'))) return;
  const res = await postJson('/api/records/delete', { accountId: state.activeAccountId, id: pullId });
  if (res.ok) { showNotice('已删除 1 条记录', 'ok', 2000); await reload(); }
  else showNotice('删除失败：' + (res.error || '未知错误'), 'err', 4000);
}

async function onImportFile(file) {
  if (busy || loading || !state || !state.activeAccountId) { showNotice('请先同步官方记录或新建一个空白档案，再导入。', 'warn', 4000); return; }
  if (file.size > 6 * 1024 * 1024) { showNotice('文件太大（最大 6 MB）', 'err'); return; }
  const target = state.accounts.find(a => a.id === state.activeAccountId);
  let text;
  try { text = await file.text(); } catch (e) { showNotice('无法读取文件', 'err'); return; }
  const format = file.name.toLowerCase().endsWith('.csv') ? 'csv' : 'json';
  const body = { accountId: target.id, format, text };
  const plan = await postJson('/api/import', { ...body, preview: true });
  if (!plan.ok) { showNotice('导入检查失败：' + plan.error, 'err'); return; }
  if (busy || loading || target.id !== state.activeAccountId) { showNotice('档案已变更，导入已取消', 'warn'); return; }
  if (!confirm(`导入到「${target.displayName}」？预计新增 ${plan.inserted} 条，更新 ${plan.updated} 条，跳过 ${plan.skipped} 条，同秒需核对 ${plan.conflicts} 条。请确认文件所属账号。`)) return;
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
    ' · 包含所有档案，日常自动备份保留最近 10 份。' + (state.backupWarning || '');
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
      if (!confirm(`恢复 ${item.time} 的${item.kind}？\n备份含 ${res.accounts} 个档案、${res.pulls} 条破幕记录、${res.events} 条活动记录。\n将替换当前全部档案和记录。恢复前会自动备份当前账簿。`)) return;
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
  $('#backup-now').addEventListener('click', () => backupAction('create'));
  $('#backup-open').addEventListener('click', () => backupAction('open'));
  $('#backup-restore').addEventListener('click', () => backupAction('restore'));
  $('#exit-btn').addEventListener('click', async () => {
    if (busy || loading || !state) return;
    const result = await postJson('/api/exit', {});
    if (!result.ok) return showNotice(result.error, 'warn');
    const message = document.createElement('p');
    message.className = 'notice';
    message.textContent = '白银账簿已退出，可以关闭此页面。';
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
  $('#record-pool-filter').addEventListener('change', (ev) => { filterPool = ev.target.value; recordLimit = 300; renderRecords(); });
  $('#record-search').addEventListener('input', (ev) => { filterSearch = ev.target.value; recordLimit = 300; renderRecords(); });
  $('#records-body').addEventListener('click', (ev) => {
    const btn = ev.target.closest('.del-btn');
    if (btn) deleteRecord(Number(btn.dataset.id));
  });
  $('#load-more').addEventListener('click', () => { recordLimit += 300; renderRecords(); });
  $('#manual-rarity').addEventListener('change', updateUp);
  $('#manual-form').addEventListener('submit', addManual);
  $('#manual-pool').addEventListener('change', updateUp);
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
  bindEvents();
  lockActions();
  let saved = null;
  try { saved = localStorage.getItem('spe_active_account'); } catch (e) { /* ignore */ }
  loadState(saved ? Number(saved) : null).catch((e) => showNotice('无法连接本地服务：' + e.message, 'err', 0));
});
