import { useState } from "react";
import { Download, Unlink } from "lucide-react";
import { useI18n, type TranslationKey } from "../../i18n";
import { useApiClient } from "../../shared/api/client_context";
import type { ApiClient } from "../../shared/api/client";
import { Banner, Button, useToast } from "../../shared/ui";
import {
  useDeleteImportBindingMutation,
  useProfileImportBindingQuery,
} from "./useProfilesQuery";
import { ChromeImportDialog } from "./ChromeImportDialog";
import { useDesktopCapabilities } from "../desktop/useDesktopCapabilities";
import { formatRelativeTime } from "./formatRelativeTime";

const TYPE_ORDER = [
  "cookies",
  "local_storage",
  "indexed_db",
  "bookmarks",
  "history",
  "passwords",
  "preferences",
];

const TYPE_LABELS: Record<string, TranslationKey> = {
  cookies: "importTypeCookies",
  local_storage: "importTypeLocalStorage",
  indexed_db: "importTypeIndexedDb",
  bookmarks: "importTypeBookmarks",
  history: "importTypeHistory",
  passwords: "importTypePasswords",
  preferences: "importTypePreferences",
};

export interface ProfileImportBindingSectionProps {
  profileId: string;
  platform: string | null | undefined;
  client?: ApiClient;
}

export function ProfileImportBindingSection({
  profileId,
  platform,
  client,
}: ProfileImportBindingSectionProps) {
  const { t } = useI18n();
  const contextClient = useApiClient();
  const api = client ?? contextClient;
  const binding = useProfileImportBindingQuery(profileId, api);
  const unbind = useDeleteImportBindingMutation(api);
  const capabilities = useDesktopCapabilities();
  const toast = useToast();
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [importOpen, setImportOpen] = useState(false);

  const handleUnbind = async () => {
    setError(null);
    try {
      await unbind.mutateAsync(profileId);
      setConfirming(false);
      toast.show(t("importBindingUnbindDone"));
    } catch (err) {
      setError(
        t("importBindingUnbindFailed", {
          error: err instanceof Error ? err.message : String(err),
        }),
      );
    }
  };

  const value = binding.data ?? null;
  const counts = value
    ? Object.entries(value.type_counts).sort(
        ([a], [b]) => typeRank(a) - typeRank(b) || a.localeCompare(b),
      )
    : [];
  const platformMismatch =
    Boolean(value && platform && value.source_platform !== platform);

  return (
    <section
      data-testid="profile-import-binding"
      className="flex flex-col gap-md rounded-lg border border-outline bg-surface p-lg"
    >
      <div className="flex flex-wrap items-center justify-between gap-sm">
        <h2 className="font-ui text-headline-md text-on-surface">
          {t("importBindingTitle")}
        </h2>
        <Button
          data-testid="profile-import-binding-reimport"
          size="sm"
          variant="secondary"
          onClick={() => setImportOpen(true)}
        >
          <Download
            aria-hidden="true"
            className="size-(--component-icon-sm-size)"
          />
          <span>{t("importBindingReimport")}</span>
        </Button>
      </div>

      {binding.isLoading ? (
        <p className="font-ui text-body-sm text-on-surface-muted">
          {t("loading")}
        </p>
      ) : binding.isError ? (
        <Banner tone="danger" testId="profile-import-binding-error">
          {binding.error?.message ?? t("runtimeStateUnknown")}
        </Banner>
      ) : value ? (
        <>
          <dl
            data-testid="profile-import-binding-source"
            className="grid grid-cols-1 gap-sm sm:grid-cols-2"
          >
            <Detail label={t("importBindingBrowser")} value={value.browser} />
            <Detail
              label={t("importBindingProfile")}
              value={value.profile_identifier}
            />
            <Detail
              label={t("importBindingChromeVersion")}
              value={value.chrome_version || "-"}
            />
            <Detail
              label={t("importBindingSourcePlatform")}
              value={value.source_platform}
            />
            <Detail
              label={t("importBindingLastImport")}
              value={formatRelativeTime(value.last_imported_at)}
              title={value.last_imported_at}
            />
          </dl>

          {platformMismatch ? (
            <Banner tone="warning" testId="profile-import-binding-platform-warning">
              {t("importBindingPlatformMismatch", {
                source: value.source_platform,
                target: platform ?? "-",
              })}
            </Banner>
          ) : null}
          <Banner tone="warning" testId="profile-import-binding-egress-warning">
            {t("importBindingEgressWarning")}
          </Banner>

          <div className="flex flex-col gap-xs">
            <h3 className="font-ui text-label-md text-on-surface">
              {t("importBindingCounts")}
            </h3>
            {counts.length === 0 ? (
              <p className="font-ui text-body-sm text-on-surface-muted">
                {t("importBindingCountsEmpty")}
              </p>
            ) : (
              <ul
                data-testid="profile-import-binding-counts"
                className="flex flex-col gap-xs"
              >
                {counts.map(([type, outcome]) => (
                  <li
                    key={type}
                    data-testid={`profile-import-count-${type}`}
                    className="flex flex-wrap items-baseline gap-sm rounded-md border border-outline bg-surface-subtle px-md py-sm"
                  >
                    <span className="font-ui text-label-md text-on-surface">
                      {typeLabel(t, type)}
                    </span>
                    <span className="font-mono text-mono-md text-on-surface-muted">
                      {t("importCountsSummary", {
                        imported: outcome.imported,
                        skipped: outcome.skipped,
                        failed: outcome.failed,
                      })}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <p className="font-ui text-body-sm text-on-surface-muted">
            {t("importBindingConflictHint")}
          </p>

          {error ? (
            <Banner tone="danger" testId="profile-import-binding-unbind-error">
              {error}
            </Banner>
          ) : null}

          {confirming ? (
            <div
              data-testid="profile-import-binding-unbind-confirm-panel"
              className="flex flex-wrap items-center gap-sm rounded-md border border-warning bg-warning-soft p-md"
            >
              <p className="flex-1 font-ui text-body-sm text-on-surface">
                {t("importBindingUnbindConfirm")}
              </p>
              <Button
                data-testid="profile-import-binding-unbind-confirm"
                size="sm"
                variant="danger"
                disabled={unbind.isPending}
                onClick={() => void handleUnbind()}
              >
                {t("importBindingUnbind")}
              </Button>
              <Button
                data-testid="profile-import-binding-unbind-cancel"
                size="sm"
                onClick={() => setConfirming(false)}
              >
                {t("cancel")}
              </Button>
            </div>
          ) : (
            <div>
              <Button
                data-testid="profile-import-binding-unbind"
                size="sm"
                variant="secondary"
                onClick={() => setConfirming(true)}
              >
                <Unlink
                  aria-hidden="true"
                  className="size-(--component-icon-sm-size)"
                />
                <span>{t("importBindingUnbind")}</span>
              </Button>
            </div>
          )}
        </>
      ) : (
        <p
          data-testid="profile-import-binding-empty"
          className="font-ui text-body-sm text-on-surface-muted"
        >
          {t("importBindingNone")}
        </p>
      )}

      <ChromeImportDialog
        open={importOpen}
        onOpenChange={setImportOpen}
        importPort={capabilities.import_port ?? null}
        defaultTargetProfileId={profileId}
        client={api}
      />
    </section>
  );
}

function Detail({
  label,
  value,
  title,
}: {
  label: string;
  value: string;
  title?: string;
}) {
  return (
    <div className="flex flex-col gap-2xs">
      <dt className="font-ui text-label-sm text-on-surface-muted">{label}</dt>
      <dd className="font-mono text-mono-md text-on-surface" title={title}>
        {value}
      </dd>
    </div>
  );
}

function typeRank(type: string): number {
  const index = TYPE_ORDER.indexOf(type);
  return index === -1 ? TYPE_ORDER.length : index;
}

function typeLabel(
  t: (key: TranslationKey) => string,
  type: string,
): string {
  const key = TYPE_LABELS[type];
  return key ? t(key) : type;
}
