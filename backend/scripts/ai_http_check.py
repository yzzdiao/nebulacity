"""M4.1 真实 HTTP 联调：用本地桩服务验证「非 Mock」的完整链路。

为什么需要这个脚本（而不是只跑 pytest）：
单元测试用 `httpx.MockTransport` 替换了 transport，能验证逻辑但验证不了
「真的能连上一个 HTTP 服务、真的把 Bearer 头发出去、真的处理真实 socket 错误」。
本脚本起一个**真实的本地 OpenAI 兼容桩服务**（127.0.0.1，随机端口），然后让
`OpenAICompatibleProvider` 通过真实 TCP 访问它。

覆盖 6 项：
1. 成功路径：真实 HTTP 200 → 结构化内容 + token 用量透传。
2. JSON 模式降级：桩服务对 `response_format` 返回 400，真实降级为 prompt 重发。
3. 401：真实 401 → AIAuthenticationError，且不重试。
4. 429：真实 429 + Retry-After → 重试后成功，retryCount=1。
5. 5xx 超限：连续 500 → 用尽重试后返回失败结果，调用次数等于 1+maxRetries。
6. 超时：桩服务故意 sleep 超过 timeout → AITimeoutError。

全程零 API Key、零外网。
"""
from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

# 强制走 openai_compatible 且指向本地桩；必须在 import app 之前设置，
# 因为 get_settings() 是 lru_cache 的单例。
PORT = _free_port = None


def _pick_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


# ---------------------------------------------------------------- 桩服务

class StubState:
    """桩服务的行为开关，由各检查项在请求前设置。"""

    def __init__(self) -> None:
        self.mode = "ok"
        self.calls: list[dict[str, Any]] = []
        self.fail_json_mode = False


STATE = StubState()


class StubHandler(BaseHTTPRequestHandler):
    # 关掉默认的 stderr access log，输出只保留我们自己的检查结论。
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 约定
        length = int(self.headers.get("content-length", "0"))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {}

        STATE.calls.append(
            {
                "auth": self.headers.get("authorization", ""),
                "model": payload.get("model"),
                "native": "response_format" in payload,
                "path": self.path,
            }
        )

        if STATE.mode == "timeout":
            # 比客户端 timeout 更久，逼出真实的 socket 读超时。
            time.sleep(1.2)

        if STATE.mode == "401":
            return self._send(401, {"error": {"message": "invalid api key"}})
        if STATE.mode == "429":
            # 只有第一次返回 429，之后放行，用于验证"重试后成功"。
            if len(STATE.calls) == 1:
                return self._send(
                    429, {"error": {"message": "rate limited"}}, headers={"Retry-After": "0"}
                )
        if STATE.mode == "500":
            return self._send(500, {"error": {"message": "upstream boom"}})
        if STATE.fail_json_mode and "response_format" in payload:
            return self._send(
                400,
                {"error": {"message": "response_format is not supported by this model"}},
            )

        content = json.dumps(
            {
                "title": "Real HTTP Plan",
                "description": "来自本地桩服务的真实 HTTP 响应",
                "nodes": [
                    {"name": "异步 IO", "type": "foundation", "description": "真实 socket"},
                    {"name": "RAG", "type": "application", "description": "检索增强"},
                ],
            },
            ensure_ascii=False,
        )
        return self._send(
            200,
            {
                "model": "stub-model-v1",
                "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 37, "completion_tokens": 91},
            },
        )

    def _send(self, status: int, body: dict[str, Any], headers: dict[str, str] | None = None):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)


def start_stub() -> tuple[ThreadingHTTPServer, int]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), StubHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


# ---------------------------------------------------------------- 检查

RESULTS: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str) -> None:
    RESULTS.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")


def main() -> int:
    # 先起桩服务拿到真实端口，再把端口写进环境变量：反过来做会有端口竞争
    # （探测用 socket 关闭到 http.server 绑定之间的窗口可能被别人抢走）。
    server, port = start_stub()
    print(f"stub listening on 127.0.0.1:{port}")

    os.environ.update(
        {
            "AI_PROVIDER": "openai_compatible",
            "AI_BASE_URL": f"http://127.0.0.1:{port}/v1",
            "AI_MODEL": "stub-model-v1",
            "AI_API_KEY": "sk-stub-not-a-real-key",
            "AI_JSON_MODE": "auto",
            "AI_MAX_RETRIES": "2",
            "AI_TIMEOUT": "1",
            "AI_TOTAL_TIMEOUT": "6",
            "AI_PLAYGROUND_ENABLED": "true",
            "ENVIRONMENT": "development",
            "REPOSITORY_BACKEND": "mock",
        }
    )

    try:
        from fastapi.testclient import TestClient

        from app.main import app

        with TestClient(app) as client:
            # --- 1. 成功路径 ---------------------------------------------------
            STATE.mode, STATE.fail_json_mode, STATE.calls = "ok", False, []
            r = client.post(
                "/api/v1/ai/playground",
                json={"userPrompt": "给我一个计划", "responseSchema": "KnowledgePlanDraft"},
            )
            data = r.json().get("data", {})
            ok = (
                r.status_code == 200
                and data.get("success") is True
                and data.get("provider") == "openai_compatible"
                and data.get("model") == "stub-model-v1"
                and data.get("inputTokens") == 37
                and data.get("outputTokens") == 91
                and len(data.get("content", {}).get("nodes", [])) == 2
            )
            record(
                "1 real-http success",
                ok,
                f"status={r.status_code} success={data.get('success')} "
                f"tokens={data.get('inputTokens')}/{data.get('outputTokens')} "
                f"authHeader={'bearer' if STATE.calls and STATE.calls[0]['auth'].startswith('Bearer ') else 'MISSING'}",
            )

            # --- 2. JSON 模式降级 -----------------------------------------------
            STATE.mode, STATE.fail_json_mode, STATE.calls = "ok", True, []
            r = client.post(
                "/api/v1/ai/playground",
                json={"userPrompt": "再给我一个", "responseSchema": "KnowledgePlanDraft"},
            )
            data = r.json().get("data", {})
            native_flags = [call["native"] for call in STATE.calls]
            ok = (
                data.get("success") is True
                and native_flags == [True, False]
                and data.get("model") == "stub-model-v1"
            )
            record(
                "2 json-mode downgrade",
                ok,
                f"calls={len(STATE.calls)} nativeSequence={native_flags} success={data.get('success')}",
            )

            # --- 3. 401 不重试 ---------------------------------------------------
            STATE.mode, STATE.fail_json_mode, STATE.calls = "401", False, []
            r = client.post("/api/v1/ai/playground", json={"userPrompt": "x"})
            data = r.json().get("data", {})
            ok = (
                data.get("success") is False
                and data.get("errorCode") == "ai_authentication_error"
                and len(STATE.calls) == 1
            )
            record(
                "3 http-401 no-retry",
                ok,
                f"errorCode={data.get('errorCode')} calls={len(STATE.calls)}",
            )

            # --- 4. 429 重试后成功 ------------------------------------------------
            STATE.mode, STATE.fail_json_mode, STATE.calls = "429", False, []
            r = client.post("/api/v1/ai/playground", json={"userPrompt": "x"})
            data = r.json().get("data", {})
            ok = (
                data.get("success") is True
                and data.get("retryCount") == 1
                and len(STATE.calls) == 2
            )
            record(
                "4 http-429 retried",
                ok,
                f"retryCount={data.get('retryCount')} calls={len(STATE.calls)}",
            )

            # --- 5. 5xx 用尽重试 ---------------------------------------------------
            STATE.mode, STATE.fail_json_mode, STATE.calls = "500", False, []
            r = client.post("/api/v1/ai/playground", json={"userPrompt": "x"})
            data = r.json().get("data", {})
            ok = (
                data.get("success") is False
                and data.get("errorCode") == "ai_model_unavailable_error"
                and len(STATE.calls) == 3
                and data.get("retryCount") == 2
            )
            record(
                "5 http-500 exhausts retries",
                ok,
                f"errorCode={data.get('errorCode')} calls={len(STATE.calls)} retryCount={data.get('retryCount')}",
            )

            # --- 6. 真实 socket 超时 -----------------------------------------------
            STATE.mode, STATE.fail_json_mode, STATE.calls = "timeout", False, []
            r = client.post("/api/v1/ai/playground", json={"userPrompt": "x"})
            data = r.json().get("data", {})
            ok = data.get("success") is False and data.get("errorCode") == "ai_timeout_error"
            record(
                "6 real socket timeout",
                ok,
                f"errorCode={data.get('errorCode')} latencyMs={data.get('latencyMs')}",
            )
    finally:
        server.shutdown()

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\nTOTAL {len(RESULTS)} | PASS {passed} | FAIL {len(RESULTS) - passed}")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
