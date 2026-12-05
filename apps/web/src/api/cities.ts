/** 城市 API：提供客户端封装，现有 App 仍读本地静态数据。 */
import { apiGet, type RequestOptions } from './client';
import type { CityDTO, HealthDTO } from './types';

export function getHealth(options?: RequestOptions): Promise<HealthDTO> {
  return apiGet<HealthDTO>('/api/v1/health', options);
}

export function listCities(options?: RequestOptions): Promise<CityDTO[]> {
  return apiGet<CityDTO[]>('/api/v1/cities', options);
}

export function getCity(cityId: string, options?: RequestOptions): Promise<CityDTO> {
  return apiGet<CityDTO>(
    `/api/v1/cities/${encodeURIComponent(cityId)}`,
    options,
  );
}
