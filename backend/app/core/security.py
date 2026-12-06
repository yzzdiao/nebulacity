"""M4.5.5：身份与归属（owner）解析。

### 这一层解决什么问题

M4.2 起，所有模块用 `X-Plan-Owner` 请求头做隔离维度。它**不是认证**：任何
客户端填什么就是什么。这在开发环境够用（单机调试、隔离测试），但一旦被误当成
安全边界就会出事 —— 改个请求头就能读别人的计划、采集记录、证据与图谱。

§7 的要求可以拆成三条：
1. **有 JWT 就统一用认证依赖取 user_id**；
2. **没有 JWT 时保留开发模式，但明确禁止生产依赖 `X-Plan-Owner`**；
3. **为未来 JWT 保留 Owner Provider 抽象，不许伪造「已实现认证」**。

所以这里的形状是：一个 `OwnerProvider` 协议 + 两个实现（Header / JWT），
装配层按配置选一个。生产环境选 Header 直接启动失败 —— 不是警告，是拒绝启动。

### 为什么 JWT 用标准库手写 HS256

`requirements.txt` 里没有 PyJWT，也没有 cryptography；而 HS256 = `HMAC-SHA256`
本身就是 `hmac` + `hashlib` 两个标准库模块。为验签引入一个新依赖，代价是
供应链面积 + 一个必须长期跟进的版本，收益只是少写 30 行。这里选择手写，
并且**只支持 HS256**：`alg=none` / 非对称算法一律拒绝（算法混淆攻击的入口）。

### 为什么不用 `jwt.decode` 之类的「宽松模式」

`base64.urlsafe_b64decode` 对填充敏感，实现里显式补齐 `=`；`json.loads` 之后
先校验 `alg`、再校验 `exp` / `nbf` / `iss` / `aud`，任何一项不满足都返回
`None`（= 未认证）而不是抛异常 —— 认证失败是正常的业务分支，不该变成 500。
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal, Mapping, Protocol

AuthMode = Literal["header", "jwt"]

ANONYMOUS_OWNER = "anonymous"
OWNER_MAX_LEN = 64

# 允许出现在 owner 里的字符：字母数字与 -_。它会被写进日志、URL 片段与
# 未来的对象键，限制字符集是最省事的注入防护。
_ALLOWED_OWNER_EXTRA = "-_"


class AuthConfigError(RuntimeError):
    """配置层面的认证错误（生产用 header 模式、JWT 密钥缺失等）。"""


@dataclass(frozen=True, slots=True)
class OwnerIdentity:
    """一次请求的归属判定结果。

    `authenticated=False` 表示「这个 owner 是客户端自称的」，只能用于开发与测试；
    `False` 不是错误状态，是**诚实标注**——下游据此决定能否做敏感操作。
    """

    owner: str
    authenticated: bool
    source: str
    subject: str | None = None

    @property
    def is_anonymous(self) -> bool:
        return self.owner == ANONYMOUS_OWNER


def clean_owner(value: str | None) -> str:
    """把任意输入收敛成合法的 owner；不合法一律降级匿名。

    降级而不是 400：owner 只是隔离维度，用户传了个奇怪值时挡住功能没有意义；
    降级后「不同 owner 互相看不到」的语义仍然成立。
    """
    if not value:
        return ANONYMOUS_OWNER
    cleaned = value.strip()
    if not cleaned or len(cleaned) > OWNER_MAX_LEN:
        return ANONYMOUS_OWNER
    if not cleaned.replace("-", "").replace("_", "").isalnum():
        return ANONYMOUS_OWNER
    return cleaned


def _b64url_decode(segment: str) -> bytes:
    """base64url 解码，补齐填充；非法输入抛 ValueError。"""
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _sign(signing_input: bytes, secret: str) -> bytes:
    return hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()


def encode_hs256(payload: Mapping[str, Any], *, secret: str) -> str:
    """签发一个 HS256 token（测试与本地联调用；服务端不签发 token）。"""
    header = {"alg": "HS256", "typ": "JWT"}
    head = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    body = _b64url_encode(json.dumps(dict(payload), separators=(",", ":")).encode("utf-8"))
    signing_input = f"{head}.{body}".encode("ascii")
    return f"{head}.{body}.{_b64url_encode(_sign(signing_input, secret))}"


def decode_hs256(
    token: str,
    *,
    secret: str,
    issuer: str | None = None,
    audience: str | None = None,
    now: datetime | None = None,
    leeway_seconds: int = 30,
) -> dict[str, Any] | None:
    """校验并解出 claims；任何一项不通过都返回 None。

    `now` 可注入，便于测试过期分支而不 sleep。
    """
    if not token or not secret:
        return None
    parts = token.split(".")
    if len(parts) != 3:
        return None
    head_b64, body_b64, sig_b64 = parts
    try:
        header = json.loads(_b64url_decode(head_b64))
        payload = json.loads(_b64url_decode(body_b64))
        signature = _b64url_decode(sig_b64)
    except (ValueError, binascii.Error, json.JSONDecodeError, UnicodeDecodeError):
        return None
    if not isinstance(header, dict) or not isinstance(payload, dict):
        return None
    # 只认 HS256：alg=none 与算法混淆都在这里被挡掉。
    if header.get("alg") != "HS256":
        return None

    expected = _sign(f"{head_b64}.{body_b64}".encode("ascii"), secret)
    if not hmac.compare_digest(expected, signature):
        return None

    current = (now or datetime.now(timezone.utc)).timestamp()
    exp = payload.get("exp")
    if exp is not None:
        try:
            if float(exp) + leeway_seconds < current:
                return None
        except (TypeError, ValueError):
            return None
    nbf = payload.get("nbf")
    if nbf is not None:
        try:
            if float(nbf) - leeway_seconds > current:
                return None
        except (TypeError, ValueError):
            return None
    if issuer is not None and payload.get("iss") != issuer:
        return None
    if audience is not None:
        aud = payload.get("aud")
        if isinstance(aud, list):
            if audience not in aud:
                return None
        elif aud != audience:
            return None
    return payload


class OwnerProvider(Protocol):
    """归属解析端口。装配层按配置选实现，端点只依赖这个协议。"""

    mode: AuthMode

    def resolve(self, authorization: str | None, fallback_header: str | None) -> OwnerIdentity:
        """从请求头解析归属。

        `authorization` 是标准 `Authorization` 头（可能带 `Bearer ` 前缀），
        `fallback_header` 是开发模式的 `X-Plan-Owner`。
        """
        ...


class HeaderOwnerProvider:
    """开发模式：信任 `X-Plan-Owner`，`authenticated=False`。

    这不是「简化版认证」，而是**明确的非认证模式**：字段名就叫 `authenticated=False`，
    任何需要真实身份的判定（未来的删除、审计、计费）都应该拒绝它。
    """

    mode: AuthMode = "header"

    def resolve(self, authorization: str | None, fallback_header: str | None) -> OwnerIdentity:
        # Authorization 存在时优先解释它：客户端同时带两个头时，标准头更可信
        # （但本模式不验签，所以仍然 authenticated=False）。
        if authorization:
            token = _strip_bearer(authorization)
            if token:
                return OwnerIdentity(
                    owner=clean_owner(token), authenticated=False, source="authorization-header"
                )
        return OwnerIdentity(
            owner=clean_owner(fallback_header), authenticated=False, source="x-plan-owner"
        )


class JwtOwnerProvider:
    """HS256 Bearer token 模式：验签通过才算认证。"""

    mode: AuthMode = "jwt"

    def __init__(
        self,
        *,
        secret: str,
        issuer: str | None = None,
        audience: str | None = None,
        claim: str = "sub",
    ) -> None:
        if not secret:
            raise AuthConfigError("AUTH_JWT_SECRET is required when AUTH_MODE=jwt")
        self._secret = secret
        self._issuer = issuer or None
        self._audience = audience or None
        self._claim = claim or "sub"

    def resolve(self, authorization: str | None, fallback_header: str | None) -> OwnerIdentity:
        token = _strip_bearer(authorization)
        if not token:
            # 无 token 一律匿名，**不回退到 X-Plan-Owner**：JWT 模式下继续信任
            # 裸头等于给自己留了后门，届时「切到 JWT」只是换了个字段名。
            return OwnerIdentity(owner=ANONYMOUS_OWNER, authenticated=False, source="no-token")
        payload = decode_hs256(
            token, secret=self._secret, issuer=self._issuer, audience=self._audience
        )
        if payload is None:
            return OwnerIdentity(owner=ANONYMOUS_OWNER, authenticated=False, source="invalid-token")
        subject = payload.get(self._claim)
        if not isinstance(subject, str) or not subject.strip():
            return OwnerIdentity(owner=ANONYMOUS_OWNER, authenticated=False, source="missing-subject")
        return OwnerIdentity(
            owner=clean_owner(subject), authenticated=True, source="jwt", subject=subject
        )


def _strip_bearer(value: str) -> str:
    text = (value or "").strip()
    if text.lower().startswith("bearer "):
        return text[7:].strip()
    return text


def build_owner_provider(
    *,
    mode: str,
    secret: str = "",
    issuer: str = "",
    audience: str = "",
    claim: str = "sub",
    is_production: bool = False,
) -> OwnerProvider:
    """按配置构造 provider；生产环境禁止 header 模式。

    生产拒绝启动而不是打警告：一个「只在日志里说了一句」的安全配置，上线两周后
    没人记得。启动失败是唯一不会被人忽略的提醒。
    """
    normalized = (mode or "").strip().lower()
    if normalized not in {"header", "jwt"}:
        raise AuthConfigError(f"AUTH_MODE must be 'header' or 'jwt', got {mode!r}")
    if normalized == "header":
        if is_production:
            raise AuthConfigError(
                "AUTH_MODE=header trusts a client-supplied header; "
                "production must use AUTH_MODE=jwt with AUTH_JWT_SECRET"
            )
        return HeaderOwnerProvider()
    return JwtOwnerProvider(secret=secret, issuer=issuer or None, audience=audience or None, claim=claim)


__all__ = [
    "ANONYMOUS_OWNER",
    "AuthConfigError",
    "AuthMode",
    "HeaderOwnerProvider",
    "JwtOwnerProvider",
    "OWNER_MAX_LEN",
    "OwnerIdentity",
    "OwnerProvider",
    "build_owner_provider",
    "clean_owner",
    "decode_hs256",
    "encode_hs256",
]
