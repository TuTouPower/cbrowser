import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";
import * as PopoverPrimitive from "@radix-ui/react-popover";
import { useI18n } from "../../i18n";
import {
  isImeComposing,
  preventDismissWhileImeComposing,
} from "../../shared/ui/Input";
import { cn } from "../../shared/ui/cn";
import { filterTimezones } from "./profile_locale";

export interface TimezoneComboboxProps {
  value: string | null;
  displayValue?: string | null;
  onValueChange: (value: string | null) => void;
  ariaLabel: string;
  testId?: string;
}

interface Option {
  key: string;
  label: string;
  value: string | null;
}

export function TimezoneCombobox({
  value,
  displayValue,
  onValueChange,
  ariaLabel,
  testId,
}: TimezoneComboboxProps) {
  const { t } = useI18n();
  const listboxId = useId();
  const wrapperRef = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const closedDisplay = value ?? displayValue ?? "";
  const [query, setQuery] = useState(closedDisplay);
  const [activeIndex, setActiveIndex] = useState(0);

  useEffect(() => {
    if (!open) {
      setQuery(closedDisplay);
    }
  }, [closedDisplay, open]);

  const options = useMemo<Option[]>(() => {
    const needle = query.trim().toLowerCase();
    const autoLabel = t("formTimezoneAuto");
    const autoMatches =
      needle === "" ||
      "auto".includes(needle) ||
      autoLabel.toLowerCase().includes(needle);
    const zones = filterTimezones(query);
    const list: Option[] = autoMatches
      ? [{ key: "__auto__", label: autoLabel, value: null }]
      : [];
    for (const zone of zones) {
      list.push({ key: zone, label: zone, value: zone });
    }
    return list;
  }, [query, t]);

  useEffect(() => {
    setActiveIndex(0);
  }, [options]);

  useEffect(() => {
    if (!open) return;
    const active = document.getElementById(
      `${listboxId}-option-${activeIndex}`,
    );
    active?.scrollIntoView({ block: "nearest" });
  }, [activeIndex, open, listboxId]);

  const select = (option: Option) => {
    onValueChange(option.value);
    setQuery(option.value ?? displayValue ?? "");
    setOpen(false);
  };

  const handleOpenChange = (next: boolean) => {
    if (next) {
      setOpen(true);
      return;
    }
    setOpen(false);
    setQuery(closedDisplay);
  };

  const isComposingRef = useRef(false);
  const [composing, setComposing] = useState(false);

  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (isComposingRef.current || isImeComposing(event)) {
      if (
        event.key === "Enter" ||
        event.key === "Escape" ||
        event.key === "ArrowDown" ||
        event.key === "ArrowUp" ||
        event.key === "Home" ||
        event.key === "End"
      ) {
        event.stopPropagation();
      }
      return;
    }
    if (event.key === "ArrowDown") {
      event.preventDefault();
      if (!open) {
        setQuery(value ?? "");
        setOpen(true);
        return;
      }
      setActiveIndex((prev) => Math.min(prev + 1, options.length - 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      if (!open) {
        setQuery(value ?? "");
        setOpen(true);
        return;
      }
      setActiveIndex((prev) => Math.max(prev - 1, 0));
    } else if (event.key === "Enter") {
      if (open && options[activeIndex]) {
        event.preventDefault();
        select(options[activeIndex]);
      }
    } else if (event.key === "Escape") {
      event.preventDefault();
      setQuery(closedDisplay);
      setOpen(false);
    } else if (event.key === "Home" && open) {
      event.preventDefault();
      setActiveIndex(0);
    } else if (event.key === "End" && open) {
      event.preventDefault();
      setActiveIndex(options.length - 1);
    }
  };

  return (
    <PopoverPrimitive.Root open={open} onOpenChange={handleOpenChange}>
      <PopoverPrimitive.Anchor asChild>
        <div ref={wrapperRef} className="relative w-full">
          <input
            data-testid={testId}
            role="combobox"
            aria-label={ariaLabel}
            aria-expanded={open}
            aria-controls={listboxId}
            aria-activedescendant={
              open ? `${listboxId}-option-${activeIndex}` : undefined
            }
            aria-autocomplete="list"
            autoComplete="off"
            data-ime-composing={composing ? "true" : undefined}
            className="h-(--component-input-height) w-full rounded-md bg-surface px-md font-ui text-body-md text-on-surface shadow-card transition-[box-shadow,background-color] duration-150 ease-out-quint placeholder:text-on-surface-subtle focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:opacity-50"
            value={open ? query : closedDisplay}
            placeholder={t("formTimezoneAuto")}
            onFocus={() => {
              setQuery(value ?? "");
              setOpen(true);
            }}
            onChange={(event) => {
              setQuery(event.target.value);
              setOpen(true);
            }}
            onCompositionStart={() => {
              isComposingRef.current = true;
              setComposing(true);
            }}
            onCompositionEnd={() => {
              isComposingRef.current = false;
              setComposing(false);
            }}
            onKeyDown={handleKeyDown}
            onBlur={(event) => {
              if (
                wrapperRef.current &&
                event.relatedTarget instanceof Node &&
                wrapperRef.current.contains(event.relatedTarget)
              ) {
                return;
              }
              setOpen(false);
              setQuery(closedDisplay);
            }}
          />
        </div>
      </PopoverPrimitive.Anchor>
      <PopoverPrimitive.Portal>
        <PopoverPrimitive.Content
          side="bottom"
          align="start"
          sideOffset={6}
          collisionPadding={8}
          onEscapeKeyDown={preventDismissWhileImeComposing}
          onPointerDownOutside={(event) => {
            const outsideTarget = (event.detail?.originalEvent?.target ??
              event.target) as Node | null;
            if (outsideTarget && wrapperRef.current?.contains(outsideTarget)) {
              event.preventDefault();
            }
          }}
          onOpenAutoFocus={(event) => {
            event.preventDefault();
          }}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
          }}
          className="z-50 max-h-available-height overflow-y-auto rounded-lg bg-surface-raised p-xs text-on-surface shadow-lg"
          style={{
            width: "var(--radix-popover-trigger-width)",
            transformOrigin: "var(--radix-popover-content-transform-origin)",
            animation: "radix-pop-in 160ms var(--ease-out-quint)",
          }}
        >
          <div
            id={listboxId}
            role="listbox"
            data-testid={testId ? `${testId}-listbox` : undefined}
          >
            {options.length === 0 ? (
              <div className="px-md py-sm font-ui text-body-md text-on-surface-muted">
                {t("formTimezoneNoMatch")}
              </div>
            ) : (
              options.map((option, index) => (
                <div
                  key={option.key}
                  id={`${listboxId}-option-${index}`}
                  role="option"
                  aria-selected={index === activeIndex}
                  data-testid={
                    testId ? `${testId}-option-${option.key}` : undefined
                  }
                  className={cn(
                    "cursor-default select-none rounded-md px-md py-sm font-ui text-body-md transition-colors duration-100",
                    index === activeIndex && "bg-surface-hover",
                  )}
                  onMouseDown={(event) => {
                    event.preventDefault();
                    select(option);
                  }}
                  onMouseEnter={() => setActiveIndex(index)}
                >
                  {option.label}
                </div>
              ))
            )}
          </div>
        </PopoverPrimitive.Content>
      </PopoverPrimitive.Portal>
    </PopoverPrimitive.Root>
  );
}
