import { useNavigate, useParams } from "react-router-dom";
import { ArtifactViewer } from "@pdomain/pdomain-ui/stages/PageWorkbench";
import {
  Button,
  Textarea,
  PageSplitView,
  StageToolbar,
  KeyCap,
} from "@pdomain/pdomain-ui/primitives";
import { formatShortcut } from "@pdomain/pdomain-ui/hooks";
import { pageImageUrl } from "../api/pageEditorApi";
import { usePageEditor } from "../api/usePageEditor";
import { JOB_DOWNLOAD_OPTIONS, jobDownloadUrl } from "../lib/jobDownloads";
import { APP_TEST_IDS } from "../lib/testids";
import { PageViewerWithZoom } from "../components/PageViewerWithZoom";
import { useConfig } from "../runtime/configHooks";
import { engineIsAvailable } from "../runtime/ocrEngines";
import { usePageEditorShortcuts } from "./usePageEditorShortcuts";

/**
 * KeyButton — Button with an always-visible inline keycap pill after the
 * label, showing the OS-aware shortcut (⌘S on Mac, Ctrl S elsewhere via
 * formatShortcut). Spreads all props (data-testid, aria-label) to the inner
 * Button so existing test selectors are unaffected.
 */
function KeyButton({
  shortcutKeys,
  children,
  variant,
  onClick,
  disabled,
  ...rest
}: {
  shortcutKeys: string;
  children: React.ReactNode;
  variant?: "primary" | "ghost";
  onClick?: () => void;
  disabled?: boolean;
  [k: string]: unknown;
}) {
  return (
    <Button variant={variant} onClick={onClick} disabled={disabled} {...rest}>
      <span className="key-button__label">{children}</span>
      <KeyCap keys={formatShortcut(shortcutKeys)} className="key-button__cap" />
    </Button>
  );
}

export default function PageViewPage() {
  const { id, idx } = useParams<{ id: string; idx: string }>();
  const pageIdx = parseInt(idx ?? "0", 10);
  return (
    <PageEditor
      key={`${id ?? ""}|${pageIdx}`}
      id={id ?? ""}
      pageIdx={pageIdx}
    />
  );
}

function PageEditor({ id, pageIdx }: { id: string; pageIdx: number }) {
  const navigate = useNavigate();
  const runtimeConfig = useConfig();
  const tesseractAvailable = engineIsAvailable(runtimeConfig, "tesseract");
  const {
    pageData,
    jobStatus,
    wordBboxes,
    fetchError,
    loading,
    saving,
    rerunning,
    canWrite,
    text,
    setText,
    save,
    rerun,
  } = usePageEditor(id, pageIdx);

  const totalPages = jobStatus?.page_count ?? 0;
  const hasPrev = pageIdx > 0;
  const hasNext = pageIdx < totalPages - 1;

  function goToPage(newIdx: number) {
    navigate(`/jobs/${id}/pages/${newIdx}`);
  }

  const imageSrc = pageImageUrl(id, pageIdx);
  const pageWidth = pageData?.width ?? 800;
  const pageHeight = pageData?.height ?? 1200;

  const jobInFlight =
    jobStatus !== null &&
    (jobStatus.state === "queued" || jobStatus.state === "running");
  const showJobProgressMessage = jobInFlight && !!jobStatus.progress_message;

  usePageEditorShortcuts({
    id,
    pageIdx,
    hasPrev,
    hasNext,
    loading,
    canWrite,
    tesseractAvailable,
    goToPage,
    save,
    rerun,
  });

  const toolbarContent = (
    <>
      {showJobProgressMessage && (
        <span
          className="page-view-page__progress-message"
          data-testid={APP_TEST_IDS.pageProgressMessage}
        >
          {jobStatus.progress_message}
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
        {pageData?.page_name ?? `Page ${pageIdx + 1}`}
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

  const editorToolbar = (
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
                window.location.href = jobDownloadUrl(id, include);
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

  // Wrapper div carries data-testid and data-word-count for tests.
  // ArtifactViewer is Konva-backed and does not propagate data-* to the DOM —
  // the wrapper is the observable element for Playwright / vitest selectors.
  const canvasContent = !loading ? (
    <div
      data-testid={APP_TEST_IDS.pageImageCanvas}
      data-word-count={String(wordBboxes.length)}
      style={{ width: "100%", height: "100%" }}
    >
      <PageViewerWithZoom pageWidth={pageWidth} pageHeight={pageHeight}>
        <ArtifactViewer
          imageSrc={imageSrc}
          pageWidth={pageWidth}
          pageHeight={pageHeight}
          overlayMode="words"
          wordBboxes={wordBboxes}
        />
      </PageViewerWithZoom>
    </div>
  ) : null;

  // Task 10: rows={40} removed — the textarea fills the PageSplitView editor
  // slot height.  The parent flex container uses height: 100% + column
  // direction; the Textarea needs flex: 1 + minHeight: 0 so it expands to
  // fill the remaining space after the toolbar (not just its natural height).
  // data-testid="ocr-text" lets tests and e2e selectors target the textarea.
  const editorContent = (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      {editorToolbar}
      <Textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        disabled={loading}
        aria-label="OCR text"
        data-testid="ocr-text"
        style={{ flex: 1, minHeight: 0 }}
      />
    </div>
  );

  // A failed page fetch surfaces a dedicated block (no blank loading shell).
  // 404 → "page not found" with a way back to the job; other errors → a
  // generic error message. Mirrors ResultsPage's not-found / error blocks.
  if (fetchError !== null) {
    return (
      <div
        data-testid={APP_TEST_IDS.pageViewPage}
        className="page-split-view-wrapper"
      >
        {fetchError === "not-found" ? (
          <div
            role="alert"
            data-testid={APP_TEST_IDS.pageNotFound}
            className="page-view-page__error"
          >
            <p>Page not found. It may have been deleted or never existed.</p>
            <Button variant="ghost" onClick={() => navigate(`/jobs/${id}`)}>
              Back to job
            </Button>
          </div>
        ) : (
          <p
            role="alert"
            data-testid={APP_TEST_IDS.pageError}
            className="page-view-page__error"
          >
            Error loading page. Please try again.
          </p>
        )}
      </div>
    );
  }

  return (
    <div
      data-testid={APP_TEST_IDS.pageViewPage}
      className="page-split-view-wrapper"
    >
      <PageSplitView
        toolbar={toolbarContent}
        canvas={canvasContent}
        editor={editorContent}
      />
    </div>
  );
}
