import { Alert, Button, Card, Checkbox, Modal, ToggleButton, ToggleButtonGroup } from "@heroui/react";
import { CloudUpload, RotateCcw, SearchX } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useMemo, useState } from "react";
import { plural } from "../lib/format";
import type { Listing } from "../lib/types";
import { useApp } from "./AppContext";
import { ListingCard } from "./ListingCard";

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
  const [filter, setFilter] = useState<Filter>("ready");
  const [confirm, setConfirm] = useState(false);
  const [testRun, setTestRun] = useState(false);

  const ready = listings.filter((l) => l.status === "found" || l.status === "failed" || l.status === "skipped");
  const skipped = listings.filter((l) => l.status === "duplicate" || l.status === "invalid");
  const shown = filter === "ready" ? ready : filter === "skipped" ? skipped : listings;
  const chosen = useMemo(() => ready.filter((l) => selected.has(l.uid)), [ready, selected]);

  const toggle = (uid: string, on: boolean) => {
    const next = new Set(selected);
    if (on) next.add(uid);
    else next.delete(uid);
    setSelected(next);
  };

  if (listings.length === 0) {
    return (
      <motion.div initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} className="mx-auto max-w-xl">
        <Card>
          <Card.Content className="flex flex-col items-center gap-3 py-10 text-center">
            <SearchX className="size-10 text-muted" />
            <h2 className="text-lg font-semibold">No private listings found</h2>
            <p className="text-muted">Try a wider price or size range, or add more areas.</p>
            <Button onPress={onNewSearch}>
              <RotateCcw className="size-4" />
              New search
            </Button>
          </Card.Content>
        </Card>
      </motion.div>
    );
  }

  return (
    <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="mx-auto flex w-full max-w-6xl flex-col gap-5 pb-28">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-2xl font-semibold">
            {plural(ready.length, "listing is", "listings are")} ready for your CRM
          </h2>
          <p className="text-muted">
            Found {plural(listings.length, "private listing", "private listings")}.{" "}
            {skipped.length > 0 ? `${skipped.length} skipped because they are already in the CRM or miss key data.` : ""}
          </p>
        </div>
        <ToggleButtonGroup
          selectionMode="single"
          disallowEmptySelection
          size="sm"
          selectedKeys={[filter]}
          onSelectionChange={(keys) => setFilter([...keys][0] as Filter)}
        >
          <ToggleButton id="ready">Ready ({ready.length})</ToggleButton>
          <ToggleButton id="skipped">
            <ToggleButtonGroup.Separator />
            Skipped ({skipped.length})
          </ToggleButton>
          <ToggleButton id="all">
            <ToggleButtonGroup.Separator />
            All ({listings.length})
          </ToggleButton>
        </ToggleButtonGroup>
      </div>

      {settings?.dry_run ? (
        <Alert status="warning">
          <Alert.Indicator />
          <Alert.Content>
            <Alert.Title>Dry run is on</Alert.Title>
            <Alert.Description>Nothing will be sent to the CRM. Turn it off in Settings.</Alert.Description>
          </Alert.Content>
        </Alert>
      ) : null}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <AnimatePresence>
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
        </AnimatePresence>
      </div>

      <motion.div
        initial={{ y: 80 }}
        animate={{ y: 0 }}
        transition={{ type: "spring", stiffness: 260, damping: 28 }}
        className="fixed inset-x-0 bottom-0 z-20 border-t border-separator bg-background"
      >
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-6 py-4">
          <div className="flex items-center gap-2">
            <Button size="sm" variant="ghost" onPress={() => setSelected(new Set(ready.map((l) => l.uid)))}>
              Select all
            </Button>
            <Button size="sm" variant="ghost" onPress={() => setSelected(new Set())}>
              Clear
            </Button>
            <span className="text-sm text-muted">{plural(chosen.length, "selected", "selected")}</span>
          </div>
          <div className="flex items-center gap-2">
            <Button variant="secondary" onPress={onNewSearch}>
              <RotateCcw className="size-4" />
              New search
            </Button>
            <Button isDisabled={chosen.length === 0} isPending={submitting} onPress={() => setConfirm(true)}>
              <CloudUpload className="size-4" />
              Add {chosen.length || ""} to CRM
            </Button>
          </div>
        </div>
      </motion.div>

      <Modal.Backdrop isOpen={confirm} onOpenChange={setConfirm}>
        <Modal.Container size="sm">
          <Modal.Dialog>
            <Modal.CloseTrigger />
            <Modal.Header>
              <Modal.Icon className="bg-accent-soft text-accent">
                <CloudUpload className="size-5" />
              </Modal.Icon>
              <Modal.Heading>Add {plural(chosen.length, "listing", "listings")} to the CRM?</Modal.Heading>
            </Modal.Header>
            <Modal.Body className="flex flex-col gap-3">
              <p>
                Each one is created as <b>Ιδιωτικό-Εμπιστευτικό</b> with its photos, and the owner is saved as a
                contact (existing contacts are reused, never changed).
              </p>
              {devMode ? (
                <Checkbox isSelected={testRun} onChange={setTestRun}>
                  <Checkbox.Content>
                    <Checkbox.Control>
                      <Checkbox.Indicator />
                    </Checkbox.Control>
                    Mark as a test run (adds “[ΔΟΚΙΜΗ]” to the internal note)
                  </Checkbox.Content>
                </Checkbox>
              ) : null}
            </Modal.Body>
            <Modal.Footer>
              <Button slot="close" variant="secondary">
                Cancel
              </Button>
              <Button
                onPress={async () => {
                  setConfirm(false);
                  await onSubmit(
                    chosen.map((l) => l.uid),
                    testRun,
                  );
                }}
              >
                Add to CRM
              </Button>
            </Modal.Footer>
          </Modal.Dialog>
        </Modal.Container>
      </Modal.Backdrop>
    </motion.div>
  );
}
