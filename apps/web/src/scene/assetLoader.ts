/**
 * Module G — Async Asset Loading（M5.4 §三G / §四）。
 *
 * **这份代码不加载任何真实文件**：`DEFAULT_ASSETS` 的 `uri` 全是 `null`（程序化生成）。
 * 但加载器的**全部能力**都在这里并被测试覆盖 —— 缓存、去重、并发上限、超时、
 * 失败降级、释放。等真 GLB 到位，只需注入一个会 `fetch` 的 `AssetFetcher`。
 *
 * **为什么不直接写 `useGLTF` 就完事**：`useGLTF` 把缓存、去重、错误边界、
 * 释放全交给 Suspense，结果是「一个 GLB 404 让整个 Canvas 抛错」。§三G 要求
 * 「单资产失败不许崩全城」，所以缓存与降级必须在 React 之外先建好。
 *
 * **安全边界（§四）**：`isAllowedAssetUri` 只放行同源相对路径与显式白名单主机。
 * 拒 `javascript:`、`data:`、`file:`、`//evil.com`。这条检查在**进入缓存之前**，
 * 所以恶意 URI 不会占缓存槽位，也不会被当成「加载失败」重试。
 */
import type { AssetDescriptor } from './assetRegistry';

export type LoadState = 'idle' | 'loading' | 'ready' | 'failed';

export interface LoadedAsset {
  assetId: string;
  /** 程序化资产没有负载；真实 GLB 这里是解析后的对象。 */
  payload: unknown | null;
  /** 程序化资产的标记：渲染层据此走 geometries 而不是模型。 */
  procedural: boolean;
  loadedAt: number;
  /** 真实耗时；缓存命中为 0。 */
  durationMs: number;
}

export interface LoadFailure {
  assetId: string;
  reason: string;
  /** 是否可重试（网络类可，404/许可证类不可）。 */
  retryable: boolean;
}

export type AssetFetcher = (asset: AssetDescriptor, signal: AbortSignal) => Promise<unknown>;

export interface AssetLoaderOptions {
  fetcher?: AssetFetcher;
  /** 并发上限。太高会同时占满 HTTP 连接，反而更慢。 */
  concurrency?: number;
  /** 单资产超时（毫秒）。 */
  timeoutMs?: number;
  /** 允许的远程主机白名单（同源相对路径永远允许）。 */
  allowedHosts?: string[];
  /** 失败后的降级资产：拿它顶上，不抛异常。 */
  fallbackOf?: (asset: AssetDescriptor) => string | null;
}

export interface AssetLoadProgress {
  total: number;
  ready: number;
  failed: number;
  pending: number;
  /** 已就绪 / 总数。失败计入「已结算」但不算 ready（进度条会停在 95% 之类，是有意的）。 */
  settledRatio: number;
}

const DEFAULT_TIMEOUT_MS = 12_000;
const DEFAULT_CONCURRENCY = 6;

/**
 * §四：URI 合法性。
 *
 * 规则有意保守 —— **默认拒绝**，只放行两类：
 *  1. 同源相对路径（`/assets/x.glb`、`./x.glb`）；
 *  2. `https:` 且主机在白名单里。
 *
 * 拒绝 `http:`（混合内容）、`//host`（协议相对，绕同源检查）、`data:`/`blob:`
 * （可注入任意字节）、`file:`、`javascript:`。
 */
export function isAllowedAssetUri(uri: string | null, allowedHosts: string[] = []): boolean {
  if (!uri) return false;
  const trimmed = uri.trim();
  if (trimmed.length === 0) return false;
  // 显式危险协议清单：即使后面没解析成功也先拒。
  if (/^(javascript|data|file|blob|vbscript):/i.test(trimmed)) return false;
  // 协议相对 URL：`//evil.com/x` 会被浏览器按当前协议请求到外域。
  if (trimmed.startsWith('//')) return false;
  // 相对路径：不含 scheme 且不以 `//` 开头。
  if (!/^[a-z][a-z0-9+.-]*:/i.test(trimmed)) {
    return !trimmed.includes('..');
  }
  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return false;
  }
  if (parsed.protocol !== 'https:') return false;
  return allowedHosts.includes(parsed.hostname);
}

/**
 * 资产加载器。
 *
 * 关键语义（四条，全部有测试）：
 *  1. **同 assetId 并发请求合并**：第二次 `load()` 拿到同一个 Promise 的产物，
 *     不发起第二个 fetch。
 *  2. **程序化资产不进队列**：`uri === null` 直接 `ready`，`durationMs = 0`。
 *  3. **失败降级**：`fallbackOf` 返回的资产若已 ready，则本资产记为
 *     `ready`（`payload` 是兜底的），并在 `failures` 里留档 —— 调用方既能继续
 *     渲染，也能在报告里看见真实缺口。
 *  4. **`dispose()` 清空并拒绝后续 load**：防止卸载后的悬挂写入。
 */
export class AssetLoader {
  private readonly cache = new Map<string, LoadedAsset>();
  private readonly inflight = new Map<string, Promise<LoadedAsset>>();
  private readonly failures = new Map<string, LoadFailure>();
  private readonly states = new Map<string, LoadState>();
  private readonly fetcher: AssetFetcher | undefined;
  private readonly concurrency: number;
  private readonly timeoutMs: number;
  private readonly allowedHosts: string[];
  private readonly fallbackOf: ((asset: AssetDescriptor) => string | null) | undefined;
  private active = 0;
  private disposed = false;
  private readonly waiters: Array<() => void> = [];

  constructor(options: AssetLoaderOptions = {}) {
    this.fetcher = options.fetcher;
    this.concurrency = Math.max(1, options.concurrency ?? DEFAULT_CONCURRENCY);
    this.timeoutMs = Math.max(1, options.timeoutMs ?? DEFAULT_TIMEOUT_MS);
    this.allowedHosts = options.allowedHosts ?? [];
    this.fallbackOf = options.fallbackOf;
  }

  stateOf(assetId: string): LoadState {
    if (this.cache.has(assetId)) return 'ready';
    return this.states.get(assetId) ?? 'idle';
  }

  get(assetId: string): LoadedAsset | null {
    return this.cache.get(assetId) ?? null;
  }

  failureOf(assetId: string): LoadFailure | null {
    return this.failures.get(assetId) ?? null;
  }

  allFailures(): LoadFailure[] {
    return [...this.failures.values()].sort((a, b) => (a.assetId < b.assetId ? -1 : 1));
  }

  loadedIds(): string[] {
    return [...this.cache.keys()].sort();
  }

  progress(total: number): AssetLoadProgress {
    let ready = 0;
    let failed = 0;
    for (const assetId of this.states.keys()) {
      const state = this.stateOf(assetId);
      if (state === 'ready') ready += 1;
      else if (state === 'failed') failed += 1;
    }
    const pending = Math.max(0, total - ready - failed);
    return {
      total,
      ready,
      failed,
      pending,
      settledRatio: total === 0 ? 1 : ready / total,
    };
  }

  /** 单资产加载。永不 reject —— 失败以 `failed` 状态体现。 */
  async load(asset: AssetDescriptor): Promise<LoadedAsset> {
    const cached = this.cache.get(asset.assetId);
    if (cached) return cached;
    const existing = this.inflight.get(asset.assetId);
    if (existing) return existing;

    const task = this.run(asset);
    this.inflight.set(asset.assetId, task);
    try {
      return await task;
    } finally {
      this.inflight.delete(asset.assetId);
    }
  }

  /** 批量加载，受并发上限约束；单个失败不影响其余。 */
  async loadAll(assets: AssetDescriptor[]): Promise<{ loaded: string[]; failed: string[] }> {
    const results = await Promise.all(assets.map((asset) => this.load(asset)));
    return {
      loaded: results.filter((r) => r.payload !== null || r.procedural).map((r) => r.assetId),
      failed: results.filter((r) => r.payload === null && !r.procedural).map((r) => r.assetId),
    };
  }

  /** 释放：清缓存与状态。调用后本实例不可再用（`load` 立即失败）。 */
  async dispose(): Promise<void> {
    this.disposed = true;
    this.cache.clear();
    this.failures.clear();
    this.states.clear();
    this.inflight.clear();
    for (const wake of this.waiters.splice(0)) wake();
  }

  private async run(asset: AssetDescriptor): Promise<LoadedAsset> {
    if (this.disposed) {
      return this.fail(asset, 'loader disposed', false);
    }

    // 程序化资产：不需要网络，直接 ready。
    if (asset.uri === null) {
      const loaded: LoadedAsset = {
        assetId: asset.assetId,
        payload: null,
        procedural: true,
        loadedAt: Date.now(),
        durationMs: 0,
      };
      this.cache.set(asset.assetId, loaded);
      this.states.set(asset.assetId, 'ready');
      return loaded;
    }

    if (!isAllowedAssetUri(asset.uri, this.allowedHosts)) {
      // 安全拒绝：不占并发槽，不重试。
      return this.fail(asset, `asset uri is not allowed: ${asset.uri}`, false);
    }

    if (!this.fetcher) {
      // 有 URI 但没装 fetcher ＝ 装配层只做契约，真文件尚未到位。明确失败而不是假装成功。
      return this.fail(asset, 'no asset fetcher configured', false);
    }

    this.states.set(asset.assetId, 'loading');
    await this.acquireSlot();
    const started = typeof performance !== 'undefined' ? performance.now() : Date.now();
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), this.timeoutMs);

    try {
      const payload = await this.fetcher(asset, controller.signal);
      clearTimeout(timer);
      const durationMs = (typeof performance !== 'undefined' ? performance.now() : Date.now()) - started;
      const loaded: LoadedAsset = {
        assetId: asset.assetId,
        payload,
        procedural: false,
        loadedAt: Date.now(),
        durationMs,
      };
      this.cache.set(asset.assetId, loaded);
      this.states.set(asset.assetId, 'ready');
      return loaded;
    } catch (error) {
      clearTimeout(timer);
      const aborted = (error as Error)?.name === 'AbortError' || controller.signal.aborted;
      const reason = aborted ? `timeout after ${this.timeoutMs}ms` : ((error as Error)?.message ?? 'unknown');
      return this.fail(asset, reason, aborted || isNetworkError(error));
    } finally {
      this.releaseSlot();
    }
  }

  /** 失败处理：记录 → 尝试降级 → 返回一个「可渲染但不完整」的结果。 */
  private fail(asset: AssetDescriptor, reason: string, retryable: boolean): LoadedAsset {
    this.failures.set(asset.assetId, { assetId: asset.assetId, reason, retryable });
    this.states.set(asset.assetId, 'failed');

    const fallbackId = this.fallbackOf?.(asset) ?? null;
    const fallback = fallbackId ? this.cache.get(fallbackId) : null;
    if (fallback) {
      // 降级成功：状态记 ready（渲染层不必再处理失败），但 failures 里留档。
      this.states.set(asset.assetId, 'ready');
      return {
        assetId: asset.assetId,
        payload: fallback.payload,
        procedural: fallback.procedural,
        loadedAt: Date.now(),
        durationMs: 0,
      };
    }
    return { assetId: asset.assetId, payload: null, procedural: false, loadedAt: Date.now(), durationMs: 0 };
  }

  private async acquireSlot(): Promise<void> {
    if (this.active < this.concurrency) {
      this.active += 1;
      return;
    }
    await new Promise<void>((resolve) => {
      this.waiters.push(() => {
        this.active += 1;
        resolve();
      });
    });
  }

  private releaseSlot(): void {
    this.active = Math.max(0, this.active - 1);
    const next = this.waiters.shift();
    if (next) next();
  }
}

function isNetworkError(error: unknown): boolean {
  const name = (error as Error)?.name ?? '';
  return name === 'TypeError' || name === 'NetworkError';
}

/** 默认降级策略：任何建筑资产缺 → 用 `proc.bld.block`；路缺 → `proc.road.local`。 */
export function defaultFallbackOf(asset: AssetDescriptor): string | null {
  if (asset.assetType === 'building') return 'proc.bld.block';
  if (asset.assetType === 'road') return 'proc.road.local';
  return null;
}
