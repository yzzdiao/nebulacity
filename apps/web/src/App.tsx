import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import * as THREE from 'three';
import { SceneCanvas } from '@/engine/SceneCanvas';
import { BrandHeader } from '@/ui/BrandHeader';
import { DistrictPanel } from '@/ui/DistrictPanel';
import { PerfHud } from '@/ui/PerfHud';
import { Inspector } from '@/ui/Inspector';
import { Legend } from '@/ui/Legend';
import { KnowledgeDetail } from '@/ui/KnowledgeDetail';
import { InteriorOverlay } from '@/ui/InteriorOverlay';
import { LearningPanel } from '@/ui/learning/LearningPanel';
import { dispatchNavigation } from '@/navigation/navigationStore';
import { setRuntimeDistricts } from '@/data/runtimeDistricts';
import { useCityData } from '@/state/CityDataContext';
import { useAssembledScene } from '@/state/useAssembledScene';
import {
  CITY_OVERVIEW_POSITION,
  focusBuilding,
  focusCity,
  focusDistrict,
  focusInterior,
} from '@/engine/camera/focus';
import {
  isQualityTier,
  usePerfTierDecision,
  type QualityTier,
} from '@/engine/perf/PerfGovernor';
import { publishPerf as emitPerf } from '@/engine/perf/perfStore';
import type {
  BuildingSpec,
  CameraCommand,
  DistrictBundle,
  DistrictId,
  DistrictMeta,
  KnowledgeNode,
  SceneFocus,
} from '@/types/city';
import { MATERIAL_THEMES, type MaterialThemeId } from '@/scene/materialTheme';
import type { SceneDataSource } from '@/scene/adapter';
import type { ScenePerformanceReport } from '@/scene/perfStats';
import { formatPerfReport } from '@/scene/perfStats';

/**
 * 装配模式的开关来源（M5.4）。
 *
 * 优先级：URL `?layout=lay-xxx` > `VITE_LAYOUT_ID` > 关闭。
 * **默认关闭**：没有 layout 就走旧静态城市，M2 行为零变化（§七 不重写场景）。
 * 用 URL 而不是 UI 按钮，是因为这是开发/验收期的数据源切换，不是业务功能。
 */
function readLayoutId(): string | null {
  if (typeof window === 'undefined') return null;
  const fromUrl = new URLSearchParams(window.location.search).get('layout');
  if (fromUrl) return fromUrl;
  const fromEnv = import.meta.env.VITE_LAYOUT_ID;
  return typeof fromEnv === 'string' && fromEnv.length > 0 ? fromEnv : null;
}

/** 主题覆盖：URL `?theme=neon-purple`，非法值忽略（不猜）。 */
function readTheme(): MaterialThemeId | undefined {
  if (typeof window === 'undefined') return undefined;
  const raw = new URLSearchParams(window.location.search).get('theme');
  if (!raw) return undefined;
  return (MATERIAL_THEMES as Record<string, unknown>)[raw] ? (raw as MaterialThemeId) : undefined;
}

/** 镜头聚焦时使用的固定观察方位（与当前相机位置解耦，保证多次点击结果一致） */
const FOCUS_FROM = new THREE.Vector3(...CITY_OVERVIEW_POSITION);

// 稳定空常量：避免每帧新建引用触发下游 memo 失效
const EMPTY_KNOWLEDGE_MAP = new Map<string, KnowledgeNode>();
const EMPTY_DISTRICT_LIST: DistrictBundle[] = [];
const EMPTY_DISTRICTS = {} as Record<DistrictId, DistrictMeta>;

/**
 * App —— 交互状态机 + DOM 层 UI 装配。
 *
 * 不变量（M2.1 + M3.3）：
 *  I1. viewMode==='interior' ⇒ focus.kind==='building'（渲染层再做一次派生自愈）。
 *  I2. 取消选择 = 清 focus 但不动镜头；恢复全景 = focus 回 city + 发镜头命令。两者互不混淆。
 *  I3. 镜头命令 seq 单调递增，连续点击从当前位置重起算，可任意打断。
 *  I4. 退出室内恢复原 building focus 并重新聚焦该建筑。
 *  I5. 高频性能采样不进 App state，走 perfStore 旁路，只有 PerfHud 订阅。
 *  M3.3：Server State 全权交给 useCityData（CityDataProvider），App 只消费，
 *        不再 import 静态 TS 城市数据作为生产数据源。
 */
export default function App() {
  const { scene, status, error, isMock, retry, detail, loadBuildingDetail, clearDetail } =
    useCityData();

  const [focus, setFocus] = useState<SceneFocus>({ kind: 'city' });
  const [viewMode, setViewMode] = useState<'city' | 'interior'>('city');
  const [cameraCommand, setCameraCommand] = useState<CameraCommand | null>(null);
  const [activeNodeId, setActiveNodeId] = useState<string | null>(null);
  const [panelCollapsed, setPanelCollapsed] = useState(false);
  /**
   * 学习面板开关（M5.5 Module G）。
   *
   * **默认关闭**：不打开就不发任何 `/learning/*` 请求，静态城市模式零影响。
   * 只有存在 `layoutId` 时按钮才出现 —— 没有布局就没有学习闭环可接。
   */
  const [learningOpen, setLearningOpen] = useState(false);
  const [forceTier, setForceTier] = useState<QualityTier | null>(() => {
    if (typeof window === 'undefined') return null;
    const param = new URLSearchParams(window.location.search).get('tier');
    return param && isQualityTier(param) ? param : null;
  });

  const { tier, profile, handleSample } = usePerfTierDecision(forceTier, emitPerf);

  // ---- M5.4 装配模式（默认关闭，URL/env 提供 layoutId 才开）
  const layoutId = useMemo(readLayoutId, []);
  const themeOverride = useMemo(readTheme, []);
  const [dataSource, setDataSource] = useState<SceneDataSource>(
    layoutId ? 'assembled-layout' : 'static-city',
  );
  const [scenePerf, setScenePerf] = useState<ScenePerformanceReport | null>(null);
  const [themeState, setThemeState] = useState<MaterialThemeId | undefined>(themeOverride);
  const assembled = useAssembledScene({
    layoutId: dataSource === 'assembled-layout' ? layoutId : null,
    theme: themeState,
  });
  const handleSceneReport = useCallback((report: ScenePerformanceReport) => {
    setScenePerf(report);
  }, []);

  /**
   * 装配失败自动回退静态城市。
   *
   * **为什么不静默**：回退后 `dataSource` 变回 `'static-city'`，页面顶部会显示
   * 一条原因提示 —— 让人知道「现在看到的是旧城市，不是布局」，避免把假象当验收。
   */
  useEffect(() => {
    if (dataSource === 'assembled-layout' && assembled.status === 'error') {
      setDataSource('static-city');
    }
  }, [assembled.status, dataSource]);

  const toggleTheme = useCallback(() => {
    setThemeState((prev) =>
      prev === undefined ? 'neon-purple' : prev === 'neon-purple' ? 'memory-gold' : undefined,
    );
  }, []);

  // DB 城区元数据到达后写入运行时注册表：几何/镜头/UI 标签统一取同一真源。
  useEffect(() => {
    if (scene) setRuntimeDistricts(scene.districts);
  }, [scene]);

  const seq = useRef(0);
  /** 发出镜头命令：seq 单调递增，连续点击一定是新命令 */
  const issue = useCallback((make: (s: number) => CameraCommand) => {
    seq.current += 1;
    setCameraCommand(make(seq.current));
  }, []);

  const buildings = scene?.buildings ?? [];
  const knowledgeMap = scene?.knowledgeMap ?? EMPTY_KNOWLEDGE_MAP;
  const districtList = scene?.districtList ?? EMPTY_DISTRICT_LIST;
  const districts = scene?.districts ?? EMPTY_DISTRICTS;
  const buildingCount = scene?.stats.buildingCount ?? buildings.length;

  const selectedSpec = focus.kind === 'building' ? focus.spec : null;

  /** I1 自愈：室内但 focus 不是建筑时，按城市模式渲染，绝不出现半室内半城市 */
  const effectiveViewMode = viewMode === 'interior' && focus.kind !== 'building' ? 'city' : viewMode;

  const activeDistrict = useMemo<DistrictId | 'core' | null>(() => {
    if (focus.kind === 'district') return focus.id;
    if (focus.kind === 'building') return focus.spec.districtId;
    return null;
  }, [focus]);

  /**
   * 城市模式下：
   *  - 点击建筑 → 选中 + 聚焦 + 触发详情请求（Server State 联通，带竞态防护）
   *  - 点击空白 → 取消选择（I2：不移动镜头，区别于 RESTORE 全景）
   * 室内模式下被 SceneCanvas 的 onPointerMissed 屏蔽，这里再守一道。
   */
  const handleSelect = useCallback(
    (spec: BuildingSpec | null) => {
      if (viewMode === 'interior') return;
      setActiveNodeId(null);
      if (!spec) {
        clearDetail();
        setFocus({ kind: 'city' });
        return;
      }
      setFocus({ kind: 'building', spec });
      loadBuildingDetail(spec.id);
      issue((s) => focusBuilding(s, spec, FOCUS_FROM));
    },
    [clearDetail, issue, loadBuildingDetail, viewMode],
  );

  /** 点击城区导航：定位 + 高亮 + 介绍 */
  const handlePickDistrict = useCallback(
    (id: DistrictId) => {
      setActiveNodeId(null);
      clearDetail();
      setFocus({ kind: 'district', id });
      issue((s) => focusDistrict(s, id, FOCUS_FROM));
    },
    [clearDetail, issue],
  );

  /** 恢复城市全景（I2：与取消选择明确分离） */
  const handleOverview = useCallback(() => {
    setActiveNodeId(null);
    clearDetail();
    setFocus({ kind: 'city' });
    setViewMode('city');
    issue((s) => focusCity(s));
  }, [clearDetail, issue]);

  /** 取消建筑选择：清除选中/面板，不移动镜头 */
  const handleCloseInspector = useCallback(() => {
    clearDetail();
    setFocus({ kind: 'city' });
  }, [clearDetail]);

  /** 进入建筑内部：保留 focus.spec 作为返回依据 */
  const handleEnterInterior = useCallback(() => {
    if (!selectedSpec) return;
    setActiveNodeId(null);
    setViewMode('interior');
    issue((s) => focusInterior(s));
  }, [selectedSpec, issue]);

  /** 从室内返回：恢复该建筑选中 + 城市视角聚焦（I4） */
  const handleExitInterior = useCallback(() => {
    setActiveNodeId(null);
    setViewMode('city');
    if (focus.kind === 'building') {
      setFocus({ kind: 'building', spec: focus.spec });
      issue((s) => focusBuilding(s, focus.spec, FOCUS_FROM));
    } else {
      setFocus({ kind: 'city' });
      issue((s) => focusCity(s));
    }
  }, [focus, issue]);

  const handleSelectNode = useCallback((id: string) => setActiveNodeId(id), []);
  const handleCloseNode = useCallback(() => setActiveNodeId(null), []);
  const handleTierChange = useCallback((next: QualityTier | null) => setForceTier(next), []);

  /**
   * 从知识点详情进入学习闭环。
   *
   * 两件事：把导航定位到这个 `nodeRef`（Module A），再打开学习面板。
   * 详情弹层保持打开 —— 用户可能一边看定义一边答题，关掉反而打断。
   */
  const handleStartLearning = useCallback((nodeRef: string) => {
    dispatchNavigation({ type: 'focus-node', nodeRef });
    setLearningOpen(true);
  }, []);

  const detailNode = activeNodeId
    ? detail.knowledgeNodes.find((n) => n.id === activeNodeId) ?? null
    : null;
  const activeNode = detailNode ?? (activeNodeId ? knowledgeMap.get(activeNodeId) ?? null : null);
  /** 详情请求成功时以 Server 返回为准；未到/失败时用列表 spec（world 已含全字段），保证面板不空。 */
  const detailReady = detail.status === 'ready' && detail.spec && !detail.notFound;
  const inspectorSpec = detailReady ? detail.spec : selectedSpec;
  /** P1-3：关联列表优先用详情接口返回的真实节点（关联表口径、含 order_index），
   *  详情未就绪时用 world 缓存按 id 兜底，保证面板不空且关联变更可见。 */
  const inspectorNodes = detailReady
    ? detail.knowledgeNodes
    : (inspectorSpec?.knowledgeNodeIds ?? [])
        .map((id) => knowledgeMap.get(id))
        .filter((n): n is NonNullable<typeof n> => Boolean(n));

  return (
    <div className="app-shell" data-view={effectiveViewMode}>
      <SceneCanvas
        focus={focus}
        viewMode={effectiveViewMode}
        cameraCommand={cameraCommand}
        onSelect={handleSelect}
        onSample={handleSample}
        activeNodeId={activeNodeId}
        onSelectNode={handleSelectNode}
        profile={profile}
        buildings={buildings}
        knowledgeMap={knowledgeMap}
        dataSource={dataSource}
        assembledScene={assembled.context?.data ?? null}
        onSceneReport={handleSceneReport}
      />

      <BrandHeader />
      {isMock && <div className="mock-badge">MOCK DATA</div>}

      {/* M5.4：装配模式的显式标识。没有这行，看的人分不清当前渲染的是哪套数据。 */}
      {dataSource === 'assembled-layout' && (
        <div className="scene-source" data-state={assembled.status}>
          {assembled.status === 'loading' && <p>正在装配布局 {layoutId} …</p>}
          {assembled.status === 'ready' && assembled.context && (
            <p>
              LAYOUT {assembled.context.data.sceneVersion.layoutId.slice(0, 12)} ·{' '}
              {assembled.context.data.objects.length} 对象 ·{' '}
              {assembled.context.data.diff.reuseRate !== 1
                ? `diff +${assembled.context.data.diff.added.length}/-${assembled.context.data.diff.removed.length}`
                : 'stable'}
              {assembled.validationIssues > 0 && ` · 校验问题 ${assembled.validationIssues}`}
            </p>
          )}
          {scenePerf && (
            <p className="scene-source__perf">
              {(() => {
                const f = formatPerfReport(scenePerf);
                return `DRAW ${f.drawCalls} · TRI ${f.triangles} · FPS ${f.fps} · ${f.tier}`;
              })()}
            </p>
          )}
          <button onClick={assembled.reload}>重新装配</button>
          <button onClick={toggleTheme}>切换主题</button>
        </div>
      )}

      {/* M5.5 学习闭环入口：只有存在 layoutId 才出现，静态城市模式不显示死按钮。 */}
      {layoutId && !learningOpen && (
        <button className="learn-entry" onClick={() => setLearningOpen(true)}>
          学习闭环
        </button>
      )}

      {status !== 'ready' && (
        <div className="server-state" data-state={status} role="status">
          {status === 'loading' && <p>正在从 API 加载城市数据…</p>}
          {status === 'error' && (
            <>
              <p>城市数据加载失败：{error}</p>
              <button onClick={retry}>重试</button>
            </>
          )}
          {status === 'idle' && <p>等待数据源…</p>}
        </div>
      )}
      {status === 'ready' && buildings.length === 0 && (
        <div className="server-state" data-state="empty" role="status">
          <p>城市数据集为空（0 栋建筑）。</p>
          <button onClick={retry}>重新加载</button>
        </div>
      )}

      {effectiveViewMode === 'city' ? (
        <>
          <DistrictPanel
            activeId={activeDistrict}
            activeDistrict={focus.kind === 'district' ? focus.id : null}
            collapsed={panelCollapsed}
            onToggleCollapse={() => setPanelCollapsed((v) => !v)}
            onPick={handlePickDistrict}
            onOverview={handleOverview}
            districtList={districtList}
            districts={districts}
          />
          <Legend districtList={districtList} />
          <PerfHud
            mode="city"
            buildingCount={buildingCount}
            tier={tier}
            auto={forceTier === null}
            onTierChange={handleTierChange}
          />

          {inspectorSpec && (
            <Inspector
              spec={inspectorSpec}
              onClose={handleCloseInspector}
              onEnter={handleEnterInterior}
              onSelectNode={handleSelectNode}
              nodes={inspectorNodes}
            />
          )}
          {detail.status === 'error' && (
            <div className="server-state server-state--detail" data-state="error" role="alert">
              <p>建筑详情加载失败：{detail.error}</p>
              {detail.notFound && <p>该建筑不存在（404）。</p>}
            </div>
          )}

          {!inspectorSpec && focus.kind === 'city' && (
            <div className="hud-hint">DRAG 旋转 · SCROLL 缩放 · RIGHT-DRAG 平移 · CLICK 建筑查看详情</div>
          )}          {focus.kind === 'district' && (
            <div className="hud-hint hud-hint--district">已聚焦城区 · 点击建筑深入 · RESTORE VIEW 返回全景</div>
          )}
        </>
      ) : (
        <>
          <InteriorOverlay
            spec={focus.kind === 'building' ? focus.spec : null}
            nodeCount={focus.kind === 'building' ? focus.spec.knowledgeNodeIds.length : 0}
            onExit={handleExitInterior}
            onSelectNode={handleSelectNode}
          />
          <PerfHud
            mode="interior"
            buildingCount={buildingCount}
            tier={tier}
            auto={forceTier === null}
            onTierChange={handleTierChange}
          />
        </>
      )}

      {activeNode && (
        <KnowledgeDetail
          node={activeNode}
          onClose={handleCloseNode}
          onStartLearning={layoutId ? handleStartLearning : undefined}
        />
      )}

      {/* M5.5 学习闭环：默认不渲染，点「进入学习闭环」才挂载并发请求。 */}
      {learningOpen && (
        <LearningPanel layoutId={layoutId} onClose={() => setLearningOpen(false)} />
      )}
    </div>
  );
}
