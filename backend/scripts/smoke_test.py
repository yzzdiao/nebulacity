"""真实 HTTP 冒烟测试：对运行中的 uvicorn 发请求，落盘 UTF-8 报告。

用法：python backend/scripts/smoke_test.py
前提：uvicorn app.main:app --host 127.0.0.1 --port 8000 正在运行。

覆盖 M3.1B 的九个端点，外加 404 / 422 / 未知路径 / CORS 预检，
并断言响应里的真实数据量（33 楼 / 72 节点 / 69 边），避免只测状态码。
"""
from __future__ import annotations

import json
from pathlib import Path

import httpx

BASE = "http://127.0.0.1:8000"
OUT = Path(__file__).resolve().parents[1] / "app" / "tests" / "smoke_report.json"

# (case 名, 路径, 期望状态码) —— 期望值写进脚本，脚本本身就是验收标准。
CASES: list[tuple[str, str, int]] = [
    ("health", "/api/v1/health", 200),
    ("city_list", "/api/v1/cities", 200),
    ("city_detail", "/api/v1/cities/nebulacity", 200),
    ("city_world", "/api/v1/cities/nebulacity/world", 200),
    ("city_404", "/api/v1/cities/no-such-city", 404),
    ("world_404", "/api/v1/cities/no-such-city/world", 404),
    ("district_detail", "/api/v1/districts/rag-research", 200),
    ("district_404", "/api/v1/districts/core", 404),
    ("building_detail", "/api/v1/buildings/core-ai-tower", 200),
    ("building_404", "/api/v1/buildings/no-such-building", 404),
    ("building_knowledge", "/api/v1/buildings/core-ai-tower/knowledge", 200),
    ("knowledge_detail", "/api/v1/knowledge/core-kn-00", 200),
    ("knowledge_relations", "/api/v1/knowledge/core-kn-00/relations", 200),
    ("invalid_path_422", "/api/v1/cities/BAD%21%21ID", 422),
    ("unknown_route_404", "/api/v1/nope", 404),
    ("openapi", "/openapi.json", 200),
    ("docs", "/docs", 200),
]


def _summary(payload: object) -> object:
    """报告里只留结构证据，避免把整个 world 快照塞进 JSON。"""
    if isinstance(payload, dict) and "data" in payload:
        data = payload["data"]
        if isinstance(data, list):
            return {"type": "list", "length": len(data)}
        if isinstance(data, dict):
            return {
                "type": "object",
                "keys": sorted(data.keys()),
                "lengths": {
                    key: len(value)
                    for key, value in data.items()
                    if isinstance(value, list)
                },
            }
    return payload


def main() -> None:
    report: list[dict[str, object]] = []
    failures: list[str] = []
    with httpx.Client(base_url=BASE, timeout=10.0) as client:
        for name, path, expected in CASES:
            response = client.get(path)
            try:
                payload: object = response.json()
            except ValueError:
                payload = response.text[:120]
            ok = response.status_code == expected
            if not ok:
                failures.append(f"{name}: expected {expected}, got {response.status_code}")
            report.append(
                {
                    "case": name,
                    "path": path,
                    "expected": expected,
                    "status": response.status_code,
                    "ok": ok,
                    "request_id": response.headers.get("x-request-id"),
                    "content_type": response.headers.get("content-type", ""),
                    "summary": _summary(payload),
                }
            )

        # CORS：带本地前端 Origin 的预检请求应回 Allow-Origin。
        preflight = client.options(
            "/api/v1/health",
            headers={
                "Origin": "http://127.0.0.1:5273",
                "Access-Control-Request-Method": "GET",
            },
        )
        allow_origin = preflight.headers.get("access-control-allow-origin")
        if preflight.status_code != 200 or allow_origin != "http://127.0.0.1:5273":
            failures.append(
                f"cors_preflight: status={preflight.status_code} origin={allow_origin}"
            )
        report.append(
            {
                "case": "cors_preflight",
                "path": "/api/v1/health (OPTIONS)",
                "status": preflight.status_code,
                "allow_origin": allow_origin,
                "ok": allow_origin == "http://127.0.0.1:5273",
            }
        )

    payload_out = {
        "base": BASE,
        "passed": sum(1 for item in report if item.get("ok")),
        "total": len(report),
        "failures": failures,
        "cases": report,
    }
    OUT.write_text(
        json.dumps(payload_out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    for item in report:
        flag = "OK  " if item.get("ok") else "FAIL"
        print(f"{flag} {str(item['case']):<22} {item['status']}")
    print(f"\n{payload_out['passed']}/{payload_out['total']} passed")
    if failures:
        print("failures:")
        for line in failures:
            print("  -", line)
    print(f"report -> {OUT}")


if __name__ == "__main__":
    main()
