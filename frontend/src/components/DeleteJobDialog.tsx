import { useRef } from "react";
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
  readonly onConfirm: (id: string) => void;
  readonly onClose: () => void;
}

export function DeleteJobDialog({
  job,
  onConfirm,
  onClose,
}: DeleteJobDialogProps) {
  const returnFocusTo = useRef<Element | null>(null);

  return (
    <AlertDialog
      open={job !== null}
      onOpenChange={(open) => {
        if (!open) onClose();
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
            if (returnFocusTo.current instanceof HTMLElement) {
              returnFocusTo.current.focus();
            }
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
          <AlertDialogFooter>
            {/* Radix focuses Cancel first, so Enter on open keeps the job. */}
            <AlertDialogCancel data-testid={APP_TEST_IDS.deleteJobCancel}>
              Cancel
            </AlertDialogCancel>
            <AlertDialogAction
              className="danger"
              data-testid={APP_TEST_IDS.deleteJobConfirm}
              onClick={() => onConfirm(job.id)}
            >
              Delete job
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      )}
    </AlertDialog>
  );
}
