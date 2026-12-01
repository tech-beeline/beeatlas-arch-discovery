import { useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';

import { useGetProjectQuery } from 'api/queries/projects';
import {
    useGetReportQuery,
    useGetResultsQuery,
    useGetRunsQuery,
    useStartRunMutation,
} from 'api/queries/runs';
import { StatusBadge } from 'components/core/StatusBadge';
import { Button } from 'components/ui/Button';
import { Select } from 'components/ui/Select';
import { ApiFlowsPanel } from 'features/scan/components/ApiFlowsPanel';
import { ApiView } from 'features/scan/components/ApiView';
import { DataModelsPanel } from 'features/scan/components/DataModelsPanel';
import { DeploymentView } from 'features/scan/components/DeploymentView';
import { OverviewPanel } from 'features/scan/components/OverviewPanel';
import { TechTable } from 'features/scan/components/TechTable';
import { ROUTES } from 'router/const';
import type { Run, RunReport, RunResults } from 'types';
import { formatDate, formatDuration, message, stageLabel, statusLabel } from 'utils/formatters';

type Tab = 'overview' | 'api' | 'flows' | 'tech' | 'deployment' | 'data';

function initialTab(): Tab {
    return new URLSearchParams(window.location.search).has('op') ? 'api' : 'overview';
}

const TABS: Array<{ id: Tab; label: string }> = [
    { id: 'overview', label: 'Обзор' },
    { id: 'api', label: 'API' },
    { id: 'flows', label: 'API-потоки' },
    { id: 'tech', label: 'Технологии' },
    { id: 'deployment', label: 'Deployment' },
    { id: 'data', label: 'Модель данных' },
];

function hasApiData(report: RunReport | null, results: RunResults | null): boolean {
    return Boolean(results?.api_specs.length || report?.api.length);
}

function hasDeploymentData(report: RunReport | null, results: RunResults | null): boolean {
    if (report?.deployment.some((item) => item.services.length > 0)) return true;
    const deployment = results?.deployment;
    if (!deployment) return false;
    return Boolean(
        deployment.compose.length ||
            deployment.dockerfiles.length ||
            deployment.kubernetes.length ||
            deployment.helm.length ||
            deployment.argocd.length ||
            deployment.gitlab_ci.length,
    );
}

export const ScanPage = () => {
    const navigate = useNavigate();
    const { projectId = '' } = useParams<{ projectId: string }>();

    const projectQuery = useGetProjectQuery(projectId);
    const runsQuery = useGetRunsQuery(projectId);
    const [activeRunId, setActiveRunId] = useState<string | null>(null);
    const [tab, setTab] = useState<Tab>(() => initialTab());
    const [selectedEntity, setSelectedEntity] = useState<string | null>(null);
    const [busy, setBusy] = useState(false);

    const project = projectQuery.data ?? null;
    const runs = runsQuery.data ?? [];
    const activeRun = useMemo(
        () => runs.find((run) => run.id === activeRunId) ?? runs[0] ?? null,
        [runs, activeRunId],
    );

    useEffect(() => {
        if (!activeRunId && runs.length > 0) {
            setActiveRunId(runs[0].id);
        }
    }, [runs, activeRunId]);

    const activeRunStatus = activeRun?.status;
    const activeRunIdValue = activeRun?.id;

    // Поллинг статуса запуска, пока он в работе.
    useEffect(() => {
        if (!activeRunIdValue || (activeRunStatus !== 'queued' && activeRunStatus !== 'running')) {
            return;
        }
        const timer = setInterval(() => void runsQuery.refetch(), 2500);
        return () => clearInterval(timer);
    }, [activeRunIdValue, activeRunStatus, runsQuery]);

    const done = activeRunStatus === 'done';
    const resultsQuery = useGetResultsQuery(done ? activeRunIdValue : null);
    const reportQuery = useGetReportQuery(done ? activeRunIdValue : null);
    const startMutation = useStartRunMutation();

    const results = resultsQuery.data ?? null;
    const report = reportQuery.data ?? null;

    async function handleStart() {
        setBusy(true);
        try {
            const run = await startMutation.mutateAsync(projectId);
            setActiveRunId(run.id);
            setTab('overview');
            await runsQuery.refetch();
        } finally {
            setBusy(false);
        }
    }

    const visibleTabs = TABS.filter((item) => {
        if (item.id === 'api') return hasApiData(report, results);
        if (item.id === 'deployment') return hasDeploymentData(report, results);
        if (item.id === 'flows') return Boolean(report?.api_flows.length);
        if (item.id === 'data') return Boolean(report?.data_models.length);
        return true;
    });
    const effectiveTab = visibleTabs.some((item) => item.id === tab) ? tab : 'overview';
    const progress = Math.max(0, Math.min(100, activeRun?.progress ?? 0));
    const error = projectQuery.error ?? runsQuery.error ?? resultsQuery.error ?? reportQuery.error;

    return (
        <div className="page">
            <div className="page-head">
                <div>
                    <button className="back-link" onClick={() => navigate(ROUTES.projects)}>
                        ← Все проекты
                    </button>
                    <h2>{project?.name ?? 'Загрузка…'}</h2>
                    {project && (
                        <p className="meta-line">
                            <span className={`provider-pill provider-${project.provider}`}>{project.provider}</span>
                            <a href={project.repo_url} target="_blank" rel="noreferrer">{project.repo_url}</a>
                            <span className="muted">ветка: {project.default_branch ?? 'авто'}</span>
                        </p>
                    )}
                </div>
                <div className="page-actions">
                    {runs.length > 1 && (
                        <Select value={activeRunId ?? ''} onChange={(e) => setActiveRunId(e.target.value)}>
                            {runs.map((run) => (
                                <option key={run.id} value={run.id}>
                                    {formatDate(run.created_at)} · {statusLabel(run.status)}
                                </option>
                            ))}
                        </Select>
                    )}
                    <Button variant="primary" onClick={() => void handleStart()} disabled={busy}>
                        {busy ? 'Запуск…' : 'Запустить анализ'}
                    </Button>
                </div>
            </div>

            {error && <div className="alert error">{message(error)}</div>}

            {!activeRun && project && (
                <div className="panel">
                    <p className="muted">У проекта ещё нет запусков. Нажмите «Запустить анализ», чтобы построить архитектуру.</p>
                </div>
            )}

            {activeRun && (
                <>
                    {activeRun.status !== 'done' && (
                        <section className="scan-card">
                            <div className="scan-card-head">
                                <StatusBadge status={activeRun.status} />
                                <strong>{stageLabel(activeRun.stage)}</strong>
                                <span className="muted">run {activeRun.id.slice(0, 8)}</span>
                            </div>
                            <div className="progress" aria-label={`Прогресс ${progress}%`}>
                                <div className={activeRun.status === 'running' || activeRun.status === 'queued' ? 'progress-bar live' : 'progress-bar'} style={{ width: `${progress}%` }} />
                            </div>
                            <div className="progress-caption">
                                <span>{progress}%</span>
                                <span>{formatDuration(activeRun)}</span>
                            </div>
                            {activeRun.progress_detail?.message && (
                                <div className="progress-detail">
                                    <span>{activeRun.progress_detail.message}</span>
                                    {(activeRun.progress_detail.total ?? 0) > 0 && (
                                        <strong>
                                            {activeRun.progress_detail.current?.toLocaleString('ru-RU') ?? 0} /{' '}
                                            {activeRun.progress_detail.total?.toLocaleString('ru-RU')} файлов
                                        </strong>
                                    )}
                                </div>
                            )}
                            <div className="scan-counters">
                                <div className="counter"><strong>{activeRun.technologies_count}</strong><span>Технологий</span></div>
                                <div className="counter"><strong>{activeRun.services_count}</strong><span>Сервисов</span></div>
                                <div className="counter"><strong>{activeRun.api_count}</strong><span>API-контрактов</span></div>
                                <div className="counter"><strong>{formatDuration(activeRun)}</strong><span>Длительность</span></div>
                            </div>
                            <div className="scan-facts">
                                <span>Commit: {activeRun.commit_sha?.slice(0, 10) ?? '—'}</span>
                                <span>Начат: {formatDate(activeRun.started_at)}</span>
                                <span>Завершён: {formatDate(activeRun.finished_at)}</span>
                            </div>
                        </section>
                    )}

                    {activeRun.status === 'done' && (
                        <div className="scan-compact">
                            <StatusBadge status={activeRun.status} />
                            {project && (
                                <a href={project.repo_url} target="_blank" rel="noreferrer">{project.repo_url}</a>
                            )}
                        </div>
                    )}

                    {activeRun.status === 'failed' && (
                        <div className="alert error">Запуск завершился ошибкой: {activeRun.error}</div>
                    )}

                    {activeRun.status === 'done' && (
                        <>
                            <nav className="tabs">
                                {visibleTabs.map((item) => (
                                    <button key={item.id} className={effectiveTab === item.id ? 'tab active' : 'tab'} onClick={() => setTab(item.id)}>
                                        {item.label}
                                    </button>
                                ))}
                            </nav>

                            {!results ? (
                                <p className="muted">Загрузка результатов…</p>
                            ) : effectiveTab === 'overview' ? (
                                <OverviewPanel run={activeRun} results={results} report={report} runId={activeRun.id} />
                            ) : effectiveTab === 'api' ? (
                                <ApiView specs={results.api_specs} />
                            ) : effectiveTab === 'flows' ? (
                                <ApiFlowsPanel
                                    flows={report?.api_flows ?? []}
                                    chains={report?.chains ?? []}
                                    links={report?.data_model_links ?? []}
                                    onOpenEntity={(key) => {
                                        setSelectedEntity(key);
                                        setTab('data');
                                    }}
                                />
                            ) : effectiveTab === 'tech' ? (
                                <TechTable technologies={results.technologies} runId={activeRun.id} />
                            ) : effectiveTab === 'data' ? (
                                <DataModelsPanel
                                    models={report?.data_models ?? []}
                                    links={report?.data_model_links ?? []}
                                    selectedEntity={selectedEntity}
                                    onSelectEntity={setSelectedEntity}
                                />
                            ) : (
                                <DeploymentView deployment={results.deployment} />
                            )}
                        </>
                    )}
                </>
            )}
        </div>
    );
};
