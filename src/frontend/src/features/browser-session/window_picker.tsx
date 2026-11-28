import { useState } from "react";
import { PanelsTopLeft } from "lucide-react";
import { useI18n } from "../../i18n";
import { Button, Dialog, SearchField } from "../../shared/ui";
import type { ProfileCollectionItem } from "../../shared/api/types";

interface Props {
  profiles: ProfileCollectionItem[];
  selected: string[];
  onApply: (ids: string[]) => void;
}

export function WindowPicker({ profiles, selected, onApply }: Props) {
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
  for (const id of kept)
    if (!choices.some((p) => p.id === id))
      choices.push({ id, name: t("profileNotFound"), running: false });
  const query = search.trim().toLocaleLowerCase();
  const label = t("wbSelect");
  const matches = choices.filter((p) =>
    p.name.toLocaleLowerCase().includes(query),
  );
  return (
    <Dialog
      title={label}
      closeLabel={t("wbClose")}
      open={open}
      onOpenChange={(next) => {
        if (next) {
          setSearch("");
          setDraft(selected);
        }
        setOpen(next);
      }}
      trigger={
        <Button
          size="sm"
          aria-label={label}
          title={label}
          data-testid="wb-picker"
        >
          <PanelsTopLeft
            aria-hidden="true"
            className="size-(--component-icon-sm-size)"
          />
          <span className="hidden sm:inline">{label}</span>
        </Button>
      }
    >
      <div className="flex flex-col gap-md">
        <SearchField
          label={t("sessSwitcherSearch")}
          placeholder={t("sessSwitcherSearch")}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <div className="flex flex-col gap-xs">
          {matches.length === 0 && (
            <p className="text-body-sm text-on-surface-muted">
              {t("wbNoMatch")}
            </p>
          )}
          {matches.map((p) => {
            const checked = draft.includes(p.id);
            return (
              <label
                key={p.id}
                className="flex items-center gap-sm rounded-md px-sm py-xs hover:bg-surface-hover"
              >
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={!checked && (!p.running || draft.length === 6)}
                  onChange={() =>
                    setDraft((ids) =>
                      checked
                        ? ids.filter((id) => id !== p.id)
                        : [...ids, p.id],
                    )
                  }
                />
                <span className="truncate" title={p.name}>
                  {p.name}
                </span>
                {!p.running && (
                  <span className="ml-auto shrink-0 text-label-sm text-on-surface-muted">
                    {t("wbInactive")}
                  </span>
                )}
              </label>
            );
          })}
        </div>
        <div className="flex items-center justify-between gap-sm">
          <span
            aria-live="polite"
            className="text-body-sm text-on-surface-muted"
          >
            {t("wbCount", { n: draft.length })}
          </span>
          <div className="flex gap-xs">
            <Button onClick={() => setOpen(false)}>{t("cancel")}</Button>
            <Button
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
    </Dialog>
  );
}
