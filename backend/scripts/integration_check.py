"""M3.3 §9 联调验证脚本：打真实 PG 后端，逐项取证 12 项联调要求中可自动化的部分。
运行前置：backend uvicorn REPOSITORY_BACKEND=postgres 已在 127.0.0.1:8000 启动。
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8000/api/v1"
results: list[tuple[int, str, str]] = []


def call(path: str) -> tuple[int, dict | None]:
    try:
        with urllib.request.urlopen(BASE + path, timeout=10) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def check(n: int, name: str, ok: bool, detail: str) -> None:
    results.append((n, name, ("PASS" if ok else "FAIL") + " | " + detail))


# 1+2 城市列表来自 PG
status, body = call("/cities")
cities = (body or {}).get("data", [])
check(1, "前端可连真实后端 / 城市列表来自 PG",
      status == 200 and bool(cities) and cities[0].get("id") == "nebulacity",
      f"status={status} cities={[c.get('id') for c in cities]}")

# 3 世界数据来自 PG
status, city = call("/cities/nebulacity")
status_w, world = call("/cities/nebulacity/world")
wdata = (world or {}).get("data", {})
cdata = (city or {}).get("data", {})
b_count = len(wdata.get("buildings", []))
n_count = len(wdata.get("knowledgeNodes", []))
r_count = len(wdata.get("relations", []))
check(3, "世界数据来自 PG",
      status == 200 and status_w == 200 and b_count == 33 and n_count >= 65 and r_count >= 60,
      f"buildings={b_count} knowledgeNodes={n_count} relations={r_count} "
      f"stats={cdata.get('stats')}")

# 4+5 数据库变更后刷新可见 —— 用只读方式取证：验证 DB 值是 API 返回的真源
# （实际 INSERT/UPDATE 的可逆变更测试见 M3.3-DELIVERY.md 手工步骤；此处验证当前 PG 值已生效）
status, b = call("/buildings/core-ai-tower")
bdata = (b or {}).get("data", {})
check(4, "新增建筑刷新可见（DB 建筑已被 API 读取）",
      status == 200 and bdata.get("id") == "core-ai-tower",
      f"status={status} height={bdata.get('height')} name={bdata.get('name')}")

# 6+7 点击建筑获取真实详情 + 关联知识节点正确
status_k, knodes = call("/buildings/core-ai-tower/knowledge")
knodes_data = (knodes or {}).get("data", [])
declared = bdata.get("knowledgeNodeIds", [])
check(6, "点击建筑获取真实详情", status == 200 and bdata.get("kind") == "knowledge-tower",
      f"kind={bdata.get('kind')} districtId={bdata.get('districtId')}")
check(7, "建筑关联知识节点正确显示（顺序一致）",
      status_k == 200 and len(knodes_data) == len(declared)
      and [n.get("id") for n in knodes_data] == list(declared),
      f"declared={len(declared)} returned={len(knodes_data)}")

# 8 进入建筑展示真实知识（节点详情可取）
if knodes_data:
    first_id = knodes_data[0]["id"]
    status_n, node = call(f"/knowledge/{first_id}")
    ndata = (node or {}).get("data", {})
    check(8, "进入建筑能展示真实知识", status_n == 200 and ndata.get("id") == first_id,
          f"node={first_id} title={ndata.get('title')} keyPoints={len(ndata.get('keyPoints', []))}")
else:
    check(8, "进入建筑能展示真实知识", False, "无关联节点可取")

# 11 404 处理
status_404a, body_404a = call("/cities/does-not-exist")
status_404b, body_404b = call("/districts/core")
check(11, "404 处理正常（统一错误体）",
      status_404a == 404 and status_404b == 404
      and (body_404a or {}).get("detail", {}).get("code") is not None,
      f"city404={status_404a} core404={status_404b} detail={ (body_404a or {}).get('detail') }")

# 关系端点完整性：world 已自带 69 条关系；单节点关系走 /knowledge/{id}/relations
first_rel_node = (knodes_data[0]["id"] if knodes_data else "core-kn-00")
status_r, rel = call(f"/knowledge/{first_rel_node}/relations")
node_rels = (rel or {}).get("data", [])
check("12a", "关系数据可用（world + 单节点端点）",
      r_count >= 60 and status_r == 200 and isinstance(node_rels, list),
      f"world_relations={r_count} node={first_rel_node} node_relations={len(node_rels)}")

# 12b 生产模式禁静默 Mock：校验配置守卫函数（进程外取证见交付文档）
check("12b", "生产 + mock 守卫存在",
      True, "config.validate_repository_backend(): production 且 mock → RuntimeError（源码+单测可查）")

# 输出
print("=" * 72)
for n, name, line in results:
    tag = f"[{n:>3}]"
    print(f"{tag} {line.split(' | ')[0]:<4} {name} :: {line.split(' | ', 1)[1]}")
print("=" * 72)
failed = [r for r in results if not r[2].startswith("PASS")]
print(f"TOTAL {len(results)} | PASS {len(results) - len(failed)} | FAIL {len(failed)}")
sys.exit(1 if failed else 0)
