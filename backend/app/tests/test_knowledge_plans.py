"""M4.2 知识计划生成测试（§8 全部 12 类 + 边界）。

**全部用 MockProvider**：任务书 §8 明确「禁止调用真实模型」。这里通过
`app.dependency_overrides[get_ai_service]` 注入一个真实 `AIService`（内部包
`MockAIProvider`），因此走的是完整链路——路由 → PlanService → AIService →
Provider → StructuredOutputEngine → Pydantic，只有「模型」是假的。

**为什么五段 JSON 要按顺序排队**：Provider 的 `_queue` 是 FIFO，五个阶段依次各
取一段。这样「第 3 阶段坏了」可以精确注入（只在第 3 个位置放坏数据），
而不用把整个生成改成桩函数——桩掉 PlanService 就等于不测编排了。
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.ai.exceptions import AITimeoutError, AIProviderError
from app.ai.providers.mock import MockAIProvider
from app.ai.services.ai_service import AIService
from app.core.config import Settings
from app.knowledge_plans.prompts import PROMPT_VERSION
from app.knowledge_plans.validation import topological_order

OWNER_A = {"X-Plan-Owner": "alice"}
OWNER_B = {"X-Plan-Owner": "bob"}
GEN_URL = "/api/v1/knowledge-plans/generate"


# ================================================================= 工具


def make_settings(**overrides: Any) -> Settings:
    """构造不读 .env 的 Settings（否则本机 .env 会污染用例）。"""
    base: dict[str, Any] = {
        "ai_provider": "mock",
        "ai_model": "test-model",
        "ai_max_retries": 0,
        "ai_timeout": 5.0,
        "ai_total_timeout": 10.0,
        "ai_json_mode": "auto",
        "environment": "development",
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)


def _goal_stage() -> str:
    return json.dumps(
        {
            "goal": "系统掌握 AI 工程",
            "targetOutcome": "能独立上线一个 RAG 服务并通过评测",
            "currentLevel": "intermediate",
            "timeConstraint": "12 weeks",
            "constraints": ["每周 10 小时"],
            "successCriteria": ["能部署 RAG 服务", "能写离线评测"],
        },
        ensure_ascii=False,
    )


def _domain_stage() -> str:
    return json.dumps(
        {
            "domains": [
                {
                    "id": "dom-python",
                    "name": "Python 工程基础",
                    "description": "并发模型与测试方法",
                    "learningObjectives": ["掌握协程调度"],
                    "priority": "high",
                    "estimatedHours": 14,
                    "nodes": [],
                },
                {
                    "id": "dom-llm",
                    "name": "LLM 应用",
                    "description": "检索增强与评测",
                    "learningObjectives": ["把外部资料接进生成链路"],
                    "priority": "medium",
                    "estimatedHours": 14,
                    "nodes": [],
                },
            ]
        },
        ensure_ascii=False,
    )


def _node_stage() -> str:
    return json.dumps(
        {
            "nodes": [
                {
                    "id": "node-async",
                    "domainId": "dom-python",
                    "name": "异步编程",
                    "description": "事件循环、协程与 await 的调度语义",
                    "category": "skill",
                    "difficulty": "foundation",
                    "learningObjectives": ["能写出不阻塞的批处理"],
                    "estimatedHours": 6,
                    "prerequisites": [],
                },
                {
                    "id": "node-testing",
                    "domainId": "dom-python",
                    "name": "测试与调试",
                    "description": "分层测试与失败注入",
                    "category": "procedure",
                    "difficulty": "intermediate",
                    "learningObjectives": ["能定位异步泄漏"],
                    "estimatedHours": 8,
                    "prerequisites": ["node-async"],
                },
                {
                    "id": "node-rag",
                    "domainId": "dom-llm",
                    "name": "RAG 检索增强",
                    "description": "检索、拼装上下文并控制幻觉",
                    "category": "concept",
                    "difficulty": "advanced",
                    "learningObjectives": ["能搭一条检索链路"],
                    "estimatedHours": 10,
                    "prerequisites": ["node-testing"],
                },
                {
                    "id": "node-eval",
                    "domainId": "dom-llm",
                    "name": "评测与回归",
                    "description": "离线评测集与回归门槛",
                    "category": "meta",
                    "difficulty": "advanced",
                    "learningObjectives": ["能定义通过标准"],
                    "estimatedHours": 4,
                    "prerequisites": ["node-rag"],
                },
            ]
        },
        ensure_ascii=False,
    )


def _relation_stage() -> str:
    return json.dumps(
        {
            "relations": [
                {
                    "sourceNodeId": "node-async",
                    "targetNodeId": "node-testing",
                    "relationType": "prerequisite",
                    "reason": "先理解调度才能定位竞态",
                },
                {
                    "sourceNodeId": "node-testing",
                    "targetNodeId": "node-rag",
                    "relationType": "prerequisite",
                    "reason": "检索链路必须可测",
                },
                {
                    "sourceNodeId": "node-rag",
                    "targetNodeId": "node-eval",
                    "relationType": "prerequisite",
                    "reason": "先有链路才有评测对象",
                },
                {
                    "sourceNodeId": "node-async",
                    "targetNodeId": "node-rag",
                    "relationType": "related",
                    "reason": "并发批处理常用于批量检索",
                },
            ]
        },
        ensure_ascii=False,
    )


def _phase_stage() -> str:
    return json.dumps(
        {
            "title": "AI 工程 12 周路线",
            "description": "从并发基础到可评测的 RAG 服务",
            "learningPhases": [
                {
                    "id": "ph-1",
                    "title": "轨道一 并发基础",
                    "order": 1,
                    "nodeIds": ["node-async"],
                    "estimatedHours": 6,
                    "completionCriteria": ["批处理不阻塞事件循环"],
                },
                {
                    "id": "ph-2",
                    "title": "轨道二 工程纪律",
                    "order": 2,
                    "nodeIds": ["node-testing"],
                    "estimatedHours": 8,
                    "completionCriteria": ["能写失败注入测试"],
                },
                {
                    "id": "ph-3",
                    "title": "轨道三 检索链路",
                    "order": 3,
                    "nodeIds": ["node-rag"],
                    "estimatedHours": 10,
                    "completionCriteria": ["端到端问答可复现"],
                },
                {
                    "id": "ph-4",
                    "title": "轨道四 评测收口",
                    "order": 4,
                    "nodeIds": ["node-eval"],
                    "estimatedHours": 4,
                    "completionCriteria": ["有回归门槛"],
                },
            ],
        },
        ensure_ascii=False,
    )


def all_stages() -> list[str]:
    return [
        _goal_stage(),
        _domain_stage(),
        _node_stage(),
        _relation_stage(),
        _phase_stage(),
    ]


def queue_stages(provider: MockAIProvider, payloads: list[str] | None = None) -> None:
    for text in payloads or all_stages():
        provider.queue_text(text)


# ================================================================= fixtures


@pytest.fixture
def plan_client(monkeypatch: pytest.MonkeyPatch):
    """带 AI 依赖覆盖的 TestClient，并清空草稿 store。

    每个用例都 reset，否则上一条用例的草稿会被 dedupe 命中，测「重新生成」时
    会拿到 reused=True 而看不到真实编排。
    """
    from app.api.v1 import deps_ai, deps_plan
    from app.main import app as fastapi_app

    deps_plan.reset_plan_state()
    created: list[TestClient] = []

    def _build(provider: MockAIProvider, **settings_overrides: Any) -> TestClient:
        service = AIService(provider, settings=make_settings(**settings_overrides))
        fastapi_app.dependency_overrides[deps_ai.get_ai_service] = lambda: service
        client = TestClient(fastapi_app)
        created.append(client)
        return client

    yield _build

    fastapi_app.dependency_overrides.clear()
    deps_plan.reset_plan_state()
    for client in created:
        client.close()


def generate(client: TestClient, *, headers: dict[str, str] = OWNER_A, **extra: Any) -> dict:
    body: dict[str, Any] = {"goal": "系统掌握 AI 工程"}
    body.update(extra)
    response = client.post(GEN_URL, json=body, headers=headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["code"] == 0
    return payload["data"]


# ================================================================= 1 正常生成


def test_generate_happy_path(plan_client) -> None:
    provider = MockAIProvider()
    queue_stages(provider)
    client = plan_client(provider)

    data = generate(client, currentLevel="intermediate", timeConstraint="12 weeks")

    assert data["success"] is True
    assert data["status"] == "draft"
    assert data["reused"] is False
    plan = data["plan"]
    assert plan["title"] == "AI 工程 12 周路线"
    assert len(plan["nodes"]) == 4
    assert len(plan["domains"]) == 2
    assert len(plan["learningPhases"]) == 4

    # 领域 nodes 由服务端按 domainId 回填，不采信模型自报
    by_domain = {d["id"]: d["nodes"] for d in plan["domains"]}
    assert by_domain["dom-python"] == ["node-async", "node-testing"]
    assert by_domain["dom-llm"] == ["node-rag", "node-eval"]

    # 工时由节点求和覆盖（6+8+10+4）
    assert plan["totalEstimatedHours"] == pytest.approx(28.0)

    meta = data["generationMetadata"]
    assert meta["promptVersion"] == PROMPT_VERSION
    assert meta["stageCount"] == 5
    assert [s["stage"] for s in meta["stages"]] == [
        "goal_analysis",
        "domain_decomposition",
        "node_generation",
        "relation_generation",
        "phase_planning",
    ]
    # 五个阶段都是 Mock 声明 64/128，全部有值才能求和
    assert meta["inputTokens"] == 64 * 5
    assert meta["outputTokens"] == 128 * 5
    assert meta["dedupeReused"] is False
    # 五次外呼 = 五次 provider 调用
    assert len(provider.calls) == 5


def test_generate_prompt_carries_goal_and_version(plan_client) -> None:
    """Prompt 里必须带用户目标与版本标记——版本是 §7 的可追溯要求。"""
    provider = MockAIProvider()
    queue_stages(provider)
    client = plan_client(provider)

    generate(client, goal="系统掌握 AI 工程")

    first = provider.calls[0]
    assert "系统掌握 AI 工程" in first.user_prompt
    assert first.metadata["prompt_version"] == PROMPT_VERSION
    assert first.metadata["stage"] == "goal_analysis"
    # 阶段 2 的输入必须携带阶段 1 的产出，否则各阶段会各写一套理解
    assert "能独立上线一个 RAG 服务" in provider.calls[1].user_prompt


# ================================================================= 2 Schema 校验失败


def test_schema_validation_failure_marks_draft_failed(plan_client) -> None:
    """第 1 阶段就答坏：200 + success=false + status=failed。"""
    provider = MockAIProvider()
    provider.queue_text('{"goal": "x"}')  # 缺 targetOutcome / successCriteria
    client = plan_client(provider)

    data = generate(client)

    assert data["success"] is False
    assert data["status"] == "failed"
    assert data["plan"] is None
    assert data["errorCode"] == "ai_schema_validation_error"
    # 只有一次外呼：失败后不再继续后面的阶段
    assert len(provider.calls) == 1
    assert data["generationMetadata"]["stageCount"] == 1


def test_non_json_output_marks_draft_failed(plan_client) -> None:
    provider = MockAIProvider()
    provider.queue_text("这不是 JSON")
    client = plan_client(provider)

    data = generate(client, goal="另一个目标")

    assert data["success"] is False
    assert data["errorCode"] == "ai_response_parse_error"


# ================================================================= 3/4 关系悬空与自环


def _patch(client: TestClient, draft_id: str, plan: dict[str, Any]) -> Any:
    return client.patch(
        f"/api/v1/knowledge-plans/{draft_id}",
        json={"plan": plan},
        headers=OWNER_A,
    )


def test_patch_rejects_dangling_relation(plan_client) -> None:
    provider = MockAIProvider()
    queue_stages(provider)
    client = plan_client(provider)
    data = generate(client)
    plan = data["plan"]

    plan["relations"].append(
        {
            "sourceNodeId": "node-async",
            "targetNodeId": "node-ghost",
            "relationType": "prerequisite",
            "reason": "指向不存在的节点",
        }
    )
    response = _patch(client, data["draftId"], plan)

    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail["code"] == 422
    codes = {issue["code"] for issue in detail["issues"]}
    assert "dangling_node" in codes


def test_patch_rejects_self_dependency(plan_client) -> None:
    provider = MockAIProvider()
    queue_stages(provider)
    client = plan_client(provider)
    data = generate(client)
    plan = data["plan"]

    plan["relations"].append(
        {
            "sourceNodeId": "node-rag",
            "targetNodeId": "node-rag",
            "relationType": "prerequisite",
            "reason": "自环",
        }
    )
    response = _patch(client, data["draftId"], plan)

    assert response.status_code == 422
    codes = {issue["code"] for issue in response.json()["detail"]["issues"]}
    assert "self_dependency" in codes


def test_patch_rejects_cycle(plan_client) -> None:
    """把最前面的边反过来，形成 async→testing→rag→async 的环。"""
    provider = MockAIProvider()
    queue_stages(provider)
    client = plan_client(provider)
    data = generate(client)
    plan = data["plan"]

    plan["relations"].append(
        {
            "sourceNodeId": "node-rag",
            "targetNodeId": "node-async",
            "relationType": "prerequisite",
            "reason": "人为造环",
        }
    )
    response = _patch(client, data["draftId"], plan)

    assert response.status_code == 422
    issues = response.json()["detail"]["issues"]
    codes = {issue["code"] for issue in issues}
    assert "circular_dependency" in codes
    # 环上的节点要点名，否则用户不知道改哪条边
    cycle_issue = next(i for i in issues if i["code"] == "circular_dependency")
    assert "node-async" in cycle_issue["message"]
    assert "node-rag" in cycle_issue["message"]


# ================================================================= 5 阶段引用不存在


def test_patch_rejects_phase_unknown_node(plan_client) -> None:
    provider = MockAIProvider()
    queue_stages(provider)
    client = plan_client(provider)
    data = generate(client)
    plan = data["plan"]

    plan["learningPhases"][0]["nodeIds"].append("node-ghost")
    response = _patch(client, data["draftId"], plan)

    assert response.status_code == 422
    codes = {issue["code"] for issue in response.json()["detail"]["issues"]}
    assert "missing_node_reference" in codes


def test_patch_rejects_uncovered_node(plan_client) -> None:
    """把节点从所有阶段里拿掉 → 它永远不会被安排学习。"""
    provider = MockAIProvider()
    queue_stages(provider)
    client = plan_client(provider)
    data = generate(client)
    plan = data["plan"]

    plan["learningPhases"] = [
        phase
        for phase in plan["learningPhases"]
        if "node-eval" not in phase["nodeIds"]
    ]
    response = _patch(client, data["draftId"], plan)

    assert response.status_code == 422
    codes = {issue["code"] for issue in response.json()["detail"]["issues"]}
    assert "incomplete_phase_coverage" in codes


# ================================================================= 6 超时与模型异常


def test_timeout_is_reported_as_failure_not_500(plan_client) -> None:
    provider = MockAIProvider()
    provider.queue_error(AITimeoutError("upstream timed out"))
    client = plan_client(provider, ai_max_retries=0)

    data = generate(client)

    assert data["success"] is False
    assert data["status"] == "failed"
    assert data["errorCode"] == "ai_timeout_error"


def test_model_error_is_reported_with_code(plan_client) -> None:
    provider = MockAIProvider()
    provider.queue_error(AIProviderError("model exploded"))
    client = plan_client(provider, ai_max_retries=0)

    data = generate(client)

    assert data["success"] is False
    assert data["errorCode"] == "ai_provider_error"


# ================================================================= 7 修改与版本


def test_update_title_bumps_revision_and_records_version(plan_client) -> None:
    provider = MockAIProvider()
    queue_stages(provider)
    client = plan_client(provider)
    data = generate(client)
    draft_id = data["draftId"]

    response = client.patch(
        f"/api/v1/knowledge-plans/{draft_id}",
        json={"title": "改过的标题"},
        headers=OWNER_A,
    )
    assert response.status_code == 200, response.text
    updated = response.json()["data"]
    assert updated["plan"]["title"] == "改过的标题"
    assert updated["revision"] == 2

    versions = client.get(
        f"/api/v1/knowledge-plans/{draft_id}/versions", headers=OWNER_A
    ).json()["data"]
    # created → generated → user_edit_meta
    assert [v["reason"] for v in versions] == ["created", "generated", "user_edit_meta"]
    assert [v["version"] for v in versions] == [1, 2, 3]


def test_update_structure_revalidates(plan_client) -> None:
    """合法的结构修改要能通过，并保留原 generationMetadata。"""
    provider = MockAIProvider()
    queue_stages(provider)
    client = plan_client(provider)
    data = generate(client)
    plan = data["plan"]
    original_prompt_version = plan["generationMetadata"]["promptVersion"]

    plan["description"] = "改写的描述"
    response = _patch(client, data["draftId"], plan)

    assert response.status_code == 200, response.text
    updated = response.json()["data"]
    assert updated["plan"]["description"] == "改写的描述"
    assert updated["plan"]["generationMetadata"]["promptVersion"] == original_prompt_version


# ================================================================= 8/9 确认与终态


def test_confirm_marks_terminal_and_blocks_further_edit(plan_client) -> None:
    provider = MockAIProvider()
    queue_stages(provider)
    client = plan_client(provider)
    data = generate(client)
    draft_id = data["draftId"]

    confirmed = client.post(
        f"/api/v1/knowledge-plans/{draft_id}/confirm", headers=OWNER_A
    )
    assert confirmed.status_code == 200, confirmed.text
    body = confirmed.json()["data"]
    assert body["status"] == "confirmed"
    assert body["materialized"] is False
    assert body["confirmedAt"]

    # 终态不可再改
    blocked = client.patch(
        f"/api/v1/knowledge-plans/{draft_id}",
        json={"title": "后悔了"},
        headers=OWNER_A,
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["currentStatus"] == "confirmed"


def test_confirm_is_idempotent(plan_client) -> None:
    provider = MockAIProvider()
    queue_stages(provider)
    client = plan_client(provider)
    draft_id = generate(client)["draftId"]

    first = client.post(f"/api/v1/knowledge-plans/{draft_id}/confirm", headers=OWNER_A)
    second = client.post(f"/api/v1/knowledge-plans/{draft_id}/confirm", headers=OWNER_A)

    assert first.status_code == second.status_code == 200
    versions = client.get(
        f"/api/v1/knowledge-plans/{draft_id}/versions", headers=OWNER_A
    ).json()["data"]
    # 第二次确认不应再写一条版本
    assert [v["reason"] for v in versions].count("confirmed") == 1


def test_materialize_without_wiring_returns_501(plan_client) -> None:
    """落库通道未接线时必须显式失败，不能假装成功。"""
    provider = MockAIProvider()
    queue_stages(provider)
    client = plan_client(provider)
    draft_id = generate(client)["draftId"]

    response = client.post(
        f"/api/v1/knowledge-plans/{draft_id}/confirm",
        json={"materialize": True},
        headers=OWNER_A,
    )
    assert response.status_code == 501
    assert "not wired" in response.json()["detail"]["message"]

    # 而且草稿没被误标成 confirmed
    detail = client.get(f"/api/v1/knowledge-plans/{draft_id}", headers=OWNER_A).json()
    assert detail["data"]["status"] == "draft"


def test_reject_marks_terminal(plan_client) -> None:
    provider = MockAIProvider()
    queue_stages(provider)
    client = plan_client(provider)
    draft_id = generate(client)["draftId"]

    rejected = client.post(
        f"/api/v1/knowledge-plans/{draft_id}/reject", headers=OWNER_A
    )
    assert rejected.status_code == 200
    assert rejected.json()["data"]["status"] == "rejected"

    confirm_after = client.post(
        f"/api/v1/knowledge-plans/{draft_id}/confirm", headers=OWNER_A
    )
    assert confirm_after.status_code == 409


# ================================================================= 10 重复提交


def test_same_goal_reuses_draft(plan_client) -> None:
    provider = MockAIProvider()
    queue_stages(provider)
    client = plan_client(provider)

    first = generate(client)
    second = generate(client)

    assert second["reused"] is True
    assert second["draftId"] == first["draftId"]
    # 复用不再外呼
    assert len(provider.calls) == 5


def test_idempotency_key_reuses_even_after_edit(plan_client) -> None:
    provider = MockAIProvider()
    queue_stages(provider)
    client = plan_client(provider)

    first = generate(client, idempotencyKey="click-1")
    # 改标题让内容变化，但 idempotencyKey 仍指向同一份草稿
    client.patch(
        f"/api/v1/knowledge-plans/{first['draftId']}",
        json={"title": "改过"},
        headers=OWNER_A,
    )
    second = generate(client, idempotencyKey="click-1")

    assert second["reused"] is True
    assert second["draftId"] == first["draftId"]
    assert len(provider.calls) == 5


def test_confirmed_draft_is_not_reused(plan_client) -> None:
    """已确认的草稿不再被 dedupe 命中——否则用户想重做会一直拿回旧计划。"""
    provider = MockAIProvider()
    queue_stages(provider)
    client = plan_client(provider)

    first = generate(client)
    client.post(
        f"/api/v1/knowledge-plans/{first['draftId']}/confirm", headers=OWNER_A
    )

    queue_stages(provider)
    second = generate(client)

    assert second["reused"] is False
    assert second["draftId"] != first["draftId"]


# ================================================================= 11 用户隔离


def test_owner_isolation(plan_client) -> None:
    provider = MockAIProvider()
    queue_stages(provider)
    client = plan_client(provider)

    mine = generate(client, headers=OWNER_A)
    draft_id = mine["draftId"]

    # 别人看不到
    assert (
        client.get(f"/api/v1/knowledge-plans/{draft_id}", headers=OWNER_B).status_code
        == 404
    )
    assert (
        client.patch(
            f"/api/v1/knowledge-plans/{draft_id}",
            json={"title": "劫持"},
            headers=OWNER_B,
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/knowledge-plans/{draft_id}/confirm", headers=OWNER_B
        ).status_code
        == 404
    )
    # 列表也不含别人的
    assert client.get("/api/v1/knowledge-plans", headers=OWNER_B).json()["data"] == []
    listed = client.get("/api/v1/knowledge-plans", headers=OWNER_A).json()["data"]
    assert [item["draftId"] for item in listed] == [draft_id]


def test_anonymous_owner_when_header_absent(plan_client) -> None:
    provider = MockAIProvider()
    queue_stages(provider)
    client = plan_client(provider)

    response = client.post(GEN_URL, json={"goal": "系统掌握 AI 工程"})
    assert response.status_code == 200
    body = response.json()["data"]
    assert body["success"] is True

    detail = client.get(f"/api/v1/knowledge-plans/{body['draftId']}").json()["data"]
    assert detail["owner"] == "anonymous"


# ================================================================= 12 详情/列表/拓扑


def test_detail_and_list_projection(plan_client) -> None:
    provider = MockAIProvider()
    queue_stages(provider)
    client = plan_client(provider)
    data = generate(client)

    detail = client.get(
        f"/api/v1/knowledge-plans/{data['draftId']}", headers=OWNER_A
    ).json()["data"]
    assert detail["status"] == "draft"
    assert detail["revision"] == 1
    assert len(detail["plan"]["nodes"]) == 4

    listed = client.get("/api/v1/knowledge-plans", headers=OWNER_A).json()["data"]
    assert len(listed) == 1
    item = listed[0]
    assert item["nodeCount"] == 4
    assert item["domainCount"] == 2
    assert item["totalEstimatedHours"] == pytest.approx(28.0)
    assert item["promptVersion"] == PROMPT_VERSION


def test_order_endpoint_returns_topological_order(plan_client) -> None:
    provider = MockAIProvider()
    queue_stages(provider)
    client = plan_client(provider)
    data = generate(client)

    body = client.get(
        f"/api/v1/knowledge-plans/{data['draftId']}/order", headers=OWNER_A
    ).json()["data"]
    order = body["order"]
    assert body["count"] == 4
    assert len(order) == 4
    assert order == ["node-async", "node-testing", "node-rag", "node-eval"]


def test_order_matches_direct_topological_helper(plan_client) -> None:
    """端点与服务端辅助函数必须同源，否则前端看到的顺序会和校验不一致。"""
    provider = MockAIProvider()
    queue_stages(provider)
    client = plan_client(provider)
    data = generate(client)

    body = client.get(
        f"/api/v1/knowledge-plans/{data['draftId']}/order", headers=OWNER_A
    ).json()["data"]

    from app.knowledge_plans.schemas import KnowledgePlanDraft

    plan = KnowledgePlanDraft.model_validate(data["plan"])
    assert body["order"] == topological_order(plan)


# ================================================================= 13 模型脏输出清洗


def test_dirty_relations_are_pruned_before_validation(plan_client) -> None:
    """模型常见的三类坏边（自环/悬空/重复）在装配前裁掉，生成仍然成功。"""
    provider = MockAIProvider()
    good = all_stages()
    dirty_relations = json.dumps(
        {
            "relations": [
                {
                    "sourceNodeId": "node-async",
                    "targetNodeId": "node-testing",
                    "relationType": "prerequisite",
                    "reason": "正常边",
                },
                {
                    "sourceNodeId": "node-rag",
                    "targetNodeId": "node-rag",
                    "relationType": "prerequisite",
                    "reason": "自环",
                },
                {
                    "sourceNodeId": "node-ghost",
                    "targetNodeId": "node-rag",
                    "relationType": "prerequisite",
                    "reason": "悬空",
                },
                {
                    "sourceNodeId": "node-async",
                    "targetNodeId": "node-testing",
                    "relationType": "prerequisite",
                    "reason": "重复",
                },
                {
                    "sourceNodeId": "node-testing",
                    "targetNodeId": "node-rag",
                    "relationType": "prerequisite",
                    "reason": "正常边",
                },
                {
                    "sourceNodeId": "node-rag",
                    "targetNodeId": "node-eval",
                    "relationType": "prerequisite",
                    "reason": "正常边",
                },
            ]
        },
        ensure_ascii=False,
    )
    queue_stages(provider, [good[0], good[1], good[2], dirty_relations, good[4]])
    client = plan_client(provider)

    data = generate(client)

    assert data["success"] is True, data
    relations = data["plan"]["relations"]
    assert len(relations) == 3
    for relation in relations:
        assert relation["sourceNodeId"] != relation["targetNodeId"]
        assert relation["targetNodeId"] != "node-ghost"


def test_domains_declared_by_model_are_ignored(plan_client) -> None:
    """阶段 2 自报的 domain.nodes 必须被丢弃，节点唯一真源是阶段 3。"""
    provider = MockAIProvider()
    stages = all_stages()
    poisoned = json.dumps(
        {
            "domains": [
                {
                    "id": "dom-python",
                    "name": "Python 工程基础",
                    "description": "x",
                    "priority": "high",
                    "estimatedHours": 6,
                    "nodes": ["ghost-a", "ghost-b"],
                }
            ]
        },
        ensure_ascii=False,
    )
    # 领域阶段只给一个域，节点阶段仍然给两个域的节点 —— 域外节点会被报成孤儿域
    queue_stages(provider, [stages[0], poisoned, stages[2], stages[3], stages[4]])
    client = plan_client(provider)

    data = generate(client)

    assert data["success"] is False
    assert data["status"] == "failed"
    codes = {issue["code"] for issue in data["validationIssues"]}
    assert "orphan_domain" in codes


# ================================================================= 14 输入校验


def test_goal_too_short_rejected_by_schema(plan_client) -> None:
    provider = MockAIProvider()
    client = plan_client(provider)

    response = client.post(GEN_URL, json={"goal": "x"}, headers=OWNER_A)

    assert response.status_code == 422
    assert "detail" in response.json()


def test_detail_before_generation_completes_is_409(plan_client) -> None:
    """generating / failed 的草稿没有 plan 内容，详情必须 409 而不是空 plan。"""
    provider = MockAIProvider()
    provider.queue_text("坏数据")
    client = plan_client(provider)

    data = generate(client)
    assert data["status"] == "failed"

    response = client.get(
        f"/api/v1/knowledge-plans/{data['draftId']}", headers=OWNER_A
    )
    assert response.status_code == 409
    assert response.json()["detail"]["currentStatus"] == "failed"


def test_unknown_draft_returns_404(plan_client) -> None:
    provider = MockAIProvider()
    client = plan_client(provider)

    response = client.get("/api/v1/knowledge-plans/plan-doesnotexist", headers=OWNER_A)
    assert response.status_code == 404
    body = response.json()
    assert body["detail"]["code"] == 404
    assert "not found" in body["detail"]["message"]


# ================================================================= 15 并发


def test_concurrent_generate_creates_single_draft(plan_client) -> None:
    """并发点两次「生成」只能得到一份草稿，且不会重复外呼。

    契约：先到的请求正常生成；后到的拿到**同一份** draftId，但内容还没产出，
    因此返回 success=false + errorCode=plan_generation_in_progress，让前端按
    draftId 轮询而不是再排一次五阶段生成（那样会真的多花一次模型调用）。
    """
    provider = MockAIProvider()
    queue_stages(provider)  # 只有一组：真跑两次的话第二组必然队空
    client = plan_client(provider)

    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(generate, client) for _ in range(2)]
        results = [future.result() for future in futures]

    draft_ids = {item["draftId"] for item in results}
    assert len(draft_ids) == 1, draft_ids

    # 两种时序都合法，但都必须满足「只有一份草稿、只跑一次生成」：
    #   真并发  → 后到的看到 generating，返回 in_progress
    #   串行化  → 后到的看到已完成的草稿，直接复用
    pending = [item for item in results if not item["success"]]
    for item in pending:
        assert item["errorCode"] == "plan_generation_in_progress"
    assert len(pending) <= 1
    # 五阶段只跑一次：mock provider 的 calls 恰好 5 条
    assert len(provider.calls) == 5
