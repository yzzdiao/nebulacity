import type { KnowledgeNode } from '@/types/city';

const DIFFICULTY_LABEL: Record<KnowledgeNode['difficulty'], string> = {
  foundation: '基础',
  intermediate: '进阶',
  advanced: '高级',
};

const DIFFICULTY_COLOR: Record<KnowledgeNode['difficulty'], string> = {
  foundation: '#34e0c8',
  intermediate: '#4f9dff',
  advanced: '#8f6bff',
};

/** 知识点详情：只读展示，明确不写入学习进度（M2 工程约束 8） */
export function KnowledgeDetail({ node, onClose }: { node: KnowledgeNode; onClose: () => void }) {
  return (
    <div className="knowledge-detail-backdrop" onClick={onClose}>
      <section
        className="hud-panel knowledge-detail"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-label={`知识点：${node.title}`}
      >
        <button className="inspector__close" onClick={onClose} aria-label="关闭知识详情">
          ×
        </button>
        <div className="knowledge-detail__eyebrow">KNOWLEDGE NODE · {node.id}</div>
        <h2>{node.title}</h2>
        <div className="knowledge-detail__tags">
          <span>{node.category}</span>
          <span style={{ color: DIFFICULTY_COLOR[node.difficulty], borderColor: DIFFICULTY_COLOR[node.difficulty] }}>
            {DIFFICULTY_LABEL[node.difficulty]}
          </span>
        </div>
        <p className="knowledge-detail__summary">{node.summary}</p>
        <div className="knowledge-detail__label">关键点</div>
        <ul>
          {node.keyPoints.map((p, i) => (
            <li key={i}>{p}</li>
          ))}
        </ul>
        <div className="knowledge-detail__note">静态知识展示 · 学习进度系统尚未接入</div>
      </section>
    </div>
  );
}
