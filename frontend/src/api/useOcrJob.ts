import * as React from "react";
import { useLongJob } from "@pdomain/pdomain-ui/stores";
import type { LongJobStatus } from "@pdomain/pdomain-ui/stores";
import type { JobState } from "@pdomain/pdomain-ui/types";
import { apiFetch } from "./apiFetch";
import { sendJobRequest } from "./jobRequest";

/**
 * Error thrown by the job-status fetch carrying the HTTP status code.
 *
 * The status code is load-bearing: useOcrJob uses it to distinguish a
 * **terminal** 404 ("job not found" — stop polling, show a distinct message)
 * from a **transient** 5xx / network failure (keep polling, surface a
 * recoverable banner). Without the code, both collapse into the generic
 * "error" status and a deleted job reads the same as a server hiccup
 * (B-RESULTS-011 / B-RESULTS-012).
 */
export class JobFetchError extends Error {
  /** HTTP status code, or 0 for a network-level failure (no response). */
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "JobFetchError";
    this.status = status;
  }
}

interface OcrJobPage {
  page_idx: number;
  page_name: string;
  state: JobState;
  text_preview: string;
}

export interface OcrJobData {
  project_id: string;
  name: string;
  state: JobState;
  pages_done: number;
  page_count: number;
  /** True when this copy of the app runs the job and can stop it. */
  can_cancel?: boolean;
  cancel_requested?: boolean;
  output_dir?: string;
  output_mode?: "next_to_source" | "specified" | "managed";
  /**
   * Failure detail set by the backend when state is "failed" (e.g. the
   * "No supported image files found…" message). Surfaced on the ResultsPage
   * failed-state banner rather than swallowed (B-RESULTS-004).
   */
  error?: string | null;
  pages: OcrJobPage[];
  /**
   * Human-readable progress message stamped by the backend pipeline
   * (e.g. "Processing page 2/5 — img.png"). Optional/nullable so older
   * backends and post-terminal states omit it cleanly.
   */
  progress_message?: string | null;
}

export interface UseOcrJobOptions {
  /**
   * Optional fetch function — defaults to window.fetch. Injected for tests.
   * Receives jobId and returns the raw backend OcrJobData payload.
   */
  fetchFn?: (jobId: string) => Promise<OcrJobData>;
  /** Polling interval in ms (default 1000). */
  pollIntervalMs?: number;
}

export interface UseOcrJobResult {
  /** Status in LongJobStatus terms (useLongJob's own enum). */
  longJobStatus: LongJobStatus;
  /** 0–1 progress fraction derived from pages_done/page_count, or null. */
  progress: number | null;
  /** Raw backend payload — null until first poll resolves. */
  jobData: OcrJobData | null;
  /**
   * True when the status fetch returned 404 — the job does not exist (never
   * existed, or was deleted). This is a TERMINAL condition: polling stops and
   * the UI shows a distinct "Job not found" message rather than the generic
   * fetch-error banner (B-RESULTS-011).
   */
  notFound: boolean;
  /**
   * True when the most recent poll failed with a RETRYABLE error (5xx or a
   * network-level failure) rather than a terminal 404. Polling continues; the
   * UI can show a non-fatal "retrying" banner. Cleared on the next successful
   * poll (B-RESULTS-012).
   */
  transientError: boolean;
  rerunPending: boolean;
  rerunError: string | null;
  rerun: () => Promise<void>;
  /** True from the click until the job stops. */
  cancelling: boolean;
  cancelError: string | null;
  cancel: () => Promise<void>;
}

/** Map backend JobState → useLongJob's LongJobStatus. */
function toHookStatus(state: JobState): LongJobStatus {
  switch (state) {
    case "queued":
      return "pending";
    case "running":
      return "running";
    case "succeeded":
      return "done";
    case "failed":
      return "error";
    case "cancelled":
      return "cancelled";
  }
}

async function defaultFetchFn(jobId: string): Promise<OcrJobData> {
  // A network-level failure (server down, DNS, CORS) rejects apiFetch() before
  // a Response exists — surface it as a JobFetchError with status 0 so the
  // hook treats it as transient (retryable), not as a terminal 404.
  let res: Response;
  try {
    res = await apiFetch(`/api/jobs/${jobId}`);
  } catch (err) {
    throw new JobFetchError(
      `GET /api/jobs/${jobId} failed: ${err instanceof Error ? err.message : String(err)}`,
      0,
    );
  }
  if (!res.ok) {
    // Carry the status code so the hook can distinguish 404 (terminal) from
    // 5xx (transient) — see JobFetchError.
    throw new JobFetchError(
      `GET /api/jobs/${jobId} returned ${res.status}`,
      res.status,
    );
  }
  return (await res.json()) as OcrJobData;
}

interface JobRun {
  readonly jobId: string | null;
  readonly revision: number;
  readonly jobData: OcrJobData | null;
  readonly pollError: "not-found" | "transient" | null;
  readonly rerunPending: boolean;
  readonly rerunError: string | null;
  readonly cancelSent: boolean;
  readonly cancelError: string | null;
}

function newJobRun(jobId: string | null, revision: number): JobRun {
  return {
    jobId,
    revision,
    jobData: null,
    pollError: null,
    rerunPending: false,
    rerunError: null,
    cancelSent: false,
    cancelError: null,
  };
}

export function useOcrJob(
  jobId: string | null,
  options: UseOcrJobOptions = {},
): UseOcrJobResult {
  const { fetchFn = defaultFetchFn, pollIntervalMs = 1000 } = options;
  const [run, setRun] = React.useState(() => newJobRun(jobId, 0));
  const submittedRevision = React.useRef<number | null>(null);
  const { revision } = run;

  if (jobId !== run.jobId) {
    setRun(newJobRun(jobId, revision + 1));
  }

  // Give each visit its own revision so a late response cannot update a
  // later visit to the same job.
  const updateRun = React.useCallback(
    (update: (current: JobRun) => JobRun) => {
      setRun((current) =>
        current.revision === revision ? update(current) : current,
      );
    },
    [revision],
  );

  async function rerun() {
    if (!jobId || submittedRevision.current === revision) return;
    submittedRevision.current = revision;
    updateRun((current) => ({
      ...current,
      rerunPending: true,
      rerunError: null,
    }));

    let error: string | null = null;
    try {
      const response = await apiFetch(`/api/jobs/${jobId}/rerun`, {
        method: "POST",
      });
      if (!response.ok) {
        error = `Re-run failed (HTTP ${response.status}). Please try again.`;
      }
    } catch (err) {
      error = `Re-run failed: ${err instanceof Error ? err.message : "network error"}.`;
    }
    // Success advances the revision. A failure releases this revision for retry.
    if (error !== null && submittedRevision.current === revision) {
      submittedRevision.current = null;
    }
    updateRun((current) =>
      error === null
        ? newJobRun(jobId, revision + 1)
        : { ...current, rerunPending: false, rerunError: error },
    );
  }

  async function cancel() {
    if (!jobId || run.cancelSent) return;
    updateRun((current) => ({
      ...current,
      cancelSent: true,
      cancelError: null,
    }));
    const error = await sendJobRequest(
      `/api/jobs/${jobId}/cancel`,
      "POST",
      "Could not cancel the job",
    );
    if (error !== null) {
      updateRun((current) => ({
        ...current,
        cancelSent: false,
        cancelError: error,
      }));
    }
  }

  const pollFn = React.useCallback(async () => {
    if (!jobId) return { status: "idle" as const };
    try {
      const data = await fetchFn(jobId);
      updateRun((current) => ({ ...current, jobData: data, pollError: null }));
      return {
        status: toHookStatus(data.state),
        progress:
          data.page_count > 0 ? data.pages_done / data.page_count : null,
      };
    } catch (err) {
      if (err instanceof JobFetchError && err.status === 404) {
        updateRun((current) => ({ ...current, pollError: "not-found" }));
        throw err;
      }
      // A non-terminal status keeps polling after a retryable failure.
      updateRun((current) => ({ ...current, pollError: "transient" }));
      return { status: "pending" as const, progress: null };
    }
  }, [fetchFn, jobId, updateRun]);

  // useLongJob restarts when it receives a new polling identity.
  const pollKey = jobId ? `${jobId}:${revision}` : null;
  const { status, progress } = useLongJob(pollKey, { pollFn, pollIntervalMs });

  return {
    longJobStatus: status,
    progress,
    jobData: run.jobData,
    notFound: run.pollError === "not-found",
    transientError: run.pollError === "transient",
    rerunPending: run.rerunPending,
    rerunError: run.rerunError,
    rerun,
    cancelling: run.cancelSent || run.jobData?.cancel_requested === true,
    cancelError: run.cancelError,
    cancel,
  };
}
