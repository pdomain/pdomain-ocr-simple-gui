// Tests for PageViewPage — merged from co-located spec (13 cases) + word-overlay spec (5 cases)

import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import React from "react";
import {
  fireEvent,
  screen,
  waitFor,
  act,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Routes, Route } from "react-router-dom";
import { ConfigProvider } from "../../runtime/ConfigContext";
import { renderWithProviders } from "../../test/test-utils";

const initialFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = initialFetch;
});

// ---------------------------------------------------------------------------
// Mocks shared across all cases
// ---------------------------------------------------------------------------

// Mock sonner — toast calls don't render to jsdom DOM; assert calls instead.
const mockToastSuccess = vi.fn();
const mockToastError = vi.fn();
vi.mock("sonner", () => ({
  toast: {
    success: (...args: unknown[]) => mockToastSuccess(...args),
    error: (...args: unknown[]) => mockToastError(...args),
  },
}));

// Mock @pdomain/pdomain-ui/stages/PageWorkbench — ArtifactViewer uses Konva
// which requires a native 'canvas' module not available in jsdom.
// The shim accepts wordBboxes so word-overlay tests can assert data-word-count,
// and also accepts imageSrc so existing selector tests pass.
vi.mock("@pdomain/pdomain-ui/stages/PageWorkbench", () => ({
  ArtifactViewer: ({
    imageSrc,
    wordBboxes,
  }: {
    imageSrc?: string;
    wordBboxes?: unknown[];
    [k: string]: unknown;
  }) => (
    <div
      data-canvas-src={imageSrc}
      data-testid="artifact-viewer-mock"
      data-word-count={String((wordBboxes ?? []).length)}
    />
  ),
}));

// Mock @pdomain/pdomain-ui/canvas — PageImageCanvas tracks word count.
vi.mock("@pdomain/pdomain-ui/canvas", () => ({
  PageImageCanvas: ({
    src,
    words,
  }: {
    src?: string;
    words?: unknown[];
    [k: string]: unknown;
  }) => (
    <div
      data-testid="page-image-canvas"
      data-canvas-src={src}
      data-word-count={String((words ?? []).length)}
    />
  ),
}));

// Mock hooks — prevents dual-React issue from pdomain-ui's own node_modules.
const shortcutBindings = vi.hoisted(() => ({
  current: [] as {
    keys: string;
    handler: () => void;
    when?: () => boolean;
  }[],
}));

vi.mock("@pdomain/pdomain-ui/hooks", () => ({
  useShortcuts: (bindings: typeof shortcutBindings.current) => {
    shortcutBindings.current = bindings;
  },
  formatShortcut: (keys: string) => [keys],
}));

// Mock PageViewerWithZoom — avoids Konva/ResizeObserver in jsdom.
// Provides interactive zoom buttons used by both zoom tests and page-nav tests.
vi.mock("../components/PageViewerWithZoom", () => ({
  PageViewerWithZoom: React.forwardRef(function PageViewerWithZoomMock(
    {
      children,
      pageWidth,
      pageHeight,
    }: {
      children?: React.ReactNode;
      pageWidth: number;
      pageHeight: number;
    },
    _ref: React.Ref<unknown>,
  ) {
    const [zoom, setZoom] = React.useState(1.0);
    const [autoFit, setAutoFit] = React.useState(true);
    return (
      <div
        data-testid="page-zoom-viewport"
        data-zoom={zoom.toFixed(4)}
        data-auto-fit={String(autoFit)}
        style={{ width: pageWidth, height: pageHeight }}
      >
        <button
          data-testid="page-zoom-in"
          onClick={() => {
            setAutoFit(false);
            setZoom((z) => z + 0.1);
          }}
        >
          +
        </button>
        <button
          data-testid="page-zoom-out"
          onClick={() => {
            setAutoFit(false);
            setZoom((z) => Math.max(0.1, z - 0.1));
          }}
        >
          -
        </button>
        <button
          data-testid="page-zoom-fit"
          onClick={() => {
            setAutoFit(true);
          }}
        >
          Fit
        </button>
        <button
          data-testid="page-zoom-100"
          onClick={() => {
            setAutoFit(false);
            setZoom(1.0);
          }}
        >
          100%
        </button>
        {children}
      </div>
    );
  }),
}));

// Mock @pdomain/pdomain-ui/primitives
vi.mock("@pdomain/pdomain-ui/primitives", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
    Button: ({
      children,
      onClick,
      disabled,
      ...rest
    }: {
      children: React.ReactNode;
      onClick?: () => void;
      disabled?: boolean;
    }) => (
      <button onClick={onClick} disabled={disabled} {...rest}>
        {children}
      </button>
    ),
    // Tooltip shims — pass-through; testid/aria-label land on inner button.
    Tooltip: ({ children }: { children: React.ReactNode }) => <>{children}</>,
    TooltipTrigger: ({
      children,
    }: {
      children: React.ReactNode;
      asChild?: boolean;
    }) => <>{children}</>,
    TooltipContent: ({ children }: { children: React.ReactNode }) => (
      <div>{children}</div>
    ),
    TooltipProvider: ({ children }: { children: React.ReactNode }) => (
      <>{children}</>
    ),
    KeyCap: ({ keys }: { keys: string | string[] }) => (
      <span>{Array.isArray(keys) ? keys.join("+") : keys}</span>
    ),
    ShortcutsCheatsheet: () => null,
    StageToolbar: ({
      leftSlot,
      ...rest
    }: {
      leftSlot?: React.ReactNode;
      [k: string]: unknown;
    }) => <div {...rest}>{leftSlot}</div>,
    // Minimal DropdownMenu shim: renders trigger + items inline
    DropdownMenu: ({ children }: { children: React.ReactNode }) => (
      <div>{children}</div>
    ),
    DropdownMenuTrigger: ({
      children,
    }: {
      children: React.ReactNode;
      asChild?: boolean;
    }) => <>{children}</>,
    DropdownMenuContent: ({ children }: { children: React.ReactNode }) => (
      <div data-testid="dropdown-content">{children}</div>
    ),
    DropdownMenuItem: ({
      children,
      onSelect,
    }: {
      children: React.ReactNode;
      onSelect?: () => void;
    }) => (
      <button role="menuitem" onClick={onSelect}>
        {children}
      </button>
    ),
    PageSplitView: ({
      toolbar,
      canvas,
      editor,
    }: {
      toolbar?: React.ReactNode;
      canvas?: React.ReactNode;
      editor?: React.ReactNode;
    }) => (
      <div data-testid="page-split-view">
        {toolbar}
        {canvas}
        {editor}
      </div>
    ),
  };
});

// Import after vi.mock so mocks are in place
import PageViewPage from "../PageViewPage";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

interface PageData {
  page_idx: number;
  page_name: string;
  state: string;
  text: string;
  width: number;
  height: number;
}

function makePageData(idx = 0, text = "Sample OCR text"): PageData {
  return {
    page_idx: idx,
    page_name: `page_00${idx + 1}.png`,
    state: "done",
    text,
    width: 800,
    height: 1200,
  };
}

function makeJobStatus(pageCount = 3, state = "done") {
  return {
    project_id: "proj-abc",
    name: "test-project",
    state,
    pages_done: pageCount,
    page_count: pageCount,
    pages: Array.from({ length: pageCount }, (_, i) => ({
      page_idx: i,
      page_name: `page_00${i + 1}.png`,
      state: "done",
      text_preview: "preview",
    })),
  };
}

function renderPageView(
  projectId = "proj-abc",
  pageIdx = 0,
  {
    tesseractAvailable = true,
    rerun,
  }: { tesseractAvailable?: boolean; rerun?: () => Promise<Response> } = {},
) {
  const mockFetch = vi
    .fn()
    .mockImplementation((url: string, opts?: RequestInit) => {
      if (url.includes("/api/config")) {
        return Promise.resolve({
          ok: true,
          json: async () => ({
            mode: "local",
            is_containerized: false,
            detected_device: "cpu",
            gpu_available: false,
            ocr_engines: [
              { id: "doctr", label: "DocTR", available: true, reason: null },
              {
                id: "tesseract",
                label: "Tesseract",
                available: tesseractAvailable,
                reason: tesseractAvailable
                  ? null
                  : "Tesseract language data is unavailable.",
              },
            ],
          }),
        });
      }
      if (url.includes("/api/jobs/") && !url.includes("/pages/")) {
        return Promise.resolve({
          ok: true,
          json: async () => makeJobStatus(3),
        });
      }
      if (
        url.includes("/api/pages/") &&
        !url.endsWith("/image") &&
        !url.endsWith("/words") &&
        (!opts || !opts.method || opts.method === "GET")
      ) {
        const idxMatch = url.match(/\/pages\/[^/]+\/(\d+)$/);
        const idx = idxMatch ? parseInt(idxMatch[1], 10) : pageIdx;
        return Promise.resolve({
          ok: true,
          json: async () => makePageData(idx, `OCR text for page ${idx}`),
        });
      }
      if (url.endsWith("/words")) {
        return Promise.resolve({
          ok: true,
          json: async () => ({ words: [] }),
        });
      }
      if (
        url.includes("/api/pages/") &&
        url.endsWith("/text") &&
        opts?.method === "PUT"
      ) {
        return Promise.resolve({
          ok: true,
          json: async () => ({ ok: true }),
        });
      }
      if (
        url.includes("/api/pages/") &&
        url.endsWith("/rerun") &&
        opts?.method === "POST"
      ) {
        if (rerun) return rerun();
        return Promise.resolve({
          ok: true,
          json: async () => ({ page_idx: pageIdx, state: "succeeded" }),
        });
      }
      return Promise.resolve({ ok: false, json: async () => ({}) });
    });

  (globalThis as any).fetch = mockFetch;

  return {
    mockFetch,
    ...renderWithRoute(projectId, pageIdx),
  };
}

/** Stub fetch for word-overlay tests — returns given words on /words endpoint. */
function stubFetchWithWords(words: unknown[] = []) {
  globalThis.fetch = (async (url: string) => {
    if ((url as string).endsWith("/words")) {
      return { ok: true, json: async () => ({ words }) };
    }
    return {
      ok: true,
      json: async () => ({
        page_idx: 0,
        page_name: "page-001.png",
        state: "succeeded",
        text: "",
        width: 800,
        height: 1200,
        project_id: "job-1",
        name: "Test",
        page_count: 1,
      }),
    };
  }) as unknown as typeof fetch;
}

function renderWithRoute(jobId: string, idx: number) {
  return renderWithProviders(
    <ConfigProvider>
      <Routes>
        <Route path="/jobs/:id/pages/:idx" element={<PageViewPage />} />
      </Routes>
    </ConfigProvider>,
    { route: `/jobs/${jobId}/pages/${idx}` },
  );
}

// ---------------------------------------------------------------------------
// Test suites
// ---------------------------------------------------------------------------

describe("PageViewPage", () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  it("renders canvas with correct image src", async () => {
    renderPageView("proj-abc", 0);
    await waitFor(() => {
      const wrapper = screen.getByTestId("page-image-canvas");
      expect(wrapper).toBeInTheDocument();
      // data-canvas-src may be on the element or a child — check both paths
      const directSrc = wrapper.getAttribute("data-canvas-src");
      const innerEl = wrapper.querySelector("[data-canvas-src]");
      const canvasSrc = directSrc ?? innerEl?.getAttribute("data-canvas-src");
      expect(canvasSrc).toBe("/api/pages/proj-abc/0/image");
    });
  });

  it("renders textarea with page OCR text", async () => {
    renderPageView("proj-abc", 0);
    await waitFor(() => {
      const textarea = screen.getByRole("textbox") as HTMLTextAreaElement;
      expect(textarea.value).toBe("OCR text for page 0");
    });
  });

  it("save button calls PUT /api/pages/:id/:idx/text", async () => {
    const user = userEvent.setup();
    const { mockFetch } = renderPageView("proj-abc", 0);

    await waitFor(() => {
      expect(screen.getByRole("textbox")).toBeInTheDocument();
    });

    // Edit the textarea
    const textarea = screen.getByRole("textbox");
    await user.clear(textarea);
    await user.type(textarea, "Edited text");

    // Click Save
    const saveBtn = screen.getByRole("button", { name: /save/i });
    await user.click(saveBtn);

    await waitFor(() => {
      const putCalls = mockFetch.mock.calls.filter(
        ([url, opts]: [string, RequestInit | undefined]) =>
          url.includes("/api/pages/") &&
          url.endsWith("/text") &&
          opts?.method === "PUT",
      );
      expect(putCalls).toHaveLength(1);
      const body = JSON.parse(putCalls[0][1].body as string) as {
        text: string;
      };
      expect(body.text).toBe("Edited text");
    });
  });

  it("shows success toast after save", async () => {
    const user = userEvent.setup();
    renderPageView("proj-abc", 0);

    await waitFor(() => {
      expect(screen.getByRole("textbox")).toBeInTheDocument();
    });

    const saveBtn = screen.getByRole("button", { name: /save/i });
    await user.click(saveBtn);

    await waitFor(() => {
      expect(mockToastSuccess).toHaveBeenCalledWith("Saved");
    });
  });

  it("prev button is disabled on first page", async () => {
    renderPageView("proj-abc", 0);
    await waitFor(() => {
      const prevBtn = screen.getByRole("button", { name: /prev/i });
      expect(prevBtn).toBeDisabled();
    });
  });

  it("next button navigates to next page", async () => {
    const user = userEvent.setup();
    renderPageView("proj-abc", 0);

    await waitFor(() => {
      const nextBtn = screen.getByRole("button", { name: /next/i });
      expect(nextBtn).not.toBeDisabled();
    });

    const nextBtn = screen.getByRole("button", { name: /next/i });
    await user.click(nextBtn);

    await waitFor(() => {
      const wrapper = screen.getByTestId("page-image-canvas");
      const directSrc = wrapper.getAttribute("data-canvas-src");
      const innerEl = wrapper.querySelector("[data-canvas-src]");
      const canvasSrc = directSrc ?? innerEl?.getAttribute("data-canvas-src");
      expect(canvasSrc).toBe("/api/pages/proj-abc/1/image");
    });
  });

  it("next button is disabled on last page", async () => {
    renderPageView("proj-abc", 2); // last page of 3 (0-indexed: 0,1,2)
    await waitFor(() => {
      const nextBtn = screen.getByRole("button", { name: /next/i });
      expect(nextBtn).toBeDisabled();
    });
  });

  it("re-run page trigger button is rendered", async () => {
    renderPageView("proj-abc", 0);
    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: /re-run with doctr/i }),
      ).toBeInTheDocument();
    });
  });

  it("DocTR menu item calls POST /api/pages/:id/:idx/rerun with engine doctr", async () => {
    const user = userEvent.setup();
    const { mockFetch } = renderPageView("proj-abc", 0);

    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: /re-run with doctr/i }),
      ).toBeInTheDocument();
    });

    // Click the DocTR menu item (rendered inline by our DropdownMenuItem shim)
    const doctrItem = screen.getByRole("button", {
      name: /re-run with doctr/i,
    });
    await user.click(doctrItem);

    await waitFor(() => {
      const rerunCalls = mockFetch.mock.calls.filter(
        ([url, opts]: [string, RequestInit | undefined]) =>
          url.includes("/api/pages/") &&
          url.endsWith("/rerun") &&
          opts?.method === "POST",
      );
      expect(rerunCalls).toHaveLength(1);
      const body = JSON.parse(rerunCalls[0][1].body as string) as {
        engine: string;
      };
      expect(body.engine).toBe("doctr");
    });
  });

  it("keeps page navigation separate from the editor action toolbar", async () => {
    renderPageView("proj-abc", 0);
    expect(await screen.findByText("page_001.png (1 / 3)")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Prev page" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Next page" })).toBeEnabled();

    const actions = within(screen.getByTestId("page-editor-toolbar"));
    expect(
      actions
        .getAllByRole("button")
        .map((button) => button.getAttribute("aria-label")),
    ).toEqual([
      "Save edits",
      "Re-run with DocTR",
      "Re-run with Tesseract",
      "Download text",
      "Download text + JSON",
    ]);
  });

  it("Tesseract menu item calls POST with engine tesseract", async () => {
    const user = userEvent.setup();
    const { mockFetch } = renderPageView("proj-abc", 0);

    await waitFor(() => {
      // Tesseract re-run is now a plain button in the editor toolbar.
    });

    const tessItem = screen.getByRole("button", {
      name: /re-run with tesseract/i,
    });
    await user.click(tessItem);

    await waitFor(() => {
      const rerunCalls = mockFetch.mock.calls.filter(
        ([url, opts]: [string, RequestInit | undefined]) =>
          url.includes("/api/pages/") &&
          url.endsWith("/rerun") &&
          opts?.method === "POST",
      );
      expect(rerunCalls).toHaveLength(1);
      const body = JSON.parse(rerunCalls[0][1].body as string) as {
        engine: string;
      };
      expect(body.engine).toBe("tesseract");
    });
  });

  it("hides Tesseract rerun when Tesseract is unavailable", async () => {
    renderPageView("proj-abc", 0, { tesseractAvailable: false });

    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: /re-run with doctr/i }),
      ).toBeInTheDocument();
    });
    expect(
      screen.queryByRole("button", { name: /re-run with tesseract/i }),
    ).toBeNull();
  });

  describe("re-run shortcuts", () => {
    function shortcut(keys: string) {
      const binding = shortcutBindings.current.find((b) => b.keys === keys);
      if (binding === undefined) throw new Error(`no binding for ${keys}`);
      return binding;
    }

    // Same order as pdomain-ui's useShortcuts: a false `when` skips the handler.
    async function press(keys: string) {
      const binding = shortcut(keys);
      await act(async () => {
        if (binding.when === undefined || binding.when()) binding.handler();
        await Promise.resolve();
      });
    }

    function rerunEngines(mockFetch: ReturnType<typeof vi.fn>): string[] {
      return mockFetch.mock.calls
        .filter(
          ([url, opts]: [string, RequestInit | undefined]) =>
            url.includes("/api/pages/") &&
            url.endsWith("/rerun") &&
            opts?.method === "POST",
        )
        .map(
          ([, opts]: [string, RequestInit]) =>
            (JSON.parse(opts.body as string) as { engine: string }).engine,
        );
    }

    async function waitForPageReady(mockFetch: ReturnType<typeof vi.fn>) {
      await waitFor(() => {
        expect(shortcut("mod+s").when?.()).toBe(true);
        expect(
          mockFetch.mock.calls.some(([url]: [string]) =>
            url.includes("/api/config"),
          ),
        ).toBe(true);
      });
    }

    it("Ctrl+R re-runs DocTR when Tesseract is unavailable", async () => {
      const { mockFetch } = renderPageView("proj-abc", 0, {
        tesseractAvailable: false,
      });
      await waitForPageReady(mockFetch);

      await press("mod+r");

      await waitFor(() => {
        expect(rerunEngines(mockFetch)).toEqual(["doctr"]);
      });
    });

    it("Ctrl+Shift+R does nothing when Tesseract is unavailable", async () => {
      const { mockFetch } = renderPageView("proj-abc", 0, {
        tesseractAvailable: false,
      });
      await waitForPageReady(mockFetch);

      await press("mod+shift+r");

      expect(rerunEngines(mockFetch)).toEqual([]);
    });

    it("Ctrl+Shift+R re-runs Tesseract when Tesseract is available", async () => {
      const { mockFetch } = renderPageView("proj-abc", 0);
      await waitForPageReady(mockFetch);
      await screen.findByRole("button", { name: /re-run with tesseract/i });

      await press("mod+shift+r");

      await waitFor(() => {
        expect(rerunEngines(mockFetch)).toEqual(["tesseract"]);
      });
    });
  });

  it("refreshes text and word boxes when a rerun succeeds", async () => {
    const user = userEvent.setup();

    let rerunCalled = false;
    const newWord = {
      text: "New",
      bbox: { x: 0, y: 0, w: 0.1, h: 0.08 },
      confidence: 0.9,
    };
    const mockFetch = vi
      .fn()
      .mockImplementation((url: string, opts?: RequestInit) => {
        if (url.includes("/api/jobs/") && !url.includes("/pages/")) {
          return Promise.resolve({
            ok: true,
            json: async () => makeJobStatus(3),
          });
        }
        if (
          url.includes("/api/pages/") &&
          url.endsWith("/rerun") &&
          opts?.method === "POST"
        ) {
          rerunCalled = true;
          return Promise.resolve({
            ok: true,
            json: async () => ({ page_idx: 0, state: "succeeded" }),
          });
        }
        if (url.endsWith("/words")) {
          return Promise.resolve({
            ok: true,
            json: async () => ({ words: rerunCalled ? [newWord] : [] }),
          });
        }
        if (
          url.includes("/api/pages/") &&
          !url.endsWith("/image") &&
          (!opts || !opts.method || opts.method === "GET")
        ) {
          const text = rerunCalled ? "new rerun text" : "OCR text for page 0";
          return Promise.resolve({
            ok: true,
            json: async () => makePageData(0, text),
          });
        }
        return Promise.resolve({ ok: false, json: async () => ({}) });
      });

    (globalThis as any).fetch = mockFetch;

    renderWithRoute("proj-abc", 0);

    await waitFor(() => {
      const textarea = screen.getByRole("textbox") as HTMLTextAreaElement;
      expect(textarea.value).toBe("OCR text for page 0");
    });

    const doctrItem = screen.getByRole("button", {
      name: /re-run with doctr/i,
    });
    await user.click(doctrItem);

    await waitFor(() => {
      const textarea = screen.getByRole("textbox") as HTMLTextAreaElement;
      expect(textarea.value).toBe("new rerun text");
      expect(screen.getByTestId("page-image-canvas")).toHaveAttribute(
        "data-word-count",
        "1",
      );
      expect(mockToastSuccess).toHaveBeenCalledWith("Re-run complete");
    });
  });

  const check =
    "This edit may belong to an earlier scan. Check it against the picture.";
  const button = "This text matches the scan";
  const loaded = "a".repeat(64);
  const replaced = "b".repeat(64);

  /** A server that records scans and flags edits as the real one does. */
  function stubReplacedScan({ fromEarlierVersion = false } = {}) {
    const server = {
      onDisk: replaced,
      recorded: null as string | null,
      unchecked: fromEarlierVersion,
      text: "old text",
      saved: [] as unknown[],
      fail: false,
      hold: null as Promise<void> | null,
    };
    if (fromEarlierVersion) server.onDisk = loaded;
    (globalThis as any).fetch = vi
      .fn()
      .mockImplementation(async (url: string, opts?: RequestInit) => {
        if (url.endsWith("/text")) {
          const body = JSON.parse(String(opts?.body)) as {
            text: string;
            scan_sha256?: string;
            confirm?: boolean;
          };
          server.saved.push(body);
          server.text = body.text;
          server.recorded = body.scan_sha256 ?? server.recorded;
          if (body.confirm) server.unchecked = false;
          return Response.json({ status: "saved" });
        }
        if (url.endsWith("/words")) return Response.json({ words: [] });
        if (url.includes("/api/jobs/")) {
          return Response.json(makeJobStatus(3));
        }
        const first = server.saved.length === 0;
        if (!first) await server.hold;
        if (!first && server.fail) return Response.json({}, { status: 500 });
        return Response.json({
          ...makePageData(0, server.text),
          // The first load happened before the scan was replaced.
          scan_sha256: first ? loaded : server.onDisk,
          unverified_edit:
            server.unchecked ||
            (server.recorded !== null && server.recorded !== server.onDisk),
        });
      });
    return server;
  }

  async function openPage() {
    renderWithRoute("proj-abc", 0);
    const text = screen.getByRole("textbox", { name: "OCR text" });
    await waitFor(() => expect(text).toHaveValue("old text"));
    return text;
  }

  function shownImage(): Element {
    const canvas = screen.getByTestId("page-image-canvas");
    return canvas.querySelector("[data-canvas-src]") ?? canvas;
  }

  /** jsdom loads no images, so the event is sent by hand. */
  function loadPicture(event: "load" | "error" = "load") {
    fireEvent[event](screen.getByTestId("page-check-picture"));
  }

  async function pressSave(server: { saved: unknown[] }) {
    const before = server.saved.length;
    await act(async () => {
      shortcutBindings.current.find((b) => b.keys === "mod+s")?.handler();
    });
    await waitFor(() => expect(server.saved).toHaveLength(before + 1));
  }

  it("confirms a save against a replaced scan only with the button", async () => {
    const user = userEvent.setup();
    const server = stubReplacedScan();
    const text = await openPage();
    await user.type(text, "!");
    await pressSave(server);
    expect(await screen.findByText(check)).toBeInTheDocument();
    await waitFor(() =>
      expect(shownImage()).toHaveAttribute(
        "data-canvas-src",
        `/api/pages/proj-abc/0/image?scan=${replaced}`,
      ),
    );
    const confirm = screen.getByRole("button", { name: button });
    expect(confirm).not.toHaveFocus();
    expect(confirm).toHaveAccessibleDescription(check);

    await pressSave(server);
    expect(screen.getByText(check)).toBeInTheDocument();
    loadPicture();
    await waitFor(() => expect(confirm).toBeEnabled());
    confirm.focus();
    await user.keyboard("{Enter}");

    await waitFor(() =>
      expect(screen.queryByText(check)).not.toBeInTheDocument(),
    );
    expect(server.saved).toEqual([
      { text: "old text!", scan_sha256: loaded },
      { text: "old text!" },
      { text: "old text!", scan_sha256: replaced, confirm: true },
    ]);
  });

  it("brings the notice back when the scan changed before the button", async () => {
    const user = userEvent.setup();
    const server = stubReplacedScan();
    await openPage();
    await pressSave(server);
    const confirm = await screen.findByRole("button", { name: button });
    loadPicture();
    await waitFor(() => expect(confirm).toBeEnabled());
    server.onDisk = "c".repeat(64);

    await user.click(confirm);

    await waitFor(() => expect(server.saved).toHaveLength(2));
    expect(server.saved[1]).toMatchObject({ scan_sha256: replaced });
    expect(await screen.findByText(check)).toBeInTheDocument();
  });

  it("sends the old scan's value with a save after a failed fetch", async () => {
    const server = stubReplacedScan();
    await openPage();
    server.fail = true;
    await pressSave(server);
    await pressSave(server);
    await pressSave(server);

    expect(server.saved.slice(1)).toEqual([
      { text: "old text", scan_sha256: loaded },
      { text: "old text", scan_sha256: loaded },
    ]);
  });

  it("keeps text typed while the page is fetched after a save", async () => {
    const user = userEvent.setup();
    const server = stubReplacedScan();
    const text = await openPage();
    let release: () => void = () => {};
    server.hold = new Promise<void>((resolve) => {
      release = resolve;
    });
    await user.type(text, "!");
    await pressSave(server);
    await waitFor(() => expect(mockToastSuccess).toHaveBeenCalled());

    await user.type(text, "?");
    await act(async () => release());

    expect(await screen.findByText(check)).toBeInTheDocument();
    expect(text).toHaveValue("old text!?");
    await pressSave(server);
    // Typed against the scan that is no longer there.
    expect(server.saved[1]).toEqual({
      text: "old text!?",
      scan_sha256: loaded,
    });
  });

  it("offers the button only once the picture has loaded", async () => {
    const server = stubReplacedScan({ fromEarlierVersion: true });
    await openPage();
    const confirm = await screen.findByRole("button", { name: button });
    expect(confirm).toBeDisabled();
    loadPicture("error");
    expect(confirm).toBeDisabled();

    await pressSave(server); // saving does not wait for the picture
    const rerun = screen.getByRole("button", { name: "Re-run with DocTR" });
    await waitFor(() => expect(rerun).toBeEnabled());
    expect(confirm).toBeDisabled();

    loadPicture();
    expect(confirm).toBeEnabled();
  });

  it("clears the line of an earlier-version edit only with the button", async () => {
    const user = userEvent.setup();
    const server = stubReplacedScan({ fromEarlierVersion: true });
    await openPage();
    expect(await screen.findByText(check)).toBeInTheDocument();

    await pressSave(server);
    await pressSave(server);
    expect(screen.getByText(check)).toBeInTheDocument();
    const confirm = screen.getByRole("button", { name: button });
    loadPicture();
    await waitFor(() => expect(confirm).toBeEnabled());
    await user.click(confirm);

    await waitFor(() =>
      expect(screen.queryByText(check)).not.toBeInTheDocument(),
    );
    expect(server.saved).toEqual([
      { text: "old text" },
      { text: "old text" },
      { text: "old text", scan_sha256: loaded, confirm: true },
    ]);
  });

  it("shows a failed page result as an OCR error and keeps the draft", async () => {
    const user = userEvent.setup();
    renderPageView("proj-abc", 0, {
      rerun: async () =>
        Response.json({ state: "failed", error: "OCR failed" }),
    });

    const text = screen.getByRole("textbox", { name: "OCR text" });
    await waitFor(() => expect(text).toHaveValue("OCR text for page 0"));
    await user.clear(text);
    await user.type(text, "My draft");
    await user.click(screen.getByRole("button", { name: "Re-run with DocTR" }));

    await waitFor(() =>
      expect(mockToastError).toHaveBeenCalledWith("Re-run failed"),
    );
    expect(mockToastSuccess).not.toHaveBeenCalled();
    expect(text).toHaveValue("My draft");
  });

  it("keeps the next page's text when a previous page's rerun completes", async () => {
    const user = userEvent.setup();
    let completeRerun: (response: Response) => void = () => {
      throw new Error("Rerun did not start");
    };
    const rerun = new Promise<Response>((resolve) => {
      completeRerun = resolve;
    });
    renderPageView("proj-abc", 0, { rerun: () => rerun });
    const doctr = screen.getByRole("button", { name: "Re-run with DocTR" });
    await waitFor(() => expect(doctr).toBeEnabled());
    await user.click(doctr);
    await waitFor(() => expect(doctr).toBeDisabled());
    await user.click(screen.getByRole("button", { name: "Next page" }));
    await waitFor(() =>
      expect(screen.getByRole("textbox", { name: "OCR text" })).toHaveValue(
        "OCR text for page 1",
      ),
    );

    await act(async () => {
      completeRerun(Response.json({ state: "succeeded" }));
      await rerun;
    });

    expect(screen.getByRole("textbox", { name: "OCR text" })).toHaveValue(
      "OCR text for page 1",
    );
    expect(mockToastSuccess).not.toHaveBeenCalled();
  });

  it("renders progress_message when job is mid-flight", async () => {
    const message =
      "Loading OCR engine — first run may download ~200 MB to C:\\Users\\example\\.cache\\huggingface\\hub";
    (globalThis as any).fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes("/api/jobs/") && !url.includes("/pages/")) {
        return Promise.resolve({
          ok: true,
          json: async () => ({
            ...makeJobStatus(3, "running"),
            progress_message: message,
          }),
        });
      }
      if (url.endsWith("/words")) {
        return Promise.resolve({
          ok: true,
          json: async () => ({ words: [] }),
        });
      }
      if (url.includes("/api/pages/") && !url.endsWith("/image")) {
        return Promise.resolve({
          ok: true,
          json: async () => makePageData(0, "text"),
        });
      }
      return Promise.resolve({ ok: false, json: async () => ({}) });
    });

    renderWithRoute("proj-abc", 0);

    await waitFor(() => {
      expect(screen.getByTestId("page-progress-message")).toHaveTextContent(
        message,
      );
    });
  });

  it("hides progress_message when missing/null", async () => {
    renderPageView("proj-abc", 0);
    // Wait for the page to load (default makeJobStatus has no progress_message).
    await waitFor(() => {
      expect(screen.getByRole("textbox")).toBeInTheDocument();
    });
    expect(
      screen.queryByTestId("page-progress-message"),
    ).not.toBeInTheDocument();
  });

  // ---------------------------------------------------------------------------
  // Bad-case tests (M4 strengthening)
  // ---------------------------------------------------------------------------

  it("shows a page-not-found block when the page fetch 404s", async () => {
    // Regression (B-PAGEVIEW-015): a 404 page fetch used to leave the screen
    // stuck loading with a blank shell. It must now surface a dedicated
    // page-not-found block (mirroring ResultsPage's results-not-found) and
    // render no canvas.
    (globalThis as any).fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes("/api/jobs/") && !url.includes("/pages/")) {
        return Promise.resolve({
          ok: true,
          json: async () => makeJobStatus(1),
        });
      }
      if (url.endsWith("/words")) {
        return Promise.resolve({ ok: false, status: 404 });
      }
      // The page fetch 404s.
      return Promise.resolve({
        ok: false,
        status: 404,
        json: async () => ({}),
      });
    });
    renderWithRoute("proj-abc", 9);
    await waitFor(() => {
      expect(screen.getByTestId("page-not-found")).toBeInTheDocument();
    });
    expect(screen.queryByTestId("page-image-canvas")).not.toBeInTheDocument();
    expect(screen.queryByTestId("page-error")).not.toBeInTheDocument();
  });

  it("shows a page-error block when the page fetch errors (non-404)", async () => {
    // Regression (B-PAGEVIEW-015): a non-404 failure (e.g. a 400 or a network
    // reject) must surface the generic page-error block, distinct from
    // page-not-found, and render no canvas.
    (globalThis as any).fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes("/api/jobs/") && !url.includes("/pages/")) {
        return Promise.resolve({
          ok: true,
          json: async () => makeJobStatus(1),
        });
      }
      if (url.endsWith("/words")) {
        return Promise.resolve({ ok: false, status: 400 });
      }
      // The page fetch fails with a non-404 status.
      return Promise.resolve({
        ok: false,
        status: 400,
        json: async () => ({}),
      });
    });
    renderWithRoute("proj-abc", 0);
    await waitFor(() => {
      expect(screen.getByTestId("page-error")).toBeInTheDocument();
    });
    expect(screen.queryByTestId("page-image-canvas")).not.toBeInTheDocument();
    expect(screen.queryByTestId("page-not-found")).not.toBeInTheDocument();
  });

  it("shows empty textarea when page data has no text (blank page result)", async () => {
    (globalThis as any).fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes("/api/jobs/")) {
        return Promise.resolve({
          ok: true,
          json: async () => makeJobStatus(1),
        });
      }
      if (url.endsWith("/words")) {
        return Promise.resolve({
          ok: true,
          json: async () => ({ words: [] }),
        });
      }
      if (url.includes("/api/pages/")) {
        return Promise.resolve({
          ok: true,
          json: async () => makePageData(0, ""),
        });
      }
      return Promise.resolve({ ok: false, json: async () => ({}) });
    });
    renderWithRoute("proj-abc", 0);
    await waitFor(() => {
      const textarea = screen.getByRole("textbox") as HTMLTextAreaElement;
      expect(textarea.value).toBe("");
    });
  });

  it("shows error toast when save fails (PUT returns non-ok)", async () => {
    const user = userEvent.setup();
    (globalThis as any).fetch = vi
      .fn()
      .mockImplementation((url: string, opts?: RequestInit) => {
        if (url.includes("/api/config")) {
          return Promise.resolve({
            ok: true,
            json: async () => ({
              mode: "local",
              is_containerized: false,
              detected_device: "cpu",
              gpu_available: false,
              ocr_engines: [
                { id: "doctr", label: "DocTR", available: true, reason: null },
                {
                  id: "tesseract",
                  label: "Tesseract",
                  available: true,
                  reason: null,
                },
              ],
            }),
          });
        }
        if (url.includes("/api/jobs/")) {
          return Promise.resolve({
            ok: true,
            json: async () => makeJobStatus(3),
          });
        }
        if (url.endsWith("/words")) {
          return Promise.resolve({
            ok: true,
            json: async () => ({ words: [] }),
          });
        }
        if (
          url.includes("/api/pages/") &&
          url.endsWith("/text") &&
          opts?.method === "PUT"
        ) {
          return Promise.resolve({
            ok: false,
            json: async () => ({ detail: "Drive full" }),
          });
        }
        if (url.includes("/api/pages/") && !url.endsWith("/image")) {
          return Promise.resolve({
            ok: true,
            json: async () => makePageData(0, "OCR text"),
          });
        }
        return Promise.resolve({ ok: false, json: async () => ({}) });
      });
    renderWithRoute("proj-abc", 0);
    await waitFor(() => {
      expect(screen.getByRole("textbox")).toBeInTheDocument();
    });
    const saveBtn = screen.getByRole("button", { name: /save/i });
    await user.click(saveBtn);
    await waitFor(() => {
      expect(mockToastError).toHaveBeenCalledWith("Save failed");
    });
    expect(mockToastSuccess).not.toHaveBeenCalled();
  });

  it("re-run buttons are disabled while a rerun is in-progress", async () => {
    const user = userEvent.setup();
    // Make rerun slow so we can assert the disabled state mid-flight.
    let resolveRerun!: () => void;
    (globalThis as any).fetch = vi
      .fn()
      .mockImplementation((url: string, opts?: RequestInit) => {
        if (url.includes("/api/config")) {
          return Promise.resolve({
            ok: true,
            json: async () => ({
              mode: "local",
              is_containerized: false,
              detected_device: "cpu",
              gpu_available: false,
              ocr_engines: [
                { id: "doctr", label: "DocTR", available: true, reason: null },
                {
                  id: "tesseract",
                  label: "Tesseract",
                  available: true,
                  reason: null,
                },
              ],
            }),
          });
        }
        if (url.includes("/api/jobs/")) {
          return Promise.resolve({
            ok: true,
            json: async () => makeJobStatus(3),
          });
        }
        if (url.endsWith("/words")) {
          return Promise.resolve({
            ok: true,
            json: async () => ({ words: [] }),
          });
        }
        if (
          url.includes("/api/pages/") &&
          url.endsWith("/rerun") &&
          opts?.method === "POST"
        ) {
          return new Promise((resolve) => {
            resolveRerun = () =>
              resolve({
                ok: true,
                json: async () => ({ page_idx: 0, state: "succeeded" }),
              });
          });
        }
        if (url.includes("/api/pages/") && !url.endsWith("/image")) {
          return Promise.resolve({
            ok: true,
            json: async () => makePageData(0, "text"),
          });
        }
        return Promise.resolve({ ok: false, json: async () => ({}) });
      });
    renderWithRoute("proj-abc", 0);
    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: /re-run with doctr/i }),
      ).toBeInTheDocument();
    });
    const doctrBtn = screen.getByRole("button", { name: /re-run with doctr/i });
    await user.click(doctrBtn);
    // While in-progress the DocTR button (aria-label="Re-run with DocTR") is disabled
    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: "Re-run with DocTR" }),
      ).toBeDisabled();
    });
    // Resolve so the test can clean up
    resolveRerun();
  });

  it("shows error toast when DocTR rerun fails (POST returns non-ok)", async () => {
    const user = userEvent.setup();
    (globalThis as any).fetch = vi
      .fn()
      .mockImplementation((url: string, opts?: RequestInit) => {
        if (url.includes("/api/jobs/")) {
          return Promise.resolve({
            ok: true,
            json: async () => makeJobStatus(3),
          });
        }
        if (url.endsWith("/words")) {
          return Promise.resolve({
            ok: true,
            json: async () => ({ words: [] }),
          });
        }
        if (
          url.includes("/api/pages/") &&
          url.endsWith("/rerun") &&
          opts?.method === "POST"
        ) {
          return Promise.resolve({
            ok: false,
            json: async () => ({ detail: "Drive full" }),
          });
        }
        if (url.includes("/api/pages/") && !url.endsWith("/image")) {
          return Promise.resolve({
            ok: true,
            json: async () => makePageData(0, "text"),
          });
        }
        return Promise.resolve({ ok: false, json: async () => ({}) });
      });
    renderWithRoute("proj-abc", 0);
    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: /re-run with doctr/i }),
      ).toBeInTheDocument();
    });
    await user.click(
      screen.getByRole("button", { name: /re-run with doctr/i }),
    );
    await waitFor(() => {
      expect(mockToastError).toHaveBeenCalledWith("Re-run failed. Drive full");
    });
  });

  it("shows error toast when Tesseract rerun fails (POST returns non-ok)", async () => {
    const user = userEvent.setup();
    (globalThis as any).fetch = vi
      .fn()
      .mockImplementation((url: string, opts?: RequestInit) => {
        if (url.includes("/api/config")) {
          return Promise.resolve({
            ok: true,
            json: async () => ({
              mode: "local",
              is_containerized: false,
              detected_device: "cpu",
              gpu_available: false,
              ocr_engines: [
                { id: "doctr", label: "DocTR", available: true, reason: null },
                {
                  id: "tesseract",
                  label: "Tesseract",
                  available: true,
                  reason: null,
                },
              ],
            }),
          });
        }
        if (url.includes("/api/jobs/")) {
          return Promise.resolve({
            ok: true,
            json: async () => makeJobStatus(3),
          });
        }
        if (url.endsWith("/words")) {
          return Promise.resolve({
            ok: true,
            json: async () => ({ words: [] }),
          });
        }
        if (
          url.includes("/api/pages/") &&
          url.endsWith("/rerun") &&
          opts?.method === "POST"
        ) {
          return Promise.resolve({
            ok: false,
            json: async () => ({ detail: "Drive full" }),
          });
        }
        if (url.includes("/api/pages/") && !url.endsWith("/image")) {
          return Promise.resolve({
            ok: true,
            json: async () => makePageData(0, "text"),
          });
        }
        return Promise.resolve({ ok: false, json: async () => ({}) });
      });
    renderWithRoute("proj-abc", 0);
    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: /re-run with tesseract/i }),
      ).toBeInTheDocument();
    });
    await user.click(
      screen.getByRole("button", { name: /re-run with tesseract/i }),
    );
    await waitFor(() => {
      expect(mockToastError).toHaveBeenCalledWith("Re-run failed. Drive full");
    });
  });

  it("textarea does not update after a failed rerun", async () => {
    const user = userEvent.setup();
    const originalText = "OCR text for page 0";
    (globalThis as any).fetch = vi
      .fn()
      .mockImplementation((url: string, opts?: RequestInit) => {
        if (url.includes("/api/jobs/")) {
          return Promise.resolve({
            ok: true,
            json: async () => makeJobStatus(3),
          });
        }
        if (url.endsWith("/words")) {
          return Promise.resolve({
            ok: true,
            json: async () => ({ words: [] }),
          });
        }
        if (
          url.includes("/api/pages/") &&
          url.endsWith("/rerun") &&
          opts?.method === "POST"
        ) {
          return Promise.resolve({
            ok: false,
            json: async () => ({ detail: "Drive full" }),
          });
        }
        if (url.includes("/api/pages/") && !url.endsWith("/image")) {
          return Promise.resolve({
            ok: true,
            json: async () => makePageData(0, originalText),
          });
        }
        return Promise.resolve({ ok: false, json: async () => ({}) });
      });
    renderWithRoute("proj-abc", 0);
    await waitFor(() => {
      const textarea = screen.getByRole("textbox") as HTMLTextAreaElement;
      expect(textarea.value).toBe(originalText);
    });
    await user.click(
      screen.getByRole("button", { name: /re-run with doctr/i }),
    );
    await waitFor(() => {
      expect(mockToastError).toHaveBeenCalledWith("Re-run failed. Drive full");
    });
    // Text should remain unchanged after failed rerun
    const textarea = screen.getByRole("textbox") as HTMLTextAreaElement;
    expect(textarea.value).toBe(originalText);
  });

  // ---------------------------------------------------------------------------
  // Task 10: OCR textarea fills panel height — no rows attribute
  // ---------------------------------------------------------------------------

  it("ocr-text textarea has no rows attribute (fills panel via PageSplitView)", async () => {
    // Task 10: drop rows={40}; textarea fills the editor slot height via
    // pdomain-ui 0.6.0 PageSplitView's fill rule.  The data-testid="ocr-text"
    // attribute lets tests and e2e selectors target it precisely.
    renderPageView("proj-abc", 0);
    await waitFor(() => {
      const ta = screen.getByTestId("ocr-text");
      expect(ta).toBeInTheDocument();
      expect(ta).not.toHaveAttribute("rows");
    });
  });

  // ---------------------------------------------------------------------------
  // Task 9: mirrored download shortcuts — download-text / -text-json
  // ---------------------------------------------------------------------------

  it.each([
    ["Download text", "mod+shift+t", "text"],
    ["Download text + JSON", "mod+d", "text%2Cjson"],
  ])(
    "uses the same ZIP URL for %s by button and shortcut",
    async (label, keys, include) => {
      const navigateToDownload = vi.fn();
      const originalLocation = window.location;
      Object.defineProperty(window, "location", {
        configurable: true,
        value: {
          ...originalLocation,
          set href(url: string) {
            navigateToDownload(url);
          },
        },
      });
      try {
        renderPageView("proj-abc", 0);
        const button = await screen.findByRole("button", { name: label });
        await waitFor(() => expect(button).toBeEnabled());
        await userEvent.setup().click(button);
        const binding = shortcutBindings.current.find(
          (entry) => entry.keys === keys,
        );
        if (!binding) throw new Error(`Missing shortcut ${keys}`);
        expect(binding.when?.()).toBe(true);
        binding.handler();
        const url = `/api/jobs/proj-abc/download?include=${include}`;
        expect(navigateToDownload.mock.calls).toEqual([[url], [url]]);
      } finally {
        Object.defineProperty(window, "location", {
          configurable: true,
          value: originalLocation,
        });
      }
    },
  );
});

describe("PageViewPage — word overlay wiring", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("passes valid word boxes to the canvas and skips malformed records", async () => {
    const words = [
      { text: "Missing geometry", confidence: 0.9 },
      { text: "Hi", bbox: { x: 0, y: 0, w: 0.1, h: 0.08 }, confidence: 0.9 },
      {
        text: "Invalid width",
        bbox: { x: 0, y: 0, w: "wide", h: 0.08 },
        confidence: 0.9,
      },
    ];

    stubFetchWithWords(words);
    const { container } = renderWithRoute("job-1", 0);

    await waitFor(() => {
      const canvas = container.querySelector(
        '[data-testid="page-image-canvas"]',
      );
      expect(canvas).not.toBeNull();
      expect(canvas?.getAttribute("data-word-count")).toBe("1");
    });
  });

  it("renders zoom toolbar with +/-/Fit/100% buttons", async () => {
    stubFetchWithWords();
    const { findByTestId } = renderWithRoute("job-1", 0);
    expect(await findByTestId("page-zoom-in")).toBeTruthy();
    expect(await findByTestId("page-zoom-out")).toBeTruthy();
    expect(await findByTestId("page-zoom-fit")).toBeTruthy();
    expect(await findByTestId("page-zoom-100")).toBeTruthy();
  });

  it("Fit returns the viewer to auto-fit after zooming in", async () => {
    stubFetchWithWords();
    const { findByTestId } = renderWithRoute("job-1", 0);
    const zoomIn = await findByTestId("page-zoom-in");
    const fit = await findByTestId("page-zoom-fit");
    const viewport = await findByTestId("page-zoom-viewport");
    // Zoom in twice → manual override, autoFit=false
    await act(async () => {
      zoomIn.click();
      zoomIn.click();
    });
    await waitFor(() => {
      expect(viewport.getAttribute("data-auto-fit")).toBe("false");
    });
    // Hit Fit → autoFit re-engaged
    await act(async () => {
      fit.click();
    });
    await waitFor(() => {
      expect(viewport.getAttribute("data-auto-fit")).toBe("true");
    });
  });

  it("100% sets zoom to native 1.0", async () => {
    stubFetchWithWords();
    const { findByTestId } = renderWithRoute("job-1", 0);
    const hundred = await findByTestId("page-zoom-100");
    await act(async () => {
      hundred.click();
    });
    const viewport = await findByTestId("page-zoom-viewport");
    await waitFor(() => {
      expect(viewport.getAttribute("data-zoom")).toBe("1.0000");
    });
  });

  it("renders canvas with zero words when words fetch fails", async () => {
    globalThis.fetch = (async (url: string) => {
      if ((url as string).endsWith("/words")) {
        return { ok: false };
      }
      return {
        ok: true,
        json: async () => ({
          page_idx: 0,
          page_name: "page-001.png",
          state: "succeeded",
          text: "",
          width: 800,
          height: 1200,
          project_id: "job-1",
          name: "Test",
          page_count: 1,
        }),
      };
    }) as unknown as typeof fetch;

    const { container } = renderWithRoute("job-1", 0);

    await waitFor(() => {
      const canvas = container.querySelector(
        '[data-testid="page-image-canvas"]',
      );
      expect(canvas).not.toBeNull();
      expect(canvas?.getAttribute("data-word-count")).toBe("0");
    });
  });
});

describe("PageViewPage replaced scan notice", () => {
  const notice =
    "This scan was replaced. Your earlier edit is saved as p03.old-scan-edit.txt.";

  function stubPage(replacedEdit: string | null) {
    let stored = replacedEdit;
    globalThis.fetch = (async (url: string, opts?: RequestInit) => {
      if (url.endsWith("/words")) {
        return { ok: true, json: async () => ({ words: [] }) };
      }
      if (opts?.method === "PUT") {
        stored = null;
        return { ok: true, json: async () => ({ status: "saved" }) };
      }
      return {
        ok: true,
        json: async () => ({
          ...makePageData(),
          replaced_edit: stored,
          page_count: 1,
        }),
      };
    }) as unknown as typeof fetch;
    renderWithRoute("job-1", 0);
  }

  it("names the file that holds the earlier edit until a new save", async () => {
    stubPage("p03.old-scan-edit.txt");

    expect(await screen.findByText(notice)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Save edits" }));
    await waitFor(() =>
      expect(screen.queryByText(notice)).not.toBeInTheDocument(),
    );
  });

  it("shows no notice for an ordinary page", async () => {
    stubPage(null);

    await waitFor(() =>
      expect(screen.getByTestId("ocr-text")).toHaveValue("Sample OCR text"),
    );
    expect(
      screen.queryByText(/This scan was replaced/),
    ).not.toBeInTheDocument();
  });
});
