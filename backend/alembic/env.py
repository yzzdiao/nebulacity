"""Alembic 环境：从 pydantic-settings 读取 DSN，目标元数据来自 app.models 的 Base。

DSN 优先级：环境变量 NEBULA_ALEMBIC_DSN > settings.database_url。
这样测试库 upgrade/downgrade 可以用同一个 env.py 而不改代码。
"""
from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.core.config import get_settings
from app.core.database import Base
import app.models  # noqa: F401 —— 导入以注册全部 20 个实体到 Base.metadata

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

dsn = os.environ.get("NEBULA_ALEMBIC_DSN") or get_settings().database_url
config.set_main_option("sqlalchemy.url", dsn.replace("%", "%%"))
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """离线模式：只生成 SQL 脚本，不连接数据库。"""
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """在线模式：连接数据库执行迁移。"""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata, compare_type=True
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
