// @ts-nocheck
/**
 * M5.8.3 — 真实环境 GLB 验收测试（只读证据，不 mock）。
 *
 * 1) 原始 GLB 二进制/JSON 块校验：magic、版本、命名、材质、无贴图、含 POSITION/NORMAL。
 * 2) three 官方 GLTFLoader 硬解析 + 包围盒/材质数/命名检查（与运行期同一解析器）。
 * 3) 构建产物与前端 public 副本字节一致（防止忘记同步资产）。
 */
import { describe, expect, it } from 'vitest';
import { readFileSync, statSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { Box3, Mesh, Vector3, type Material } from 'three';
import { GLTFLoader, type GLTF } from 'three/examples/jsm/loaders/GLTFLoader.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PUBLIC_GLB = path.resolve(HERE, '../../../public/assets/summoners-rift/summoners_rift_environment.glb');
const EXPORT_GLB = path.resolve(HERE, '../../../../../assets/blender/export/summoners_rift_environment.glb');

function readGlbAsArrayBuffer(p: string): ArrayBuffer {
  const bytes: Uint8Array = readFileSync(p);
  const copy = new Uint8Array(bytes.byteLength);
  copy.set(bytes);
  return copy.buffer;
}

function parseGlbJson(buffer: ArrayBuffer) {
  const dv = new DataView(buffer);
  const magic = new TextDecoder().decode(new Uint8Array(buffer, 0, 4));
  const version = dv.getUint32(4, true);
  const totalLength = dv.getUint32(8, true);
  const jsonLen = dv.getUint32(12, true);
  const jsonType = dv.getUint32(16, true);
  const jsonText = new TextDecoder().decode(new Uint8Array(buffer, 20, jsonLen));
  return { magic, version, totalLength, jsonLen, jsonType, json: JSON.parse(jsonText) };
}

describe('M5.8.3 环境 GLB 文件级校验（summoners_rift_environment.glb）', () => {
  it('public 副本与 export 构建产物字节一致', () => {
    const a = readFileSync(PUBLIC_GLB);
    const b = readFileSync(EXPORT_GLB);
    expect(a.byteLength).toBe(b.byteLength);
    expect(a.byteLength).toBeGreaterThan(2_000_000);
    expect(Buffer.compare(a, b)).toBe(0);
  });

  it('GLB 头/JSON 块：glTF v2、406+ 命名对象、25 材质、无外部贴图', () => {
    const buffer = readGlbAsArrayBuffer(PUBLIC_GLB);
    const { magic, version, totalLength, jsonType, json } = parseGlbJson(buffer);
    expect(magic).toBe('glTF');
    expect(version).toBe(2);
    expect(totalLength).toBe(statSync(PUBLIC_GLB).size);
    expect(jsonType).toBe(0x4e4f534a); // 'JSON'

    const nodes = json.nodes ?? [];
    const meshes = json.meshes ?? [];
    const materials = json.materials ?? [];
    expect(nodes.length).toBe(406);
    expect(meshes.length).toBe(406);
    // 命名规范：所有节点名以 SR_ 开头、无重复
    expect(nodes.every((n) => typeof n.name === 'string' && n.name.startsWith('SR_'))).toBe(true);
    expect(new Set(nodes.map((n) => n.name)).size).toBe(nodes.length);
    // 材质数≥20（任务书要求 9 类基础材质 + 植被/阵营/发光/水体）
    expect(materials.length).toBeGreaterThanOrEqual(20);
    // 纯程序化：无贴图/无图片/无外部 URI 依赖
    expect(json.images ?? []).toHaveLength(0);
    expect(json.textures ?? []).toHaveLength(0);
    // 每个 primitive 都有 POSITION / NORMAL 且三角面（mode 缺省=4）
    let primCount = 0;
    for (const m of meshes) {
      for (const p of m.primitives) {
        primCount += 1;
        expect(p.attributes.POSITION).toBeTypeOf('number');
        expect(p.attributes.NORMAL).toBeTypeOf('number');
        expect(p.mode ?? 4).toBe(4);
        expect(p.material).toBeTypeOf('number');
      }
    }
    expect(primCount).toBeGreaterThanOrEqual(406);
    // 不含相机/动画（本阶段不导出镜头与战斗动画）
    expect(json.cameras ?? []).toHaveLength(0);
    expect(json.animations ?? []).toHaveLength(0);
  }, 20_000);
});

describe('M5.8.3 环境 GLB 硬解析（three 官方 GLTFLoader）', () => {
  it('解析成功：406 个 Mesh / ≥20 材质 / XZ≈1024 / Y 跨度为真实地形+建筑高度', async () => {
    const buffer = readGlbAsArrayBuffer(PUBLIC_GLB);
    const gltf: GLTF = await new Promise((resolve, reject) => {
      new GLTFLoader().parse(buffer, '', resolve, reject);
    });
    const meshes: Mesh[] = [];
    const mats = new Set<Material>();
    let verts = 0;
    gltf.scene.updateMatrixWorld(true);
    const box = new Box3();
    gltf.scene.traverse((obj) => {
      if (!(obj as Mesh).isMesh) return;
      const mesh = obj as Mesh;
      meshes.push(mesh);
      for (const m of Array.isArray(mesh.material) ? mesh.material : [mesh.material]) if (m) mats.add(m);
      const pos = mesh.geometry.getAttribute('position');
      if (pos) verts += pos.count;
      mesh.geometry.computeBoundingBox();
      if (mesh.geometry.boundingBox) box.union(mesh.geometry.boundingBox.clone().applyMatrix4(mesh.matrixWorld));
    });
    const size = box.getSize(new Vector3());
    // GLTFLoader 会把多材质 primitive 拆成多个 THREE.Mesh 子对象（节点 406 → 拆分后 Mesh 1159）
    expect(meshes.length).toBe(1159);
    expect(meshes.every((m) => m.name.includes('SR_'))).toBe(true);
    // 单材质对象（46 个）为单 Mesh，其余 360 个多材质对象被拆分 → 360 Group + 1159 Mesh
    let multiPrimGroups = 0;
    gltf.scene.traverse((o) => {
      if (!(o as Mesh).isMesh && (o as { children?: unknown[] }).children && o.children.length > 0 && o.name.startsWith('SR_')) {
        multiPrimGroups += 1;
      }
    });
    expect(multiPrimGroups).toBe(360);
    expect(mats.size).toBe(25);
    expect(verts).toBeGreaterThan(70_000);
    // 世界 XZ 跨度保持 1024（蓝图尺寸，GLB 不额外缩放）
    expect(Math.abs(size.x - 1024)).toBeLessThan(4);
    expect(Math.abs(size.z - 1024)).toBeLessThan(4);
    // 高度：坑底/水面 -24 到 崖壁/高树/水晶顶（明显高于 M5.8.2 的 26 上限）
    expect(box.min.y).toBeLessThan(-18);
    expect(box.max.y).toBeGreaterThan(30);
  }, 30_000);
});