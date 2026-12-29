import {
  queryOptions,
  useIsMutating,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import type { WordBbox } from "@pdomain/pdomain-ui/stages/PageWorkbench";
import { useState } from "react";
import { toast } from "sonner";
import type { EngineId } from "../runtime/ocrEngines";
import {
  PageResponseError,
  readPage,
  readPageJob,
  readPageWords,
  rerunPage,
  savePageText,
} from "./pageEditorApi";
import type { PageData, PageJobStatus } from "./pageEditorApi";

interface PageEditor {
  readonly pageData: PageData | null;
  readonly jobStatus: PageJobStatus | null;
  readonly wordBboxes: WordBbox[];
  readonly fetchError: "not-found" | "error" | null;
  readonly loading: boolean;
  readonly saving: boolean;
  readonly rerunning: boolean;
  readonly canWrite: boolean;
  readonly text: string;
  readonly scanSha256: string | null;
  readonly setText: (value: string) => void;
  readonly save: () => void;
  /** Save, and state that the text matches the scan shown. */
  readonly confirm: () => void;
  readonly rerun: (engine: EngineId) => void;
}

/** The calling editor is keyed by project and page so drafts reset on navigation. */
export function usePageEditor(projectId: string, pageIdx: number): PageEditor {
  const client = useQueryClient();
  // A draft keeps the scan that was on screen when it was started.
  const [draft, setDraft] = useState<{
    readonly text: string;
    readonly scan: string | null;
  } | null>(null);
  const pageKey = ["ocr-page", projectId, pageIdx] as const;
  const jobKey = ["ocr-page-job", projectId] as const;
  const saveKey = [...pageKey, "save"] as const;
  const rerunKey = [...pageKey, "rerun"] as const;
  const pageOptions = queryOptions({
    queryKey: pageKey,
    queryFn: ({ signal }) => readPage(projectId, pageIdx, signal),
    staleTime: 0,
    retry: false,
  });
  const page = useQuery(pageOptions);
  const job = useQuery({
    queryKey: jobKey,
    queryFn: ({ signal }) => readPageJob(projectId, signal),
    retry: false,
  });
  const words = useQuery({
    queryKey: [...pageKey, "words"],
    queryFn: ({ signal }) => readPageWords(projectId, pageIdx, signal),
    staleTime: 0,
    retry: false,
  });

  const saveMutation = useMutation({
    mutationKey: saveKey,
    mutationFn: (saved: {
      text: string;
      shown: string | null;
      sent: string | null;
      confirm: boolean;
    }) =>
      savePageText(projectId, pageIdx, saved.text, {
        scan: saved.sent,
        confirm: saved.confirm,
      }),
    onSuccess: async (_, { text, shown, confirm }) => {
      await client.cancelQueries({ queryKey: pageKey, exact: true });
      client.setQueryData(pageOptions.queryKey, (previous) =>
        previous === undefined
          ? undefined
          : {
              ...previous,
              text,
              scanSha256: shown,
              replacedEdit: null,
              unverifiedEdit: confirm ? false : previous.unverifiedEdit,
            },
      );
      // The server may have something to say about what was just saved. Not
      // awaited, and a draft typed meanwhile keeps its own scan.
      void client.invalidateQueries({ queryKey: pageKey, exact: true });
    },
  });

  const rerunMutation = useMutation({
    mutationKey: rerunKey,
    mutationFn: (engine: EngineId) => rerunPage(projectId, pageIdx, engine),
    onSuccess: () => client.invalidateQueries({ queryKey: pageKey }),
    onSettled: () =>
      client.invalidateQueries({ queryKey: jobKey, exact: true }),
  });

  const saving = useIsMutating({ mutationKey: saveKey, exact: true }) > 0;
  const rerunning = useIsMutating({ mutationKey: rerunKey, exact: true }) > 0;
  const notFound =
    page.error instanceof PageResponseError && page.error.status === 404;
  const fetchError = notFound
    ? "not-found"
    : page.isLoadingError
      ? "error"
      : null;
  const text = draft?.text ?? page.data?.text ?? "";
  const scanSha256 = draft ? draft.scan : (page.data?.scanSha256 ?? null);
  const canWrite =
    page.data !== undefined && fetchError === null && !saving && !rerunning;

  /** The hash to send with a save that does not confirm anything. */
  function unconfirmedScan(): string | null {
    // Read now, not at the last render: a key can repeat faster than that.
    const state = client.getQueryState(pageKey);
    const latest = client.getQueryData(pageOptions.queryKey);
    const held =
      latest?.unverifiedEdit === true ||
      state?.fetchStatus !== "idle" ||
      state.status === "error";
    if (!held) return scanSha256;
    // While the person still has to check the edit, or the page is not known
    // to be current, send at most an older scan that the text was typed
    // against. Without a value, the server keeps its record.
    return draft && draft.scan !== latest?.scanSha256 ? draft.scan : null;
  }

  function write(confirm: boolean): void {
    if (!canWrite) return;
    saveMutation.mutate(
      {
        text,
        shown: scanSha256,
        sent: confirm ? scanSha256 : unconfirmedScan(),
        confirm,
      },
      {
        onSuccess: () => {
          setDraft((current) => (current === draft ? null : current));
          toast.success("Saved");
        },
        onError: () => toast.error("Save failed"),
      },
    );
  }

  return {
    pageData: page.data ?? null,
    jobStatus: job.data ?? null,
    wordBboxes: words.isError ? [] : (words.data ?? []),
    fetchError,
    loading: page.isPending,
    saving,
    rerunning,
    canWrite,
    text,
    scanSha256,
    setText: (value) =>
      setDraft((current) => ({
        text: value,
        scan: current ? current.scan : scanSha256,
      })),
    save: () => write(false),
    confirm: () => write(true),
    rerun: (engine) => {
      if (!canWrite) return;
      rerunMutation.mutate(engine, {
        onSuccess: () => {
          if (client.getQueryState(pageKey)?.status === "success") {
            setDraft((current) => (current === draft ? null : current));
          }
          toast.success("Re-run complete");
        },
        onError: (error) =>
          // A TypeError means that there was no answer, and says nothing useful.
          toast.error(
            error instanceof TypeError ? "Re-run failed" : error.message,
          ),
      });
    },
  };
}
