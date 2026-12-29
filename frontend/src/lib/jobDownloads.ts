export const JOB_DOWNLOAD_OPTIONS = [
  {
    include: "text",
    label: "text",
    shortcut: "mod+shift+t",
    testId: "download-text",
  },
  {
    include: "text,json",
    label: "text + JSON",
    shortcut: "mod+d",
    testId: "download-text-json",
  },
] as const;

type JobDownloadInclude = (typeof JOB_DOWNLOAD_OPTIONS)[number]["include"];

export function jobDownloadUrl(
  projectId: string,
  include: JobDownloadInclude,
): string {
  return `/api/jobs/${projectId}/download?include=${encodeURIComponent(include)}`;
}
