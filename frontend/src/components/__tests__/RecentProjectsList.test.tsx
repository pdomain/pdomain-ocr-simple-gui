import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen } from "@testing-library/react";
import type { RecentProject } from "../../api/recentProjects";
import userEvent from "@testing-library/user-event";
import { RecentProjectsList } from "../RecentProjectsList";
import { renderWithProviders } from "../../test/test-utils";

// Mock react-router navigate
const mockNavigate = vi.fn();
vi.mock("react-router-dom", async (importOriginal) => {
  const actual = await importOriginal<typeof import("react-router-dom")>();
  return {
    ...actual,
    useNavigate: () => mockNavigate,
  };
});

// Sample prefs response with recent_projects
const projects: RecentProject[] = [
  {
    project_id: "proj-1",
    name: "My Book Scans",
    last_opened_at: "2026-05-17T10:00:00Z",
    page_count: 12,
    engine: "doctr",
    status: "succeeded",
  },
  {
    project_id: "proj-2",
    name: "Old Newspaper",
    last_opened_at: "2026-05-16T08:30:00Z",
    page_count: 3,
    engine: "tesseract",
    status: "running",
  },
  {
    project_id: "proj-3",
    name: "Another Project",
    last_opened_at: "2026-05-15T12:00:00Z",
    page_count: 8,
    engine: "doctr",
    status: "queued",
  },
];

beforeEach(() => {
  vi.clearAllMocks();
  mockNavigate.mockClear();
});

describe("RecentProjectsList", () => {
  it("shows an empty state when there are no projects", () => {
    renderWithProviders(<RecentProjectsList projects={[]} isLoading={false} />);
    expect(screen.getByText(/no recent projects/i)).toBeInTheDocument();
  });

  it("renders project rows", () => {
    renderWithProviders(
      <RecentProjectsList projects={projects} isLoading={false} />,
    );
    expect(
      screen.getByRole("row", { name: "Open project My Book Scans" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("row", { name: "Open project Old Newspaper" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("row", { name: "Open project Another Project" }),
    ).toBeInTheDocument();
  });

  it("shows project status", () => {
    renderWithProviders(
      <RecentProjectsList projects={projects} isLoading={false} />,
    );
    expect(screen.getByText(/^running$/i)).toBeInTheDocument();
  });

  it("navigates to the selected project on row click", async () => {
    renderWithProviders(
      <RecentProjectsList projects={projects} isLoading={false} />,
    );
    await userEvent
      .setup()
      .click(screen.getByRole("row", { name: "Open project My Book Scans" }));
    expect(mockNavigate).toHaveBeenCalledWith("/jobs/proj-1");
  });

  it("shows the loading message while preferences are pending", () => {
    renderWithProviders(<RecentProjectsList projects={[]} isLoading />);
    expect(screen.getByText("Loading…")).toBeInTheDocument();
  });

  it("limits display to 10 projects", () => {
    const manyProjects: RecentProject[] = Array.from(
      { length: 15 },
      (_, i) => ({
        project_id: `proj-${i}`,
        name: `Project ${i}`,
        last_opened_at: "2026-05-17T10:00:00Z",
        page_count: i,
        engine: "doctr",
        status: "succeeded",
      }),
    );

    renderWithProviders(
      <RecentProjectsList projects={manyProjects} isLoading={false} />,
    );
    expect(screen.getAllByRole("row")).toHaveLength(11);
  });
});
