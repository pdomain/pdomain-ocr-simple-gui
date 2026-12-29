import { useEffect, useState } from "react";
import { Button } from "@pdomain/pdomain-ui/primitives";
import { BusyButton } from "./BusyButton";
import { APP_TEST_IDS } from "../lib/testids";

interface JobOutputActionsProps {
  readonly outputDir: string;
  readonly rerunPending: boolean;
  readonly onRerun: () => void;
}

const COPY_CONFIRMATION_MS = 1500;

export function JobOutputActions({
  outputDir,
  rerunPending,
  onRerun,
}: JobOutputActionsProps) {
  const [confirmedCopies, setConfirmedCopies] = useState(0);

  useEffect(() => {
    if (confirmedCopies === 0) return;
    const timer = setTimeout(() => setConfirmedCopies(0), COPY_CONFIRMATION_MS);
    return () => clearTimeout(timer);
  }, [confirmedCopies]);

  async function copyPath() {
    const clipboard = navigator.clipboard;
    if (!clipboard) return;

    try {
      await clipboard.writeText(outputDir);
    } catch {
      // Clipboard access can be denied even when the API is available.
      return;
    }
    setConfirmedCopies((count) => count + 1);
  }

  return (
    <div className="results-page__actions">
      <Button
        variant="ghost"
        data-testid={APP_TEST_IDS.copyPathButton}
        aria-label="Copy output path"
        onClick={() => {
          void copyPath();
        }}
      >
        {confirmedCopies > 0 ? "Copied!" : "Copy path"}
      </Button>
      <BusyButton
        variant="ghost"
        busy={rerunPending}
        aria-label="Re-run all"
        data-testid={APP_TEST_IDS.rerunAllButton}
        onClick={onRerun}
      >
        {rerunPending ? "Re-running…" : "Re-run all"}
      </BusyButton>
    </div>
  );
}
