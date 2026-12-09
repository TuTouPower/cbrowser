import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { motion } from "motion/react";
import { useI18n } from "../../i18n";
import type { ApiClient } from "../../shared/api/client";
import { useApiClient } from "../../shared/api/client_context";
import type {
  UserSettingsResponse,
  UserSettingsUpdateRequest,
} from "../../shared/api/types";
import {
  Banner,
  Button,
  EASE_OUT_QUINT,
  FieldLabel,
  Input,
  Presence,
  SmoothHeight,
  Switch,
} from "../../shared/ui";

export const settingsKeys = {
  all: ["settings"] as const,
};

function useSettingsQuery(client: ApiClient) {
  return useQuery({
    queryKey: settingsKeys.all,
    queryFn: () => client.settings.get(),
  });
}

function useUpdateSettingsMutation(client: ApiClient) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: UserSettingsUpdateRequest) =>
      client.settings.update(payload),
    onSuccess: (saved: UserSettingsResponse) => {
      queryClient.setQueryData(settingsKeys.all, saved);
    },
  });
}

function parseMinutes(raw: string): number | null {
  const trimmed = raw.trim();
  if (!/^\d+$/.test(trimmed)) return null;
  const parsed = Number(trimmed);
  if (!Number.isSafeInteger(parsed) || parsed < 1 || parsed > 1440) return null;
  return parsed;
}

export function IdleSleepSettingsSection() {
  const { t } = useI18n();
  const client = useApiClient();
  const query = useSettingsQuery(client);
  const mutation = useUpdateSettingsMutation(client);
  const data = query.data;
  const enabled = data?.idle_sleep_enabled ?? true;
  const [minutesDraft, setMinutesDraft] = useState("15");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [savedFlag, setSavedFlag] = useState(false);

  useEffect(() => {
    if (data !== undefined) {
      setMinutesDraft(String(data.idle_sleep_minutes));
    }
  }, [data?.idle_sleep_minutes]);

  const handleToggle = async (next: boolean) => {
    setErrorMsg(null);
    setSavedFlag(false);
    try {
      await mutation.mutateAsync({ idle_sleep_enabled: next });
      setSavedFlag(true);
    } catch (err) {
      const reason = err instanceof Error ? err.message : String(err);
      setErrorMsg(t("idleSleepSaveFailed", { error: reason }));
    }
  };

  const handleSaveMinutes = async () => {
    const parsed = parseMinutes(minutesDraft);
    if (parsed === null) {
      setSavedFlag(false);
      setErrorMsg(t("idleSleepMinutesInvalid"));
      return;
    }
    setErrorMsg(null);
    setSavedFlag(false);
    try {
      await mutation.mutateAsync({ idle_sleep_minutes: parsed });
      setSavedFlag(true);
    } catch (err) {
      const reason = err instanceof Error ? err.message : String(err);
      setErrorMsg(t("idleSleepSaveFailed", { error: reason }));
    }
  };

  if (query.isPending) {
    return (
      <div
        data-testid="settings-idle-sleep-loading"
        className="font-ui text-body-sm text-on-surface-muted"
      >
        ...
      </div>
    );
  }

  return (
    <div data-testid="settings-idle-sleep" className="flex flex-col gap-md">
      {query.isError ? (
        <Banner tone="danger" testId="settings-idle-sleep-error">
          {t("idleSleepLoadFailed")}
        </Banner>
      ) : null}

      <div className="flex items-start justify-between gap-md">
        <div className="flex flex-col gap-xs">
          <span className="font-ui text-label-md text-on-surface">
            {t("idleSleepToggleLabel")}
          </span>
          <p className="font-ui text-body-sm text-pretty text-on-surface-muted">
            {t("idleSleepDescription")}
          </p>
        </div>
        <Switch
          checked={enabled}
          onCheckedChange={(checked) => void handleToggle(checked)}
          label={t("idleSleepToggleLabel")}
          disabled={!data || mutation.isPending}
        />
      </div>

      <div className="flex flex-wrap items-end gap-sm">
        <div className="flex flex-col gap-xs">
          <FieldLabel htmlFor="settings-idle-sleep-minutes">
            {t("idleSleepMinutesLabel")}
          </FieldLabel>
          <div className="flex items-center gap-sm">
            <Input
              id="settings-idle-sleep-minutes"
              data-testid="settings-idle-sleep-minutes"
              label={t("idleSleepMinutesLabel")}
              type="number"
              min={1}
              max={1440}
              step={1}
              value={minutesDraft}
              disabled={!data || !enabled || mutation.isPending}
              onChange={(event) => {
                setMinutesDraft(event.target.value);
                setErrorMsg(null);
                setSavedFlag(false);
              }}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  event.preventDefault();
                  void handleSaveMinutes();
                }
              }}
              className="no-spin w-seed font-mono tabular-nums"
            />
            <span className="font-ui text-body-sm text-on-surface-muted">
              {t("idleSleepMinutesUnit")}
            </span>
          </div>
        </div>

        <Button
          data-testid="settings-idle-sleep-save"
          variant="secondary"
          size="sm"
          disabled={!data || !enabled || mutation.isPending}
          onClick={() => void handleSaveMinutes()}
        >
          {t("idleSleepMinutesSave")}
        </Button>

        <Presence initial={false}>
          {savedFlag && !errorMsg ? (
            <motion.span
              key="idle-sleep-saved"
              data-testid="settings-idle-sleep-saved"
              initial={{ opacity: 0, scale: 0.94, filter: "blur(2px)" }}
              animate={{ opacity: 1, scale: 1, filter: "blur(0px)" }}
              exit={{ opacity: 0, scale: 0.94, filter: "blur(2px)" }}
              transition={{ duration: 0.15, ease: EASE_OUT_QUINT }}
              className="font-ui text-label-sm text-success"
            >
              {t("idleSleepSaved")}
            </motion.span>
          ) : null}
        </Presence>
      </div>

      <SmoothHeight>
        {errorMsg ? (
          <Banner tone="danger" testId="settings-idle-sleep-error">
            {errorMsg}
          </Banner>
        ) : null}
      </SmoothHeight>
    </div>
  );
}
