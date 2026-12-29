import type { WordBbox } from "@pdomain/pdomain-ui/stages/PageWorkbench";
import type { EngineId } from "../runtime/ocrEngines";
import { apiFetch } from "./apiFetch";
import { refusalDetail } from "./jobRequest";

export interface PageData {
  readonly page_name: string;
  readonly text: string;
  readonly replacedEdit: string | null;
  readonly unverifiedEdit: boolean;
  readonly width: number;
  readonly height: number;
}

export interface PageJobStatus {
  readonly state: string;
  readonly page_count: number;
  readonly progress_message: string | null;
}

function pageUrl(projectId: string, pageIdx: number): string {
  return `/api/pages/${projectId}/${pageIdx}`;
}

export function pageImageUrl(projectId: string, pageIdx: number): string {
  return `${pageUrl(projectId, pageIdx)}/image`;
}

export class PageResponseError extends Error {
  constructor(readonly status: number) {
    super(`Page request failed (HTTP ${status})`);
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

export async function readPage(
  projectId: string,
  pageIdx: number,
  signal: AbortSignal,
): Promise<PageData> {
  const response = await apiFetch(pageUrl(projectId, pageIdx), { signal });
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
    replacedEdit:
      typeof data.replaced_edit === "string" ? data.replaced_edit : null,
    unverifiedEdit: data.unverified_edit === true,
    width: data.width,
    height: data.height,
  };
}

export async function readPageJob(
  projectId: string,
  signal: AbortSignal,
): Promise<PageJobStatus> {
  const response = await apiFetch(`/api/jobs/${projectId}`, { signal });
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

export async function readPageWords(
  projectId: string,
  pageIdx: number,
  signal: AbortSignal,
): Promise<WordBbox[]> {
  const response = await apiFetch(`${pageUrl(projectId, pageIdx)}/words`, {
    signal,
  });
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

export async function savePageText(
  projectId: string,
  pageIdx: number,
  text: string,
): Promise<void> {
  const response = await apiFetch(`${pageUrl(projectId, pageIdx)}/text`, {
    method: "PUT",
    headers: jsonHeaders,
    body: JSON.stringify({ text }),
  });
  if (!response.ok) throw new Error("Save failed");
}

export async function rerunPage(
  projectId: string,
  pageIdx: number,
  engine: EngineId,
): Promise<void> {
  const response = await apiFetch(`${pageUrl(projectId, pageIdx)}/rerun`, {
    method: "POST",
    headers: jsonHeaders,
    body: JSON.stringify({ engine }),
  });
  if (!response.ok) {
    throw new Error(`Re-run failed. ${await refusalDetail(response)}`);
  }
  const result: unknown = await response.json();
  if (!isRecord(result) || result.state !== "succeeded") {
    throw new Error("Re-run failed");
  }
}
