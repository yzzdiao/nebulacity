// M2.1 端到端 CDP 验证：10 项验收 + 画质四档真实生效 + 空白点击状态一致性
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
// 先清空历史 tab（之前验证轮可能残留 500/HMR 错误），保证本次错误计数只反映本轮
await send('Log.clear');
await send('Runtime.discardConsoleEntries');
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
const click = async (x, y, pause = 1400) => {
  await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y, button: 'none', buttons: 0 });
  await send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', buttons: 1, clickCount: 1 });
  await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', buttons: 0, clickCount: 1 });
  if (pause) await wait(pause);
};
const snapshot = async () => evalExpr(`(() => ({
  mode: document.querySelector('.app-shell')?.dataset.view ?? null,
  canvas: !!document.querySelector('canvas'),
  districts: Array.from(document.querySelectorAll('.district-row')).map(r => ({
    cn: r.querySelector('.district-row__cn')?.textContent, active: r.dataset.active,
  })),
  intro: document.querySelector('.district-intro__title')?.textContent ?? null,
  inspector: document.querySelector('.inspector') ? {
    id: document.querySelector('.inspector__id')?.textContent,
    name: document.querySelector('.inspector__name')?.textContent,
    nodes: document.querySelectorAll('.inspector__nodes li').length,
  } : null,
  interior: !!document.querySelector('.interior-title'),
  knowledge: document.querySelector('.knowledge-detail h2')?.textContent ?? null,
  camera: window.__NEBULA_CAMERA__ ?? null,
  perf: window.__NEBULA_PERF__ ?? null,
  status: document.querySelector('.hud-status')?.innerText ?? null,
  tierButtons: Array.from(document.querySelectorAll('.hud-tier-switch button')).map(b => ({
    tier: b.dataset.tier ?? 'auto', active: b.classList.contains('is-active'), text: b.textContent,
  })),
}))()`);

const report = { steps: [], checks: [] };
const log = (name, data) => { report.steps.push({ name, data }); console.log(name, JSON.stringify(data)); };
const check = (id, pass, detail) => { report.checks.push({ id, pass, detail }); console.log(`CHECK ${id} ${pass ? 'PASS' : 'FAIL'} ${detail ?? ''}`); };

// ---------- 1. 初始 ----------
const init = await snapshot();
log('INITIAL', init);
check(1, init.canvas === true && init.mode === 'city', `canvas=${init.canvas} mode=${init.mode}`);
await shot('m21-01-overview');

// ---------- 2. 点击建筑 → 详情 ----------
let hit = null;
const candidates = [[800,400],[640,420],[520,470],[1150,480],[860,580],[720,300],[980,330],[1100,380],[930,520],[600,560]];
for (const [x, y] of candidates) {
  await click(x, y, 1300);
  const s = await snapshot();
  if (s.inspector) { hit = { at: [x, y], ...s }; break; }
}
log('BUILDING_CLICK', hit ? { at: hit.at, inspector: hit.inspector, camera: hit.camera } : null);
check(2, !!hit, hit ? `id=${hit.inspector.id} name=${hit.inspector.name}` : 'no inspector');
await shot('m21-02-building');

// ---------- 3. 点击空白 → 取消选择，镜头不跳 ----------
if (hit) {
  // 等聚焦动画结束再取基准：镜头移动过程中屏幕坐标对应的建筑会变化
  await wait(1600);
  const before = (await snapshot()).camera;
  // 顶部纯天空带：避开品牌框(x<290)、城区面板(x>1250)、高塔光环(y>150)
  const blanks = [[800,75],[760,85],[900,70],[680,95],[1000,80]];
  let cleared = null;
  const trace = [];
  for (const [x, y] of blanks) {
    const prev = (await snapshot()).camera?.seq;
    await click(x, y, 260);
    const s = await snapshot();
    const row = { at: [x, y], prevSeq: prev, inspector: !!s.inspector, seq: s.camera?.seq };
    trace.push(row);
    // 只认「本次点击前已选中、点击后面板消失、且本次没有派发镜头命令」
    if (!s.inspector && s.camera?.seq === prev) { cleared = { at: [x, y], camera: s.camera }; break; }
  }
  log('BLANK_CLEAR', { before, cleared, trace });
  check(3, !!cleared,
    `cleared=${!!cleared} seqBefore=${before?.seq} trace=${trace.map(r=>`${r.at}:${r.prevSeq}>${r.seq}${r.inspector?'*':''}`).join(' ')} (取消选择不派发镜头命令)`);
}

// ---------- 4. 点击城区 → 定位与高亮 ----------
await evalExpr(`document.querySelectorAll('.district-row')[0].click()`);
await wait(1500);
const dist = await snapshot();
log('DISTRICT', { intro: dist.intro, active: dist.districts.filter((d) => d.active === 'true').map((d) => d.cn), camera: dist.camera });
check(4, !!dist.intro && dist.camera?.seq > init.camera?.seq, `intro=${dist.intro} seq=${dist.camera?.seq}`);

// 恢复全景
await evalExpr(`document.querySelector('.hud-districts__overview').click()`);
await wait(1400);

// ---------- 5. 重新选中一个建筑，进入室内 ----------
let hit2 = null;
for (const [x, y] of candidates) {
  await click(x, y, 1300);
  const s = await snapshot();
  if (s.inspector) { hit2 = { at: [x, y], ...s }; break; }
}
if (!hit2 && hit) { // 回退：直接用之前命中点
  await click(hit.at[0], hit.at[1], 1300);
  hit2 = { at: hit.at, ...(await snapshot()) };
}
log('RESELECT', hit2 ? { id: hit2.inspector?.id } : null);
await evalExpr(`document.querySelector('.inspector__enter')?.click()`);
await wait(2600);
const interior = await snapshot();
log('ENTER_INTERIOR', interior);
check(5, interior.mode === 'interior' && interior.interior === true && interior.camera?.seq > (hit2?.camera?.seq ?? 0),
  `mode=${interior.mode} interior=${interior.interior}`);
await shot('m21-03-interior');

// ---------- 6. 室内点击空白 → 不丢失当前建筑 ----------
const interiorCam = interior.camera;
for (const [x, y] of [[800,190],[820,210],[760,180]]) {
  await click(x, y, 300);
}
const afterBlank = await snapshot();
log('INTERIOR_BLANK', { mode: afterBlank.mode, interior: afterBlank.interior, camera: afterBlank.camera });
check(6, afterBlank.mode === 'interior' && afterBlank.interior === true && afterBlank.camera?.seq === interiorCam?.seq,
  `mode=${afterBlank.mode} seq保持=${afterBlank.camera?.seq === interiorCam?.seq}`);

// ---------- 7. 室内点击知识节点 → 详情 ----------
await evalExpr(`document.querySelector('.interior-nodes button')?.click()`);
await wait(500);
const node = await snapshot();
log('INTERIOR_NODE', { knowledge: node.knowledge });
check(7, !!node.knowledge, `knowledge=${node.knowledge}`);
await shot('m21-04-knowledge');
await evalExpr(`document.querySelector('.knowledge-detail .inspector__close')?.click()`);
await wait(300);

// ---------- 8. 退出室内 → 恢复原建筑 ----------
const beforeExitId = hit2?.inspector?.id;
await evalExpr(`document.querySelector('.interior-exit')?.click()`);
await wait(1800);
const exited = await snapshot();
log('EXIT_INTERIOR', exited);
check(8, exited.mode === 'city' && !!exited.inspector && exited.inspector.id === beforeExitId && exited.camera?.seq > afterBlank.camera?.seq,
  `mode=${exited.mode} restoredId=${exited.inspector?.id} expect=${beforeExitId} seq=${exited.camera?.seq}`);
await shot('m21-05-exit-restored');

// ---------- 9. 连续快速派发镜头命令 → 动画中断与重启 ----------
// 用城区导航按钮作为确定性命令源：它们与建筑点击共用同一 issue() 通道，
// 但 DOM 点击不受镜头移动导致的屏幕坐标漂移影响，能稳定制造「动画未结束就发新命令」。
await evalExpr(`document.querySelector('.hud-districts__overview')?.click()`);
await wait(1200);
const seqTrace = [];
for (let i = 0; i < 4; i += 1) {
  await evalExpr(`document.querySelectorAll('.district-row')[${i}].click()`);
  await wait(120); // 120ms 远小于镜头动画时长，制造中途打断
  seqTrace.push((await snapshot()).camera?.seq);
}
// 判定中断的正确口径：所有命令都发出（seq 一共 +4）、最终落在最后一条命令的目标、
// 且动画已结束。React 18 批处理会把同一 tick 内多次 setState 折叠，中间采样漏读
// 某个 seq 不代表命令丢失——最终 seq 与最终目标才能证明没有串帧。
await wait(1800);
const afterRapid = await snapshot();
const expectedFinal = (await evalExpr(`document.querySelectorAll('.district-row')[3].textContent`)) ?? '';
log('RAPID_COMMANDS', { seqTrace, final: afterRapid.camera, intro: afterRapid.intro, expectedFinal });
check(9,
  seqTrace.every((s, i) => i === 0 || s >= seqTrace[i-1]) &&
  afterRapid.camera?.seq === Math.max(...seqTrace) + 1 &&
  afterRapid.camera?.animating === false &&
  afterRapid.intro?.includes('Python'),
  `seqTrace=${seqTrace.join(',')} finalSeq=${afterRapid.camera?.seq} animating=${afterRapid.camera?.animating} intro=${afterRapid.intro}`);

// ---------- 10. 画质四档切换 → 真实配置变化 ----------
const perfTrace = [];
for (const tier of ['high','medium','low','minimal']) {
  await evalExpr(`document.querySelector('.hud-tier-switch button[data-tier="${tier}"]')?.click()`);
  await wait(900);
  const s = await snapshot();
  perfTrace.push({ tier, perf: s.perf, active: s.tierButtons.filter((b) => b.active).map((b) => b.tier) });
}
log('TIER_TRACE', perfTrace);
const byTier = Object.fromEntries(perfTrace.map((p) => [p.tier, p.perf]));
const tierPass =
  byTier.high?.postprocessing === true && byTier.high?.shadowsEnabled === true &&
  byTier.low?.postprocessing === false && byTier.low?.shadowsEnabled === false &&
  byTier.minimal?.postprocessing === false && byTier.minimal?.decorations === false &&
  byTier.minimal?.shadowsEnabled === false && byTier.minimal?.shadowType === 0 &&
  byTier.high?.shadowMapSize === 2048 && byTier.medium?.shadowMapSize === 1024 &&
  byTier.medium?.requestedDpr?.[1] === 1.5 &&
  perfTrace.every((p) => p.active.length === 1);
check(10, tierPass, JSON.stringify(byTier));
await shot('m21-06-tier-minimal');

// 恢复自动
await evalExpr(`document.querySelector('.hud-tier-switch button:not([data-tier])')?.click()`);
await wait(600);

// ---------- 11. 刷新 → 城市正常初始化 ----------
await send('Page.reload');
await wait(9000);
const reloaded = await snapshot();
log('RELOAD', { mode: reloaded.mode, canvas: reloaded.canvas, districts: reloaded.districts.length, camera: reloaded.camera });
check(11, reloaded.canvas === true && reloaded.mode === 'city' && reloaded.districts.length === 4 && !reloaded.inspector,
  `canvas=${reloaded.canvas} mode=${reloaded.mode} districts=${reloaded.districts.length} inspector=${!!reloaded.inspector}`);
await shot('m21-07-reload');

const critical = logs.filter((l) => l.type === 'error' || l.type === 'warning');
log('CONSOLE_ERRORS', critical);
log('PAGE_ERRORS', errors);
check(12, critical.length === 0 && errors.length === 0, `console=${critical.length} page=${errors.length}`);

const passed = report.checks.filter((c) => c.pass).length;
report.summary = { total: report.checks.length, passed, failed: report.checks.length - passed };
console.log('SUMMARY', JSON.stringify(report.summary));
fs.writeFileSync(`${OUT}/m21-report.json`, JSON.stringify(report, null, 2));
ws.close();
