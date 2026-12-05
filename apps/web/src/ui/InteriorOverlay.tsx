import type { BuildingSpec } from '@/types/city';

export interface InteriorOverlayProps {
  spec: BuildingSpec | null;
  nodeCount: number;
  onExit: () => void;
  onSelectNode: (id: string) => void;
}

/** 建筑内部空间 HUD：返回按钮 + 空间标识 + 操作提示 + 知识节点快捷入口 */
export function InteriorOverlay({ spec, nodeCount, onExit, onSelectNode }: InteriorOverlayProps) {
  return (
    <>
      <button className="interior-exit" onClick={onExit}>
        <span>←</span> 返回 AGENT CITY
      </button>

      <div className="hud-panel interior-title">
        <div className="interior-title__eyebrow">INTERIOR SPACE · {spec?.id ?? '—'}</div>
        <h2>{spec?.name ?? '建筑内部'}</h2>
        <p>中央知识装置已激活 · 点击悬浮知识点查看详情</p>
      </div>

      {spec && (
        <div className="hud-panel interior-nodes">
          <p className="hud-section-title">
            <span>知识交互点</span>
            <span>{nodeCount}</span>
          </p>
          {spec.knowledgeNodeIds.map((id, i) => (
            <button key={id} onClick={() => onSelectNode(id)}>
              <span>{String(i + 1).padStart(2, '0')}</span>
              {id.replace(/^.*-kn-/, 'NODE ')}
            </button>
          ))}
        </div>
      )}
    </>
  );
}
