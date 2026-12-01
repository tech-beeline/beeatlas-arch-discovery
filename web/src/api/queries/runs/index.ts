import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import {
    getReport,
    getResults,
    getRun,
    getRuns,
    getTasks,
    startRun,
} from 'api/runs';
import type { ITaskListParams } from 'api/runs/types';

const RUNS_PREFIX = 'RUNS_PREFIX';

export const useGetRunsQuery = (projectId?: string | null) => {
    return useQuery({
        queryKey: [RUNS_PREFIX, 'PROJECT', projectId],
        queryFn: () => getRuns(projectId!).then((res) => res.data),
        enabled: !!projectId,
    });
};

export const useGetRunQuery = (runId?: string | null) => {
    return useQuery({
        queryKey: [RUNS_PREFIX, 'RUN', runId],
        queryFn: () => getRun(runId!).then((res) => res.data),
        enabled: !!runId,
    });
};

export const useGetTasksQuery = (params: ITaskListParams = {}) => {
    return useQuery({
        queryKey: [RUNS_PREFIX, 'TASKS', params],
        queryFn: () => getTasks(params).then((res) => res.data),
        placeholderData: keepPreviousData,
        refetchInterval: 2500,
    });
};

export const useGetResultsQuery = (runId?: string | null) => {
    return useQuery({
        queryKey: [RUNS_PREFIX, 'RESULTS', runId],
        queryFn: () => getResults(runId!).then((res) => res.data),
        enabled: !!runId,
    });
};

export const useGetReportQuery = (runId?: string | null) => {
    return useQuery({
        queryKey: [RUNS_PREFIX, 'REPORT', runId],
        queryFn: () => getReport(runId!).then((res) => res.data),
        enabled: !!runId,
    });
};

export const useStartRunMutation = () => {
    const queryClient = useQueryClient();

    return useMutation({
        mutationKey: [RUNS_PREFIX, 'START'],
        mutationFn: (projectId: string) => startRun(projectId).then((res) => res.data),
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: [RUNS_PREFIX] });
        },
    });
};
