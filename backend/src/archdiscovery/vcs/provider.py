"""Определение провайдера репозитория по URL и выбор токена для клонирования."""

from urllib.parse import SplitResult, urlsplit

PROVIDERS = {"github", "gitlab", "other"}
_DEFAULT_PORTS = {"http": 80, "https": 443}


def detect_provider(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    if "github" in host:
        return "github"
    if "gitlab" in host:
        return "gitlab"
    return "other"


def auth_username(provider: str) -> str:
    """Username для Basic-auth при клонировании с токеном."""
    return "x-access-token" if provider == "github" else "oauth2"


def repo_name_from_url(url: str) -> str:
    """Имя проекта из URL репозитория: последний сегмент пути без «.git».

    `https://gitlab.example.com/group/demo.git` → `demo`;
    если путь пуст — имя хоста.
    """
    parts = urlsplit(url)
    name = parts.path.rstrip("/").rsplit("/", 1)[-1]
    if name.lower().endswith(".git"):
        name = name[: -len(".git")]
    return name or (parts.hostname or "project")


def _port(parts: SplitResult) -> int | None:
    try:
        return parts.port or _DEFAULT_PORTS.get(parts.scheme.lower())
    except ValueError:  # некорректный порт в URL
        return None


def same_server(url: str, base_url: str | None) -> bool:
    """True, если URL и base_url указывают на один сервер (хост + порт).

    Схема и путь не важны: `https://git.example.com/g/r` и
    `https://git.example.com/` — один сервер.
    """
    if not base_url:
        return False
    try:
        left = urlsplit(url)
        right = urlsplit(base_url)
    except ValueError:
        return False
    host = (left.hostname or "").lower()
    base_host = (right.hostname or "").lower()
    if not host or not base_host or host != base_host:
        return False
    return _port(left) == _port(right)


def resolve_token(
    url: str,
    project_token: str | None = None,
    *,
    gitlab_url: str | None = None,
    gitlab_token: str | None = None,
) -> str | None:
    """Токен для клонирования: явный токен проекта важнее GITLAB_TOKEN.

    GITLAB_TOKEN применяется только к репозиториям на сервере из GITLAB_URL,
    чтобы не отдавать корпоративный токен сторонним хостам.
    """
    if project_token:
        return project_token
    if not gitlab_token or not same_server(url, gitlab_url):
        return None
    return gitlab_token
