from pydantic import BaseModel, Field, HttpUrl

from archdiscovery.schemas.project import ProjectRead
from archdiscovery.schemas.run import RunRead


class AnalyzeRequest(BaseModel):
    """Единый сценарий: только URL репозитория и токен."""

    repo_url: HttpUrl = Field(description="URL репозитория GitHub/GitLab")
    token: str | None = Field(
        default=None,
        min_length=1,
        description="Токен доступа: для приватных репозиториев; для публичных не обязателен",
    )


class AnalyzeResponse(BaseModel):
    project: ProjectRead
    run: RunRead
    created: bool = Field(description="true — проект создан этим запросом")
