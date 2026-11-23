import { useEffect, useRef } from "react";
import { Link, useNavigate } from "react-router-dom";
import { isDownloadActive, useStartModelDownload } from "../api/modelDownload";
import type {
  ModelDownloadJob,
  ModelDownloadStatus,
} from "../api/modelDownload";

function statusText(job: ModelDownloadJob | undefined): string {
  if (job?.progress_message) return job.progress_message;
  if (job?.state === "failed") return "The OCR model download failed.";
  return "Checking the OCR models.";
}

function fileLabel(state: ModelDownloadJob["files"][number]["state"]): string {
  if (state === "downloading") return "downloading";
  if (state === "cached") return "downloaded";
  if (state === "failed") return "failed";
  return "waiting";
}

export function ModelDownloadPage({ status }: { status: ModelDownloadStatus }) {
  const navigate = useNavigate();
  const attempt = useStartModelDownload();
  const start = attempt.mutate;
  const started = useRef(false);
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    start();
  }, [start]);

  const job = attempt.isSuccess ? status.job : undefined;
  const error = attempt.error ?? (attempt.isSuccess ? status.error : null);
  const ready = job?.state === "succeeded";
  useEffect(() => {
    if (ready) navigate("/", { replace: true });
  }, [navigate, ready]);

  const moving = isDownloadActive(job?.state);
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
      {error ? <p role="alert">{error.message}</p> : null}
      {attempt.isError || job?.state === "failed" ? (
        <button type="button" onClick={() => start()}>
          Retry
        </button>
      ) : null}
      {ready ? (
        <Link to="/">Models are ready. Back to the home page.</Link>
      ) : null}
    </div>
  );
}
