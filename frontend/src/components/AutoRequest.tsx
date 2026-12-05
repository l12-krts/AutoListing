import { Badge, Button, HoldButton, Segment, SegmentedControl, Spinner } from "krts.ui";
import { ArrowLeft, ArrowRight, ExternalLink, Plus, ScanText, SkipForward, Sparkles, UserRound } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { formatDate, formatPrice, formatSize, openExternal } from "../lib/format";
import { useT } from "../lib/i18n";
import type {
  Area,
  Category,
  OpenedRequest,
  PreparedRequest,
  RequestDraft,
  RequestLocation,
  RequestMatch,
  RequestMeta,
  SavedRequest,
  SaveRequestBody,
  Text,
} from "../lib/types";
import { AreaPicker } from "./AreaPicker";
import { useApp } from "./AppContext";
import { RangeField } from "./RangeField";
import { Callout, Choice, NumberInput, Panel, PillToggle, SectionTitle, TextAreaInput, TextInput, warnToast } from "./ui";

const euro: Intl.NumberFormatOptions = { style: "currency", currency: "EUR", maximumFractionDigits: 0 };
const sqm: Intl.NumberFormatOptions = { style: "unit", unit: "meter", maximumFractionDigits: 0 };
const ACTIVE = 1; // "Ενεργή (Διαθέσιμη)"
const CATEGORIES: Category[] = ["residential", "commercial", "land"];
const EXTRAS = ["parking", "elevator", "storage", "furnished", "autonomous_heating", "pets"] as const;
type Extra = (typeof EXTRAS)[number];
const AUTO = "auto"; // the agent: ΓΡΑΜΜΑΤΕΑΣ, then the agent of most matching listings

const toArea = (l: RequestLocation): Area => ({ ...l, city: null, path: l.path ?? undefined });
const toLocation = (a: Area): RequestLocation => ({
  name: a.name,
  label: a.label,
  path: a.path,
  region_id: a.region_id ?? 0,
  county_id: a.county_id ?? 0,
  city_id: a.city_id ?? null,
  district_id: a.district_id ?? null,
  crm_location_id: a.crm_location_id ?? null,
  county: a.county ?? null,
});

interface Saved {
  requestId: number;
  url: string;
  matches: RequestMatch[];
  warnings: Text[];
  /** Created now by AutoRequest (can be deleted here); false: the same request saved earlier. */
  ours: boolean;
  contactCreated?: boolean;
  agent?: SavedRequest["agent"];
}

/** The requests read from one paste or link, gone through one at a time. */
interface Queue {
  drafts: RequestDraft[];
  index: number;
  agent: string | null;
  unknown: string[];
  /** From an autorequest: link: a request with nothing missing is saved straight away. */
  fromLink: boolean;
}

interface Props {
  /** autorequest: links waiting to be read, oldest first. */
  opened: OpenedRequest[];
  onTaken: () => void;
}

/** AutoRequest: buyers' requests (Spitogatos e-mails or requests list, call notes, autorequest: links) → CRM requests
 * + their matches, one at a time. */
export function AutoRequest({ opened, onTaken }: Props) {
  const { showError } = useApp();
  const { t, tn, tx } = useT();
  const [meta, setMeta] = useState<RequestMeta | null>(null);
  const [step, setStep] = useState<"input" | "loading" | "form" | "saved">("input");
  const [text, setText] = useState("");
  const [reading, setReading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [queue, setQueue] = useState<Queue | null>(null);
  const [prepared, setPrepared] = useState<PreparedRequest | null>(null);
  const [draft, setDraft] = useState<RequestDraft | null>(null);
  const [areas, setAreas] = useState<Area[]>([]);
  const [lastName, setLastName] = useState("");
  const [firstName, setFirstName] = useState("");
  const [gender, setGender] = useState<"male" | "female" | null>(null);
  const [agentId, setAgentId] = useState<string>(AUTO);
  const [statusId, setStatusId] = useState(String(ACTIVE));
  const [saved, setSaved] = useState<Saved | null>(null);
  const [dryRun, setDryRun] = useState(false);
  const toldWaiting = useRef(0);
  // Prepared requests of the current queue by position: the next one is read while the user checks this one.
  const ahead = useRef(new Map<number, Promise<PreparedRequest>>());

  useEffect(() => {
    api
      .requestMeta()
      .then(setMeta)
      .catch(showError);
  }, [showError]);

  const load = (p: PreparedRequest) => {
    setPrepared(p);
    setDraft(p.draft);
    setAreas(p.locations.map(toArea));
    setLastName(p.contact.last_name ?? "");
    setFirstName(p.contact.first_name ?? "");
    setGender(p.contact.gender);
    setAgentId(p.agent_id ? String(p.agent_id) : AUTO);
    setStatusId(String(ACTIVE));
    setSaved(null);
    setDryRun(false);
    setStep("form");
  };

  const save = async (b: SaveRequestBody) => {
    setSaving(true);
    try {
      const res = await api.saveRequest(b);
      if (res.dry_run) {
        setDryRun(true);
        return;
      }
      setSaved({
        requestId: res.request_id!,
        url: res.url!,
        matches: res.matches ?? [],
        warnings: res.warnings ?? [],
        ours: !res.duplicate,
        contactCreated: res.contact_created,
        agent: res.agent,
      });
      setStep("saved");
    } catch (err) {
      showError(err);
    } finally {
      setSaving(false);
    }
  };

  const prepared_ = (q: Queue, index: number) => {
    let pending = ahead.current.get(index);
    if (!pending) {
      pending = api.prepareRequest({ draft: q.drafts[index], agent: q.agent, unknown_params: q.unknown });
      ahead.current.set(index, pending);
      pending.catch(() => ahead.current.delete(index));
    }
    return pending;
  };

  // One request of the queue: the CRM's places, the contact, the name model; from a link it may be saved at once.
  const prepareAt = async (q: Queue, index: number) => {
    setQueue({ ...q, index });
    setReading(true);
    setStep("loading");
    try {
      const p = await prepared_(q, index);
      load(p);
      if (index + 1 < q.drafts.length) void prepared_(q, index + 1).catch(() => undefined);
      if (q.fromLink && p.ready) {
        await save({
          draft: p.draft,
          locations: p.locations,
          agent_id: p.agent_id,
          status_id: ACTIVE,
          contact_id: p.contact.existing_id,
          last_name: p.contact.last_name,
          first_name: p.contact.first_name,
          gender: p.contact.gender,
        });
      } else if (q.fromLink) {
        warnToast(p.duplicate ? t("This request was saved before.") : t("Check the request and save it."));
      }
    } catch (err) {
      showError(err);
      setStep("input");
    } finally {
      setReading(false);
    }
  };

  const start = (q: Omit<Queue, "index">) => {
    if (!q.drafts.length) return;
    ahead.current = new Map();
    void prepareAt({ ...q, index: 0 }, 0);
  };

  const read = async () => {
    setReading(true);
    try {
      const { drafts } = await api.parseRequests(text);
      start({ drafts, agent: null, unknown: [], fromLink: false });
    } catch (err) {
      showError(err);
      setReading(false);
    }
  };

  const hasNext = !!queue && queue.index + 1 < queue.drafts.length;
  const next = () => {
    if (queue && hasNext) void prepareAt(queue, queue.index + 1);
    else restart();
  };

  // An autorequest: link waits while a request is open or more of a paste are still to go through.
  const busyWithQueue = step === "form" || step === "loading" || (step === "saved" && hasNext);
  const takeLink = useCallback(
    async (link: OpenedRequest) => {
      setReading(true);
      try {
        const res = await api.requestFromLink(link);
        start({ drafts: res.drafts, agent: res.agent ?? null, unknown: res.unknown_params ?? [], fromLink: true });
      } catch (err) {
        showError(err);
        setReading(false);
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [showError],
  );

  useEffect(() => {
    if (!opened.length || reading || saving) return;
    if (busyWithQueue) {
      if (toldWaiting.current !== opened.length) warnToast(t("A request link is waiting. Save or leave this request first."));
      toldWaiting.current = opened.length;
      return;
    }
    toldWaiting.current = 0;
    const [first] = opened;
    onTaken();
    void takeLink(first);
  }, [opened, reading, saving, busyWithQueue, onTaken, takeLink, t]);

  const showDuplicate = async () => {
    if (!prepared?.duplicate) return;
    try {
      const matches = await api.requestMatches(prepared.duplicate.request_id);
      setSaved({ requestId: prepared.duplicate.request_id, url: prepared.duplicate.url, matches, warnings: [], ours: false });
      setStep("saved");
    } catch (err) {
      showError(err);
    }
  };

  const remove = async () => {
    if (!saved) return;
    try {
      const res = await api.deleteRequest(saved.requestId);
      warnToast(res.contact_deleted ? t("The request and its new contact were deleted.") : t("The request was deleted."));
      next();
    } catch (err) {
      showError(err);
    }
  };

  const restart = () => {
    ahead.current = new Map();
    setStep("input");
    setText("");
    setQueue(null);
    setPrepared(null);
    setDraft(null);
    setSaved(null);
    setDryRun(false);
  };

  const position = queue && queue.drafts.length > 1 ? t("{n} of {total}", { n: queue.index + 1, total: queue.drafts.length }) : null;

  if (step === "loading")
    return (
      <Panel className="mx-auto w-full max-w-4xl" title={t("Reading the request…")} subtitle={position ?? undefined}>
        <div className="flex items-center gap-3 text-sm text-fg-muted">
          <Spinner size={16} />
          {meta?.model_ready ? t("Areas and contact from the CRM; the name model reads the message.") : t("Areas and contact from the CRM.")}
        </div>
      </Panel>
    );

  if (step === "saved" && saved)
    return (
      <SavedView
        saved={saved}
        position={position}
        onNext={hasNext ? next : null}
        onNew={restart}
        onDelete={remove}
      />
    );

  if (step === "form" && prepared && draft) {
    const set = (changes: Partial<RequestDraft>) => setDraft((d) => (d ? { ...d, ...changes } : d));
    const types = meta?.property_types ?? {};
    const category: Category = types[draft.property_types[0]]?.category ?? "residential";
    const needsSize = category === "residential" && Number(statusId) === ACTIVE && !draft.size_min;
    const canSave = areas.length > 0 && !needsSize && !saving && !reading && !prepared.duplicate;
    const existing = prepared.contact.existing_id;
    const extraLabels: Record<Extra, string> = {
      parking: t("Parking"),
      elevator: t("Elevator"),
      storage: t("Storage room"),
      furnished: t("Furnished"),
      autonomous_heating: t("Autonomous heating"),
      pets: t("Pets allowed"),
    };
    const sourceLine = [
      draft.source === "spitogatos" ? "Spitogatos" : draft.source === "link" ? t("Link") : t("Notes"),
      draft.source_code ? `${t("code")} ${draft.source_code}` : null,
      draft.submitted ? formatDate(draft.submitted) : null,
      position,
    ]
      .filter(Boolean)
      .join(" · ");

    return (
      <Panel
        className="mx-auto w-full max-w-4xl"
        title={t("Buyer request")}
        subtitle={sourceLine}
        actions={
          draft.from_model.length ? (
            <Badge tone="neutral">
              <Sparkles className="size-3.5" aria-hidden />
              {t("Name model read the message too")}
            </Badge>
          ) : null
        }
        footer={
          <div className="flex flex-col-reverse items-stretch gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-center gap-1">
              <Button size="sm" variant="ghost" onPress={restart} startContent={<ArrowLeft className="size-4" />}>
                {t("Back")}
              </Button>
              {hasNext ? (
                <Button size="sm" variant="ghost" onPress={next} isDisabled={reading || saving} endContent={<SkipForward className="size-4" />}>
                  {t("Skip")}
                </Button>
              ) : null}
            </div>
            <div className="flex flex-col items-stretch gap-2 sm:flex-row sm:items-center">
              {needsSize ? <span className="text-[13px] text-fg-muted">{t("An active home request needs the smallest size.")}</span> : null}
              <Button
                size="sm"
                variant="primary"
                isDisabled={!canSave}
                isPending={saving || reading}
                onPress={() =>
                  save({
                    draft,
                    locations: areas.map(toLocation),
                    agent_id: agentId === AUTO ? null : Number(agentId),
                    status_id: Number(statusId),
                    contact_id: prepared.contact.existing_id,
                    last_name: lastName,
                    first_name: firstName,
                    gender,
                  })
                }
              >
                {t("Save request")}
              </Button>
            </div>
          </div>
        }
      >
        {dryRun ? <Callout tone="warning" title={t("Dry run: nothing was saved.")} /> : null}
        {prepared.duplicate ? (
          <Callout
            tone="warning"
            title={prepared.duplicate.noted ? t("The office already has this request in the CRM.") : t("This request was saved before.")}
            action={
              <Button size="xs" variant="secondary" onPress={showDuplicate}>
                {t("Show it")}
              </Button>
            }
          >
            {formatDate(prepared.duplicate.created_at)}
          </Callout>
        ) : null}
        {prepared.warnings.map((w, i) => (
          <Callout key={i} tone="warning" title={tx(w)} />
        ))}
        {prepared.unmatched.length ? (
          <Callout tone="warning" title={t("Not found in the CRM's areas")}>
            {prepared.unmatched.join(", ")}
          </Callout>
        ) : null}
        {prepared.agent_unknown ? (
          <Callout tone="warning" title={t("Unknown agent in the link")}>
            {prepared.agent_unknown}
          </Callout>
        ) : null}
        {prepared.unknown_params.length ? (
          <Callout tone="neutral" title={t("Ignored link fields")}>
            {prepared.unknown_params.join(", ")}
          </Callout>
        ) : null}

        <div className="flex flex-col gap-4">
          <SectionTitle info={t("Found by phone, then by e-mail. An existing contact is linked and never changed. A new one gets the surname and name in capitals, without the \"@\" new owners get.")}>
            {t("Buyer")}
          </SectionTitle>
          {existing ? (
            <Callout tone="neutral" title={`${t("Existing contact")}: ${prepared.contact.existing_name ?? existing}`}>
              {prepared.contact.existing_requests.length ? (
                <div className="mt-1 flex flex-col gap-1">
                  <span>{tn(prepared.contact.existing_requests.length, "{n} other request:", "{n} other requests:")}</span>
                  {prepared.contact.existing_requests.map((r) => (
                    <button
                      key={r.id}
                      type="button"
                      onClick={() => openExternal(r.url)}
                      className="flex min-w-0 items-center gap-1.5 text-left text-fg underline-offset-2 hover:underline"
                    >
                      <ExternalLink className="size-3.5 shrink-0" aria-hidden />
                      <span className="truncate">
                        {[r.summary, r.status, r.agent, formatDate(r.created)].filter(Boolean).join(" · ")}
                      </span>
                    </button>
                  ))}
                </div>
              ) : (
                t("Linked unchanged.")
              )}
            </Callout>
          ) : (
            <div className="grid gap-x-5 gap-y-4 sm:grid-cols-3">
              <TextInput label={t("Last name")} value={lastName} onChange={setLastName} />
              <TextInput label={t("First name")} value={firstName} onChange={setFirstName} />
              <Choice
                label={t("Salutation")}
                value={gender ?? "none"}
                options={[
                  { id: "male", label: "Κύριε" },
                  { id: "female", label: "Κυρία" },
                  { id: "none", label: "Άνευ" },
                ]}
                onChange={(id) => setGender(id === "none" ? null : (id as "male" | "female"))}
              />
              <TextInput label={t("Phone")} value={draft.phone ?? ""} onChange={(v) => set({ phone: v.replace(/[^\d+]/g, "") || null })} />
              <TextInput label={t("E-mail")} value={draft.email ?? ""} onChange={(v) => set({ email: v.trim() || null })} className="sm:col-span-2" />
            </div>
          )}
        </div>

        <div className="flex flex-col gap-4 border-t border-line-subtle pt-5">
          <SectionTitle>{t("What they are looking for")}</SectionTitle>
          <div className="flex flex-wrap items-center gap-3">
            <SegmentedControl
              aria-label={t("Purpose")}
              selectedKeys={[draft.listing_type]}
              onSelectionChange={(keys) => {
                const next = [...keys][0] as "sale" | "rent" | undefined;
                if (next) set({ listing_type: next, pets: next === "sale" ? null : draft.pets });
              }}
            >
              <Segment id="sale">{t("Buy")}</Segment>
              <Segment id="rent">{t("Rent")}</Segment>
            </SegmentedControl>
            <SegmentedControl
              aria-label={t("Category")}
              selectedKeys={[category]}
              onSelectionChange={(keys) => {
                const next = [...keys][0] as Category | undefined;
                const first = Object.keys(types).find((k) => types[k].category === next);
                if (next && first && next !== category) set({ property_types: [first] });
              }}
            >
              {CATEGORIES.map((c) => (
                <Segment key={c} id={c}>
                  {c === "residential" ? t("Home") : c === "commercial" ? t("Commercial") : t("Land")}
                </Segment>
              ))}
            </SegmentedControl>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {Object.entries(types)
              .filter(([, v]) => v.category === category)
              .map(([key, v]) => (
                <PillToggle
                  key={key}
                  isSelected={draft.property_types.includes(key)}
                  onChange={(on) => {
                    const next = on ? [...draft.property_types, key] : draft.property_types.filter((k) => k !== key);
                    if (next.length) set({ property_types: next });
                  }}
                >
                  {v.label}
                </PillToggle>
              ))}
          </div>
          <div className="grid gap-x-5 gap-y-4 sm:grid-cols-2">
            <RangeField
              label={t("Price")}
              min={draft.price_min}
              max={draft.price_max}
              formatOptions={euro}
              onChange={(min, max) => set({ price_min: min, price_max: max })}
            />
            <RangeField
              label={t("Size")}
              min={draft.size_min}
              max={draft.size_max}
              formatOptions={sqm}
              onChange={(min, max) => set({ size_min: min, size_max: max })}
            />
          </div>
          <AreaPicker value={areas} onChange={setAreas} info={t("Every area the request names, matched to the CRM's own list.")} />
        </div>

        <div className="flex flex-col gap-4 border-t border-line-subtle pt-5">
          <SectionTitle>{t("Details")}</SectionTitle>
          <div className="grid grid-cols-2 gap-x-5 gap-y-4 sm:grid-cols-4">
            {category === "residential" ? (
              <>
                <NumberInput label={t("Bedrooms from")} value={draft.bedrooms_min ?? NaN} minValue={0} onChange={(v) => set({ bedrooms_min: Number.isNaN(v) ? null : v })} />
                <NumberInput label={t("Bathrooms from")} value={draft.bathrooms_min ?? NaN} minValue={0} onChange={(v) => set({ bathrooms_min: Number.isNaN(v) ? null : v })} />
              </>
            ) : null}
            <NumberInput
              label={t("Built from")}
              value={draft.year_min ?? NaN}
              minValue={1900}
              maxValue={2100}
              formatOptions={{ useGrouping: false }}
              onChange={(v) => set({ year_min: Number.isNaN(v) ? null : v })}
            />
            {category !== "land" ? (
              <NumberInput
                label={t("Floor from")}
                info={t("0 = ground floor, -1 = basement.")}
                value={draft.floor_min ?? NaN}
                minValue={-1}
                onChange={(v) => set({ floor_min: Number.isNaN(v) ? null : v })}
              />
            ) : null}
          </div>
          <div className="flex flex-wrap gap-1.5">
            {EXTRAS.filter((x) => x !== "pets" || draft.listing_type === "rent").map((x: Extra) => (
              <PillToggle key={x} isSelected={!!draft[x]} onChange={(on) => set({ [x]: on || null })}>
                {extraLabels[x]}
              </PillToggle>
            ))}
          </div>
        </div>

        <div className="flex flex-col gap-4 border-t border-line-subtle pt-5">
          <SectionTitle>{t("In the CRM")}</SectionTitle>
          <div className="grid gap-x-5 gap-y-4 sm:grid-cols-2">
            <Choice
              label={t("Agent")}
              info={t("Automatic: saved for ΓΡΑΜΜΑΤΕΑΣ, then moved to the agent who has the most of its matching listings.")}
              value={agentId}
              options={[
                { id: AUTO, label: t("Automatic") },
                ...(meta?.agents ?? []).map((a) => ({ id: String(a.id), label: a.name })),
              ]}
              onChange={setAgentId}
            />
            <Choice
              label={t("Status")}
              value={statusId}
              options={(meta?.statuses ?? []).map((s) => ({ id: String(s.id), label: s.name }))}
              onChange={setStatusId}
            />
          </div>
          <TextAreaInput
            label={t("My notes")}
            info={t("The request's ΣΗΜΕΙΩΣΕΙΣ ΜΟΥ: where it came from and the buyer's message.")}
            rows={5}
            value={draft.notes}
            onChange={(v) => set({ notes: v })}
          />
        </div>
      </Panel>
    );
  }

  return (
    <Panel
      className="mx-auto w-full max-w-3xl"
      title={t("New buyer request")}
      info={t("Paste a Spitogatos request e-mail or notes from a call. The contact, what they want, the areas and the message are read, you check them, and the request is saved in the CRM with its matching listings.")}
      footer={
        <div className="flex justify-end">
          <Button size="sm" variant="primary" isDisabled={!text.trim() || reading} isPending={reading} onPress={read} startContent={<ScanText className="size-4" />}>
            {t("Read request")}
          </Button>
        </div>
      }
    >
      {meta?.dry_run ? <Callout tone="warning" title={t("Dry run is on: nothing is saved in the CRM.")} /> : null}
      <TextAreaInput
        aria-label={t("Request text")}
        rows={12}
        value={text}
        onChange={setText}
        placeholder={t("Paste the request here, e.g. the Spitogatos e-mail, or: wants a 3-bedroom in Χαλάνδρι up to 350k, Μαρία 69…")}
        autoFocus
      />
    </Panel>
  );
}

function SavedView({
  saved,
  position,
  onNext,
  onNew,
  onDelete,
}: {
  saved: Saved;
  position: string | null;
  onNext: (() => void) | null;
  onNew: () => void;
  onDelete: () => void;
}) {
  const { t, tn, tx } = useT();
  const agent = saved.agent;
  return (
    <Panel
      className="mx-auto w-full max-w-4xl"
      title={saved.ours ? t("Request saved") : t("Saved before")}
      subtitle={[`${t("Request")} ${saved.requestId}`, position].filter(Boolean).join(" · ")}
      actions={
        <>
          <Button size="sm" variant="secondary" onPress={() => openExternal(saved.url)} startContent={<ExternalLink className="size-4" />}>
            {t("Open in CRM")}
          </Button>
          {onNext ? (
            <Button size="sm" variant="primary" onPress={onNext} endContent={<ArrowRight className="size-4" />}>
              {t("Next request")}
            </Button>
          ) : (
            <Button size="sm" variant="primary" onPress={onNew} startContent={<Plus className="size-4" />}>
              {t("New request")}
            </Button>
          )}
        </>
      }
      footer={
        saved.ours ? (
          <div className="flex items-center justify-between gap-3">
            <span className="text-[13px] text-fg-muted">
              {saved.contactCreated ? t("A new contact was created for the buyer.") : t("Linked to the buyer's existing contact.")}
            </span>
            <HoldButton size="sm" variant="danger" onConfirm={onDelete} hint={t("Hold to delete")} confirmedContent={t("Deleted")}>
              {t("Delete request")}
            </HoldButton>
          </div>
        ) : undefined
      }
    >
      {saved.warnings.map((w, i) => (
        <Callout key={i} tone="warning" title={tx(w)} />
      ))}
      {agent?.name ? (
        <div className="flex items-center gap-2 text-sm">
          <UserRound className="size-4 shrink-0 text-fg-subtle" aria-hidden />
          <span className="font-medium">{agent.name}</span>
          <span className="text-fg-muted">
            {agent.reason === "matches"
              ? tn(agent.matches, "has {n} of the matching listings", "has {n} of the matching listings")
              : agent.reason === "secretary"
                ? t("no matching listings yet")
                : t("chosen")}
          </span>
        </div>
      ) : null}
      <div className="flex flex-col gap-3">
        <SectionTitle info={t("The CRM's own matching for this request (Ακίνητα που ταιριάζουν), newest first.")}>
          {tn(saved.matches.length, "{n} matching listing", "{n} matching listings")}
        </SectionTitle>
        {saved.matches.length ? (
          <ul className="flex flex-col divide-y divide-line-subtle overflow-hidden rounded-[12px] border border-line-subtle">
            {saved.matches.map((m) => (
              <li key={m.id}>
                <button
                  type="button"
                  onClick={() => openExternal(m.url)}
                  className="flex w-full items-center gap-3 px-3 py-2.5 text-left outline-none transition-[background-color] duration-150 ease-out hover:bg-surface focus-visible:bg-surface"
                >
                  <span className="h-12 w-16 shrink-0 overflow-hidden rounded-[8px] bg-surface">
                    {m.photo ? <img src={m.photo} alt="" loading="lazy" className="size-full object-cover" /> : null}
                  </span>
                  <span className="flex min-w-0 flex-1 flex-col">
                    <span className="truncate text-sm font-medium">
                      {[m.code, m.type, m.place].filter(Boolean).join(" · ")}
                    </span>
                    <span className="truncate text-[13px] text-fg-muted">{[m.address, m.status].filter(Boolean).join(" · ")}</span>
                  </span>
                  <span className="flex shrink-0 flex-col items-end text-sm tabular-nums">
                    <span className="font-medium">{formatPrice(m.price)}</span>
                    <span className="text-[13px] text-fg-muted">{formatSize(m.size)}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-fg-muted">{t("The CRM has no matching listings for this request right now.")}</p>
        )}
      </div>
    </Panel>
  );
}
