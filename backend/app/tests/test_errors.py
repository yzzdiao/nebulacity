"""统一错误处理层测试：500 兜底与 handler 装配。

为什么独立建一个 FastAPI 实例而不往主 app 里塞一个「必炸路由」：
主 app 是全局单例，被所有测试共享；一旦注册了会抛错的路由，后面任何
按路径遍历的测试（比如扫 OpenAPI）都可能误命中它。用独立实例验证
handler 本身，既能证明 500 分支真实有效，又不污染生产装配。
"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.errors import register_error_handlers
from app.schemas.common import ApiResponse


def _make_app() -> FastAPI:
    app = FastAPI()
    register_error_handlers(app)

    @app.get("/boom")
    def boom() -> ApiResponse[str]:
        raise RuntimeError("intentional failure for test")

    @app.get("/ok")
    def ok() -> ApiResponse[str]:
        return ApiResponse(data="fine")

    return app


def test_internal_error_returns_500_without_leaking_details() -> None:
    """未捕获异常 → 500，且响应体不含堆栈 / 异常原文。"""
    client = TestClient(_make_app(), raise_server_exceptions=False)
    response = client.get("/boom")
    assert response.status_code == 500
    body = response.json()
    assert body["detail"]["code"] == 500
    assert body["detail"]["message"] == "Internal server error"
    # 关键：不能把 "intentional failure for test" 这类内部细节漏给客户端。
    assert "intentional" not in response.text


def test_error_handlers_do_not_break_normal_route() -> None:
    """注册 handler 后正常路径不受影响（防止 handler 抢走全部异常）。"""
    client = TestClient(_make_app())
    response = client.get("/ok")
    assert response.status_code == 200
    assert response.json()["data"] == "fine"


def test_route_not_found_is_404() -> None:
    """未知路径走 FastAPI 的 404，并被统一 handler 重写成同一错误体。"""
    client = TestClient(_make_app())
    response = client.get("/does-not-exist")
    assert response.status_code == 404
    assert set(response.json()["detail"].keys()) == {"code", "message"}
