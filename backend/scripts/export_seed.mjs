/**
 * 把前端 TypeScript 演示数据导出为后端可读的 JSON 种子。
 *
 * 设计目的：M3.1 要求「避免在两个地方手动维护两套不同的数据定义」。
 * 前端 apps/web/src/data/*.ts 是唯一数据源；本脚本用 esbuild 将其 bundle
 * 后求值，再把结果写入 backend/app/data/nebula_seed.json。
 * 前端数据变化后重新运行本脚本即可，后端 Mock Repository 只读该 JSON。
 *
 * 运行：node backend/scripts/export_seed.mjs （在 NebulaCity 根目录）
 */
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');

// pnpm 的虚拟 store 里定位 esbuild，避免依赖顶层符号链接。
const pnpmDir = path.join(root, 'apps/web/node_modules/.pnpm');
const esbuildDir = fs
  .readdirSync(pnpmDir)
  .find((name) => name.startsWith('esbuild@'));
if (!esbuildDir) throw new Error('esbuild not found under apps/web/node_modules/.pnpm');
const esbuild = require(path.join(pnpmDir, esbuildDir, 'node_modules/esbuild/lib/main.js'));

const bundlePath = path.join(root, 'backend/scripts/.seed-bundle.cjs');

await esbuild.build({
  stdin: {
    contents: [
      "export { DISTRICTS, CITY_DISTRICTS, CORE_TOWER, ALL_BUILDINGS, CITY_STATS } from './apps/web/src/data/cityData';",
      "export { KNOWLEDGE_NODES } from './apps/web/src/data/knowledge';",
    ].join('\n'),
    resolveDir: root,
    sourcefile: 'seed-entry.ts',
    loader: 'ts',
  },
  bundle: true,
  platform: 'node',
  format: 'cjs',
  outfile: bundlePath,
  logLevel: 'warning',
});

const seed = require(bundlePath);
const outDir = path.join(root, 'backend/app/data');
fs.mkdirSync(outDir, { recursive: true });
const outFile = path.join(outDir, 'nebula_seed.json');
fs.writeFileSync(
  outFile,
  JSON.stringify(
    {
      generatedFrom: 'apps/web/src/data/cityData.ts + apps/web/src/data/knowledge.ts',
      districts: seed.DISTRICTS,
      districtOrder: seed.CITY_DISTRICTS.map((d) => d.id),
      cityDistricts: seed.CITY_DISTRICTS,
      coreTower: seed.CORE_TOWER,
      buildings: seed.ALL_BUILDINGS,
      stats: seed.CITY_STATS,
      knowledgeNodes: seed.KNOWLEDGE_NODES,
    },
    null,
    2,
  ) + '\n',
  'utf8',
);
fs.unlinkSync(bundlePath);
console.log(
  `seed exported: ${outFile} (${seed.ALL_BUILDINGS.length} buildings, ${seed.KNOWLEDGE_NODES.length} knowledge nodes)`,
);
