"""SSRF 防护：URL 校验、DNS 解析、IP 段判定、重定向复核。

设计原则：**永不交给 httpx 自动重定向**，因为自动跟随不会让我们在每一跳
重新做 DNS 解析与 IP 判定（DNS rebinding 与「先通过校验再重定向到内网」是
两个经典绕过）。

`resolver` 可注入，便于测试用固定 IP 而不依赖真实 DNS。生产默认用
`socket.getaddrinfo` 并解析**全部**返回地址——只要有一个落在禁止段就拒绝。
"""
from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

from app.acquisition.exceptions import SSRFBlockedError

ALLOWED_SCHEMES = frozenset({"http", "https"})
MAX_REDIRECTS = 3

# 禁止访问的 IP 段。ipaddress 的 is_* 覆盖大部分，这里补两个它不覆盖的：
# CGNAT 100.64/10、云元数据 169.254/16（link-local 已含，显式列出便于审计）。
_EXTRA_BLOCKED_NETWORKS = (
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("192.0.0.0/24"),
    ipaddress.ip_network("198.18.0.0/15"),
)


def _is_blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str | None:
    if ip.is_unspecified:
        return "unspecified address"
    if ip.is_loopback:
        return "loopback address"
    if ip.is_link_local:
        return "link-local address"
    if ip.is_private:
        return "private address"
    if ip.is_reserved:
        return "reserved address"
    if ip.is_multicast:
        return "multicast address"
    for net in _EXTRA_BLOCKED_NETWORKS:
        if ip.version == net.version and ip in net:
            return f"blocked network {net}"
    return None


def _looks_like_numeric_host(host: str) -> bool:
    """识别十进制/十六进制 IP 字面量（绕过域名校验的常见写法）。"""
    h = host.strip()
    if not h:
        return False
    try:
        if h.lower().startswith("0x"):
            ipaddress.ip_address(int(h, 16))
            return True
        if h.isdigit():
            ipaddress.ip_address(int(h, 10))
            return True
    except ValueError:
        return False
    return False


@dataclass(slots=True)
class UrlPolicy:
    """可注入的 URL 校验策略。"""

    resolver: object = field(default=socket.getaddrinfo, repr=False)
    max_redirects: int = MAX_REDIRECTS
    allow_private: bool = False  # 仅供测试注入 transport 时使用，生产恒 False

    def resolve(self, host: str) -> list[str]:
        """返回主机名解析到的全部 IP 字符串。"""
        if self.allow_private:
            return []
        result = self.resolver(host, None, socket.AF_UNSPEC, socket.SOCK_STREAM)  # type: ignore[misc]
        ips: list[str] = []
        for item in result:
            addr = item[4][0]
            if addr not in ips:
                ips.append(addr)
        return ips


def validate_url(url: str, *, policy: UrlPolicy | None = None) -> str:
    """校验 URL 的 scheme / 凭据 / IP；返回规范化 URL。命中禁止段抛 SSRFBlockedError。"""
    policy = policy or UrlPolicy()
    try:
        parts = urlsplit(url.strip())
    except ValueError as exc:
        raise SSRFBlockedError(url, f"malformed URL: {exc}") from exc

    scheme = parts.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise SSRFBlockedError(url, f"scheme {scheme!r} not allowed")
    if not parts.hostname:
        raise SSRFBlockedError(url, "missing hostname")
    if parts.username or parts.password:
        raise SSRFBlockedError(url, "URL credentials are not allowed")

    host = parts.hostname.rstrip(".")
    port = parts.port  # 触发非法端口的 ValueError
    if port is not None and not (1 <= port <= 65535):
        raise SSRFBlockedError(url, f"invalid port {port}")

    candidates: list[str] = []
    try:
        ipaddress.ip_address(host.strip("[]"))
        candidates.append(host.strip("[]"))
    except ValueError:
        if _looks_like_numeric_host(host):
            raise SSRFBlockedError(url, "numeric host literal is not allowed")
        candidates = policy.resolve(host)
        if not candidates and not policy.allow_private:
            raise SSRFBlockedError(url, "hostname did not resolve")

    for value in candidates:
        try:
            ip = ipaddress.ip_address(value)
        except ValueError as exc:
            raise SSRFBlockedError(url, f"resolver returned invalid IP {value!r}") from exc
        if not policy.allow_private:
            reason = _is_blocked_ip(ip)
            if reason:
                raise SSRFBlockedError(url, f"{host} resolves to {ip} ({reason})")

    return urlunsplit((scheme, parts.netloc, parts.path, parts.query, ""))


def check_redirect(original: str, target: str, *, policy: UrlPolicy | None = None) -> str:
    """校验重定向目标；相对 URL 基于原始 URL 解析。"""
    from urllib.parse import urljoin

    resolved = urljoin(original, target)
    return validate_url(resolved, policy=policy)


__all__ = ["ALLOWED_SCHEMES", "MAX_REDIRECTS", "UrlPolicy", "check_redirect", "validate_url"]
