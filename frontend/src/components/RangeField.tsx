import type { ReactNode } from "react";
import { useT } from "../lib/i18n";
import { InfoTip, NumberInput } from "./ui";

interface Props {
  label: string;
  info?: ReactNode;
  min?: number | null;
  max?: number | null;
  onChange: (min: number | null, max: number | null) => void;
  formatOptions?: Intl.NumberFormatOptions;
  step?: number;
  minValue?: number;
  maxValue?: number;
  /** Show only an "at least" field. */
  single?: boolean;
}

const clean = (v: number) => (Number.isFinite(v) ? v : null);

/** "From – to" number fields under one label. */
export function RangeField({ label, info, min, max, onChange, formatOptions, step, minValue = 0, maxValue, single }: Props) {
  const { t } = useT();
  return (
    <div role="group" aria-label={label} className="flex min-w-0 flex-col gap-1.5">
      <div className="flex min-h-5 items-center gap-1">
        <span className="text-[13px] font-medium text-fg-muted">{label}</span>
        {info ? <InfoTip>{info}</InfoTip> : null}
      </div>
      <div className="flex items-center gap-2">
        <NumberInput
          aria-label={t("{label} from", { label })}
          value={min ?? NaN}
          onChange={(v) => onChange(clean(v), max ?? null)}
          formatOptions={formatOptions}
          step={step}
          minValue={minValue}
          maxValue={maxValue}
          placeholder={single ? t("Any") : t("From")}
          className="flex-1"
        />
        {single ? null : (
          <>
            <span className="text-fg-subtle">–</span>
            <NumberInput
              aria-label={t("{label} to", { label })}
              value={max ?? NaN}
              onChange={(v) => onChange(min ?? null, clean(v))}
              formatOptions={formatOptions}
              step={step}
              minValue={minValue}
              maxValue={maxValue}
              placeholder={t("To")}
              className="flex-1"
            />
          </>
        )}
      </div>
    </div>
  );
}
