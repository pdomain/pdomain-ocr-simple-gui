import * as React from "react";
import { useLongJob } from "@pdomain/pdomain-ui/stores";
import type { LongJobStatus } from "@pdomain/pdomain-ui/stores";
import type { JobState } from "@pdomain/pdomain-ui/types";
import { apiFetch } from "./apiFetch";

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

export function useOcrJob(
  jobId: string | null,
  options: UseOcrJobOptions = {},
): UseOcrJobResult {
  const { fetchFn = defaultFetchFn, pollIntervalMs = 1000 } = options;

  const [jobData, setJobData] = React.useState<OcrJobData | null>(null);
  const [notFound, setNotFound] = React.useState(false);
  const [transientError, setTransientError] = React.useState(false);
  const [rerunPending, setRerunPending] = React.useState(false);
  const [rerunError, setRerunError] = React.useState<string | null>(null);
  const [pollRevision, setPollRevision] = React.useState(0);

  // useLongJob stops at a terminal state. Give each accepted rerun a new
  // polling identity while keeping the actual ID in the transport calls.
  const pollKey = jobId ? `${jobId}:${pollRevision}` : null;

  async function rerun() {
    if (!jobId) return;
    setRerunPending(true);
    setRerunError(null);
    try {
      const response = await apiFetch(`/api/jobs/${jobId}/rerun`, {
        method: "POST",
      });
      if (response.ok) {
        setPollRevision((revision) => revision + 1);
      } else {
        setRerunError(
          `Re-run failed (HTTP ${response.status}). Please try again.`,
        );
      }
    } catch (err) {
      setRerunError(
        `Re-run failed: ${err instanceof Error ? err.message : "network error"}.`,
      );
    } finally {
      setRerunPending(false);
    }
  }

  // Stable pollFn reference — captures the state setters and the injectable
  // fetchFn. The error handling here is the heart of the 404-vs-transient
  // distinction (B-RESULTS-011 / -012):
  //
  //   * success            → clear transientError, store data, map status.
  //   * 404 (terminal)     → set notFound, RE-THROW so useLongJob goes
  //                          terminal ("error") and STOPS polling.
  //   * 5xx / network      → set transientError, swallow the throw and return
  //                          a NON-terminal status so useLongJob re-arms the
  //                          next poll (keep polling — the server may recover).
  const pollFn = React.useCallback(async () => {
    if (!jobId) return { status: "idle" as const };
    try {
      const data = await fetchFn(jobId);
      setJobData(data);
      setTransientError(false);
      return {
        status: toHookStatus(data.state),
        progress:
          data.page_count > 0 ? data.pages_done / data.page_count : null,
      };
    } catch (err) {
      const status = err instanceof JobFetchError ? err.status : 0;
      if (status === 404) {
        // Terminal: the job does not exist. Re-throw so useLongJob stops.
        setNotFound(true);
        throw err;
      }
      // Transient (5xx / network): keep polling. Returning "pending" (a
      // non-terminal LongJobStatus) makes useLongJob re-arm the next poll.
      setTransientError(true);
      return { status: "pending" as LongJobStatus, progress: null };
    }
  }, [fetchFn, jobId]);

  // Reset all derived state when the polling identity changes (mirrors useLongJob's own reset
  // on id change). A new job must not inherit a stale notFound/transient flag.
  // Adjusted during render (comparing against the previously seen jobId)
  // rather than in an effect, per
  // https://react.dev/learn/you-might-not-need-an-effect#adjusting-some-state-when-a-prop-changes.
  const [previousPollKey, setPreviousPollKey] = React.useState(pollKey);
  if (pollKey !== previousPollKey) {
    setPreviousPollKey(pollKey);
    setJobData(null);
    setNotFound(false);
    setTransientError(false);
  }

  const { status, progress } = useLongJob(pollKey, {
    pollFn,
    pollIntervalMs,
  });

  return {
    longJobStatus: status,
    progress,
    jobData,
    notFound,
    transientError,
    rerunPending,
    rerunError,
    rerun,
  };
}
