import { useState } from "react";
import { PanelsTopLeft } from "lucide-react";
import { useI18n } from "../../i18n";
import {
  Button,
  IconButton,
  Popover,
  RollingNumber,
  SearchField,
  cn,
} from "../../shared/ui";
import type { ProfileCollectionItem } from "../../shared/api/types";

interface Props {
  profiles: ProfileCollectionItem[];
  selected: string[];
  countBadge?: number;
  onApply: (ids: string[]) => void;
}

export function WindowPicker({ profiles, selected, countBadge, onApply }: Props) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const [draft, setDraft] = useState<string[]>([]);
  const kept = new Set([...selected, ...draft]);
  const available = profiles.filter(
    (p) => p.runtime?.observed_state === "running" || kept.has(p.id),
  );
  const choices = available.map((p) => ({
    id: p.id,
    name: p.name,
    running: p.runtime?.observed_state === "running",
  }));
  for (const id of kept) {
    if (!choices.some((p) => p.id === id)) {
      choices.push({ id, name: t("profileNotFound"), running: false });
    }
  }
  const query = search.trim().toLocaleLowerCase();
  const label = t("wbSelect");
  const matches = choices.filter((p) =>
    p.name.toLocaleLowerCase().includes(query),
  );
  const trigger =
    countBadge !== undefined && countBadge >= 2 ? (
      <Button
        size="sm"
        variant="ghost"
        aria-label={label}
        title={label}
        data-testid="wb-picker"
        className="bg-accent-subtle text-accent hover:bg-accent-subtle"
      >
        <PanelsTopLeft
          aria-hidden="true"
          className="size-(--component-icon-sm-size)"
        />
        <RollingNumber value={countBadge} />
      </Button>
    ) : (
      <IconButton label={label} title={label} data-testid="wb-picker">
        <PanelsTopLeft
          aria-hidden="true"
          className="size-(--component-icon-md-size)"
        />
      </IconButton>
    );

  return (
    <Popover
      ariaLabel={label}
      open={open}
      onOpenChange={(next) => {
        if (next) {
          setSearch("");
          setDraft(selected);
        }
        setOpen(next);
      }}
      trigger={trigger}
    >
      <div
        data-testid="wb-picker-popover"
        className="flex flex-1 flex-col gap-sm overflow-hidden"
      >
        <SearchField
          label={t("sessSwitcherSearch")}
          placeholder={t("sessSwitcherSearch")}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <div className="scroll-fade-y flex flex-1 flex-col gap-2xs overflow-y-auto">
          {matches.length === 0 ? (
            <p className="px-sm py-xs text-body-sm text-on-surface-muted">
              {t("wbNoMatch")}
            </p>
          ) : null}
          {matches.map((p) => {
            const checked = draft.includes(p.id);
            const disabled = !checked && (!p.running || draft.length === 6);
            return (
              <label
                key={p.id}
                className={cn(
                  "tactile-press flex items-center gap-sm rounded-md px-sm py-xs transition-colors",
                  disabled
                    ? "cursor-not-allowed opacity-60"
                    : "cursor-pointer hover:bg-surface-hover",
                  checked && "bg-accent-subtle",
                )}
              >
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={disabled}
                  className="accent-accent"
                  onChange={() =>
                    setDraft((ids) =>
                      checked
                        ? ids.filter((id) => id !== p.id)
                        : [...ids, p.id],
                    )
                  }
                />
                <span className="truncate text-body-sm text-on-surface" title={p.name}>
                  {p.name}
                </span>
                {!p.running ? (
                  <span className="ml-auto shrink-0 rounded-full bg-surface-subtle px-xs py-2xs text-label-sm text-on-surface-muted">
                    {t("wbInactive")}
                  </span>
                ) : null}
              </label>
            );
          })}
        </div>
        <div className="flex items-center justify-between gap-sm border-t border-outline pt-sm">
          <span
            aria-live="polite"
            className="text-label-sm text-on-surface-muted tabular-nums"
          >
            {t("wbCount", { n: draft.length })}
          </span>
          <div className="flex gap-xs">
            <Button size="sm" onClick={() => setOpen(false)}>
              {t("cancel")}
            </Button>
            <Button
              size="sm"
              data-testid="wb-open"
              variant="primary"
              disabled={!draft.length}
              onClick={() => {
                setOpen(false);
                onApply(draft);
              }}
            >
              {t("wbOpen")}
            </Button>
          </div>
        </div>
      </div>
    </Popover>
  );
}
