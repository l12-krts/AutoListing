import { Label, NumberField } from "@heroui/react";
import { useT } from "../lib/i18n";

interface Props {
  label: string;
  min?: number | null;
  max?: number | null;
  onChange: (min: number | null, max: number | null) => void;
  formatOptions?: Intl.NumberFormatOptions;
  step?: number;
  minValue?: number;
  maxValue?: number;
  /** Show only a "from" field. */
  single?: boolean;
}

const clean = (v: number) => (Number.isFinite(v) ? v : null);

export function RangeField({ label, min, max, onChange, formatOptions, step, minValue = 0, maxValue, single }: Props) {
  const { t } = useT();
  return (
    <div className="flex flex-col gap-1.5">
      <Label>{label}</Label>
      <div className="flex items-center gap-2">
        <NumberField
          aria-label={t("{label} from", { label })}
          value={min ?? NaN}
          onChange={(v) => onChange(clean(v), max ?? null)}
          formatOptions={formatOptions}
          step={step}
          minValue={minValue}
          maxValue={maxValue}
          fullWidth
        >
          <NumberField.Group>
            <NumberField.Input placeholder={single ? t("Any") : t("From")} />
          </NumberField.Group>
        </NumberField>
        {single ? null : (
          <>
            <span className="text-muted">–</span>
            <NumberField
              aria-label={t("{label} to", { label })}
              value={max ?? NaN}
              onChange={(v) => onChange(min ?? null, clean(v))}
              formatOptions={formatOptions}
              step={step}
              minValue={minValue}
              maxValue={maxValue}
              fullWidth
            >
              <NumberField.Group>
                <NumberField.Input placeholder={t("To")} />
              </NumberField.Group>
            </NumberField>
          </>
        )}
      </div>
    </div>
  );
}
