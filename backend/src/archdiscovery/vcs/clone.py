"""Клонирование публичных и приватных репозиториев GitHub/GitLab."""

import base64
import os
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import quote, urlsplit

from archdiscovery.vcs.provider import auth_username, detect_provider


class CloneError(RuntimeError):
    pass


# git/libcurl так сообщают, что репозиторий требует авторизации.
_AUTH_ERROR_MARKERS = (
    "could not read username",
    "terminal prompts disabled",
    "authentication failed",
    "http basic: access denied",
    "invalid username or password",
)


def _with_auth_hint(message: str, token: str | None) -> str:
    """Подсказывает, где задать токен, если клон упёрся в авторизацию."""
    if token:
        return message
    lowered = message.lower()
    if not any(marker in lowered for marker in _AUTH_ERROR_MARKERS):
        return message
    return (
        f"{message}\n"
        "Подсказка: репозиторий требует авторизации — укажите токен проекта "
        "или задайте GITLAB_URL/GITLAB_TOKEN для этого GitLab-сервера."
    )


def git_config_env(url: str, token: str | None, provider: str | None = None) -> dict[str, str]:
    """Git-конфиг с Authorization-заголовком через окружение.

    Токен не попадает в аргументы `git` (виден в `ps`) и в URL; заголовок
    ограничен схемой и хостом репозитория. Значение читается git из
    GIT_CONFIG_* (git >= 2.31), поэтому токен виден только в окружении процесса.
    """
    if not token:
        return {}
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"}:
        return {}
    provider = provider or detect_provider(url)
    credentials = base64.b64encode(f"{auth_username(provider)}:{token}".encode()).decode("ascii")
    base = f"{parts.scheme}://{parts.hostname or ''}"
    if parts.port:
        base = f"{base}:{parts.port}"
    base = f"{base}/"
    index = int(os.environ.get("GIT_CONFIG_COUNT", "0"))
    return {
        "GIT_CONFIG_COUNT": str(index + 1),
        f"GIT_CONFIG_KEY_{index}": f"http.{base}.extraheader",
        f"GIT_CONFIG_VALUE_{index}": f"Authorization: Basic {credentials}",
    }


def _redact(text: str, token: str | None) -> str:
    if not token:
        return text
    return text.replace(token, "***").replace(quote(token, safe=""), "***")


def _run(
    arguments: list[str],
    timeout: int,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", **(extra_env or {})}
    return subprocess.run(arguments, capture_output=True, text=True, timeout=timeout, env=env)


def detect_default_branch(
    url: str,
    token: str | None = None,
    timeout: int = 60,
) -> str:
    """Определяет ветку по умолчанию через `git ls-remote --symref ... HEAD`."""
    provider = detect_provider(url)
    try:
        proc = _run(
            ["git", "ls-remote", "--symref", url, "HEAD"],
            timeout,
            extra_env=git_config_env(url, token, provider),
        )
    except (OSError, subprocess.TimeoutExpired):
        return "main"

    if proc.returncode != 0:
        return "main"

    match = re.search(r"ref:\s+refs/heads/(\S+)\s+HEAD", proc.stdout)
    if match:
        return match.group(1)
    match = re.search(r"refs/heads/(\S+)\s+HEAD", proc.stdout)
    return match.group(1) if match else "main"


def _clone(
    url: str,
    branch: str,
    token: str | None,
    dest: Path,
    timeout: int,
) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)

    command = [
        "git",
        "clone",
        "--depth",
        "1",
        "--single-branch",
        "--recurse-submodules",
        "--shallow-submodules",
        "--branch",
        branch,
        url,
        str(dest),
    ]
    try:
        proc = _run(command, timeout, extra_env=git_config_env(url, token))
    except subprocess.TimeoutExpired as exc:
        raise CloneError(f"clone timed out after {timeout}s") from exc

    if proc.returncode != 0:
        message = (proc.stderr or proc.stdout or "git clone failed").strip()
        raise CloneError(_redact(_with_auth_hint(message, token), token))


def clone_repository(
    url: str,
    branch: str | None,
    token: str | None,
    dest: Path,
    timeout: int = 1200,
) -> str:
    """Shallow-клон ветки в dest; возвращает commit sha.

    Если ветка не указана — определяется по умолчанию у провайдера.
    Если указанная ветка отсутствует — один раз пробуем ветку по умолчанию.
    """
    resolved_branch = branch or detect_default_branch(url, token)
    try:
        _clone(url, resolved_branch, token, dest, timeout)
    except CloneError as exc:
        if branch and _is_missing_branch(str(exc)):
            detected = detect_default_branch(url, token)
            if detected and detected != resolved_branch:
                resolved_branch = detected
                _clone(url, resolved_branch, token, dest, timeout)
            else:
                raise
        else:
            raise

    commit = subprocess.run(
        ["git", "-C", str(dest), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    )
    return commit.stdout.strip()


def _is_missing_branch(message: str) -> bool:
    lowered = message.lower()
    return "remote branch" in lowered and "not found" in lowered
