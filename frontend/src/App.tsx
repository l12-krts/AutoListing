import { Button, Card, Chip, Toast, toast, Tooltip } from "@heroui/react";
import { Code2, KeyRound, Languages, Moon, Settings as SettingsIcon, Sun } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useApp } from "./components/AppContext";
import { DevPanel } from "./components/DevPanel";
import { DoneView } from "./components/DoneView";
import { ErrorDialog } from "./components/ErrorDialog";
import { ListingDetails } from "./components/ListingDetails";
import { ReviewView } from "./components/ReviewView";
import { RunView } from "./components/RunView";
import { SearchForm } from "./components/SearchForm";
import { SettingsDialog } from "./components/SettingsDialog";
import { useJob } from "./hooks/useJob";
import { api } from "./lib/api";
import { useT } from "./lib/i18n";
import type { AppErrorInfo, Listing, SearchCriteria } from "./lib/types";

const JOB_KEY = "autolisting.jobId";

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

export default function App() {
  const { devMode, settings, setSettingsOpen, showError, setDevPanelOpen } = useApp();
  const { t, tx, lang, setLang } = useT();
  const [dark, setDark] = useTheme();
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

  const onWarning = useCallback(
    (w: AppErrorInfo) => {
      toast.warning(tx(w.title), {
        description: tx(w.message),
        actionProps: { children: t("Details"), onPress: () => showError(w), variant: "tertiary" },
      });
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

  // When a search finishes, pre-select every listing that is ready.
  useEffect(() => {
    if (job.state === "review") {
      setSelected(new Set(job.listings.filter((l) => l.status === "found" && l.selected).map((l) => l.uid)));
    }
    if (job.state === "done") setShowList(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job.state]);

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
  };

  const needsSetup = settings && (!settings.crm_username || !settings.crm_password_set);
  const state = job.state;
  const hasListings = job.listings.length > 0;

  let view: React.ReactNode;
  let key: string;
  if (needsSetup) {
    key = "setup";
    view = (
      <Card className="mx-auto max-w-lg">
        <Card.Header>
          <Card.Title>{t("Welcome to AutoListing")}</Card.Title>
          <Card.Description>{t("Connect your React Real Estate CRM once, and the app takes care of the rest.")}</Card.Description>
        </Card.Header>
        <Card.Footer>
          <Button onPress={() => setSettingsOpen(true)}>
            <KeyRound className="size-4" />
            {t("Connect the CRM")}
          </Button>
        </Card.Footer>
      </Card>
    );
  } else if (!jobId || (!job.snapshot && !state)) {
    key = "search";
    view = <SearchForm onStart={start} busy={starting} />;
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
      />
    );
  } else if (state === "submitting") {
    key = "submitting";
    view = (
      <RunView
        title={t("Adding listings to your CRM")}
        feedLabel={(n) => t("{n} in progress or added", { n })}
        feedHint={t("Each one gets its owner contact, details and photos.")}
        steps={job.steps.filter((s) => s.id === "entry")}
        listings={job.listings.filter((l) => ["submitting", "submitted"].includes(l.status))}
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
        onNewSearch={newSearch}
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
    key = "search";
    view = <SearchForm onStart={start} busy={starting} />;
  }

  return (
    <div className="flex min-h-full flex-col">
      <header className="sticky top-0 z-30 border-b border-separator bg-background">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-6 py-3">
          <button type="button" className="flex items-center gap-3 text-left" onClick={() => state !== "running" && state !== "submitting" && newSearch()}>
            <img src="./icon.svg" alt="" className="size-9" />
            <div>
              <div className="font-semibold leading-tight">AutoListing</div>
              <div className="text-xs text-muted">{t("Private listings → React Real Estate CRM")}</div>
            </div>
          </button>
          <div className="flex items-center gap-2">
            {devMode ? (
              <Button size="sm" variant="tertiary" onPress={() => setDevPanelOpen(true)}>
                <Code2 className="size-4" />
                {t("Developer")}
              </Button>
            ) : null}
            {settings?.dry_run ? (
              <Chip size="sm" color="warning" variant="soft">
                {t("Dry run")}
              </Chip>
            ) : null}
            <Tooltip delay={300}>
              <Tooltip.Trigger>
                <Button size="sm" variant="ghost" aria-label={t("Language")} onPress={() => setLang(lang === "el" ? "en" : "el")}>
                  <Languages className="size-4" />
                  {lang === "el" ? "EN" : "ΕΛ"}
                </Button>
              </Tooltip.Trigger>
              <Tooltip.Content>{lang === "el" ? "Switch to English" : "Αλλαγή σε Ελληνικά"}</Tooltip.Content>
            </Tooltip>
            <Tooltip delay={300}>
              <Tooltip.Trigger>
                <Button isIconOnly size="sm" variant="ghost" aria-label={t("Toggle dark mode")} onPress={() => setDark(!dark)}>
                  {dark ? <Sun className="size-4" /> : <Moon className="size-4" />}
                </Button>
              </Tooltip.Trigger>
              <Tooltip.Content>{dark ? t("Light mode") : t("Dark mode")}</Tooltip.Content>
            </Tooltip>
            <Tooltip delay={300}>
              <Tooltip.Trigger>
                <Button isIconOnly size="sm" variant="ghost" aria-label={t("Settings")} onPress={() => setSettingsOpen(true)}>
                  <SettingsIcon className="size-4" />
                </Button>
              </Tooltip.Trigger>
              <Tooltip.Content>{t("Settings")}</Tooltip.Content>
            </Tooltip>
          </div>
        </div>
      </header>

      <main className="flex-1 px-6 py-8">
        <AnimatePresence mode="wait">
          <motion.div
            key={key}
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ duration: 0.2 }}
          >
            {view}
          </motion.div>
        </AnimatePresence>
      </main>

      <ListingDetails jobId={jobId} listing={liveDetails} onClose={() => setDetails(null)} />
      <SettingsDialog />
      {devMode ? <DevPanel logs={job.logs} job={job.snapshot} /> : null}
      <ErrorDialog />
      <Toast.Provider placement="bottom end" />
    </div>
  );
}
