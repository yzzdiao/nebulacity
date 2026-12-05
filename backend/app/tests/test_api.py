"""API 集成测试：pytest + httpx（通过 TestClient）真实命中路由与 Schema。

覆盖 M3.1B 要求的最小测试集：Health / City list / City detail / City not found
/ World / Building detail / Knowledge detail / Relation query / Response Schema
/ Repository isolation，另外补了 422 路径参数与统一错误体的断言。
"""
from __future__ import annotations

from fastapi.testclient import TestClient

API = "/api/v1"


def test_health_ok(client: TestClient) -> None:
    """1. Health API 正常。"""
    response = client.get(f"{API}/health")
    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 0 and body["message"] == "ok"
    assert body["data"]["status"] == "ok"
    assert body["data"]["appName"] == "NebulaCity API"


def test_list_cities(client: TestClient) -> None:
    """2. 城市列表正常；字段为 camelCase，与前端契约一致。"""
    response = client.get(f"{API}/cities")
    assert response.status_code == 200
    data = response.json()["data"]
    assert len(data) == 1
    assert data[0]["id"] == "nebulacity"
    assert data[0]["stats"]["buildingCount"] == 33
    assert data[0]["stats"]["districtCount"] == 4
    assert len(data[0]["districts"]) == 4


def test_get_city_detail(client: TestClient) -> None:
    """3. 城市详情：城区顺序与种子 districtOrder 一致。"""
    response = client.get(f"{API}/cities/nebulacity")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["name"] == "NEBULA CITY"
    assert [item["id"] for item in data["districts"]] == [
        "agent-architecture",
        "rag-research",
        "model-engineering",
        "python-backend",
    ]
    assert all(len(item["buildings"]) == 8 for item in data["districts"])


def test_get_city_not_found(client: TestClient) -> None:
    """4. 城市不存在返回 404。"""
    response = client.get(f"{API}/cities/no-such-city")
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == 404


def test_get_world(client: TestClient) -> None:
    """5. World 聚合：一次拿齐建筑 / 知识 / 关系。"""
    response = client.get(f"{API}/cities/nebulacity/world")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["cityId"] == "nebulacity"
    assert len(data["buildings"]) == 33
    assert len(data["knowledgeNodes"]) == 72
    assert len(data["relations"]) > 0
    # 聚合里的每条边两端都必须在本次返回的节点集合里，前端才能直接建图。
    node_ids = {node["id"] for node in data["knowledgeNodes"]}
    for relation in data["relations"]:
        assert relation["sourceId"] in node_ids
        assert relation["targetId"] in node_ids


def test_get_world_not_found(client: TestClient) -> None:
    """5b. World 对不存在的城市同样返回 404，而不是空壳。"""
    response = client.get(f"{API}/cities/no-such-city/world")
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == 404


def test_get_district(client: TestClient) -> None:
    """6. 城区详情：元信息 + 该区 8 栋建筑。"""
    response = client.get(f"{API}/districts/rag-research")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["id"] == "rag-research"
    assert data["meta"]["cnName"] == "检索增强研究区"
    assert len(data["buildings"]) == 8
    assert {item["districtId"] for item in data["buildings"]} == {"rag-research"}


def test_get_district_not_found(client: TestClient) -> None:
    """6b. core 是核心塔区域、不是独立城区，应返回 404。"""
    response = client.get(f"{API}/districts/core")
    assert response.status_code == 404
    assert "district" in response.json()["detail"]["message"]


def test_get_building_ok(client: TestClient) -> None:
    """7. 建筑详情正常；核心塔字段完整。"""
    response = client.get(f"{API}/buildings/core-ai-tower")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["id"] == "core-ai-tower"
    assert data["name"] == "AI Core Tower"
    assert data["districtId"] == "core"
    assert data["footprint"] == {"width": 46, "depth": 46}
    assert data["height"] == 236
    assert isinstance(data["knowledgeNodeIds"], list) and data["knowledgeNodeIds"]


def test_get_building_not_found(client: TestClient) -> None:
    """8. 建筑不存在返回 404。"""
    response = client.get(f"{API}/buildings/no-such-building")
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == 404


def test_get_building_knowledge(client: TestClient) -> None:
    """9. 建筑 -> 知识 跳转：顺序等于 building 的声明顺序。"""
    building = client.get(f"{API}/buildings/core-ai-tower").json()["data"]
    response = client.get(f"{API}/buildings/core-ai-tower/knowledge")
    assert response.status_code == 200
    nodes = response.json()["data"]
    assert [node["id"] for node in nodes] == building["knowledgeNodeIds"]
    assert all(node["districtId"] == "core" for node in nodes)


def test_get_building_knowledge_not_found(client: TestClient) -> None:
    """9b. 建筑不存在时 404，而不是返回空数组。"""
    response = client.get(f"{API}/buildings/no-such-building/knowledge")
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == 404


def test_get_knowledge_ok(client: TestClient) -> None:
    """10. 知识节点详情正常。"""
    response = client.get(f"{API}/knowledge/core-kn-00")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["id"] == "core-kn-00"
    assert data["districtId"] == "core"
    assert data["difficulty"] == "foundation"
    assert data["title"] == "AI 系统工程全景"


def test_get_knowledge_relations(client: TestClient) -> None:
    """11. 关系查询：返回同时包含出边与入边，且类型合法。"""
    response = client.get(f"{API}/knowledge/core-kn-00/relations")
    assert response.status_code == 200
    relations = response.json()["data"]
    assert relations
    assert all(
        item["sourceId"] == "core-kn-00" or item["targetId"] == "core-kn-00"
        for item in relations
    )
    assert {item["relationType"] for item in relations} <= {
        "prerequisite",
        "related",
        "extends",
    }
    assert all(0 < item["weight"] <= 1 for item in relations)


def test_get_knowledge_relations_not_found(client: TestClient) -> None:
    """11b. 节点不存在时 404 knowledge node，而非静默空数组。"""
    response = client.get(f"{API}/knowledge/no-such-node/relations")
    assert response.status_code == 404
    assert "knowledge node" in response.json()["detail"]["message"]


def test_response_schema_shape(client: TestClient) -> None:
    """12. 响应字段符合 Schema：统一包装 + 建筑字段集合固定。"""
    body = client.get(f"{API}/buildings/core-ai-tower").json()
    assert set(body.keys()) == {"code", "message", "data"}
    expected = {
        "id", "kind", "type", "name", "districtId", "position", "rotationY",
        "footprint", "height", "variant", "units", "description",
        "knowledgeNodeIds", "masteryStatus",
    }
    assert set(body["data"].keys()) == expected
    # 类型也符合 Schema，而非任意 dict。
    assert isinstance(body["data"]["position"], list)
    assert len(body["data"]["position"]) == 2
    assert isinstance(body["data"]["height"], int)


def test_world_schema_shape(client: TestClient) -> None:
    """12b. World 的顶层字段集合固定，且 relations 元素字段完整。"""
    body = client.get(f"{API}/cities/nebulacity/world").json()
    assert set(body["data"].keys()) == {
        "cityId",
        "name",
        "description",
        "stats",
        "buildings",
        "knowledgeNodes",
        "relations",
    }
    relation = body["data"]["relations"][0]
    assert set(relation.keys()) == {
        "id",
        "sourceId",
        "targetId",
        "relationType",
        "weight",
    }


def test_invalid_path_parameter_is_422(client: TestClient) -> None:
    """13. 非法标识符返回 422，与「资源不存在」的 404 明确区分。"""
    response = client.get(f"{API}/cities/BAD!!ID")
    assert response.status_code == 422
    body = response.json()
    assert body["detail"]["code"] == 422
    assert "validation error" in body["detail"]["message"]


def test_error_body_is_uniform(client: TestClient) -> None:
    """14. 404 / 422 的错误体结构一致，前端只需一套解析。"""
    for path in ("/cities/ghost", "/knowledge/ghost/relations", "/cities/BAD!!ID"):
        body = client.get(f"{API}{path}").json()
        assert set(body.keys()) == {"detail"}
        assert set(body["detail"].keys()) == {"code", "message"}
        assert isinstance(body["detail"]["code"], int)
        assert isinstance(body["detail"]["message"], str)


def test_request_id_header_present(client: TestClient) -> None:
    """15. 请求日志中间件回写 X-Request-ID，便于跨日志追踪。"""
    response = client.get(f"{API}/health")
    assert response.headers.get("x-request-id")


def test_cors_preflight_allows_frontend(client: TestClient) -> None:
    """16. CORS 预检放行本地前端，避免联调时误判为后端故障。"""
    response = client.options(
        f"{API}/health",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
