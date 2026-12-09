import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useI18n } from "../../i18n";
import { useApiClient } from "../../shared/api/client_context";
import type {
  UserSettingsResponse,
  UserSettingsUpdateRequest,
} from "../../shared/api/types";
import { Banner, Switch } from "../../shared/ui";
import { settingsKeys } from "./IdleSleepSettingsSection";

export function LanAccessSettingsSection() {
  const { t } = useI18n();
  const client = useApiClient();
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: settingsKeys.all,
    queryFn: () => client.settings.get(),
  });
  const mutation = useMutation({
    mutationFn: (payload: UserSettingsUpdateRequest) =>
      client.settings.update(payload),
    onSuccess: (saved: UserSettingsResponse) => {
      queryClient.setQueryData(settingsKeys.all, saved);
    },
  });
  const data = query.data;
  const enabled = data?.allow_lan_access ?? true;

  const handleToggle = async (next: boolean) => {
    try {
      await mutation.mutateAsync({ allow_lan_access: next });
    } catch {
      // Error is surfaced by the banner below.
    }
  };

  if (query.isPending) {
    return (
      <div data-testid="settings-lan-access-loading" className="font-ui text-body-sm text-on-surface-muted">
        ...
      </div>
    );
  }

  return (
    <div data-testid="settings-lan-access" className="flex flex-col gap-md">
      {query.isError || mutation.isError ? (
        <Banner tone="danger" testId="settings-lan-access-error">
          {t("lanAccessSaveFailed")}
        </Banner>
      ) : null}
      <div className="flex items-start justify-between gap-md">
        <div className="flex flex-col gap-xs">
          <span className="font-ui text-label-md text-on-surface">{t("lanAccessToggleLabel")}</span>
          <p className="font-ui text-body-sm text-on-surface-muted">{t("lanAccessDescription")}</p>
          <p className="font-ui text-body-sm text-warning">{t("lanAccessRestartHint")}</p>
        </div>
        <Switch
          checked={enabled}
          onCheckedChange={(checked) => void handleToggle(checked)}
          label={t("lanAccessToggleLabel")}
          disabled={!data || mutation.isPending}
        />
      </div>
    </div>
  );
}
