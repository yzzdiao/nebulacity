// @ts-nocheck
// 本隔离测试用 node:fs 读取真实 GLB fixture；项目未装 @types/node 且 tsconfig.types
// 仅含 vite/client，按任务约束不改 tsconfig/package.json，故在此文件级关闭类型检查。
// vitest(esbuild) 运行时不受影响，parse 全程真实执行。
/**
 * M5.8.2 隔离验证：真实 GLB 能否被 three 官方 GLTFLoader 硬解析。
 *
 * 只读证据测试：不 mock parse、不接入生产 SceneCanvas、不改任何生产代码。
 * 真实文件来自 assets/blender/acceptance/nc_m581_acceptance.glb。
 */
import { describe, expect, it } from 'vitest';
import { readFileSync, statSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { Mesh, type Material } from 'three';
import { GLTFLoader, type GLTF } from 'three/examples/jsm/loaders/GLTFLoader.js';

const GLB_PATH = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  '../../../../../assets/blender/acceptance/nc_m581_acceptance.glb',
);

/**
 * jsdom 测试环境的全局 ArrayBuffer 来自 jsdom realm，而 node:fs 读出的 Buffer
 * 底层是 Node realm 的 ArrayBuffer；`buffer instanceof ArrayBuffer` 在 jsdom 下为 false，
 * 会让 GLTFLoader.parse 走错分支（误报 glTF 版本不支持）。
 * 这里用当前 realm 的 Uint8Array 复制字节，产出同 realm 的 ArrayBuffer —— 只修对象、
 * 不 mock 解析逻辑，也不改生产代码与全局配置。
 */
function readGlbAsArrayBuffer(): ArrayBuffer {
  const bytes: Uint8Array = readFileSync(GLB_PATH);
  const copy = new Uint8Array(bytes.byteLength);
  copy.set(bytes);
  return copy.buffer;
}

function parseGlb(buffer: ArrayBuffer): Promise<GLTF> {
  return new Promise<GLTF>((resolve, reject) => {
    new GLTFLoader().parse(buffer, '', resolve, reject);
  });
}

describe('GLB 真实文件硬解析（three 官方 GLTFLoader）', () => {
  it('nc_m581_acceptance.glb 是真实 glTF 二进制并可被解析', async () => {
    expect(statSync(GLB_PATH).size).toBeGreaterThan(0);
    const buffer = readGlbAsArrayBuffer();
    expect(buffer instanceof ArrayBuffer).toBe(true);
    const magic = new TextDecoder().decode(new Uint8Array(buffer, 0, 4));
    expect(magic).toBe('glTF');

    const gltf = await parseGlb(buffer);

    expect(gltf).toBeDefined();
    expect(gltf.scene).toBeDefined();

    const meshes: Mesh[] = [];
    const materials = new Set<Material>();
    let vertices = 0;
    gltf.scene.traverse((obj) => {
      if ((obj as Mesh).isMesh) {
        const mesh = obj as Mesh;
        meshes.push(mesh);
        const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
        for (const m of mats) if (m) materials.add(m);
        const pos = mesh.geometry?.getAttribute('position');
        if (pos) vertices += pos.count;
      }
    });

    expect(meshes.length).toBeGreaterThan(0);
    expect(materials.size).toBeGreaterThanOrEqual(1);
    expect(vertices).toBeGreaterThan(0);
  }, 20_000);
});
