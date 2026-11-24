import { queryOptions } from "@tanstack/react-query";
import type { JobState } from "@pdomain/pdomain-ui/types";
import { apiFetch } from "./apiFetch";

export interface RecentProject {
  readonly project_id: string;
  readonly name: string;
  readonly last_opened_at: string | null;
  readonly page_count: number | null;
  readonly engine: string | null;
  readonly status: JobState | null;
}

interface RecentProjectsSnapshot {
  readonly projects: RecentProject[];
  readonly sourcePaths: string[];
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function parseStatus(value: unknown): JobState | null {
  switch (value) {
    case "queued":
    case "running":
    case "succeeded":
    case "failed":
    case "cancelled":
      return value;
    default:
      return null;
  }
}

function readRecentProjects(value: unknown): RecentProjectsSnapshot {
  const projects: RecentProject[] = [];
  const paths = new Set<string>();
  const entries: unknown[] =
    isRecord(value) && Array.isArray(value.recent_projects)
      ? value.recent_projects
      : [];
  for (const entry of entries) {
    if (!isRecord(entry)) continue;
    const path =
      typeof entry.source_path === "string" ? entry.source_path.trim() : "";
    if (path) paths.add(path);

    if (
      typeof entry.project_id !== "string" ||
      !entry.project_id ||
      typeof entry.name !== "string"
    ) {
      continue;
    }
    projects.push({
      project_id: entry.project_id,
      name: entry.name,
      last_opened_at:
        typeof entry.last_opened_at === "string" ? entry.last_opened_at : null,
      page_count:
        typeof entry.page_count === "number" ? entry.page_count : null,
      engine: typeof entry.engine === "string" ? entry.engine : null,
      status: parseStatus(entry.status),
    });
  }
  return { projects, sourcePaths: [...paths].slice(0, 5) };
}

export const recentProjectsQuery = queryOptions({
  queryKey: ["recent-projects"] as const,
  queryFn: async ({ signal }): Promise<RecentProjectsSnapshot> => {
    const response = await apiFetch("/api/prefs", { signal });
    if (!response.ok) return { projects: [], sourcePaths: [] };
    return readRecentProjects(await response.json());
  },
  retry: false,
});
