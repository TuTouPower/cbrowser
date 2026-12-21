import { useCallback, useEffect, useState } from "react";
import { motion } from "motion/react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useI18n } from "../../i18n";
import { Button } from "./Button";
import { SPRING_SNAPPY } from "./MotionPrimitives";
import { Select, type SelectOption } from "./Select";

export const COLLECTION_PAGE_SIZES = [20, 50, 100, 200] as const;
export type CollectionPageSize = (typeof COLLECTION_PAGE_SIZES)[number];

export function isCollectionPageSize(value: number): value is CollectionPageSize {
  return (COLLECTION_PAGE_SIZES as readonly number[]).includes(value);
}

export function usePersistentPageSize(
  storageKey: string,
  defaultSize: CollectionPageSize = 50,
): [CollectionPageSize, (next: CollectionPageSize) => void] {
  const [pageSize, setPageSizeState] = useState<CollectionPageSize>(() => {
    try {
      const raw = localStorage.getItem(storageKey);
      const parsed = raw ? Number(raw) : NaN;
      return isCollectionPageSize(parsed) ? parsed : defaultSize;
    } catch {
      return defaultSize;
    }
  });

  const setPageSize = useCallback(
    (next: CollectionPageSize) => {
      setPageSizeState(next);
      try {
        localStorage.setItem(storageKey, String(next));
      } catch {
        // Ignore storage write failures in private/restricted contexts
      }
    },
    [storageKey],
  );

  return [pageSize, setPageSize];
}

export function useClampedCollectionPage(
  page: number,
  totalPages: number,
  setPage: (page: number) => void,
): number {
  const safeTotalPages = Math.max(1, totalPages);
  const safePage = Math.min(Math.max(1, page), safeTotalPages);
  useEffect(() => {
    if (page !== safePage) setPage(safePage);
  }, [page, safePage, setPage]);
  return safePage;
}

export type PaginationToken = number | "ellipsis-start" | "ellipsis-end";

export function buildPaginationTokens(
  page: number,
  totalPages: number,
): PaginationToken[] {
  if (totalPages <= 7) {
    return Array.from({ length: totalPages }, (_, idx) => idx + 1);
  }
  const tokens: PaginationToken[] = [1];
  const windowStart = Math.max(2, Math.min(page - 1, totalPages - 3));
  const windowEnd = Math.min(totalPages - 1, Math.max(page + 1, 4));
  if (windowStart > 2) {
    tokens.push("ellipsis-start");
  }
  for (let current = windowStart; current <= windowEnd; current += 1) {
    tokens.push(current);
  }
  if (windowEnd < totalPages - 1) {
    tokens.push("ellipsis-end");
  }
  tokens.push(totalPages);
  return tokens;
}

export interface CollectionPaginationProps {
  testIdPrefix: string;
  page: number;
  totalPages: number;
  total: number;
  pageSize: CollectionPageSize;
  onPageChange: (page: number) => void;
  onPageSizeChange: (pageSize: CollectionPageSize) => void;
}

export function CollectionPagination({
  testIdPrefix,
  page,
  totalPages,
  total,
  pageSize,
  onPageChange,
  onPageSizeChange,
}: CollectionPaginationProps) {
  const { t } = useI18n();
  if (total <= 0) {
    return null;
  }

  const safeTotalPages = Math.max(1, totalPages);
  const safePage = Math.min(Math.max(1, page), safeTotalPages);
  const tokens = buildPaginationTokens(safePage, safeTotalPages);
  const sizeOptions: SelectOption[] = COLLECTION_PAGE_SIZES.map((size) => ({
    value: String(size),
    label: t("pageSizeOption", { size }),
  }));

  return (
    <nav
      aria-label={t("pageStatus", {
        page: safePage,
        pages: safeTotalPages,
        total,
      })}
      data-testid={`${testIdPrefix}-pager`}
      className="flex flex-wrap items-center gap-md rounded-lg bg-surface px-md py-sm font-ui text-body-sm text-on-surface shadow-card tabular-nums"
    >
      <span
        data-testid={`${testIdPrefix}-page-status`}
        className="text-on-surface-muted tabular-nums"
      >
        {t("pageStatus", {
          page: safePage,
          pages: safeTotalPages,
          total,
        })}
      </span>

      <div data-testid={`${testIdPrefix}-page-size`} className="shrink-0">
        <Select
          ariaLabel={t("pageSizeLabel")}
          value={String(pageSize)}
          onValueChange={(raw) => {
            const parsed = Number(raw);
            if (isCollectionPageSize(parsed)) {
              onPageSizeChange(parsed);
            }
          }}
          options={sizeOptions}
        />
      </div>

      <div className="flex flex-wrap items-center gap-xs">
        <Button
          size="sm"
          data-testid={`${testIdPrefix}-prev-page`}
          disabled={safePage <= 1}
          onClick={() => onPageChange(Math.max(1, safePage - 1))}
        >
          <ChevronLeft
            aria-hidden="true"
            className="size-(--component-icon-sm-size) shrink-0"
          />
          <span>{t("pagePrev")}</span>
        </Button>

        {tokens.map((token) =>
          typeof token === "number" ? (
            <button
              key={token}
              type="button"
              data-testid={`${testIdPrefix}-page-${token}`}
              aria-label={t("pageGoTo", { page: token })}
              aria-current={token === safePage ? "page" : undefined}
              onClick={() => onPageChange(token)}
              className={`tactile-press relative inline-flex h-(--container-control-sm) min-w-(--container-control-sm) cursor-pointer items-center justify-center rounded-md px-sm font-mono text-mono-md tabular-nums focus-visible:outline-2 focus-visible:outline-focus ${
                token === safePage
                  ? "text-on-accent"
                  : "bg-surface text-on-surface shadow-card hover:bg-surface-hover"
              }`}
            >
              {token === safePage ? (
                <motion.span
                  layoutId={`${testIdPrefix}-active-page-pill`}
                  transition={SPRING_SNAPPY}
                  className="absolute inset-none rounded-md bg-accent shadow-pill"
                />
              ) : null}
              <span className="relative z-10">{token}</span>
            </button>
          ) : (
            <span
              key={token}
              aria-hidden="true"
              className="px-xs font-mono text-mono-md text-on-surface-muted"
            >
              …
            </span>
          ),
        )}

        <Button
          size="sm"
          data-testid={`${testIdPrefix}-next-page`}
          disabled={safePage >= safeTotalPages}
          onClick={() => onPageChange(Math.min(safeTotalPages, safePage + 1))}
        >
          <span>{t("pageNext")}</span>
          <ChevronRight
            aria-hidden="true"
            className="size-(--component-icon-sm-size) shrink-0"
          />
        </Button>
      </div>
    </nav>
  );
}
