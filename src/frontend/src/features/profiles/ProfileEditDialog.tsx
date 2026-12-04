import { useEffect, useState } from "react";
import { Banner, Dialog } from "../../shared/ui";
import { useI18n } from "../../i18n";
import { useApiClient } from "../../shared/api/client_context";
import type {
  ProfileCreateRequest,
  ProfileResponse,
  ProfileRuntimeProjection,
  ProfileUpdateRequest,
} from "../../shared/api/types";
import {
  useApplyConfigRestart,
  useProfileRuntimeQuery,
  useUpdateProfileMutation,
} from "./useProfilesQuery";
import { ProfileForm } from "./ProfileForm";

type EditableProfile = ProfileResponse & {
  runtime?: ProfileRuntimeProjection | null;
};

export function ProfileEditDialog({
  open,
  profile,
  onOpenChange,
}: {
  open: boolean;
  profile: EditableProfile | null;
  onOpenChange: (open: boolean) => void;
}) {
  const { t } = useI18n();
  const client = useApiClient();
  const updateMutation = useUpdateProfileMutation(client);
  const applyRestart = useApplyConfigRestart(client);
  const runtimeQuery = useProfileRuntimeQuery(
    open ? profile?.id : null,
    client,
  );
  const [saveError, setSaveError] = useState<string | null>(null);
  const [savedOverride, setSavedOverride] = useState<ProfileResponse | null>(
    null,
  );
  const [pendingOverride, setPendingOverride] = useState(false);

  useEffect(() => {
    setSaveError(null);
    setSavedOverride(null);
    setPendingOverride(false);
  }, [open, profile?.id]);

  const handleOpenChange = (nextOpen: boolean) => {
    setSaveError(null);
    if (!nextOpen) {
      setSavedOverride(null);
      setPendingOverride(false);
    }
    onOpenChange(nextOpen);
  };

  const handleSubmit = async (
    values: ProfileCreateRequest | ProfileUpdateRequest,
  ) => {
    if (!profile) return;
    setSaveError(null);
    try {
      await updateMutation.mutateAsync({
        id: profile.id,
        data: values as ProfileUpdateRequest,
      });
    } catch (err) {
      const reason = err instanceof Error ? err.message : String(err);
      setSaveError(t("formSaveFailed", { error: reason }));
      return;
    }
    onOpenChange(false);
  };

  const handleSubmitAndRestart = async (diff: ProfileUpdateRequest) => {
    if (!profile) return;
    setSaveError(null);
    if (Object.keys(diff).length > 0) {
      try {
        const updated = await updateMutation.mutateAsync({
          id: profile.id,
          data: diff,
        });
        setSavedOverride(updated);
        setPendingOverride(true);
      } catch (err) {
        const reason = err instanceof Error ? err.message : String(err);
        setSaveError(t("formSaveFailed", { error: reason }));
        return;
      }
    }
    try {
      await new Promise<void>((resolve, reject) => {
        applyRestart.apply(profile.id, {
          onSuccess: () => resolve(),
          onError: (err) => reject(err),
        });
      });
    } catch (err) {
      const reason = err instanceof Error ? err.message : String(err);
      setSaveError(t("formRestartFailed", { error: reason }));
      return;
    }
    onOpenChange(false);
  };

  const observedState =
    runtimeQuery.data?.observed_state ??
    profile?.runtime?.observed_state ??
    "stopped";
  const isRunning =
    observedState === "running" || observedState === "starting";
  const configPending =
    Boolean(
      runtimeQuery.data?.config_pending ??
        profile?.runtime?.config_pending ??
        false,
    ) || pendingOverride;
  const applyScope = profile ? applyRestart.scope(profile.id) : null;
  const effectiveInitial = savedOverride ?? profile;

  return (
    <Dialog
      trigger={<span />}
      title={t("envEdit")}
      size="lg"
      open={open}
      onOpenChange={handleOpenChange}
    >
      <div data-testid="env-edit-dialog" className="flex flex-col gap-md">
        {saveError ? (
          <Banner tone="danger" testId="env-edit-error">
            {saveError}
          </Banner>
        ) : null}
        {effectiveInitial ? (
          <ProfileForm
            key={effectiveInitial.id}
            mode="edit"
            initial={effectiveInitial}
            onSubmit={handleSubmit}
            onSubmitAndRestart={handleSubmitAndRestart}
            submitLabel={t("formSave")}
            submitAndRestartLabel={t("formSaveAndRestart")}
            isRunning={isRunning}
            configPending={configPending}
            isPending={updateMutation.isPending || Boolean(applyScope?.isPending)}
          />
        ) : null}
      </div>
    </Dialog>
  );
}
