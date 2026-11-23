import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Progress, JobStatusPip, Button } from "@pdomain/pdomain-ui/primitives";
import { useOcrJob } from "../api/useOcrJob";
import { JOB_DOWNLOAD_OPTIONS, jobDownloadUrl } from "../lib/jobDownloads";
import { APP_TEST_IDS } from "../lib/testids";

export default function ResultsPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const [pathCopied, setPathCopied] = useState(false);
  const {
    longJobStatus,
    progress,
    jobData,
    notFound,
    transientError,
    rerunPending,
    rerunError,
    rerun,
  } = useOcrJob(id ?? null);

  // 404 is terminal and distinct: the job does not exist (deleted / never
  // existed). Show a dedicated "not found" block with a way back home rather
  // than the generic fetch-error banner (B-RESULTS-011).
  if (notFound) {
    return (
      <div data-testid={APP_TEST_IDS.resultsPage} className="results-page">
        <div
          role="alert"
          data-testid={APP_TEST_IDS.resultsNotFound}
          className="results-page__error"
        >
          <p>Job not found. It may have been deleted.</p>
          <Link to="/" data-testid={APP_TEST_IDS.resultsBackHome}>
            Back to home
          </Link>
        </div>
      </div>
    );
  }

  // A transient error (5xx / network) keeps polling under the hood — surface a
  // non-fatal banner (B-RESULTS-012). A terminal fetch error with no data also
  // lands here. NOTE: a *job* in the "failed" state ALSO maps to
  // longJobStatus="error" via toHookStatus — but that is a legitimate terminal
  // job result (jobData is populated), handled in the main render below, not a
  // fetch failure. Only treat it as a fetch error when there is no jobData.
  if (transientError || (longJobStatus === "error" && jobData === null)) {
    return (
      <div data-testid={APP_TEST_IDS.resultsPage} className="results-page">
        <p
          role="alert"
          data-testid={APP_TEST_IDS.resultsError}
          className="results-page__error"
        >
          {transientError
            ? "Error fetching job status — retrying…"
            : "Error fetching job status."}
        </p>
      </div>
    );
  }

  // Loading: jobId present but no data yet, no error/not-found flag.
  const isLoading = id !== undefined && jobData === null;

  if (isLoading) {
    return (
      <div data-testid={APP_TEST_IDS.resultsPage} className="results-page">
        <p
          data-testid={APP_TEST_IDS.resultsLoading}
          className="results-page__loading"
        >
          Loading…
        </p>
      </div>
    );
  }

  if (jobData === null) {
    return (
      <div data-testid={APP_TEST_IDS.resultsPage} className="results-page">
        <p
          role="alert"
          data-testid={APP_TEST_IDS.resultsError}
          className="results-page__error"
        >
          Error fetching job status.
        </p>
      </div>
    );
  }

  const {
    name,
    state,
    error,
    pages_done,
    page_count,
    output_dir,
    output_mode,
    pages,
    progress_message,
  } = jobData;

  const progressValue =
    progress !== null
      ? Math.round(progress * 100)
      : page_count > 0
        ? Math.round((pages_done / page_count) * 100)
        : 0;

  const isRunning = state === "queued" || state === "running";
  const isFailed = state === "failed";
  const showDownload = state === "succeeded" && output_mode === "managed";

  return (
    <div data-testid={APP_TEST_IDS.resultsPage} className="results-page">
      <header className="results-page__header">
        <h1 className="results-page__title">{name}</h1>
        <JobStatusPip state={state} />
      </header>

      {progress_message && (
        <p
          className="results-page__progress-message"
          data-testid={APP_TEST_IDS.jobProgressMessage}
        >
          {progress_message}
        </p>
      )}

      {/* B-RESULTS-004: a failed job surfaces its error text + a rerun control,
          rather than rendering only a bare red pip. */}
      {isFailed && (
        <div className="results-page__failed">
          <p
            role="alert"
            data-testid={APP_TEST_IDS.resultsError}
            className="results-page__error"
          >
            {error ?? "The job failed. See server logs for details."}
          </p>
          <Button
            variant="primary"
            disabled={rerunPending}
            aria-label="Re-run failed job"
            data-testid={APP_TEST_IDS.rerunFailedButton}
            onClick={() => {
              void rerun();
            }}
          >
            {rerunPending ? "Re-running…" : "Re-run job"}
          </Button>
        </div>
      )}

      {/* B-RESULTS-009: a non-ok rerun is surfaced, not swallowed. */}
      {rerunError && (
        <p
          role="alert"
          data-testid={APP_TEST_IDS.resultsRerunError}
          className="results-page__error"
        >
          {rerunError}
        </p>
      )}

      {isRunning && (
        <div className="results-page__progress">
          <Progress
            value={progressValue}
            status="running"
            label={`${pages_done} of ${page_count} pages`}
          />
          <p className="results-page__progress-label">
            {pages_done} / {page_count} pages complete
          </p>
        </div>
      )}

      {showDownload && (
        <div className="results-page__download">
          {JOB_DOWNLOAD_OPTIONS.map(({ include, label, testId }) => (
            <Button
              key={include}
              variant="primary"
              data-testid={testId}
              onClick={() => {
                window.location.assign(jobDownloadUrl(id ?? "", include));
              }}
            >
              Download ({label})
            </Button>
          ))}
        </div>
      )}

      {state === "succeeded" && output_dir && (
        <div className="results-page__actions">
          <Button
            variant="ghost"
            data-testid={APP_TEST_IDS.copyPathButton}
            aria-label="Copy output path"
            onClick={() => {
              void navigator.clipboard.writeText(output_dir).then(() => {
                setPathCopied(true);
                setTimeout(() => {
                  setPathCopied(false);
                }, 1500);
              });
            }}
          >
            {pathCopied ? "Copied!" : "Copy path"}
          </Button>
          <Button
            variant="ghost"
            disabled={rerunPending}
            aria-label="Re-run all"
            data-testid={APP_TEST_IDS.rerunAllButton}
            onClick={() => {
              void rerun();
            }}
          >
            {rerunPending ? "Re-running…" : "Re-run all"}
          </Button>
        </div>
      )}

      {pages && pages.length > 0 && (
        <table className="jobs-table" aria-label="Page results">
          <thead>
            <tr>
              <th scope="col" className="jobs-table__th">
                Page
              </th>
              <th scope="col" className="jobs-table__th">
                Status
              </th>
              <th scope="col" className="jobs-table__th">
                Preview
              </th>
            </tr>
          </thead>
          <tbody>
            {pages.map((page) => (
              <tr
                key={page.page_idx}
                className="jobs-table__row"
                style={{ cursor: "pointer" }}
                tabIndex={0}
                role="row"
                data-testid={APP_TEST_IDS.pageRow}
                onClick={() =>
                  navigate(`/jobs/${id ?? ""}/pages/${page.page_idx}`)
                }
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    navigate(`/jobs/${id ?? ""}/pages/${page.page_idx}`);
                  }
                }}
                aria-label={`Open page ${page.page_name}`}
              >
                <td className="results-page__page-name">{page.page_name}</td>
                <td className="results-page__page-status">
                  <JobStatusPip state={page.state} />
                </td>
                <td className="results-page__page-preview">
                  {page.text_preview ? page.text_preview.slice(0, 60) : "—"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
