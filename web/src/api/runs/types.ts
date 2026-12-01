import type {
    PagedTasks,
    Run,
    RunReport,
    RunResults,
} from 'types';

export type { PagedTasks, Run, RunReport, RunResults };

export interface ITaskListParams {
    status?: string;
    page?: number;
    per_page?: number;
}
