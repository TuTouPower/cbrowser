import { useState, type JSX, type ReactNode } from "react";
import { motion } from "motion/react";
import {
  Activity,
  Maximize2,
  PanelRight,
  Square,
  Volume2,
  VolumeX,
} from "lucide-react";
import { useI18n, type TranslationKey } from "../../i18n";
import type {
  GroupResponse,
  ProfileCollectionItem,
  ProfileResponse,
  ProfileRuntimeResponse,
} from "../../shared/api/types";
import {
  Button,
  ConfigPendingNotice,
  IconButton,
  Popover,
  Presence,
  SPRING_CRISP,
  StatusBadge,
  type StatusTone,
} from "../../shared/ui";
import { EnvironmentSwitcher } from "./EnvironmentSwitcher";
import { environmentStatusDescriptor } from "../../shared/presentation";
import { transportStateTone } from "./transport_state";
import {
  SESS_APPLY_RESTART,
  SESS_AUDIO_TOGGLE,
  SESS_DIAG_TOGGLE,
  SESS_DETAILS_TOGGLE,
  SESS_HEADER,
  SESS_STOP,
} from "./session_keys";

export interface SessionHeaderProps {
  windowPicker?: ReactNode;
  layoutPicker?: ReactNode;
  workbenchIds?: string[];
  onFocusWorkbenchPane?: (profileId: string) => void;
  onReplaceActivePane?: (profileId: string) => void;
  confirmStop?: boolean;
  profile: ProfileResponse;
  runtime: ProfileRuntimeResponse | null;
  profiles: ProfileCollectionItem[];
  groups: GroupResponse[];
  audioMuted: boolean;
  diagnosticsOpen: boolean;
  detailsOpen: boolean;
  focusMode: boolean;
  isPending?: boolean;
  onAudioToggle: () => void;
  onDiagnosticsToggle: () => void;
  onDetailsToggle: () => void;
  onFocusToggle: () => void;
  onStop: () => void;
  onApplyRestart: () => void;
}

const OBSERVED_STATE_ID = "sess-observed-state";
const TRANSPORT_STATE_ID = "sess-transport-state";
const APPLY_PENDING_ID = "sess-apply-pending";
const FOCUS_TOGGLE_ID = "sess-focus-toggle";

function observedStatus(
  observed: ProfileRuntimeResponse["observed_state"] | undefined,
  t: ReturnType<typeof useI18n>["t"],
): { tone: StatusTone; label: string } {
  const descriptor = environmentStatusDescriptor(observed);
  return { tone: descriptor.tone, label: t(descriptor.label) };
}

function headerTransportLabelKey(
  state: string | null | undefined,
): TranslationKey {
  switch (state) {
    case "ready":
      return "sessHeaderTransportReady";
    case "recovering":
      return "sessHeaderTransportRecovering";
    case "failed":
      return "sessHeaderTransportFailed";
    default:
      return "sessHeaderTransportUnknown";
  }
}

export function SessionHeader(props: SessionHeaderProps): JSX.Element {
  const {
    profile,
    runtime,
    profiles,
    groups,
    workbenchIds,
    onFocusWorkbenchPane,
    onReplaceActivePane,
    confirmStop = false,
    audioMuted,
    diagnosticsOpen,
    detailsOpen,
    focusMode,
    isPending = false,
    onAudioToggle,
    onDiagnosticsToggle,
    onDetailsToggle,
    onFocusToggle,
    onStop,
    onApplyRestart,
  } = props;
  const { t } = useI18n();
  const [stopOpen, setStopOpen] = useState(false);
  const observed = observedStatus(runtime?.observed_state, t);
  const transportState = runtime?.transport?.transport_state;

  const stopBtn = (
    <Button
      variant="danger"
      aria-label={t("sessStop")}
      data-testid={SESS_STOP}
      disabled={isPending}
      onClick={confirmStop ? undefined : onStop}
    >
      <Square aria-hidden="true" className="size-(--component-icon-md-size)" />
    </Button>
  );

  return (
    <header
      data-testid={SESS_HEADER}
      className="relative z-10 flex flex-wrap items-center gap-sm border-b border-outline bg-surface-raised px-sm py-xs"
    >
      <EnvironmentSwitcher
        currentProfileId={profile.id}
        profiles={profiles}
        groups={groups}
        workbenchIds={workbenchIds}
        onFocusWorkbenchPane={onFocusWorkbenchPane}
        onReplaceActivePane={onReplaceActivePane}
      />

      <div data-testid={OBSERVED_STATE_ID} className="flex items-center gap-xs">
        <StatusBadge tone={observed.tone} label={observed.label} />
      </div>

      <div data-testid={TRANSPORT_STATE_ID} className="flex items-center gap-xs">
        <StatusBadge
          tone={transportStateTone(transportState)}
          label={t(headerTransportLabelKey(transportState))}
        />
      </div>

      <ConfigPendingNotice
        pending={Boolean(runtime?.config_pending)}
        isPending={isPending}
        testId={APPLY_PENDING_ID}
        applyTestId={SESS_APPLY_RESTART}
        onApply={onApplyRestart}
      />

      <div className="ml-auto flex items-center gap-xs">
        {props.windowPicker}
        {props.layoutPicker}
        <IconButton
          label={audioMuted ? t("audioUnmute") : t("audioMute")}
          data-testid={SESS_AUDIO_TOGGLE}
          aria-pressed={audioMuted}
          onClick={onAudioToggle}
          className={audioMuted ? "bg-warning-subtle text-warning hover:bg-warning-subtle" : ""}
        >
          <span className="relative inline-flex size-(--component-icon-md-size) items-center justify-center">
            <Presence initial={false}>
              {audioMuted ? (
                <motion.span
                  key="muted"
                  initial={{ opacity: 0, scale: 0.72, filter: "blur(3px)" }}
                  animate={{ opacity: 1, scale: 1, filter: "blur(0px)" }}
                  exit={{ opacity: 0, scale: 0.72, filter: "blur(3px)" }}
                  transition={SPRING_CRISP}
                  className="absolute inset-none flex items-center justify-center"
                >
                  <VolumeX
                    aria-hidden="true"
                    className="size-(--component-icon-md-size)"
                  />
                </motion.span>
              ) : (
                <motion.span
                  key="unmuted"
                  initial={{ opacity: 0, scale: 0.72, filter: "blur(3px)" }}
                  animate={{ opacity: 1, scale: 1, filter: "blur(0px)" }}
                  exit={{ opacity: 0, scale: 0.72, filter: "blur(3px)" }}
                  transition={SPRING_CRISP}
                  className="absolute inset-none flex items-center justify-center"
                >
                  <Volume2
                    aria-hidden="true"
                    className="size-(--component-icon-md-size)"
                  />
                </motion.span>
              )}
            </Presence>
          </span>
        </IconButton>

        <IconButton
          label={
            diagnosticsOpen
              ? t("sessionHideDiagnostics")
              : t("sessionToggleDiagnostics")
          }
          data-testid={SESS_DIAG_TOGGLE}
          aria-pressed={diagnosticsOpen}
          onClick={onDiagnosticsToggle}
          className={diagnosticsOpen ? "bg-accent-subtle text-accent hover:bg-accent-subtle" : ""}
        >
          <Activity aria-hidden="true" className="size-(--component-icon-md-size)" />
        </IconButton>

        <IconButton
          label={detailsOpen ? t("sessDetailsClose") : t("sessDetailsOpen")}
          data-testid={SESS_DETAILS_TOGGLE}
          aria-pressed={detailsOpen}
          onClick={onDetailsToggle}
          className={detailsOpen ? "bg-accent-subtle text-accent hover:bg-accent-subtle" : ""}
        >
          <PanelRight aria-hidden="true" className="size-(--component-icon-md-size)" />
        </IconButton>

        <IconButton
          label={t("sessFocus")}
          data-testid={FOCUS_TOGGLE_ID}
          aria-pressed={focusMode}
          onClick={onFocusToggle}
          className={focusMode ? "bg-accent-subtle text-accent hover:bg-accent-subtle" : ""}
        >
          <Maximize2 aria-hidden="true" className="size-(--component-icon-md-size)" />
        </IconButton>

        {confirmStop ? (
          <Popover
            ariaLabel={t("wbStopConfirmTitle")}
            open={stopOpen}
            onOpenChange={setStopOpen}
            trigger={stopBtn}
          >
            <div
              data-testid="sess-stop-confirm-popover"
              className="flex flex-col gap-sm"
            >
              <p className="font-ui text-body-sm text-on-surface">
                {t("wbStopConfirmPrompt", { name: profile.name })}
              </p>
              <div className="flex justify-end gap-xs">
                <Button
                  size="sm"
                  data-testid="sess-stop-cancel"
                  onClick={() => setStopOpen(false)}
                >
                  {t("cancel")}
                </Button>
                <Button
                  size="sm"
                  variant="danger"
                  data-testid="sess-stop-confirm"
                  onClick={() => {
                    setStopOpen(false);
                    onStop();
                  }}
                >
                  {t("sessStop")}
                </Button>
              </div>
            </div>
          </Popover>
        ) : (
          stopBtn
        )}
      </div>
    </header>
  );
}
