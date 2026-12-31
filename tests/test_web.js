// Offline DOM simulation. Only Node built-ins, no game or service connection.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const web = name => fs.readFileSync(path.join(__dirname, '..', 'web', name), 'utf8');
const html = web('index.html');
const elements = new Map();
function get(selector) {
  assert.ok(html.includes('id="' + selector.slice(1) + '"'), 'missing ' + selector);
  if (!elements.has(selector)) elements.set(selector, {
    innerHTML: '', options: [], selectedOptions: [], value: '', textContent: '', events: {},
    addEventListener(event, action) { this.events[event] = action; },
    querySelectorAll() { return []; },
    removeAttribute() {}, setAttribute() {}, getAttribute() {}, reset() {}, scrollIntoView() {},
  });
  return elements.get(selector);
}
const document = { addEventListener() {}, querySelector: get, querySelectorAll: () => [] };
const posted = [];
let confirmMessage;
const context = vm.createContext({
  matchMedia: () => ({ matches: false, addEventListener() {} }),
  document, console, setTimeout: () => 1, clearTimeout() {},
  confirm(message) { confirmMessage = message; return false; },
  fetch: async (url, options) => {
    if (options) posted.push(options);
    throw new Error('offline');
  },
});
const run = code => vm.runInContext(code, context);
run(web('app.js'));
const state = {
  activeAccountId: 1, accounts: [{id: 1, displayName: 'A', pulls: 301, fiveStars: 1},
    {id: 2, displayName: 'B', pulls: 0, fiveStars: 0}],
  writeToken: 'test', poolDefs: [{poolId: '2001', name: '限时剧目', up: true}],
  stats: {
    overall: { total: 301, limitedUpRate: 100 },
    pools: [{poolId: '2001', hasUp: true, counts: {'5': 1, '4': 0}, currentPity: 6,
      hardPity: 100, remaining: 94, remainingCrystals: 15040, upCount: 1, offCount: 0}],
    fiveStars: [{poolId: '2001', name: '灰姑娘', isUp: true, pullNo: 56, pity: 44, upPity: 56}],
  },
  records: Array.from({ length: 301 }, (_, id) => ({id, poolId: '2001', itemName: 'x', rarity: 3})),
};
const response = value => ({ok: true, json: async () => value});
async function test() {
  context.fetch = async () => response(state);
  run('bindEvents()');
  await run('loadState(1)');
  assert.match(get('#hero').innerHTML, /折合晶体/);
  assert.match(html, /反应釜晶体/);
  assert.doesNotMatch(html + web('app.js'), /水晶/);
  state.items = [['阿芙', 'char_alf', 4], ['硬币之谜', 'motive_12031001', 3]];
  run('renderManualPools()');
  assert.match(get('#known-items').innerHTML, /阿芙/);
  get('#manual-pool').value = '2001';
  for (const [name, kind, stars] of [['阿芙','角色','4'], ['硬币之谜','动机','3']]) {
    get('#manual-name').value = name;
    get('#manual-up').checked = true;
    get('#manual-name').events.input();
    assert.equal(get('#manual-type').value, kind);
    assert.equal(get('#manual-rarity').value, stars);
    assert.equal(get('#manual-up').checked, false);
  }
  const pool = state.stats.pools[0];
  const original = {...pool};
  for (const pityStatus of ['order_unknown', 'continuity_unknown']) {
    Object.assign(pool, {pityStatus, currentPity: null, remaining: null, remainingCrystals: null});
    run('renderPools()');
    const card = get('#pool-grid').innerHTML;
    assert.match(card, /暂无法确定/);
    if (pityStatus === 'continuity_unknown') assert.match(card, /记录未衔接，点此查看/);
    assert.doesNotMatch(card, /最多再抽|null 抽/);
  }
  state.stats.pools[0] = original;
  const sample = state.stats.pools[0];
  state.stats.pools[0] = {...sample, total: 0, pityStatus: 'empty'};
  run('renderPools()');
  assert.match(get('#pool-grid').innerHTML, /尚未同步/);
  state.poolAttempts = {'2001': {error: '第 2 页请求超时'}};
  run('renderHero(); renderPools()');
  assert.match(get('#sync-summary').textContent, /统计范围不完整/);
  assert.match(get('#sync-list').innerHTML, /第 2 页请求超时/);
  assert.match(get('#pool-grid').innerHTML, /同步失败/);
  assert.doesNotMatch(get('#pool-grid').innerHTML, /class="big">0|暂无记录/);
  state.poolSync = {'2001': '2026-12-01'};
  state.stats.pools[0].total = 10;
  run('renderPools()');
  assert.match(get('#pool-grid').innerHTML, /保留上次同步结果/);
  state.stats.pools[0] = {...sample, poolId: '4001', total: 0};
  state.poolAttempts = {'4001': {fetched: 0}};
  run('renderHero(); renderPools()');
  assert.match(get('#sync-summary').textContent, /首演历史未更新/);
  assert.doesNotMatch(get('#pool-grid').innerHTML, /class="big">0|暂无记录/);
  state.stats.pools[0] = sample;
  delete state.poolAttempts;
  delete state.poolSync;
  const five = get('#five-stars').innerHTML.replace(/<[^>]+>/g, '');
  assert.match(five, /第 56 抽.*距上次五星 44 抽/);
  assert.match(get('#five-stars').innerHTML, /距上次五星 44 抽，UP 保底 56 抽/);
  const rowCount = () => get('#records-body').innerHTML.match(/<tr>/g).length;
  assert.equal(rowCount(), 200);
  get('#next-page').events.click();
  assert.equal(rowCount(), 101);
  assert.equal(get('#next-bottom').disabled, true);
  get('#prev-bottom').events.click();
  assert.equal(rowCount(), 200);
  state.records[300].itemName = 'last';
  get('#record-search').events.input({target:{value:'last'}});
  assert.equal(rowCount(), 1);
  assert.match(get('#records-body').innerHTML, /data-id="300"/);
  assert.equal(get('#pager').hidden, true);
  run("filterSearch = 'none'; focusPool('2001')");
  assert.match(get('#record-count').textContent, /共 301 条记录/);
  const select = get('#account-select');
  const option = { dataset: { name: '演示档案' }, text: '演示档案 · 破幕 301 抽' };
  select.options = select.selectedOptions = [option];
  run('compactAccounts.matches = true; updateAccountLabels()');
  assert.equal(option.label, '演示档案');
  assert.equal(select.title, option.text);
  run('compactAccounts.matches = false; updateAccountLabels()');
  assert.equal(option.label, option.text);
  select.value = '2';
  let fail;
  context.fetch = () => new Promise((_, reject) => { fail = reject; });
  const request = select.events.change({target: select});
  assert.ok(get('#data-block').inert);
  await run('deleteAccount()');
  assert.equal(confirmMessage, undefined);
  fail(new Error('offline'));
  await request;
  assert.equal(select.value, '1');
  assert.equal(run('state.activeAccountId'), 1);
  await run('deleteAccount()');
  assert.match(confirmMessage, /「A」.*301/);
  for (const i of [3, 7]) Object.assign(state.records[i], {
    itemName: '同名', pulledAt: '2026-12-15 10:00:00', poolName: '限时剧目', source: 'import',
  });
  get('#record-search').events.input({target:{value:'同名'}});
  assert.match(get('#records-body').innerHTML, /删除本页第 2 行的同名/);
  await run('deleteRecord(7, 2)');
  assert.match(confirmMessage, /第 2 行的「同名」.*限时剧目.*导入.*2026-12-15 10:00:00.*不可撤销/s);
  state.records[3].source = 'official';
  await run('deleteRecord(3, 1)');
  assert.match(confirmMessage, /第 1 行.*游戏同步.*同步可能恢复/s);
  get('#record-search').events.input({target:{value:''}});
  context.fetch = async (url, options) => {
    if (options) posted.push(options);
    return response({ok: true});
  };
  await run("postJson('/api/accounts', {})");
  assert.equal(posted.length, 1);
  assert.equal(posted[0].headers['X-Write-Token'], 'test');
  let finishOld;
  context.fetch = () => new Promise(resolve => { finishOld = resolve; });
  const older = run('loadState(1)');
  context.fetch = async () => response({...state, activeAccountId: 2});
  await run('loadState(2)');
  finishOld(response(state));
  await older;
  assert.equal(select.value, '2');
  assert.equal(run('state.activeAccountId'), 2);
  assert.equal(run('pct(0.0000001)'), '<0.0001%');
  assert.equal(run('pct(.125)'), '12.5%');
  const records = ['B','A','C'].map((itemName,i) => ({id:i,itemName,rarity:5,itemType:'角色',
    poolId:'2001',source:'official',isUp:i!==1,pulledAt:i===2?'2026-01-01':'2026-01-02'}));
  context.sampleRecords = records;
  run('state.records = sampleRecords');
  for (const [id,value] of Object.entries({'stars-filter':'5','type-filter':'角色',
    'source-filter':'official','up-filter':'UP','sort-time':'asc'})) get('#'+id).value = value;
  run('renderRecords()');
  const names = () => Array.from(get('#records-body').innerHTML.matchAll(/data-id="(\d+)"/g), m=>m[1]);
  assert.deepEqual(names(), ['2','0']);
  get('#up-filter').value = '';
  run('renderRecords()');
  assert.deepEqual(names(), ['2','0','1']);
  assert.equal(records[0].itemName, 'B');
  run(web('events.js'));
  const merge = run('mergeScreenshot');
  const [a,b,c] = ['甲','乙','丙'].map(name => ({name,time:''}));
  assert.equal(merge([a,b],[a,b]).duplicates, 2);
  const conflict = merge([a,b],[b,c,a]);
  assert.equal(conflict.orderConflict, true);
  assert.deepEqual(conflict.merged, [a,b]);
  assert.equal(merge([a,b],[b,b]).duplicates, 2);
  assert.deepEqual(merge([a,b],[b,c]).merged, [a,b,c]);
  assert.deepEqual(merge([b,c],[a,b]).merged, [a,b,c]);
  assert.equal(merge([{...a,time:'1'}],[{...a,time:'2'}]).conflicts, 1);
  console.log('OK: timeline, pagination, search, failed switch, stale response, delete guard, filters, stable sort, probability, screenshot overlap, request header');
}
test().catch(err => { console.error(err); process.exitCode = 1; });
