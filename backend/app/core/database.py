"""数据库会话基础设施（M3.2 真实 PostgreSQL 持久化）。

设计要点：
- engine 懒加载：导入模块不连库；M3.1 Mock 回归测试全程零连接。
- Session 生命周期 = 一个请求（FastAPI Depends 的 get_session 生成器）。
  绝无全局共享 Session；sessionmaker 只是工厂，不是 Session。
- 事务所有权在 UnitOfWork；Repository 只 flush 不 commit。
- 支持测试库 DSN 覆盖（NEBULA_TEST_DATABASE_URL / test_database_url）。
"""
from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings

_engines: dict[str, Engine] = {}
_session_factories: dict[str, sessionmaker[Session]] = {}


class Base(DeclarativeBase):
    """ORM 声明基类；所有映射类由 app.models 导入时注册。"""


def get_engine(dsn: str | None = None) -> Engine:
    """按 DSN 懒创建并缓存引擎；不传 DSN 用当前配置的 database_url。"""
    key = dsn or get_settings().database_url
    if key not in _engines:
        _engines[key] = create_engine(
            key,
            pool_pre_ping=True,
            future=True,
        )
    return _engines[key]


def get_session_factory(dsn: str | None = None) -> sessionmaker[Session]:
    """按 DSN 懒创建 sessionmaker（工厂，不是 Session 本身）。"""
    key = dsn or get_settings().database_url
    if key not in _session_factories:
        _session_factories[key] = sessionmaker(
            bind=get_engine(key), expire_on_commit=False, autoflush=False
        )
    return _session_factories[key]


def get_session() -> Generator[Session, None, None]:
    """FastAPI 请求级 Session 依赖；退出时自动关闭，绝不跨请求共享。"""
    with get_session_factory()() as session:
        yield session


def get_test_engine() -> Engine:
    """独立测试库引擎：与开发库隔离，URL 来自配置，不硬编码密码。"""
    return get_engine(get_settings().test_database_url)


def get_test_session_factory() -> sessionmaker[Session]:
    return get_session_factory(get_settings().test_database_url)


def reset_database_state() -> None:
    """仅用于测试中重置全局引擎 / 会话工厂，避免测试间互相污染。"""
    for engine in _engines.values():
        engine.dispose()
    _engines.clear()
    _session_factories.clear()


def engine_dsn_for_docs(dsn: str | None = None) -> str:
    """生成仅用于文档的 DSN 摘要（隐藏密码）。"""
    value = dsn or get_settings().database_url
    url = make_url(value)
    if url.password:
        return url.render_as_string(hide_password=True)
    return value
