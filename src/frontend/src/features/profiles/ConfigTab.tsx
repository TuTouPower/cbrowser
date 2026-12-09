import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { motion } from "motion/react";
import { useI18n } from "../../i18n";
import { useApiClient } from "../../shared/api/client_context";
import type {
  ProfileCreateRequest,
  ProfileUpdateRequest,
} from "../../shared/api/types";
import {
  EASE_OUT_QUINT,
  Presence,
  SmoothHeight,
} from "../../shared/ui";
import {
  profileKeys,
  useProfileQuery,
  useUpdateProfileMutation,
} from "./useProfilesQuery";
import { ProfileForm } from "./ProfileForm";
import { ProfileImportBindingSection } from "./ProfileImportBindingSection";
import { SharedProfileBanners } from "./SharedProfileBanners";

export function ConfigTab({ profileId }: { profileId: string }) {
  const { t } = useI18n();
  const client = useApiClient();
  const queryClient = useQueryClient();
  const { data: profile } = useProfileQuery(profileId, client);
  const updateMutation = useUpdateProfileMutation(client);
  const [formKey, setFormKey] = useState(0);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveSuccess, setSaveSuccess] = useState(false);

  const handleSubmit = async (
    values: ProfileCreateRequest | ProfileUpdateRequest,
  ) => {
    setSaveError(null);
    setSaveSuccess(false);
    const data = values as ProfileUpdateRequest;
    let saved;
    try {
      saved = await updateMutation.mutateAsync({ id: profileId, data });
    } catch (err) {
      const reason = err instanceof Error ? err.message : String(err);
      setSaveError(t("formSaveFailed", { error: reason }));
      return;
    }
    queryClient.setQueryData(profileKeys.detail(profileId), saved);
    setSaveSuccess(true);
    setFormKey((key) => key + 1);
  };

  return (
    <div data-testid="profile-config-tab" className="flex flex-col gap-md">
      <SharedProfileBanners profileId={profileId} />
      <SmoothHeight>
        <Presence initial={false}>
          {saveError ? (
            <motion.div
              key="save-error"
              data-testid="profile-config-save-error"
              role="alert"
              initial={{ opacity: 0, y: -4, filter: "blur(3px)" }}
              animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
              exit={{ opacity: 0, y: -4, filter: "blur(2px)" }}
              transition={{ duration: 0.16, ease: EASE_OUT_QUINT }}
              className="rounded-md bg-danger-soft px-md py-sm font-ui text-label-sm text-danger shadow-pill"
            >
              {saveError}
            </motion.div>
          ) : saveSuccess ? (
            <motion.div
              key="save-success"
              data-testid="profile-config-save-success"
              initial={{ opacity: 0, y: -4, filter: "blur(3px)" }}
              animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
              exit={{ opacity: 0, y: -4, filter: "blur(2px)" }}
              transition={{ duration: 0.16, ease: EASE_OUT_QUINT }}
              className="rounded-md bg-success-soft px-md py-sm font-ui text-label-sm text-success shadow-pill"
            >
              {t("profileUpdatedSuccessfully")}
            </motion.div>
          ) : null}
        </Presence>
      </SmoothHeight>
      <ProfileImportBindingSection
        profileId={profileId}
        platform={profile?.fingerprint_platform}
      />
      {profile && (
        <ProfileForm
          key={formKey}
          mode="edit"
          initial={profile}
          onSubmit={handleSubmit}
          submitLabel={t("formSave")}
        />
      )}
    </div>
  );
}
