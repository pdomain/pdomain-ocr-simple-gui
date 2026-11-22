import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { apiFetch } from "../api/apiFetch";

interface DownloadFile {
  filename: string;
  state: string;
}

interface DownloadJob {
  id: string;
  name: string;
  state: string;
  progress_message?: string | null;
  error?: string | null;
  bytes_downloaded: number;
  bytes_total: number | null;
  files: DownloadFile[];
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function readDownloadJob(value: unknown): DownloadJob | null {
  if (!isRecord(value) || !Array.isArray(value.files)) return null;
  if (typeof value.id !== "string" || typeof value.name !== "string")
    return null;
  if (typeof value.state !== "string") return null;
  const files: DownloadFile[] = [];
  for (const item of value.files) {
    if (!isRecord(item)) return null;
    if (typeof item.filename !== "string" || typeof item.state !== "string")
      return null;
    files.push({ filename: item.filename, state: item.state });
  }
  const progress = value.progress_message;
  const error = value.error;
  const downloaded = value.bytes_downloaded;
  const total = value.bytes_total;
  return {
    id: value.id,
    name: value.name,
    state: value.state,
    progress_message: typeof progress === "string" ? progress : null,
    error: typeof error === "string" ? error : null,
    bytes_downloaded: typeof downloaded === "number" ? downloaded : 0,
    bytes_total: typeof total === "number" ? total : null,
    files,
  };
}

function statusText(job: DownloadJob | null): string {
  if (job?.progress_message) return job.progress_message;
  if (job?.state === "failed") return "The OCR model download failed.";
  return "Checking the OCR models.";
}

function fileLabel(state: string): string {
  if (state === "downloading") return "downloading";
  if (state === "cached") return "downloaded";
  if (state === "failed") return "failed";
  return "waiting";
}

export function ModelDownloadPage() {
  const navigate = useNavigate();
  const [job, setJob] = useState<DownloadJob | null>(null);
  const [error, setError] = useState("");
  const [startFailed, setStartFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    let timer = 0;
    let request = 0;

    const pull = async (): Promise<{
      body: DownloadJob | null;
      error: string;
    }> => {
      const token = ++request;
      try {
        const response = await apiFetch("/api/models/download");
        if (token !== request || cancelled) return { body: null, error: "" };
        if (!response.ok) {
          return {
            body: null,
            error: `GET /api/models/download failed: ${response.status}`,
          };
        }
        const body = readDownloadJob(await response.json());
        if (token !== request || cancelled) return { body: null, error: "" };
        if (body === null) {
          return {
            body: null,
            error: "The model download status could not be read.",
          };
        }
        return { body, error: "" };
      } catch (err) {
        if (token !== request || cancelled) return { body: null, error: "" };
        return {
          body: null,
          error: err instanceof Error ? err.message : String(err),
        };
      }
    };

    const apply = (body: DownloadJob) => {
      if (cancelled) return;
      setJob(body);
      if (
        body.state === "queued" ||
        body.state === "running" ||
        body.state === "succeeded" ||
        body.state === "failed"
      ) {
        setError("");
      }
      if (body.state === "succeeded" || body.state === "failed") {
        window.clearInterval(timer);
      }
    };

    const watch = () => {
      void pull().then((result) => {
        if (cancelled) return;
        if (result.error) setError(result.error);
        if (result.body) apply(result.body);
      });
    };

    void (async () => {
      try {
        const started = await apiFetch("/api/models/download", {
          method: "POST",
        });
        if (!started.ok) {
          throw new Error(
            `POST /api/models/download failed: ${started.status}`,
          );
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : String(err));
          setStartFailed(true);
        }
        return;
      }
      if (cancelled) return;
      const result = await pull();
      if (cancelled) return;
      if (result.error) setError(result.error);
      if (result.body) apply(result.body);
      if (
        result.body?.state === "succeeded" ||
        result.body?.state === "failed"
      ) {
        return;
      }
      timer = window.setInterval(watch, 250);
    })();

    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [attempt]);

  const ready = job?.state === "succeeded";
  useEffect(() => {
    if (ready) navigate("/", { replace: true });
  }, [navigate, ready]);

  const moving = job?.state === "queued" || job?.state === "running";
  return (
    <div data-testid="model-download-job">
      <h1>{job?.name ?? "Download OCR models"}</h1>
      <p role="status" data-testid="model-download-status">
        {statusText(job)}
      </p>
      {moving && job ? (
        job.bytes_total !== null && job.bytes_total > 0 ? (
          <progress
            aria-label="Download progress"
            value={job.bytes_downloaded}
            max={job.bytes_total}
          />
        ) : (
          <progress aria-label="Download progress" />
        )
      ) : null}
      <ul data-testid="model-download-files">
        {(job?.files ?? []).map((file) => (
          <li key={file.filename}>
            <code>{file.filename}</code>
            <span>: {fileLabel(file.state)}</span>
          </li>
        ))}
      </ul>
      {job?.error ? <p role="alert">{job.error}</p> : null}
      {error ? <p role="alert">{error}</p> : null}
      {startFailed || job?.state === "failed" ? (
        <button
          type="button"
          onClick={() => {
            setJob(null);
            setStartFailed(false);
            setError("");
            setAttempt((previous) => previous + 1);
          }}
        >
          Retry
        </button>
      ) : null}
      {ready ? (
        <Link to="/">Models are ready. Back to the home page.</Link>
      ) : null}
    </div>
  );
}
