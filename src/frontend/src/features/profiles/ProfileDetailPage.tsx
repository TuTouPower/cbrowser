import { useState } from "react";
import { Link, useLocation, useParams } from "react-router";
import { motion } from "motion/react";
import { AlertCircle } from "lucide-react";
import {
  Banner,
  Button,
  EASE_OUT_QUINT,
  GroupChip,
  Presence,
  SPRING_SNAPPY,
  StatusBadge,
  Tooltip,
  useToast,
} from "../../shared/ui";
import { useI18n, type TranslationKey } from "../../i18n";
import { useApiClient } from "../../shared/api/client_context";
import {
  useActivateProfileMutation,
  useGroupsQuery,
  useProfileQuery,
  useProfileRuntimeQuery,
  useSetDesiredStateMutation,
  useStopProfileMutation,
} from "./useProfilesQuery";
import { useDesktopCapabilities } from "../desktop/useDesktopCapabilities";
import { ConfigTab } from "./ConfigTab";
import { ProfileEditDialog } from "./ProfileEditDialog";
import { SharedProfileBanners } from "./SharedProfileBanners";
import { MaintenanceTab } from "./MaintenanceTab";
import { ProfileFilesTab } from "../artifacts/ProfileFilesTab";
import { ProfileAutomationTab } from "../automation/ProfileAutomationTab";
import { statusDescriptor } from "./EnvironmentTable";

type TabKey = "config" | "files" | "automation" | "maintenance";

const TABS: Array<{ key: TabKey; label: TranslationKey }> = [
  { key: "config", label: "detailTabConfig" },
  { key: "files", label: "detailTabFiles" },
  { key: "automation", label: "detailTabAutomation" },
  { key: "maintenance", label: "detailTabMaintenance" },
];

export function ProfileDetailPage() {
  const { profileId = "" } = useParams<{ profileId: string }>();
  const { pathname } = useLocation();
  const { t } = useI18n();
  const client = useApiClient();
  const profileQuery = useProfileQuery(profileId, client);
  const runtimeQuery = useProfileRuntimeQuery(profileId, client);
  const groupsQuery = useGroupsQuery(client);
  const profile = profileQuery.data;
  const runtime = runtimeQuery.data;
  const groups = groupsQuery.data;
  const [editOpen, setEditOpen] = useState(false);
  const startMutation = useSetDesiredStateMutation(client);
  const stopMutation = useStopProfileMutation(client);
  const capabilities = useDesktopCapabilities();
  const activateMutation = useActivateProfileMutation(client);
  const toast = useToast();
  const platformRunnable =
    !profile?.unrunnable_on_host &&
    capabilities.runnable_platforms.includes(
      profile?.fingerprint_platform ?? "windows",
    );

  const activeTab: TabKey = pathname.endsWith("/files")
    ? "files"
    : pathname.endsWith("/automation")
      ? "automation"
      : pathname.endsWith("/maintenance")
        ? "maintenance"
        : "config";

  const status = statusDescriptor(runtime?.observed_state);
  const group = groups?.find((item) => item.id === profile?.group_id);
  const profileLoadError = profileQuery.isError
    ? (profileQuery.error?.message ?? t("runtimeStateUnknown"))
    : null;
  const runtimeLoadError = runtimeQuery.isError
    ? (runtimeQuery.error?.message ?? t("runtimeStateUnknown"))
    : null;
  const controlPending = startMutation.isPending || stopMutation.isPending;
  const controlError =
    startMutation.isError || stopMutation.isError
      ? ((startMutation.error ?? stopMutation.error)?.message ??
        t("runtimeStateUnknown"))
      : null;

  if (profileLoadError) {
    return (
      <div
        data-testid="profile-detail-view"
        className="flex flex-col gap-lg p-lg"
      >
        <Banner tone="danger" testId="profile-detail-error">
          <span>{profileLoadError}</span>
          <Button
            size="sm"
            data-testid="profile-detail-retry"
            onClick={() => {
              if (profileQuery.isError) void profileQuery.refetch();
              if (runtimeQuery.isError) void runtimeQuery.refetch();
              if (groupsQuery.isError) void groupsQuery.refetch();
            }}
          >
            {t("retryAction")}
          </Button>
        </Banner>
      </div>
    );
  }

  return (
    <div
      data-testid="profile-detail-view"
      className="flex flex-col gap-lg p-lg"
    >
      <header className="flex flex-wrap items-center gap-md">
        <div className="flex items-center gap-xs">
          <h1 className="font-ui text-headline-md text-balance text-on-surface">
            {profile?.name ?? ""}
          </h1>
          {profile?.notes && (
            <Tooltip content={profile.notes}>
              <span
                data-testid="profile-detail-note-trigger"
                aria-label={profile.notes}
                className="inline-flex shrink-0 cursor-help items-center text-on-surface-muted hover:text-on-surface"
              >
                <AlertCircle
                  aria-hidden="true"
                  className="size-(--component-icon-md-size) shrink-0"
                />
              </span>
            </Tooltip>
          )}
        </div>
        <div data-testid="profile-detail-status">
          <StatusBadge tone={status.tone} label={t(status.label)} />
        </div>
        {group && (
          <div data-testid="profile-detail-group">
            <GroupChip label={group.name} hue={group.color} />
          </div>
        )}
        {!capabilities.remote_display_supported &&
        capabilities.window_activation_supported ? (
          <Button
            data-testid="profile-detail-activate"
            variant="secondary"
            disabled={!platformRunnable}
            title={
              platformRunnable
                ? undefined
                : t("desktopPlatformNotRunnableReason")
            }
            onClick={() =>
              activateMutation.mutate(profileId, {
                onSuccess: () => toast.show(t("desktopWindowActivated")),
                onError: (error) => toast.show(error.message),
              })
            }
          >
            {t("desktopOpenWindow")}
          </Button>
        ) : (
          <Link
            data-testid="profile-detail-open-session"
            to={`/session/${profileId}`}
            className="tactile-press inline-flex h-(--component-button-primary-height) items-center justify-center rounded-md bg-surface-subtle px-md font-ui text-label-md text-on-surface shadow-card hover:bg-surface-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
          >
            {t("detailOpenSession")}
          </Link>
        )}
        <Button
          data-testid="profile-detail-start"
          variant="primary"
          disabled={controlPending || !platformRunnable}
          title={
            platformRunnable
              ? undefined
              : t("desktopPlatformNotRunnableReason")
          }
          onClick={() =>
            startMutation.mutate({ id: profileId, state: "running" })
          }
        >
          {t("detailStart")}
        </Button>
        <Button
          data-testid="profile-detail-stop"
          variant="stop"
          disabled={controlPending}
          onClick={() => stopMutation.mutate(profileId)}
        >
          {t("detailStop")}
        </Button>
        <Button
          data-testid="profile-detail-edit"
          onClick={() => setEditOpen(true)}
        >
          {t("detailEditParams")}
        </Button>
      </header>

      {!platformRunnable && (
        <Banner tone="warning" testId="profile-detail-platform-unrunnable">
          {t("desktopPlatformNotRunnable", {
            platform:
              profile?.fingerprint_platform === "macos"
                ? t("formPlatformMacos")
                : t("formPlatformWindows"),
          })}
          {" — "}
          {t("desktopPlatformNotRunnableReason")}
        </Banner>
      )}
      {controlError && (
        <Banner tone="danger" testId="profile-detail-control-error">
          {controlError}
        </Banner>
      )}
      {runtimeLoadError && (
        <Banner tone="danger" testId="profile-detail-runtime-error">
          <span>{runtimeLoadError}</span>
          <Button
            size="sm"
            data-testid="profile-detail-runtime-retry"
            onClick={() => void runtimeQuery.refetch()}
          >
            {t("retryAction")}
          </Button>
        </Banner>
      )}

      <nav
        data-testid="profile-detail-tabs"
        className="inline-flex w-fit flex-wrap items-center gap-2xs rounded-lg bg-surface-subtle p-xs shadow-card"
      >
        {TABS.map((tab) => {
          const isActive = activeTab === tab.key;
          return (
            <Link
              key={tab.key}
              data-testid={`profile-tab-${tab.key}`}
              aria-current={isActive ? "page" : undefined}
              to={`/profiles/${profileId}/${tab.key}`}
              className={`tactile-press relative rounded-md px-md py-sm font-ui text-label-md focus-visible:outline-2 focus-visible:outline-focus ${
                isActive
                  ? "text-on-surface"
                  : "text-on-surface-muted hover:text-on-surface"
              }`}
            >
              {isActive ? (
                <motion.span
                  layoutId="profile-detail-active-tab"
                  transition={SPRING_SNAPPY}
                  className="absolute inset-none rounded-md bg-surface shadow-pill"
                />
              ) : null}
              <span className="relative z-10">{t(tab.label)}</span>
            </Link>
          );
        })}
      </nav>

      <Presence mode="popLayout" initial={false}>
        <motion.div
          key={activeTab}
          initial={{ opacity: 0, y: 4, filter: "blur(3px)" }}
          animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
          exit={{
            opacity: 0,
            y: -3,
            filter: "blur(2px)",
            transition: { duration: 0.13, ease: EASE_OUT_QUINT },
          }}
          transition={{ duration: 0.17, ease: EASE_OUT_QUINT }}
          className="flex flex-col gap-lg"
        >
          {activeTab === "config" ? (
            <ConfigTab profileId={profileId} />
          ) : (
            <>
              <SharedProfileBanners profileId={profileId} />
              {activeTab === "files" ? (
                <ProfileFilesTab profileId={profileId} />
              ) : activeTab === "automation" ? (
                <ProfileAutomationTab profileId={profileId} />
              ) : (
                <MaintenanceTab profileId={profileId} />
              )}
            </>
          )}
        </motion.div>
      </Presence>

      <ProfileEditDialog
        open={editOpen}
        profile={profile ?? null}
        onOpenChange={setEditOpen}
      />
    </div>
  );
}
