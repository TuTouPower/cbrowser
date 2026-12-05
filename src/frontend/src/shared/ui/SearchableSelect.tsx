import { useEffect, useId, useMemo, useRef, useState } from "react";
import * as PopoverPrimitive from "@radix-ui/react-popover";
import { Check, ChevronDown } from "lucide-react";
import {
  SearchField,
  isImeComposing,
  preventDismissWhileImeComposing,
} from "./Input";
import type { SelectOption } from "./Select";
import { cn } from "./cn";

/**
 * Searchable combobox for growing collections (proxies, environments,
 * groups, countries, cities): built on `@radix-ui/react-popover` +
 * `aria-activedescendant` virtual highlight so DOM focus stays strictly
 * on the search `<input>` across candidate unmounts, list re-renders,
 * pointer hover, and CJK IME composition (t132 / p210).
 *
 * Commit semantics match `Select`: `onOptionSelect` fires on every
 * explicit pick (including re-picking the current value), while
 * `onValueChange` fires only when the value actually changes.
 */
export interface SearchableSelectProps {
  value?: string;
  onValueChange?: (value: string) => void;
  onOptionSelect?: (value: string) => void;
  options: SelectOption[];
  placeholder?: string;
  ariaLabel: string;
  searchPlaceholder: string;
  noResultsLabel: string;
  disabled?: boolean;
  className?: string;
}

export function SearchableSelect({
  value,
  onValueChange,
  onOptionSelect,
  options,
  placeholder,
  ariaLabel,
  searchPlaceholder,
  noResultsLabel,
  disabled,
  className,
}: SearchableSelectProps) {
  const baseId = useId();
  const listboxId = `${baseId}-listbox`;
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const openRef = useRef(false);
  const pointerToggledRef = useRef(false);
  const pickedByMouseUpRef = useRef(false);
  const interactedOutsideRef = useRef(false);

  const selectedOption = useMemo(
    () => options.find((option) => option.value === value),
    [options, value],
  );
  const selectedTitle = selectedOption
    ? selectedOption.suffixTitle
      ? `${selectedOption.label} · ${selectedOption.suffixTitle}`
      : selectedOption.label
    : undefined;

  const query = search.trim().toLowerCase();
  const filtered = useMemo(
    () =>
      query
        ? options.filter((option) => option.label.toLowerCase().includes(query))
        : options,
    [options, query],
  );

  useEffect(() => {
    if (!open) return;
    const activeNode = document.getElementById(
      `${listboxId}-opt-${activeIndex}`,
    );
    activeNode?.scrollIntoView({ block: "nearest" });
  }, [open, activeIndex, listboxId]);

  function handleOpenChange(next: boolean) {
    if (disabled && next) return;
    openRef.current = next;
    pickedByMouseUpRef.current = false;
    if (next) {
      interactedOutsideRef.current = false;
      const idx =
        value !== undefined
          ? options.findIndex((opt) => opt.value === value)
          : -1;
      setActiveIndex(idx >= 0 ? idx : 0);
      setOpen(true);
      return;
    }
    setOpen(false);
    setSearch("");
  }

  function commitOption(option: SelectOption) {
    if (option.value !== value) {
      onValueChange?.(option.value);
    }
    onOptionSelect?.(option.value);
    openRef.current = false;
    pickedByMouseUpRef.current = false;
    pointerToggledRef.current = false;
    interactedOutsideRef.current = false;
    setSearch("");
    setOpen(false);
  }

  const clampedActiveIndex =
    filtered.length === 0 ? -1 : Math.min(activeIndex, filtered.length - 1);
  const activeDescendantId =
    open && clampedActiveIndex >= 0
      ? `${listboxId}-opt-${clampedActiveIndex}`
      : undefined;

  return (
    <PopoverPrimitive.Root open={open} onOpenChange={handleOpenChange}>
      <PopoverPrimitive.Anchor asChild>
        <button
          ref={triggerRef}
          type="button"
          role="combobox"
          aria-label={ariaLabel}
          aria-expanded={open}
          aria-haspopup="listbox"
          aria-controls={open ? listboxId : undefined}
          disabled={disabled}
          title={selectedTitle}
          onPointerDown={(event) => {
            if (disabled) return;
            if (event.button === 0 && !event.ctrlKey) {
              const closing = open;
              handleOpenChange(!open);
              pointerToggledRef.current = true;
              event.preventDefault();
              if (closing) {
                triggerRef.current?.focus();
              }
            }
          }}
          onClick={() => {
            if (disabled) return;
            if (pointerToggledRef.current) {
              pointerToggledRef.current = false;
              return;
            }
            handleOpenChange(!open);
          }}
          onKeyDown={(event) => {
            if (disabled) return;
            pointerToggledRef.current = false;
            if (
              !open &&
              (event.key === "ArrowDown" ||
                event.key === "ArrowUp" ||
                event.key === "Enter" ||
                event.key === " ")
            ) {
              event.preventDefault();
              handleOpenChange(true);
            }
          }}
          className={cn(
            "flex h-(--component-select-height) items-center justify-between gap-sm rounded-md border border-outline bg-surface px-md font-ui text-body-md text-on-surface",
            "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:opacity-50",
            className,
          )}
        >
          <span
            className={cn(
              "min-w-none flex-1 truncate text-left",
              !selectedOption && "text-on-surface-subtle",
            )}
          >
            {selectedOption ? selectedOption.label : (placeholder ?? "")}
          </span>
          {selectedOption?.suffix ? (
            <span className="shrink-0">{selectedOption.suffix}</span>
          ) : null}
          <ChevronDown
            aria-hidden="true"
            className="size-(--component-icon-md-size) shrink-0"
          />
        </button>
      </PopoverPrimitive.Anchor>
      <PopoverPrimitive.Portal>
        <PopoverPrimitive.Content
          align="start"
          sideOffset={4}
          style={{ minWidth: "var(--radix-popover-trigger-width)" }}
          onOpenAutoFocus={(event) => {
            event.preventDefault();
            searchRef.current?.focus();
          }}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            if (!openRef.current && !interactedOutsideRef.current) {
              triggerRef.current?.focus();
            }
            interactedOutsideRef.current = false;
          }}
          onEscapeKeyDown={preventDismissWhileImeComposing}
          onWheel={(event) => {
            event.stopPropagation();
          }}
          onInteractOutside={(event) => {
            const outsideTarget = (event.detail?.originalEvent?.target ??
              event.target) as Node | null;
            if (outsideTarget && triggerRef.current?.contains(outsideTarget)) {
              event.preventDefault();
              return;
            }
            interactedOutsideRef.current = true;
          }}
          className="z-50 flex max-h-available-height min-w-select flex-col overflow-hidden rounded-lg border border-outline bg-surface-raised text-on-surface shadow-lg focus:outline-none"
        >
          <div className="border-b border-outline p-sm">
            <SearchField
              ref={searchRef}
              label={searchPlaceholder}
              placeholder={searchPlaceholder}
              value={search}
              aria-controls={listboxId}
              aria-activedescendant={activeDescendantId}
              onChange={(event) => {
                setSearch(event.target.value);
                setActiveIndex(0);
              }}
              onKeyDown={(event) => {
                if (isImeComposing(event)) {
                  return;
                }
                if (event.key === "ArrowDown") {
                  event.preventDefault();
                  if (filtered.length > 0) {
                    setActiveIndex((prev) =>
                      Math.min(prev + 1, filtered.length - 1),
                    );
                  }
                } else if (event.key === "ArrowUp") {
                  event.preventDefault();
                  if (filtered.length > 0) {
                    setActiveIndex((prev) => Math.max(prev - 1, 0));
                  }
                } else if (event.key === "Enter") {
                  event.preventDefault();
                  const target = filtered[clampedActiveIndex] ?? filtered[0];
                  if (target) {
                    commitOption(target);
                  }
                } else if (event.key === "Escape") {
                  event.preventDefault();
                  event.stopPropagation();
                  handleOpenChange(false);
                  triggerRef.current?.focus();
                }
              }}
            />
          </div>
          <div
            id={listboxId}
            role="listbox"
            aria-label={ariaLabel}
            onMouseDown={(event) => {
              // Keep DOM focus anchored on the search <input> when clicking scrollbar or list padding.
              event.preventDefault();
            }}
            className="max-h-available-height flex-1 overflow-y-auto p-sm"
          >
            {filtered.map((option, index) => {
              const isSelected = option.value === value;
              const isHighlighted = index === clampedActiveIndex;
              const labelId = `${listboxId}-lbl-${index}`;
              return (
                <div
                  key={option.value}
                  id={`${listboxId}-opt-${index}`}
                  role="option"
                  aria-selected={isSelected}
                  aria-labelledby={labelId}
                  data-highlighted={isHighlighted ? "" : undefined}
                  onPointerDown={(event) => {
                    // Never steal DOM focus from the search <input>.
                    event.preventDefault();
                    pickedByMouseUpRef.current = false;
                  }}
                  onPointerMove={() => {
                    if (activeIndex !== index) {
                      setActiveIndex(index);
                    }
                  }}
                  onMouseEnter={() => {
                    if (activeIndex !== index) {
                      setActiveIndex(index);
                    }
                  }}
                  onPointerUp={(event) => {
                    if (event.pointerType === "mouse" && event.button === 0) {
                      pickedByMouseUpRef.current = true;
                      commitOption(option);
                    }
                  }}
                  onClick={() => {
                    if (pickedByMouseUpRef.current) {
                      pickedByMouseUpRef.current = false;
                      return;
                    }
                    commitOption(option);
                  }}
                  className="relative flex h-(--component-menu-item-height) cursor-default select-none items-center justify-between gap-sm rounded-sm pl-xl pr-sm font-ui text-body-md outline-none data-[highlighted]:bg-surface-hover"
                >
                  {isSelected ? (
                    <span className="absolute left-sm">
                      <Check
                        aria-hidden="true"
                        className="size-(--component-icon-sm-size)"
                      />
                    </span>
                  ) : null}
                  <span className="min-w-none flex-1 truncate">
                    <span id={labelId}>{option.label}</span>
                  </span>
                  {option.suffix ? (
                    <span className="shrink-0">{option.suffix}</span>
                  ) : null}
                </div>
              );
            })}
            {filtered.length === 0 && (
              <div className="flex h-(--component-menu-item-height) items-center px-md font-ui text-body-md text-on-surface-muted">
                {noResultsLabel}
              </div>
            )}
          </div>
        </PopoverPrimitive.Content>
      </PopoverPrimitive.Portal>
    </PopoverPrimitive.Root>
  );
}
