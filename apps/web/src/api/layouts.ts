/**
 * 空间布局 API（M5.3 后端契约，M5.4 消费）。
 *
 * 只做 **读**：M5.4 是消费方，不负责生成布局（`POST /layouts` 属于 M5.3 的运维口，
 * 前端不提供生成按钮 —— 生成要跑 AI 语义层，不在浏览器里做）。
 *
 * `layoutId` 一律用 `summary.layoutId`（store slug，`lay-xxxxxxxxxxxx`），
 * **不是** `layout.layoutId`（几何哈希）。两者不同，混用会 404（M5.3 交接硬约束）。
 */
import { apiGet, type RequestOptions } from './client';
import type {
  LayoutDetailDTO,
  LayoutSummary,
  LayoutValidationReport,
} from '@/types/layout';

/** 布局详情：几何 + 碰撞 + 质量 + 校验。装配层的唯一输入。 */
export function getLayout(
  layoutId: string,
  options?: RequestOptions,
): Promise<LayoutDetailDTO> {
  return apiGet<LayoutDetailDTO>(
    `/api/v1/layouts/${encodeURIComponent(layoutId)}`,
    options,
  );
}

/** 当前 owner 的布局列表（新的在前）。 */
export function listLayouts(
  options?: RequestOptions & { limit?: number; offset?: number },
): Promise<LayoutSummary[]> {
  const query = new URLSearchParams();
  if (options?.limit !== undefined) query.set('limit', String(options.limit));
  if (options?.offset !== undefined) query.set('offset', String(options.offset));
  const suffix = query.toString();
  return apiGet<LayoutSummary[]>(
    `/api/v1/layouts${suffix ? `?${suffix}` : ''}`,
    options,
  );
}

/** 一致性自检：checksum 复算 + 十一项校验。 */
export function getLayoutValidation(
  layoutId: string,
  options?: RequestOptions,
): Promise<LayoutValidationReport> {
  return apiGet<LayoutValidationReport>(
    `/api/v1/layouts/${encodeURIComponent(layoutId)}/verify`,
    options,
  );
}
