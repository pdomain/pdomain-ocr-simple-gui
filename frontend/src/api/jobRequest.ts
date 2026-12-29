import { apiFetch } from "./apiFetch";

const ANSWER_TIMEOUT_MS = 30_000;

/** Read the reason that the server gives for a refusal. */
export async function refusalDetail(response: Response): Promise<string> {
  const data: unknown = await response.json().catch(() => null);
  return typeof data === "object" &&
    data !== null &&
    "detail" in data &&
    typeof data.detail === "string"
    ? data.detail
    : `The server replied with HTTP ${response.status}.`;
}

/** Send a job command. Returns null when it worked, or a message to show. */
export async function sendJobRequest(
  path: string,
  method: "POST" | "DELETE",
  failure: string,
): Promise<string | null> {
  const timeout = new AbortController();
  const timer = setTimeout(() => timeout.abort(), ANSWER_TIMEOUT_MS);
  try {
    const response = await apiFetch(path, { method, signal: timeout.signal });
    // A job that is already gone needs no second delete.
    if (response.ok || (method === "DELETE" && response.status === 404)) {
      return null;
    }
    return `${failure}. ${await refusalDetail(response)}`;
  } catch {
    return `${failure}. The app did not answer. Check that it is still running, then try again.`;
  } finally {
    clearTimeout(timer);
  }
}
