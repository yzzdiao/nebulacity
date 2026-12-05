"""M3.3 §9 第 4/5 项：真实 DB 变更 → API 刷新可见（可逆）。
直接对开发库做 INSERT + UPDATE，每步调 API 取证，最后 DELETE 回滚，保证库回到原状。
"""
from __future__ import annotations

import json
import urllib.request
from uuid import uuid4

import psycopg

DSN = "postgresql://nebulacity:local_dev_password@127.0.0.1:5434/nebulacity"
API = "http://127.0.0.1:8000/api/v1"
TEST_SLUG = "zz-integration-test-building"
results: list[tuple[str, str]] = []


def api_building_ids() -> set[str]:
    with urllib.request.urlopen(API + "/cities/nebulacity/world", timeout=10) as r:
        body = json.loads(r.read().decode("utf-8"))
    return {b["id"] for b in body["data"]["buildings"]}


def api_building_name(slug: str) -> str | None:
    try:
        with urllib.request.urlopen(f"{API}/buildings/{slug}", timeout=10) as r:
            return json.loads(r.read().decode("utf-8"))["data"]["name"]
    except Exception:
        return None


def main() -> None:
    before = api_building_ids()
    conn = psycopg.connect(DSN, autocommit=True)
    created = False
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM districts WHERE slug='agent-architecture'")
            district_id = cur.fetchone()[0]
            bid = uuid4()
            cur.execute(
                """INSERT INTO buildings (id, slug, district_id, name, building_type, description,
                       x, y, z, visual_config)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (bid, TEST_SLUG, district_id, "INTEGRATION TEST BUILDING", "data-center",
                 "temporary fixture", 10.0, 20.0, 0.0,
                 json.dumps({"kind": "data-center", "type": "research", "rotation_y": 0,
                             "footprint": {"width": 10, "depth": 10}, "height": 50,
                             "variant": 1, "units": 2, "knowledge_node_ids": [],
                             "mastery_status": "not-started"})),
            )
            created = True

        # 4. 新增后刷新（API 无缓存的 DB 直读）能显示
        after_insert = api_building_ids()
        ok4 = TEST_SLUG in after_insert and TEST_SLUG not in before
        results.append(("第4项 新增DB建筑后刷新可见",
                        ("PASS" if ok4 else "FAIL") + f" | before={len(before)} after={len(after_insert)} slug={TEST_SLUG}"))

        # 5. 修改名称后刷新能更新
        with conn.cursor() as cur:
            cur.execute("UPDATE buildings SET name='RENAMED BY INTEGRATION' WHERE slug=%s", (TEST_SLUG,))
        name = api_building_name(TEST_SLUG)
        ok5 = name == "RENAMED BY INTEGRATION"
        results.append(("第5项 修改DB建筑名后刷新更新",
                        ("PASS" if ok5 else "FAIL") + f" | api_name={name}"))
    finally:
        if created:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM buildings WHERE slug=%s", (TEST_SLUG,))
        conn.close()
        # 回滚后再次确认 API 不残留
        after_cleanup = api_building_ids()
        ok_cleanup = TEST_SLUG not in after_cleanup
        results.append(("清理 回滚后库恢复原状",
                        ("PASS" if ok_cleanup else "FAIL") + f" | slug_present={TEST_SLUG in after_cleanup}"))

    for name, line in results:
        print(f"{line.split(' | ')[0]:<4} {name} :: {line.split(' | ', 1)[1]}")
    failed = [r for r in results if not r[1].startswith("PASS")]
    print(f"TOTAL {len(results)} | PASS {len(results)-len(failed)} | FAIL {len(failed)}")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
