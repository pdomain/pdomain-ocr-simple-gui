import { useNavigate } from "react-router-dom";
import { JobStatusPip } from "@pdomain/pdomain-ui/primitives";
import type { RecentProject } from "../api/recentProjects";
import { APP_TEST_IDS } from "../lib/testids";

interface RecentProjectsListProps {
  readonly projects: readonly RecentProject[];
  readonly isLoading: boolean;
}

function formatDate(iso: string): string {
  try {
    const d = new Date(iso);
    return d.toLocaleDateString(undefined, {
      year: "numeric",
      month: "short",
      day: "numeric",
    });
  } catch {
    return iso;
  }
}

export function RecentProjectsList({
  projects,
  isLoading,
}: RecentProjectsListProps) {
  const navigate = useNavigate();

  if (isLoading) {
    return (
      <div
        data-testid={APP_TEST_IDS.recentProjectsList}
        className="recent-projects"
      >
        <p className="recent-projects__loading">Loading…</p>
      </div>
    );
  }

  const displayedProjects = projects.slice(0, 10);

  if (displayedProjects.length === 0) {
    return (
      <div
        data-testid={APP_TEST_IDS.recentProjectsList}
        className="recent-projects"
      >
        <p className="recent-projects__empty">No recent projects</p>
      </div>
    );
  }

  return (
    <div
      data-testid={APP_TEST_IDS.recentProjectsList}
      className="recent-projects"
    >
      <table className="jobs-table" aria-label="Recent projects">
        <thead>
          <tr>
            <th scope="col" className="jobs-table__th">
              Name
            </th>
            <th scope="col" className="jobs-table__th">
              Last opened
            </th>
            <th scope="col" className="jobs-table__th">
              Pages
            </th>
            <th scope="col" className="jobs-table__th">
              Engine
            </th>
            <th scope="col" className="jobs-table__th">
              Status
            </th>
          </tr>
        </thead>
        <tbody>
          {displayedProjects.map((project) => (
            <tr
              key={project.project_id}
              className="jobs-table__row"
              onClick={() => navigate(`/jobs/${project.project_id}`)}
              style={{ cursor: "pointer" }}
              tabIndex={0}
              role="row"
              data-testid={APP_TEST_IDS.recentProjectRow}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  navigate(`/jobs/${project.project_id}`);
                }
              }}
              aria-label={`Open project ${project.name}`}
            >
              <td className="jobs-table__name">{project.name}</td>
              <td className="jobs-table__date">
                {project.last_opened_at && formatDate(project.last_opened_at)}
              </td>
              <td className="jobs-table__meta">{project.page_count}</td>
              <td className="jobs-table__meta">{project.engine}</td>
              <td>
                {project.status && <JobStatusPip state={project.status} />}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
