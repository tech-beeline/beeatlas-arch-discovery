from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from archdiscovery.crypto import DEFAULT_TOKEN_KEY


class Settings(BaseSettings):
    """Настройки сервиса, читаются из переменных окружения."""

    model_config = SettingsConfigDict(env_file=None, extra="ignore", case_sensitive=False)

    app_name: str = "archdiscovery"
    log_level: str = "INFO"

    # SecretStr, чтобы строка подключения не попадала в repr/логи целиком.
    database_url: SecretStr = SecretStr(
        "postgresql+psycopg://archdiscovery:archdiscovery@localhost:5432/archdiscovery"
    )
    data_dir: str = "/data"

    token_encryption_key: str = DEFAULT_TOKEN_KEY

    # GitLab по умолчанию: токен из GITLAB_TOKEN применяется к репозиториям
    # на сервере GITLAB_URL, если у проекта не задан собственный токен.
    gitlab_url: str | None = None
    gitlab_token: str | None = None

    clone_timeout: int = 1200
    analyzer_timeout: int = 3600
    keep_repos: bool = False

    cors_origins: list[str] = ["http://localhost:8080", "http://localhost:5173"]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
