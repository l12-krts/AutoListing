import { Button } from "krts.ui";
import { MapPin, Plus } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api } from "../lib/api";
import { useT } from "../lib/i18n";
import type { Area } from "../lib/types";
import { useApp } from "./AppContext";
import { ChipList, ComboField } from "./ui";

const areaKey = (a: Area) => String(a.crm_location_id ?? a.label);

interface Props {
  value: Area[];
  onChange: (areas: Area[]) => void;
  info?: ReactNode;
  /** Buttons shown next to the "Nearby" suggestions (e.g. preset areas, clear). */
  extra?: ReactNode;
}

/** Search areas from the CRM's own location list, so every result maps 1:1 to the CRM. */
export function AreaPicker({ value, onChange, info, extra }: Props) {
  const { meta, showError } = useApp();
  const { t } = useT();
  const [input, setInput] = useState("");
  const [items, setItems] = useState<Area[]>([]);
  const [loading, setLoading] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  const seq = useRef(0);

  useEffect(() => {
    window.clearTimeout(timer.current);
    const q = input.trim();
    if (q.length < 2) {
      setItems([]);
      setLoading(false);
      return;
    }
    // Wait until typing pauses before asking the CRM.
    timer.current = window.setTimeout(async () => {
      const mine = ++seq.current;
      setLoading(true);
      try {
        const res = await api.locations(q);
        if (mine === seq.current) setItems(res);
      } catch (err) {
        showError(err);
      } finally {
        if (mine === seq.current) setLoading(false);
      }
    }, 1200);
  }, [input, showError]);

  const add = (area: Area) => {
    if (!value.some((a) => areaKey(a) === areaKey(area))) onChange([...value, area]);
  };

  const onPick = (key: string) => {
    const area = items.find((a) => areaKey(a) === key);
    if (area) add(area);
    setInput("");
    setItems([]);
  };

  const quickAdd = async (name: string) => {
    try {
      const res = await api.locations(name);
      const city = res.find((a) => !a.district_id && a.name === name) || res[0];
      if (city) add(city);
    } catch (err) {
      showError(err);
    }
  };

  const suggestions = (meta?.default_areas || []).filter((name) => !value.some((a) => a.name === name));

  return (
    <div className="flex flex-col gap-2.5">
      <ComboField
        label={t("Areas")}
        info={info}
        placeholder={t("Type an area, e.g. Χαλάνδρι, Κηφισιά…")}
        items={items}
        itemKey={areaKey}
        itemText={(a) => a.label}
        renderItem={(a) => (
          <span className="flex min-w-0 flex-col">
            <span className="truncate">{a.label}</span>
            {a.county ? <span className="truncate text-xs text-fg-muted">{a.county}</span> : null}
          </span>
        )}
        inputValue={input}
        onInputChange={setInput}
        onPick={onPick}
        loading={loading}
        emptyText={loading ? t("Searching…") : input.trim().length < 2 ? t("Type at least 2 letters") : t("No matching area")}
      />

      {value.length > 0 ? (
        <ChipList
          aria-label={t("Selected areas")}
          items={value}
          itemKey={areaKey}
          itemText={(a) => a.label}
          renderItem={(a) => (
            <>
              <MapPin className="size-3.5 shrink-0 text-fg-subtle" aria-hidden />
              <span className="truncate">{a.label}</span>
              {a.county ? <span className="truncate text-xs text-fg-subtle">{a.county}</span> : null}
            </>
          )}
          onRemove={(keys) => onChange(value.filter((a) => !keys.has(areaKey(a))))}
        />
      ) : null}

      {suggestions.length > 0 || extra ? (
        <div className="flex flex-wrap items-center gap-1.5">
          {suggestions.length > 0 ? <span className="mr-0.5 text-xs text-fg-subtle">{t("Nearby:")}</span> : null}
          {suggestions.map((name) => (
            <Button key={name} size="xs" variant="ghost" onPress={() => quickAdd(name)} startContent={<Plus className="size-3.5" />}>
              {name}
            </Button>
          ))}
          {extra ? <div className="ml-auto flex items-center gap-1.5">{extra}</div> : null}
        </div>
      ) : null}
    </div>
  );
}
