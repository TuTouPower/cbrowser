import { useRef, type ReactNode } from "react";
import * as SelectPrimitive from "@radix-ui/react-select";
import { Check, ChevronDown } from "lucide-react";
import { cn } from "./cn";

export interface SelectOption {
  value: string;
  label: string;
  suffix?: ReactNode;
  suffixTitle?: string;
}

export interface SelectProps {
  value?: string;
  onValueChange?: (value: string) => void;
  /**
   * Fires for every committed option pick, including re-picking the
   * value that is already selected.
   */
  onOptionSelect?: (value: string) => void;
  options: SelectOption[];
  placeholder?: string;
  ariaLabel: string;
  disabled?: boolean;
  className?: string;
}

export function Select({
  value,
  onValueChange,
  onOptionSelect,
  options,
  placeholder,
  ariaLabel,
  disabled,
  className,
}: SelectProps) {
  return (
    <SelectPrimitive.Root
      value={value}
      onValueChange={onValueChange}
      disabled={disabled}
    >
      <SelectTrigger
        value={value}
        options={options}
        placeholder={placeholder}
        ariaLabel={ariaLabel}
        className={className}
      />
      <SelectPrimitive.Portal>
        <SelectPrimitive.Content
          position="popper"
          sideOffset={6}
          className="radix-pop-select z-50 max-h-available-height min-w-select overflow-hidden rounded-lg bg-surface-raised text-on-surface shadow-lg"
        >
          <SelectPrimitive.Viewport className="p-xs">
            {options.map((option) => (
              <SelectItem
                key={option.value}
                option={option}
                onOptionSelect={onOptionSelect}
              />
            ))}
          </SelectPrimitive.Viewport>
        </SelectPrimitive.Content>
      </SelectPrimitive.Portal>
    </SelectPrimitive.Root>
  );
}

/**
 * Shared trigger for the bounded Select and the searchable variant:
 * the selected value is a single truncated line and the full name is
 * exposed via the trigger's `title`.
 */
export function SelectTrigger({
  value,
  options,
  placeholder,
  ariaLabel,
  className,
}: {
  value?: string;
  options: SelectOption[];
  placeholder?: string;
  ariaLabel: string;
  className?: string;
}) {
  const selectedOption = options.find((option) => option.value === value);
  const selectedLabel = selectedOption
    ? selectedOption.suffixTitle
      ? `${selectedOption.label} · ${selectedOption.suffixTitle}`
      : selectedOption.label
    : undefined;
  return (
    <SelectPrimitive.Trigger
      aria-label={ariaLabel}
      title={selectedLabel}
      className={cn(
        "group tactile-press flex h-(--component-select-height) items-center justify-between gap-sm rounded-md bg-surface px-md font-ui text-body-md text-on-surface shadow-card hover:bg-surface-hover",
        "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:opacity-50",
        className,
      )}
    >
      <span className="min-w-none flex-1 truncate text-left">
        <SelectPrimitive.Value placeholder={placeholder} />
      </span>
      {selectedOption?.suffix ? (
        <span className="shrink-0">{selectedOption.suffix}</span>
      ) : null}
      <SelectPrimitive.Icon className="shrink-0">
        <ChevronDown
          aria-hidden="true"
          className="size-(--component-icon-md-size) shrink-0 text-on-surface-muted transition-transform duration-200 ease-out-quint group-data-[state=open]:rotate-180"
        />
      </SelectPrimitive.Icon>
    </SelectPrimitive.Trigger>
  );
}

export function SelectItem({
  option,
  onOptionSelect,
}: {
  option: SelectOption;
  onOptionSelect?: (value: string) => void;
}) {
  const pointerTypeRef = useRef("touch");
  return (
    <SelectPrimitive.Item
      value={option.value}
      onClick={() => {
        if (pointerTypeRef.current !== "mouse") {
          onOptionSelect?.(option.value);
        }
      }}
      onPointerDown={(event) => {
        pointerTypeRef.current = event.pointerType;
      }}
      onPointerMove={(event) => {
        pointerTypeRef.current = event.pointerType;
      }}
      onPointerUp={() => {
        if (pointerTypeRef.current === "mouse") {
          onOptionSelect?.(option.value);
        }
      }}
      onKeyDown={(event) => {
        if (event.target !== event.currentTarget) return;
        if (event.key === "Enter" || event.key === " ") {
          onOptionSelect?.(option.value);
        }
      }}
      className="relative flex h-(--component-menu-item-height) cursor-default select-none items-center justify-between gap-sm rounded-md pl-xl pr-sm font-ui text-body-md outline-none transition-colors duration-100 data-[highlighted]:bg-surface-hover"
    >
      <SelectPrimitive.ItemIndicator className="absolute left-sm text-accent">
        <Check
          aria-hidden="true"
          className="size-(--component-icon-sm-size) shrink-0"
        />
      </SelectPrimitive.ItemIndicator>
      <span className="min-w-none flex-1 truncate">
        <SelectPrimitive.ItemText>{option.label}</SelectPrimitive.ItemText>
      </span>
      {option.suffix ? (
        <span className="shrink-0">{option.suffix}</span>
      ) : null}
    </SelectPrimitive.Item>
  );
}
