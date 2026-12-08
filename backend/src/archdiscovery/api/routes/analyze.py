from fastapi import APIRouter, Depends, status

from archdiscovery.api.deps import get_analyze_service
from archdiscovery.schemas.analyze import AnalyzeRequest, AnalyzeResponse
from archdiscovery.schemas.project import ProjectRead
from archdiscovery.schemas.run import RunRead
from archdiscovery.services.analyze import AnalyzeService

router = APIRouter(prefix="/api", tags=["analyze"])


@router.post(
    "/analyze",
    response_model=AnalyzeResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_analysis(
    payload: AnalyzeRequest,
    service: AnalyzeService = Depends(get_analyze_service),
) -> AnalyzeResponse:
    """Единый запуск анализа: URL + токен.

    Находит проект по URL (создаёт, если его нет — с именем из URL) и сразу
    ставит анализ в очередь. Ответ содержит проект и созданный запуск:
    статус удобно поллить через `GET /api/runs/{run.id}`.
    """
    started = service.start(payload)
    return AnalyzeResponse(
        project=ProjectRead.model_validate(started.project),
        run=RunRead.model_validate(started.run),
        created=started.created,
    )
