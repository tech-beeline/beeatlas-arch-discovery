import base64
import subprocess
from pathlib import Path

import pytest

from archdiscovery.vcs.clone import (
    CloneError,
    _redact,
    clone_repository,
    detect_default_branch,
    git_config_env,
)
from archdiscovery.vcs.provider import detect_provider, resolve_token, same_server


def test_detect_provider() -> None:
    assert detect_provider("https://github.com/o/r") == "github"
    assert detect_provider("https://gitlab.com/g/r") == "gitlab"
    assert detect_provider("https://example.com/g/r") == "other"


def test_git_config_env_gitlab() -> None:
    env = git_config_env("https://gitlab.com/group/project.git", "glpat-abc")
    expected = base64.b64encode(b"oauth2:glpat-abc").decode("ascii")
    assert env["GIT_CONFIG_COUNT"] == "1"
    assert env["GIT_CONFIG_KEY_0"] == "http.https://gitlab.com/.extraheader"
    assert env["GIT_CONFIG_VALUE_0"] == f"Authorization: Basic {expected}"


def test_git_config_env_github() -> None:
    env = git_config_env("https://github.com/owner/project.git", "ghp-abc")
    expected = base64.b64encode(b"x-access-token:ghp-abc").decode("ascii")
    assert env["GIT_CONFIG_VALUE_0"] == f"Authorization: Basic {expected}"


def test_git_config_env_without_token_is_empty() -> None:
    assert git_config_env("https://gitlab.com/group/project.git", None) == {}


def test_git_config_env_preserves_port() -> None:
    env = git_config_env("https://gitlab.local:8443/group/project.git", "token")
    assert env["GIT_CONFIG_KEY_0"] == "http.https://gitlab.local:8443/.extraheader"


def test_git_config_env_appends_to_existing_count(monkeypatch) -> None:
    monkeypatch.setenv("GIT_CONFIG_COUNT", "2")
    env = git_config_env("https://gitlab.com/g/r", "token")
    assert env["GIT_CONFIG_COUNT"] == "3"
    assert env["GIT_CONFIG_KEY_2"] == "http.https://gitlab.com/.extraheader"


def test_redact_removes_token_from_messages() -> None:
    cleaned = _redact("fatal: auth failed for glpat-secret", "glpat-secret")
    assert "glpat-secret" not in cleaned
    assert "***" in cleaned


def test_detect_default_branch_parses_symref(monkeypatch) -> None:
    def fake_run(arguments, **kwargs):
        return subprocess.CompletedProcess(
            arguments,
            0,
            stdout="ref: refs/heads/master\tHEAD\nabc123\tHEAD\n",
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    assert detect_default_branch("https://github.com/o/r") == "master"


def test_detect_default_branch_falls_back_to_main(monkeypatch) -> None:
    def fake_run(arguments, **kwargs):
        return subprocess.CompletedProcess(arguments, 128, stdout="", stderr="boom")

    monkeypatch.setattr(subprocess, "run", fake_run)

    assert detect_default_branch("https://github.com/o/r") == "main"


def test_clone_includes_submodules(monkeypatch, tmp_path) -> None:
    calls = []

    def fake_run(arguments, **kwargs):
        calls.append(arguments)
        if arguments[1] == "clone":
            Path(arguments[-1]).mkdir(parents=True, exist_ok=True)
            return subprocess.CompletedProcess(arguments, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(arguments, 0, stdout="abcdef\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    sha = clone_repository("https://github.com/o/r", "main", None, tmp_path / "repo")

    assert sha == "abcdef"
    clone_command = calls[0]
    assert "--recurse-submodules" in clone_command
    assert "--shallow-submodules" in clone_command


def test_clone_does_not_expose_token_in_argv(monkeypatch, tmp_path) -> None:
    calls = []

    def fake_run(arguments, **kwargs):
        calls.append((arguments, kwargs.get("env", {})))
        if arguments[1] == "clone":
            Path(arguments[-1]).mkdir(parents=True, exist_ok=True)
            return subprocess.CompletedProcess(arguments, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(arguments, 0, stdout="abcdef\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    clone_repository("https://gitlab.com/g/r", "main", "glpat-secret", tmp_path / "repo")

    clone_command, env = calls[0]
    assert "glpat-secret" not in " ".join(clone_command)
    assert env["GIT_CONFIG_VALUE_0"].startswith("Authorization: Basic ")
    assert env["GIT_TERMINAL_PROMPT"] == "0"


def test_same_server_ignores_scheme_and_path() -> None:
    assert same_server("https://git.example.com/group/repo", "https://git.example.com/")
    assert same_server("http://git.example.com:80/group/repo", "http://git.example.com")
    assert not same_server("https://git.example.com/group/repo", "https://git.other.com")
    assert not same_server("https://git.example.com:8443/g/r", "https://git.example.com")


def test_resolve_token_prefers_project_token() -> None:
    token = resolve_token(
        "https://git.example.com/g/r",
        "project-token",
        gitlab_url="https://git.example.com",
        gitlab_token="env-token",
    )
    assert token == "project-token"


def test_resolve_token_falls_back_to_env_for_same_server() -> None:
    token = resolve_token(
        "https://git.example.com/g/r",
        None,
        gitlab_url="https://git.example.com/",
        gitlab_token="env-token",
    )
    assert token == "env-token"


def test_resolve_token_ignores_other_servers() -> None:
    assert (
        resolve_token(
            "https://github.com/o/r",
            None,
            gitlab_url="https://git.example.com",
            gitlab_token="env-token",
        )
        is None
    )


def test_resolve_token_requires_both_env_values() -> None:
    assert (
        resolve_token(
            "https://git.example.com/g/r",
            None,
            gitlab_url="https://git.example.com",
            gitlab_token=None,
        )
        is None
    )
    assert (
        resolve_token(
            "https://git.example.com/g/r",
            None,
            gitlab_url=None,
            gitlab_token="env-token",
        )
        is None
    )


def test_clone_auth_error_has_token_hint(monkeypatch, tmp_path) -> None:
    def fake_run(arguments, **kwargs):
        return subprocess.CompletedProcess(
            arguments,
            128,
            stdout="",
            stderr=(
                "fatal: could not read Username for 'https://git.example.com': "
                "terminal prompts disabled"
            ),
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    with pytest.raises(CloneError) as excinfo:
        clone_repository("https://git.example.com/g/r", "main", None, tmp_path / "repo")

    assert "GITLAB_TOKEN" in str(excinfo.value)


def test_clone_auth_error_has_no_hint_with_token(monkeypatch, tmp_path) -> None:
    def fake_run(arguments, **kwargs):
        return subprocess.CompletedProcess(
            arguments, 128, stdout="", stderr="fatal: Authentication failed"
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    with pytest.raises(CloneError) as excinfo:
        clone_repository("https://git.example.com/g/r", "main", "secret", tmp_path / "repo")

    assert "GITLAB_TOKEN" not in str(excinfo.value)
