import { fireEvent, screen } from "@testing-library/react";
import { Route, Routes } from "react-router-dom";
import { useModelDownloadStatus } from "../../api/modelDownload";
import type { ModelDownloadJob } from "../../api/modelDownload";
import { renderWithProviders } from "../../test/test-utils";
import { ModelDownloadPage } from "../ModelDownloadPage";

const detection = "detection/pdomain-all-detection-model-finetuned.pt";
const recognition = "recognition/pdomain-all-recognition-model-finetuned.pt";

function downloadResponse(
  state: ModelDownloadJob["state"],
  overrides: Partial<ModelDownloadJob> = {},
): Response {
  return Response.json({
    id: "model-download",
    name: "Download OCR models",
    state,
    progress_message: state === "running" ? `Downloading ${detection}` : null,
    error: null,
    bytes_downloaded: 0,
    bytes_total: null,
    files: [
      {
        filename: detection,
        state: state === "running" ? "downloading" : "cached",
      },
      {
        filename: recognition,
        state: state === "running" ? "pending" : "cached",
      },
    ],
    ...overrides,
  });
}

function DownloadRoute() {
  return <ModelDownloadPage status={useModelDownloadStatus(true)} />;
}

function renderDownload() {
  return renderWithProviders(
    <Routes>
      <Route path="/jobs/model-download" element={<DownloadRoute />} />
      <Route path="/" element={<h1>Home</h1>} />
    </Routes>,
    { route: "/jobs/model-download" },
  );
}

afterEach(() => vi.unstubAllGlobals());

it("shows the file that is downloading", async () => {
  vi.stubGlobal("fetch", async () => downloadResponse("running"));
  renderDownload();

  expect(await screen.findByText(detection)).toBeInTheDocument();
  expect(screen.getByTestId("model-download-status")).toHaveTextContent(
    `Downloading ${detection}`,
  );
  expect(screen.getByTestId("model-download-files")).toHaveTextContent(
    "downloading",
  );
  expect(screen.getByTestId("model-download-files")).toHaveTextContent(
    "waiting",
  );
  expect(
    screen.getByRole("progressbar", { name: "Download progress" }),
  ).toBeInTheDocument();
});

it("fills the progress bar from the bytes received", async () => {
  vi.stubGlobal("fetch", async () =>
    downloadResponse("running", {
      bytes_downloaded: 50_000_000,
      bytes_total: 200_000_000,
    }),
  );
  renderDownload();

  const bar = await screen.findByRole("progressbar", {
    name: "Download progress",
  });
  expect(bar).toHaveAttribute("value", "50000000");
  expect(bar).toHaveAttribute("max", "200000000");
});

it("opens the home page when the models are ready", async () => {
  vi.stubGlobal("fetch", async () => downloadResponse("succeeded"));
  renderDownload();

  expect(
    await screen.findByRole("heading", { name: "Home" }),
  ).toBeInTheDocument();
});

it("recovers from a status error during a download", async () => {
  let started = false;
  let reads = 0;
  vi.stubGlobal("fetch", async (_url: string, options?: RequestInit) => {
    if (options?.method === "POST") {
      started = true;
      return downloadResponse("running");
    }
    if (!started) return downloadResponse("idle");
    reads += 1;
    return reads === 1
      ? Response.json({}, { status: 500 })
      : downloadResponse("succeeded");
  });
  renderDownload();

  expect(await screen.findByRole("alert")).toHaveTextContent(
    "GET /api/models/download failed: 500",
  );
  expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  expect(
    await screen.findByRole("heading", { name: "Home" }),
  ).toBeInTheDocument();
});

it("keeps a start error when the shared snapshot is already finished", async () => {
  vi.stubGlobal("fetch", async (_url: string, options?: RequestInit) =>
    options?.method === "POST"
      ? Response.json({}, { status: 500 })
      : downloadResponse("succeeded"),
  );
  renderDownload();

  expect(await screen.findByRole("alert")).toHaveTextContent(
    "POST /api/models/download failed: 500",
  );
  expect(screen.queryByRole("heading", { name: "Home" })).toBeNull();
});

it("posts again after a start request fails", async () => {
  const start = vi
    .fn()
    .mockImplementationOnce(() => Response.json({}, { status: 503 }))
    .mockImplementationOnce(() => downloadResponse("succeeded"));
  vi.stubGlobal("fetch", async (_url: string, options?: RequestInit) =>
    options?.method === "POST" ? start() : downloadResponse("idle"),
  );
  renderDownload();

  fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
  expect(
    await screen.findByRole("heading", { name: "Home" }),
  ).toBeInTheDocument();
  expect(start).toHaveBeenCalledTimes(2);
});

it("starts a new attempt after the download worker fails", async () => {
  const start = vi
    .fn()
    .mockImplementationOnce(() => downloadResponse("running"))
    .mockImplementationOnce(() => downloadResponse("succeeded"));
  vi.stubGlobal("fetch", async (_url: string, options?: RequestInit) => {
    if (options?.method === "POST") return start();
    return start.mock.calls.length > 0
      ? downloadResponse("failed", {
          error: "The model server closed the connection.",
        })
      : downloadResponse("idle");
  });
  renderDownload();

  expect(await screen.findByRole("alert")).toHaveTextContent(
    "The model server closed the connection.",
  );
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(
    await screen.findByRole("heading", { name: "Home" }),
  ).toBeInTheDocument();
  expect(start).toHaveBeenCalledTimes(2);
});
