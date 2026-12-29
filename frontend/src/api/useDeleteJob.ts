import { useQueryClient } from "@tanstack/react-query";
import { sendJobRequest } from "./jobRequest";

/**
 * Delete a job and refresh the jobs list. Resolves to null, or to a message
 * when it failed. `oldVersionClosed` also allows an unfinished job of version
 * 0.5.7 or earlier.
 */
export function useDeleteJob() {
  const queryClient = useQueryClient();
  return async (
    id: string,
    { oldVersionClosed = false } = {},
  ): Promise<string | null> => {
    const error = await sendJobRequest(
      `/api/jobs/${id}${oldVersionClosed ? "?old_version_closed=true" : ""}`,
      "DELETE",
      "Could not delete the job",
    );
    // Not awaited: the list request can hang when the app does not answer.
    void queryClient.invalidateQueries({ queryKey: ["active-jobs"] });
    return error;
  };
}
