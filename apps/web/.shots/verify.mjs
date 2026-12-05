// CDP 验证脚本：连到 headless Chrome，收集 console/pageerror，模拟旋转/缩放/点击，取截图。
import fs from 'node:fs';

const CDP = 'http://127.0.0.1:9333';
const OUT = 'D:/AIHarness/NebulaCity/apps/web/.shots';

const tabs = await (await fetch(`${CDP}/json/list`)).json();
const page = tabs.find((t) => t.type === 'page');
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
    if (msg.error) reject(new Error(JSON.stringify(msg.error)));
    else resolve(msg.result);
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
await send('Page.navigate', { url: 'http://127.0.0.1:5273/' });
await new Promise((r) => setTimeout(r, 9000));

// 1) 读取场景初始状态
const evalExpr = async (expression) => {
  const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
  if (r.exceptionDetails) return { error: r.exceptionDetails.text };
  return r.result.value;
};

const initial = await evalExpr(`(() => ({
  canvas: !!document.querySelector('canvas'),
  ctx: (()=>{const c=document.querySelector('canvas'); if(!c) return null; const gl=c.getContext('webgl2')||c.getContext('webgl'); return gl ? {w:c.width,h:c.height,ver:gl.getParameter(gl.VERSION)} : null;})(),
  brand: document.querySelector('.hud-brand')?.innerText ?? null,
  stats: document.querySelector('.hud-status')?.innerText ?? null,
  inspector: !!document.querySelector('.inspector'),
}))()`);
console.log('INITIAL', JSON.stringify(initial));

// 2) 旋转：鼠标拖拽
await send('Input.dispatchMouseEvent', { type: 'mousePressed', x: 800, y: 450, button: 'left', buttons: 1, clickCount: 1 });
for (let i = 1; i <= 12; i++) {
  await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: 800 + i * 24, y: 450 + i * 4, button: 'none', buttons: 1 });
  await new Promise((r) => setTimeout(r, 30));
}
await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: 1088, y: 498, button: 'left', buttons: 0, clickCount: 1 });
await new Promise((r) => setTimeout(r, 1200));

// 3) 缩放：滚轮
await send('Input.dispatchMouseEvent', { type: 'mouseWheel', x: 800, y: 450, deltaX: 0, deltaY: -420 });
await new Promise((r) => setTimeout(r, 1200));
const afterOrbit = await evalExpr(`(() => ({ stats: document.querySelector('.hud-status')?.innerText ?? null }))()`);
console.log('AFTER_ORBIT', JSON.stringify(afterOrbit));

// 4) 点击建筑：直接用 React 状态无法外部触发；用 CDP 派发真实点击，扫几个候选屏幕点
let clickResult = null;
const candidates = [[800, 400], [520, 470], [1150, 480], [860, 580], [720, 300], [980, 330], [400, 500]];
for (const [x, y] of candidates) {
  await send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', buttons: 1, clickCount: 1 });
  await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', buttons: 0, clickCount: 1 });
  await new Promise((r) => setTimeout(r, 500));
  const ins = await evalExpr(`(() => ({
    open: !!document.querySelector('.inspector'),
    id: document.querySelector('.inspector__id')?.textContent ?? null,
    name: document.querySelector('.inspector__name')?.textContent ?? null,
  }))()`);
  if (ins.open) { clickResult = { at: [x, y], ...ins }; break; }
}
console.log('CLICK', JSON.stringify(clickResult));

const screenshot = await send('Page.captureScreenshot', { format: 'png' });
fs.writeFileSync(`${OUT}/verify.png`, Buffer.from(screenshot.data, 'base64'));

const critical = logs.filter((l) => l.type === 'error' || l.type === 'warning');
console.log('CONSOLE_ERRORS', JSON.stringify(critical));
console.log('PAGE_ERRORS', JSON.stringify(errors));
console.log('ALL_LOG_COUNT', logs.length);
ws.close();
