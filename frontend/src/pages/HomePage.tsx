// HomePage renders the source-selection and job-configuration flow from the
// jobCreationMachine runtime statechart.
import { useCallback, useEffect, useMemo, useState } from "react";
import { useMachine } from "@xstate/react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { SourcePicker } from "../components/SourcePicker";
import { RecentProjectsList } from "../components/RecentProjectsList";
import { JobConfigInline } from "../components/JobConfigInline";
import { apiFetch } from "../api/apiFetch";
import { APP_TEST_IDS } from "../lib/testids";
import { jobCreationMachine } from "../statecharts/jobCreationMachine";
import type { JobForm } from "../statecharts/jobCreationTypes";
import { useShortcuts } from "@pdomain/pdomain-ui/hooks";
import type { ShortcutBinding } from "@pdomain/pdomain-ui/hooks";

// /api/config waits for the OCR runtime's first import, which took 52 s on a
// cold Windows CPU start. Explain the wait once it is noticeable.
const SLOW_CONFIG_MS = 5_000;

function LoadingConfig() {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setSlow(true), SLOW_CONFIG_MS);
    return () => window.clearTimeout(timer);
  }, []);
  return (
    <div role="status" data-testid="home-loading">
      <div>Loading...</div>
      {slow ? (
        <p>
          Starting the OCR engines. The first start on a computer can take a
          minute or two.
        </p>
      ) : null}
    </div>
  );
}

interface RecentProjectPrefs {
  source_path?: unknown;
}

interface PrefsResponse {
  recent_projects?: RecentProjectPrefs[];
}

function recentSourcePathsFromPrefs(prefs: PrefsResponse | null): string[] {
  const paths = prefs?.recent_projects
    ?.map((project) => project.source_path)
    .filter((path): path is string => typeof path === "string")
    .map((path) => path.trim())
    .filter((path) => path.length > 0);
  return Array.from(new Set(paths ?? [])).slice(0, 5);
}

export function HomePage() {
  const [snapshot, send] = useMachine(jobCreationMachine);
  const [sourcePickerResetToken, setSourcePickerResetToken] = useState(0);
  const navigate = useNavigate();
  const { config, profile, source, uploadError, submitError } =
    snapshot.context;
  const { data: prefs } = useQuery<PrefsResponse | null>({
    queryKey: ["home-source-picker-prefs"],
    queryFn: async () => {
      const response = await apiFetch("/api/prefs");
      if (!response.ok) return null;
      return (await response.json()) as PrefsResponse;
    },
    retry: false,
  });
  const recentPaths = useMemo(
    () => recentSourcePathsFromPrefs(prefs ?? null),
    [prefs],
  );

  const chooseFiles = useCallback(
    (files: File[]) => {
      if (source?.kind === "upload") {
        void apiFetch(`/api/uploads/${encodeURIComponent(source.uploadId)}`, {
          method: "DELETE",
        }).catch(() => {});
      }
      send({ type: "FILES_SELECTED", files });
    },
    [send, source],
  );
  const choosePath = useCallback(
    (path: string) => send({ type: "PATH_CHOSEN", path }),
    [send],
  );
  const clearSource = useCallback(async () => {
    if (source?.kind === "upload") {
      await apiFetch(`/api/uploads/${encodeURIComponent(source.uploadId)}`, {
        method: "DELETE",
      }).catch(() => {});
    }
    send({ type: "CLEAR_SOURCE" });
    setSourcePickerResetToken((value) => value + 1);
  }, [send, source]);
  const changeJobForm = useCallback(
    (patch: Partial<JobForm>) => send({ type: "JOB_FORM_CHANGED", patch }),
    [send],
  );
  const submitJob = useCallback(
    (form: JobForm) => {
      send({ type: "SUBMIT_JOB", jobForm: form });
    },
    [send],
  );

  useEffect(() => {
    if (snapshot.matches("submitted") && snapshot.context.submittedProjectId) {
      navigate(`/jobs/${snapshot.context.submittedProjectId}`);
    }
  }, [navigate, snapshot]);

  // The model files are separate from the OCR engine import. Open the download
  // job as soon as the cache check says they are missing, including while the
  // engines are still starting.
  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const response = await apiFetch("/api/models/cache");
        if (!response.ok || cancelled) return;
        const body: unknown = await response.json();
        if (
          typeof body === "object" &&
          body !== null &&
          "cached" in body &&
          body.cached === false &&
          !cancelled
        ) {
          let finished = false;
          try {
            const download = await apiFetch("/api/models/download");
            if (cancelled) return;
            if (download.ok) {
              const job: unknown = await download.json();
              finished =
                typeof job === "object" &&
                job !== null &&
                "state" in job &&
                job.state === "succeeded";
            }
          } catch {
            finished = false;
          }
          if (!cancelled && !finished) {
            navigate("/jobs/model-download", { replace: true });
          }
        }
      } catch {
        // Leave the home page in place when the cache check cannot be read.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [navigate]);

  // B-SHELL-013: Register a home-route keyboard shortcut so the cheatsheet
  // is not empty when the user opens it from the home page.
  const focusPathInput = useCallback(() => {
    const el = document.querySelector<HTMLElement>(
      `[data-testid="${APP_TEST_IDS.sourcePickerPathInput}"]`,
    );
    el?.focus();
  }, []);

  const homeShortcuts = useMemo<ShortcutBinding[]>(
    () => [
      {
        keys: "n",
        label: "Focus source path input",
        group: "Home",
        handler: focusPathInput,
      },
    ],
    [focusPathInput],
  );

  useShortcuts(homeShortcuts);

  if (snapshot.matches("configFailed")) {
    return (
      <div data-testid={APP_TEST_IDS.homePage} className="home-page">
        <div role="alert" data-testid="home-config-error">
          <p>
            Could not load app configuration. The server may be unavailable.
          </p>
          <button
            type="button"
            data-testid="home-config-retry"
            onClick={() => send({ type: "CONFIG_RETRY" })}
          >
            Retry
          </button>
        </div>
      </div>
    );
  }

  if (profile === null || config === null) return <LoadingConfig />;

  const mode = config.mode;
  const uploading = snapshot.matches("uploading");
  const localPathHint =
    profile.kind === "local-container"
      ? "Paths refer to the container filesystem (bind-mount your scans dir if needed)."
      : "Folder, image, or zip path on this machine.";
  const doctr = config.ocr_engines?.find((engine) => engine.id === "doctr");
  const doctrProblem =
    doctr !== undefined && !doctr.available ? (doctr.reason ?? null) : null;
  return (
    <div data-testid={APP_TEST_IDS.homePage} className="home-page">
      {doctrProblem !== null && (
        <div role="alert" data-testid="home-engine-error">
          <p>DocTR cannot run on this computer: {doctrProblem}</p>
        </div>
      )}
      {profile.kind === "managed-server" && (
        <SourcePicker
          allowDrop
          allowPathInput={false}
          uploadError={uploadError}
          resetToken={sourcePickerResetToken}
          uploadMaxBytes={config.upload_max_bytes}
          onFilesSelected={chooseFiles}
          onPathChosen={choosePath}
          onClear={clearSource}
        />
      )}
      {profile.kind === "local-container" && (
        <>
          {source === null || source.kind === "upload" || uploading ? (
            <>
              <h3 className="heading-13">Upload</h3>
              <SourcePicker
                allowDrop
                allowPathInput={false}
                uploadError={uploadError}
                resetToken={sourcePickerResetToken}
                uploadMaxBytes={config.upload_max_bytes}
                onFilesSelected={chooseFiles}
                onPathChosen={choosePath}
                onClear={clearSource}
              />
            </>
          ) : null}
          {(source === null && !uploading) || source?.kind === "path" ? (
            <>
              <h3 className="heading-13">Existing folder or zip</h3>
              <SourcePicker
                allowDrop={false}
                allowPathInput
                pathHint={localPathHint}
                recentPaths={recentPaths}
                uploadError={uploadError}
                resetToken={sourcePickerResetToken}
                uploadMaxBytes={config.upload_max_bytes}
                onFilesSelected={chooseFiles}
                onPathChosen={choosePath}
                onClear={clearSource}
              />
            </>
          ) : null}
        </>
      )}
      {profile.kind === "local-host" && (
        <SourcePicker
          allowDrop
          allowPathInput
          pathHint={localPathHint}
          recentPaths={recentPaths}
          uploadError={uploadError}
          resetToken={sourcePickerResetToken}
          uploadMaxBytes={config.upload_max_bytes}
          onFilesSelected={chooseFiles}
          onPathChosen={choosePath}
          onClear={clearSource}
        />
      )}
      <JobConfigInline
        source={source}
        mode={mode}
        runtimeConfig={config}
        submitError={submitError}
        submitting={snapshot.matches("submittingJob")}
        onCancel={clearSource}
        onFormChanged={changeJobForm}
        onSubmitJob={submitJob}
      />
      <RecentProjectsList />
    </div>
  );
}
