import { useEffect, useMemo, useRef } from "react";
import { useShortcuts } from "@pdomain/pdomain-ui/hooks";
import type { ShortcutBinding } from "@pdomain/pdomain-ui/hooks";
import { JOB_DOWNLOAD_OPTIONS, jobDownloadUrl } from "../lib/jobDownloads";
import type { EngineId } from "../runtime/ocrEngines";

interface PageEditorShortcutContext {
  readonly id: string;
  readonly pageIdx: number;
  readonly hasPrev: boolean;
  readonly hasNext: boolean;
  readonly loading: boolean;
  readonly canWrite: boolean;
  readonly tesseractAvailable: boolean;
  readonly goToPage: (pageIdx: number) => void;
  readonly save: () => void;
  readonly rerun: (engine: EngineId) => void;
}

export function usePageEditorShortcuts(
  context: PageEditorShortcutContext,
): void {
  // Re-registering bindings on every provider update causes a render loop.
  const shortcutCtxRef = useRef(context);
  useEffect(() => {
    shortcutCtxRef.current = context;
  }, [context]);

  const bindings = useMemo<ShortcutBinding[]>(
    () => [
      // Navigation
      {
        keys: "arrowleft",
        label: "Previous page",
        group: "Navigation",
        handler: () =>
          shortcutCtxRef.current.goToPage(shortcutCtxRef.current.pageIdx - 1),
        when: () => shortcutCtxRef.current.hasPrev,
      },
      {
        keys: "k",
        label: "Previous page (alt)",
        group: "Navigation",
        handler: () =>
          shortcutCtxRef.current.goToPage(shortcutCtxRef.current.pageIdx - 1),
        when: () => shortcutCtxRef.current.hasPrev,
      },
      {
        keys: "arrowright",
        label: "Next page",
        group: "Navigation",
        handler: () =>
          shortcutCtxRef.current.goToPage(shortcutCtxRef.current.pageIdx + 1),
        when: () => shortcutCtxRef.current.hasNext,
      },
      {
        keys: "j",
        label: "Next page (alt)",
        group: "Navigation",
        handler: () =>
          shortcutCtxRef.current.goToPage(shortcutCtxRef.current.pageIdx + 1),
        when: () => shortcutCtxRef.current.hasNext,
      },
      // Editing
      {
        keys: "mod+s",
        label: "Save edits",
        group: "Editing",
        handler: () => {
          shortcutCtxRef.current.save();
        },
        when: () => shortcutCtxRef.current.canWrite,
      },
      // OCR
      {
        keys: "mod+r",
        label: "Re-run DocTR",
        group: "OCR",
        handler: () => {
          shortcutCtxRef.current.rerun("doctr");
        },
        when: () => shortcutCtxRef.current.canWrite,
      },
      {
        keys: "mod+shift+r",
        label: "Re-run Tesseract",
        group: "OCR",
        handler: () => {
          shortcutCtxRef.current.rerun("tesseract");
        },
        when: () =>
          shortcutCtxRef.current.canWrite &&
          shortcutCtxRef.current.tesseractAvailable,
      },
      ...JOB_DOWNLOAD_OPTIONS.map(({ shortcut, label, include }) => ({
        keys: shortcut,
        label: `Download ${label}`,
        group: "Export",
        handler: () => {
          window.location.href = jobDownloadUrl(
            shortcutCtxRef.current.id,
            include,
          );
        },
        when: () => !shortcutCtxRef.current.loading,
      })),
    ],
    [],
  );

  useShortcuts(bindings);
}
