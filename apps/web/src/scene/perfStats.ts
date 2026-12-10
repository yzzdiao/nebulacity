/**
 * Module H — Scene Performance Report（M5.4 §三H）。
 *
 * **本模块不做任何控制**。DPR、阴影、后处理的开关全部只归 `PerfGovernor`（§三H
 * 「禁止出现第二套性能控制器」）。这里只是**记录**：把 three 的 `renderer.info`
 * 与帧时采样汇总成一份可序列化报告，供 PerfHud 显示与验收文档引用。
 *
 * **为什么单独一层**：`PerfGovernor` 的职责是「降档」——它有副作用且每秒决策一次。
 * 如果验收要的「Draw Calls / Triangles / FPS / Frame Time」也塞进它，
 * 就会变成「为了看指标而改性能策略」的耦合。记录与决策分开，改指标不影响降档。
 *
 * **不可测就标 unavailable**（§八）：`gl.info` 拿不到时 `drawCalls: null`，
 * 不填 0 —— 0 会让「没测」看起来像「没有 draw call」。
 */

export interface ScenePerformanceSample {
  /** 每帧 draw call 数；`null` = 未测到（renderer.info 不可用）。 */
  drawCalls: number | null;
  /** 每帧三角形数；`null` = 未测到。 */
  triangles: number | null;
  /** 当前可见（未被剔除）的对象数。 */
  visibleObjects: number;
  /** 已加载资产数。 */
  loadedAssets: number;
  /** 帧时（毫秒，滑动平均）。 */
  frameTimeMs: number | null;
  /** 由 frameTimeMs 换算；frameTimeMs 为 null 时也是 null。 */
  fps: number | null;
  /** 采样窗口内的帧数。 */
  sampleCount: number;
}

export interface ScenePerformanceReport extends ScenePerformanceSample {
  /** 当前质量档位（来自 PerfGovernor，不由本模块决定）。 */
  tier: string;
  /** 是否仍在采样（未满窗口）。 */
  warmup: boolean;
  /** 采样时间戳（毫秒），仅用于展示。 */
  measuredAt: number;
}

export interface PerfRecorderOptions {
  /** 滑动窗口帧数。默认 60（约 1 秒 @60fps）。 */
  windowSize?: number;
  /** 窗口未满时是否输出（true 则 `warmup: true`，指标可能抖动）。 */
  emitDuringWarmup?: boolean;
}

/**
 * 帧时记录器。
 *
 * **不碰 `gl.domElement`、不读 DPR、不写 `gl.setPixelRatio`** —— 这三件事属于
 * `PerfGovernor`。本类只接受外部喂进来的数字。
 */
export class ScenePerfRecorder {
  private readonly windowSize: number;
  private readonly emitDuringWarmup: boolean;
  private readonly frameTimes: number[] = [];
  private drawCalls: number | null = null;
  private triangles: number | null = null;
  private visibleObjects = 0;
  private loadedAssets = 0;
  private lastTimestamp: number | null = null;
  private totalSamples = 0;

  constructor(options: PerfRecorderOptions = {}) {
    this.windowSize = Math.max(1, options.windowSize ?? 60);
    this.emitDuringWarmup = options.emitDuringWarmup ?? false;
  }

  /**
   * 喂一帧。`deltaMs` 由调用方传（`useFrame` 的 `delta * 1000`），
   * 本类不自己取时间 —— 测试才能注入确定值。
   */
  recordFrame(deltaMs: number, timestamp?: number): void {
    if (!Number.isFinite(deltaMs) || deltaMs <= 0) return;
    // 首帧 delta 常常是 0 或极大（切 tab 回来），丢掉以免污染均值。
    if (deltaMs > 1000) return;
    this.frameTimes.push(deltaMs);
    if (this.frameTimes.length > this.windowSize) this.frameTimes.shift();
    this.totalSamples += 1;
    if (timestamp !== undefined) this.lastTimestamp = timestamp;
  }

  /** 从 `renderer.info.render` 同步计数。传 null 表示本帧没测到。 */
  updateRenderInfo(info: { calls?: number; triangles?: number } | null): void {
    this.drawCalls = info && typeof info.calls === 'number' ? info.calls : null;
    this.triangles = info && typeof info.triangles === 'number' ? info.triangles : null;
  }

  updateCounts(counts: { visibleObjects?: number; loadedAssets?: number }): void {
    if (typeof counts.visibleObjects === 'number') this.visibleObjects = counts.visibleObjects;
    if (typeof counts.loadedAssets === 'number') this.loadedAssets = counts.loadedAssets;
  }

  /** 窗口内平均帧时。空窗口返回 null（不是 0）。 */
  averageFrameTime(): number | null {
    if (this.frameTimes.length === 0) return null;
    const sum = this.frameTimes.reduce((acc, v) => acc + v, 0);
    return sum / this.frameTimes.length;
  }

  snapshot(tier: string): ScenePerformanceReport | null {
    const warmup = this.frameTimes.length < this.windowSize;
    if (warmup && !this.emitDuringWarmup) return null;
    const frameTimeMs = this.averageFrameTime();
    return {
      tier,
      drawCalls: this.drawCalls,
      triangles: this.triangles,
      visibleObjects: this.visibleObjects,
      loadedAssets: this.loadedAssets,
      frameTimeMs,
      fps: frameTimeMs === null || frameTimeMs <= 0 ? null : 1000 / frameTimeMs,
      sampleCount: this.totalSamples,
      warmup,
      measuredAt: this.lastTimestamp ?? Date.now(),
    };
  }

  reset(): void {
    this.frameTimes.length = 0;
    this.drawCalls = null;
    this.triangles = null;
    this.visibleObjects = 0;
    this.loadedAssets = 0;
    this.lastTimestamp = null;
    this.totalSamples = 0;
  }
}

/**
 * 报告转成可贴进验收文档的表格行。
 *
 * `null` 输出 `unavailable` —— 与 §八「指标不可测时明确标记」一致，
 * 不写 `0`、不写 `N/A` 混用。
 */
export function formatPerfReport(report: ScenePerformanceReport): Record<string, string> {
  const show = (v: number | null, digits = 0): string =>
    v === null ? 'unavailable' : v.toFixed(digits);
  return {
    tier: report.tier,
    drawCalls: show(report.drawCalls),
    triangles: show(report.triangles),
    visibleObjects: String(report.visibleObjects),
    loadedAssets: String(report.loadedAssets),
    frameTimeMs: show(report.frameTimeMs, 1),
    fps: show(report.fps, 1),
    sampleCount: String(report.sampleCount),
    warmup: String(report.warmup),
  };
}

/**
 * 预算判定（§三H「先测后优」的验收标尺）。
 *
 * 只看 `drawCalls` 与 `fps`，不看三角形 —— 三角形数受资产精度影响、
 * 不是装配层能控的。阈值取自 M1 的 `docs/03-3d-world-spec.md` §7（high 档 ≤45 draw call）。
 */
export interface BudgetVerdict {
  withinDrawCallBudget: boolean | null;
  withinFrameBudget: boolean | null;
  notes: string[];
}

export function judgeBudget(
  report: ScenePerformanceReport,
  budget: { maxDrawCalls?: number; minFps?: number } = {},
): BudgetVerdict {
  const maxDrawCalls = budget.maxDrawCalls ?? 45;
  const minFps = budget.minFps ?? 45;
  const notes: string[] = [];
  const withinDrawCallBudget =
    report.drawCalls === null ? null : report.drawCalls <= maxDrawCalls;
  const withinFrameBudget = report.fps === null ? null : report.fps >= minFps;

  if (withinDrawCallBudget === null) notes.push('draw calls unavailable; budget not enforced');
  else if (!withinDrawCallBudget) notes.push(`draw calls ${report.drawCalls} exceed budget ${maxDrawCalls}`);
  if (withinFrameBudget === null) notes.push('fps unavailable; frame budget not enforced');
  else if (!withinFrameBudget) notes.push(`fps ${report.fps?.toFixed(1)} below floor ${minFps}`);
  if (report.warmup) notes.push('sample window not full; numbers may fluctuate');

  return { withinDrawCallBudget, withinFrameBudget, notes };
}
