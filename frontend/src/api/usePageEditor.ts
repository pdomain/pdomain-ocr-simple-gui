import {
  queryOptions,
  useIsMutating,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import type { WordBbox } from "@pdomain/pdomain-ui/stages/PageWorkbench";
import { useState } from "react";
import { toast } from "sonner";
import type { EngineId } from "../runtime/ocrEngines";
import { apiFetch } from "./apiFetch";

interface PageData {
  readonly page_name: string;
  readonly text: string;
  readonly width: number;
  readonly height: number;
}

interface JobStatus {
  readonly state: string;
  readonly page_count: number;
  readonly progress_message: string | null;
}

interface PageEditor {
  readonly pageData: PageData | null;
  readonly jobStatus: JobStatus | null;
  readonly wordBboxes: WordBbox[];
  readonly fetchError: "not-found" | "error" | null;
  readonly loading: boolean;
  readonly saving: boolean;
  readonly rerunning: boolean;
  readonly canWrite: boolean;
  readonly text: string;
  readonly setText: (value: string) => void;
  readonly save: () => void;
  readonly rerun: (engine: EngineId) => void;
}

class PageResponseError extends Error {
  constructor(readonly status: number) {
    super(`Page request failed (HTTP ${status})`);
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

async function readPage(url: string, signal: AbortSignal): Promise<PageData> {
  const response = await apiFetch(url, { signal });
  if (!response.ok) throw new PageResponseError(response.status);
  const data: unknown = await response.json();
  if (
    !isRecord(data) ||
    typeof data.page_name !== "string" ||
    typeof data.text !== "string" ||
    typeof data.width !== "number" ||
    typeof data.height !== "number"
  ) {
    throw new Error("Invalid OCR page response");
  }
  return {
    page_name: data.page_name,
    text: data.text,
    width: data.width,
    height: data.height,
  };
}

async function readJob(url: string, signal: AbortSignal): Promise<JobStatus> {
  const response = await apiFetch(url, { signal });
  if (!response.ok) throw new Error("Could not load OCR job");
  const data: unknown = await response.json();
  if (
    !isRecord(data) ||
    typeof data.state !== "string" ||
    typeof data.page_count !== "number"
  ) {
    throw new Error("Invalid OCR job response");
  }
  return {
    state: data.state,
    page_count: data.page_count,
    progress_message:
      typeof data.progress_message === "string" ? data.progress_message : null,
  };
}

async function readWords(
  url: string,
  signal: AbortSignal,
): Promise<WordBbox[]> {
  const response = await apiFetch(url, { signal });
  if (!response.ok) return [];
  const data: unknown = await response.json();
  if (!isRecord(data) || !Array.isArray(data.words)) return [];
  return data.words.flatMap((word: unknown, index: number): WordBbox[] => {
    if (
      !isRecord(word) ||
      typeof word.confidence !== "number" ||
      !isRecord(word.bbox)
    ) {
      return [];
    }
    const { x, y, w, h } = word.bbox;
    if (
      typeof x !== "number" ||
      typeof y !== "number" ||
      typeof w !== "number" ||
      typeof h !== "number"
    ) {
      return [];
    }
    return [
      { id: `w-${index}`, bbox: [x, y, w, h], confidence: word.confidence },
    ];
  });
}

const jsonHeaders = { "Content-Type": "application/json" };

/** The calling editor is keyed by project and page so drafts reset on navigation. */
export function usePageEditor(projectId: string, pageIdx: number): PageEditor {
  const client = useQueryClient();
  const [draft, setDraft] = useState<string | null>(null);
  const pageUrl = `/api/pages/${projectId}/${pageIdx}`;
  const pageKey = ["ocr-page", projectId, pageIdx] as const;
  const jobKey = ["ocr-page-job", projectId] as const;
  const saveKey = [...pageKey, "save"] as const;
  const rerunKey = [...pageKey, "rerun"] as const;
  const pageOptions = queryOptions({
    queryKey: pageKey,
    queryFn: ({ signal }) => readPage(pageUrl, signal),
    staleTime: 0,
    retry: false,
  });
  const page = useQuery(pageOptions);
  const job = useQuery({
    queryKey: jobKey,
    queryFn: ({ signal }) => readJob(`/api/jobs/${projectId}`, signal),
    retry: false,
  });
  const words = useQuery({
    queryKey: [...pageKey, "words"],
    queryFn: ({ signal }) => readWords(`${pageUrl}/words`, signal),
    staleTime: 0,
    retry: false,
  });

  const saveMutation = useMutation({
    mutationKey: saveKey,
    mutationFn: async (text: string) => {
      const response = await apiFetch(`${pageUrl}/text`, {
        method: "PUT",
        headers: jsonHeaders,
        body: JSON.stringify({ text }),
      });
      if (!response.ok) throw new Error("Save failed");
    },
    onSuccess: async (_, text) => {
      await client.cancelQueries({ queryKey: pageKey, exact: true });
      client.setQueryData(pageOptions.queryKey, (previous) =>
        previous === undefined ? undefined : { ...previous, text },
      );
    },
  });

  const rerunMutation = useMutation({
    mutationKey: rerunKey,
    mutationFn: async (engine: EngineId) => {
      const response = await apiFetch(`${pageUrl}/rerun`, {
        method: "POST",
        headers: jsonHeaders,
        body: JSON.stringify({ engine }),
      });
      if (!response.ok) throw new Error("Re-run failed");
      const result: unknown = await response.json();
      if (!isRecord(result) || result.state !== "succeeded") {
        throw new Error("Re-run failed");
      }
    },
    onSuccess: () => client.invalidateQueries({ queryKey: pageKey }),
    onSettled: () =>
      client.invalidateQueries({ queryKey: jobKey, exact: true }),
  });

  const saving = useIsMutating({ mutationKey: saveKey, exact: true }) > 0;
  const rerunning = useIsMutating({ mutationKey: rerunKey, exact: true }) > 0;
  const notFound =
    page.error instanceof PageResponseError && page.error.status === 404;
  const fetchError = notFound
    ? "not-found"
    : page.isLoadingError
      ? "error"
      : null;
  const text = draft ?? page.data?.text ?? "";
  const canWrite =
    page.data !== undefined && fetchError === null && !saving && !rerunning;

  return {
    pageData: page.data ?? null,
    jobStatus: job.data ?? null,
    wordBboxes: words.isError ? [] : (words.data ?? []),
    fetchError,
    loading: page.isPending,
    saving,
    rerunning,
    canWrite,
    text,
    setText: setDraft,
    save: () => {
      if (!canWrite) return;
      saveMutation.mutate(text, {
        onSuccess: () => {
          setDraft((current) => (current === draft ? null : current));
          toast.success("Saved");
        },
        onError: () => toast.error("Save failed"),
      });
    },
    rerun: (engine) => {
      if (!canWrite) return;
      rerunMutation.mutate(engine, {
        onSuccess: () => {
          if (client.getQueryState(pageKey)?.status === "success") {
            setDraft((current) => (current === draft ? null : current));
          }
          toast.success("Re-run complete");
        },
        onError: () => toast.error("Re-run failed"),
      });
    },
  };
}
