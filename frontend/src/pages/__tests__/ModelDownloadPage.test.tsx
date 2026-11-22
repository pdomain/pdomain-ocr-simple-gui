import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { ModelDownloadPage } from "../ModelDownloadPage";

function downloadResponse(state: "running" | "succeeded") {
  return Promise.resolve({
    ok: true,
    json: async () => ({
      id: "model-download",
      name: "Download OCR models",
      state,
      progress_message:
        state === "running"
          ? "Downloading detection/pdomain-all-detection-model-finetuned.pt"
          : "OCR models are ready.",
      error: null,
      files: [
        {
          filename: "detection/pdomain-all-detection-model-finetuned.pt",
          state: state === "running" ? "downloading" : "cached",
        },
        {
          filename: "recognition/pdomain-all-recognition-model-finetuned.pt",
          state: state === "running" ? "pending" : "cached",
        },
      ],
    }),
  });
}

it("shows the file that is downloading", async () => {
  globalThis.fetch = vi
    .fn()
    .mockImplementation((_url: string, opts?: RequestInit) => {
      if (opts?.method === "POST") return downloadResponse("running");
      return downloadResponse("running");
    }) as unknown as typeof fetch;

  render(
    <MemoryRouter>
      <ModelDownloadPage />
    </MemoryRouter>,
  );

  expect(
    await screen.findByText(
      "detection/pdomain-all-detection-model-finetuned.pt",
    ),
  ).toBeInTheDocument();
  expect(screen.getByTestId("model-download-status")).toHaveTextContent(
    "Downloading detection/pdomain-all-detection-model-finetuned.pt",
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
  globalThis.fetch = vi.fn().mockImplementation(() =>
    Promise.resolve({
      ok: true,
      json: async () => ({
        id: "model-download",
        name: "Download OCR models",
        state: "running",
        progress_message:
          "Downloading detection/pdomain-all-detection-model-finetuned.pt — 50 MB",
        error: null,
        bytes_downloaded: 50_000_000,
        bytes_total: 200_000_000,
        files: [
          {
            filename: "detection/pdomain-all-detection-model-finetuned.pt",
            state: "downloading",
          },
        ],
      }),
    }),
  ) as unknown as typeof fetch;

  render(
    <MemoryRouter>
      <ModelDownloadPage />
    </MemoryRouter>,
  );

  const bar = await screen.findByRole("progressbar", {
    name: "Download progress",
  });
  expect(bar).toHaveAttribute("value", "50000000");
  expect(bar).toHaveAttribute("max", "200000000");
});

it("opens the home page when the models are ready", async () => {
  globalThis.fetch = vi
    .fn()
    .mockImplementation(() =>
      downloadResponse("succeeded"),
    ) as unknown as typeof fetch;

  render(
    <MemoryRouter initialEntries={["/jobs/model-download"]}>
      <Routes>
        <Route path="/jobs/model-download" element={<ModelDownloadPage />} />
        <Route path="/" element={<h1>Home</h1>} />
      </Routes>
    </MemoryRouter>,
  );

  expect(
    await screen.findByRole("heading", { name: "Home" }),
  ).toBeInTheDocument();
});

it("clears a status error after the download job is read", async () => {
  let gets = 0;
  globalThis.fetch = vi
    .fn()
    .mockImplementation((_url: string, opts?: RequestInit) => {
      if (opts?.method === "POST") {
        return Promise.resolve({ ok: true, json: async () => ({}) });
      }
      gets += 1;
      if (gets === 1) {
        return Promise.resolve({
          ok: false,
          status: 500,
          json: async () => ({}),
        });
      }
      return downloadResponse("succeeded");
    }) as unknown as typeof fetch;

  render(
    <MemoryRouter initialEntries={["/jobs/model-download"]}>
      <Routes>
        <Route path="/jobs/model-download" element={<ModelDownloadPage />} />
        <Route path="/" element={<h1>Home</h1>} />
      </Routes>
    </MemoryRouter>,
  );

  expect(await screen.findByRole("alert")).toHaveTextContent(
    "GET /api/models/download failed: 500",
  );
  expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  expect(
    await screen.findByRole("heading", { name: "Home" }, { timeout: 3000 }),
  ).toBeInTheDocument();
  expect(screen.queryByRole("alert")).toBeNull();
});

it("keeps a start error instead of opening a finished snapshot", async () => {
  globalThis.fetch = vi
    .fn()
    .mockImplementation((_url: string, opts?: RequestInit) => {
      if (opts?.method === "POST") {
        return Promise.resolve({
          ok: false,
          status: 500,
          json: async () => ({}),
        });
      }
      return downloadResponse("succeeded");
    }) as unknown as typeof fetch;

  render(
    <MemoryRouter initialEntries={["/jobs/model-download"]}>
      <Routes>
        <Route path="/jobs/model-download" element={<ModelDownloadPage />} />
        <Route path="/" element={<h1>Home</h1>} />
      </Routes>
    </MemoryRouter>,
  );

  expect(await screen.findByRole("alert")).toHaveTextContent(
    "POST /api/models/download failed: 500",
  );
  await new Promise((resolve) => {
    setTimeout(resolve, 1200);
  });
  expect(screen.getByRole("alert")).toHaveTextContent(
    "POST /api/models/download failed: 500",
  );
  expect(screen.queryByRole("heading", { name: "Home" })).toBeNull();
});

it("retries the start request and resumes status polling", async () => {
  const fetchMock = vi
    .fn()
    .mockResolvedValueOnce({ ok: false, status: 503 })
    .mockImplementationOnce(() => downloadResponse("running"))
    .mockImplementationOnce(() => downloadResponse("running"))
    .mockImplementation(() => downloadResponse("succeeded"));
  globalThis.fetch = fetchMock as typeof fetch;

  render(
    <MemoryRouter initialEntries={["/jobs/model-download"]}>
      <Routes>
        <Route path="/jobs/model-download" element={<ModelDownloadPage />} />
        <Route path="/" element={<h1>Home</h1>} />
      </Routes>
    </MemoryRouter>,
  );

  fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
  expect(
    await screen.findByRole("heading", { name: "Home" }),
  ).toBeInTheDocument();
  expect(fetchMock.mock.calls.map(([, options]) => options?.method)).toEqual([
    "POST",
    "POST",
    undefined,
    undefined,
  ]);
});

it("starts a new attempt after the download worker fails", async () => {
  const fetchMock = vi
    .fn()
    .mockImplementationOnce(() => downloadResponse("running"))
    .mockResolvedValueOnce({
      ok: true,
      json: async () => ({
        id: "model-download",
        name: "Download OCR models",
        state: "failed",
        error: "The model server closed the connection.",
        files: [],
      }),
    })
    .mockImplementationOnce(() => downloadResponse("running"))
    .mockImplementationOnce(() => downloadResponse("running"))
    .mockImplementation(() => downloadResponse("succeeded"));
  globalThis.fetch = fetchMock as typeof fetch;

  render(
    <MemoryRouter initialEntries={["/jobs/model-download"]}>
      <Routes>
        <Route path="/jobs/model-download" element={<ModelDownloadPage />} />
        <Route path="/" element={<h1>Home</h1>} />
      </Routes>
    </MemoryRouter>,
  );

  expect(await screen.findByRole("alert")).toHaveTextContent(
    "The model server closed the connection.",
  );
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  expect(
    await screen.findByRole("heading", { name: "Home" }),
  ).toBeInTheDocument();
  expect(fetchMock.mock.calls.map(([, options]) => options?.method)).toEqual([
    "POST",
    undefined,
    "POST",
    undefined,
    undefined,
  ]);
});
