import { Button, Checkbox, Disclosure, Segment, SegmentedControl } from "krts.ui";
import { Building2, Home, LandPlot, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { useT, type Lang } from "../lib/i18n";
import type { Area, Category, SearchCriteria, Source, Transaction } from "../lib/types";
import { useApp } from "./AppContext";
import { AreaPicker } from "./AreaPicker";
import { RangeField } from "./RangeField";
import { Choice, InfoTip, NumberInput, Panel, PillToggle, SectionTitle, warnToast } from "./ui";

const STORAGE_KEY = "autolisting.criteria";

export const DEFAULT_CRITERIA: SearchCriteria = {
  transaction: "sale",
  category: "residential",
  property_types: [],
  areas: [],
  price_min: null,
  price_max: null,
  size_min: null,
  size_max: null,
  bedrooms_min: null,
  bedrooms_max: null,
  bathrooms_min: null,
  year_min: null,
  floor_min: null,
  floor_max: null,
  // Fresh ads by default: far fewer pages to read, so xe.gr is much less likely to block the search.
  posted_within_days: 30,
  include_changed: true,
  sources: ["xe", "spitogatos"],
  max_results: 100,
};

function loadCriteria(): SearchCriteria {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) return { ...DEFAULT_CRITERIA, ...JSON.parse(raw) };
  } catch {
    /* ignore */
  }
  return DEFAULT_CRITERIA;
}

const euro: Intl.NumberFormatOptions = { style: "currency", currency: "EUR", maximumFractionDigits: 0 };
const sqm: Intl.NumberFormatOptions = { style: "unit", unit: "meter", maximumFractionDigits: 0 };

const SOURCES: { id: Source; label: string }[] = [
  { id: "xe", label: "xe.gr" },
  { id: "spitogatos", label: "spitogatos.gr" },
];

const ANY = "any";

/** -1 = basement, 0 = ground floor, 1…12 (12 = 12th and above). */
function floorLabel(n: number, lang: Lang): string {
  if (lang === "el") return n === -1 ? "Υπόγειο" : n === 0 ? "Ισόγειο" : n === 12 ? "12ος+" : `${n}ος`;
  if (n === -1) return "Basement";
  if (n === 0) return "Ground floor";
  const suffix = n % 10 === 1 && n !== 11 ? "st" : n % 10 === 2 && n !== 12 ? "nd" : n % 10 === 3 && n !== 13 ? "rd" : "th";
  return `${n}${suffix} floor${n === 12 ? "+" : ""}`;
}

const FLOORS = Array.from({ length: 14 }, (_, i) => i - 1);
const POSTED_WITHIN = [1, 3, 7, 14, 30, 90];

interface Props {
  onStart: (criteria: SearchCriteria) => Promise<void>;
  busy: boolean;
}

// Preset areas. Write each name as the CRM writes it (type it in the Areas box to see).
// `city` is only needed for a neighbourhood, to pick the right one.
const PRESET_AREAS: { name: string; city?: string }[] = [
  { name: "Χαλάνδρι" },
  { name: "Βριλήσσια" },
  { name: "Αγία Παρασκευή" },
  { name: "Γέρακας" },
  { name: "Παλαιό Ψυχικό" },
  { name: "Νέο Ψυχικό" },
  { name: "Φιλοθέη" },
  { name: "Πολύδροσο", city: "Μαρούσι" },
  { name: "Παράδεισος", city: "Μαρούσι" },
];

/** "Παλαιό Ψυχικό" → "ΠΑΛΑΙΟ ΨΥΧΙΚΟ", so accents and capitals do not matter. */
const fold = (s?: string | null) => (s || "").normalize("NFD").replace(/\p{M}/gu, "").toUpperCase().trim();

export function SearchForm({ onStart, busy }: Props) {
  const { meta, showError } = useApp();
  const { t, tn, lang } = useT();
  const [c, setC] = useState<SearchCriteria>(loadCriteria);
  const [addingPresets, setAddingPresets] = useState(false);
  const set = (patch: Partial<SearchCriteria>) => setC((prev) => ({ ...prev, ...patch }));

  // First run: start with Χαλάνδρι, the office's home area.
  useEffect(() => {
    if (c.areas.length > 0) return;
    api
      .locations("Χαλάνδρι")
      .then((res) => {
        const city = res.find((a) => !a.district_id && a.name === "Χαλάνδρι");
        if (city) setC((prev) => (prev.areas.length ? prev : { ...prev, areas: [city] }));
      })
      .catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(c));
    } catch {
      /* ignore */
    }
  }, [c]);

  const types = meta?.property_types?.[c.category] || [];
  const floorOptions = (anyLabel: string) => [
    { id: ANY, label: anyLabel },
    ...FLOORS.map((n) => ({ id: String(n), label: floorLabel(n, lang) })),
  ];
  const postedOptions = [
    { id: ANY, label: t("Any time") },
    ...POSTED_WITHIN.map((d) => ({
      id: String(d),
      label: d === 1 ? t("Last 24 hours") : d === 90 ? t("Last 3 months") : t("Last {n} days", { n: d }),
    })),
  ];
  const toNumber = (id: string) => (id === ANY ? null : Number(id));

  const addPresetAreas = async () => {
    setAddingPresets(true);
    const found: Area[] = [];
    const missing: string[] = [];
    try {
      for (const preset of PRESET_AREAS) {
        const results = await api.locations(preset.name);
        const area = results.find(
          (a) => fold(a.name) === fold(preset.name) && (!preset.city || fold(a.city) === fold(preset.city)),
        );
        if (area) found.push(area);
        else missing.push(preset.city ? `${preset.name} (${preset.city})` : preset.name);
      }
    } catch (err) {
      showError(err);
      return;
    } finally {
      setAddingPresets(false);
    }
    // Adds to the areas already chosen and skips ones that are already there.
    setC((prev) => ({
      ...prev,
      areas: [...prev.areas, ...found.filter((a) => !prev.areas.some((b) => b.crm_location_id === a.crm_location_id))],
    }));
    if (missing.length) warnToast(t("Not found in the CRM: {names}", { names: missing.join(", ") }));
  };

  const canStart = c.areas.length > 0 && c.sources.length > 0 && !busy;
  const summary = [
    c.transaction === "sale" ? t("For sale") : t("For rent"),
    c.category === "residential" ? t("Homes") : c.category === "commercial" ? t("Commercial") : t("Land"),
    tn(c.areas.length, "{n} area", "{n} areas"),
  ].join(" · ");

  return (
    <Panel
      className="mx-auto w-full max-w-3xl"
      title={t("Find private listings")}
      info={t("AutoListing searches xe.gr and spitogatos.gr, keeps only ads posted by private owners and prepares them for your CRM.")}
      footer={
        <div className="flex flex-col-reverse items-stretch gap-3 sm:flex-row sm:items-center sm:justify-between">
          <span className="text-sm text-fg-muted">{summary}</span>
          <Button
            variant="primary"
            size="md"
            isDisabled={!canStart}
            isPending={busy}
            onPress={() => onStart(c)}
            startContent={<Sparkles className="size-[18px]" />}
          >
            {t("Find private listings")}
          </Button>
        </div>
      }
    >
      <div className="flex flex-wrap gap-x-8 gap-y-4">
        <div className="flex flex-col gap-1.5">
          <span className="text-[13px] font-medium text-fg-muted">{t("Purpose")}</span>
          <SegmentedControl
            aria-label={t("Purpose")}
            selectedKeys={[c.transaction]}
            onSelectionChange={(keys) => {
              const next = [...keys][0];
              if (next) set({ transaction: next as Transaction });
            }}
          >
            <Segment id="sale">{t("For sale")}</Segment>
            <Segment id="rent">{t("For rent")}</Segment>
          </SegmentedControl>
        </div>
        <div className="flex flex-col gap-1.5">
          <span className="text-[13px] font-medium text-fg-muted">{t("Property")}</span>
          <SegmentedControl
            aria-label={t("Property")}
            selectedKeys={[c.category]}
            onSelectionChange={(keys) => {
              const next = [...keys][0];
              if (next) set({ category: next as Category, property_types: [] });
            }}
          >
            <Segment id="residential">
              <Home className="hidden size-4 sm:block" />
              {t("Homes")}
            </Segment>
            <Segment id="commercial">
              <Building2 className="hidden size-4 sm:block" />
              {t("Commercial")}
            </Segment>
            <Segment id="land">
              <LandPlot className="hidden size-4 sm:block" />
              {t("Land")}
            </Segment>
          </SegmentedControl>
        </div>
      </div>

      {types.length > 0 ? (
        <div role="group" aria-label={t("Type")} className="flex flex-col gap-2">
          <div className="flex items-center gap-1">
            <span className="text-[13px] font-medium text-fg-muted">{t("Type")}</span>
            <InfoTip>{t("Leave empty to include every type.")}</InfoTip>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {types.map((type) => (
              <PillToggle
                key={type.value}
                isSelected={c.property_types.includes(type.value)}
                onChange={(on) =>
                  set({
                    property_types: on ? [...c.property_types, type.value] : c.property_types.filter((x) => x !== type.value),
                  })
                }
              >
                {type.label}
              </PillToggle>
            ))}
          </div>
        </div>
      ) : null}

      <AreaPicker
        value={c.areas}
        onChange={(areas) => set({ areas })}
        info={t("Areas come from the CRM's own list, so every listing gets the right CRM location.")}
        extra={
          <>
            <Button size="xs" variant="secondary" onPress={addPresetAreas} isPending={addingPresets}>
              {t("Preset areas")}
            </Button>
            <Button size="xs" variant="ghost" isDisabled={c.areas.length === 0} onPress={() => set({ areas: [] })}>
              {t("Clear areas")}
            </Button>
          </>
        }
      />

      <div className="flex flex-col gap-4 border-t border-line-subtle pt-5">
        <SectionTitle>{t("Filters")}</SectionTitle>
        <div className="grid gap-x-5 gap-y-4 sm:grid-cols-2">
          <RangeField
            label={t("Price")}
            min={c.price_min}
            max={c.price_max}
            formatOptions={euro}
            step={5000}
            onChange={(price_min, price_max) => set({ price_min, price_max })}
          />
          <RangeField
            label={t("Size")}
            min={c.size_min}
            max={c.size_max}
            formatOptions={sqm}
            step={5}
            onChange={(size_min, size_max) => set({ size_min, size_max })}
          />
          {c.category === "residential" ? (
            <>
              <RangeField
                label={t("Bedrooms")}
                min={c.bedrooms_min}
                max={c.bedrooms_max}
                maxValue={20}
                onChange={(bedrooms_min, bedrooms_max) => set({ bedrooms_min, bedrooms_max })}
              />
              <RangeField
                label={t("Bathrooms (at least)")}
                min={c.bathrooms_min}
                single
                maxValue={10}
                onChange={(bathrooms_min) => set({ bathrooms_min })}
              />
            </>
          ) : null}
          {c.category !== "land" ? (
            <div role="group" aria-label={t("Floor")} className="flex min-w-0 flex-col gap-1.5">
              <span className="text-[13px] font-medium text-fg-muted">{t("Floor")}</span>
              <div className="flex items-center gap-2">
                <Choice
                  aria-label={t("Floor from")}
                  value={c.floor_min == null ? ANY : String(c.floor_min)}
                  options={floorOptions(t("From"))}
                  onChange={(id) => set({ floor_min: toNumber(id) })}
                  className="flex-1"
                />
                <span className="text-fg-subtle">–</span>
                <Choice
                  aria-label={t("Floor to")}
                  value={c.floor_max == null ? ANY : String(c.floor_max)}
                  options={floorOptions(t("To"))}
                  onChange={(id) => set({ floor_max: toNumber(id) })}
                  className="flex-1"
                />
              </div>
            </div>
          ) : null}
          <div className="flex min-w-0 flex-col gap-2.5">
            <Choice
              label={t("Ad posted")}
              info={t("Fresh ads mean far fewer pages to read, so xe.gr is much less likely to block the search.")}
              value={c.posted_within_days == null ? ANY : String(c.posted_within_days)}
              options={postedOptions}
              onChange={(id) => set({ posted_within_days: toNumber(id) })}
            />
            {c.posted_within_days != null ? (
              <div className="flex items-center gap-1">
                <Checkbox
                  className="text-sm"
                  isSelected={c.include_changed ?? true}
                  onChange={(on) => set({ include_changed: on })}
                >
                  {t("Also older ads that changed")}
                </Checkbox>
                <InfoTip>
                  {t("Ads posted earlier but changed in this period (e.g. a new price) update the CRM listing of the same property.")}
                </InfoTip>
              </div>
            ) : null}
          </div>
        </div>
      </div>

      <Disclosure title={<span className="text-sm">{t("More options")}</span>} className="-mt-1 border-t border-line-subtle">
        <div className="grid gap-x-5 gap-y-4 pt-1 sm:grid-cols-2">
          {c.category !== "land" ? (
            <RangeField
              label={t("Built after (year)")}
              min={c.year_min}
              single
              minValue={1900}
              maxValue={2100}
              formatOptions={{ useGrouping: false }}
              onChange={(year_min) => set({ year_min })}
            />
          ) : null}
          <NumberInput
            label={t("Listings per site")}
            info={t("The search stops after this many private listings on each site.")}
            value={c.max_results}
            minValue={1}
            maxValue={500}
            steppers
            onChange={(v) => set({ max_results: Number.isFinite(v) ? v : 100 })}
          />
        </div>
      </Disclosure>

      <div role="group" aria-label={t("Search on")} className="flex flex-col gap-2">
        <FieldLabelPlain>{t("Search on")}</FieldLabelPlain>
        <div className="flex flex-wrap gap-1.5">
          {SOURCES.map((s) => (
            <PillToggle
              key={s.id}
              isSelected={c.sources.includes(s.id)}
              onChange={(on) => set({ sources: on ? [...c.sources, s.id] : c.sources.filter((x) => x !== s.id) })}
            >
              {s.label}
            </PillToggle>
          ))}
        </div>
      </div>
    </Panel>
  );
}

/** A label for a group of controls (not a single input). */
function FieldLabelPlain({ children }: { children: string }) {
  return <span className="text-[13px] font-medium text-fg-muted">{children}</span>;
}

