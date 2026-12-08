from archdiscovery.config import Settings


def test_defaults() -> None:
    settings = Settings()
    assert settings.app_name == "archdiscovery"
    assert settings.database_url.get_secret_value().startswith("postgresql")
    # SecretStr не раскрывает пароль в str/repr
    assert "archdiscovery" not in str(settings.database_url)


def test_cors_origins_non_empty() -> None:
    assert Settings().cors_origins
