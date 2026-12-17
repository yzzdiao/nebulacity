/**
 * M5.8.2 — 隔离测试页入口：只挂载 SummonersRiftWorld，不触碰生产 App 路由。
 * 通过 /rift-test.html 访问（Vite dev）。
 */
import { StrictMode, useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { SummonersRiftWorld } from './scene/rift/SummonersRiftWorld';
import { RIFT_MAP_LAYOUT } from './scene/rift/map-layout.config';

function RiftTestApp() {
  const [hint, setHint] = useState('等待加载…');
  const urlParam = new URLSearchParams(window.location.search).get('url') ?? undefined;
  const startedRef = useRef<number>(performance.now());
  useEffect(() => {
    const el = document.getElementById('rift-hud');
    if (el) el.textContent = `M5.8.2 隔离测试页 · GLB=${urlParam ?? RIFT_MAP_LAYOUT.assets.glbUrl}`;
  }, [urlParam]);
  return (
    <div style={{ width: '100vw', height: '100vh', position: 'relative' }}>
      <SummonersRiftWorld
        url={urlParam}
        onStateChange={(s) => {
          if (s.phase === 'loading') setHint('加载中…');
          else if (s.phase === 'error') setHint('失败：' + s.error);
          else {
            const ms = Math.round(performance.now() - startedRef.current);
            setHint(
              s.stats
                ? `OK · ${ms}ms · meshes ${s.stats.meshCount} / verts ${s.stats.vertexCount} / mats ${s.stats.materialCount} / XZ ${s.stats.extentX.toFixed(0)}×${s.stats.extentZ.toFixed(0)}`
                : 'OK',
            );
          }
        }}
      />
      <div
        id="rift-status"
        style={{
          position: 'absolute',
          right: 12,
          top: 12,
          color: '#cfe3ff',
          font: '12px monospace',
          background: 'rgba(10,16,32,0.85)',
          padding: '6px 10px',
          borderRadius: 6,
          border: '1px solid rgba(120,160,255,0.35)',
        }}
      >
        {hint}
      </div>
    </div>
  );
}

const rootEl = document.getElementById('rift-root');
if (rootEl) {
  createRoot(rootEl).render(
    <StrictMode>
      <RiftTestApp />
    </StrictMode>,
  );
}
