import { Button, Card, Checkbox, Description, Disclosure, Label, NumberField, Separator, ToggleButton, ToggleButtonGroup } from "@heroui/react";
import { Building2, Home, LandPlot, Sparkles } from "lucide-react";
import { motion } from "motion/react";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import type { Category, SearchCriteria, Source, Transaction } from "../lib/types";
import { useApp } from "./AppContext";
import { AreaPicker } from "./AreaPicker";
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

interface Props {
  onStart: (criteria: SearchCriteria) => Promise<void>;
  busy: boolean;
}

export function SearchForm({ onStart, busy }: Props) {
  const { meta } = useApp();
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
  const canStart = c.areas.length > 0 && c.sources.length > 0 && !busy;

  return (
    <motion.div initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.35 }}>
      <Card className="mx-auto w-full max-w-3xl">
        <Card.Header>
          <Card.Title>What are you looking for?</Card.Title>
          <Card.Description>
            AutoListing searches xe.gr and spitogatos.gr, keeps only ads posted by private owners and prepares them
            for your CRM.
          </Card.Description>
        </Card.Header>
        <Card.Content className="flex flex-col gap-6">
          <div className="flex flex-wrap gap-6">
            <div className="flex flex-col gap-1.5">
              <Label>Purpose</Label>
              <ToggleButtonGroup
                selectionMode="single"
                disallowEmptySelection
                selectedKeys={[c.transaction]}
                onSelectionChange={(keys) => set({ transaction: [...keys][0] as Transaction })}
              >
                <ToggleButton id="sale">For sale</ToggleButton>
                <ToggleButton id="rent">
                  <ToggleButtonGroup.Separator />
                  For rent
                </ToggleButton>
              </ToggleButtonGroup>
            </div>
            <div className="flex flex-col gap-1.5">
              <Label>Property</Label>
              <ToggleButtonGroup
                selectionMode="single"
                disallowEmptySelection
                selectedKeys={[c.category]}
                onSelectionChange={(keys) => set({ category: [...keys][0] as Category, property_types: [] })}
              >
                <ToggleButton id="residential">
                  <Home className="size-4" />
                  Homes
                </ToggleButton>
                <ToggleButton id="commercial">
                  <ToggleButtonGroup.Separator />
                  <Building2 className="size-4" />
                  Commercial
                </ToggleButton>
                <ToggleButton id="land">
                  <ToggleButtonGroup.Separator />
                  <LandPlot className="size-4" />
                  Land
                </ToggleButton>
              </ToggleButtonGroup>
            </div>
          </div>

          {types.length > 0 ? (
            <div className="flex flex-col gap-1.5">
              <Label>Type</Label>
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
              <Description>Leave empty to include every type.</Description>
            </div>
          ) : null}

          <AreaPicker value={c.areas} onChange={(areas) => set({ areas })} />

          <Separator />

          <div className="grid gap-5 sm:grid-cols-2">
            <RangeField
              label="Price"
              min={c.price_min}
              max={c.price_max}
              formatOptions={euro}
              step={5000}
              onChange={(price_min, price_max) => set({ price_min, price_max })}
            />
            <RangeField
              label="Size"
              min={c.size_min}
              max={c.size_max}
              formatOptions={sqm}
              step={5}
              onChange={(size_min, size_max) => set({ size_min, size_max })}
            />
            {c.category === "residential" ? (
              <>
                <RangeField
                  label="Bedrooms"
                  min={c.bedrooms_min}
                  max={c.bedrooms_max}
                  maxValue={20}
                  onChange={(bedrooms_min, bedrooms_max) => set({ bedrooms_min, bedrooms_max })}
                />
                <RangeField
                  label="Bathrooms (at least)"
                  min={c.bathrooms_min}
                  single
                  maxValue={10}
                  onChange={(bathrooms_min) => set({ bathrooms_min })}
                />
              </>
            ) : null}
          </div>

          <Disclosure>
            <Disclosure.Heading>
              <Button slot="trigger" variant="ghost" size="sm">
                More options
                <Disclosure.Indicator />
              </Button>
            </Disclosure.Heading>
            <Disclosure.Content>
              <Disclosure.Body className="grid gap-5 pt-3 sm:grid-cols-2">
                {c.category !== "land" ? (
                  <RangeField
                    label="Built after (year)"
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
                  <Label>Stop after this many private listings per site</Label>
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
            <Label>Search on</Label>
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
          <p className="text-sm text-muted">Only private owners. No realtors, no agencies.</p>
          <Button size="lg" isDisabled={!canStart} isPending={busy} onPress={() => onStart(c)}>
            <Sparkles className="size-5" />
            Find private listings
          </Button>
        </Card.Footer>
      </Card>
    </motion.div>
  );
}
