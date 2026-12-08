"""Единый сценарий: POST /api/analyze — URL + токен → проект → запуск анализа."""

import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from archdiscovery.config import settings
from archdiscovery.crypto import TokenCipher
from archdiscovery.db import models
from archdiscovery.vcs.provider import repo_name_from_url

REPO_URL = "https://gitlab.example.com/group/demo"


def analyze(client: TestClient, **overrides) -> dict:
    payload = {"repo_url": REPO_URL, "token": "secret-token"}
    payload.update(overrides)
    response = client.post("/api/analyze", json=payload)
    assert response.status_code == 202
    return response.json()


def get_cipher() -> TokenCipher:
    return TokenCipher(settings.token_encryption_key)


def test_analyze_creates_project_and_starts_run(client: TestClient, session: Session) -> None:
    body = analyze(client)

    assert body["created"] is True
    project = body["project"]
    assert project["name"] == "demo"
    assert project["repo_url"] == REPO_URL
    assert project["provider"] == "gitlab"
    assert "token" not in project

    run = body["run"]
    assert run["status"] == "queued"
    assert run["project_id"] == project["id"]

    # запуск числится за проектом в БД
    stored = session.get(models.Project, uuid.UUID(project["id"]))
    assert stored is not None
    runs = client.get(f"/api/projects/{project['id']}/runs").json()
    assert [item["id"] for item in runs] == [run["id"]]


def test_analyze_token_is_encrypted(client: TestClient, session: Session) -> None:
    body = analyze(client)
    project = session.get(models.Project, uuid.UUID(body["project"]["id"]))
    assert project is not None
    assert project.token_encrypted
    assert project.token_encrypted != "secret-token"
    assert get_cipher().decrypt(project.token_encrypted) == "secret-token"


def test_analyze_reuses_existing_project(client: TestClient) -> None:
    first = analyze(client)
    # другой вариант того же URL: суффикс .git и хвостовой «/»
    second = analyze(client, repo_url=f"{REPO_URL}.git", token="other-token")

    assert second["created"] is False
    assert second["project"]["id"] == first["project"]["id"]
    # каждый вызов — новый запуск
    runs = client.get(f"/api/projects/{first['project']['id']}/runs").json()
    assert len(runs) == 2


def test_analyze_updates_stale_token(client: TestClient, session: Session) -> None:
    analyze(client, token="old-token")
    analyze(client, token="new-token")

    projects = session.query(models.Project).all()
    assert len(projects) == 1
    assert get_cipher().decrypt(projects[0].token_encrypted) == "new-token"


def test_analyze_keeps_token_when_not_provided(client: TestClient, session: Session) -> None:
    first = analyze(client, token="secret-token")
    analyze(client, token=None)

    project = session.get(models.Project, uuid.UUID(first["project"]["id"]))
    assert project is not None
    assert get_cipher().decrypt(project.token_encrypted) == "secret-token"


def test_analyze_matches_project_created_via_projects_api(client: TestClient) -> None:
    created = client.post(
        "/api/projects",
        json={"name": "demo", "repo_url": f"{REPO_URL}/", "token": "secret-token"},
    )
    assert created.status_code == 201

    body = analyze(client, repo_url=REPO_URL)
    assert body["created"] is False
    assert body["project"]["id"] == created.json()["id"]


def test_analyze_public_repo_without_token(client: TestClient, session: Session) -> None:
    body = analyze(client, repo_url="https://github.com/owner/public-repo", token=None)

    assert body["created"] is True
    assert body["project"]["provider"] == "github"
    project = session.get(models.Project, uuid.UUID(body["project"]["id"]))
    assert project is not None
    assert project.token_encrypted is None


def test_analyze_name_from_url_variants() -> None:
    assert repo_name_from_url("https://gitlab.example.com/group/demo") == "demo"
    assert repo_name_from_url("https://gitlab.example.com/group/demo.git") == "demo"
    assert repo_name_from_url("https://gitlab.example.com/group/demo/") == "demo"
    assert repo_name_from_url("https://gitlab.example.com") == "gitlab.example.com"


def test_analyze_invalid_payload_returns_422(client: TestClient) -> None:
    assert client.post("/api/analyze", json={"token": "x"}).status_code == 422
    assert client.post("/api/analyze", json={"repo_url": "not-a-url"}).status_code == 422
    assert client.post("/api/analyze", json={"repo_url": REPO_URL, "token": ""}).status_code == 422
