import { motion } from "motion/react";
import { LayoutGrid, List, Plus, Zap } from "lucide-react";
import { useI18n } from "../../i18n";
import {
  Button,
  IconButton,
  SPRING_SNAPPY,
  SearchField,
  SearchableSelect,
  Select,
  type SelectOption,
} from "../../shared/ui";
import type {
  ProxySchemeFilter,
  ProxySort,
  ProxyStatusFilter,
} from "./useProxyFilters";
import type { ProxyLayout } from "./useProxyLayout";

export type {
  ProxySchemeFilter,
  ProxySort,
  ProxyStatusFilter,
} from "./useProxyFilters";
export type { ProxyLayout } from "./useProxyLayout";

export interface ProxyListToolbarProps {
  query: string;
  onQueryChange: (value: string) => void;
  scheme: ProxySchemeFilter;
  onSchemeChange: (value: ProxySchemeFilter) => void;
  country: string;
  onCountryChange: (value: string) => void;
  countries: Array<{ value: string; label: string }>;
  city: string;
  onCityChange: (value: string) => void;
  cities: Array<{ value: string; label: string }>;
  status?: ProxyStatusFilter;
  onStatusChange?: (value: ProxyStatusFilter) => void;
  sort?: ProxySort;
  onSortChange?: (value: ProxySort) => void;
  layout?: ProxyLayout;
  onLayoutChange?: (layout: ProxyLayout) => void;
  onProbeAll?: () => void;
  probingAll?: boolean;
  onAdd: () => void;
}

export function ProxyListToolbar({
  query,
  onQueryChange,
  scheme,
  onSchemeChange,
  country,
  onCountryChange,
  countries,
  city,
  onCityChange,
  cities,
  status = "all",
  onStatusChange,
  sort = "default",
  onSortChange,
  layout = "list",
  onLayoutChange,
  onProbeAll,
  probingAll = false,
  onAdd,
}: ProxyListToolbarProps) {
  const { t } = useI18n();

  const schemeOptions: SelectOption[] = [
    { value: "all", label: t("proxyFilterAll") },
    { value: "http", label: "HTTP" },
    { value: "https", label: "HTTPS" },
    { value: "socks5", label: "SOCKS5" },
  ];

  const countryOptions: SelectOption[] = [
    { value: "all", label: t("proxyFilterAllCountries") },
    ...countries,
  ];

  const cityOptions: SelectOption[] = [
    { value: "all", label: t("proxyFilterAllCities") },
    ...cities,
  ];

  const statusOptions: SelectOption[] = [
    { value: "all", label: t("proxyFilterStatusAll") },
    { value: "ok", label: t("proxyFilterStatusOk") },
    { value: "failed", label: t("proxyFilterStatusFailed") },
    { value: "pending", label: t("proxyFilterStatusPending") },
    { value: "unknown", label: t("proxyFilterStatusUnknown") },
  ];

  const sortOptions: SelectOption[] = [
    { value: "default", label: t("proxySortDefault") },
    { value: "latency", label: t("proxySortLatency") },
    { value: "name", label: t("proxySortName") },
    { value: "name_desc", label: t("proxySortNameDesc") },
    { value: "used_by", label: t("proxySortUsedBy") },
    { value: "status", label: t("proxySortStatus") },
  ];

  return (
    <div className="flex flex-wrap items-center justify-between gap-sm">
      <div className="flex flex-wrap items-center gap-sm">
        <SearchField
          data-testid="proxy-search"
          label={t("proxySearch")}
          placeholder={t("proxySearch")}
          value={query}
          onChange={(event) => onQueryChange(event.target.value)}
          containerClassName="w-(--component-search-field-width)"
        />
        <div data-testid="proxy-scheme-filter">
          <Select
            ariaLabel={t("proxyFilterScheme")}
            value={scheme}
            onValueChange={(value) =>
              onSchemeChange(value as ProxySchemeFilter)
            }
            options={schemeOptions}
          />
        </div>
        {onStatusChange && (
          <div data-testid="proxy-status-filter">
            <Select
              ariaLabel={t("proxyFilterStatus")}
              value={status}
              onValueChange={(value) =>
                onStatusChange(value as ProxyStatusFilter)
              }
              options={statusOptions}
            />
          </div>
        )}
        <div data-testid="proxy-country-filter">
          <SearchableSelect
            ariaLabel={t("proxyFilterCountry")}
            value={country}
            onValueChange={onCountryChange}
            options={countryOptions}
            searchPlaceholder={t("searchCountries")}
            noResultsLabel={t("noMatchingCountries")}
          />
        </div>
        <div data-testid="proxy-city-filter">
          <SearchableSelect
            ariaLabel={t("proxyFilterCity")}
            value={city}
            onValueChange={onCityChange}
            options={cityOptions}
            searchPlaceholder={t("searchCities")}
            noResultsLabel={t("noMatchingCities")}
          />
        </div>
        {onSortChange && (
          <div data-testid="proxy-sort-select">
            <Select
              ariaLabel={t("proxySortLabel")}
              value={sort}
              onValueChange={(value) => onSortChange(value as ProxySort)}
              options={sortOptions}
            />
          </div>
        )}
      </div>

      <div className="ml-auto flex items-center gap-sm">
        {onProbeAll && (
          <IconButton
            data-testid="proxy-probe-all"
            label={t("proxyProbeAll")}
            disabled={probingAll}
            onClick={onProbeAll}
          >
            <Zap
              aria-hidden="true"
              className="size-(--component-icon-md-size) shrink-0"
            />
          </IconButton>
        )}

        {onLayoutChange && (
          <div className="flex items-center gap-2xs rounded-md bg-surface-subtle p-2xs shadow-card">
            <button
              type="button"
              data-testid="proxy-layout-list"
              aria-label={t("envLayoutList")}
              title={t("envLayoutList")}
              onClick={() => onLayoutChange("list")}
              className={`tactile-press relative inline-flex size-(--container-control-sm) items-center justify-center rounded-sm focus-visible:outline-2 focus-visible:outline-focus ${
                layout === "list"
                  ? "text-on-accent"
                  : "text-on-surface-muted hover:text-on-surface"
              }`}
            >
              {layout === "list" ? (
                <motion.span
                  layoutId="proxy-layout-toggle-pill"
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
              data-testid="proxy-layout-card"
              aria-label={t("envLayoutCard")}
              title={t("envLayoutCard")}
              onClick={() => onLayoutChange("card")}
              className={`tactile-press relative inline-flex size-(--container-control-sm) items-center justify-center rounded-sm focus-visible:outline-2 focus-visible:outline-focus ${
                layout === "card"
                  ? "text-on-accent"
                  : "text-on-surface-muted hover:text-on-surface"
              }`}
            >
              {layout === "card" ? (
                <motion.span
                  layoutId="proxy-layout-toggle-pill"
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
        )}

        <Button data-testid="proxy-add" variant="primary" onClick={onAdd}>
          <Plus
            aria-hidden="true"
            className="size-(--component-icon-md-size) shrink-0"
          />
          <span>{t("proxyAdd")}</span>
        </Button>
      </div>
    </div>
  );
}
