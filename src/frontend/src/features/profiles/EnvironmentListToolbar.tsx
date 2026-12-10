import { motion } from "motion/react";
import { Download, FolderCog, LayoutGrid, List, Plus } from "lucide-react";
import { useI18n } from "../../i18n";
import {
  Button,
  EASE_OUT_QUINT,
  Presence,
  SPRING_SNAPPY,
  SearchField,
  SearchableSelect,
  Select,
  type SelectOption,
} from "../../shared/ui";
import {
  isFiltered,
  type EnvironmentFilters,
  type EnvironmentPlatformFilter,
  type EnvironmentSort,
  type EnvironmentStatusFilter,
  type SetEnvironmentFilter,
} from "./useEnvironmentFilters";
import type { EnvironmentLayout } from "./useEnvironmentLayout";

export interface EnvironmentListToolbarProps {
  filters: EnvironmentFilters;
  setFilter: SetEnvironmentFilter;
  layout: EnvironmentLayout;
  setLayout: (layout: EnvironmentLayout) => void;
  onNew: () => void;
  onImport: () => void;
  /** t0368: Chrome 导入入口仅桌面 APP 显示（容器部署不渲染）。 */
  showImport: boolean;
  onManageGroups: () => void;
  groups: Array<{ id: string; name: string }>;
  proxies: Array<{ id: string; name: string }>;
  onClearFilters: () => void;
}

const MANAGE_GROUPS_VALUE = "__manage__";

export function EnvironmentListToolbar({
  filters,
  setFilter,
  layout,
  setLayout,
  onNew,
  onImport,
  showImport,
  onManageGroups,
  groups,
  proxies,
  onClearFilters,
}: EnvironmentListToolbarProps) {
  const { t } = useI18n();

  const statusOptions: SelectOption[] = [
    { value: "all", label: t("envFilterAll") },
    { value: "running", label: t("statusRunning") },
    { value: "stopped", label: t("statusStopped") },
    { value: "error", label: t("statusError") },
  ];
  const groupOptions: SelectOption[] = [
    { value: "all", label: t("envFilterAllGroups") },
    { value: "ungrouped", label: t("envFilterUngrouped") },
    ...groups.map((item) => ({ value: item.id, label: item.name })),
    { value: MANAGE_GROUPS_VALUE, label: t("envManageGroups") },
  ];
  const platformOptions: SelectOption[] = [
    { value: "all", label: t("envFilterAllPlatforms") },
    { value: "windows", label: t("formPlatformWindows") },
    { value: "macos", label: t("formPlatformMacos") },
  ];
  const proxyOptions: SelectOption[] = [
    { value: "all", label: t("envFilterProxy") },
    { value: "direct", label: t("envDirect") },
    ...proxies.map((item) => ({ value: item.id, label: item.name })),
  ];
  const sortOptions: SelectOption[] = [
    { value: "manual", label: t("envSortManual") },
    { value: "status", label: t("envSortStatus") },
    { value: "recent", label: t("envSortRecent") },
    { value: "name", label: t("envSortName") },
    { value: "name_desc", label: t("envSortNameDesc") },
    { value: "created", label: t("envSortCreated") },
  ];
  const normalizedSort = filters.sort === "default" ? "manual" : filters.sort;

  return (
    <div className="flex flex-wrap items-center justify-between gap-sm">
      <div className="flex flex-wrap items-center gap-sm">
        <SearchField
          data-testid="env-search"
          label={t("envSearch")}
          placeholder={t("envSearch")}
          value={filters.q}
          onChange={(event) => setFilter("q", event.target.value)}
          containerClassName="w-(--component-search-field-width)"
        />
        <div data-testid="env-status-filter">
          <Select
            ariaLabel={t("envFilterAll")}
            value={filters.status}
            onValueChange={(value) =>
              setFilter("status", value as EnvironmentStatusFilter)
            }
            options={statusOptions}
          />
        </div>
        <SearchableSelect
          ariaLabel={t("envFilterAllGroups")}
          value={filters.group}
          onValueChange={(value) => {
            if (value === MANAGE_GROUPS_VALUE) onManageGroups();
            else setFilter("group", value);
          }}
          options={groupOptions}
          searchPlaceholder={t("searchGroups")}
          noResultsLabel={t("noMatchingGroups")}
        />
        <div data-testid="env-platform-filter">
          <Select
            ariaLabel={t("envFilterPlatform")}
            value={filters.platform ?? "all"}
            onValueChange={(value) =>
              setFilter("platform", value as EnvironmentPlatformFilter)
            }
            options={platformOptions}
          />
        </div>
        <SearchableSelect
          ariaLabel={t("envFilterProxy")}
          value={filters.proxy}
          onValueChange={(value) => setFilter("proxy", value)}
          options={proxyOptions}
          searchPlaceholder={t("proxySearch")}
          noResultsLabel={t("noMatchingProxies")}
        />
        <div data-testid="env-sort-select">
          <Select
            ariaLabel={t("sortByLabel")}
            value={normalizedSort}
            onValueChange={(value) =>
              setFilter("sort", value as EnvironmentSort)
            }
            options={sortOptions}
          />
        </div>
        <Presence initial={false}>
          {isFiltered(filters) ? (
            <motion.div
              key="env-clear-filters"
              initial={{ opacity: 0, scale: 0.95, filter: "blur(3px)" }}
              animate={{ opacity: 1, scale: 1, filter: "blur(0px)" }}
              exit={{
                opacity: 0,
                scale: 0.95,
                filter: "blur(2px)",
                transition: { duration: 0.12, ease: EASE_OUT_QUINT },
              }}
              transition={{ duration: 0.16, ease: EASE_OUT_QUINT }}
            >
              <Button
                data-testid="env-clear-filters"
                size="sm"
                onClick={onClearFilters}
              >
                {t("envClearFilters")}
              </Button>
            </motion.div>
          ) : null}
        </Presence>
      </div>

      <div className="ml-auto flex items-center gap-sm">
        {showImport && (
          <Button
            data-testid="env-import-chrome"
            variant="secondary"
            onClick={onImport}
          >
            <Download
              aria-hidden="true"
              className="size-(--component-icon-md-size) shrink-0"
            />
            <span>{t("envImportChrome")}</span>
          </Button>
        )}
        <Button
          data-testid="env-manage-groups"
          variant="secondary"
          onClick={onManageGroups}
        >
          <FolderCog
            aria-hidden="true"
            className="size-(--component-icon-md-size) shrink-0"
          />
          <span>{t("envManageGroups")}</span>
        </Button>

        <div className="flex items-center gap-2xs rounded-md bg-surface-subtle p-2xs shadow-card">
          <button
            type="button"
            data-testid="env-layout-list"
            aria-label={t("envLayoutList")}
            title={t("envLayoutList")}
            onClick={() => setLayout("list")}
            className={`tactile-press relative inline-flex size-(--container-control-sm) items-center justify-center rounded-sm focus-visible:outline-2 focus-visible:outline-focus ${
              layout === "list"
                ? "text-on-accent"
                : "text-on-surface-muted hover:text-on-surface"
            }`}
          >
            {layout === "list" ? (
              <motion.span
                layoutId="env-layout-toggle-pill"
                transition={SPRING_SNAPPY}
                className="absolute inset-none rounded-sm bg-accent shadow-pill"
              />
            ) : null}
            <List
              aria-hidden="true"
              className="relative z-10 size-(--component-icon-md-size) shrink-0"
            />
          </button>
          <button
            type="button"
            data-testid="env-layout-card"
            aria-label={t("envLayoutCard")}
            title={t("envLayoutCard")}
            onClick={() => setLayout("card")}
            className={`tactile-press relative inline-flex size-(--container-control-sm) items-center justify-center rounded-sm focus-visible:outline-2 focus-visible:outline-focus ${
              layout === "card"
                ? "text-on-accent"
                : "text-on-surface-muted hover:text-on-surface"
            }`}
          >
            {layout === "card" ? (
              <motion.span
                layoutId="env-layout-toggle-pill"
                transition={SPRING_SNAPPY}
                className="absolute inset-none rounded-sm bg-accent shadow-pill"
              />
            ) : null}
            <LayoutGrid
              aria-hidden="true"
              className="relative z-10 size-(--component-icon-md-size) shrink-0"
            />
          </button>
        </div>

        <Button data-testid="env-new" variant="primary" onClick={onNew}>
          <Plus
            aria-hidden="true"
            className="size-(--component-icon-md-size) shrink-0"
          />
          <span>{t("envNew")}</span>
        </Button>
      </div>
    </div>
  );
}
