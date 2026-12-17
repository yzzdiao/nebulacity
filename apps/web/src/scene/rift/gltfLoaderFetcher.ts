/**
 * M5.8.2 — GLTFLoader 解析适配器（浏览器端用 GLTFLoader.parse 解析 ArrayBuffer）。
 *
 * 设计要点：
 * - 与 three 官方 GLTFLoader 对接，不复用/不修改 R3F 的 useGLTF（避免 Suspense 抛错崩整个 Canvas）。
 * - 解析失败时抛出带上下文的 Error，由调用方（SummonersRiftWorld）捕获并降级。
 * - 只返回 THREE.Group（scene），不持有任何业务数据。
 */
import type { Group } from 'three';
import type { GLTFLoader as GLTFLoaderType } from 'three/examples/jsm/loaders/GLTFLoader.js';

export type GltfParser = (buffer: ArrayBuffer) => Promise<Group>;

/**
 * 懒加载 three 的 GLTFLoader（避免模块顶层就拉 examples 体积）。
 * 在 jsdom/vitest 里也能 import 成功，仅 parse 真实 ArrayBuffer 才需要。
 */
export async function createGltfParser(): Promise<GltfParser> {
  const mod = await import('three/examples/jsm/loaders/GLTFLoader.js');
  const Loader = mod.GLTFLoader as unknown as new () => GLTFLoaderType;
  return (buffer: ArrayBuffer) =>
    new Promise<Group>((resolve, reject) => {
      const loader = new Loader();
      try {
        loader.parse(
          buffer,
          '',
          (gltf) => resolve(gltf.scene as Group),
          (error: unknown) => {
            const err = error instanceof Error ? error : new Error(String(error));
            reject(new Error(`GLTF parse failed: ${err.message}`));
          },
        );
      } catch (err) {
        reject(new Error(`GLTF parse threw: ${(err as Error).message}`));
      }
    });
}
