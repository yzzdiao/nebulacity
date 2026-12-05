/**
 * 统一 API 客户端：API_BASE_URL / 超时 / 错误处理 / 缓存去重只有这一处实现。
 * 环境变量：VITE_API_BASE_URL（见 apps/web/.env.example）。
 *
 * M3.3 §1：在原 78 行实现上增量扩展，**不改动错误解析语义**——
 * 网络/超时、HTTP 非 2xx（含后端 detail.code）、业务 code != 0 三层保持不变。
 * 新增：内存缓存（TTL）+ 并发请求去重 + 调用方 AbortSignal 只取消「等待」，
 * 不取消底层共享请求（避免一个组件卸载把所有消费者的请求一起打死）。
 */
import type { ApiResponse } from './types';

const DEFAULT_BASE_URL = 'http://127.0.0.1:8000';
const DEFAULT_TIMEOUT_MS = 8000;
/** 城市/世界类静态数据默认 60s；知识详情调用方显式传 30_000。 */
const DEFAULT_CACHE_TTL_MS = 60_000;

export const API_BASE_URL: string = (
  import.meta.env.VITE_API_BASE_URL ?? DEFAULT_BASE_URL
).replace(/\/$/, '');

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number | null,
    readonly code: number | null,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

export interface RequestOptions {
  signal?: AbortSignal;
  timeoutMs?: number;
  /** 缓存有效期毫秒；0 = 不走缓存也不去重（强制实时请求）。 */
  cacheTtlMs?: number;
  /** 跳过已有缓存，发起新请求并把结果写回缓存。 */
  forceRefresh?: boolean;
}

interface CacheEntry {
  promise: Promise<unknown>;
  expiresAt: number;
}

const cache = new Map<string, CacheEntry>();

/** 清空缓存；传 path 前缀则只清匹配项。用于重试、数据变更后失效。 */
export function invalidateApiCache(pathPrefix?: string): void {
  if (!pathPrefix) {
    cache.clear();
    return;
  }
  for (const key of cache.keys()) {
    if (key.startsWith(pathPrefix)) cache.delete(key);
  }
}

/** 底层真实请求：每次调用一个 AbortController，独立于任何调用方 signal。 */
async function fetchJson<T>(path: string, timeoutMs: number): Promise<T> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort('timeout'), timeoutMs);

  try {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      method: 'GET',
      signal: controller.signal,
      headers: { Accept: 'application/json' },
    });

    if (!response.ok) {
      let code: number | null = null;
      let message = `HTTP ${response.status}`;
      try {
        const body = (await response.json()) as { detail?: { code?: number; message?: string } };
        code = body.detail?.code ?? null;
        message = body.detail?.message ?? message;
      } catch {
        // 非 JSON 错误体保留状态码信息。
      }
      throw new ApiError(message, response.status, code);
    }

    const body = (await response.json()) as ApiResponse<T>;
    if (body.code !== 0) {
      throw new ApiError(body.message || 'API business error', response.status, body.code);
    }
    return body.data;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw new ApiError('请求超时或已取消', null, null);
    }
    throw new ApiError(error instanceof Error ? error.message : '网络错误', null, null);
  } finally {
    clearTimeout(timeout);
  }
}

/**
 * 统一 GET：缓存 key = path（含 query 字符串）；TTL 内命中直接返回同一个 Promise。
 * 并发同 key 去重：只发一次 fetch。
 * 失败条目立即从缓存移除，下次调用可重试。
 * 调用方 signal 只终止「本次等待」；底层请求继续服务其他消费者。
 */
export async function apiGet<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const ttl = options.cacheTtlMs ?? DEFAULT_CACHE_TTL_MS;

  if (options.signal?.aborted) {
    throw new ApiError('请求已取消（abort）', null, null);
  }

  if (ttl <= 0) {
    return awaitWaitWithSignal(path, fetchJson<T>(path, options.timeoutMs ?? DEFAULT_TIMEOUT_MS), options.signal);
  }

  if (options.forceRefresh) cache.delete(path);

  const hit = cache.get(path);
  const promise = (hit && hit.expiresAt > Date.now()
    ? hit.promise
    : fetchJson<T>(path, options.timeoutMs ?? DEFAULT_TIMEOUT_MS)) as Promise<T>;

  if (!hit || hit.expiresAt <= Date.now()) {
    cache.set(path, { promise, expiresAt: Date.now() + ttl });
  }

  try {
    return await awaitWaitWithSignal(path, promise, options.signal);
  } catch (error) {
    if (cache.get(path)?.promise === promise) cache.delete(path);
    throw error;
  }
}

/**
 * 让调用方 signal 只影响本次等待。返回的是底层 Promise 的结果，
 * 但任何一方可提前收到「请求已取消（abort）」并停止渲染更新。
 */
function awaitWaitWithSignal<T>(
  path: string,
  promise: Promise<T>,
  signal?: AbortSignal,
): Promise<T> {
  void path; // 保留参数位便于将来打点；当前无副作用。
  if (!signal) return promise;

  return new Promise<T>((resolve, reject) => {
    const onAbort = () => reject(new ApiError('请求已取消（abort）', null, null));
    signal.addEventListener('abort', onAbort, { once: true });
    promise.then(
      (value) => {
        signal.removeEventListener('abort', onAbort);
        resolve(value);
      },
      (error) => {
        signal.removeEventListener('abort', onAbort);
        reject(error);
      },
    );
  });
}
