"""第 1 课可运行 demo：两种读配置方式的真实差别。

跑法（项目内 venv，禁止系统 Python）：
  cd D:\\AIHarness\\NebulaCity
  .\\backend\\.venv\\Scripts\\python.exe docs\\demo_L01_config.py

教学用途：让"配置校验早还是晚"这个抽象问题，用真实输出自己说话。
"""
from __future__ import annotations

import os

from pydantic import ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict


def read_with_getenv() -> str:
    """方式一：裸 os.getenv —— 缺值时返回 None，错误拖到业务用到时才炸。"""
    os.environ.pop("DEMO_PORT", None)  # 故意不设置
    raw = os.environ.get("DEMO_PORT")  # 此刻返回 None，没有任何异常
    print(f"  os.getenv('DEMO_PORT') -> {raw!r}（没报错，看起来一切正常）")
    try:
        port = int(raw)  # 真正用的时候才炸
        return f"  port={port}"
    except Exception as exc:  # noqa: BLE001 - 教学演示，故意抓全部
        return f"  [运行时才炸] {type(exc).__name__}: {exc}"


class DemoSettings(BaseSettings):
    """方式二：Pydantic Settings —— 创建那一刻就把整份配置校验完。"""

    model_config = SettingsConfigDict(env_prefix="DEMO_", extra="ignore")

    port: int = 8080  # 有默认值：没设置也能跑
    api_key: str  # 必填：没设置就当场报错


def read_with_settings() -> str:
    os.environ.pop("DEMO_API_KEY", None)  # 故意不设置必填项
    try:
        cfg = DemoSettings()  # 装配期校验
        return f"  port={cfg.port}, api_key 已读到"
    except ValidationError as exc:
        return f"  [装配期就炸] {type(exc).__name__}:\n{exc}"


if __name__ == "__main__":
    print("=== ① os.getenv 方式 ===")
    print(read_with_getenv())
    print("\n=== ② Pydantic Settings 方式 ===")
    print(read_with_settings())
