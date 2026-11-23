// Tests for settingsPanels includes Compute, Models, and Updates entries.
// Unit-tests the exported settingsPanels array from App.tsx.
// Here we verify simple-gui wires the descriptors correctly.

import type { ReactNode } from "react";
import { QueryClientProvider } from "@tanstack/react-query";
import { makeTestQueryClient } from "../test/test-utils";
import { ConfigCtx } from "../runtime/configState";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, it, expect, vi } from "vitest";

const fetchDeviceMock = vi.fn(async () => ({
  mode: "local",
  available: [{ id: "cpu", label: "CPU", available: true, kind: "cpu" }],
  current: "cpu",
  effective_source: "auto",
}));
const setDeviceMock = vi.fn();
const clearDeviceMock = vi.fn();
let deviceInfoState = {
  info: {
    mode: "local",
    available: [{ id: "cpu", label: "CPU" }],
    current: "cpu",
    effective_source: "auto",
  },
  loading: false,
  error: null as unknown,
  setDevice: setDeviceMock,
  clearDevice: clearDeviceMock,
};

// Mock @pdomain/pdomain-ui/shell — avoids real fetch calls and zustand stores
// in this unit test. We only care that the exported descriptors use the right IDs.
vi.mock("@pdomain/pdomain-ui/shell", () => ({
  AppShell: vi.fn(),
  JobsPill: vi.fn(),
  SuiteSiblingsProvider: vi.fn(),
  ShortcutsHelpButton: vi.fn(),
  SettingsSlot: vi.fn(),
  useUtilityDock: () => ({ toggle: vi.fn() }),
  ComputeTargetPanel: ({
    children,
    cudaDocsUrl,
  }: {
    children?: ReactNode;
    cudaDocsUrl?: string;
  }) => (
    <div
      data-testid="compute-target-panel-mock"
      data-cuda-docs-url={cudaDocsUrl}
    >
      {children}
    </div>
  ),
  UpdateBadge: vi.fn().mockReturnValue(null),
  createApiDeviceConfig: vi.fn().mockReturnValue({
    fetchDevice: fetchDeviceMock,
    putDevice: vi.fn(),
    clearDevice: vi.fn(),
  }),
  useUpdateCheck: vi.fn().mockReturnValue({ info: null, loading: false }),
  createApiUpdateConfig: vi.fn().mockReturnValue({
    fetchUpdate: vi.fn(),
    applyUpdate: vi.fn(),
  }),
}));

vi.mock("@pdomain/pdomain-ui/hooks", () => ({
  ShortcutsProvider: ({ children }: { children: ReactNode }) => <>{children}</>,
}));

vi.mock("@pdomain/pdomain-ui/stores", () => ({
  useDeviceInfo: vi.fn(() => deviceInfoState),
  useUpdateCheck: vi.fn().mockReturnValue({ info: null, loading: false }),
}));

vi.mock("@pdomain/pdomain-ui/stages/PageWorkbench", () => ({
  ArtifactViewer: vi.fn(),
}));

vi.mock("@pdomain/pdomain-ui/canvas", () => ({
  PageImageCanvas: vi.fn(),
}));

vi.mock("../components/ModelCacheSettings", () => ({
  ModelCacheSettings: () => <div data-testid="model-cache-settings-mock" />,
}));

vi.mock("../components/CudaSetupGuidance", () => ({
  CudaSetupGuidance: () => <div data-testid="cuda-setup-guidance-mock" />,
}));

describe("settingsPanels", () => {
  afterEach(() => {
    deviceInfoState = {
      info: {
        mode: "local",
        available: [{ id: "cpu", label: "CPU" }],
        current: "cpu",
        effective_source: "auto",
      },
      loading: false,
      error: null,
      setDevice: setDeviceMock,
      clearDevice: clearDeviceMock,
    };
  });

  it("includes a compute panel descriptor", async () => {
    const { settingsPanels } = await import("../appSettings");
    const ids = settingsPanels.map((p) => p.id);
    expect(ids).toContain("compute");
  });

  it("includes an updates panel descriptor", async () => {
    const { settingsPanels } = await import("../appSettings");
    const ids = settingsPanels.map((p) => p.id);
    expect(ids).toContain("updates");
  });

  it("includes a models panel descriptor", async () => {
    const { settingsPanels } = await import("../appSettings");
    const models = settingsPanels.find((p) => p.id === "models");
    expect(models?.label).toBe("Models");
  });

  it("compute panel has a label", async () => {
    const { settingsPanels } = await import("../appSettings");
    const compute = settingsPanels.find((p) => p.id === "compute");
    expect(compute?.label).toBeTruthy();
  });

  it("updates panel has a label", async () => {
    const { settingsPanels } = await import("../appSettings");
    const updates = settingsPanels.find((p) => p.id === "updates");
    expect(updates?.label).toBeTruthy();
  });

  it("renders the shared compute target panel with the published CUDA guide URL", async () => {
    const { settingsPanels } = await import("../appSettings");
    const compute = settingsPanels.find((p) => p.id === "compute");

    render(
      <ConfigCtx.Provider
        value={{
          mode: "local",
          is_containerized: false,
          platform: "linux",
          detected_device: "cpu",
          gpu_available: false,
        }}
      >
        {compute?.content}
      </ConfigCtx.Provider>,
    );

    expect(screen.getByTestId("compute-target-panel-mock")).toHaveAttribute(
      "data-cuda-docs-url",
      "https://github.com/pdomain/pdomain-ocr-simple-gui/blob/master/docs/runbooks/cuda-setup.md",
    );
  });

  it("starts a background compute-state fetch at app startup", async () => {
    const { ComputeStateWarmup } = await import("../appSettingsPanels");

    render(<ComputeStateWarmup />);

    await waitFor(() => expect(fetchDeviceMock).toHaveBeenCalledTimes(1));
  });

  it("renders CUDA setup guidance inside the Compute settings panel", async () => {
    const { settingsPanels } = await import("../appSettings");
    const compute = settingsPanels.find((p) => p.id === "compute");

    render(
      <ConfigCtx.Provider
        value={{
          mode: "local",
          is_containerized: false,
          platform: "linux",
          detected_device: "cpu",
          gpu_available: false,
        }}
      >
        {compute?.content}
      </ConfigCtx.Provider>,
    );

    expect(screen.getByTestId("cuda-setup-guidance-mock")).toBeInTheDocument();
  });

  it("shows Metal status on macOS without NVIDIA setup guidance", async () => {
    const { ComputePanelContent } = await import("../appSettingsPanels");

    render(
      <ConfigCtx.Provider
        value={{
          mode: "local",
          is_containerized: false,
          platform: "darwin",
          detected_device: "mps",
          gpu_available: true,
        }}
      >
        <ComputePanelContent />
      </ConfigCtx.Provider>,
    );

    expect(screen.getByText(/Metal \(MPS\) is available/)).toBeInTheDocument();
    expect(screen.getByTestId("compute-target-panel-mock")).not.toHaveAttribute(
      "data-cuda-docs-url",
    );
    expect(screen.queryByTestId("cuda-setup-guidance-mock")).toBeNull();
  });

  it("waits for the host platform before showing setup guidance", async () => {
    deviceInfoState = {
      ...deviceInfoState,
      info: null,
      loading: true,
    };
    const { settingsPanels } = await import("../appSettings");
    const compute = settingsPanels.find((p) => p.id === "compute");

    render(<>{compute?.content}</>);

    expect(screen.getByText(/Checking compute devices/i)).toBeInTheDocument();
    expect(screen.queryByTestId("cuda-setup-guidance-mock")).toBeNull();
  });

  describe("automatic update checks", () => {
    function mockUpdates(automatic: boolean, canApply = true) {
      const check = vi.fn();
      const save = vi.fn();
      const readStatus = vi.fn();
      let phase = "idle";
      vi.stubGlobal(
        "fetch",
        vi.fn((url: string, options?: RequestInit) => {
          if (url === "/api/prefs" && options?.method === "PUT") {
            save(options.body);
            return Promise.resolve(new Response(options.body, { status: 200 }));
          }
          if (url === "/api/prefs") {
            return Promise.resolve(
              Response.json({ auto_check_updates: automatic }),
            );
          }
          if (url === "/api/updates/status") {
            readStatus();
            return Promise.resolve(Response.json({ phase }));
          }
          if (url === "/api/updates/start") {
            check(options?.method, options?.body);
            phase = "waiting";
            return Promise.resolve(Response.json({ phase }));
          }
          if (url === "/api/updates/check") {
            check(options?.method ?? "GET");
            return Promise.resolve(
              Response.json({
                current: "1.0",
                latest: "1.1",
                update_available: true,
                can_apply: canApply,
                message: canApply
                  ? null
                  : "No desktop update package is available.",
              }),
            );
          }
          return Promise.resolve(new Response(null, { status: 404 }));
        }),
      );
      return { check, save, readStatus };
    }

    afterEach(() => vi.unstubAllGlobals());

    it("honors the saved opt-out and still lets the user check manually", async () => {
      const { check } = mockUpdates(false);
      const { UpdateBadgeHeaderWrapper, UpdatePanelContent } =
        await import("../appSettingsPanels");
      render(
        <QueryClientProvider client={makeTestQueryClient()}>
          <UpdateBadgeHeaderWrapper />
          <UpdatePanelContent />
        </QueryClientProvider>,
      );
      const checkbox = await screen.findByRole("checkbox", {
        name: "Automatically check for updates",
      });
      expect(checkbox).not.toBeChecked();
      expect(check).not.toHaveBeenCalled();

      await userEvent.click(
        screen.getByRole("button", { name: "Check for updates" }),
      );
      expect(await screen.findByText("1.1")).toBeInTheDocument();
      expect(check.mock.calls).toEqual([["GET"]]);
    });

    it("shows a newer release without offering to install an index-only update", async () => {
      const { check } = mockUpdates(true, false);
      const { UpdatePanelContent } = await import("../appSettingsPanels");
      render(
        <QueryClientProvider client={makeTestQueryClient()}>
          <UpdatePanelContent />
        </QueryClientProvider>,
      );
      expect(
        await screen.findByText("No desktop update package is available."),
      ).toBeInTheDocument();
      expect(
        screen.queryByRole("button", { name: "Update & Restart" }),
      ).not.toBeInTheDocument();
      expect(check.mock.calls).toEqual([["GET"]]);
    });

    it("keeps tracking an active update after the settings panel closes", async () => {
      const { readStatus } = mockUpdates(true);
      const { UpdateBadgeHeaderWrapper, UpdatePanelContent } =
        await import("../appSettingsPanels");
      const client = makeTestQueryClient();
      const renderContent = (showPanel: boolean) => (
        <QueryClientProvider client={client}>
          <UpdateBadgeHeaderWrapper />
          {showPanel && <UpdatePanelContent />}
        </QueryClientProvider>
      );
      const { rerender } = render(renderContent(true));
      await userEvent.click(
        await screen.findByRole("button", { name: "Update & Restart" }),
      );
      expect(
        await screen.findByText("Waiting for OCR jobs to finish"),
      ).toBeInTheDocument();

      rerender(renderContent(false));
      const reads = readStatus.mock.calls.length;
      await waitFor(
        () => expect(readStatus.mock.calls.length).toBeGreaterThan(reads),
        { timeout: 2000 },
      );
    });

    it("checks once across the header and panel and saves only the checkbox preference", async () => {
      const { check, save } = mockUpdates(true);
      const { UpdateBadgeHeaderWrapper, UpdatePanelContent } =
        await import("../appSettingsPanels");
      render(
        <QueryClientProvider client={makeTestQueryClient()}>
          <UpdateBadgeHeaderWrapper />
          <UpdatePanelContent />
        </QueryClientProvider>,
      );
      expect(await screen.findByText("1.1")).toBeInTheDocument();
      expect(check.mock.calls).toEqual([["GET"]]);

      const checkbox = screen.getByRole("checkbox", {
        name: "Automatically check for updates",
      });
      expect(checkbox).toBeChecked();
      await userEvent.click(checkbox);
      await waitFor(() => expect(checkbox).not.toBeChecked());
      expect(save).toHaveBeenCalledWith(
        JSON.stringify({ auto_check_updates: false }),
      );
      expect(check.mock.calls).toEqual([["GET"]]);

      await userEvent.click(
        screen.getByRole("button", { name: "Update & Restart" }),
      );
      expect(check.mock.calls).toEqual([
        ["GET"],
        ["POST", JSON.stringify({ version: "1.1" })],
      ]);
      expect(
        await screen.findByText("Waiting for OCR jobs to finish"),
      ).toBeInTheDocument();
    });
  });
});
