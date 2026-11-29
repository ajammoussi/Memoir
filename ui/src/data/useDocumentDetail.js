import { useCallback, useEffect, useState } from "react";
import { fetchDocument } from "./api";

const detailCache = new Map();

export function useDocumentDetail({ docId, revision }) {
  const [details, setDetails] = useState({});
  const [errors, setErrors] = useState({});
  const [loadedRevisions, setLoadedRevisions] = useState({});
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
      .catch((err) => {
        if (!current || err?.name === "AbortError") return;
        setErrors((previous) => ({
          ...previous,
          [docId]: err?.detail || err?.message || "Couldn't load this document.",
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
  const refreshing = Boolean(detail) && loadedRevisions[docId] !== revision;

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
