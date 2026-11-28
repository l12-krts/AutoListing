import { Button, Card, Checkbox, Dialog, Modal, Segment, SegmentedControl } from "krts.ui";
import { CloudUpload, RotateCcw, SearchX } from "lucide-react";
import { useMemo, useState } from "react";
import { useT } from "../lib/i18n";
import type { Listing } from "../lib/types";
import { useApp } from "./AppContext";
import { ListingCard } from "./ListingCard";
import { Callout, InfoTip } from "./ui";

type Filter = "ready" | "all" | "skipped";

interface Props {
  listings: Listing[];
  selected: Set<string>;
  setSelected: (s: Set<string>) => void;
  onOpen: (l: Listing) => void;
  onSubmit: (uids: string[], testRun: boolean) => Promise<void>;
  onNewSearch: () => void;
  submitting: boolean;
}

export function ReviewView({ listings, selected, setSelected, onOpen, onSubmit, onNewSearch, submitting }: Props) {
  const { devMode, settings } = useApp();
  const { t, tn } = useT();
  const [filter, setFilter] = useState<Filter>("ready");
  const [confirm, setConfirm] = useState(false);
  const [testRun, setTestRun] = useState(false);

  const ready = listings.filter((l) => l.status === "found" || l.status === "failed" || l.status === "skipped");
  const skipped = listings.filter((l) => l.status === "duplicate" || l.status === "invalid");
  const shown = filter === "ready" ? ready : filter === "skipped" ? skipped : listings;
  const chosen = useMemo(() => ready.filter((l) => selected.has(l.uid)), [ready, selected]);
  const updates = chosen.filter((l) => l.crm.existing_listing_code).length;

  const toggle = (uid: string, on: boolean) => {
    const next = new Set(selected);
    if (on) next.add(uid);
    else next.delete(uid);
    setSelected(next);
  };

  if (listings.length === 0) {
    return (
      <Card className="mx-auto flex max-w-lg flex-col items-center gap-3 px-6 py-12 text-center">
        <SearchX className="size-9 text-fg-subtle" />
        <h2 className="text-lg font-semibold">{t("No private listings found")}</h2>
        <p className="text-fg-muted">{t("Try a wider price or size range, or add more areas.")}</p>
        <Button variant="primary" size="sm" onPress={onNewSearch} startContent={<RotateCcw className="size-4" />}>
          {t("New search")}
        </Button>
      </Card>
    );
  }

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-5 pb-28">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-2xl font-semibold tracking-[-0.015em]">
            {tn(ready.length, "{n} listing is ready for your CRM", "{n} listings are ready for your CRM")}
          </h2>
          <p className="flex items-center gap-1 text-fg-muted">
            {tn(listings.length, "Found {n} private listing.", "Found {n} private listings.")}
            {skipped.length > 0 ? (
              <InfoTip>{t("{n} skipped because they are already in the CRM or miss key data.", { n: skipped.length })}</InfoTip>
            ) : null}
          </p>
        </div>
        <SegmentedControl
          aria-label={t("Show")}
          selectedKeys={[filter]}
          onSelectionChange={(keys) => {
            const next = [...keys][0];
            if (next) setFilter(next as Filter);
          }}
        >
          <Segment id="ready">{t("Ready ({n})", { n: ready.length })}</Segment>
          <Segment id="skipped">{t("Skipped ({n})", { n: skipped.length })}</Segment>
          <Segment id="all">{t("All ({n})", { n: listings.length })}</Segment>
        </SegmentedControl>
      </div>

      {settings?.dry_run ? (
        <Callout tone="warning" title={t("Dry run is on")}>
          {t("Nothing will be sent to the CRM. Turn it off in Settings.")}
        </Callout>
      ) : null}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {shown.map((l) => (
          <ListingCard
            key={l.uid}
            listing={l}
            selectable={l.status === "found" || l.status === "failed" || l.status === "skipped"}
            selected={selected.has(l.uid)}
            onSelectedChange={(on) => toggle(l.uid, on)}
            onOpen={() => onOpen(l)}
          />
        ))}
      </div>

      <div className="fixed inset-x-0 bottom-0 z-20 border-t border-line-subtle bg-bg shadow-float transition-transform duration-300 ease-out starting:translate-y-full">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-6 py-3.5">
          <div className="flex items-center gap-1">
            <Button size="sm" variant="ghost" onPress={() => setSelected(new Set(ready.map((l) => l.uid)))}>
              {t("Select all")}
            </Button>
            <Button size="sm" variant="ghost" onPress={() => setSelected(new Set())}>
              {t("Clear")}
            </Button>
            <span className="ml-2 text-sm text-fg-muted tabular-nums">{t("{n} selected", { n: chosen.length })}</span>
          </div>
          <div className="flex items-center gap-2">
            <Button size="sm" variant="secondary" onPress={onNewSearch} startContent={<RotateCcw className="size-4" />}>
              {t("New search")}
            </Button>
            <Button
              size="sm"
              variant="primary"
              isDisabled={chosen.length === 0}
              isPending={submitting}
              onPress={() => setConfirm(true)}
              startContent={<CloudUpload className="size-4" />}
            >
              {chosen.length ? t("Add {n} to CRM", { n: chosen.length }) : t("Add to CRM")}
            </Button>
          </div>
        </div>
      </div>

      <Modal isOpen={confirm} onOpenChange={setConfirm} size="md">
        <Dialog
          title={tn(chosen.length, "Add {n} listing to the CRM?", "Add {n} listings to the CRM?")}
          footer={(close) => (
            <>
              <Button size="sm" variant="secondary" onPress={close}>
                {t("Cancel")}
              </Button>
              <Button
                size="sm"
                variant="primary"
                autoFocus
                onPress={async () => {
                  close();
                  await onSubmit(
                    chosen.map((l) => l.uid),
                    testRun,
                  );
                }}
              >
                {t("Add to CRM")}
              </Button>
            </>
          )}
        >
          <div className="flex flex-col gap-3 text-[15px] leading-relaxed text-fg-muted">
            <p>
              {t("Each one is created as Ιδιωτικό-Εμπιστευτικό with its photos, and the owner is saved as a contact (existing contacts are reused, never changed).")}
            </p>
            {updates ? (
              <p>
                {tn(
                  updates,
                  "{n} is already in the CRM: that listing gets the new price, the details it is missing, the ad's link and new photos. Nothing it has is overwritten.",
                  "{n} are already in the CRM: those listings get the new price, the details they are missing, the ad's link and new photos. Nothing they have is overwritten.",
                )}
              </p>
            ) : null}
            {devMode ? (
              <Checkbox className="text-sm text-fg" isSelected={testRun} onChange={setTestRun}>
                {t("Mark as a test run (adds “[ΔΟΚΙΜΗ]” to the internal note)")}
              </Checkbox>
            ) : null}
          </div>
        </Dialog>
      </Modal>
    </div>
  );
}
