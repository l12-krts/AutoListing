import { Badge, Button, HoldButton, Segment, SegmentedControl } from "krts.ui";
import { ArrowLeft, ExternalLink, Plus, ScanText, Sparkles } from "lucide-react";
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
const EXTRAS = ["parking", "elevator", "storage", "furnished", "pets"] as const;
type Extra = (typeof EXTRAS)[number];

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
  /** Created now by AutoRequest (can be deleted here); false: the same site request saved earlier. */
  ours: boolean;
  contactCreated?: boolean;
}

interface Props {
  /** autorequest: links waiting to be read, oldest first. */
  opened: OpenedRequest[];
  onTaken: () => void;
}

/** AutoRequest: a buyer's request (Spitogatos e-mail, call notes, an autorequest: link) → a CRM request + its matches. */
export function AutoRequest({ opened, onTaken }: Props) {
  const { showError } = useApp();
  const { t, tn, tx } = useT();
  const [meta, setMeta] = useState<RequestMeta | null>(null);
  const [step, setStep] = useState<"input" | "form" | "saved">("input");
  const [text, setText] = useState("");
  const [reading, setReading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [prepared, setPrepared] = useState<PreparedRequest | null>(null);
  const [draft, setDraft] = useState<RequestDraft | null>(null);
  const [areas, setAreas] = useState<Area[]>([]);
  const [lastName, setLastName] = useState("");
  const [firstName, setFirstName] = useState("");
  const [gender, setGender] = useState<"male" | "female" | null>(null);
  const [agentId, setAgentId] = useState<string | null>(null);
  const [statusId, setStatusId] = useState(String(ACTIVE));
  const [saved, setSaved] = useState<Saved | null>(null);
  const [dryRun, setDryRun] = useState(false);
  const toldWaiting = useRef(0);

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
    setAgentId(p.agent_id ? String(p.agent_id) : null);
    setStatusId(String(ACTIVE));
    setSaved(null);
    setDryRun(false);
    setStep("form");
  };

  const body = (p: PreparedRequest, d: RequestDraft, agent: string | null, status: string): SaveRequestBody => ({
    draft: d,
    locations: (p === prepared ? areas.map(toLocation) : p.locations),
    agent_id: Number(agent),
    status_id: Number(status),
    contact_id: p.contact.existing_id,
    last_name: p === prepared ? lastName : p.contact.last_name,
    first_name: p === prepared ? firstName : p.contact.first_name,
    gender: p === prepared ? gender : p.contact.gender,
  });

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
      });
      setStep("saved");
    } catch (err) {
      showError(err);
    } finally {
      setSaving(false);
    }
  };

  const read = async () => {
    setReading(true);
    try {
      load(await api.parseRequest(text));
    } catch (err) {
      showError(err);
    } finally {
      setReading(false);
    }
  };

  // An autorequest: link: read it; with an agent and nothing missing it is saved straight away, else the form waits.
  const takeLink = useCallback(
    async (link: OpenedRequest) => {
      setReading(true);
      try {
        const p = await api.requestFromLink(link);
        load(p);
        if (p.ready && p.agent_id) {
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
        } else if (p.duplicate) {
          warnToast(t("This request was saved before."));
        } else {
          warnToast(t("Check the request and choose an agent to save it."));
        }
      } catch (err) {
        showError(err);
      } finally {
        setReading(false);
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [showError, t],
  );

  useEffect(() => {
    if (!opened.length || reading || saving) return;
    if (step === "form") {
      // Not over a request being edited: it waits until that one is saved or left.
      if (toldWaiting.current !== opened.length) warnToast(t("A request link is waiting. Save or leave this request first."));
      toldWaiting.current = opened.length;
      return;
    }
    toldWaiting.current = 0;
    const [first] = opened;
    onTaken();
    void takeLink(first);
  }, [opened, reading, saving, step, onTaken, takeLink, t]);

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
      restart();
    } catch (err) {
      showError(err);
    }
  };

  const restart = () => {
    setStep("input");
    setText("");
    setPrepared(null);
    setDraft(null);
    setSaved(null);
    setDryRun(false);
  };

  if (step === "saved" && saved) return <SavedView saved={saved} onNew={restart} onDelete={remove} />;

  if (step === "form" && prepared && draft) {
    const set = (changes: Partial<RequestDraft>) => setDraft((d) => (d ? { ...d, ...changes } : d));
    const types = meta?.property_types ?? {};
    const category: Category = types[draft.property_types[0]]?.category ?? "residential";
    const needsSize = category === "residential" && Number(statusId) === ACTIVE && !draft.size_min;
    const canSave = !!agentId && areas.length > 0 && !needsSize && !saving && !prepared.duplicate;
    const existing = prepared.contact.existing_id;
    const extraLabels: Record<Extra, string> = {
      parking: t("Parking"),
      elevator: t("Elevator"),
      storage: t("Storage room"),
      furnished: t("Furnished"),
      pets: t("Pets allowed"),
    };
    const sourceLine = [
      draft.source === "spitogatos" ? "Spitogatos" : draft.source === "link" ? t("Link") : t("Notes"),
      draft.source_code ? `${t("code")} ${draft.source_code}` : null,
      draft.submitted ? formatDate(draft.submitted) : null,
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
            <Button size="sm" variant="ghost" onPress={restart} startContent={<ArrowLeft className="size-4" />}>
              {t("Back")}
            </Button>
            <div className="flex flex-col items-stretch gap-2 sm:flex-row sm:items-center">
              {needsSize ? <span className="text-[13px] text-fg-muted">{t("An active home request needs the smallest size.")}</span> : null}
              {!agentId ? <span className="text-[13px] text-fg-muted">{t("Choose an agent.")}</span> : null}
              <Button
                size="sm"
                variant="primary"
                isDisabled={!canSave}
                isPending={saving}
                onPress={() => save(body(prepared, draft, agentId, statusId))}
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
            title={t("This request was saved before.")}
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
          <SectionTitle info={t("Found by phone, then by e-mail. An existing contact is linked and never changed. A new one is named like new owners: \"@\" and the surname in capitals.")}>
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
              placeholder={t("Choose…")}
              value={agentId}
              options={(meta?.agents ?? []).map((a) => ({ id: String(a.id), label: a.name }))}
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

function SavedView({ saved, onNew, onDelete }: { saved: Saved; onNew: () => void; onDelete: () => void }) {
  const { t, tn, tx } = useT();
  return (
    <Panel
      className="mx-auto w-full max-w-4xl"
      title={saved.ours ? t("Request saved") : t("Saved before")}
      subtitle={`${t("Request")} ${saved.requestId}`}
      actions={
        <>
          <Button size="sm" variant="secondary" onPress={() => openExternal(saved.url)} startContent={<ExternalLink className="size-4" />}>
            {t("Open in CRM")}
          </Button>
          <Button size="sm" variant="primary" onPress={onNew} startContent={<Plus className="size-4" />}>
            {t("New request")}
          </Button>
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
