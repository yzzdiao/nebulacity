import type { DistrictId, KnowledgeNode, KnowledgeDifficulty } from '@/types/city';

/**
 * 知识节点目录 —— 静态演示内容。
 * M2 明确「不要伪造已经实现的知识学习功能」：这里只有可查看的知识卡片，
 * 不写入任何学习进度，也不宣称已接入真实课程系统。
 */
type NodeSeed = [title: string, category: string, summary: string, difficulty: KnowledgeDifficulty, points: string[]];

const SEEDS: Record<DistrictId | 'core', NodeSeed[]> = {
  core: [
    ['AI 系统工程全景', '架构', '把模型、检索、工具、编排与产品层放在一张图中理解，建立全局坐标。', 'foundation', ['模型只是组件之一', '围绕数据流设计系统', '先确定契约再选实现']],
    ['知识宫殿与空间记忆', '记忆', '用空间位置编码抽象知识，把知识点挂到城市建筑上形成可 navigation 的检索结构。', 'intermediate', ['位置即索引', '层级对应抽象层级', '主动回忆优于重复阅读']],
    ['评估驱动开发', '工程', '先把验收标准写成可测量指标，再实现功能，避免"看起来做完了"。', 'intermediate', ['定义可证伪指标', '端到端优先于单测', '记录未验证项']],
    ['技术选型取舍', '架构', '同一目标有多种实现，决策时写清约束、代价与回滚路径。', 'advanced', ['约束先于偏好', '成本含维护成本', '保留可逆性']],
    ['面试表达结构', '表达', '用"问题—约束—方案—取舍—结果"五段式讲清一个项目。', 'intermediate', ['先给结论', '用数字支撑', '主动说明局限']],
    ['上下文工程', 'Agent', '上下文是稀缺资源：分层、裁剪、压缩与持久化决定 Agent 的长期表现。', 'advanced', ['相关性与新鲜度', '结构化优于堆叠', '写入即带使用契约']],
    ['多模态接入', '工程', '图像、语音与文本统一到同一消息协议，模型侧只处理结构化输入。', 'intermediate', ['统一消息边界', '预处理与后处理分离', '失败降级路径']],
    ['系统可观测性', '运维', '日志、指标、链路三件套是排查线上问题的地基。', 'foundation', ['结构化日志', '关键路径埋点', '可复现的 tracing']],
  ],
  'agent-architecture': [
    ['Agent Loop', 'Agent', '感知—决策—执行—观察的循环，是 Agent 与单次函数调用的根本区别。', 'foundation', ['while 循环而非一次调用', '工具结果回灌上下文', '终止条件必须显式']],
    ['Tool Calling 协议', 'Agent', '模型输出结构化调用意图，运行时执行并把 tool_call_id 对应结果写回。', 'foundation', ['name + arguments JSON', 'tool_call_id 对齐', '并行与串行调用']],
    ['Context 窗口管理', 'Agent', '在有限 token 内平衡历史、工具说明与当前任务。', 'intermediate', ['滚动摘要', '重要性打分', '超预算裁剪']],
    ['多轮状态维护', 'Agent', '会话状态、任务状态与工具状态分层，避免把全部历史塞进 prompt。', 'intermediate', ['状态外置', '增量更新', '幂等恢复']],
    ['Function Schema 设计', 'Agent', '工具描述决定模型能否正确调用：命名、参数约束与示例缺一不可。', 'intermediate', ['参数用 enum 收窄', '描述写边界条件', '返回值结构化']],
    ['规划与拆解', 'Agent', '把模糊目标拆成可验证子任务，是每个复杂 Agent 的核心能力。', 'advanced', ['先定验收再拆任务', '子任务可并行则并行', '失败可局部重试']],
    ['Reflection 模式', 'Agent', '让模型审查自己的输出并迭代，用额外一轮换取质量提升。', 'advanced', ['独立评审视角', '设置迭代上限', '成本与收益权衡']],
    ['记忆分层', 'Memory', '工作记忆、情节记忆与语义记忆各司其职，写入时带使用契约。', 'advanced', ['分层存储', '权重 × 新鲜度 × 情境', '去重只认相等或包含']],
    ['权限与工具白名单', '安全', 'Agent 能调用什么由运行时决定，不交给模型自由发挥。', 'intermediate', ['最小权限', '白名单收敛', '高危操作二次确认']],
    ['失败降级策略', '工程', '模型超时、工具报错、格式错误都要有确定性的兜底路径。', 'intermediate', ['重试有上限', '返回可解释错误', '不静默吞异常']],
    ['SSE 流式输出', '工程', '服务端逐 token 推送，让长任务有即时反馈。', 'foundation', ['text/event-stream', '断线重连', '前端增量渲染']],
    ['多 Agent 协作', 'Agent', '角色分工与消息总线让多个 Agent 协同，但需要清晰的交接协议。', 'advanced', ['角色边界', '共享状态最小化', '冲突仲裁']],
    ['Human-in-the-loop', 'Agent', '关键节点引入人工确认，把不可逆操作挡在执行前。', 'intermediate', ['确认点前置', '上下文完整呈现', '超时默认拒绝']],
    ['Prompt 版本管理', '工程', 'Prompt 是代码：需要版本、评测与回滚。', 'foundation', ['与代码同仓', '变更走评测', '保留历史版本']],
    ['工具结果压缩', 'Agent', '长工具输出会撑爆上下文，摘要后再回灌。', 'advanced', ['结构化截取', '保留关键字段', '原始结果外置']],
    ['终止与预算控制', 'Agent', '步数、token、金额三重预算防止失控循环。', 'intermediate', ['硬上限', '预算告警', '优雅退出']],
  ],
  'rag-research': [
    ['RAG 全流程', 'RAG', '文档切分、向量化、检索、重排、生成，每一步都影响最终答案质量。', 'foundation', ['离线索引与在线查询', '召回决定上限', '生成只消费上下文']],
    ['Chunking 策略', 'RAG', '切块大小与重叠度决定语义完整性，没有万能参数。', 'intermediate', ['按语义边界切', '重叠避免截断', '标题继承到块']],
    ['Embedding 模型', 'RAG', '把文本映射到向量空间，语义相近的文本距离更近。', 'foundation', ['同模型入库与查询', '维度与成本权衡', '领域适配']],
    ['pgvector 索引', 'RAG', '在 PostgreSQL 中用向量索引实现近似最近邻检索。', 'intermediate', ['HNSW 参数', 'IVFFlat 权衡', '过滤与召回一致性']],
    ['Hybrid Search', 'RAG', '向量语义召回与关键词精确召回互补，融合后更稳。', 'intermediate', ['稠密 + 稀疏', 'RRF 融合', '权重按场景调']],
    ['Rerank 重排', 'RAG', '用交叉编码器对候选块精排，把最相关的放前面。', 'advanced', ['两阶段检索', '延迟与质量权衡', 'Top-K 选择']],
    ['Query 改写', 'RAG', '把口语化问题改写成适合检索的形式，提升召回率。', 'advanced', ['多视角扩展', '指代消解', ' hyDE 假设文档']],
    ['引用溯源', 'RAG', '答案必须能指回原始文档位置，才能被验证。', 'intermediate', ['块带来源元数据', '生成时注入引用', '前端可跳转']],
    ['知识更新策略', 'RAG', '文档变更后增量更新索引，避免全量重建。', 'advanced', ['内容哈希去重', '版本化索引', '删除同步']],
    ['评测指标', 'RAG', '检索用 Recall/MRR，生成用忠实度与答案相关性。', 'intermediate', ['分开评检索与生成', '构造黄金集', '人工抽检']],
    ['Metadata 过滤', 'RAG', '按时间、部门、权限过滤候选，保证答案边界。', 'foundation', ['过滤在检索前', '元数据一致性', '权限继承']],
    ['上下文压缩', 'RAG', '检索结果过长时抽取关键句，降低噪声与成本。', 'advanced', ['抽取式压缩', '保留引用', '信息损失可控']],
    ['多跳检索', 'RAG', '复杂问题需要逐跳检索，前一步结果作为后一步查询。', 'advanced', ['迭代查询', '状态记录', '步数上限']],
    ['幻觉抑制', 'RAG', '让模型只基于给定上下文回答，并允许"不知道"。', 'intermediate', ['提示约束', '证据不足时拒答', '答案核验']],
    ['数据清洗', 'RAG', '原始文档的噪声会直接污染检索质量。', 'foundation', ['去页眉页脚', '统一编码', '结构保留']],
    ['成本与延迟优化', 'RAG', '缓存、批量与分级模型组合，把体验与成本同时守住。', 'advanced', ['查询缓存', '小模型先筛', '按难度路由']],
  ],
  'model-engineering': [
    ['Transformer 注意力', '模型', 'Q/K/V 的点积注意力让每个 token 动态聚合全局信息。', 'foundation', ['Query 找什么', 'Key 提供匹配', 'Value 承载内容']],
    ['Tokenizer 原理', '模型', '文本先切分成 token，模型的世界只有整数 ID。', 'foundation', ['BPE 合并', '词表大小', '中英文切分差异']],
    ['位置编码', '模型', '自注意力本身无序，位置信息必须显式注入。', 'intermediate', ['绝对与相对', 'RoPE 旋转', '外推长度']],
    ['KV Cache', '模型', '自回归生成时缓存历史键值，避免重复计算。', 'intermediate', ['显存随长度增长', '解码加速', '批处理权衡']],
    ['微调与 LoRA', '模型', '用低秩矩阵近似全参数更新，显著降低成本。', 'advanced', ['冻结主干', '秩与 alpha', '适用场景']],
    ['RLHF 基础', '模型', '人类反馈通过奖励模型对齐模型行为。', 'advanced', ['偏好数据', '奖励模型', 'PPO 稳定性']],
    ['推理参数', '模型', 'temperature、top_p、max_tokens 决定输出随机性与长度。', 'foundation', ['温度控制分布', '核采样', '停止条件']],
    ['模型路由', '工程', '按任务难度选择不同模型，在质量与成本间动态分配。', 'intermediate', ['难度分类', '降级路径', '延迟预算']],
    ['量化', '工程', '降低权重精度换取更小的显存与更快推理。', 'intermediate', ['INT8 / INT4', '精度损失', '硬件支持']],
    ['结构化输出', '工程', '用 JSON Schema 约束模型输出，让结果可被程序消费。', 'intermediate', ['Schema 定义', '校验与重试', '类型对齐']],
    ['Embedding 与 Rerank 模型', '模型', '两类模型职责不同：一个做粗召回，一个做精排序。', 'foundation', ['双塔 vs 交叉编码', '向量维度', '延迟差异']],
    ['模型评测', '工程', '用固定测试集与人工抽检结合，避免凭感觉调参。', 'intermediate', ['基准集', 'A/B 对照', '回归检测']],
    ['上下文长度限制', '模型', '长上下文不等于有效上下文，中间信息容易被忽略。', 'advanced', ['Lost in the middle', '关键信息前置', '分块处理']],
    ['流式生成', '工程', '逐 token 返回改善感知延迟，但要处理中断与错误。', 'foundation', ['首 token 时间', '客户端拼接', '取消请求']],
    ['提示词工程', '工程', '清晰的角色、任务、约束与示例，比玄学咒语更可靠。', 'foundation', ['结构化段落', '少样本示例', '明确输出格式']],
    ['多模型一致性', '工程', '同一 prompt 在不同模型上表现不同，要逐模型验证。', 'advanced', ['模型差异表', '回归测试', '版本锁定']],
  ],
  'python-backend': [
    ['FastAPI 路由设计', '后端', '用清晰的路径与动词表达资源操作，自动生成 OpenAPI 文档。', 'foundation', ['REST 语义', 'Pydantic 校验', '依赖注入']],
    ['Pydantic 模型', '后端', '类型即校验：请求与响应都由 schema 定义。', 'foundation', ['类型约束', '序列化规则', '错误信息']],
    ['异步编程', '后端', 'async/await 让 I/O 密集任务并发，CPU 密集仍需另辟路径。', 'intermediate', ['事件循环', '阻塞调用陷阱', '并发上限']],
    ['PostgreSQL 基础', '数据', '事务、索引与连接管理是后端稳定性的地基。', 'foundation', ['ACID', 'B-tree 索引', '连接池']],
    ['JSON 与反序列化', '后端', '边界处做严格校验，内部用强类型对象流转。', 'foundation', ['边界校验', '类型安全', '兼容旧字段']],
    ['JWT 认证', '后端', '无状态令牌携带身份声明，签名保证不可篡改。', 'intermediate', ['Header/Payload/Signature', '过期与刷新', '密钥管理']],
    ['SQLAlchemy ORM', '数据', '用对象映射表结构，同时保留原生 SQL 的逃生口。', 'intermediate', ['Session 生命周期', '关系加载', 'N+1 问题']],
    ['数据库迁移', '数据', 'Alembic 管理 schema 版本，保证多环境一致。', 'intermediate', ['版本链', '可逆迁移', '生产灰度']],
    ['SSE 推送', '后端', '长连接单向推送适合进度与日志流。', 'intermediate', ['响应头设置', '心跳保活', '断线处理']],
    ['任务队列', '后端', '把耗时操作移出请求链路，用后台 worker 处理。', 'advanced', ['幂等任务', '重试策略', '结果回写']],
    ['错误处理中间件', '后端', '统一异常响应格式，避免把堆栈暴露给客户端。', 'foundation', ['分层异常', '错误码', '日志关联 ID']],
    ['日志与追踪', '运维', '结构化日志配合 request id，让一次调用可被完整还原。', 'foundation', ['JSON 日志', '链路 ID', '敏感字段脱敏']],
    ['配置管理', '后端', '环境变量分层加载，区分开发、测试与生产。', 'foundation', ['配置优先级', '密钥外置', '启动校验']],
    ['API 版本化', '后端', 'URL 或请求头携带版本，让演进不破坏旧客户端。', 'intermediate', ['兼容策略', '弃用周期', '文档同步']],
    ['测试金字塔', '测试', '单测保逻辑、集成测保链路、端到端测保体验。', 'intermediate', ['测试分层', ' fixtures 隔离', '覆盖率不是目标']],
    ['部署与容器', '运维', '把运行环境固化进镜像，让"在我机器上能跑"失效。', 'intermediate', ['多阶段构建', '健康检查', '滚动更新']],
  ],
};

const ALL_NODES: KnowledgeNode[] = (Object.keys(SEEDS) as (DistrictId | 'core')[]).flatMap((districtId) =>
  SEEDS[districtId].map((seed, i) => ({
    id: `${districtId}-kn-${String(i).padStart(2, '0')}`,
    title: seed[0],
    category: seed[1],
    summary: seed[2],
    difficulty: seed[3],
    keyPoints: seed[4],
    districtId,
  })),
);

export const KNOWLEDGE_NODES: KnowledgeNode[] = ALL_NODES;

export function findKnowledgeNode(id: string): KnowledgeNode | undefined {
  return ALL_NODES.find((n) => n.id === id);
}

/** 按分区取节点池，建筑用 variant 做确定性偏移，保证同一建筑每次刷新内容一致 */
export function nodePoolFor(districtId: DistrictId | 'core'): KnowledgeNode[] {
  return ALL_NODES.filter((n) => n.districtId === districtId);
}
