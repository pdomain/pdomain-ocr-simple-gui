// Tests for ResultsPage — M4 task #230

import { describe, it, expect, vi, afterEach } from "vitest";
import {
  screen,
  waitFor,
  within,
  act,
  fireEvent,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Routes, Route, useParams } from "react-router-dom";
import ResultsPage from "../ResultsPage";
import { renderWithProviders, fixtures } from "../../test/test-utils";

// Mock pdomain-ui/primitives
vi.mock("@pdomain/pdomain-ui/primitives", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
    Progress: ({
      value,
      status,
      label,
    }: {
      value?: number;
      status?: string;
      label?: string;
    }) => (
      <div
        data-testid="progress-bar"
        data-value={value}
        data-status={status}
        aria-label={label ?? "progress"}
      />
    ),
    Chip: ({
      children,
      className,
    }: {
      children: React.ReactNode;
      className?: string;
    }) => (
      <span data-testid="status-chip" className={className}>
        {children}
      </span>
    ),
    Button: ({
      children,
      disabled,
      ...props
    }: {
      children: React.ReactNode;
      disabled?: boolean;
    }) => (
      <button disabled={disabled} {...props}>
        {children}
      </button>
    ),
  };
});

function PageDestination() {
  const { id, idx } = useParams();
  return (
    <div data-testid="page-view">
      {id}/{idx}
    </div>
  );
}

function renderResultsPage(
  projectId = "proj-abc",
  makeFetch?: () => ReturnType<typeof vi.fn>,
) {
  const mockFetch = makeFetch
    ? makeFetch()
    : vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => fixtures.jobStatus("succeeded"),
      });

  (globalThis as any).fetch = mockFetch;

  return {
    mockFetch,
    ...renderWithProviders(
      <Routes>
        <Route path="/jobs/:id" element={<ResultsPage />} />
        <Route path="/jobs/:id/pages/:idx" element={<PageDestination />} />
      </Routes>,
      { route: `/jobs/${projectId}` },
    ),
  };
}

describe("ResultsPage", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.clearAllMocks();
  });

  it("keeps the copy confirmation visible after copying the path again", async () => {
    userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, "writeText");
    renderResultsPage();
    const copy = await screen.findByRole("button", {
      name: "Copy output path",
    });
    vi.useFakeTimers();
    try {
      await act(async () => {
        fireEvent.click(copy);
      });
      expect(copy).toHaveTextContent("Copied!");
      act(() => vi.advanceTimersByTime(1000));
      await act(async () => {
        fireEvent.click(copy);
      });
      expect(writeText.mock.calls).toEqual([["/tmp/out"], ["/tmp/out"]]);
      act(() => vi.advanceTimersByTime(500));
      expect(copy).toHaveTextContent("Copied!");
      act(() => vi.advanceTimersByTime(1000));
      expect(copy).toHaveTextContent("Copy path");
    } finally {
      writeText.mockRestore();
    }
  });

  it("keeps the copy control usable when clipboard permission is denied", async () => {
    const user = userEvent.setup();
    const writeText = vi
      .spyOn(navigator.clipboard, "writeText")
      .mockRejectedValueOnce(
        new DOMException("Clipboard access denied", "NotAllowedError"),
      );
    try {
      renderResultsPage();
      const copy = await screen.findByRole("button", {
        name: "Copy output path",
      });
      await user.click(copy);
      expect(writeText).toHaveBeenCalledWith("/tmp/out");
      expect(copy).toHaveTextContent("Copy path");

      await user.click(copy);
      expect(copy).toHaveTextContent("Copied!");
    } finally {
      writeText.mockRestore();
    }
  });

  it("renders project name after load", async () => {
    renderResultsPage();
    await waitFor(() => {
      expect(screen.getByText("test-project")).toBeInTheDocument();
    });
  });

  it("shows progress bar while state is running", async () => {
    renderResultsPage("proj-abc", () =>
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => fixtures.jobStatus("running", { pagesDone: 1 }),
      }),
    );

    await waitFor(() => {
      expect(screen.getByTestId("progress-bar")).toBeInTheDocument();
    });
  });

  it("hides progress bar in done state", async () => {
    renderResultsPage();
    await waitFor(() => {
      expect(screen.getByText("test-project")).toBeInTheDocument();
    });
    expect(screen.queryByTestId("progress-bar")).not.toBeInTheDocument();
  });

  it("renders progress_message when backend sets it", async () => {
    const message =
      "Loading OCR engine — first run may download ~200 MB to C:\\Users\\example\\.cache\\huggingface\\hub";
    renderResultsPage("proj-abc", () =>
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () =>
          fixtures.jobStatus("running", {
            pagesDone: 0,
            progressMessage: message,
          }),
      }),
    );

    await waitFor(() => {
      expect(screen.getByTestId("job-progress-message")).toHaveTextContent(
        message,
      );
    });
  });

  it("hides progress_message row when missing/null", async () => {
    renderResultsPage("proj-abc", () =>
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => fixtures.jobStatus("running", { pagesDone: 0 }),
      }),
    );

    await waitFor(() => {
      expect(screen.getByTestId("progress-bar")).toBeInTheDocument();
    });
    expect(
      screen.queryByTestId("job-progress-message"),
    ).not.toBeInTheDocument();
  });

  it("polling stops when state is done", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: false });

    let callCount = 0;
    const mockFetch = vi.fn().mockImplementation(async () => {
      callCount++;
      return {
        ok: true,
        json: async () => fixtures.jobStatus("succeeded"),
      };
    });

    (globalThis as any).fetch = mockFetch;

    renderWithProviders(
      <Routes>
        <Route path="/jobs/:id" element={<ResultsPage />} />
      </Routes>,
      { route: "/jobs/proj-abc" },
    );

    // Let microtasks flush (fetch promise resolves)
    await act(async () => {
      await Promise.resolve();
    });

    const countAfterDone = callCount;
    expect(countAfterDone).toBeGreaterThan(0);

    // Advance fake timers — no more polls should fire
    await act(async () => {
      vi.advanceTimersByTime(5000);
      await Promise.resolve();
    });

    expect(callCount).toBe(countAfterDone);
  });

  it("polling continues when state is running", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: false });

    let callCount = 0;
    const mockFetch = vi.fn().mockImplementation(async () => {
      callCount++;
      return {
        ok: true,
        json: async () =>
          fixtures.jobStatus("running", { pagesDone: callCount, pageCount: 5 }),
      };
    });

    (globalThis as any).fetch = mockFetch;

    renderWithProviders(
      <Routes>
        <Route path="/jobs/:id" element={<ResultsPage />} />
      </Routes>,
      { route: "/jobs/proj-abc" },
    );

    // Initial fetch
    await act(async () => {
      await Promise.resolve();
    });

    const countAfterInit = callCount;
    expect(countAfterInit).toBeGreaterThan(0);

    // Advance 2 polling intervals and drain microtasks each time
    await act(async () => {
      vi.advanceTimersByTime(1000);
      await Promise.resolve();
    });

    await act(async () => {
      vi.advanceTimersByTime(1000);
      await Promise.resolve();
    });

    expect(callCount).toBeGreaterThan(countAfterInit);
  });

  it("renders page rows in done state", async () => {
    renderResultsPage();
    await waitFor(() => {
      expect(screen.getByText("page_001.png")).toBeInTheDocument();
      expect(screen.getByText("page_002.png")).toBeInTheDocument();
    });
  });

  it("page rows have data-testid='page-row' for Playwright targeting", async () => {
    renderResultsPage();
    await waitFor(() => {
      const rows = screen.getAllByTestId("page-row");
      expect(rows).toHaveLength(3);
    });
  });

  it("shows text preview", async () => {
    renderResultsPage();
    await waitFor(() => {
      expect(screen.getByText("Preview page 1")).toBeInTheDocument();
    });
  });

  it.each(["click", "Enter", "Space"])(
    "opens the selected page from a row with %s",
    async (action) => {
      const user = userEvent.setup();
      renderResultsPage();
      const row = await screen.findByRole("row", {
        name: "Open page page_002.png",
      });

      if (action === "click") {
        await user.click(row);
      } else {
        row.focus();
        expect(row).toHaveFocus();
        await user.keyboard(action === "Enter" ? "{Enter}" : " ");
      }

      expect(await screen.findByTestId("page-view")).toHaveTextContent(
        "proj-abc/1",
      );
    },
  );

  it("re-run all button sends POST /api/jobs/:id/rerun", async () => {
    const user = userEvent.setup();
    let rerunCalled = false;
    const mockFetch = vi
      .fn()
      .mockImplementation(async (url: string, opts?: RequestInit) => {
        if (url.includes("/rerun") && (!opts || opts.method === "POST")) {
          rerunCalled = true;
          return {
            ok: true,
            json: async () => ({ project_id: "proj-abc", state: "queued" }),
          };
        }
        return {
          ok: true,
          json: async () => fixtures.jobStatus("succeeded"),
        };
      });

    (globalThis as any).fetch = mockFetch;

    renderWithProviders(
      <Routes>
        <Route path="/jobs/:id" element={<ResultsPage />} />
      </Routes>,
      { route: "/jobs/proj-abc" },
    );

    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: /re.run all/i }),
      ).toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: /re.run all/i }));

    await waitFor(() => {
      expect(rerunCalled).toBe(true);
    });
  });

  it("restarts polling the same project after a successful rerun", async () => {
    const user = userEvent.setup();
    const statusUrls: string[] = [];
    const mockFetch = vi
      .fn()
      .mockImplementation(async (url: string, opts?: RequestInit) => {
        if (url.includes("/rerun") && opts?.method === "POST") {
          return {
            ok: true,
            json: async () => ({ project_id: "proj-abc", state: "queued" }),
          };
        }
        statusUrls.push(url);
        return {
          ok: true,
          json: async () => fixtures.jobStatus("succeeded"),
        };
      });

    (globalThis as any).fetch = mockFetch;

    renderWithProviders(
      <Routes>
        <Route path="/jobs/:id" element={<ResultsPage />} />
      </Routes>,
      { route: "/jobs/proj-abc" },
    );

    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: /re.run all/i }),
      ).toBeInTheDocument();
    });

    expect(statusUrls).toEqual(["/api/jobs/proj-abc"]);

    await user.click(screen.getByRole("button", { name: /re.run all/i }));

    await waitFor(() => {
      expect(statusUrls).toEqual(["/api/jobs/proj-abc", "/api/jobs/proj-abc"]);
    });
  });

  // A7.2: download button tests (updated for Task 9 two-button UI)
  it("shows download buttons when output_mode is managed and state is succeeded", async () => {
    renderResultsPage("proj-abc", () =>
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () =>
          fixtures.jobStatus("succeeded", { outputMode: "managed" }),
      }),
    );
    await waitFor(() => {
      expect(screen.getByTestId("download-text")).toBeInTheDocument();
    });
    expect(screen.getByTestId("download-text-json")).toBeInTheDocument();
  });

  it("hides download buttons when output_mode is next_to_source", async () => {
    renderResultsPage("proj-abc", () =>
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () =>
          fixtures.jobStatus("succeeded", { outputMode: "next_to_source" }),
      }),
    );
    await waitFor(() => {
      expect(screen.getByText("test-project")).toBeInTheDocument();
    });
    expect(screen.queryByTestId("download-text")).not.toBeInTheDocument();
    expect(screen.queryByTestId("download-text-json")).not.toBeInTheDocument();
  });

  // ---------------------------------------------------------------------------
  // Download buttons — explicit two-button UI (Task 9)
  // ---------------------------------------------------------------------------

  it("renders two explicit download buttons (no checkboxes) in managed mode", async () => {
    // Task 9: replace checkbox fieldset with two explicit download buttons.
    // No checkbox role should be present; two named buttons take their place.
    renderResultsPage("proj-abc", () =>
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () =>
          fixtures.jobStatus("succeeded", { outputMode: "managed" }),
      }),
    );
    await waitFor(() => {
      expect(screen.getByTestId("download-text")).toBeInTheDocument();
    });
    expect(screen.getByTestId("download-text-json")).toBeInTheDocument();
    // No checkboxes — the fieldset/include toggles are gone.
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    // Old single download button is gone.
    expect(
      screen.queryByTestId("download-results-button"),
    ).not.toBeInTheDocument();
  });

  it("download-text button assigns ?include=text URL", async () => {
    // Task 9: "Download (text)" drives include=text.
    const assignSpy = vi.fn();
    const original = window.location;
    Object.defineProperty(window, "location", {
      configurable: true,
      value: { ...original, assign: assignSpy },
    });
    try {
      renderResultsPage("proj-abc", () =>
        vi.fn().mockResolvedValue({
          ok: true,
          status: 200,
          json: async () =>
            fixtures.jobStatus("succeeded", { outputMode: "managed" }),
        }),
      );
      await waitFor(() => {
        expect(screen.getByTestId("download-text")).toBeInTheDocument();
      });
      const user = userEvent.setup();
      await user.click(screen.getByTestId("download-text"));
      expect(assignSpy).toHaveBeenCalledTimes(1);
      const url = assignSpy.mock.calls[0]?.[0] as string;
      expect(url).toContain("include=text");
      expect(url).not.toContain("json");
    } finally {
      Object.defineProperty(window, "location", {
        configurable: true,
        value: original,
      });
    }
  });

  it("download-text-json button assigns ?include=text,json URL", async () => {
    // Task 9: "Download (text + JSON)" drives include=text,json.
    const assignSpy = vi.fn();
    const original = window.location;
    Object.defineProperty(window, "location", {
      configurable: true,
      value: { ...original, assign: assignSpy },
    });
    try {
      renderResultsPage("proj-abc", () =>
        vi.fn().mockResolvedValue({
          ok: true,
          status: 200,
          json: async () =>
            fixtures.jobStatus("succeeded", { outputMode: "managed" }),
        }),
      );
      await waitFor(() => {
        expect(screen.getByTestId("download-text-json")).toBeInTheDocument();
      });
      const user = userEvent.setup();
      await user.click(screen.getByTestId("download-text-json"));
      expect(assignSpy).toHaveBeenCalledTimes(1);
      const url = assignSpy.mock.calls[0]?.[0] as string;
      expect(url).toContain("include=text%2Cjson");
    } finally {
      Object.defineProperty(window, "location", {
        configurable: true,
        value: original,
      });
    }
  });

  it("hides download buttons when state is not succeeded", async () => {
    renderResultsPage("proj-abc", () =>
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () =>
          fixtures.jobStatus("running", {
            pagesDone: 1,
            outputMode: "managed",
          }),
      }),
    );
    await waitFor(() => {
      expect(screen.getByTestId("progress-bar")).toBeInTheDocument();
    });
    expect(screen.queryByTestId("download-text")).not.toBeInTheDocument();
    expect(screen.queryByTestId("download-text-json")).not.toBeInTheDocument();
  });

  // ---------------------------------------------------------------------------
  // Bad-case tests (M4 strengthening)
  // ---------------------------------------------------------------------------

  it("shows error alert when job fetch fails (bad state)", async () => {
    renderResultsPage("proj-abc", () =>
      vi
        .fn()
        .mockResolvedValue({ ok: false, status: 500, json: async () => ({}) }),
    );
    await waitFor(() => {
      expect(screen.getByRole("alert")).toBeInTheDocument();
    });
    // Project name should not be rendered in error state
    expect(screen.queryByText("test-project")).not.toBeInTheDocument();
  });

  // ---------------------------------------------------------------------------
  // 404 not-found vs transient error vs loading — B-RESULTS-011/-012, testids
  // ---------------------------------------------------------------------------

  it("shows a distinct 'Job not found' block with a back-home link on 404", async () => {
    // B-RESULTS-011: a 404 must read "Job not found" (not the generic fetch
    // error) and offer a way back home — via the dedicated results-not-found id.
    renderResultsPage("proj-gone", () =>
      vi
        .fn()
        .mockResolvedValue({ ok: false, status: 404, json: async () => ({}) }),
    );
    await waitFor(() => {
      expect(screen.getByTestId("results-not-found")).toBeInTheDocument();
    });
    expect(screen.getByText(/job not found/i)).toBeInTheDocument();
    // A back-to-home affordance is present.
    expect(screen.getByTestId("results-back-home")).toBeInTheDocument();
    // It is NOT the generic fetch-error block.
    expect(screen.queryByTestId("results-error")).not.toBeInTheDocument();
  });

  it("shows the generic results-error block on a transient (5xx) error", async () => {
    // B-RESULTS-012: a transient error renders the results-error block (with a
    // retry indication) and is distinct from the 404 not-found block.
    renderResultsPage("proj-abc", () =>
      vi
        .fn()
        .mockResolvedValue({ ok: false, status: 503, json: async () => ({}) }),
    );
    await waitFor(() => {
      expect(screen.getByTestId("results-error")).toBeInTheDocument();
    });
    expect(screen.queryByTestId("results-not-found")).not.toBeInTheDocument();
  });

  it("uses the results-loading testid while the first poll is in flight", async () => {
    let resolveSlow!: (v: unknown) => void;
    renderResultsPage("proj-abc", () =>
      vi.fn().mockImplementation(
        () =>
          new Promise((resolve) => {
            resolveSlow = resolve;
          }),
      ),
    );
    expect(screen.getByTestId("results-loading")).toBeInTheDocument();
    resolveSlow({
      ok: true,
      status: 200,
      json: async () => fixtures.jobStatus("succeeded"),
    });
  });

  // ---------------------------------------------------------------------------
  // Failed-job UX — B-RESULTS-004
  // ---------------------------------------------------------------------------

  it("surfaces status.error text on a failed job", async () => {
    // B-RESULTS-004: a failed job previously rendered only a red pip with no
    // explanation. The error string must be visible.
    renderResultsPage("proj-abc", () =>
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          ...fixtures.jobStatus("failed", { pageCount: 0 }),
          error: "No supported image files found in source.",
        }),
      }),
    );
    await waitFor(() => {
      expect(
        screen.getByText(/No supported image files found/i),
      ).toBeInTheDocument();
    });
    // The failed-state error is shown via the job-error region.
    expect(screen.getByTestId("results-error")).toBeInTheDocument();
  });

  it("offers a re-run affordance on a failed job", async () => {
    // B-RESULTS-004: a failed job must offer a way to re-run (previously only
    // succeeded jobs had any rerun control).
    renderResultsPage("proj-abc", () =>
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          ...fixtures.jobStatus("failed", { pageCount: 0 }),
          error: "Pipeline crashed.",
        }),
      }),
    );
    await waitFor(() => {
      expect(screen.getByTestId("rerun-failed-button")).toBeInTheDocument();
    });
  });

  // ---------------------------------------------------------------------------
  // Rerun error surfacing — B-RESULTS-009
  // ---------------------------------------------------------------------------

  it("surfaces a rerun error when the rerun POST returns non-ok", async () => {
    // B-RESULTS-009: a non-ok rerun was previously swallowed silently.
    const user = userEvent.setup();
    const mockFetch = vi
      .fn()
      .mockImplementation(async (url: string, opts?: RequestInit) => {
        if (url.includes("/rerun") && opts?.method === "POST") {
          return { ok: false, status: 500, json: async () => ({}) };
        }
        return {
          ok: true,
          status: 200,
          json: async () => fixtures.jobStatus("succeeded"),
        };
      });
    (globalThis as any).fetch = mockFetch;

    renderWithProviders(
      <Routes>
        <Route path="/jobs/:id" element={<ResultsPage />} />
      </Routes>,
      { route: "/jobs/proj-abc" },
    );

    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: /re.run all/i }),
      ).toBeInTheDocument();
    });
    await user.click(screen.getByRole("button", { name: /re.run all/i }));

    await waitFor(() => {
      expect(screen.getByTestId("results-rerun-error")).toBeInTheDocument();
    });
    expect(screen.getByText(/re.run failed/i)).toBeInTheDocument();
    // The page did not crash — name still shows.
    expect(screen.getByText("test-project")).toBeInTheDocument();
  });

  it("shows no page rows when job has empty page list (succeeded but no pages)", async () => {
    renderResultsPage("proj-abc", () =>
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => fixtures.jobStatus("succeeded", { pageCount: 0 }),
      }),
    );
    await waitFor(() => {
      // Name renders — job loaded
      expect(screen.getByText("test-project")).toBeInTheDocument();
    });
    expect(screen.queryByTestId("page-row")).not.toBeInTheDocument();
  });

  it("shows em-dash when text_preview is empty string", async () => {
    renderResultsPage("proj-abc", () =>
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => ({
          ...fixtures.jobStatus("succeeded"),
          pages: [
            {
              page_idx: 0,
              page_name: "page_001.png",
              state: "succeeded",
              text_preview: "",
            },
          ],
        }),
      }),
    );
    await waitFor(() => {
      // The row should render with — for blank preview
      expect(screen.getByText("—")).toBeInTheDocument();
    });
  });

  it("page rows absent when job is loading (non-navigable state)", async () => {
    // Simulate a slow fetch — page rows must not appear while loading
    let resolveSlowFetch!: (v: unknown) => void;
    renderResultsPage("proj-abc", () =>
      vi.fn().mockImplementation(
        () =>
          new Promise((resolve) => {
            resolveSlowFetch = resolve;
          }),
      ),
    );
    // Before fetch resolves, no page-rows yet
    expect(screen.queryByTestId("page-row")).not.toBeInTheDocument();
    // Resolve with success so test teardown is clean
    resolveSlowFetch({
      ok: true,
      json: async () => fixtures.jobStatus("succeeded"),
    });
  });

  it("does not crash when rerun POST returns non-ok (error silently ignored)", async () => {
    const user = userEvent.setup();
    let rerunCalled = false;
    const mockFetch = vi
      .fn()
      .mockImplementation(async (url: string, opts?: RequestInit) => {
        if (url.includes("/rerun") && opts?.method === "POST") {
          rerunCalled = true;
          return { ok: false, json: async () => ({}) };
        }
        return {
          ok: true,
          json: async () => fixtures.jobStatus("succeeded"),
        };
      });

    (globalThis as any).fetch = mockFetch;

    renderWithProviders(
      <Routes>
        <Route path="/jobs/:id" element={<ResultsPage />} />
      </Routes>,
      { route: "/jobs/proj-abc" },
    );

    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: /re.run all/i }),
      ).toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: /re.run all/i }));

    await waitFor(() => {
      expect(rerunCalled).toBe(true);
    });
    // Page should still show project name — no crash
    expect(screen.getByText("test-project")).toBeInTheDocument();
  });

  it("project name still shows after re-fetch failure post-rerun", async () => {
    const user = userEvent.setup();
    let rerunDone = false;
    const mockFetch = vi
      .fn()
      .mockImplementation(async (url: string, opts?: RequestInit) => {
        if (url.includes("/rerun") && opts?.method === "POST") {
          rerunDone = true;
          return {
            ok: true,
            json: async () => ({ project_id: "proj-abc", state: "queued" }),
          };
        }
        // After rerun, simulate a fetch failure on the follow-up status poll
        if (rerunDone) {
          return { ok: false, json: async () => ({}) };
        }
        return {
          ok: true,
          json: async () => fixtures.jobStatus("succeeded"),
        };
      });

    (globalThis as any).fetch = mockFetch;

    renderWithProviders(
      <Routes>
        <Route path="/jobs/:id" element={<ResultsPage />} />
      </Routes>,
      { route: "/jobs/proj-abc" },
    );

    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: /re.run all/i }),
      ).toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: /re.run all/i }));

    // After re-fetch failure the error alert appears — no crash
    await waitFor(() => {
      expect(screen.getByRole("alert")).toBeInTheDocument();
    });
  });
});

describe("ResultsPage cancel", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("deletes a job of an old version only after its warning", async () => {
    const user = userEvent.setup();
    const { fetchMock, update } = renderWithCancel(() =>
      Promise.reject(new Error()),
    );
    update({ can_cancel: false, left_by_old_version: true });

    await user.click(await screen.findByTestId("delete-old-job-button"));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent(
      "This job was started by version 0.5.7 or earlier. If that version is still open, close it first. Deleting removes the job's text and edits.",
    );
    expect(within(dialog).getByText("Cancel")).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(screen.getByTestId("delete-old-job-button")).toHaveFocus();

    await user.click(screen.getByTestId("delete-old-job-button"));
    await user.click(await screen.findByTestId("delete-job-confirm"));
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/jobs/proj-abc?old_version_closed=true",
      expect.objectContaining({ method: "DELETE" }),
    );
    expect(await screen.findByText("home")).toBeInTheDocument();
  });

  function renderWithCancel(reply: () => Promise<unknown>) {
    let status = {
      ...fixtures.jobStatus("running"),
      can_cancel: true,
      cancel_requested: false,
      left_by_old_version: false,
    };
    const fetchMock = vi.fn((url: string, init?: RequestInit) =>
      init?.method === "POST" && url.endsWith("/cancel")
        ? reply()
        : Promise.resolve({ ok: true, status: 200, json: async () => status }),
    );
    vi.stubGlobal("fetch", fetchMock);
    renderWithProviders(
      <Routes>
        <Route path="/jobs/:id" element={<ResultsPage />} />
        <Route path="/" element={<p>home</p>} />
      </Routes>,
      { route: "/jobs/proj-abc" },
    );
    return {
      fetchMock,
      update: (change: Partial<typeof status>) => {
        status = { ...status, ...change };
      },
    };
  }

  it("cancels a running job from the keyboard and shows progress", async () => {
    const user = userEvent.setup();
    const { fetchMock, update } = renderWithCancel(() =>
      Promise.resolve({ ok: true, status: 202, json: async () => ({}) }),
    );
    const button = await screen.findByRole("button", { name: "Cancel job" });
    button.focus();
    await user.keyboard("{Enter}");

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/jobs/proj-abc/cancel",
      expect.objectContaining({ method: "POST" }),
    );
    const cancelling = await screen.findByText("Cancelling…");
    expect(cancelling).toHaveAttribute("aria-disabled", "true");
    expect(cancelling).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(
      fetchMock.mock.calls.filter(([url]) => url.endsWith("/cancel")),
    ).toHaveLength(1);
    expect(screen.getByTestId("job-cancel-status")).toHaveTextContent(
      "pages being read now",
    );

    update({ state: "cancelled", can_cancel: false });
    expect(
      await screen.findByTestId("rerun-failed-button", {}, { timeout: 3000 }),
    ).toBeEnabled();
    expect(screen.queryByTestId("cancel-job-button")).not.toBeInTheDocument();
    // The pressed button is gone, so the title has the keyboard focus.
    const title = screen.getByRole("heading", { name: "test-project" });
    expect(title).toHaveFocus();

    screen.getByTestId("rerun-failed-button").focus();
    await user.keyboard("{Enter}");
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/jobs/proj-abc/rerun",
        expect.objectContaining({ method: "POST" }),
      ),
    );
    expect(
      await screen.findByRole("heading", { name: "test-project" }),
    ).toHaveFocus();
  });

  it("explains a failed cancel and lets the user try again", async () => {
    const user = userEvent.setup();
    renderWithCancel(() => Promise.reject(new TypeError("Failed to fetch")));

    await user.click(await screen.findByRole("button", { name: "Cancel job" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Could not cancel the job. The app did not answer.",
    );
    expect(screen.getByRole("button", { name: "Cancel job" })).toBeEnabled();
  });

  it("still shows cancelling after the page is opened again", async () => {
    const { update } = renderWithCancel(() => Promise.reject(new Error()));
    update({ cancel_requested: true });
    expect(await screen.findByText("Cancelling…")).toHaveAttribute(
      "aria-disabled",
      "true",
    );
  });

  it("offers no cancel for a job that this copy does not run", async () => {
    const { update } = renderWithCancel(() => Promise.reject(new Error()));
    update({ can_cancel: false });
    expect(await screen.findByTestId("progress-bar")).toBeInTheDocument();
    expect(screen.queryByTestId("delete-old-job-button")).toBeNull();
    expect(screen.queryByTestId("cancel-job-button")).not.toBeInTheDocument();
  });
});
