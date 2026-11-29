// Small building blocks on top of krts.ui (and react-aria-components for what krts.ui has no component for:
// combo boxes, removable chips, callouts, option cards). Everything uses krts.ui's theme tokens.
import {
  Card,
  CheckIcon,
  ChevronDownIcon,
  cn,
  focusRing,
  Input,
  inputFrame,
  Label,
  MinusIcon,
  PlusIcon,
  Popover,
  SelectItem,
  Spinner,
  toast,
  Tooltip,
  TooltipTrigger,
  XIcon,
} from "krts.ui";
import { CircleCheck, CircleX, Info, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";
import {
  Button as RACButton,
  ButtonContext,
  ComboBox as RACComboBox,
  Group,
  ListBox,
  ListBoxItem,
  NumberField as RACNumberField,
  Radio as RACRadio,
  RadioGroup as RACRadioGroup,
  Select as RACSelect,
  SelectValue,
  Tag,
  TagGroup,
  TagList,
  TextArea as RACTextArea,
  TextField as RACTextField,
  type Key,
  type NumberFieldProps as RACNumberFieldProps,
  type TextFieldProps as RACTextFieldProps,
} from "react-aria-components";
import { useT } from "../lib/i18n";

type Size = "sm" | "md";
const heights: Record<Size, string> = { sm: "h-9 text-sm", md: "h-11 text-[15px]" };

/** The (i) next to a label or title: the longer explanation lives in its tooltip. */
export function InfoTip({ children, className }: { children: ReactNode; className?: string }) {
  const { t } = useT();
  // Cleared context: inside a NumberField, Select or ComboBox label the button would otherwise take that
  // field's button role (stepper, trigger) instead of being a plain (i).
  return (
    <ButtonContext.Provider value={null}>
      <TooltipTrigger delay={250} closeDelay={120} shouldCloseOnPress={false}>
        <RACButton
          aria-label={t("More info")}
          className={cn(
            "inline-grid size-5 shrink-0 cursor-help place-items-center rounded-full text-fg-subtle outline-none",
            "transition-colors duration-150 ease-out hover:text-fg focus-visible:text-fg",
            "focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-focus",
            className,
          )}
        >
          <Info className="size-[15px]" aria-hidden />
        </RACButton>
        <Tooltip placement="top" className="max-w-80 text-pretty">
          {children}
        </Tooltip>
      </TooltipTrigger>
    </ButtonContext.Provider>
  );
}

/** A field label with an optional (i). Inside a react-aria field the label is linked to the control. */
export function FieldLabel({ label, info, className }: { label: ReactNode; info?: ReactNode; className?: string }) {
  return (
    <div className={cn("flex min-h-5 items-center gap-1", className)}>
      <Label className="text-[13px] font-medium text-fg-muted">{label}</Label>
      {info ? <InfoTip>{info}</InfoTip> : null}
    </div>
  );
}

interface TextInputProps extends Omit<RACTextFieldProps, "children" | "className"> {
  label?: ReactNode;
  info?: ReactNode;
  placeholder?: string;
  size?: Size;
  className?: string;
  inputClassName?: string;
}

export function TextInput({ label, info, placeholder, size = "sm", className, inputClassName, ...props }: TextInputProps) {
  return (
    <RACTextField {...props} className={cn("flex min-w-0 flex-col gap-1.5", className)}>
      {label ? <FieldLabel label={label} info={info} /> : null}
      <div className={cn(inputFrame, heights[size])}>
        <Input placeholder={placeholder} className={cn("px-3", inputClassName)} />
      </div>
    </RACTextField>
  );
}

interface TextAreaInputProps extends Omit<RACTextFieldProps, "children" | "className"> {
  label?: ReactNode;
  info?: ReactNode;
  placeholder?: string;
  rows?: number;
  className?: string;
  inputClassName?: string;
}

export function TextAreaInput({ label, info, placeholder, rows = 4, className, inputClassName, ...props }: TextAreaInputProps) {
  return (
    <RACTextField {...props} className={cn("flex min-w-0 flex-col gap-1.5", className)}>
      {label ? <FieldLabel label={label} info={info} /> : null}
      <div className={cn(inputFrame, "items-stretch")}>
        <RACTextArea
          rows={rows}
          placeholder={placeholder}
          className={cn(
            "min-h-0 w-full resize-y bg-transparent px-3 py-2.5 font-sans text-sm text-fg outline-none placeholder:text-fg-subtle",
            inputClassName,
          )}
        />
      </div>
    </RACTextField>
  );
}

const stepper = cn(
  "grid h-full w-9 shrink-0 place-items-center text-fg-muted outline-none",
  "transition-[background-color,color] duration-150 ease-out hover:bg-surface-hover hover:text-fg pressed:bg-surface-pressed",
  "disabled:opacity-40 focus-visible:bg-surface-hover",
);

interface NumberInputProps extends Omit<RACNumberFieldProps, "children" | "className"> {
  label?: ReactNode;
  info?: ReactNode;
  placeholder?: string;
  size?: Size;
  /** − and + buttons on the sides. */
  steppers?: boolean;
  className?: string;
}

export function NumberInput({ label, info, placeholder, size = "sm", steppers, className, ...props }: NumberInputProps) {
  return (
    <RACNumberField {...props} className={cn("flex min-w-0 flex-col gap-1.5", className)}>
      {label ? <FieldLabel label={label} info={info} /> : null}
      <Group className={cn(inputFrame, heights[size], "overflow-hidden")}>
        {steppers ? (
          <RACButton slot="decrement" className={cn(stepper, "border-r border-line")}>
            <MinusIcon size={14} />
          </RACButton>
        ) : null}
        <Input placeholder={placeholder} className={cn("px-3 tabular-nums", steppers && "text-center")} />
        {steppers ? (
          <RACButton slot="increment" className={cn(stepper, "border-l border-line")}>
            <PlusIcon size={14} />
          </RACButton>
        ) : null}
      </Group>
    </RACNumberField>
  );
}

export interface ChoiceOption {
  id: string;
  label: string;
}

interface ChoiceProps {
  label?: ReactNode;
  info?: ReactNode;
  "aria-label"?: string;
  value: string | null;
  options: ChoiceOption[];
  onChange: (id: string) => void;
  placeholder?: string;
  size?: Size;
  isDisabled?: boolean;
  className?: string;
}

/** A single-choice dropdown. */
export function Choice({ label, info, value, options, onChange, placeholder, size = "sm", isDisabled, className, ...rest }: ChoiceProps) {
  return (
    <RACSelect
      aria-label={rest["aria-label"]}
      selectedKey={value}
      onSelectionChange={(key) => key != null && onChange(String(key))}
      placeholder={placeholder}
      isDisabled={isDisabled}
      className={cn("group flex min-w-0 flex-col gap-1.5", className)}
    >
      {label ? <FieldLabel label={label} info={info} /> : null}
      <RACButton
        className={cn(
          "flex w-full items-center justify-between gap-2 rounded-control border border-line bg-surface px-3 text-left text-fg shadow-control",
          "transition-[border-color,background-color] duration-150 ease-out hover:border-line-strong pressed:bg-surface-hover",
          "disabled:opacity-50",
          focusRing,
          heights[size],
        )}
      >
        <SelectValue className="truncate data-[placeholder]:text-fg-subtle" />
        <ChevronDownIcon size={16} className="shrink-0 text-fg-muted transition-transform duration-200 ease-out group-open:rotate-180" />
      </RACButton>
      <Popover placement="bottom start">
        <ListBox items={options} className="max-h-72 overflow-auto p-1.5 outline-none">
          {(o) => (
            <SelectItem id={o.id} textValue={o.label}>
              {o.label}
            </SelectItem>
          )}
        </ListBox>
      </Popover>
    </RACSelect>
  );
}

interface ComboFieldProps<T extends object> {
  label?: ReactNode;
  info?: ReactNode;
  "aria-label"?: string;
  placeholder?: string;
  items: T[];
  itemKey: (item: T) => string;
  itemText: (item: T) => string;
  /** What a row of the list shows (default: its text). */
  renderItem?: (item: T) => ReactNode;
  inputValue: string;
  onInputChange: (value: string) => void;
  onPick: (key: string) => void;
  loading?: boolean;
  emptyText: string;
  /** "input": the list opens while typing (remote search); "focus": it opens on focus too (local list). */
  menuTrigger?: "input" | "focus";
  /** Open with no items (to show `emptyText`). Default: only while something is typed, so the list does not
   * pop up again empty right after a pick clears the text. */
  allowsEmptyCollection?: boolean;
  /** `trigger` is "manual" when the chevron opened the list. */
  onOpenChange?: (isOpen: boolean, trigger?: string) => void;
  size?: Size;
  className?: string;
}

/**
 * Type to search, pick to add: the list never keeps a selection (the parent adds the picked item and
 * clears the text), so it works for "add another" pickers like areas and columns.
 */
export function ComboField<T extends object>({
  label,
  info,
  placeholder,
  items,
  itemKey,
  itemText,
  renderItem,
  inputValue,
  onInputChange,
  onPick,
  loading,
  emptyText,
  menuTrigger = "input",
  allowsEmptyCollection,
  onOpenChange,
  size = "sm",
  className,
  ...rest
}: ComboFieldProps<T>) {
  return (
    <RACComboBox
      aria-label={rest["aria-label"]}
      allowsEmptyCollection={allowsEmptyCollection ?? inputValue.trim() !== ""}
      onOpenChange={onOpenChange}
      menuTrigger={menuTrigger}
      inputValue={inputValue}
      onInputChange={onInputChange}
      selectedKey={null}
      onSelectionChange={(key: Key | null) => key != null && onPick(String(key))}
      items={items}
      defaultFilter={() => true}
      className={cn("group flex min-w-0 flex-col gap-1.5", className)}
    >
      {label ? <FieldLabel label={label} info={info} /> : null}
      <div className={cn(inputFrame, heights[size])}>
        <Input placeholder={placeholder} className="px-3" />
        {/* A sibling after the input, never in its place: swapping the input remounts it and drops focus. */}
        {loading ? <Spinner size={14} className="mr-1 text-fg-subtle" /> : null}
        <RACButton className="mr-1 grid size-7 shrink-0 place-items-center rounded-md text-fg-subtle outline-none transition-colors duration-150 hover:bg-surface-hover hover:text-fg">
          <ChevronDownIcon size={15} className="transition-transform duration-200 ease-out group-open:rotate-180" />
        </RACButton>
      </div>
      <Popover placement="bottom start" className="min-w-(--trigger-width)">
        <ListBox
          className="max-h-80 overflow-auto p-1.5 outline-none"
          renderEmptyState={() => <div className="px-2.5 py-2 text-sm text-fg-muted">{emptyText}</div>}
        >
          {(item: T) => (
            <ListBoxItem
              id={itemKey(item)}
              textValue={itemText(item)}
              className="flex cursor-default items-center gap-2 rounded-control px-2.5 py-1.5 text-sm text-fg outline-none select-none focus:bg-surface-hover pressed:bg-surface-pressed disabled:opacity-40"
            >
              {renderItem ? renderItem(item) : itemText(item)}
            </ListBoxItem>
          )}
        </ListBox>
      </Popover>
    </RACComboBox>
  );
}

interface ChipListProps<T extends object> {
  "aria-label": string;
  items: T[];
  itemKey: (item: T) => string;
  itemText: (item: T) => string;
  renderItem?: (item: T) => ReactNode;
  onRemove: (keys: Set<string>) => void;
  className?: string;
}

/** Removable chips (the chosen areas, the chosen columns). Backspace/Delete removes the focused chip. */
export function ChipList<T extends object>({ items, itemKey, itemText, renderItem, onRemove, className, ...rest }: ChipListProps<T>) {
  const { t } = useT();
  return (
    <TagGroup
      aria-label={rest["aria-label"]}
      onRemove={(keys) => onRemove(new Set([...keys].map(String)))}
      className={className}
    >
      <TagList items={items} className="flex flex-wrap gap-1.5">
        {(item: T) => (
          <Tag
            id={itemKey(item)}
            textValue={itemText(item)}
            className={cn(
              "inline-flex h-7 max-w-full cursor-default items-center gap-1.5 rounded-full border border-line bg-bg pr-1 pl-2.5 text-[13px] text-fg shadow-hairline outline-none",
              "transition-[border-color,opacity,scale] duration-150 ease-out starting:scale-95 starting:opacity-0 motion-reduce:starting:scale-100 hover:border-line-strong",
              "focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-focus",
            )}
          >
            <span className="flex min-w-0 items-center gap-1.5 truncate">{renderItem ? renderItem(item) : itemText(item)}</span>
            <RACButton
              slot="remove"
              aria-label={t("Remove")}
              className="grid size-5 shrink-0 place-items-center rounded-full text-fg-subtle outline-none transition-colors duration-150 hover:bg-surface-hover hover:text-fg pressed:bg-surface-pressed"
            >
              <XIcon size={11} />
            </RACButton>
          </Tag>
        )}
      </TagList>
    </TagGroup>
  );
}

type Tone = "neutral" | "warning" | "danger" | "success";
const toneStyles: Record<Tone, { box: string; icon: ReactNode }> = {
  neutral: { box: "border-line-subtle bg-surface", icon: <Info className="size-4 text-fg-muted" /> },
  warning: { box: "border-warning/30 bg-warning/10", icon: <TriangleAlert className="size-4 text-warning" /> },
  danger: { box: "border-danger/25 bg-danger-soft", icon: <CircleX className="size-4 text-danger" /> },
  success: { box: "border-success/25 bg-success/10", icon: <CircleCheck className="size-4 text-success" /> },
};

/** An inline notice: dry run is on, links were skipped, a check failed… */
export function Callout({
  tone = "neutral",
  title,
  children,
  action,
  className,
}: {
  tone?: Tone;
  title: ReactNode;
  children?: ReactNode;
  action?: ReactNode;
  className?: string;
}) {
  const s = toneStyles[tone];
  return (
    <div className={cn("flex items-start gap-3 rounded-[12px] border px-3.5 py-3 text-sm", s.box, className)}>
      <span className="mt-0.5 shrink-0">{s.icon}</span>
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <div className="font-medium text-fg">{title}</div>
        {children ? <div className="text-fg-muted">{children}</div> : null}
      </div>
      {action ? <div className="shrink-0">{action}</div> : null}
    </div>
  );
}

/** A titled card. The longer explanation of the title goes into its (i). */
export function Panel({
  title,
  info,
  subtitle,
  actions,
  children,
  footer,
  className,
}: {
  title?: ReactNode;
  info?: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
  footer?: ReactNode;
  className?: string;
}) {
  return (
    <Card className={cn("flex flex-col gap-5 p-5 sm:p-6", className)}>
      {title || actions ? (
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex min-w-0 flex-col gap-0.5">
            <div className="flex items-center gap-1.5">
              <h2 className="text-[17px] leading-tight font-semibold tracking-[-0.01em]">{title}</h2>
              {info ? <InfoTip>{info}</InfoTip> : null}
            </div>
            {subtitle ? <p className="text-sm text-fg-muted">{subtitle}</p> : null}
          </div>
          {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
        </div>
      ) : null}
      {children}
      {footer ? <div className="-mx-5 -mb-5 border-t border-line-subtle px-5 py-4 sm:-mx-6 sm:-mb-6 sm:px-6">{footer}</div> : null}
    </Card>
  );
}

/** A small heading that groups fields inside a panel. */
export function SectionTitle({ children, info }: { children: ReactNode; info?: ReactNode }) {
  return (
    <div className="flex items-center gap-1">
      <h3 className="text-[13px] font-semibold tracking-wide text-fg-subtle uppercase">{children}</h3>
      {info ? <InfoTip>{info}</InfoTip> : null}
    </div>
  );
}

export interface OptionCard {
  id: string;
  label: string;
  icon: ReactNode;
  tone?: "default" | "danger";
}

/** A row of option cards (one choice), easier to scan than a long dropdown. */
export function OptionCards({
  label,
  value,
  options,
  onChange,
  className,
}: {
  label: string;
  value: string;
  options: OptionCard[];
  onChange: (id: string) => void;
  className?: string;
}) {
  return (
    <RACRadioGroup aria-label={label} value={value} onChange={onChange} orientation="horizontal" className={className}>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {options.map((o) => (
          <RACRadio
            key={o.id}
            value={o.id}
            className={({ isSelected }) =>
              cn(
                "group relative flex cursor-default items-center gap-2.5 rounded-[10px] border px-3 py-2.5 text-sm outline-none select-none",
                "transition-[background-color,border-color,scale] duration-150 ease-out pressed:scale-[0.98]",
                "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
                isSelected
                  ? o.tone === "danger"
                    ? "border-danger/60 bg-danger-soft text-danger"
                    : "border-primary-line bg-primary text-primary-fg"
                  : "border-line bg-bg text-fg hover:border-line-strong hover:bg-surface/60",
              )
            }
          >
            <span className="shrink-0 [&>svg]:size-4">{o.icon}</span>
            <span className="min-w-0 leading-tight">{o.label}</span>
          </RACRadio>
        ))}
      </div>
    </RACRadioGroup>
  );
}

/** A labelled pill toggle group (several choices): property types, sites. */
export function PillToggle({ isSelected, onChange, children }: { isSelected: boolean; onChange: (on: boolean) => void; children: ReactNode }) {
  return (
    <RACButton
      onPress={() => onChange(!isSelected)}
      aria-pressed={isSelected}
      className={cn(
        "inline-flex h-8 cursor-default items-center gap-1.5 rounded-full border px-3 text-[13px] outline-none select-none",
        "transition-[background-color,border-color,color,scale] duration-150 ease-out pressed:scale-[0.97]",
        "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
        isSelected ? "border-primary-line bg-primary text-primary-fg" : "border-line bg-bg text-fg hover:border-line-strong",
      )}
    >
      {isSelected ? <CheckIcon size={13} /> : null}
      {children}
    </RACButton>
  );
}

/** A warning toast (krts.ui's toast has no warning type, so the title carries the icon). */
export function warnToast(title: string, opts?: { description?: string; action?: { label: string; onPress: () => void } }) {
  return toast(
    <span className="flex items-center gap-1.5">
      <TriangleAlert className="size-4 shrink-0 text-warning" aria-hidden />
      {title}
    </span>,
    { description: opts?.description, action: opts?.action, duration: 6000 },
  );
}
