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

/**
 * 知识点详情（M2 起的只读视图 + M5.5 的入口）。
 *
 * **M5.5 改动**：末尾那句「学习进度系统尚未接入」已换成真实的入口按钮。
 * 详情本身仍然是只读的 —— 学习写入（线索、答题、复习）在 `LearningPanel` 里，
 * 由一个 `nodeRef` 打通。这样「看知识」与「练知识」是两条路径，不会在同一个
 * 弹层里既读又写（§七 第 5 条：导航态与学习态分离）。
 */
export function KnowledgeDetail({
  node,
  onClose,
  onStartLearning,
}: {
  node: KnowledgeNode;
  onClose: () => void;
  /** 打开学习闭环并定位到这个节点。未接入时不传。 */
  onStartLearning?: (nodeRef: string) => void;
}) {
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
        <div className="knowledge-detail__foot">
          {onStartLearning ? (
            <button className="learn-btn" onClick={() => onStartLearning(node.id)}>
              进入学习闭环
            </button>
          ) : (
            <span className="knowledge-detail__note">学习闭环需要先打开一个已生成的布局（?layout=lay-…）。</span>
          )}
        </div>
      </section>
    </div>
  );
}
