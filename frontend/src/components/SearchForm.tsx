import { Button, Card, toast, Checkbox, Description, Disclosure, Label, NumberField, Separator, ToggleButton, ToggleButtonGroup } from "@heroui/react";
import { Building2, Home, LandPlot, Sparkles } from "lucide-react";
import { motion } from "motion/react";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { useT, type Lang } from "../lib/i18n";
import type { Area, Category, SearchCriteria, Source, Transaction } from "../lib/types";
import { useApp } from "./AppContext";
import { AreaPicker } from "./AreaPicker";
import { Choice } from "./Choice";
import { RangeField } from "./RangeField";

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

const SOURCES: { id: Source; label: string; hint: string }[] = [
  { id: "xe", label: "xe.gr", hint: "Χρυσή Ευκαιρία" },
  { id: "spitogatos", label: "spitogatos.gr", hint: "Σπιτόγατος" },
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
  const { t, lang } = useT();
  const [c, setC] = useState<SearchCriteria>(loadCriteria);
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
    const found: Area[] = [];
    const missing: string[] = [];
    for (const preset of PRESET_AREAS) {
      try {
        const results = await api.locations(preset.name);
        const area = results.find(
          (a) => fold(a.name) === fold(preset.name) && (!preset.city || fold(a.city) === fold(preset.city)),
        );
        if (area) found.push(area);
        else missing.push(preset.city ? `${preset.name} (${preset.city})` : preset.name);
      } catch (err) {
        showError(err);
        return;
      }
    }
    // Adds to the areas already chosen and skips ones that are already there.
    setC((prev) => ({
      ...prev,
      areas: [...prev.areas, ...found.filter((a) => !prev.areas.some((b) => b.crm_location_id === a.crm_location_id))],
    }));
    if (missing.length) toast.warning(t("Not found in the CRM: {names}", { names: missing.join(", ") }));
  };
  const canStart = c.areas.length > 0 && c.sources.length > 0 && !busy;

  return (
    <motion.div initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.35 }}>
      <Card className="mx-auto w-full max-w-3xl">
        <Card.Header>
          <Card.Title><h3>{t("Search private listings")}</h3></Card.Title>
          <Card.Description>
            {t("AutoListing searches xe.gr and spitogatos.gr, keeps only ads posted by private owners and prepares them for your CRM.")}
          </Card.Description>
        </Card.Header>
        <Card.Content className="flex flex-col gap-6">
          <div className="flex flex-wrap gap-6">
            <div className="flex flex-col gap-1.5">
              <Label>{t("Purpose")}</Label>
              <ToggleButtonGroup
                selectionMode="single"
                disallowEmptySelection
                selectedKeys={[c.transaction]}
                onSelectionChange={(keys) => set({ transaction: [...keys][0] as Transaction })}
              >
                <ToggleButton id="sale">{t("For sale")}</ToggleButton>
                <ToggleButton id="rent">
                  <ToggleButtonGroup.Separator />
                  {t("For rent")}
                </ToggleButton>
              </ToggleButtonGroup>
            </div>
            <div className="flex flex-col gap-1.5">
              <Label>{t("Property")}</Label>
              <ToggleButtonGroup
                selectionMode="single"
                disallowEmptySelection
                selectedKeys={[c.category]}
                onSelectionChange={(keys) => set({ category: [...keys][0] as Category, property_types: [] })}
              >
                <ToggleButton id="residential">
                  <Home className="size-4" />
                  {t("Homes")}
                </ToggleButton>
                <ToggleButton id="commercial">
                  <ToggleButtonGroup.Separator />
                  <Building2 className="size-4" />
                  {t("Commercial")}
                </ToggleButton>
                <ToggleButton id="land">
                  <ToggleButtonGroup.Separator />
                  <LandPlot className="size-4" />
                  {t("Land")}
                </ToggleButton>
              </ToggleButtonGroup>
            </div>
          </div>

          {types.length > 0 ? (
            <div className="flex flex-col gap-1.5">
              <Label>{t("Type")}</Label>
              <ToggleButtonGroup
                selectionMode="multiple"
                isDetached
                size="sm"
                className="flex-wrap"
                selectedKeys={c.property_types}
                onSelectionChange={(keys) => set({ property_types: [...keys].map(String) })}
              >
                {types.map((t) => (
                  <ToggleButton key={t.value} id={t.value}>
                    {t.label}
                  </ToggleButton>
                ))}
              </ToggleButtonGroup>
              <Description>{t("Leave empty to include every type.")}</Description>
            </div>
          ) : null}

          <AreaPicker value={c.areas} onChange={(areas) => set({ areas })} />
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="secondary" onPress={addPresetAreas}>{t("Preset Areas")}</Button>
            <Button size="sm" variant="ghost" isDisabled={c.areas.length === 0} onPress={() => set({ areas: [] })}>
              {t("Clear areas")}
            </Button>
          </div>

          <Separator />

          <div className="grid gap-5 sm:grid-cols-2">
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
              <div className="flex flex-col gap-1.5">
                <Label>{t("Floor")}</Label>
                <div className="flex items-center gap-2">
                  <Choice
                    aria-label={t("Floor from")}
                    value={c.floor_min == null ? ANY : String(c.floor_min)}
                    options={floorOptions(t("From"))}
                    onChange={(id) => set({ floor_min: toNumber(id) })}
                  />
                  <span className="text-muted">–</span>
                  <Choice
                    aria-label={t("Floor to")}
                    value={c.floor_max == null ? ANY : String(c.floor_max)}
                    options={floorOptions(t("To"))}
                    onChange={(id) => set({ floor_max: toNumber(id) })}
                  />
                </div>
              </div>
            ) : null}
            <div className="flex flex-col gap-3">
              <Choice
                label={t("Ad posted")}
                value={c.posted_within_days == null ? ANY : String(c.posted_within_days)}
                options={postedOptions}
                onChange={(id) => set({ posted_within_days: toNumber(id) })}
              />
              {c.posted_within_days != null ? (
                <Checkbox isSelected={c.include_changed ?? true} onChange={(on) => set({ include_changed: on })}>
                  <Checkbox.Content>
                    <Checkbox.Control>
                      <Checkbox.Indicator />
                    </Checkbox.Control>
                    {t("Also older ads that changed")}
                  </Checkbox.Content>
                  <Description>
                    {t("Ads posted earlier but changed in this period (e.g. a new price) update the CRM listing of the same property.")}
                  </Description>
                </Checkbox>
              ) : null}
            </div>
          </div>

          <Disclosure>
            <Disclosure.Heading>
              <Button slot="trigger" variant="ghost" size="sm">
                {t("More options")}
                <Disclosure.Indicator />
              </Button>
            </Disclosure.Heading>
            <Disclosure.Content>
              <Disclosure.Body className="grid gap-5 pt-3 sm:grid-cols-2">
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
                <NumberField
                  value={c.max_results}
                  minValue={1}
                  maxValue={500}
                  onChange={(v) => set({ max_results: Number.isFinite(v) ? v : 100 })}
                >
                  <Label>{t("Stop after this many private listings per site")}</Label>
                  <NumberField.Group>
                    <NumberField.DecrementButton />
                    <NumberField.Input />
                    <NumberField.IncrementButton />
                  </NumberField.Group>
                </NumberField>
              </Disclosure.Body>
            </Disclosure.Content>
          </Disclosure>

          <Separator />

          <div className="flex flex-col gap-2">
            <Label>{t("Search on")}</Label>
            <div className="flex flex-wrap gap-6">
              {SOURCES.map((s) => (
                <Checkbox
                  key={s.id}
                  isSelected={c.sources.includes(s.id)}
                  onChange={(on) =>
                    set({ sources: on ? [...c.sources, s.id] : c.sources.filter((x) => x !== s.id) })
                  }
                >
                  <Checkbox.Content>
                    <Checkbox.Control>
                      <Checkbox.Indicator />
                    </Checkbox.Control>
                    {s.label}
                  </Checkbox.Content>
                  <Description>{s.hint}</Description>
                </Checkbox>
              ))}
            </div>
          </div>
        </Card.Content>
        <Card.Footer className="flex flex-col items-stretch gap-2 sm:flex-row sm:items-center sm:justify-between">
          <Button size="lg" isDisabled={!canStart} isPending={busy} onPress={() => onStart(c)}>
            <Sparkles className="size-5" />
            {t("Find private listings")}
          </Button>
        </Card.Footer>
      </Card>
    </motion.div>
  );
}
