import { useCallback, useEffect, useState } from "react";
import type { DocumentDetail } from "../types";
import { errorMessage, fetchDocument } from "./api";

const detailCache = new Map<string, DocumentDetail>();

interface UseDocumentDetailOptions {
  docId: string | null;
  revision: string;
}

export interface UseDocumentDetailResult {
  detail: DocumentDetail | null;
  loading: boolean;
  refreshing: boolean;
  error: string | null;
  retry: () => void;
}

export function useDocumentDetail({ docId, revision }: UseDocumentDetailOptions): UseDocumentDetailResult {
  const [details, setDetails] = useState<Record<string, DocumentDetail>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [loadedRevisions, setLoadedRevisions] = useState<Record<string, string>>({});
  const [retryTick, setRetryTick] = useState(0);

  useEffect(() => {
    if (!docId) return undefined;
    const controller = new AbortController();
    let current = true;

    fetchDocument(docId, { signal: controller.signal })
      .then((detail) => {
        if (!current) return;
        detailCache.set(docId, detail);
        setDetails((previous) => ({ ...previous, [docId]: detail }));
        setErrors((previous) => {
          if (!(docId in previous)) return previous;
          const next = { ...previous };
          delete next[docId];
          return next;
        });
        setLoadedRevisions((previous) => ({ ...previous, [docId]: revision }));
      })
      .catch((err: unknown) => {
        if (!current || (err instanceof Error && err.name === "AbortError")) return;
        setErrors((previous) => ({
          ...previous,
          [docId]: errorMessage(err, "Couldn't load this document."),
        }));
      });

    return () => {
      current = false;
      controller.abort();
    };
  }, [docId, revision, retryTick]);

  const detail = docId ? details[docId] || detailCache.get(docId) || null : null;
  const error = docId ? errors[docId] || null : null;
  const loading = Boolean(docId) && !detail && !error;
  const refreshing = Boolean(detail) && docId !== null && loadedRevisions[docId] !== revision;

  const retry = useCallback(() => {
    setErrors((previous) => {
      if (!docId || !(docId in previous)) return previous;
      const next = { ...previous };
      delete next[docId];
      return next;
    });
    setRetryTick((value) => value + 1);
  }, [docId]);

  return { detail, loading, refreshing, error, retry };
}
