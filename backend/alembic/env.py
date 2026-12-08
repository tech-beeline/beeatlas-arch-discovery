from logging.config import fileConfig

from sqlalchemy import create_engine, pool, text

from alembic import context
from archdiscovery.config import settings
from archdiscovery.db.base import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

# URL берём напрямую из настроек, минуя alembic.ini/ConfigParser:
# set_main_option интерполирует «%» и на пароле с «%» печатает в лог
# строку подключения целиком (включая пароль).
url = settings.database_url.get_secret_value()
is_postgres = url.startswith("postgresql")


def run_migrations_offline() -> None:
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        version_table_schema="archdiscovery" if is_postgres else None,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(url, poolclass=pool.NullPool)
    with connectable.connect() as connection:
        if is_postgres:
            connection.execute(text("CREATE SCHEMA IF NOT EXISTS archdiscovery"))
            connection.commit()
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            version_table_schema="archdiscovery" if is_postgres else None,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
