import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, api, subscribeJob } from "../lib/api";
import type { AppErrorInfo, Attention, JobEvent, JobSnapshot, Listing, LogEntry, Step } from "../lib/types";

export interface LiveJob {
  snapshot: JobSnapshot | null;
  steps: Step[];
  listings: Listing[];
  logs: LogEntry[];
  warnings: AppErrorInfo[];
}

const MAX_LOGS = 1500;

/** Keeps a job in sync with the backend through its event stream. */
export function useJob(
  jobId: string | null,
  handlers?: {
    onWarning?: (w: AppErrorInfo) => void;
    onError?: (e: AppErrorInfo) => void;
    /** The backend no longer has this job (jobs live in memory, so an app restart forgets them). */
    onMissing?: () => void;
  },
) {
  const [snapshot, setSnapshot] = useState<JobSnapshot | null>(null);
  const [steps, setSteps] = useState<Step[]>([]);
  const [listings, setListings] = useState<Record<string, Listing>>({});
  const [order, setOrder] = useState<string[]>([]);
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [warnings, setWarnings] = useState<AppErrorInfo[]>([]);
  const [attention, setAttention] = useState<Attention | null>(null);
  const handlersRef = useRef(handlers);
  handlersRef.current = handlers;

  const apply = useCallback((event: JobEvent) => {
    switch (event.type) {
      case "step":
        if (event.step) {
          const step = event.step;
          setSteps((prev) => {
            const i = prev.findIndex((s) => s.id === step.id);
            if (i === -1) return [...prev, step];
            const next = prev.slice();
            next[i] = step;
            return next;
          });
        }
        break;
      case "listing":
        if (event.listing) {
          const listing = event.listing;
          setListings((prev) => ({ ...prev, [listing.uid]: { ...prev[listing.uid], ...listing } }));
          setOrder((prev) => (prev.includes(listing.uid) ? prev : [...prev, listing.uid]));
        }
        break;
      case "warning":
        if (event.warning) {
          setWarnings((prev) => [...prev, event.warning!]);
          handlersRef.current?.onWarning?.(event.warning);
        }
        break;
      case "error":
        setSnapshot((prev) => (prev ? { ...prev, state: event.state || "error", error: event.error || null } : prev));
        if (event.error && event.error.code !== "CANCELLED") handlersRef.current?.onError?.(event.error);
        break;
      case "state":
        setSnapshot((prev) =>
          prev ? { ...prev, state: event.state || prev.state, summary: event.summary || prev.summary } : prev,
        );
        break;
      case "attention":
        setAttention(event.attention || null);
        break;
      case "log":
        setLogs((prev) => {
          const next = [...prev, { time: event.time, level: event.level || "INFO", logger: event.logger || "", message: event.message || "" }];
          return next.length > MAX_LOGS ? next.slice(-MAX_LOGS) : next;
        });
        break;
    }
  }, []);

  useEffect(() => {
    setSnapshot(null);
    setSteps([]);
    setListings({});
    setOrder([]);
    setLogs([]);
    setWarnings([]);
    setAttention(null);
    if (!jobId) return;
    let unsubscribe: (() => void) | undefined;
    let cancelled = false;
    api
      .job(jobId)
      .then((snap) => {
        if (cancelled) return;
        setSnapshot(snap);
        setAttention(snap.attention || null);
        unsubscribe = subscribeJob(jobId, apply);
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 404) handlersRef.current?.onMissing?.();
        else handlersRef.current?.onError?.(err?.info || err);
      });
    return () => {
      cancelled = true;
      unsubscribe?.();
    };
  }, [jobId, apply]);

  const updateListing = useCallback((uid: string, patch: Partial<Listing>) => {
    setListings((prev) => (prev[uid] ? { ...prev, [uid]: { ...prev[uid], ...patch } } : prev));
  }, []);

  return {
    snapshot,
    state: snapshot?.state ?? null,
    steps,
    listings: order.map((uid) => listings[uid]).filter(Boolean),
    logs,
    warnings,
    attention,
    updateListing,
  };
}
