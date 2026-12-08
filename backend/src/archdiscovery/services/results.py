from sqlalchemy import select
from sqlalchemy.orm import Session

from archdiscovery.db.models import (
    AnalysisRun,
    ApiSpec,
    DeploymentModel,
    Project,
    RunArtifact,
    TechRegistry,
)
from archdiscovery.services.errors import NotFoundError
from archdiscovery.services.projects import find_project_by_url
from archdiscovery.services.syntax_api import load_syntax_handlers, syntax_specs


def get_run_results(session: Session, run_id) -> dict:
    run = session.get(AnalysisRun, run_id)
    if run is None:
        raise NotFoundError(f"run {run_id} not found")

    technologies = session.scalars(
        select(TechRegistry).where(TechRegistry.run_id == run_id)
    ).first()
    api_specs = session.scalars(select(ApiSpec).where(ApiSpec.run_id == run_id)).all()
    deployment = session.scalars(
        select(DeploymentModel).where(DeploymentModel.run_id == run_id)
    ).first()
    artifacts = session.scalars(select(RunArtifact).where(RunArtifact.run_id == run_id)).all()
    project = session.get(Project, run.project_id)
    base_specs = [{"kind": spec.kind, "name": spec.name, "spec": spec.spec} for spec in api_specs]
    extra_specs = syntax_specs(
        load_syntax_handlers(session, run_id),
        project.name if project else "application",
        base_specs,
    )

    return {
        "run": run,
        "technologies": technologies.technologies if technologies else [],
        "api_specs": [*base_specs, *extra_specs],
        "deployment": deployment.model if deployment else None,
        "artifacts": [
            {"kind": artifact.kind, "path": artifact.path, "content": artifact.content}
            for artifact in artifacts
        ],
    }


def resolve_results_by_url(session: Session, url: str) -> dict:
    """Проект по URL + последний запуск + единый JSON-отчёт."""
    from archdiscovery.services.report import get_run_report

    project = find_project_by_url(session, url)
    if project is None:
        raise NotFoundError(f"project with url {url} not found")

    run = session.scalars(
        select(AnalysisRun)
        .where(AnalysisRun.project_id == project.id)
        .order_by(AnalysisRun.created_at.desc())
        .limit(1)
    ).first()
    if run is None:
        raise NotFoundError(f"project {project.id} has no runs")

    report = get_run_report(session, run.id)
    return {
        "project": project,
        "run": run,
        "report": {
            "technologies": report.get("technologies", []),
            "api": report.get("api", []),
            "deployment": report.get("deployment", []),
            "api_flows": report.get("api_flows", []),
        },
    }
