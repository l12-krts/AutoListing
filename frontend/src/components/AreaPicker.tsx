import { Button, Collection, ComboBox, EmptyState, Input, Label, ListBox, Spinner, Tag, TagGroup } from "@heroui/react";
import { MapPin, Plus } from "lucide-react";
import { useEffect, useRef, useState, type Key } from "react";
import { api } from "../lib/api";
import { useT } from "../lib/i18n";
import type { Area } from "../lib/types";
import { useApp } from "./AppContext";

const areaKey = (a: Area) => String(a.crm_location_id ?? a.label);

interface Props {
  value: Area[];
  onChange: (areas: Area[]) => void;
}

/** Search areas from the CRM's own location list, so every result maps 1:1 to the CRM. */
export function AreaPicker({ value, onChange }: Props) {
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
      return;
    }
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

  const onSelect = (key: Key | null) => {
    if (key == null) return;
    const area = items.find((a) => areaKey(a) === String(key));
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
    <div className="flex flex-col gap-3">
      <ComboBox
        allowsEmptyCollection
        menuTrigger="input"
        inputValue={input}
        onInputChange={setInput}
        selectedKey={null}
        onSelectionChange={onSelect}
        defaultFilter={() => true}
        fullWidth
      >
        <Label>{t("Areas")}</Label>
        <ComboBox.InputGroup>
          <Input placeholder={t("Type an area, e.g. Χαλάνδρι, Κηφισιά, Άνω Πατήσια…")} />
          {/* The trigger must stay the last child: InputGroup renders the input inside it, so swapping it for
              a spinner while searching remounted the input and the typing field lost focus. */}
          <ComboBox.Trigger>{loading ? <Spinner size="sm" /> : undefined}</ComboBox.Trigger>
        </ComboBox.InputGroup>
        <ComboBox.Popover>
          <ListBox renderEmptyState={() => <EmptyState>{loading ? t("Searching…") : t("No matching area")}</EmptyState>}>
            <Collection items={items}>
              {(item) => (
                <ListBox.Item id={areaKey(item)} textValue={item.label}>
                  <div className="flex flex-col">
                    <span>{item.label}</span>
                    <span className="text-xs text-muted">{item.county}</span>
                  </div>
                  <ListBox.ItemIndicator />
                </ListBox.Item>
              )}
            </Collection>
          </ListBox>
        </ComboBox.Popover>
      </ComboBox>

      {value.length > 0 ? (
        <TagGroup aria-label={t("Selected areas")} onRemove={(keys) => onChange(value.filter((a) => !keys.has(areaKey(a))))}>
          <TagGroup.List items={value}>
            {(area) => (
              <Tag id={areaKey(area)} textValue={area.label}>
                <MapPin className="size-3.5" />
                {area.label}
                {area.county ? <span className="text-xs text-muted">{area.county}</span> : null}
                <Tag.RemoveButton />
              </Tag>
            )}
          </TagGroup.List>
        </TagGroup>
      ) : null}

      {suggestions.length > 0 ? (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs text-muted">{t("Nearby:")}</span>
          {suggestions.map((name) => (
            <Button key={name} size="sm" variant="ghost" onPress={() => quickAdd(name)}>
              <Plus className="size-3.5" />
              {name}
            </Button>
          ))}
        </div>
      ) : null}
    </div>
  );
}
