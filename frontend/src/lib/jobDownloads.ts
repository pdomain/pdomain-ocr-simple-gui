export const JOB_DOWNLOAD_OPTIONS = [
  {
    include: "text",
    label: "images + text",
    shortcut: "mod+shift+t",
    testId: "download-images-text",
  },
  {
    include: "text,json",
    label: "images + text + JSON",
    shortcut: "mod+d",
    testId: "download-images-text-json",
  },
] as const;

type JobDownloadInclude = (typeof JOB_DOWNLOAD_OPTIONS)[number]["include"];

export function jobDownloadUrl(
  projectId: string,
  include: JobDownloadInclude,
): string {
  return `/api/jobs/${projectId}/download?include=${encodeURIComponent(include)}`;
}
