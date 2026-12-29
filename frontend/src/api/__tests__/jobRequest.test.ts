import { afterEach, expect, it, vi } from "vitest";
import { sendJobRequest } from "../jobRequest";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("gives up on a request that gets no answer", async () => {
  vi.useFakeTimers();
  vi.stubGlobal(
    "fetch",
    (_: string, init: RequestInit) =>
      new Promise((_resolve, reject) => {
        init.signal?.addEventListener("abort", () => reject(new Error()));
      }),
  );

  const result = sendJobRequest("/api/jobs/a", "DELETE", "Could not delete");
  await vi.advanceTimersByTimeAsync(30_000);

  expect(await result).toContain("Could not delete. The app did not answer.");
});

it("treats a job that is already gone as deleted", async () => {
  vi.stubGlobal("fetch", async () => new Response("{}", { status: 404 }));

  expect(await sendJobRequest("/a", "DELETE", "Could not delete")).toBeNull();
  expect(await sendJobRequest("/a", "POST", "Could not cancel")).toBe(
    "Could not cancel. The server replied with HTTP 404.",
  );
});
