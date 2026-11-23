import { useEffect, useRef, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  UpdateBadge,
  ComputeTargetPanel,
  createApiDeviceConfig,
} from "@pdomain/pdomain-ui/shell";
import { useDeviceInfo } from "@pdomain/pdomain-ui/stores";
import { CudaSetupGuidance } from "./components/CudaSetupGuidance";
import { apiFetch } from "./api/apiFetch";
import { useConfig } from "./runtime/configHooks";

const _deviceConfig = createApiDeviceConfig();
let _computeStateWarmupStarted = false;

export function ComputeStateWarmup() {
  useEffect(() => {
    if (_computeStateWarmupStarted) return;
    _computeStateWarmupStarted = true;
    // Fire-and-forget warmup: tolerate a fetchDevice() that returns a
    // non-promise (e.g. test mocks) so it can never crash the app shell.
    void Promise.resolve(_deviceConfig.fetchDevice()).catch(() => undefined);
  }, []);
  return null;
}

/** Inner component for the Compute panel — calls hooks inside the component tree. */
export function ComputePanelContent() {
  const device = useDeviceInfo(_deviceConfig);
  const runtime = useConfig();
  const mac =
    runtime?.platform === "darwin" || runtime?.detected_device === "mps";
  const cudaPlatform =
    runtime?.platform === "linux" || runtime?.platform === "win32";

  let body: ReactNode;
  if (device.loading && !device.info) {
    body = (
      <p key="compute-loading" style={{ margin: 0 }}>
        Checking compute devices
      </p>
    );
  } else if (device.error && !device.info) {
    body = (
      <p
        key="compute-error"
        role="alert"
        style={{ margin: 0, color: "var(--color-danger)" }}
      >
        {device.error instanceof Error
          ? device.error.message
          : String(device.error)}
      </p>
    );
  } else {
    body = (
      <ComputeTargetPanel
        key="compute-target"
        info={device.info}
        onSelect={(deviceId) => void device.setDevice("app", deviceId)}
        onClear={(scope) => void device.clearDevice(scope)}
        {...(!mac && cudaPlatform
          ? {
              cudaDocsUrl:
                "https://github.com/pdomain/pdomain-ocr-simple-gui/blob/master/docs/runbooks/cuda-setup.md",
            }
          : {})}
      />
    );
  }

  return (
    <div>
      {body}
      {mac && (
        <p>
          {runtime.detected_device === "mps"
            ? "Metal (MPS) is available for GPU OCR on this Mac."
            : "OCR Simple GUI detected CPU only. GPU OCR needs a compatible Mac and a PyTorch build with Metal (MPS) support."}
        </p>
      )}
      {!mac && cudaPlatform && <CudaSetupGuidance key="cuda-guidance" />}
    </div>
  );
}

const updateCheckPreferenceKey = ["auto-check-updates"] as const;
const updateInfoKey = ["app-update-info"] as const;

async function readUpdateCheckPreference(response: Response): Promise<boolean> {
  if (!response.ok)
    throw new Error("Could not load the update check preference.");
  const data: unknown = await response.json();
  if (
    typeof data === "object" &&
    data !== null &&
    "auto_check_updates" in data &&
    typeof data.auto_check_updates === "boolean"
  ) {
    return data.auto_check_updates;
  }
  throw new Error("The app returned an invalid update check preference.");
}

const updateRunKey = ["desktop-update-run"] as const;
const phaseLabels = {
  idle: "",
  waiting: "Waiting for OCR jobs to finish",
  downloading: "Downloading update",
  ready: "Waiting to restart",
  restarting: "Restarting OCR Simple GUI",
  verifying: "Verifying update",
  updated: "Update complete",
  rolled_back: "Previous version restored",
  failed: "Update failed",
};

async function readUpdateRun(response: Response) {
  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail =
      typeof data === "object" &&
      data !== null &&
      "detail" in data &&
      typeof data.detail === "string"
        ? data.detail
        : "Could not read update status.";
    throw new Error(detail);
  }
  if (
    typeof data === "object" &&
    data !== null &&
    "phase" in data &&
    typeof data.phase === "string" &&
    Object.prototype.hasOwnProperty.call(phaseLabels, data.phase)
  ) {
    return {
      phase: data.phase,
      message:
        "message" in data && typeof data.message === "string"
          ? data.message
          : undefined,
    };
  }
  throw new Error("The app returned an invalid update status.");
}

function isUpdating(phase: string | undefined) {
  return (
    phase !== undefined &&
    !["idle", "updated", "rolled_back", "failed"].includes(phase)
  );
}

function useAppUpdates() {
  const preference = useQuery({
    queryKey: updateCheckPreferenceKey,
    queryFn: async () =>
      readUpdateCheckPreference(await apiFetch("/api/prefs")),
    staleTime: Infinity,
  });
  const update = useQuery({
    queryKey: updateInfoKey,
    enabled: preference.data === true,
    staleTime: Infinity,
    retry: false,
    queryFn: async () => {
      const response = await apiFetch("/api/updates/check");
      if (!response.ok) throw new Error("Could not check for updates.");
      const data: unknown = await response.json();
      if (
        typeof data === "object" &&
        data !== null &&
        "current" in data &&
        typeof data.current === "string" &&
        "latest" in data &&
        typeof data.latest === "string" &&
        "update_available" in data &&
        typeof data.update_available === "boolean" &&
        "can_apply" in data &&
        typeof data.can_apply === "boolean"
      ) {
        const changelog =
          "changelog_url" in data && typeof data.changelog_url === "string"
            ? data.changelog_url
            : undefined;
        return {
          current: data.current,
          latest: data.latest,
          available: data.update_available,
          canApply: data.can_apply,
          message:
            "message" in data && typeof data.message === "string"
              ? data.message
              : undefined,
          changelog,
        };
      }
      throw new Error("The app returned invalid update information.");
    },
  });
  return { preference, update };
}

function useUpdateRun(poll: boolean) {
  return useQuery({
    queryKey: updateRunKey,
    queryFn: async ({ signal }) =>
      readUpdateRun(await apiFetch("/api/updates/status", { signal })),
    retry: false,
    refetchInterval: (query) =>
      poll && (isUpdating(query.state.data?.phase) ? 1000 : 5000),
    refetchIntervalInBackground: true,
  });
}

export function UpdatePanelContent() {
  const { preference, update } = useAppUpdates();
  const queryClient = useQueryClient();
  const run = useUpdateRun(false);
  const active = isUpdating(run.data?.phase);
  const savePreference = useMutation({
    mutationFn: async (checked: boolean) =>
      readUpdateCheckPreference(
        await apiFetch("/api/prefs", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ auto_check_updates: checked }),
        }),
      ),
    onSuccess: (saved) =>
      queryClient.setQueryData(updateCheckPreferenceKey, saved),
  });
  const offeredVersion = update.data?.latest;
  const applyUpdate = useMutation({
    mutationFn: async (version: string) =>
      readUpdateRun(
        await apiFetch("/api/updates/start", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ version }),
        }),
      ),
    onMutate: () => queryClient.cancelQueries({ queryKey: updateRunKey }),
    onSuccess: (started) => queryClient.setQueryData(updateRunKey, started),
  });

  if (preference.isError) return <p role="alert">{preference.error.message}</p>;
  if (preference.data === undefined)
    return <p role="status">Loading update settings</p>;

  return (
    <section
      aria-label="Updates"
      style={{ display: "grid", gap: "var(--space-3)" }}
    >
      <label>
        <input
          type="checkbox"
          checked={preference.data}
          disabled={savePreference.isPending}
          onChange={(event) =>
            savePreference.mutate(event.currentTarget.checked)
          }
        />{" "}
        Automatically check for updates
      </label>
      {savePreference.isError && (
        <p role="alert">Could not save the update check preference.</p>
      )}
      <div>
        <button
          className="btn"
          type="button"
          disabled={update.isFetching}
          onClick={() => void update.refetch()}
        >
          {update.isFetching ? "Checking for updates" : "Check for updates"}
        </button>
      </div>
      {update.isError && <p role="alert">{update.error.message}</p>}
      {update.data && (
        <>
          <dl>
            <dt>Current version</dt>
            <dd>{update.data.current}</dd>
            <dt>Latest version</dt>
            <dd>{update.data.latest}</dd>
          </dl>
          {update.data.changelog && (
            <a
              href={update.data.changelog}
              target="_blank"
              rel="noopener noreferrer"
            >
              Changelog
            </a>
          )}
          {update.data.available &&
            update.data.canApply &&
            !active &&
            !run.isError && (
              <div>
                <button
                  className="btn"
                  type="button"
                  disabled={applyUpdate.isPending || run.data === undefined}
                  onClick={() => {
                    if (offeredVersion !== undefined)
                      applyUpdate.mutate(offeredVersion);
                  }}
                >
                  {applyUpdate.isPending
                    ? "Applying update"
                    : "Update & Restart"}
                </button>
              </div>
            )}
        </>
      )}
      {applyUpdate.isError && <p role="alert">{applyUpdate.error.message}</p>}
      {!active && update.data?.message && <p>{update.data.message}</p>}
      {update.data &&
        !update.data.available &&
        !update.data.message &&
        !update.isError && <p role="status">Up to date</p>}
      {run.data && run.data.phase !== "idle" && (
        <p role="status">
          {
            Object.entries(phaseLabels).find(
              ([name]) => name === run.data?.phase,
            )?.[1]
          }
          {run.data.message && <span> {run.data.message}</span>}
        </p>
      )}
      {run.isError && (
        <p role={active ? "status" : "alert"}>
          {active
            ? "Waiting to reconnect to OCR Simple GUI"
            : run.error.message}
        </p>
      )}
    </section>
  );
}

export function UpdateBadgeHeaderWrapper() {
  const { update } = useAppUpdates();
  const run = useUpdateRun(true);
  const active = isUpdating(run.data?.phase);
  const sawUpdate = useRef(false);
  useEffect(() => {
    if (active) sawUpdate.current = true;
    if (
      (run.data?.phase === "updated" || run.data?.phase === "rolled_back") &&
      sawUpdate.current
    ) {
      sawUpdate.current = false;
      window.location.reload();
    }
  }, [active, run.data?.phase]);
  return <UpdateBadge available={update.data?.available === true} />;
}
