// Tests for HomePage layout matrix.
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useModelDownloadStatus } from "../../api/modelDownload";
import { HomePage } from "../HomePage";
import type { JobForm } from "../../statecharts/jobCreationTypes";

const mockSubmitForm: JobForm = {
  name: "scans",
  engine: "doctr",
  language: "en",
  straight_quotes: true,
  em_dash_to_double_hyphen: true,
  emit_illustration_placeholders: false,
  device: "auto",
  batch_pages: null,
  output: { mode: "managed" },
};

vi.mock("../../components/JobConfigInline", () => ({
  JobConfigInline: ({
    onCancel,
    onSubmitJob,
    submitError,
    submitting,
  }: {
    onCancel?: () => void;
    onSubmitJob?: (form: JobForm) => void;
    submitError?: string | null;
    submitting?: boolean;
  }) => (
    <div data-testid="job-config-inline">
      {submitError ? <p role="alert">{submitError}</p> : null}
      <button type="button" onClick={onCancel} data-testid="mock-cancel">
        Cancel
      </button>
      <button
        type="button"
        disabled={submitting}
        onClick={() => onSubmitJob?.(mockSubmitForm)}
      >
        Run OCR
      </button>
      <button
        type="button"
        disabled={submitting}
        onClick={() =>
          onSubmitJob?.({ ...mockSubmitForm, engine: "tesseract" })
        }
      >
        Run Tesseract
      </button>
    </div>
  ),
}));

function makeQueryClient() {
  return new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity } },
  });
}

function installFetch(cfg: {
  mode: "local" | "managed";
  is_containerized: boolean;
  recentProjects?: unknown[];
  prefsUnavailable?: boolean;
  uploadPromise?: Promise<unknown>;
  ocr_engines?: Array<Record<string, unknown>>;
  modelCache?: () => boolean;
  modelDownload?: (method?: string) => Response;
}) {
  globalThis.fetch = vi
    .fn()
    .mockImplementation((url: string, opts?: RequestInit) => {
      if (url === "/api/config") {
        return Promise.resolve({
          ok: true,
          json: async () => ({
            ...cfg,
            detected_device: "cpu",
            gpu_available: false,
          }),
        });
      }
      if (url === "/api/prefs") {
        if (cfg.prefsUnavailable)
          return Promise.reject(new Error("prefs unavailable"));
        return Promise.resolve({
          ok: true,
          json: async () => ({ recent_projects: cfg.recentProjects ?? [] }),
        });
      }
      if (url === "/api/uploads" && opts?.method === "POST") {
        if (cfg.uploadPromise) return cfg.uploadPromise;
        return Promise.resolve({
          ok: true,
          json: async () => ({ upload_id: "test-upload-123" }),
        });
      }
      if (url === "/api/models/cache?include_layout=true") {
        return Promise.resolve(
          Response.json({ cached: cfg.modelCache?.() ?? true }),
        );
      }
      if (url.startsWith("/api/models/download")) {
        return Promise.resolve(
          cfg.modelDownload?.(opts?.method) ??
            new Response(null, { status: 404 }),
        );
      }
      if (url === "/api/jobs" && opts?.method === "POST") {
        return Promise.resolve({
          ok: true,
          json: async () => ({ project_id: "job-123" }),
        });
      }
      return Promise.resolve({ ok: false, json: async () => ({}) });
    }) as unknown as typeof fetch;
}

function installConfigErrorThenSuccess() {
  let attempts = 0;
  globalThis.fetch = vi.fn().mockImplementation((url: string) => {
    if (url === "/api/config") {
      attempts += 1;
      if (attempts === 1) {
        return Promise.resolve({ ok: false, json: async () => ({}) });
      }
      return Promise.resolve({
        ok: true,
        json: async () => ({
          mode: "local",
          is_containerized: false,
          detected_device: "cpu",
          gpu_available: false,
        }),
      });
    }
    if (url === "/api/prefs") {
      return Promise.resolve({
        ok: true,
        json: async () => ({ recent_projects: [] }),
      });
    }
    return Promise.resolve({ ok: false, json: async () => ({}) });
  }) as unknown as typeof fetch;
}

function LocationCapture({
  onLocation,
}: {
  onLocation: (path: string) => void;
}) {
  const location = useLocation();
  onLocation(location.pathname);
  return null;
}

function HomeRoute() {
  return <HomePage modelDownload={useModelDownloadStatus(false)} />;
}

function renderTree(onLocation?: (path: string) => void) {
  const client = makeQueryClient();
  return (
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <Routes>
          <Route path="/" element={<HomeRoute />} />
          <Route
            path="/jobs/:id"
            element={<LocationCapture onLocation={onLocation ?? (() => {})} />}
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

it("local + containerized shows drop zone and path input", async () => {
  installFetch({ mode: "local", is_containerized: true });
  render(renderTree());
  expect(await screen.findByTestId("source-picker-drop")).toBeInTheDocument();
  expect(screen.getByTestId("source-picker-path-input")).toBeInTheDocument();
});

it("local + not containerized shows drop, file pick, and path together", async () => {
  installFetch({ mode: "local", is_containerized: false });
  render(renderTree());
  expect(await screen.findByTestId("source-picker-drop")).toBeInTheDocument();
  expect(screen.getByTestId("source-picker-file-pick")).toBeInTheDocument();
  expect(screen.getByTestId("source-picker-path-input")).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: /browse folder/i }),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: /choose file/i }),
  ).toBeInTheDocument();
  expect(screen.getByText(/or paste a path/i)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /^open$/i })).toBeInTheDocument();
  expect(screen.queryByText(/recent:/i)).toBeNull();
});

it("loads one preferences snapshot for the recent projects and source paths", async () => {
  installFetch({
    mode: "local",
    is_containerized: false,
    recentProjects: [
      {
        project_id: "job-1",
        name: "Belloc",
        source_path: "/Users/jess/scans/belloc",
      },
      {
        project_id: "job-2",
        name: "Fragment",
        source_path: "/Users/jess/scans/fragment.pdf",
      },
    ],
  });
  render(renderTree());

  expect(await screen.findByText(/recent:/i)).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "/Users/jess/scans/belloc" }),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "/Users/jess/scans/fragment.pdf" }),
  ).toBeInTheDocument();
  expect(
    await screen.findByRole("row", { name: "Open project Belloc" }),
  ).toBeInTheDocument();
  expect(
    vi
      .mocked(globalThis.fetch)
      .mock.calls.filter(([url]) => url === "/api/prefs"),
  ).toHaveLength(1);
  expect(screen.queryByText("belloc-survivals.zip")).toBeNull();
});

it("source picker hides recent paths when prefs has projects without source paths", async () => {
  installFetch({
    mode: "local",
    is_containerized: false,
    recentProjects: [
      {
        project_id: "job-1",
        name: "Belloc",
      },
    ],
  });
  render(renderTree());

  await screen.findByTestId("source-picker-drop");
  expect(screen.queryByText(/recent:/i)).toBeNull();
  expect(screen.queryByText("belloc-survivals.zip")).toBeNull();
});

it("keeps source selection available when the preferences request fails", async () => {
  installFetch({
    mode: "local",
    is_containerized: false,
    prefsUnavailable: true,
  });
  render(renderTree());

  expect(await screen.findByText("No recent projects")).toBeInTheDocument();
  expect(screen.getByTestId("source-picker-path-input")).toBeEnabled();
  expect(screen.queryByText(/recent:/i)).toBeNull();
});

it("handles incomplete recent projects without losing usable source paths", async () => {
  installFetch({
    mode: "local",
    is_containerized: false,
    recentProjects: [
      null,
      { project_id: "job-1", name: "Older job", status: "unknown status" },
      { source_path: " /tmp/old-scans " },
    ],
  });
  render(renderTree());

  expect(
    await screen.findByRole("button", { name: "/tmp/old-scans" }),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("row", { name: "Open project Older job" }),
  ).toBeInTheDocument();
  expect(screen.queryByText("unknown status")).toBeNull();
});

it("managed shows upload-only with no path affordances", async () => {
  installFetch({ mode: "managed", is_containerized: false });
  render(renderTree());
  expect(await screen.findByTestId("source-picker-drop")).toBeInTheDocument();
  expect(screen.queryByTestId("source-picker-path-input")).toBeNull();
  expect(screen.queryByText(/or paste a path/i)).toBeNull();
  expect(screen.queryByText(/recent:/i)).toBeNull();
});

// B-HOME-014 (Regression): a failed /api/config must surface an error message
// + retry affordance instead of hanging on "Loading..." forever.
it("shows an error state (not infinite loading) when /api/config fails", async () => {
  installConfigErrorThenSuccess();
  const user = userEvent.setup();
  render(renderTree());

  expect(await screen.findByTestId("home-config-error")).toBeInTheDocument();
  expect(screen.getByTestId("home-config-retry")).toBeInTheDocument();
  expect(screen.queryByText("Loading...")).toBeNull();

  await user.click(screen.getByTestId("home-config-retry"));
  expect(await screen.findByTestId("source-picker-drop")).toBeInTheDocument();
});

it("JobConfigInline is visible before a source is chosen", async () => {
  installFetch({ mode: "local", is_containerized: false });
  render(renderTree());
  await screen.findByTestId("source-picker-drop");
  expect(screen.getByTestId("job-config-inline")).toBeInTheDocument();
});

it("JobConfigInline stays visible after a path is chosen, and source clears on cancel", async () => {
  installFetch({ mode: "local", is_containerized: false });
  const user = userEvent.setup();
  render(renderTree());

  expect(await screen.findByTestId("job-config-inline")).toBeInTheDocument();
  const pathInput = await screen.findByTestId("source-picker-path-input");
  await user.type(pathInput, "/tmp/scans");
  await user.click(screen.getByRole("button", { name: /^open$/i }));

  expect(await screen.findByTestId("job-config-inline")).toBeInTheDocument();

  await user.click(screen.getByTestId("mock-cancel"));
  expect(screen.getByTestId("job-config-inline")).toBeInTheDocument();
  expect(screen.getByTestId("source-picker-drop")).toBeInTheDocument();
});

it("navigates to the submitted job when the machine submit succeeds", async () => {
  installFetch({ mode: "local", is_containerized: false });
  const user = userEvent.setup();
  const locations: string[] = [];
  render(renderTree((path) => locations.push(path)));

  const pathInput = await screen.findByTestId("source-picker-path-input");
  await user.type(pathInput, "/tmp/scans");
  await user.click(screen.getByRole("button", { name: /^open$/i }));
  await user.click(await screen.findByRole("button", { name: /run ocr/i }));

  await waitFor(() => {
    expect(locations).toContain("/jobs/job-123");
  });
});

it("local+containerized: choosing upload hides the path input", async () => {
  installFetch({ mode: "local", is_containerized: true });
  const user = userEvent.setup();
  render(renderTree());

  expect(await screen.findByTestId("source-picker-drop")).toBeInTheDocument();
  expect(screen.getByTestId("source-picker-path-input")).toBeInTheDocument();

  const file = new File(["fake"], "scan.png", { type: "image/png" });
  await user.upload(screen.getByTestId("source-picker-file-pick"), file);

  await screen.findByTestId("job-config-inline");
  expect(screen.queryByTestId("source-picker-path-input")).toBeNull();
});

it("local+containerized: pending upload hides the path input immediately", async () => {
  installFetch({
    mode: "local",
    is_containerized: true,
    uploadPromise: new Promise(() => {}),
  });
  const user = userEvent.setup();
  render(renderTree());

  expect(await screen.findByTestId("source-picker-drop")).toBeInTheDocument();
  expect(screen.getByTestId("source-picker-path-input")).toBeInTheDocument();

  const file = new File(["fake"], "scan.png", { type: "image/png" });
  await user.upload(screen.getByTestId("source-picker-file-pick"), file);

  expect(screen.queryByTestId("source-picker-path-input")).toBeNull();
});

it("local+containerized: choosing and clearing a path restores the upload drop zone", async () => {
  installFetch({ mode: "local", is_containerized: true });
  const user = userEvent.setup();
  render(renderTree());

  expect(await screen.findByTestId("source-picker-drop")).toBeInTheDocument();
  expect(screen.getByTestId("source-picker-path-input")).toBeInTheDocument();

  const pathInput = screen.getByTestId("source-picker-path-input");
  await user.type(pathInput, "/tmp/scans");
  await user.click(screen.getByRole("button", { name: /^open$/i }));

  await screen.findByTestId("job-config-inline");
  expect(screen.queryByTestId("source-picker-drop")).toBeNull();
  expect(screen.getByTestId("source-picker-path-input")).toBeInTheDocument();

  await user.click(screen.getByTestId("mock-cancel"));
  expect(await screen.findByTestId("source-picker-drop")).toBeInTheDocument();
  expect(screen.getByTestId("source-picker-path-input")).toBeInTheDocument();
});

it("local+containerized: clearing upload restores both source inputs", async () => {
  installFetch({ mode: "local", is_containerized: true });
  const user = userEvent.setup();
  render(renderTree());

  await screen.findByTestId("source-picker-drop");

  const file = new File(["fake"], "scan.png", { type: "image/png" });
  await user.upload(screen.getByTestId("source-picker-file-pick"), file);
  await screen.findByTestId("job-config-inline");
  expect(screen.getByText("scan.png")).toBeInTheDocument();

  expect(screen.queryByTestId("source-picker-path-input")).toBeNull();

  await user.click(screen.getByTestId("mock-cancel"));

  expect(await screen.findByTestId("source-picker-drop")).toBeInTheDocument();
  expect(screen.getByTestId("source-picker-path-input")).toBeInTheDocument();
  expect(screen.queryByText("scan.png")).toBeNull();
});

it("clearing an uploaded source deletes the staged upload", async () => {
  installFetch({ mode: "local", is_containerized: true });
  const user = userEvent.setup();
  render(renderTree());

  await screen.findByTestId("source-picker-drop");

  const file = new File(["fake"], "scan.png", { type: "image/png" });
  await user.upload(screen.getByTestId("source-picker-file-pick"), file);
  await screen.findByTestId("job-config-inline");

  await user.click(screen.getByTestId("mock-cancel"));

  await waitFor(() => {
    expect(globalThis.fetch).toHaveBeenCalledWith(
      "/api/uploads/test-upload-123",
      { method: "DELETE" },
    );
  });
});

// A cold Windows start took 52 s for /api/config (first torch import on the
// CPU). The page must say why it is waiting instead of a bare "Loading...".
it("explains a slow first start while /api/config is still loading", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  try {
    globalThis.fetch = vi
      .fn()
      .mockImplementation(
        () => new Promise<Response>(() => {}),
      ) as unknown as typeof fetch;
    render(renderTree());
    // Check synchronously: no wall-clock time passes before these asserts.
    expect(screen.getByText("Loading...")).toBeInTheDocument();
    expect(screen.queryByText(/first start/i)).toBeNull();
    await vi.advanceTimersByTimeAsync(5_000);
    expect(await screen.findByText(/first start/i)).toBeInTheDocument();
  } finally {
    vi.useRealTimers();
  }
});

// Windows without the VC++ runtime: torch cannot load, so DocTR cannot run.
// The home page must say so before the user picks files.
it("shows why DocTR cannot run when the server reports it unavailable", async () => {
  const reason =
    "PyTorch could not load its libraries. Install the Microsoft Visual C++ Redistributable (x64), then restart this app.";
  installFetch({
    mode: "local",
    is_containerized: false,
    ocr_engines: [
      { id: "doctr", label: "DocTR", available: false, reason },
      {
        id: "tesseract",
        label: "Tesseract",
        available: false,
        reason: "not installed",
      },
    ],
  });
  render(renderTree());
  const alert = await screen.findByTestId("home-engine-error");
  expect(alert).toHaveTextContent("Visual C++ Redistributable");
  expect(alert).toHaveTextContent("DocTR");
});

it("shows no engine alert when DocTR is available", async () => {
  installFetch({ mode: "local", is_containerized: false });
  render(renderTree());
  await screen.findByTestId("source-picker-drop");
  expect(screen.queryByTestId("home-engine-error")).toBeNull();
});

async function submitFixture(): Promise<void> {
  const user = userEvent.setup();
  const path = await screen.findByTestId("source-picker-path-input");
  await user.type(path, "/tmp/scans");
  await user.click(screen.getByRole("button", { name: /^open$/i }));
  await user.click(await screen.findByRole("button", { name: /run ocr/i }));
}

it("checks a warm DocTR cache only on submit and starts OCR immediately", async () => {
  const locations: string[] = [];
  installFetch({ mode: "local", is_containerized: false });
  render(renderTree((path) => locations.push(path)));
  await screen.findByTestId("source-picker-path-input");
  expect(globalThis.fetch).not.toHaveBeenCalledWith(
    "/api/models/cache?include_layout=true",
  );

  await submitFixture();

  await waitFor(() => expect(locations).toContain("/jobs/job-123"));
  expect(globalThis.fetch).toHaveBeenCalledWith(
    "/api/models/cache?include_layout=true",
  );
  expect(globalThis.fetch).not.toHaveBeenCalledWith(
    "/api/models/download?include_layout=true",
    {
      method: "POST",
    },
  );
});

it("keeps the pending OCR form while the tracked cold download runs", async () => {
  const locations: string[] = [];
  let downloadState = "running";
  installFetch({
    mode: "local",
    is_containerized: false,
    modelCache: () => downloadState === "succeeded",
    modelDownload: () =>
      Response.json({
        id: "model-download",
        name: "Download OCR models",
        state: downloadState,
        progress_message: "Downloading model weights",
        files: [],
      }),
  });
  render(renderTree((path) => locations.push(path)));

  await submitFixture();

  expect(
    await screen.findByText("Downloading model weights"),
  ).toBeInTheDocument();
  expect(globalThis.fetch).not.toHaveBeenCalledWith(
    "/api/jobs",
    expect.anything(),
  );
  downloadState = "succeeded";
  await waitFor(() => expect(locations).toContain("/jobs/job-123"));
});

it("returns to the pending OCR form when Back is selected during model download", async () => {
  installFetch({
    mode: "local",
    is_containerized: false,
    modelCache: () => false,
    modelDownload: () =>
      Response.json({
        id: "model-download",
        name: "Download OCR models",
        state: "running",
        progress_message: "Downloading model weights",
        files: [],
      }),
  });
  render(renderTree());

  await submitFixture();

  await userEvent.click(
    await screen.findByRole("button", { name: "Back to OCR setup" }),
  );

  expect(screen.getByRole("button", { name: "Run OCR" })).toBeInTheDocument();
});

it("blocks OCR after a failed model download and resumes after Retry succeeds", async () => {
  const locations: string[] = [];
  let attempts = 0;
  installFetch({
    mode: "local",
    is_containerized: false,
    modelCache: () => attempts > 1,
    modelDownload: (method) => {
      if (method === "POST") attempts += 1;
      return Response.json({
        id: "model-download",
        name: "Download OCR models",
        state: attempts > 1 ? "succeeded" : "failed",
        error: attempts > 1 ? null : "Could not reach Hugging Face.",
        files: [],
      });
    },
  });
  render(renderTree((path) => locations.push(path)));

  await submitFixture();

  expect(
    await screen.findByText("Could not reach Hugging Face."),
  ).toBeInTheDocument();
  expect(globalThis.fetch).not.toHaveBeenCalledWith(
    "/api/jobs",
    expect.anything(),
  );
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  await waitFor(() => expect(locations).toContain("/jobs/job-123"));
  expect(globalThis.fetch).toHaveBeenCalledWith(
    "/api/models/download?include_layout=true",
    expect.objectContaining({ method: "POST" }),
  );
  expect(attempts).toBe(2);
});

it("submits Tesseract without checking or downloading DocTR models", async () => {
  const locations: string[] = [];
  installFetch({
    mode: "local",
    is_containerized: false,
    modelCache: () => false,
    ocr_engines: [
      { id: "doctr", label: "DocTR", available: true, languages: ["en"] },
      {
        id: "tesseract",
        label: "Tesseract",
        available: true,
        languages: ["eng"],
      },
    ],
  });
  render(renderTree((path) => locations.push(path)));
  const user = userEvent.setup();
  await user.type(
    await screen.findByTestId("source-picker-path-input"),
    "/tmp/scans",
  );
  await user.click(screen.getByRole("button", { name: /^open$/i }));
  await user.click(
    await screen.findByRole("button", { name: "Run Tesseract" }),
  );

  await waitFor(() => expect(locations).toContain("/jobs/job-123"));
  expect(globalThis.fetch).not.toHaveBeenCalledWith(
    "/api/models/cache?include_layout=true",
  );
  expect(globalThis.fetch).toHaveBeenCalledWith(
    "/api/jobs",
    expect.objectContaining({
      body: expect.stringContaining('"engine":"tesseract"'),
    }),
  );
});
