"""应用配置：环境变量驱动，敏感信息只从 .env / 环境变量读取。"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = BACKEND_DIR / ".env"


class Settings(BaseSettings):
    """环境驱动配置；Repository 后端必须显式选择，生产禁止静默回退 Mock。"""

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "NebulaCity API"
    app_version: str = "0.1.0"
    api_prefix: str = "/api/v1"
    environment: str = "development"

    cors_allow_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5273",
        "http://127.0.0.1:5273",
    ]

    database_url: str = "postgresql+psycopg://nebulacity:local_dev_password@127.0.0.1:5434/nebulacity"
    test_database_url: str = (
        "postgresql+psycopg://nebulacity:local_dev_password@127.0.0.1:5434/nebulacity_test"
    )
    # "mock" | "postgres" —— 默认 mock 保证 M3.1 回归基线；生产强制 postgres。
    repository_backend: str = "mock"

    @property
    def is_production(self) -> bool:
        return self.environment.strip().lower() in {"prod", "production"}

    def validate_repository_backend(self) -> None:
        """启动时校验：生产环境不允许 Mock 后端（禁止静默回退）。"""
        backend = self.repository_backend.strip().lower()
        if backend not in {"mock", "postgres"}:
            raise ValueError(
                f"REPOSITORY_BACKEND must be 'mock' or 'postgres', got {backend!r}"
            )
        if self.is_production and backend == "mock":
            raise RuntimeError(
                "production environment must use REPOSITORY_BACKEND=postgres; "
                "silent fallback to Mock is forbidden"
            )


@lru_cache
def get_settings() -> Settings:
    """单例配置，避免每次依赖注入都重新解析 .env。"""
    settings = Settings()
    settings.validate_repository_backend()
    return settings
