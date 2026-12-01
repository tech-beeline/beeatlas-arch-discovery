export type RunStatus = 'queued' | 'running' | 'done' | 'failed';

export interface Project {
    id: string;
    name: string;
    repo_url: string;
    provider: 'github' | 'gitlab' | 'other';
    default_branch: string | null;
    created_at: string;
    last_scan_at?: string | null;
}

export interface PagedProjects {
    items: Project[];
    total: number;
    page: number;
    per_page: number;
}

export interface Run {
    id: string;
    project_id: string;
    status: RunStatus;
    stage: string | null;
    progress: number;
    progress_detail?: {
        message?: string;
        current?: number;
        total?: number;
        unit?: string;
    } | null;
    technologies_count: number;
    services_count: number;
    api_count: number;
    commit_sha: string | null;
    config: Record<string, unknown>;
    error: string | null;
    created_at: string;
    started_at: string | null;
    finished_at: string | null;
}

export interface Task extends Run {
    project_name: string;
    repo_url: string;
}

export interface PagedTasks {
    items: Task[];
    total: number;
    page: number;
    per_page: number;
}

export interface Technology {
    name: string;
    kind: string;
    evidence: string;
    version?: string | null;
}

export interface ApiSpec {
    kind: string;
    name: string;
    spec: Record<string, unknown>;
}

export interface Artifact {
    kind: string;
    path: string;
    content: Record<string, unknown>;
}

export interface DeploymentSummary {
    compose_files: number;
    compose_services: number;
    dockerfiles: number;
    kubernetes_resources: number;
    helm_charts: number;
    argocd_apps: number;
    gitlab_ci_files: number;
}

export interface DeploymentModel {
    compose: Array<{
        file: string;
        services: Array<{
            name: string;
            image: string | null;
            build_context: string | null;
            dockerfile: string | null;
            ports: string[];
            depends_on: string[];
        }>;
        edges: Array<{ from: string; to: string; type: string }>;
    }>;
    dockerfiles: Array<{
        file: string;
        base_images: string[];
        exposed_ports: string[];
        commands: string[];
    }>;
    kubernetes: Array<Record<string, unknown>>;
    helm: Array<Record<string, unknown>>;
    argocd: Array<Record<string, unknown>>;
    gitlab_ci: Array<Record<string, unknown>>;
    summary: DeploymentSummary;
}

export interface RunResults {
    run: Run;
    technologies: Technology[];
    api_specs: ApiSpec[];
    deployment: DeploymentModel | null;
    artifacts: Artifact[];
}

export interface ReportTechnology {
    name: string;
    type: string;
    version: string | null;
    description: string;
}

export interface ReportMethod {
    operation: string;
    description: string;
    technology: string;
}

export interface ReportApiService {
    service: string;
    methods: ReportMethod[];
}

export interface ReportDeploymentService {
    name: string;
    image: string | null;
    image_version: string | null;
    ports: string[];
    dependencies: string[];
}

export interface ReportDeployment {
    method: string;
    services: ReportDeploymentService[];
}

export interface ApiFlowHandler {
    file: string;
    line: number;
    symbol: string;
    class?: string | null;
    language?: string;
    framework?: string;
}

export interface ApiFlowStep {
    symbol: string;
    class?: string | null;
    file: string;
    line: number;
}

export interface ApiFlow {
    input: {
        operation: string;
        source?: string;
        service?: string;
        handler: ApiFlowHandler;
    };
    path: ApiFlowStep[];
    output: {
        callee: string;
        file: string;
        line: number;
        urls: string[];
        targets?: string[];
        kind: string;
    };
    confidence: number;
    status: string;
}

export interface DataModelField {
    name: string;
    type: string;
    line: number;
    json_name?: string;
}

export interface DataModel {
    name: string;
    kind: string;
    language: string | null;
    file: string;
    line: number;
    source?: string;
    confidence?: string;
    fields: DataModelField[];
}

export interface DataModelLink {
    operation: string;
    request: string | null;
    response: string | null;
    source: string;
}

export interface ChainStep {
    number: number;
    technology: string;
    identification: string;
    data_model: { name: string; source: string } | null;
    file: string;
    line: number;
    callee: string | null;
}

export interface ChainEntry {
    protocol: string;
    identification: string;
    file: string | null;
    line: number | null;
    service: string | null;
}

export interface CallChain {
    entry: ChainEntry;
    steps: ChainStep[];
}

export interface RunReport {
    technologies: ReportTechnology[];
    api: ReportApiService[];
    deployment: ReportDeployment[];
    api_flows: ApiFlow[];
    data_models: DataModel[];
    data_model_links: DataModelLink[];
    chains: CallChain[];
}
