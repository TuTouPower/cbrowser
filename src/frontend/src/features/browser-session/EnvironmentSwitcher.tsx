import { useMemo, useState } from "react";
import { Link } from "react-router";
import { motion } from "motion/react";
import { Check, ChevronDown } from "lucide-react";
import { useI18n } from "../../i18n";
import { useApiClient } from "../../shared/api/client_context";
import type {
  GroupResponse,
  ProfileCollectionItem,
} from "../../shared/api/types";
import {
  Popover,
  SPRING_CRISP,
  SearchField,
  cn,
  type StatusTone,
} from "../../shared/ui";
import { environmentStatusDescriptor } from "../../shared/presentation";
import { useProfileRuntimeQuery } from "../profiles/useProfilesQuery";
import {
  SESS_SWITCHER_GROUP,
  SESS_SWITCHER_ITEM,
  SESS_SWITCHER_POPOVER,
  SESS_SWITCHER_SEARCH,
  SESS_SWITCHER_TRIGGER,
  sessId,
} from "./session_keys";

export interface EnvironmentSwitcherProps {
  currentProfileId: string;
  profiles: ProfileCollectionItem[];
  groups: GroupResponse[];
  workbenchIds?: string[];
  onFocusWorkbenchPane?: (profileId: string) => void;
  onReplaceActivePane?: (profileId: string) => void;
}

interface SwitcherSection {
  key: string;
  label: string;
  items: ProfileCollectionItem[];
}

export function currentStatus(
  observed: string | undefined,
  t: ReturnType<typeof useI18n>["t"],
): { tone: StatusTone; label: string } {
  const descriptor = environmentStatusDescriptor(observed);
  return { tone: descriptor.tone, label: t(descriptor.label) };
}

export function statusDotClass(tone: StatusTone): string {
  switch (tone) {
    case "running":
      return "size-(--component-group-chip-size) shrink-0 rounded-full bg-success";
    case "transition":
      return "size-(--component-group-chip-size) shrink-0 rounded-full bg-warning";
    case "error":
      return "size-(--component-group-chip-size) shrink-0 rounded-full bg-danger";
    default:
      return "size-(--component-group-chip-size) shrink-0 rounded-full bg-on-surface-muted";
  }
}

export function EnvironmentSwitcher({
  currentProfileId,
  profiles,
  groups,
  workbenchIds,
  onFocusWorkbenchPane,
  onReplaceActivePane,
}: EnvironmentSwitcherProps) {
  const { t } = useI18n();
  const client = useApiClient();
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);

  const isMultiPane = Boolean(workbenchIds && workbenchIds.length >= 2);
  const current = profiles.find((profile) => profile.id === currentProfileId);
  const { data: currentRuntime } = useProfileRuntimeQuery(
    currentProfileId,
    client,
  );
  const observedById = new Map<string, string | undefined>();
  for (const profile of profiles) {
    observedById.set(profile.id, profile.runtime?.observed_state);
  }
  if (currentRuntime) {
    observedById.set(currentProfileId, currentRuntime.observed_state);
  }

  const currentItemStatus = currentStatus(
    observedById.get(currentProfileId),
    t,
  );

  const normalized = query.trim().toLowerCase();
  const matching = useMemo(
    () =>
      profiles.filter((profile) =>
        profile.name.toLowerCase().includes(normalized),
      ),
    [profiles, normalized],
  );

  const sections = useMemo<SwitcherSection[]>(() => {
    const result: SwitcherSection[] = [];
    for (const group of groups) {
      const items = matching.filter(
        (profile) => profile.group_id === group.id,
      );
      if (items.length > 0) {
        result.push({ key: group.id, label: group.name, items });
      }
    }
    const ungrouped = matching.filter(
      (profile) =>
        !profile.group_id ||
        !groups.some((group) => group.id === profile.group_id),
    );
    if (ungrouped.length > 0) {
      result.push({
        key: "__ungrouped__",
        label: t("sessUngrouped"),
        items: ungrouped,
      });
    }
    return result;
  }, [matching, groups, t]);

  const workbenchItems = useMemo(() => {
    if (!isMultiPane || !workbenchIds) return [];
    const byId = new Map(matching.map((p) => [p.id, p]));
    return workbenchIds
      .map((id) => byId.get(id))
      .filter((p): p is ProfileCollectionItem => Boolean(p));
  }, [isMultiPane, workbenchIds, matching]);

  const otherItems = useMemo(() => {
    if (!isMultiPane || !workbenchIds) return [];
    const memberSet = new Set(workbenchIds);
    return matching.filter((p) => !memberSet.has(p.id));
  }, [isMultiPane, workbenchIds, matching]);

  const renderActionRow = (
    profile: ProfileCollectionItem,
    onPick: () => void,
    isCurrent: boolean,
  ) => {
    const itemStatus = currentStatus(observedById.get(profile.id), t);
    return (
      <li key={profile.id} data-testid={SESS_SWITCHER_ITEM}>
        <button
          type="button"
          data-testid={sessId("switcher-item", profile.id)}
          aria-current={isCurrent ? "true" : undefined}
          aria-label={`${profile.name} (${itemStatus.label})`}
          onClick={() => {
            setOpen(false);
            onPick();
          }}
          className={cn(
            "tactile-press flex w-full cursor-pointer items-center justify-between gap-sm rounded-md px-sm py-xs text-left font-ui text-body-md transition-colors hover:bg-surface-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
            isCurrent ? "bg-accent-subtle text-accent" : "text-on-surface",
          )}
        >
          <span className="relative flex min-w-none items-center gap-sm truncate">
            <span
              data-testid={sessId("switcher-dot", profile.id)}
              aria-hidden="true"
              className={statusDotClass(itemStatus.tone)}
            />
            <span className="truncate">{profile.name}</span>
            <span className="sr-only">{itemStatus.label}</span>
          </span>
          {isCurrent ? (
            <Check
              aria-hidden="true"
              className="size-(--component-icon-sm-size) shrink-0 text-accent"
            />
          ) : null}
        </button>
      </li>
    );
  };

  return (
    <Popover
      ariaLabel={t("sessSwitcher")}
      open={open}
      onOpenChange={setOpen}
      trigger={
        <button
          type="button"
          data-testid={SESS_SWITCHER_TRIGGER}
          aria-label={t("sessSwitcher")}
          className="tactile-press inline-flex h-(--component-select-height) cursor-pointer items-center gap-sm rounded-md bg-surface px-md font-ui text-label-md text-on-surface shadow-card transition-colors hover:bg-surface-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
        >
          <span
            data-testid="sess-switcher-trigger-dot"
            aria-hidden="true"
            className={statusDotClass(currentItemStatus.tone)}
          />
          <span className="truncate">{current?.name ?? currentProfileId}</span>
          <motion.span
            aria-hidden="true"
            animate={{ rotate: open ? 180 : 0 }}
            transition={SPRING_CRISP}
            className="inline-flex shrink-0 text-on-surface-muted"
          >
            <ChevronDown className="size-(--component-icon-sm-size)" />
          </motion.span>
        </button>
      }
    >
      <div
        data-testid={SESS_SWITCHER_POPOVER}
        className="flex flex-1 flex-col gap-sm overflow-hidden"
      >
        <SearchField
          data-testid={SESS_SWITCHER_SEARCH}
          label={t("sessSwitcherSearch")}
          placeholder={t("sessSwitcherSearch")}
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
        {isMultiPane ? (
          workbenchItems.length === 0 && otherItems.length === 0 ? (
            <p className="px-sm py-md font-ui text-body-sm text-on-surface-muted">
              {t("sessSwitcherEmpty")}
            </p>
          ) : (
            <div className="scroll-fade-y flex flex-1 flex-col gap-sm overflow-y-auto">
              {workbenchItems.length > 0 ? (
                <div
                  data-testid="sess-switcher-zone-workbench"
                  className="flex flex-col gap-2xs"
                >
                  <p
                    data-testid={SESS_SWITCHER_GROUP}
                    className="px-sm font-ui text-label-sm text-on-surface-muted"
                  >
                    {t("wbSwitcherInWorkbench")}
                  </p>
                  <ul className="flex flex-col gap-2xs">
                    {workbenchItems.map((profile) =>
                      renderActionRow(
                        profile,
                        () => onFocusWorkbenchPane?.(profile.id),
                        profile.id === currentProfileId,
                      ),
                    )}
                  </ul>
                </div>
              ) : null}
              {otherItems.length > 0 ? (
                <div
                  data-testid="sess-switcher-zone-others"
                  className="flex flex-col gap-2xs border-t border-outline pt-xs"
                >
                  <p
                    data-testid={SESS_SWITCHER_GROUP}
                    className="px-sm font-ui text-label-sm text-on-surface-muted"
                  >
                    {t("wbSwitcherOtherEnvs")}
                  </p>
                  <ul className="flex flex-col gap-2xs">
                    {otherItems.map((profile) =>
                      renderActionRow(
                        profile,
                        () => onReplaceActivePane?.(profile.id),
                        false,
                      ),
                    )}
                  </ul>
                </div>
              ) : null}
            </div>
          )
        ) : sections.length === 0 ? (
          <p className="px-sm py-md font-ui text-body-sm text-on-surface-muted">
            {t("sessSwitcherEmpty")}
          </p>
        ) : (
          <div className="scroll-fade-y flex flex-1 flex-col gap-sm overflow-y-auto">
            {sections.map((section) => (
              <div key={section.key} className="flex flex-col gap-2xs">
                <p
                  data-testid={SESS_SWITCHER_GROUP}
                  className="px-sm font-ui text-label-sm text-on-surface-muted"
                >
                  {section.label}
                </p>
                <ul className="flex flex-col gap-2xs">
                  {section.items.map((profile) => {
                    const itemStatus = currentStatus(
                      observedById.get(profile.id),
                      t,
                    );
                    const isCurrent = profile.id === currentProfileId;
                    return (
                      <li key={profile.id} data-testid={SESS_SWITCHER_ITEM}>
                        <Link
                          data-testid={sessId("switcher-item", profile.id)}
                          to={`/session/${encodeURIComponent(profile.id)}`}
                          onClick={() => setOpen(false)}
                          aria-label={`${profile.name} (${itemStatus.label})`}
                          className={cn(
                            "tactile-press flex items-center justify-between gap-sm rounded-md px-sm py-xs font-ui text-body-md transition-colors hover:bg-surface-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
                            isCurrent
                              ? "bg-accent-subtle text-accent"
                              : "text-on-surface",
                          )}
                        >
                          <span className="relative flex min-w-none items-center gap-sm truncate">
                            <span
                              data-testid={sessId("switcher-dot", profile.id)}
                              aria-hidden="true"
                              className={statusDotClass(itemStatus.tone)}
                            />
                            <span className="truncate">{profile.name}</span>
                            <span className="sr-only">{itemStatus.label}</span>
                          </span>
                          {isCurrent ? (
                            <Check
                              aria-hidden="true"
                              className="size-(--component-icon-sm-size) shrink-0 text-accent"
                            />
                          ) : null}
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </div>
            ))}
          </div>
        )}
      </div>
    </Popover>
  );
}
