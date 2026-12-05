"""UnitOfWork：事务所有权唯一持有者（M3.2 §6）。

规则：
- Repository 只做 flush，不 commit / rollback；
- UoW 在 `with` 块内持有唯一 Session，业务失败整体 rollback；
- 读路径不需要显式事务，SQLAlchemy autobegin 管理。
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.orm import Session

from app.core.database import get_session_factory


class UnitOfWork:
    """一个业务操作 = 一个 Session = 一个事务。"""

    def __init__(self, session: Session) -> None:
        self.session = session

    @classmethod
    def from_default(cls) -> "UnitOfWork":
        return cls(get_session_factory()())

    @classmethod
    def from_session(cls, session: Session) -> "UnitOfWork":
        """测试或请求级注入：复用外部 Session，不新建。"""
        return cls(session)

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()

    def flush(self) -> None:
        """拿自增/默认生成的主键，但不结束事务。"""
        self.session.flush()

    def close(self) -> None:
        self.session.close()


@contextmanager
def unit_of_work(session: Session | None = None) -> Iterator[UnitOfWork]:
    """事务上下文：正常退出 commit，异常退出 rollback。"""
    owns_session = session is None
    uow = UnitOfWork(session) if session is not None else UnitOfWork.from_default()
    try:
        yield uow
        uow.commit()
    except Exception:
        uow.rollback()
        raise
    finally:
        if owns_session:
            uow.close()


__all__ = ["UnitOfWork", "unit_of_work"]
