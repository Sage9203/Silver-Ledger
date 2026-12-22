'use strict';

function navigate(page) {
  if (!state || busy || loading || !$('#' + page).hidden || !allowLeaveEvent()) return;
  if (!$('#event-page').hidden) {
    $('#event-page').hidden = true;
    renderEventPage();
  }
  for (const tab of $$('nav button')) {
    const here = page === tab.dataset.page;
    tab.setAttribute('aria-pressed', String(here));
    $('#' + tab.dataset.page).hidden = !here;
    if (here) $('#page-title').textContent = tab.title;
  }
  if (page === 'event-page') drawEvent();
  $('#sync-btn').hidden = page === 'event-page';
  if (page === 'records-block') renderRecords();
  window.scrollTo(0, 0);
}

for (const btn of $$('[data-page], [data-go]')) {
  btn.onclick = () => navigate(btn.dataset.page || btn.dataset.go);
}
$('#toggle-detail').onclick = e => {
  const open = $('#pool-grid').classList.toggle('expanded');
  e.target.setAttribute('aria-expanded', String(open));
  e.target.textContent = open ? '收起详情' : '展开详情';
};
$('#more-five').onclick = e => {
  const expand = e.target.getAttribute('aria-expanded') !== 'true';
  e.target.setAttribute('aria-expanded', String(expand));
  e.target.textContent = expand ? '收起历史' : '展开五星历史';
  renderFiveStars();
};
$('#all-five').onclick = () => focusPool('', '5');
$('#clear-filter').onclick = () => focusPool('');
for (const el of $$('.record-tools select:not(#record-pool-filter)')) {
  el.onchange = () => { recordLimit = 300; renderRecords(); };
}

const systemTheme = matchMedia('(prefers-color-scheme: dark)');
let prefs;
function applyDisplay(settings) {
  prefs = settings;
  const {theme,compact} = settings;
  document.documentElement.dataset.color = theme === 'system' ? (systemTheme.matches ? 'dark' : 'light') : theme;
  document.body.classList.toggle('compact', compact);
  $('#compact').checked = compact;
  $('#collapse').setAttribute('aria-expanded', String(!compact));
  for (const b of $$('#themes button')) b.setAttribute('aria-pressed', String(b.dataset.theme === theme));
  $('#version').textContent = state.version;
}

async function changeDisplay(changes) {
  if (!prefs || busy || loading) return;
  const previous = prefs;
  applyDisplay({...prefs, ...changes});
  busy = true;
  lockActions();
  const res = await postJson('/api/display', prefs);
  if (!res.ok) {
    applyDisplay(previous);
    showNotice('无法保存外观设置，请稍后重试。', 'warn', 4000);
  }
  busy = false;
  lockActions();
}
systemTheme.onchange = () => { if (prefs) applyDisplay(prefs); };
$('#collapse').onclick = () => changeDisplay({compact:!prefs?.compact});
$('#compact').onchange = e => changeDisplay({compact:e.target.checked});
for (const btn of $$('#themes button')) btn.onclick = () => changeDisplay({theme:btn.dataset.theme});
