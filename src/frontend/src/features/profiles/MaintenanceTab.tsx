import { useState } from "react";
import { useNavigate } from "react-router";
import { motion } from "motion/react";
import {
  Banner,
  Button,
  EASE_OUT_QUINT,
  Presence,
  SPRING_SNAPPY,
  SmoothHeight,
} from "../../shared/ui";
import { useI18n } from "../../i18n";
import { useApiClient } from "../../shared/api/client_context";
import { ApiError } from "../../shared/api/client";
import {
  useDeleteProfileMutation,
  useDuplicateProfileMutation,
  useProfileRuntimeQuery,
  useResetProfileMutation,
} from "./useProfilesQuery";

export function MaintenanceTab({ profileId }: { profileId: string }) {
  const { t } = useI18n();
  const client = useApiClient();
  const navigate = useNavigate();
  const { data: runtime } = useProfileRuntimeQuery(profileId, client);
  const duplicateMutation = useDuplicateProfileMutation(client);
  const resetMutation = useResetProfileMutation(client);
  const deleteMutation = useDeleteProfileMutation(client);
  const [error, setError] = useState<string | null>(null);
  const [confirmingReset, setConfirmingReset] = useState(false);
  const [confirmingDelete, setConfirmingDelete] = useState(false);

  const running = runtime ? runtime.observed_state !== "stopped" : true;

  const reportError = (err: unknown, fallback: string) => {
    setError(err instanceof Error ? err.message : fallback);
  };

  const handleDuplicate = (includeBrowserState: boolean) => {
    setError(null);
    duplicateMutation.mutate(
      { id: profileId, includeBrowserState },
      { onError: (err) => reportError(err, t("failedToDuplicateProfile")) },
    );
  };

  const handleResetConfirm = async () => {
    setError(null);
    try {
      await resetMutation.mutateAsync(profileId);
      setConfirmingReset(false);
    } catch (err: unknown) {
      reportError(err, t("failedToResetProfile"));
    }
  };

  const handleDelete = async () => {
    setError(null);
    try {
      await deleteMutation.mutateAsync(profileId);
      setConfirmingDelete(false);
      navigate("/", { replace: true });
    } catch (err: unknown) {
      if (err instanceof ApiError && err.errorCode === "profile_running") {
        setError(t("maintenanceDeleteRunningDisabled"));
      } else {
        setError(
          err instanceof Error ? err.message : t("failedToDeleteProfile"),
        );
      }
    }
  };

  return (
    <div data-testid="profile-maintenance-tab" className="flex flex-col gap-md">
      <SmoothHeight>
        <Presence initial={false}>
          {error ? (
            <motion.div
              key="maintenance-error"
              initial={{ opacity: 0, y: -4, filter: "blur(3px)" }}
              animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
              exit={{ opacity: 0, y: -4, filter: "blur(2px)" }}
              transition={{ duration: 0.15, ease: EASE_OUT_QUINT }}
            >
              <Banner tone="danger" testId="profile-maintenance-error">
                {error}
              </Banner>
            </motion.div>
          ) : null}
        </Presence>
      </SmoothHeight>

      <section
        data-testid="profile-maintenance-duplicate"
        className="flex flex-col gap-sm rounded-lg bg-surface p-lg shadow-card"
      >
        <h2 className="font-ui text-headline-md text-balance text-on-surface">
          {t("maintenanceDuplicateTitle")}
        </h2>
        <div className="flex flex-wrap gap-sm">
          <Button
            variant="secondary"
            disabled={duplicateMutation.isPending}
            onClick={() => handleDuplicate(false)}
          >
            {t("maintenanceDuplicateConfigOnly")}
          </Button>
          <Button
            variant="secondary"
            disabled={running || duplicateMutation.isPending}
            onClick={() => handleDuplicate(true)}
          >
            {t("maintenanceDuplicateWithState")}
          </Button>
        </div>
        {running && (
          <p className="font-ui text-label-sm text-pretty text-on-surface-muted">
            {t("maintenanceDuplicateRunningDisabled")}
          </p>
        )}
      </section>

      <section
        data-testid="profile-maintenance-reset"
        className="flex flex-col gap-sm rounded-lg bg-surface p-lg shadow-card"
      >
        <h2 className="font-ui text-headline-md text-balance text-on-surface">
          {t("maintenanceResetTitle")}
        </h2>
        <ul className="flex flex-col gap-xs font-ui text-body-sm text-pretty text-on-surface-muted">
          <li>{t("maintenanceResetClear")}</li>
          <li>{t("maintenanceResetKeep")}</li>
        </ul>
        <div className="flex flex-wrap items-center gap-sm">
          <Button
            variant="danger"
            disabled={resetMutation.isPending}
            data-testid="profile-maintenance-reset-request"
            onClick={() => setConfirmingReset(true)}
          >
            {t("maintenanceResetRequest")}
          </Button>
          <Presence initial={false}>
            {confirmingReset ? (
              <motion.div
                key="reset-confirm-actions"
                initial={{ opacity: 0, x: -6, scale: 0.96, filter: "blur(3px)" }}
                animate={{ opacity: 1, x: 0, scale: 1, filter: "blur(0px)" }}
                exit={{
                  opacity: 0,
                  x: -4,
                  scale: 0.96,
                  filter: "blur(2px)",
                  transition: { duration: 0.12, ease: EASE_OUT_QUINT },
                }}
                transition={SPRING_SNAPPY}
                className="flex flex-wrap items-center gap-sm"
              >
                <Button
                  variant="danger"
                  disabled={resetMutation.isPending}
                  data-testid="profile-maintenance-reset-confirm"
                  onClick={() => void handleResetConfirm()}
                >
                  {t("maintenanceResetConfirm")}
                </Button>
                <Button
                  variant="secondary"
                  data-testid="profile-maintenance-reset-cancel"
                  onClick={() => setConfirmingReset(false)}
                >
                  {t("cancel")}
                </Button>
              </motion.div>
            ) : null}
          </Presence>
        </div>
      </section>

      <section
        data-testid="profile-maintenance-delete"
        className="flex flex-col gap-sm rounded-lg bg-surface p-lg shadow-card"
      >
        <h2 className="font-ui text-headline-md text-balance text-on-surface">
          {t("maintenanceDeleteTitle")}
        </h2>
        <div className="flex flex-wrap items-center gap-sm">
          <Button
            variant="danger"
            disabled={running || deleteMutation.isPending}
            data-testid="profile-maintenance-delete-request"
            onClick={() => setConfirmingDelete(true)}
          >
            {t("delete")}
          </Button>
          <Presence initial={false}>
            {confirmingDelete ? (
              <motion.div
                key="delete-confirm-actions"
                initial={{ opacity: 0, x: -6, scale: 0.96, filter: "blur(3px)" }}
                animate={{ opacity: 1, x: 0, scale: 1, filter: "blur(0px)" }}
                exit={{
                  opacity: 0,
                  x: -4,
                  scale: 0.96,
                  filter: "blur(2px)",
                  transition: { duration: 0.12, ease: EASE_OUT_QUINT },
                }}
                transition={SPRING_SNAPPY}
                className="flex flex-wrap items-center gap-sm"
              >
                <span className="font-ui text-body-sm text-on-surface">
                  {t("maintenanceDeleteConfirm")}
                </span>
                <Button
                  variant="danger"
                  disabled={running || deleteMutation.isPending}
                  data-testid="profile-maintenance-delete-confirm"
                  onClick={() => void handleDelete()}
                >
                  {t("delete")}
                </Button>
                <Button
                  variant="secondary"
                  data-testid="profile-maintenance-delete-cancel"
                  onClick={() => setConfirmingDelete(false)}
                >
                  {t("cancel")}
                </Button>
              </motion.div>
            ) : null}
          </Presence>
        </div>
        {running && (
          <p className="font-ui text-label-sm text-pretty text-on-surface-muted">
            {t("maintenanceDeleteRunningDisabled")}
          </p>
        )}
      </section>
    </div>
  );
}
