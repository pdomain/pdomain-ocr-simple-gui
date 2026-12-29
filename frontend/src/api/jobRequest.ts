import { apiFetch } from "./apiFetch";

/** Send a job command. Returns null when it worked, or a message to show. */
export async function sendJobRequest(
  path: string,
  method: "POST" | "DELETE",
  failure: string,
): Promise<string | null> {
  let response: Response;
  try {
    response = await apiFetch(path, { method });
  } catch {
    return `${failure}. The app did not answer. Check that it is still running, then try again.`;
  }
  if (response.ok) return null;
  const data: unknown = await response.json().catch(() => null);
  const detail =
    typeof data === "object" &&
    data !== null &&
    "detail" in data &&
    typeof data.detail === "string"
      ? data.detail
      : `The server replied with HTTP ${response.status}.`;
  return `${failure}. ${detail}`;
}
