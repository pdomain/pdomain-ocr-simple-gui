import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { ModelCacheSettings } from "../ModelCacheSettings";

const { closeDock } = vi.hoisted(() => ({ closeDock: vi.fn() }));
vi.mock("@pdomain/pdomain-ui/shell", () => ({
  useUtilityDock: () => ({ close: closeDock }),
}));

function renderSettings() {
  return render(
    <MemoryRouter>
      <Routes>
        <Route path="/" element={<ModelCacheSettings />} />
        <Route
          path="/jobs/model-download"
          element={<p>Model download job</p>}
        />
      </Routes>
    </MemoryRouter>,
  );
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("ModelCacheSettings", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders cached status, cache root, repo, and per-file status from GET", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve(
        jsonResponse({
          repo: "pdomain/pdomain-ocr-models",
          cache_root: "/cache/shared-ai/huggingface/hub",
          cached: true,
          files: [
            {
              filename: "detection/pdomain-all-detection-model-finetuned.pt",
              cached: true,
              path: "/cache/det.pt",
            },
            {
              filename:
                "recognition/pdomain-all-recognition-model-finetuned.pt",
              cached: false,
              path: null,
            },
          ],
        }),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    renderSettings();

    expect(
      await screen.findByText(/OCR models are cached in/i),
    ).toBeInTheDocument();
    expect(
      screen.getByText("/cache/shared-ai/huggingface/hub"),
    ).toBeInTheDocument();
    expect(screen.getByText("pdomain/pdomain-ocr-models")).toBeInTheDocument();
    expect(
      screen
        .getByText("detection/pdomain-all-detection-model-finetuned.pt")
        .closest("li"),
    ).toHaveTextContent("cached");
    expect(
      screen
        .getByText("recognition/pdomain-all-recognition-model-finetuned.pt")
        .closest("li"),
    ).toHaveTextContent("not cached");
    expect(screen.getByText("/cache/det.pt")).toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: "Download missing OCR models" }),
    ).toBeNull();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/models/cache?include_layout=true",
    );
  });

  it("opens the shared download job for missing models", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        repo: "pdomain/pdomain-ocr-models",
        cache_root: "/cache/hf/hub",
        cached: false,
        files: [{ filename: "detection/model.pt", cached: false, path: null }],
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    renderSettings();

    const link = await screen.findByRole("link", {
      name: "Download missing OCR models",
    });
    await userEvent.click(link);

    expect(screen.getByText("Model download job")).toBeInTheDocument();
    expect(closeDock).toHaveBeenCalledOnce();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/models/cache?include_layout=true",
    );
  });

  it("shows a role alert when GET fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.resolve(jsonResponse({}, 500))),
    );

    renderSettings();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "GET /api/models/cache failed: 500",
    );
  });
});
