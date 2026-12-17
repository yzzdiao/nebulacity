/**
 * M5.8.2 / M5.8.3 — 隔离测试页入口：只挂载 SummonersRiftWorld，不触碰生产 App 路由。
 * 通过 /rift-test.html 访问（Vite dev）。
 *
 * 可选查询参数：
 *   ?url=/assets/summoners-rift/xxx.glb     覆盖 GLB 地址（含错误分支测试）
 *   ?regions=BLUETOP_JG,RIVER              按需只显示指定区域（见 environmentRegions.ts）
 */
import { StrictMode, useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { SummonersRiftWorld } from './scene/rift/SummonersRiftWorld';
import { RIFT_MAP_LAYOUT } from './scene/rift/map-layout.config';

function RiftTestApp() {
  const [hint, setHint] = useState('等待加载…');
  const params = new URLSearchParams(window.location.search);
  const urlParam = params.get('url') ?? undefined;
  const regionsParam = params.get('regions');
  const visibleRegions = regionsParam
    ? regionsParam.split(',').map((s) => s.trim()).filter(Boolean)
    : null;
  const startedRef = useRef<number>(performance.now());
  const loadedMsRef = useRef<number | null>(null);

  useEffect(() => {
    const el = document.getElementById('rift-hud');
    if (el) {
      el.textContent = `M5.8.3 环境场景隔离测试页 · GLB=${urlParam ?? RIFT_MAP_LAYOUT.assets.glbUrl} · regions=${regionsParam ?? 'ALL'}`;
    }
  }, [urlParam, regionsParam]);

  return (
    <div style={{ width: '100vw', height: '100vh', position: 'relative' }}>
      <SummonersRiftWorld
        url={urlParam}
        visibleRegions={visibleRegions}
        onStateChange={(s) => {
          if (s.phase === 'loading') {
            setHint('加载中…');
          } else if (s.phase === 'error') {
            setHint('失败：' + s.error);
          } else {
            if (loadedMsRef.current === null) {
              loadedMsRef.current = Math.round(performance.now() - startedRef.current);
            }
            const ms = loadedMsRef.current;
            const base = s.stats
              ? `OK · ${ms}ms · meshes ${s.stats.meshCount} / verts ${s.stats.vertexCount} / mats ${s.stats.materialCount} / XZ ${s.stats.extentX.toFixed(0)}×${s.stats.extentZ.toFixed(0)}`
              : 'OK';
            const met = s.metrics
              ? ` · calls ${s.metrics.drawCalls} / tris ${s.metrics.triangles}`
              : '';
            setHint(base + met);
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