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

interface ModelDownloadProps {
  readonly status: ModelDownloadStatus;
  readonly onReady: () => void;
  readonly onBack?: () => void;
}

export function ModelDownloadPage({
  status,
}: {
  readonly status: ModelDownloadStatus;
}) {
  const navigate = useNavigate();
  return (
    <ModelDownload
      status={status}
      onReady={() => navigate("/", { replace: true })}
    />
  );
}

export function ModelDownload({ status, onReady, onBack }: ModelDownloadProps) {
  const started = useRef(false);
  const attempt = useStartModelDownload(true);
  const start = attempt.mutate;

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    start();
  }, [start]);

  const job = attempt.isSuccess ? status.job : undefined;
  const error = attempt.error ?? (attempt.isSuccess ? status.error : null);
  const ready = job?.state === "succeeded";
  useEffect(() => {
    if (ready) onReady();
  }, [onReady, ready]);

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
      {onBack ? (
        <button type="button" onClick={onBack}>
          Back to OCR setup
        </button>
      ) : ready ? (
        <Link to="/">Models are ready. Back to the home page.</Link>
      ) : null}
    </div>
  );
}
