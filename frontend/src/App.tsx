import { Badge, Button, Segment, SegmentedControl, Toaster, Tooltip, TooltipTrigger } from "krts.ui";
import { Code2, KeyRound, Layers, Link2, Moon, Search, Settings as SettingsIcon, Sun } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useApp } from "./components/AppContext";
import { AutoRequest } from "./components/AutoRequest";
import { BulkEditor } from "./components/BulkEditor";
import { DevPanel } from "./components/DevPanel";
import { DoneView } from "./components/DoneView";
import { ErrorDialog } from "./components/ErrorDialog";
import { ListingDetails } from "./components/ListingDetails";
import { ManualUpload } from "./components/ManualUpload";
import { ReviewView } from "./components/ReviewView";
import { RunView } from "./components/RunView";
import { SearchForm } from "./components/SearchForm";
import { SettingsDialog } from "./components/SettingsDialog";
import { Panel, warnToast } from "./components/ui";
import { useJob } from "./hooks/useJob";
import { api } from "./lib/api";
import { useT } from "./lib/i18n";
import type { AppErrorInfo, Listing, OpenedRequest, SearchCriteria } from "./lib/types";

const JOB_KEY = "autolisting.jobId";
const APP_MODE_KEY = "autolisting.appMode";
const EASE_OUT = [0.23, 1, 0.32, 1] as const;

type Tab = "search" | "manual" | "bulk";
/** The logo switches between AutoListing (listings from ads, light blue) and AutoRequest (buyer requests, orange). */
type AppMode = "autolisting" | "autorequest";

function useAppMode() {
  const [appMode, setAppMode] = useState<AppMode>(() => {
    try {
      return localStorage.getItem(APP_MODE_KEY) === "autorequest" ? "autorequest" : "autolisting";
    } catch {
      return "autolisting";
    }
  });
  useEffect(() => {
    // index.css gives each mode its accent (krts.ui's primary tokens).
    document.documentElement.setAttribute("data-app", appMode);
    try {
      localStorage.setItem(APP_MODE_KEY, appMode);
    } catch {
      /* ignore */
    }
  }, [appMode]);
  return [appMode, setAppMode] as const;
}

function useTheme() {
  const [dark, setDark] = useState<boolean>(() => {
    try {
      const saved = localStorage.getItem("autolisting.theme");
      if (saved) return saved === "dark";
    } catch {
      /* ignore */
    }
    return window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? false;
  });
  useEffect(() => {
    const root = document.documentElement;
    root.classList.toggle("dark", dark);
    root.setAttribute("data-theme", dark ? "dark" : "light");
    try {
      localStorage.setItem("autolisting.theme", dark ? "dark" : "light");
    } catch {
      /* ignore */
    }
  }, [dark]);
  return [dark, setDark] as const;
}

/** An icon button with a tooltip (the header's small controls). */
function IconAction({ label, onPress, children }: { label: string; onPress: () => void; children: React.ReactNode }) {
  return (
    <TooltipTrigger delay={400}>
      <Button size="sm" variant="ghost" isIconOnly aria-label={label} onPress={onPress}>
        {children}
      </Button>
      <Tooltip placement="bottom">{label}</Tooltip>
    </TooltipTrigger>
  );
}

export default function App() {
  const { devMode, settings, setSettingsOpen, showError, setDevPanelOpen } = useApp();
  const { t, tx, tn, lang, setLang } = useT();
  const [dark, setDark] = useTheme();
  const [appMode, setAppMode] = useAppMode();
  // autorequest: links (buyer requests), read one at a time by the AutoRequest screen.
  const [openedRequests, setOpenedRequests] = useState<OpenedRequest[]>([]);
  const [jobId, setJobId] = useState<string | null>(() => {
    try {
      return localStorage.getItem(JOB_KEY);
    } catch {
      return null;
    }
  });
  const [starting, setStarting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [details, setDetails] = useState<Listing | null>(null);
  const [showList, setShowList] = useState(false);
  // "manual": the manual upload form (paste ad links) instead of the search form.
  const [mode, setMode] = useState<"search" | "manual">("search");
  // The bulk editor (CRM lists and bulk changes) is shown instead of the search while open.
  const [bulkOpen, setBulkOpen] = useState(false);
  const [manualText, setManualText] = useState("");
  // The search to go back to when leaving the manual upload form.
  const [returnJobId, setReturnJobId] = useState<string | null>(null);
  // Ad links opened as autolisting:<link> (browser extension), waiting to be added (one run at a time).
  const [openedLinks, setOpenedLinks] = useState<string[]>([]);

  const onWarning = useCallback(
    (w: AppErrorInfo) => {
      warnToast(tx(w.title), { description: tx(w.message), action: { label: t("Details"), onPress: () => showError(w) } });
    },
    [showError, t, tx],
  );
  const forgetJob = useCallback(() => setJobId(null), []);
  const job = useJob(jobId, { onWarning, onError: showError, onMissing: forgetJob });

  useEffect(() => {
    try {
      if (jobId) localStorage.setItem(JOB_KEY, jobId);
      else localStorage.removeItem(JOB_KEY);
    } catch {
      /* ignore */
    }
  }, [jobId]);

  const manualJob = job.snapshot?.kind === "manual";

  // When a search finishes, pre-select every listing that is ready.
  useEffect(() => {
    if (job.state === "review") {
      setSelected(new Set(job.listings.filter((l) => l.status === "found" && l.selected).map((l) => l.uid)));
    }
    if (job.state === "done") setShowList(false);
    // These links are uploaded now: pasting them again would add them twice.
    if (job.state === "done" && manualJob) setManualText("");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job.state]);

  // A job restored after a restart shows the form it came from.
  useEffect(() => {
    if (job.snapshot) setMode(job.snapshot.kind === "manual" ? "manual" : "search");
  }, [job.snapshot?.kind]);

  // Keep the details dialog in sync with live updates.
  const liveDetails = useMemo(
    () => (details ? job.listings.find((l) => l.uid === details.uid) || details : null),
    [details, job.listings],
  );

  const start = async (criteria: SearchCriteria) => {
    setStarting(true);
    try {
      const snap = await api.startJob(criteria);
      setJobId(snap.id);
    } catch (err) {
      showError(err);
    } finally {
      setStarting(false);
    }
  };

  const cancel = async () => {
    if (!jobId) return;
    setCancelling(true);
    try {
      await api.cancel(jobId);
    } catch (err) {
      showError(err);
    } finally {
      setCancelling(false);
    }
  };

  const submit = async (uids: string[], testRun: boolean) => {
    if (!jobId) return;
    setSubmitting(true);
    try {
      await api.submit(jobId, uids, testRun);
    } catch (err) {
      showError(err);
    } finally {
      setSubmitting(false);
    }
  };

  const newSearch = () => {
    setJobId(null);
    setSelected(new Set());
    setShowList(false);
    setMode("search");
    setReturnJobId(null);
  };

  const openManual = () => {
    // Keep the search's results to come back to (a finished manual upload is not kept).
    if (jobId && !manualJob) setReturnJobId(jobId);
    setJobId(null);
    setShowList(false);
    setMode("manual");
  };

  const leaveManual = () => {
    setMode("search");
    setShowList(false);
    setJobId(returnJobId);
    setReturnJobId(null);
  };

  const startManual = async (text: string, testRun: boolean) => {
    setStarting(true);
    try {
      const snap = await api.startManual(text, testRun);
      setJobId(snap.id);
    } catch (err) {
      showError(err);
    } finally {
      setStarting(false);
    }
  };

  const needsSetup = settings && (!settings.crm_username || !settings.crm_password_set);
  const state = job.state;
  const busy = state === "running" || state === "submitting";

  useEffect(
    () =>
      api.onOpenLinks((links) => {
        setOpenedLinks((waiting) => [...waiting, ...links.filter((l) => !waiting.includes(l))]);
      }),
    [],
  );

  useEffect(
    () =>
      api.onOpenRequests((requests) => {
        setOpenedRequests((waiting) => [...waiting, ...requests]);
        setAppMode("autorequest");
      }),
    [setAppMode],
  );
  useEffect(() => {
    if (openedRequests.length && needsSetup) warnToast(t("Connect the CRM first. The request is waiting."));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openedRequests.length, needsSetup]);
  const takeRequest = useCallback(() => setOpenedRequests((waiting) => waiting.slice(1)), []);

  // Links that arrive while a run is going on wait for it; then they are added like pasted links.
  const waitingForRun = openedLinks.length > 0 && (busy || starting);
  useEffect(() => {
    if (!openedLinks.length) return;
    if (waitingForRun) {
      warnToast(t("The link is added when the current run finishes."));
      return;
    }
    if (!settings) return;
    if (needsSetup) {
      // Kept in the "Add by link" box for after the CRM is connected.
      setManualText((text) => [text.trim(), ...openedLinks].filter(Boolean).join("\n"));
      setOpenedLinks([]);
      setMode("manual");
      warnToast(t("Connect the CRM first. The link is waiting in Add by link."));
      return;
    }
    const links = openedLinks;
    setOpenedLinks([]);
    setBulkOpen(false);
    if (mode !== "manual") openManual();
    void (async () => {
      setStarting(true);
      try {
        const snap = await api.startManual(links.join("\n"), false);
        setJobId(snap.id);
      } catch (err) {
        // Not lost: they stay in the "Add by link" box.
        setManualText((text) => [text.trim(), ...links].filter(Boolean).join("\n"));
        showError(err);
      } finally {
        setStarting(false);
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openedLinks, waitingForRun, settings, needsSetup]);
  const hasListings = job.listings.length > 0;
  const tab: Tab = bulkOpen ? "bulk" : mode;

  const goTo = (next: Tab) => {
    if (next === tab) return;
    if (next === "bulk") {
      setBulkOpen(true);
      return;
    }
    setBulkOpen(false);
    if (next === "manual" && mode !== "manual") openManual();
    if (next === "search" && mode === "manual") leaveManual();
  };

  const formKey = mode === "manual" ? "manual" : "search";
  const form =
    mode === "manual" ? (
      <ManualUpload text={manualText} onTextChange={setManualText} onStart={startManual} busy={starting} />
    ) : (
      <SearchForm onStart={start} busy={starting} />
    );

  let view: React.ReactNode;
  let key: string;
  if (needsSetup) {
    key = "setup";
    view = (
      <Panel
        className="mx-auto max-w-lg"
        title={t("Welcome to AutoListing")}
        subtitle={t("Connect your Forte Based CRM to start uploading listings.")}
      >
        <div>
          <Button variant="primary" size="sm" onPress={() => setSettingsOpen(true)} startContent={<KeyRound className="size-4" />}>
            {t("Connect the CRM")}
          </Button>
        </div>
      </Panel>
    );
  } else if (appMode === "autorequest") {
    key = "autorequest";
    view = <AutoRequest opened={openedRequests} onTaken={takeRequest} />;
  } else if (bulkOpen) {
    key = "bulk";
    view = <BulkEditor />;
  } else if (!jobId || (!job.snapshot && !state)) {
    key = formKey;
    view = form;
  } else if (state === "running" && manualJob) {
    key = "running";
    view = (
      <RunView
        title={t("Adding your links to the CRM")}
        feedLabel={(n) => tn(n, "{n} ad", "{n} ads")}
        feedHint={t("Added straight to your CRM. A property it already has is updated instead.")}
        steps={job.steps}
        listings={job.listings}
        startedAt={job.snapshot?.created_at}
        onCancel={cancel}
        cancelling={cancelling}
        attention={job.attention}
      />
    );
  } else if (state === "running") {
    key = "running";
    view = (
      <RunView
        title={t("Finding private listings")}
        steps={job.steps.filter((s) => s.id !== "entry")}
        listings={job.listings}
        startedAt={job.snapshot?.created_at}
        onCancel={cancel}
        cancelling={cancelling}
        attention={job.attention}
      />
    );
  } else if (state === "submitting") {
    key = "submitting";
    view = (
      <RunView
        title={t("Adding listings to your CRM")}
        feedLabel={(n) => t("{n} in progress or added", { n })}
        feedHint={t("All details are uploaded and defaults are applied.")}
        steps={job.steps.filter((s) => s.id === "entry")}
        listings={job.listings.filter((l) => ["submitting", "submitted", "updated"].includes(l.status))}
        startedAt={job.steps.find((s) => s.id === "entry")?.started_at}
        onCancel={cancel}
        cancelling={cancelling}
      />
    );
  } else if (state === "done" && !showList) {
    key = "done";
    view = (
      <DoneView
        listings={job.listings}
        onOpen={setDetails}
        manual={manualJob}
        onNewSearch={manualJob ? openManual : newSearch}
        onBack={() => {
          setSelected(new Set(job.listings.filter((l) => l.status === "found").map((l) => l.uid)));
          setShowList(true);
        }}
      />
    );
  } else if (state === "review" || state === "done" || ((state === "error" || state === "cancelled") && hasListings)) {
    key = "review";
    view = (
      <ReviewView
        listings={job.listings}
        selected={selected}
        setSelected={setSelected}
        onOpen={setDetails}
        onSubmit={submit}
        onNewSearch={newSearch}
        submitting={submitting}
      />
    );
  } else {
    key = formKey;
    view = form;
  }

  return (
    <div className="flex min-h-full flex-col">
      <header className="sticky top-0 z-30 border-b border-line-subtle bg-bg">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-2.5 sm:px-6">
          <button
            type="button"
            className="flex items-center gap-2.5 rounded-[10px] text-left outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
            aria-label={appMode === "autolisting" ? t("Switch to AutoRequest") : t("Switch to AutoListing")}
            onClick={() => setAppMode(appMode === "autolisting" ? "autorequest" : "autolisting")}
          >
            <span className="relative size-8 shrink-0">
              <img
                src="./icon.svg"
                alt=""
                className={`absolute inset-0 size-8 transition-[opacity,rotate] duration-200 ease-out motion-reduce:transition-none ${appMode === "autolisting" ? "opacity-100" : "rotate-45 opacity-0"}`}
              />
              <img
                src="./icon-request.svg"
                alt=""
                className={`absolute inset-0 size-8 transition-[opacity,rotate] duration-200 ease-out motion-reduce:transition-none ${appMode === "autorequest" ? "opacity-100" : "-rotate-45 opacity-0"}`}
              />
            </span>
            <div className="leading-tight">
              <div className="font-semibold tracking-[-0.01em]">{appMode === "autorequest" ? "AutoRequest" : "AutoListing"}</div>
              <div className="text-[11px] text-fg-subtle">{t("Part of the ISC toolchain")}</div>
            </div>
          </button>

          {needsSetup ? null : (
            /* Kept in the layout in AutoRequest (hidden and inert), so switching modes never changes the header's
               height and the page below does not jump. */
            <div
              className={`order-3 w-full max-w-full md:order-none md:w-fit ${appMode === "autorequest" ? "invisible" : ""}`}
              aria-hidden={appMode === "autorequest" || undefined}
              inert={appMode === "autorequest" || undefined}
            >
            <SegmentedControl
              aria-label={t("What to do")}
              selectedKeys={[tab]}
              onSelectionChange={(keys) => {
                const next = [...keys][0];
                if (next) goTo(next as Tab);
              }}
              className="w-full max-w-full md:w-fit [&>*]:flex-1"
            >
              <Segment id="search" isDisabled={busy && tab !== "search"} className="min-w-0 overflow-hidden px-2.5 sm:px-3.5 [&>span:last-child]:min-w-0 [&>span:last-child]:max-w-full">
                <Search className="hidden size-4 shrink-0 sm:block" />
                <span className="truncate">{t("Search")}</span>
              </Segment>
              <Segment id="manual" isDisabled={busy && tab !== "manual"} className="min-w-0 overflow-hidden px-2.5 sm:px-3.5 [&>span:last-child]:min-w-0 [&>span:last-child]:max-w-full">
                <Link2 className="hidden size-4 shrink-0 sm:block" />
                <span className="truncate">{t("Add by link")}</span>
              </Segment>
              <Segment id="bulk" isDisabled={busy && tab !== "bulk"} className="min-w-0 overflow-hidden px-2.5 sm:px-3.5 [&>span:last-child]:min-w-0 [&>span:last-child]:max-w-full">
                <Layers className="hidden size-4 shrink-0 sm:block" />
                <span className="truncate">{t("Bulk changes")}</span>
              </Segment>
            </SegmentedControl>
            </div>
          )}

          <div className="flex items-center gap-1">
            {settings?.dry_run ? (
              <Badge tone="warning" dot className="mr-1">
                {t("Dry run")}
              </Badge>
            ) : null}
            {devMode ? (
              <IconAction label={t("Developer")} onPress={() => setDevPanelOpen(true)}>
                <Code2 className="size-4" />
              </IconAction>
            ) : null}
            <TooltipTrigger delay={400}>
              <Button size="sm" variant="ghost" aria-label={t("Language")} onPress={() => setLang(lang === "el" ? "en" : "el")} className="px-2.5 text-[13px] font-medium">
                {lang === "el" ? "EN" : "ΕΛ"}
              </Button>
              <Tooltip placement="bottom">{lang === "el" ? "Switch to English" : "Αλλαγή σε Ελληνικά"}</Tooltip>
            </TooltipTrigger>
            <IconAction label={dark ? t("Light mode") : t("Dark mode")} onPress={() => setDark(!dark)}>
              {dark ? <Sun className="size-4" /> : <Moon className="size-4" />}
            </IconAction>
            <IconAction label={t("Settings")} onPress={() => setSettingsOpen(true)}>
              <SettingsIcon className="size-4" />
            </IconAction>
          </div>
        </div>
      </header>

      <main className="flex-1 px-4 py-6 sm:px-6 sm:py-8">
        <AnimatePresence mode="wait" initial={false}>
          <motion.div
            key={key}
            initial={{ opacity: 0, transform: "translateY(6px)" }}
            animate={{ opacity: 1, transform: "translateY(0px)", transition: { duration: 0.2, ease: EASE_OUT } }}
            exit={{ opacity: 0, transition: { duration: 0.1, ease: "easeOut" } }}
          >
            {view}
          </motion.div>
        </AnimatePresence>
      </main>

      <ListingDetails jobId={jobId} listing={liveDetails} onClose={() => setDetails(null)} />
      <SettingsDialog />
      {devMode ? <DevPanel logs={job.logs} job={job.snapshot} /> : null}
      <ErrorDialog />
      <Toaster position="bottom-right" />
    </div>
  );
}
