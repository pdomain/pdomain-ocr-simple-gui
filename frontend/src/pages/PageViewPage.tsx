import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { ArtifactViewer } from "@pdomain/pdomain-ui/stages/PageWorkbench";
import {
  Button,
  Textarea,
  PageSplitView,
} from "@pdomain/pdomain-ui/primitives";
import { pageImageUrl } from "../api/pageEditorApi";
import { usePageEditor } from "../api/usePageEditor";
import { APP_TEST_IDS } from "../lib/testids";
import {
  PageEditorNavigation,
  PageEditorToolbar,
} from "../components/PageEditorToolbar";
import { PageViewerWithZoom } from "../components/PageViewerWithZoom";
import { useConfig } from "../runtime/configHooks";
import { engineIsAvailable } from "../runtime/ocrEngines";
import { usePageEditorShortcuts } from "./usePageEditorShortcuts";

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
    scanSha256,
    setText,
    save,
    confirm,
    rerun,
  } = usePageEditor(id, pageIdx);

  const totalPages = jobStatus?.page_count ?? 0;
  const hasPrev = pageIdx > 0;
  const hasNext = pageIdx < totalPages - 1;

  function goToPage(newIdx: number) {
    navigate(`/jobs/${id}/pages/${newIdx}`);
  }

  const imageSrc = pageImageUrl(id, pageIdx, scanSha256);
  // The picture that has loaded: only that one can be said to match the text.
  const [loadedSrc, setLoadedSrc] = useState<string | null>(null);
  const pageWidth = pageData?.width ?? 800;
  const pageHeight = pageData?.height ?? 1200;

  const jobInFlight =
    jobStatus !== null &&
    (jobStatus.state === "queued" || jobStatus.state === "running");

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
      <PageEditorToolbar
        projectId={id}
        canWrite={canWrite}
        saving={saving}
        rerunning={rerunning}
        loading={loading}
        tesseractAvailable={tesseractAvailable}
        save={save}
        rerun={rerun}
      />
      {pageData?.replacedEdit ? (
        <p role="status" className="page-view-page__notice">
          {`This scan was replaced. Your earlier edit is saved as ${pageData.replacedEdit}.`}
        </p>
      ) : null}
      {pageData?.unverifiedEdit ? (
        <div className="page-view-page__notice">
          <p role="status" id="page-check-notice">
            This edit may belong to an earlier scan. Check it against the
            picture.
          </p>
          {/* The viewer reports no load, so the same address is loaded here. */}
          <img
            key={imageSrc}
            src={imageSrc}
            alt=""
            hidden
            data-testid="page-check-picture"
            onLoad={() => setLoadedSrc(imageSrc)}
            onError={() => setLoadedSrc(null)}
          />
          {scanSha256 !== null && (
            <Button
              variant="ghost"
              type="button"
              aria-describedby="page-check-notice"
              disabled={!canWrite || loadedSrc !== imageSrc}
              onClick={confirm}
            >
              This text matches the scan
            </Button>
          )}
        </div>
      ) : null}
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
        toolbar={
          <PageEditorNavigation
            pageIdx={pageIdx}
            pageName={pageData?.page_name}
            totalPages={totalPages}
            hasPrev={hasPrev}
            hasNext={hasNext}
            progressMessage={jobInFlight ? jobStatus.progress_message : null}
            goToPage={goToPage}
          />
        }
        canvas={canvasContent}
        editor={editorContent}
      />
    </div>
  );
}
