import type { ComponentPropsWithoutRef } from "react";
import { Button, KeyCap, StageToolbar } from "@pdomain/pdomain-ui/primitives";
import { formatShortcut } from "@pdomain/pdomain-ui/hooks";
import { JOB_DOWNLOAD_OPTIONS, jobDownloadUrl } from "../lib/jobDownloads";
import { APP_TEST_IDS } from "../lib/testids";
import type { EngineId } from "../runtime/ocrEngines";

type KeyButtonProps = ComponentPropsWithoutRef<typeof Button> & {
  readonly shortcutKeys: string;
};

function KeyButton({ shortcutKeys, children, ...buttonProps }: KeyButtonProps) {
  return (
    <Button {...buttonProps}>
      <span className="key-button__label">{children}</span>
      <KeyCap keys={formatShortcut(shortcutKeys)} className="key-button__cap" />
    </Button>
  );
}

interface PageNavigationProps {
  readonly pageIdx: number;
  readonly pageName?: string;
  readonly totalPages: number;
  readonly hasPrev: boolean;
  readonly hasNext: boolean;
  readonly progressMessage: string | null;
  readonly goToPage: (index: number) => void;
}

export function PageEditorNavigation({
  pageIdx,
  pageName,
  totalPages,
  hasPrev,
  hasNext,
  progressMessage,
  goToPage,
}: PageNavigationProps) {
  return (
    <>
      {progressMessage && (
        <span
          className="page-view-page__progress-message"
          data-testid={APP_TEST_IDS.pageProgressMessage}
        >
          {progressMessage}
        </span>
      )}
      <KeyButton
        shortcutKeys="arrowleft"
        variant="ghost"
        onClick={() => goToPage(pageIdx - 1)}
        disabled={!hasPrev}
        aria-label="Prev page"
        data-testid={APP_TEST_IDS.pagePrevButton}
      >
        ← Prev
      </KeyButton>

      <span className="page-view-page__page-indicator">
        {pageName ?? `Page ${pageIdx + 1}`}
        {totalPages > 0 ? ` (${pageIdx + 1} / ${totalPages})` : ""}
      </span>

      <KeyButton
        shortcutKeys="arrowright"
        variant="ghost"
        onClick={() => goToPage(pageIdx + 1)}
        disabled={!hasNext}
        aria-label="Next page"
        data-testid={APP_TEST_IDS.pageNextButton}
      >
        Next →
      </KeyButton>
    </>
  );
}

interface PageEditorToolbarProps {
  readonly projectId: string;
  readonly canWrite: boolean;
  readonly saving: boolean;
  readonly rerunning: boolean;
  readonly loading: boolean;
  readonly tesseractAvailable: boolean;
  readonly save: () => void;
  readonly rerun: (engine: EngineId) => void;
}

export function PageEditorToolbar({
  projectId,
  canWrite,
  saving,
  rerunning,
  loading,
  tesseractAvailable,
  save,
  rerun,
}: PageEditorToolbarProps) {
  return (
    <StageToolbar
      aria-label="Page actions"
      data-testid="page-editor-toolbar"
      className="page-view-page__editor-toolbar"
      leftSlot={
        <>
          <KeyButton
            shortcutKeys="mod+s"
            variant="primary"
            onClick={save}
            disabled={!canWrite}
            aria-label="Save edits"
            data-testid={APP_TEST_IDS.pageSaveButton}
          >
            {saving ? "Saving…" : "Save edits"}
          </KeyButton>
          <KeyButton
            shortcutKeys="mod+r"
            variant="primary"
            onClick={() => rerun("doctr")}
            disabled={!canWrite}
            aria-label="Re-run with DocTR"
            data-testid={APP_TEST_IDS.pageRerunDoctr}
          >
            {rerunning ? "Re-running…" : "Re-run DocTR"}
          </KeyButton>
          {tesseractAvailable ? (
            <KeyButton
              shortcutKeys="mod+shift+r"
              variant="primary"
              onClick={() => rerun("tesseract")}
              disabled={!canWrite}
              aria-label="Re-run with Tesseract"
              data-testid={APP_TEST_IDS.pageRerunTesseract}
            >
              Re-run Tesseract
            </KeyButton>
          ) : null}
          {JOB_DOWNLOAD_OPTIONS.map(({ include, label, shortcut, testId }) => (
            <KeyButton
              key={include}
              shortcutKeys={shortcut}
              variant="primary"
              data-testid={testId}
              onClick={() => {
                window.location.href = jobDownloadUrl(projectId, include);
              }}
              disabled={loading}
              aria-label={`Download ${label}`}
            >
              ⤓ {label}
            </KeyButton>
          ))}
        </>
      }
    />
  );
}
