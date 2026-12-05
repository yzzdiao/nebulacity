import { useState } from 'react';
import type { BuildingSpec, KnowledgeNode } from '@/types/city';
import { districtLabelFor, accentOfDistrict } from '@/data/runtimeDistricts';

const STATUS_LABEL: Record<BuildingSpec['masteryStatus'], string> = {
  'mastered': '已掌握',
  'learning': '学习中',
  'not-started': '未开始',
};

export interface InspectorProps {
  spec: BuildingSpec;
  onClose: () => void;
  onEnter: () => void;
  onSelectNode: (id: string) => void;
  /** M3.3.1 P1-3：优先用建筑详情接口返回的真实关联节点（按 order_index），
   *  详情未到时才用 world 缓存兜底。由 App 计算后传入，保证关联变更可见。 */
  nodes: KnowledgeNode[];
}

/**
 * 建筑详情面板：M2 任务三。
 * 科幻玻璃质感沿用 .hud-panel 设计语言；知识点可点击展开（只读展示，进度系统未实现）。
 */
export function Inspector({ spec, onClose, onEnter, onSelectNode, nodes }: InspectorProps) {
  const [expanded, setExpanded] = useState(true);
  const accent = accentOfDistrict(spec.districtId);

  return (
    <section className="hud-panel inspector" key={spec.id} style={{ '--accent': accent } as React.CSSProperties}>
      <button className="inspector__close" onClick={onClose} aria-label="关闭详情">
        ×
      </button>

      <div className="inspector__id">BUILDING ID · {spec.id}</div>
      <h2 className="inspector__name">{spec.name}</h2>
      <div className="inspector__tags">
        <span className="inspector__kind">{spec.type}</span>
        <span className="inspector__status" data-status={spec.masteryStatus}>
          {STATUS_LABEL[spec.masteryStatus]}
        </span>
      </div>

      <div className="inspector__section">
        <div className="inspector__label">所属城区</div>
        <div className="inspector__value">{districtLabelFor(spec.districtId)}</div>
      </div>

      <div className="inspector__section">
        <div className="inspector__label">知识简介</div>
        <p className="inspector__desc">{spec.description}</p>
      </div>

      <div className="inspector__section">
        <button className="inspector__section-head" onClick={() => setExpanded((v) => !v)}>
          <span>包含知识点</span>
          <span className="inspector__count">{nodes.length}</span>
          <span className="inspector__chevron">{expanded ? '⌄' : '›'}</span>
        </button>
        {expanded && (
          <ul className="inspector__nodes">
            {nodes.map((n, i) => (
              <li key={n.id}>
                <button onClick={() => onSelectNode(n.id)}>
                  <span className="inspector__node-idx">{String(i + 1).padStart(2, '0')}</span>
                  <span className="inspector__node-title">{n.title}</span>
                  <span className="inspector__node-cat">{n.category}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      <button className="inspector__enter" onClick={onEnter}>
        <span>进入建筑</span>
        <span>→</span>
      </button>

      <div className="inspector__meta">
        <span>HEIGHT {spec.height}u</span>
        <span>{spec.footprint.width}×{spec.footprint.depth}u</span>
        <span>X {spec.position[0]} · Z {spec.position[1]}</span>
      </div>
    </section>
  );
}
