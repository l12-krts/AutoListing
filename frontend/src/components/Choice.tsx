import { Label, ListBox, Select } from "@heroui/react";

export interface ChoiceOption {
  id: string;
  label: string;
}

interface Props {
  label?: string;
  "aria-label"?: string;
  value: string;
  options: ChoiceOption[];
  onChange: (id: string) => void;
}

/** A plain single-choice dropdown. */
export function Choice({ label, value, options, onChange, ...rest }: Props) {
  return (
    <Select
      fullWidth
      aria-label={rest["aria-label"]}
      value={value}
      onChange={(key) => key != null && onChange(String(key))}
    >
      {label ? <Label>{label}</Label> : null}
      <Select.Trigger>
        <Select.Value />
        <Select.Indicator />
      </Select.Trigger>
      <Select.Popover>
        <ListBox>
          {options.map((o) => (
            <ListBox.Item key={o.id} id={o.id} textValue={o.label}>
              {o.label}
              <ListBox.ItemIndicator />
            </ListBox.Item>
          ))}
        </ListBox>
      </Select.Popover>
    </Select>
  );
}
