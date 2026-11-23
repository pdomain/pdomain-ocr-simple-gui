import { useEffect, useMemo, useRef } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { ArtifactViewer } from "@pdomain/pdomain-ui/stages/PageWorkbench";
import {
  Button,
  Textarea,
  PageSplitView,
  StageToolbar,
  KeyCap,
} from "@pdomain/pdomain-ui/primitives";
import { useShortcuts, formatShortcut } from "@pdomain/pdomain-ui/hooks";
import type { ShortcutBinding } from "@pdomain/pdomain-ui/hooks";
import { usePageEditor } from "../api/usePageEditor";
import { APP_TEST_IDS } from "../lib/testids";
import { PageViewerWithZoom } from "../components/PageViewerWithZoom";
import { useConfig } from "../runtime/configHooks";
import { engineIsAvailable } from "../runtime/ocrEngines";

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

  const imageSrc = `/api/pages/${id}/${pageIdx}/image`;
  const pageWidth = pageData?.width ?? 800;
  const pageHeight = pageData?.height ?? 1200;

  const jobInFlight =
    jobStatus !== null &&
    (jobStatus.state === "queued" || jobStatus.state === "running");
  const showJobProgressMessage = jobInFlight && !!jobStatus.progress_message;

  // ── Keyboard shortcuts ────────────────────────────────────────────────────
  // Stable bindings: the `when` guards + `handler` functions use refs to read
  // the latest values without changing the array reference.  This prevents the
  // ShortcutsContext infinite-loop: allBindings change → re-render → new array
  // → second useEffect in useShortcuts fires → register again → loop.
  const shortcutCtxRef = useRef({
    pageIdx,
    hasPrev,
    hasNext,
    loading,
    canWrite,
    tesseractAvailable,
    id,
    save,
    rerun,
    goToPage,
  });
  // Keep ref current on every render (no extra re-renders caused). Refs must
  // only be written outside of render (event handlers or effects), so this
  // runs as an effect with no dependency array rather than inline —
  // https://react.dev/reference/react/useRef.
  useEffect(() => {
    shortcutCtxRef.current = {
      pageIdx,
      hasPrev,
      hasNext,
      loading,
      canWrite,
      tesseractAvailable,
      id,
      save,
      rerun,
      goToPage,
    };
  });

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
      // Export — Task 9: two explicit downloads (text; text+JSON).
      // JSON-only shortcut removed (no corresponding button in the UI).
      {
        keys: "mod+shift+t",
        label: "Download images + text",
        group: "Export",
        handler: () => {
          window.location.href = `/api/jobs/${shortcutCtxRef.current.id ?? ""}/download?include=text`;
        },
        when: () => !shortcutCtxRef.current.loading,
      },
      {
        keys: "mod+d",
        label: "Download images + text + JSON",
        group: "Export",
        handler: () => {
          window.location.href = `/api/jobs/${shortcutCtxRef.current.id ?? ""}/download?include=${encodeURIComponent("text,json")}`;
        },
        when: () => !shortcutCtxRef.current.loading,
      },
      // Empty deps: the array is created once; handlers use shortcutCtxRef for
      // latest values. This is intentional — DO NOT add deps here.
    ],
    [],
  );

  // Registers these bindings into the app-level ShortcutsProvider, so the
  // header ? button's cheatsheet is screen-aware. The provider owns the ?
  // key + cheatsheet rendering globally.
  useShortcuts(bindings);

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
          {/* Task 9: two explicit download buttons mirror ResultsPage's UI.
              Keyboard shortcut mod+shift+t fires the text-only download;
              mod+d fires the text+JSON download. */}
          <KeyButton
            shortcutKeys="mod+shift+t"
            variant="primary"
            data-testid="download-images-text"
            onClick={() => {
              window.location.href = `/api/jobs/${id}/download?include=text`;
            }}
            disabled={loading}
            aria-label="Download images + text"
          >
            ⤓ images + text
          </KeyButton>
          <KeyButton
            shortcutKeys="mod+d"
            variant="primary"
            data-testid="download-images-text-json"
            onClick={() => {
              window.location.href = `/api/jobs/${id}/download?include=${encodeURIComponent("text,json")}`;
            }}
            disabled={loading}
            aria-label="Download images + text + JSON"
          >
            ⤓ images + text + JSON
          </KeyButton>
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
