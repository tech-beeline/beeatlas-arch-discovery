"""Единый сценарий запуска анализа: URL + токен → проект → запуск.

Один вызов для внешних систем: API проверяет, есть ли проект для URL
(регистр, хвостовой «/» и суффикс «.git» не важны), создаёт его при
отсутствии (имя — последний сегмент пути) и сразу ставит анализ в очередь.
"""

from dataclasses import dataclass

from sqlalchemy.orm import Session

from archdiscovery.crypto import TokenCipher
from archdiscovery.db.models import AnalysisRun, Project
from archdiscovery.schemas.analyze import AnalyzeRequest
from archdiscovery.schemas.project import ProjectCreate
from archdiscovery.schemas.run import RunCreate
from archdiscovery.services.projects import ProjectService, find_project_by_url
from archdiscovery.services.runs import Publisher, RunService
from archdiscovery.vcs.provider import repo_name_from_url


@dataclass(slots=True)
class AnalyzeStarted:
    project: Project
    run: AnalysisRun
    created: bool


class AnalyzeService:
    def __init__(
        self,
        session: Session,
        cipher: TokenCipher,
        publisher: Publisher,
    ) -> None:
        self._session = session
        self._projects = ProjectService(session, cipher)
        self._runs = RunService(session, publisher)

    def start(self, payload: AnalyzeRequest) -> AnalyzeStarted:
        url = str(payload.repo_url)
        project = find_project_by_url(self._session, url)
        created = project is None
        if project is None:
            project = self._projects.create(
                ProjectCreate(
                    name=repo_name_from_url(url),
                    repo_url=payload.repo_url,
                    token=payload.token,
                )
            )
        elif payload.token:
            # Токен из запроса актуализируем: хранившийся мог устареть/отозваться.
            self._projects.set_token(project, payload.token)
        run = self._runs.create(project.id, RunCreate())
        return AnalyzeStarted(project=project, run=run, created=created)
