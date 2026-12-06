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

    # ---------- M4.1 AI Provider（沿用同一套 Settings，不另建配置系统）----------
    # "mock" | "openai_compatible"。默认 mock：无密钥也能跑通测试与本地开发。
    ai_provider: str = "mock"
    ai_base_url: str = ""
    ai_api_key: str = ""
    ai_model: str = ""
    # 单次请求超时（秒）；总耗时上限另设，避免重试叠加后无限拉长。
    ai_timeout: float = 30.0
    ai_total_timeout: float = 90.0
    ai_max_retries: int = 2
    ai_temperature: float = 0.2
    ai_max_output_tokens: int = 2048
    # 结构化输出能力：native=强制 response_format；prompt=只靠提示词；
    # auto=先试 native，服务端明确不支持时这一次调用降级为 prompt（记日志）。
    ai_json_mode: str = "auto"
    # 允许客户端在 Playground 里指定的模型白名单；空列表表示只允许 ai_model。
    ai_allowed_models: list[str] = []
    # Playground 是开发调试口，生产环境强制关闭（见 playground_enabled 属性）。
    ai_playground_enabled: bool = True

    # ---------- M4.5.5 身份与归属 ----------
    # "header" | "jwt"。header 只信任客户端自报的 X-Plan-Owner，**不是认证**；
    # 生产环境强制 jwt（见 validate_auth），启动即失败而不是打警告。
    auth_mode: str = "header"
    # HS256 密钥。手写实现只用标准库 hmac/hashlib，不引入 PyJWT。
    auth_jwt_secret: str = ""
    auth_jwt_issuer: str = ""
    auth_jwt_audience: str = ""
    # 从 token 的哪个 claim 取 owner。
    auth_jwt_claim: str = "sub"

    @property
    def is_production(self) -> bool:
        return self.environment.strip().lower() in {"prod", "production"}

    @property
    def playground_enabled(self) -> bool:
        """生产环境一律关闭 Playground，不看布尔值只看环境。"""
        return self.ai_playground_enabled and not self.is_production

    def ai_allowed_model_list(self) -> list[str]:
        """可被客户端选择的模型集合：白名单 ∪ 默认模型，去重保序。"""
        models: list[str] = []
        for item in [self.ai_model, *self.ai_allowed_models]:
            name = (item or "").strip()
            if name and name not in models:
                models.append(name)
        return models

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

    def validate_ai_provider(self) -> None:
        """AI 配置校验：缺必填项时给明确错误，不在调用时才炸。

        mock provider 不需要任何外部配置；openai_compatible 必须有 base_url、
        model 与 api_key，缺任一都当场报错而不是等到第一次真实调用返回 401。
        """
        provider = self.ai_provider.strip().lower()
        if provider not in {"mock", "openai_compatible"}:
            raise ValueError(
                f"AI_PROVIDER must be 'mock' or 'openai_compatible', got {provider!r}"
            )
        if provider == "mock":
            return
        missing: list[str] = []
        if not self.ai_base_url.strip():
            missing.append("AI_BASE_URL")
        if not self.ai_model.strip():
            missing.append("AI_MODEL")
        if not self.ai_api_key.strip():
            missing.append("AI_API_KEY")
        if missing:
            raise RuntimeError(
                f"AI_PROVIDER={provider} requires {', '.join(missing)}; "
                "copy backend/.env.example to backend/.env and fill them in"
            )
        if self.ai_json_mode.strip().lower() not in {"auto", "native", "prompt"}:
            raise ValueError(
                "AI_JSON_MODE must be 'auto', 'native' or 'prompt', "
                f"got {self.ai_json_mode!r}"
            )
        if self.ai_max_retries < 0:
            raise ValueError("AI_MAX_RETRIES must be >= 0")
        if self.ai_timeout <= 0 or self.ai_total_timeout <= 0:
            raise ValueError("AI_TIMEOUT and AI_TOTAL_TIMEOUT must be > 0")

    def validate_auth(self) -> None:
        """认证配置校验（M4.5.5 §7）：生产禁止 header 模式，jwt 必须有密钥。

        这里只做配置层校验；真正的解析与验签在 `app.core.security`。分开放是
        为了让「配置错了」在启动期就炸，而不是等到第一个请求进来才 500。
        """
        mode = self.auth_mode.strip().lower()
        if mode not in {"header", "jwt"}:
            raise ValueError(f"AUTH_MODE must be 'header' or 'jwt', got {mode!r}")
        if mode == "header":
            if self.is_production:
                raise RuntimeError(
                    "AUTH_MODE=header trusts the client-supplied X-Plan-Owner header; "
                    "production must set AUTH_MODE=jwt and AUTH_JWT_SECRET"
                )
            return
        if not self.auth_jwt_secret.strip():
            raise RuntimeError(
                "AUTH_MODE=jwt requires AUTH_JWT_SECRET; "
                "generate one with `python -c \"import secrets;print(secrets.token_urlsafe(48))\"`"
            )


@lru_cache
def get_settings() -> Settings:
    """单例配置，避免每次依赖注入都重新解析 .env。"""
    settings = Settings()
    settings.validate_repository_backend()
    settings.validate_auth()
    return settings
