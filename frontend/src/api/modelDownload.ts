import {
  queryOptions,
  useMutation,
  useQuery,
  useQueryClient,
  type UseMutationResult,
} from "@tanstack/react-query";
import { apiFetch } from "./apiFetch";

type DownloadState = "idle" | "queued" | "running" | "succeeded" | "failed";
type FileState = "pending" | "downloading" | "cached" | "failed";

interface DownloadFile {
  readonly filename: string;
  readonly state: FileState;
}

export interface ModelDownloadJob {
  readonly id: string;
  readonly name: string;
  readonly state: DownloadState;
  readonly progress_message: string | null;
  readonly error: string | null;
  readonly bytes_downloaded: number;
  readonly bytes_total: number | null;
  readonly files: readonly DownloadFile[];
}

export interface ModelDownloadStatus {
  readonly job: ModelDownloadJob | undefined;
  readonly error: Error | null;
}

export function isDownloadActive(state: DownloadState | undefined): boolean {
  return state === "queued" || state === "running";
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function readJob(value: unknown): ModelDownloadJob | null {
  if (!isRecord(value) || !Array.isArray(value.files)) return null;
  const { id, name, state } = value;
  if (typeof id !== "string" || typeof name !== "string") return null;
  if (
    state !== "idle" &&
    state !== "queued" &&
    state !== "running" &&
    state !== "succeeded" &&
    state !== "failed"
  ) {
    return null;
  }

  const rawFiles: unknown[] = value.files;
  const files: DownloadFile[] = [];
  for (const file of rawFiles) {
    if (!isRecord(file) || typeof file.filename !== "string") return null;
    const fileState = file.state;
    if (
      fileState !== "pending" &&
      fileState !== "downloading" &&
      fileState !== "cached" &&
      fileState !== "failed"
    ) {
      return null;
    }
    files.push({ filename: file.filename, state: fileState });
  }
  return {
    id,
    name,
    state,
    progress_message:
      typeof value.progress_message === "string"
        ? value.progress_message
        : null,
    error: typeof value.error === "string" ? value.error : null,
    bytes_downloaded:
      typeof value.bytes_downloaded === "number" ? value.bytes_downloaded : 0,
    bytes_total:
      typeof value.bytes_total === "number" ? value.bytes_total : null,
    files,
  };
}

const url = "/api/models/download";
const queryKey = ["model-download-job"] as const;

async function fetchJob(
  method: "GET" | "POST",
  {
    includeLayout = false,
    signal,
  }: {
    readonly includeLayout?: boolean;
    readonly signal?: AbortSignal;
  } = {},
): Promise<ModelDownloadJob> {
  const endpoint = includeLayout ? `${url}?include_layout=true` : url;
  const response = await apiFetch(endpoint, { method, signal });
  if (!response.ok)
    throw new Error(`${method} ${url} failed: ${response.status}`);
  const value: unknown = await response.json();
  const job = readJob(value);
  if (job === null)
    throw new Error("The model download status could not be read.");
  return job;
}

export const modelDownloadQuery = queryOptions({
  queryKey,
  queryFn: ({ signal }) => fetchJob("GET", { signal }),
  retry: false,
  staleTime: 0,
});

export function useModelDownloadStatus(
  viewingDownload: boolean,
): ModelDownloadStatus {
  const { data, error } = useQuery({
    ...modelDownloadQuery,
    refetchInterval: (query) => {
      const state = query.state.data?.state;
      const checking =
        viewingDownload && (state === undefined || state === "idle");
      return isDownloadActive(state) || checking ? 250 : 5_000;
    },
    throwOnError: false,
  });
  return { job: data, error };
}

export function useStartModelDownload(
  includeLayout: boolean,
): UseMutationResult<ModelDownloadJob, Error, void> {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => fetchJob("POST", { includeLayout }),
    onSuccess: async (job) => {
      await client.cancelQueries({ queryKey, exact: true });
      client.setQueryData(modelDownloadQuery.queryKey, job);
    },
  });
}
