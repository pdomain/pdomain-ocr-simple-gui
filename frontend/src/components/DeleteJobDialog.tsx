import { useRef, useState } from "react";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@pdomain/pdomain-ui/primitives";
import { APP_TEST_IDS } from "../lib/testids";

interface DeleteJobDialogProps {
  readonly job: { readonly id: string; readonly name: string } | null;
  /** Delete the job. Resolves to null, or to a message when it failed. */
  readonly onConfirm: (id: string) => Promise<string | null>;
  readonly onClose: () => void;
}

export function DeleteJobDialog({
  job,
  onConfirm,
  onClose,
}: DeleteJobDialogProps) {
  const returnFocusTo = useRef<Element | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function close() {
    setError(null);
    onClose();
  }

  async function confirm(id: string) {
    // Not disabled meanwhile: a disabled button would drop the keyboard focus.
    if (deleting) return;
    setDeleting(true);
    setError(null);
    const failure = await onConfirm(id);
    setDeleting(false);
    if (failure === null) close();
    else setError(failure);
  }

  return (
    <AlertDialog
      open={job !== null}
      onOpenChange={(open) => {
        if (!open && !deleting) close();
      }}
    >
      {job && (
        <AlertDialogContent
          data-testid={APP_TEST_IDS.deleteJobDialog}
          onOpenAutoFocus={() => {
            returnFocusTo.current = document.activeElement;
          }}
          // Radix restores focus only to its own trigger, and this dialog has none.
          onCloseAutoFocus={() => {
            // The delete button is gone once its job is deleted.
            const target = returnFocusTo.current?.isConnected
              ? returnFocusTo.current
              : document.querySelector(
                  '[data-testid="slide-over-panel-close"]',
                );
            if (target instanceof HTMLElement) target.focus();
          }}
        >
          <AlertDialogHeader>
            <AlertDialogTitle>Delete “{job.name}”?</AlertDialogTitle>
            <AlertDialogDescription>
              This deletes the job, its edits and any text the app keeps for it.
              Your scans and text saved in your own folders stay. You cannot
              undo this.
            </AlertDialogDescription>
          </AlertDialogHeader>
          {error && (
            <p
              role="alert"
              data-testid={APP_TEST_IDS.deleteJobError}
              className="delete-job__error"
            >
              {error}
            </p>
          )}
          <AlertDialogFooter>
            {/* Radix focuses Cancel first, so Enter on open keeps the job. */}
            <AlertDialogCancel data-testid={APP_TEST_IDS.deleteJobCancel}>
              Cancel
            </AlertDialogCancel>
            <AlertDialogAction
              className="danger"
              data-testid={APP_TEST_IDS.deleteJobConfirm}
              onClick={(event) => {
                // Stay open until the server has answered.
                event.preventDefault();
                void confirm(job.id);
              }}
            >
              {deleting ? "Deleting…" : "Delete job"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      )}
    </AlertDialog>
  );
}
