import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Progress, JobStatusPip, Button } from "@pdomain/pdomain-ui/primitives";
import { useDeleteJob } from "../api/useDeleteJob";
import { useOcrJob } from "../api/useOcrJob";
import { BusyButton } from "../components/BusyButton";
import { DeleteJobDialog } from "../components/DeleteJobDialog";
import { JobOutputActions } from "../components/JobOutputActions";
import { JobPagesTable } from "../components/JobPagesTable";
import { JOB_DOWNLOAD_OPTIONS, jobDownloadUrl } from "../lib/jobDownloads";
import { APP_TEST_IDS } from "../lib/testids";

export default function ResultsPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const {
    longJobStatus,
    progress,
    jobData,
    notFound,
    transientError,
    rerunPending,
    rerunError,
    rerun,
    cancelling,
    cancelError,
    cancel,
  } = useOcrJob(id ?? null);
  const deleteJob = useDeleteJob();
  const [deletingOldJob, setDeletingOldJob] = useState(false);

  // Cancel and Re-run replace the button that the user pressed. Move the
  // keyboard focus to the title then, so that it does not fall off the page.
  // Not to the next button: a held Enter key would press it.
  const title = useRef<HTMLHeadingElement>(null);
  const keepFocus = useRef(false);
  useEffect(() => {
    if (!keepFocus.current || !title.current) return;
    if (document.activeElement !== document.body) return;
    keepFocus.current = false;
    title.current.focus({ preventScroll: true });
  });

  function rerunJob() {
    keepFocus.current = true;
    void rerun();
  }

  function cancelJob() {
    keepFocus.current = true;
    void cancel();
  }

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
    can_cancel,
    left_by_old_version,
  } = jobData;

  const progressValue =
    progress !== null
      ? Math.round(progress * 100)
      : page_count > 0
        ? Math.round((pages_done / page_count) * 100)
        : 0;

  const isRunning = state === "queued" || state === "running";
  const isFailed = state === "failed";
  const isCancelled = state === "cancelled";
  const showDownload = state === "succeeded" && output_mode === "managed";

  return (
    <div data-testid={APP_TEST_IDS.resultsPage} className="results-page">
      <header className="results-page__header">
        <h1 ref={title} tabIndex={-1} className="results-page__title">
          {name}
        </h1>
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
      {(isFailed || isCancelled) && (
        <div className="results-page__failed">
          {isFailed ? (
            <p
              role="alert"
              data-testid={APP_TEST_IDS.resultsError}
              className="results-page__error"
            >
              {error ?? "The job failed. See server logs for details."}
            </p>
          ) : (
            <p role="status">
              Job cancelled. {pages_done} of {page_count} pages were read.
            </p>
          )}
          <BusyButton
            variant="primary"
            busy={rerunPending}
            aria-label={isFailed ? "Re-run failed job" : "Re-run cancelled job"}
            data-testid={APP_TEST_IDS.rerunFailedButton}
            onClick={rerunJob}
          >
            {rerunPending ? "Re-running…" : "Re-run job"}
          </BusyButton>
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
          {can_cancel && (
            <div className="results-page__cancel">
              <BusyButton
                variant="danger"
                busy={cancelling}
                data-testid={APP_TEST_IDS.cancelJobButton}
                onClick={cancelJob}
              >
                {cancelling ? "Cancelling…" : "Cancel job"}
              </BusyButton>
              <p role="status" data-testid={APP_TEST_IDS.jobCancelStatus}>
                {cancelling &&
                  "The job stops after the pages being read now. Finished pages are kept."}
              </p>
            </div>
          )}
          {left_by_old_version && (
            <div className="results-page__cancel">
              <Button
                variant="danger"
                data-testid={APP_TEST_IDS.deleteOldJobButton}
                onClick={() => setDeletingOldJob(true)}
              >
                Delete job
              </Button>
              <p>
                Version 0.5.7 or earlier started this job. This version cannot
                tell whether it is still running.
              </p>
            </div>
          )}
          {cancelError && (
            <p role="alert" className="results-page__error">
              {cancelError}
            </p>
          )}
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
        <JobOutputActions
          key={output_dir}
          outputDir={output_dir}
          rerunPending={rerunPending}
          onRerun={rerunJob}
        />
      )}

      {pages && pages.length > 0 && (
        <JobPagesTable
          pages={pages}
          onOpenPage={(pageIdx) =>
            navigate(`/jobs/${id ?? ""}/pages/${pageIdx}`)
          }
        />
      )}

      <DeleteJobDialog
        job={deletingOldJob && id ? { id, name } : null}
        fromOldVersion
        onConfirm={(jobId) => deleteJob(jobId, { oldVersionClosed: true })}
        onClose={() => setDeletingOldJob(false)}
        onDeleted={() => navigate("/")}
      />
    </div>
  );
}
