import type { JSX } from "react";
import { motion } from "motion/react";
import { CircleX, LoaderCircle } from "lucide-react";
import { useI18n, type TranslationKey } from "../../i18n";
import {
  Banner,
  Button,
  MonoValue,
  RollingNumber,
  SPRING_SNAPPY,
} from "../../shared/ui";
import {
  SESS_STAGE_ACTION,
  SESS_STAGE_PANEL,
  SESS_STAGE_TITLE,
  sessId,
} from "./session_keys";
import type { SessionDiagnosticsData, SessionStage } from "./types";

export interface SessionStagePanelProps {
  compact?: boolean;
  stage: SessionStage;
  diagnostics: SessionDiagnosticsData | null;
  onReconnect?: () => void;
  onViewStatus?: () => void;
  onLaunch?: () => void;
}

type ActionId = "reconnect" | "view-status" | "launch";

const STAGE_TITLE_KEYS: Record<SessionStage, TranslationKey> = {
  checking_runtime: "sessionStageCheckingRuntime",
  runtime_not_ready: "sessionStageRuntimeNotReady",
  stopping: "sessionStageStopping",
  connecting_signaling: "sessionStageConnectingSignaling",
  signaling_failed: "sessionStageSignalingFailed",
  web_locks_unavailable: "sessionStageWebLocksUnavailable",
  ice_failed: "sessionStageIceFailed",
  media_waiting: "sessionStageMediaWaiting",
  media_no_frames: "sessionStageMediaNoFrames",
  connected: "sessionStageConnected",
  reconnecting: "sessionStageReconnecting",
  error: "sessionStageError",
};

// t061 AC-002: normal handshake/waiting stages are transient progress,
// not faults. They render only a lightweight indicator — no centered
// diagnostic table and no action buttons. Fault, not-ready and
// stopping stages keep the diagnostic card below.
const WAITING_STAGES: readonly SessionStage[] = [
  "checking_runtime",
  "connecting_signaling",
  "media_waiting",
  "reconnecting",
];

// t061 AC-003 action matrix for the diagnostic card:
// - failure stages keep diagnostics plus the applicable reconnect
//   action (364d191's reconnect contract is preserved here);
// - runtime_not_ready keeps launch (its applicable recovery) and the
//   status entry — reconnecting a stopped runtime only reloads the
//   viewer into the same not-ready state;
// - stopping shows the stop notice and the existing status entry,
//   never launch or reconnect.
function stageActions(stage: SessionStage): ActionId[] {
  switch (stage) {
    case "stopping":
      return ["view-status"];
    case "runtime_not_ready":
      return ["launch", "view-status"];
    default:
      return ["reconnect", "view-status"];
  }
}

const ACTION_LABEL_KEYS: Record<ActionId, TranslationKey> = {
  reconnect: "sessionReconnect",
  "view-status": "sessionViewStatus",
  launch: "launchRemoteBrowser",
};

const ERROR_STAGES: SessionStage[] = [
  "runtime_not_ready",
  "signaling_failed",
  "web_locks_unavailable",
  "ice_failed",
  "media_no_frames",
  "error",
];

interface DiagnosticRow {
  labelKey: TranslationKey;
  value: string | number;
}

function diagnosticRows(diagnostics: SessionDiagnosticsData | null): DiagnosticRow[] {
  const rows: DiagnosticRow[] = [];
  if (!diagnostics) return rows;
  const add = (
    labelKey: TranslationKey,
    value: string | number | null | undefined,
  ) => {
    if (value !== undefined && value !== null && value !== "") {
      rows.push({ labelKey, value });
    }
  };
  add("sessionDiagConnectionState", diagnostics.connectionState);
  add("sessionDiagIceState", diagnostics.iceConnectionState);
  add("sessionDiagSignalingState", diagnostics.signalingState);
  add("sessionDiagFramesDecoded", diagnostics.framesDecoded);
  add("sessionDiagPacketsLost", diagnostics.packetsLost);
  add("sessionDiagPacketsReceived", diagnostics.packetsReceived);
  const pair = diagnostics.selectedPair;
  if (pair) {
    add(
      "sessionDiagCandidateType",
      `${pair.localType ?? "unknown"} → ${pair.remoteType ?? "unknown"}`,
    );
    add(
      "sessionDiagRemoteEndpoint",
      pair.remoteAddress && pair.remotePort !== null
        ? `${pair.remoteAddress}:${pair.remotePort}`
        : pair.remoteAddress,
    );
  }
  return rows;
}

export function SessionStagePanel(props: SessionStagePanelProps): JSX.Element {
  const { t } = useI18n();
  const { stage, diagnostics, onReconnect, onViewStatus, onLaunch } = props;

  if (stage === "connected") return <></>;

  const titleKey = STAGE_TITLE_KEYS[stage] ?? "sessionStageError";

  if (WAITING_STAGES.includes(stage)) {
    return (
      <div
        data-testid={SESS_STAGE_PANEL}
        className="pointer-events-none absolute inset-none flex items-center justify-center p-xs"
      >
        <motion.div
          initial={{ opacity: 0, scale: 0.96 }}
          animate={{ opacity: 1, scale: 1 }}
          transition={SPRING_SNAPPY}
          className="flex min-w-none max-w-full items-center gap-sm rounded-full bg-surface-raised px-md py-xs shadow-pill"
        >
          <LoaderCircle
            aria-hidden="true"
            className="size-(--component-icon-md-size) shrink-0 animate-spin text-accent"
          />
          <span
            data-testid={SESS_STAGE_TITLE}
            title={t(titleKey)}
            className="truncate font-ui text-body-md text-on-surface-muted"
          >
            {t(titleKey)}
          </span>
        </motion.div>
      </div>
    );
  }

  const actionIds = stageActions(stage);
  const isError = ERROR_STAGES.includes(stage);
  const rows = diagnosticRows(diagnostics);

  const callbacks: Record<ActionId, (() => void) | undefined> = {
    reconnect: onReconnect,
    "view-status": onViewStatus,
    launch: onLaunch,
  };
  const actions = actionIds
    .map((id) => ({ id, callback: callbacks[id] }))
    .filter(
      (action): action is { id: ActionId; callback: () => void } =>
        action.callback !== undefined,
    );

  return (
    <div
      data-testid={SESS_STAGE_PANEL}
      className={`pointer-events-none absolute inset-none flex items-center justify-center ${props.compact ? "p-xs" : "p-lg"}`}
    >
      <motion.div
        initial={{ opacity: 0, scale: 0.97, y: 6 }}
        animate={{ opacity: 1, scale: 1, y: 0 }}
        transition={SPRING_SNAPPY}
        className={`pointer-events-auto flex max-h-full w-full max-w-panel flex-col overflow-y-auto rounded-xl bg-surface-raised shadow-xl ${props.compact ? "gap-xs p-sm" : "gap-md p-lg"}`}
      >
        <div className="flex items-center gap-sm">
          {isError ? (
            <CircleX
              aria-hidden="true"
              className="size-(--component-icon-md-size) shrink-0 text-danger"
            />
          ) : (
            <LoaderCircle
              aria-hidden="true"
              className="size-(--component-icon-md-size) shrink-0 animate-spin text-accent"
            />
          )}
          <h2
            data-testid={SESS_STAGE_TITLE}
            className="font-ui text-headline-md text-on-surface"
          >
            {t(titleKey)}
          </h2>
        </div>

        {diagnostics?.errorMessage && (
          <Banner tone="danger">{diagnostics.errorMessage}</Banner>
        )}

        {!props.compact && (
          <dl
            data-testid={sessId("stage", "diagnostics")}
            className="flex flex-col gap-xs rounded-lg bg-surface-subtle px-md py-sm shadow-card"
          >
            {rows.length === 0 ? (
              <div className="flex justify-between gap-sm">
                <dt className="font-ui text-label-sm text-on-surface-muted">
                  {t("sessObservedState")}
                </dt>
                <dd>
                  <MonoValue>{t(titleKey)}</MonoValue>
                </dd>
              </div>
            ) : (
              rows.map((row) => (
                <div key={row.labelKey} className="flex justify-between gap-sm">
                  <dt className="font-ui text-label-sm text-on-surface-muted">
                    {t(row.labelKey)}
                  </dt>
                  <dd>
                    <MonoValue>
                      {typeof row.value === "number" ? (
                        <RollingNumber value={row.value} />
                      ) : (
                        row.value
                      )}
                    </MonoValue>
                  </dd>
                </div>
              ))
            )}
          </dl>
        )}

        <div data-testid={SESS_STAGE_ACTION} className="flex flex-wrap gap-sm">
          {actions.length === 0 ? (
            <p
              data-testid={sessId("stage-action", "hint")}
              className="font-ui text-body-sm text-on-surface-muted"
            >
              {t("sessionViewStatus")}
            </p>
          ) : (
            actions.map((action, index) => (
              <Button
                key={action.id}
                type="button"
                variant={index === 0 ? "primary" : "secondary"}
                data-testid={sessId("stage-action", action.id)}
                onClick={action.callback}
              >
                {t(ACTION_LABEL_KEYS[action.id])}
              </Button>
            ))
          )}
        </div>
      </motion.div>
    </div>
  );
}
