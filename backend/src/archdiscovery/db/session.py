from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from archdiscovery.config import settings


def _connect_args(url: str) -> dict:
    if url.startswith("postgresql"):
        return {"options": "-c search_path=archdiscovery,public"}
    return {}


_database_url = settings.database_url.get_secret_value()

engine = create_engine(
    _database_url,
    pool_pre_ping=True,
    connect_args=_connect_args(_database_url),
)
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)


def get_session() -> Iterator[Session]:
    """FastAPI-зависимость: сессия SQLAlchemy на запрос."""
    with SessionLocal() as session:
        yield session
