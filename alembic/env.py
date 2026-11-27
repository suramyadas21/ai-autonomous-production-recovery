"""Alembic migration environment.

Imports all service models so autogenerate discovers them.
Uses the sync URL for migrations.
"""

from __future__ import annotations

import os
import sys
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

# Add all service src directories to path so model imports work
BASE = os.path.dirname(os.path.dirname(__file__))
for p in [
    os.path.join(BASE, "shared", "src"),
    os.path.join(BASE, "services", "core-api", "src"),
    os.path.join(BASE, "services", "recovery-orchestrator", "src"),
    os.path.join(BASE, "services", "ai-investigation", "src"),
    os.path.join(BASE, "services", "patch-validation", "src"),
]:
    if p not in sys.path:
        sys.path.insert(0, p)

from shared.db.base import Base  # noqa: E402

# Import all models so they register with Base.metadata
from core_api.db.models import *  # noqa: E402, F401, F403
from recovery_orchestrator.db.models import *  # noqa: E402, F401, F403
from ai_investigation.db.models import *  # noqa: E402, F401, F403
from patch_validation.db.models import *  # noqa: E402, F401, F403

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

# Override URL from environment if available
db_url = os.environ.get("DATABASE_URL")
if db_url:
    config.set_main_option("sqlalchemy.url", db_url)


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
