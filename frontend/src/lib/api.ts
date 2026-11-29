import type {
  AdLinks,
  AppErrorInfo,
  Area,
  BulkChange,
  BulkFilters,
  BulkMeta,
  BulkOperation,
  BulkReading,
  BulkRow,
  BulkSearchResult,
  BulkTask,
  FullExportTask,
  JobEvent,
  JobSnapshot,
  LedgerRow,
  LogEntry,
  Meta,
  NameModelStatus,
  NameTryResult,
  OpenedRequest,
  ParsedRequests,
  PreparedRequest,
  RequestDraft,
  RequestMatch,
  RequestMeta,
  SavedRequest,
  SaveRequestBody,
  SearchCriteria,
  Settings,
  Text,
} from "./types";

// Electron passes the backend address as ?api=…; the dev server falls back to the default port.
function resolveApiBase(): string {
  const fromQuery = new URLSearchParams(window.location.search).get("api");
  if (fromQuery) return fromQuery.replace(/\/$/, "");
  const fromEnv = import.meta.env.VITE_API_BASE as string | undefined;
  return (fromEnv || "http://127.0.0.1:8765").replace(/\/$/, "");
}

export const API_BASE = resolveApiBase();

export class ApiError extends Error {
  info: AppErrorInfo;
  status: number;
  constructor(info: AppErrorInfo, status: number) {
    super(typeof info.message === "string" ? info.message : info.message.en);
    this.info = info;
    this.status = status;
  }
}

function networkError(path: string, err: unknown): ApiError {
  return new ApiError(
    {
      code: "BACKEND_UNREACHABLE",
      title: { en: "The app's engine is not responding", el: "Η μηχανή της εφαρμογής δεν απαντά" },
      message: {
        en: "AutoListing could not reach its background service.",
        el: "Το AutoListing δεν μπόρεσε να συνδεθεί με την υπηρεσία παρασκηνίου.",
      },
      hint: {
        en: "Restart the app. If it keeps happening, copy the error and send it to support.",
        el: "Επανεκκινήστε την εφαρμογή. Αν συνεχίσει, αντιγράψτε το σφάλμα και στείλτε το στην υποστήριξη.",
      },
      details: `${API_BASE}${path}\n${err instanceof Error ? err.stack || err.message : String(err)}`,
      time: new Date().toISOString(),
    },
    0,
  );
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    });
  } catch (err) {
    throw networkError(path, err);
  }
  const text = await res.text();
  let body: unknown = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = text;
  }
  if (!res.ok) {
    const info = (body as { error?: AppErrorInfo })?.error;
    throw new ApiError(
      info || {
        code: `HTTP_${res.status}`,
        title: { en: "Something went wrong", el: "Κάτι πήγε στραβά" },
        message: { en: `The request failed (HTTP ${res.status}).`, el: `Το αίτημα απέτυχε (HTTP ${res.status}).` },
        details: `${init?.method || "GET"} ${path}\n${text.slice(0, 4000)}`,
        time: new Date().toISOString(),
      },
      res.status,
    );
  }
  return body as T;
}

export const api = {
  health: () => request<{ ok: boolean; version: string }>("/api/health"),
  meta: () => request<Meta>("/api/meta"),
  settings: () => request<Settings>("/api/settings"),
  saveSettings: (changes: Partial<Settings>) =>
    request<Settings>("/api/settings", { method: "PUT", body: JSON.stringify(changes) }),
  testSettings: () =>
    request<{
      crm: { ok: boolean; user?: string; error?: AppErrorInfo };
      chrome: { ok: boolean; path?: string; version?: number; error?: AppErrorInfo };
    }>("/api/settings/test", { method: "POST" }),
  nameModel: () => request<NameModelStatus>("/api/name-model"),
  downloadNameModel: () => request<NameModelStatus>("/api/name-model/download", { method: "POST" }),
  removeNameModel: () => request<NameModelStatus>("/api/name-model", { method: "DELETE" }),
  tryName: (name: string) =>
    request<NameTryResult>("/api/name-model/try", { method: "POST", body: JSON.stringify({ name }) }),
  locations: (q: string) => request<Area[]>(`/api/locations?q=${encodeURIComponent(q)}`),
  startJob: (criteria: SearchCriteria) =>
    request<JobSnapshot>("/api/jobs", { method: "POST", body: JSON.stringify(criteria) }),
  job: (id: string, raw = false) => request<JobSnapshot>(`/api/jobs/${id}${raw ? "?raw=true" : ""}`),
  listingRaw: (jobId: string, uid: string) =>
    request<Record<string, unknown>>(`/api/jobs/${jobId}/listings/${encodeURIComponent(uid)}`),
  submit: (id: string, uids: string[], testRun = false) =>
    request<JobSnapshot>(`/api/jobs/${id}/submit`, {
      method: "POST",
      body: JSON.stringify({ uids, test_run: testRun }),
    }),
  /** Which ads the pasted text links to (parsed by the backend, exactly like the upload). */
  adLinks: (text: string) => request<AdLinks>("/api/manual/links", { method: "POST", body: JSON.stringify({ text }) }),
  /** Manual upload: read the linked ads and add them to the CRM straight away (no review; a property the CRM has is updated). */
  startManual: (text: string, testRun = false) =>
    request<JobSnapshot>("/api/manual", { method: "POST", body: JSON.stringify({ text, test_run: testRun }) }),
  cancel: (id: string) => request<{ ok: boolean }>(`/api/jobs/${id}/cancel`, { method: "POST" }),
  ledger: (includeDeleted = false) => request<LedgerRow[]>(`/api/ledger?include_deleted=${includeDeleted}`),
  deleteCreated: (ids: number[]) =>
    request<{ id: number; ok: boolean; message: Text }[]>("/api/ledger/delete", {
      method: "POST",
      body: JSON.stringify({ ids }),
    }),
  logs: () => request<LogEntry[]>("/api/logs"),

  // Bulk editor: CRM listings found with filters, exported to .xlsx or changed together (preview first).
  bulkMeta: () => request<BulkMeta>("/api/bulk/meta"),
  bulkSearch: (filters: BulkFilters) =>
    request<BulkSearchResult>("/api/bulk/search", { method: "POST", body: JSON.stringify(filters) }),
  /** Column values of these listings (the table's page), reading their details in the CRM when needed. */
  bulkValues: (ids: number[], columns: string[], lang: string) =>
    request<Record<string, BulkRow>>("/api/bulk/values", { method: "POST", body: JSON.stringify({ ids, columns, lang }) }),
  /** How far the current detail reads are (values, export, preview). */
  bulkReading: () => request<BulkReading>("/api/bulk/reading"),
  bulkPreview: (ids: number[], operation: BulkOperation, lang: string) =>
    request<{ token: string; changes: BulkChange[] }>("/api/bulk/preview", {
      method: "POST",
      body: JSON.stringify({ ids, operation, lang }),
    }),
  bulkApply: (token: string, confirm: number) =>
    request<BulkTask>("/api/bulk/apply", { method: "POST", body: JSON.stringify({ token, confirm }) }),
  bulkTask: () => request<BulkTask | null>("/api/bulk/task"),
  /** The chosen listings (all of the last search when `ids` is empty) as an .xlsx file. */
  bulkExport: (ids: number[], columns: string[], lang: string): Promise<Blob> =>
    fetchFile("/api/bulk/export", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ids, columns, lang }) }),
  /** Start a full export (every field and photo) of these listings into a password-protected .alx file. */
  bulkFullExport: (ids: number[], password: string, lang: string) =>
    request<FullExportTask>("/api/bulk/full-export", { method: "POST", body: JSON.stringify({ ids, password, lang }) }),
  bulkFullExportState: () => request<FullExportTask | null>("/api/bulk/full-export"),
  bulkFullExportCancel: () => request<FullExportTask | null>("/api/bulk/full-export/cancel", { method: "POST" }),
  /**
   * Save the finished .alx file straight to disk: in the desktop app the system's Save dialog, then Electron
   * streams it from the backend to that file; in a browser a normal download (streamed, never a Blob in memory).
   * → the saved path (desktop), "" (browser: the browser saves it), or null when the user cancelled.
   */
  saveFullExport: async (fileName: string): Promise<string | null> => {
    const path = "/api/bulk/full-export/file";
    const bridge = (window as unknown as { autolisting?: DesktopBridge }).autolisting;
    if (bridge?.saveDownload) {
      const res = await bridge.saveDownload(path, fileName);
      return res.cancelled ? null : (res.path ?? "");
    }
    const check = await fetch(`${API_BASE}${path}`, { method: "HEAD" }).catch((err) => {
      throw networkError(path, err);
    });
    if (!check.ok) await fetchFile(path); // throws the backend's error ("export again")
    const a = document.createElement("a");
    a.href = `${API_BASE}${path}`;
    a.download = fileName;
    document.body.appendChild(a);
    a.click();
    a.remove();
    return "";
  },
  /** Show a saved file in the system's file manager (desktop app only). */
  showInFolder: (filePath: string) => (window as unknown as { autolisting?: DesktopBridge }).autolisting?.showInFolder?.(filePath),
  /** Ad links opened as autolisting:<link> (desktop app only, e.g. a browser extension's button). */
  onOpenLinks: (callback: (links: string[]) => void): (() => void) =>
    (window as unknown as { autolisting?: DesktopBridge }).autolisting?.onOpenLinks?.(callback) ?? (() => undefined),
  // AutoRequest: a buyer's request from text / an autorequest: link → a CRM request and its matches.
  requestMeta: () => request<RequestMeta>("/api/autorequest/meta"),
  /** Every request in a pasted text (rules only). */
  parseRequests: (text: string) =>
    request<ParsedRequests>("/api/autorequest/parse", { method: "POST", body: JSON.stringify({ text }) }),
  requestFromLink: (link: OpenedRequest) =>
    request<ParsedRequests>("/api/autorequest/link", { method: "POST", body: JSON.stringify(link) }),
  /** One request: the CRM's places, the buyer's contact, the name model's reading, saved before or not. */
  prepareRequest: (body: { draft: RequestDraft; agent?: string | null; unknown_params?: string[] }) =>
    request<PreparedRequest>("/api/autorequest/prepare", { method: "POST", body: JSON.stringify(body) }),
  saveRequest: (body: SaveRequestBody) =>
    request<SavedRequest>("/api/autorequest/save", { method: "POST", body: JSON.stringify(body) }),
  requestMatches: (id: number) => request<RequestMatch[]>(`/api/autorequest/matches/${id}`),
  deleteRequest: (id: number) =>
    request<{ deleted: boolean; contact_deleted: boolean }>(`/api/autorequest/${id}/delete`, { method: "POST" }),
  onOpenRequests: (callback: (requests: OpenedRequest[]) => void): (() => void) =>
    (window as unknown as { autolisting?: DesktopBridge }).autolisting?.onOpenRequests?.(callback) ?? (() => undefined),
  canShowInFolder: () => !!(window as unknown as { autolisting?: DesktopBridge }).autolisting?.showInFolder,
};

/** Subscribe to a job's live events. Reconnects automatically. Returns an unsubscribe function. */
/** What electron/preload.cjs exposes as window.autolisting. */
interface DesktopBridge {
  saveDownload?: (apiPath: string, name: string) => Promise<{ path?: string; cancelled?: boolean }>;
  showInFolder?: (filePath: string) => void;
  onOpenLinks?: (callback: (links: string[]) => void) => () => void;
  onOpenRequests?: (callback: (requests: OpenedRequest[]) => void) => () => void;
}

/** A file the backend sends (an export), or the backend's error. */
async function fetchFile(path: string, init?: RequestInit): Promise<Blob> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, init);
  } catch (err) {
    throw networkError(path, err);
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new ApiError(
      body?.error || {
        code: `HTTP_${res.status}`,
        title: { en: "Something went wrong", el: "Κάτι πήγε στραβά" },
        message: { en: `The export failed (HTTP ${res.status}).`, el: `Η εξαγωγή απέτυχε (HTTP ${res.status}).` },
        time: new Date().toISOString(),
      },
      res.status,
    );
  }
  return res.blob();
}

export function subscribeJob(jobId: string, onEvent: (event: JobEvent) => void, startAfter = -1): () => void {
  let last = startAfter;
  let source: EventSource | null = null;
  let closed = false;
  let retry: number | undefined;

  const types = ["step", "listing", "warning", "error", "state", "log"];
  const connect = () => {
    if (closed) return;
    source = new EventSource(`${API_BASE}/api/jobs/${jobId}/events?after=${last}`);
    const handler = (e: MessageEvent) => {
      try {
        const event = JSON.parse(e.data) as JobEvent;
        if (event.seq <= last) return;
        last = event.seq;
        onEvent(event);
      } catch {
        /* ignore malformed */
      }
    };
    types.forEach((t) => source!.addEventListener(t, handler as EventListener));
    source.onerror = () => {
      source?.close();
      if (!closed) retry = window.setTimeout(connect, 1500);
    };
  };
  connect();
  return () => {
    closed = true;
    if (retry) window.clearTimeout(retry);
    source?.close();
  };
}
