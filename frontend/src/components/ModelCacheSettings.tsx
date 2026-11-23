import { Fragment, useEffect, useState } from "react";
import { useUtilityDock } from "@pdomain/pdomain-ui/shell";
import { Link } from "react-router-dom";
import { apiFetch } from "../api/apiFetch";

interface ModelCacheFile {
  filename: string;
  cached: boolean;
  path?: string | null;
}

interface ModelCacheStatus {
  repo: string;
  cache_root: string;
  cached: boolean;
  files: ModelCacheFile[];
}

function errorMessage(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

export function ModelCacheSettings() {
  const { close } = useUtilityDock();
  const [status, setStatus] = useState<ModelCacheStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      setLoading(true);
      setError("");
      try {
        const res = await apiFetch("/api/models/cache?include_layout=true");
        if (!res.ok) {
          throw new Error(`GET /api/models/cache failed: ${res.status}`);
        }
        const data = (await res.json()) as ModelCacheStatus;
        if (!cancelled) setStatus(data);
      } catch (err) {
        if (!cancelled) setError(errorMessage(err));
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <div data-testid="model-cache-settings">
      <p key="heading" className="label" style={{ marginBottom: "4px" }}>
        OCR model cache
      </p>

      {loading && (
        <p key="loading" style={{ fontSize: "0.85em", opacity: 0.8 }}>
          Checking model cache
        </p>
      )}

      {status && (
        <Fragment key="status">
          <p
            key="cache-root-line"
            style={{ fontSize: "0.85em", marginBottom: "4px" }}
          >
            <span key="prefix">
              {status.cached
                ? "OCR models are cached in "
                : "OCR models will be cached in "}
            </span>
            <code key="cache-root">{status.cache_root}</code>
          </p>
          <p
            key="repo-line"
            style={{ fontSize: "0.85em", marginBottom: "8px" }}
          >
            <span key="label">Repository: </span>
            <code key="repo">{status.repo}</code>
          </p>
          <ul
            key="files"
            style={{
              margin: "0 0 8px",
              paddingLeft: "1.2rem",
              fontSize: "0.85em",
            }}
          >
            {status.files.map((file) => (
              <li key={file.filename}>
                <code key="filename">{file.filename}</code>
                <span key="separator">: </span>
                <span key="status">
                  {file.cached ? "cached" : "not cached"}
                </span>
                {file.path && (
                  <div key="path">
                    <code>{file.path}</code>
                  </div>
                )}
              </li>
            ))}
          </ul>
        </Fragment>
      )}

      {status && !status.cached && (
        <Link
          key="download"
          className="btn primary"
          to="/jobs/model-download"
          onClick={close}
        >
          Download missing OCR models
        </Link>
      )}

      {error && (
        <p
          key="error"
          role="alert"
          style={{ color: "var(--color-danger, #c0392b)", marginTop: "8px" }}
        >
          {error}
        </p>
      )}
    </div>
  );
}
