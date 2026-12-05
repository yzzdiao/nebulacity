// CDP 验证：正常态无 Mock 角标 / 后端不可用错误态 / 重试恢复。
import fs from 'node:fs';
const CDP = 'http://127.0.0.1:9333';
const OUT = 'D:/AIHarness/NebulaCity/apps/web/.shots';
const tabs = await (await fetch(`${CDP}/json/list`)).json();
const page = tabs.find((t) => t.type === 'page');
if (!page) throw new Error('no page tab');
const ws = new WebSocket(page.webSocketDebuggerUrl);
let seq = 0; const pending = new Map(); const errors = [];
ws.onmessage = (e) => {
  const m = JSON.parse(e.data);
  if (m.id && pending.has(m.id)) { const p = pending.get(m.id); pending.delete(m.id); m.error ? p.reject(new Error(JSON.stringify(m.error))) : p.resolve(m.result); }
  if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails.text);
  if (m.method === 'Log.entryAdded' && m.params.entry.level === 'error') errors.push('[log] ' + m.params.entry.text);
};
await new Promise((r) => (ws.onopen = r));
const send = (method, params = {}) => { const id = ++seq; ws.send(JSON.stringify({ id, method, params })); return new Promise((resolve, reject) => pending.set(id, { resolve, reject })); };
const ev = async (expression) => { const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true }); return r.exceptionDetails ? { error: r.exceptionDetails.text } : r.result.value; };
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
await send('Runtime.enable'); await send('Log.enable'); await send('Page.enable'); await send('Network.enable');

// A) 正常态：清除屏蔽，加载，确认无 Mock 角标 + 真实数据
await send('Network.setBlockedURLs', { urls: [] });
await send('Page.navigate', { url: 'http://127.0.0.1:5273/' });
await wait(7000);
const normal = await ev(`(() => ({
  canvas: !!document.querySelector('canvas'),
  mockBadge: !!document.querySelector('.mock-badge'),
  serverState: !!document.querySelector('.server-state'),
  brand: document.querySelector('.hud-brand')?.innerText ?? null,
  objCount: (document.querySelector('.hud-status')?.innerText.match(/OBJ\\n(\\d+)/)||[])[1] ?? null,
}))()`);
console.log('NORMAL', JSON.stringify(normal));

// B) 后端不可用：屏蔽 8000 端口 API，重载 → 错误态
await send('Network.setBlockedURLs', { urls: ['*127.0.0.1:8000*'] });
await send('Page.reload', { ignoreCache: true });
await wait(5000);
const down = await ev(`(() => ({
  canvas: !!document.querySelector('canvas'),
  errState: document.querySelector(".server-state[data-state='error']")?.innerText ?? null,
  retryBtn: !!document.querySelector('.server-state button'),
}))()`);
console.log('BACKEND_DOWN', JSON.stringify(down));
fs.writeFileSync(`${OUT}/verify_backend_down.png`, Buffer.from((await send('Page.captureScreenshot', { format: 'png' })).data, 'base64'));

// C) 解除屏蔽 + 点重试 → 恢复 ready
await send('Network.setBlockedURLs', { urls: [] });
await ev(`document.querySelector('.server-state button')?.click()`);
await wait(6000);
const recovered = await ev(`(() => ({
  canvas: !!document.querySelector('canvas'),
  errState: !!document.querySelector(".server-state[data-state='error']"),
  brand: document.querySelector('.hud-brand')?.innerText ?? null,
}))()`);
console.log('RECOVERED', JSON.stringify(recovered));
fs.writeFileSync(`${OUT}/verify_recovered.png`, Buffer.from((await send('Page.captureScreenshot', { format: 'png' })).data, 'base64'));
console.log('PAGE_ERRORS', JSON.stringify(errors));
ws.close();
