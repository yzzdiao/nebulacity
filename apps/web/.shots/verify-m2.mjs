// M2 端到端 CDP 验证：城区导航 / 建筑点击 / 镜头聚焦 / 详情面板 / 进入退出室内 / 连续点击 / 刷新恢复 / 知识点
import fs from 'node:fs';

const CDP = 'http://127.0.0.1:9333';
const OUT = 'D:/AIHarness/NebulaCity/apps/web/.shots';
const URL = 'http://127.0.0.1:5273/';

const tabs = await (await fetch(`${CDP}/json/list`)).json();
let page = tabs.find((t) => t.type === 'page' && t.url.includes('5273'));
if (!page) page = tabs.find((t) => t.type === 'page');
if (!page) throw new Error('no page tab');

const ws = new WebSocket(page.webSocketDebuggerUrl);
let seq = 0;
const pending = new Map();
const logs = [];
const errors = [];

ws.onmessage = (e) => {
  const msg = JSON.parse(e.data);
  if (msg.id && pending.has(msg.id)) {
    const { resolve, reject } = pending.get(msg.id);
    pending.delete(msg.id);
    msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result);
  }
  if (msg.method === 'Runtime.consoleAPICalled') {
    logs.push({ type: msg.params.type, text: msg.params.args.map((a) => a.value ?? a.description ?? '').join(' ') });
  }
  if (msg.method === 'Runtime.exceptionThrown') {
    errors.push(msg.params.exceptionDetails.text + ' ' + (msg.params.exceptionDetails.exception?.description ?? ''));
  }
  if (msg.method === 'Log.entryAdded' && msg.params.entry.level === 'error') {
    errors.push('[log] ' + msg.params.entry.text);
  }
};
await new Promise((r) => (ws.onopen = r));

function send(method, params = {}) {
  const id = ++seq;
  ws.send(JSON.stringify({ id, method, params }));
  return new Promise((resolve, reject) => pending.set(id, { resolve, reject }));
}
await send('Runtime.enable');
await send('Log.enable');
await send('Page.enable');
await send('Page.navigate', { url: URL });
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
await wait(9000);

const evalExpr = async (expression) => {
  const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
  if (r.exceptionDetails) return { error: r.exceptionDetails.text, detail: r.exceptionDetails.exception?.description };
  return r.result.value;
};
const shot = async (name) => {
  const s = await send('Page.captureScreenshot', { format: 'png' });
  fs.writeFileSync(`${OUT}/${name}.png`, Buffer.from(s.data, 'base64'));
};
const click = async (x, y) => {
  await send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', buttons: 1, clickCount: 1 });
  await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', buttons: 0, clickCount: 1 });
  await wait(1400); // 等待镜头动画完成
};
const snapshot = async () => evalExpr(`(() => ({
  mode: document.querySelector('.app-shell')?.dataset.view ?? null,
  canvas: !!document.querySelector('canvas'),
  brand: document.querySelector('.hud-brand__title')?.textContent ?? null,
  districts: Array.from(document.querySelectorAll('.district-row')).map(r => ({
    cn: r.querySelector('.district-row__cn')?.textContent, active: r.dataset.active,
  })),
  intro: document.querySelector('.district-intro__title')?.textContent ?? null,
  inspector: document.querySelector('.inspector') ? {
    id: document.querySelector('.inspector__id')?.textContent,
    name: document.querySelector('.inspector__name')?.textContent,
    type: document.querySelector('.inspector__kind')?.textContent,
    status: document.querySelector('.inspector__status')?.textContent,
    nodes: document.querySelectorAll('.inspector__nodes li').length,
    desc: (document.querySelector('.inspector__desc')?.textContent ?? '').slice(0, 40),
  } : null,
  interior: !!document.querySelector('.interior-title'),
  knowledge: document.querySelector('.knowledge-detail h2')?.textContent ?? null,
  camera: window.__NEBULA_CAMERA__ ?? null,
  status: document.querySelector('.hud-status')?.innerText ?? null,
}))()`);

const report = { steps: [] };
const log = (name, data) => { report.steps.push({ name, data }); console.log(name, JSON.stringify(data)); };

// 1) 初始状态
log('INITIAL', await snapshot());
await shot('m2-01-overview');

// 2) 逐个点击四个城区
const districtRows = await evalExpr(`Array.from(document.querySelectorAll('.district-row')).map(r => r.querySelector('.district-row__cn')?.textContent)`);
for (let i = 0; i < districtRows.length; i++) {
  await evalExpr(`document.querySelectorAll('.district-row')[${i}].click()`);
  await wait(1500);
  const s = await snapshot();
  log(`DISTRICT_${i}_${districtRows[i]}`, {
    intro: s.intro,
    active: s.districts.filter((d) => d.active === 'true').map((d) => d.cn),
    camera: s.camera,
  });
  if (i === 0) await shot('m2-02-district');
}

// 3) 恢复全景
await evalExpr(`document.querySelector('.hud-districts__overview').click()`);
await wait(1500);
log('RESTORE', await snapshot());

// 4) 点击 3D 建筑（扫描候选点），验证 ID / 面板 / 镜头
let hit = null;
const candidates = [[800,400],[520,470],[1150,480],[860,580],[720,300],[980,330],[400,500],[640,420],[1100,380],[930,520],[600,560]];
for (const [x, y] of candidates) {
  await click(x, y);
  const s = await snapshot();
  if (s.inspector) { hit = { at: [x, y], ...s }; break; }
}
log('BUILDING_CLICK', hit ? { at: hit.at, inspector: hit.inspector, camera: hit.camera } : null);
await shot('m2-03-building');

// 5) 连续点击不同建筑（验证状态/镜头不串）
let second = null;
if (hit) {
  for (const [x, y] of candidates) {
    if (x === hit.at[0] && y === hit.at[1]) continue;
    await click(x, y);
    const s = await snapshot();
    if (s.inspector && s.inspector.id !== hit.inspector.id) { second = { at: [x, y], ...s }; break; }
  }
}
log('BUILDING_CLICK_2', second ? { at: second.at, inspector: second.inspector, camera: second.camera } : null);

// 6) 打开知识点列表第一条 → 详情
if (second || hit) {
  await evalExpr(`document.querySelector('.inspector__nodes button')?.click()`);
  await wait(500);
  log('INSPECTOR_NODE', { knowledge: (await snapshot()).knowledge });
  await evalExpr(`document.querySelector('.knowledge-detail .inspector__close')?.click()`);
  await wait(300);
}

// 7) 进入建筑内部
await evalExpr(`document.querySelector('.inspector__enter')?.click()`);
await wait(2600);
log('ENTER_INTERIOR', await snapshot());
await shot('m2-04-interior');

// 8) 点击室内知识节点 → 知识详情
await evalExpr(`document.querySelector('.interior-nodes button')?.click()`);
await wait(500);
log('INTERIOR_NODE', { knowledge: (await snapshot()).knowledge });
await shot('m2-05-knowledge');
await evalExpr(`document.querySelector('.knowledge-detail .inspector__close')?.click()`);

// 9) 退出室内
await evalExpr(`document.querySelector('.interior-exit')?.click()`);
await wait(1600);
log('EXIT_INTERIOR', await snapshot());

// 10) 刷新页面，验证基础城市恢复
await send('Page.reload');
await wait(9000);
log('RELOAD', await snapshot());
await shot('m2-06-reload');

const critical = logs.filter((l) => l.type === 'error' || l.type === 'warning');
log('CONSOLE_ERRORS', critical);
log('PAGE_ERRORS', errors);
fs.writeFileSync(`${OUT}/m2-report.json`, JSON.stringify(report, null, 2));
ws.close();
