/**
 * 统一 API 错误类型与判定（M3.3 §1）。
 *
 * 为什么单独一个文件：组件不应判定错误字符串或裸 status。
 * 把「404 / 超时 / 网络不可用」变成有语义的判定函数，
 * Loading/Error/Empty 状态才能按类型给出可恢复的动作。
 */
import { ApiError } from './client';

export { ApiError };

/** 资源不存在（后端 404，或业务 code=404）。 */
export function isNotFound(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 404 || error.code === 404);
}

/** 请求超时或被取消（client.ts 把 AbortError 归一为 status=null 的 ApiError）。 */
export function isTimeout(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    error.status === null &&
    /超时|cancel|abort|timeout/i.test(error.message)
  );
}

/** 网络层失败：后端不可达、DNS、连接拒绝（status=null 且非超时）。 */
export function isNetworkError(error: unknown): boolean {
  return error instanceof ApiError && error.status === null && !isTimeout(error);
}

/** 用户可读的错误文案，供 UI 直接展示，禁止暴露数据库密码/密钥。 */
export function describeError(error: unknown): string {
  if (isNotFound(error)) return '请求的资源不存在';
  if (isTimeout(error)) return '请求超时，请检查后端服务后重试';
  if (isNetworkError(error)) return '无法连接后端服务，请确认服务已启动';
  if (error instanceof ApiError) return error.message;
  return error instanceof Error ? error.message : '未知错误';
}
