/**
 * Clean-slate Environment Guard, Dual-Mode Clone Dialog, Unified Intent Bar,
 * 4-Way Proxy Diagnostic Badge, and CoW Time-Machine Restore Panel.
 *
 * Uses strictly semantic design tokens with zero hardcoded colors.
 */

import { useId, useState } from "react";
import { motion } from "motion/react";
import { Presence, RollingNumber, SPRING_SNAPPY, cn } from "../shared/ui";
import type { RestorePointSummary } from "./api_client";
import { formatSleepDeferBadge, getCloneChoices, type UiLocale } from "./surface_canvas_decoder";

export function DualModeCloneDialog({
  sourceName,
  locale = "zh",
  onConfirm,
}: {
  readonly sourceName: string;
  readonly locale?: UiLocale;
  readonly onConfirm: (mode: "template_new_identity" | "stateful_migration", newName: string) => void;
}) {
  const choices = getCloneChoices(locale);
  const modeGroupId = useId();
  const [selectedMode, setSelectedMode] = useState<"template_new_identity" | "stateful_migration">(
    "template_new_identity",
  );
  const [newName, setNewName] = useState<string>(`${sourceName} - Copy`);

  return (
    <div
      role="dialog"
      aria-label={locale === "zh" ? "克隆环境" : "Clone Environment"}
      data-testid="env-dual-clone-dialog"
      className="flex flex-col gap-md rounded-xl bg-surface-raised p-md text-on-surface shadow-lg"
    >
      <input
        type="text"
        aria-label="新环境名称"
        data-testid="env-clone-name-input"
        value={newName}
        onChange={(e) => setNewName(e.target.value)}
        className="rounded-md bg-surface px-sm py-xs text-on-surface shadow-card transition-colors focus-visible:outline-2 focus-visible:outline-focus"
      />

      <div className="grid grid-cols-2 gap-sm">
        {choices.map((card) => {
          const active = selectedMode === card.mode;
          return (
            <button
              key={card.mode}
              type="button"
              data-testid={`env-clone-mode-${card.mode}`}
              aria-pressed={active}
              onClick={() => setSelectedMode(card.mode)}
              className={cn(
                "tactile-press relative flex cursor-pointer flex-col items-start gap-xs rounded-lg p-sm text-left shadow-card transition-colors",
                active
                  ? "bg-accent-subtle"
                  : "bg-surface hover:bg-surface-hover",
              )}
            >
              {active ? (
                <motion.span
                  layoutId={`clone-mode-ring-${modeGroupId}`}
                  transition={SPRING_SNAPPY}
                  className="pointer-events-none absolute inset-none rounded-lg ring-1 ring-accent"
                />
              ) : null}
              <span className="relative z-10 font-medium text-on-surface">
                {card.title}
              </span>
              <span className="relative z-10 text-body-sm text-on-surface-muted">
                {card.description}
              </span>
            </button>
          );
        })}
      </div>

      <div className="flex justify-end">
        <button
          type="button"
          data-testid="env-clone-submit"
          onClick={() => onConfirm(selectedMode, newName)}
          className="tactile-press cursor-pointer rounded-md bg-accent px-md py-xs font-medium text-on-accent shadow-pill transition-colors hover:bg-accent-hover"
        >
          {locale === "zh" ? "确认克隆" : "Confirm Clone"}
        </button>
      </div>
    </div>
  );
}

export function UnifiedIntentProgressBar({
  total,
  processed,
  failed,
  sleepDeferReason,
  locale = "zh",
}: {
  readonly total: number;
  readonly processed: number;
  readonly failed: number;
  readonly sleepDeferReason?: string | null;
  readonly locale?: UiLocale;
}) {
  const deferBadge = formatSleepDeferBadge(sleepDeferReason, locale);
  if (total <= 0 && !deferBadge) {
    return null;
  }
  return (
    <div
      data-testid="unified-intent-bar"
      className="flex items-center justify-between gap-md rounded-lg bg-surface-raised px-md py-xs shadow-card"
    >
      {total > 0 && (
        <span
          className="font-mono text-on-surface tabular-nums"
          data-testid="unified-intent-progress"
        >
          <RollingNumber value={processed} />/<RollingNumber value={total} />
          {failed > 0 ? (
            <>
              {" ("}
              <RollingNumber value={failed} />
              {" failed)"}
            </>
          ) : (
            ""
          )}
        </span>
      )}
      {deferBadge && (
        <span className="text-warning" data-testid="env-sleep-defer-badge">
          {deferBadge}
        </span>
      )}
    </div>
  );
}

export function ProxyDiagnosticBadge({
  status,
  latencyMs,
  failureKind,
  locale = "zh",
}: {
  readonly status: "unknown" | "pending" | "ok" | "failed";
  readonly latencyMs?: number | null;
  readonly failureKind?:
    | "local_geoip_missing"
    | "proxy_auth_rejected"
    | "proxy_unreachable"
    | "egress_target_blocked"
    | null;
  readonly locale?: UiLocale;
}) {
  if (status === "pending") {
    return (
      <span className="text-on-surface-muted">
        {locale === "zh" ? "探测中…" : "Probing…"}
      </span>
    );
  }
  if (status === "ok") {
    return (
      <span className="font-mono text-success tabular-nums">
        {latencyMs != null ? (
          <>
            <RollingNumber value={latencyMs} />
            ms
          </>
        ) : (
          "OK"
        )}
      </span>
    );
  }
  if (status === "failed") {
    const zhLabels: Record<string, string> = {
      local_geoip_missing: "本机地理库未就绪",
      proxy_auth_rejected: "代理账号密码被拒",
      proxy_unreachable: "代理服务器不可达",
      egress_target_blocked: "已连代理但无法出公网",
    };
    const enLabels: Record<string, string> = {
      local_geoip_missing: "GeoIP DB Missing",
      proxy_auth_rejected: "Proxy Auth Rejected",
      proxy_unreachable: "Proxy Unreachable",
      egress_target_blocked: "Outbound Egress Blocked",
    };
    const dict = locale === "zh" ? zhLabels : enLabels;
    const text =
      (failureKind && dict[failureKind]) ||
      (locale === "zh" ? "测速失败" : "Probe Failed");
    return (
      <span className="text-danger" data-testid="proxy-diagnostic-failed">
        {text}
      </span>
    );
  }
  return (
    <span className="text-on-surface-muted">
      {locale === "zh" ? "未测速" : "Untested"}
    </span>
  );
}

export function TimeMachineRestorePanel({
  restorePoints,
  onCreateSnapshot,
  onRestoreSnapshot,
}: {
  readonly restorePoints: readonly RestorePointSummary[];
  readonly onCreateSnapshot: () => void;
  readonly onRestoreSnapshot: (snapshotId: string) => void;
}) {
  return (
    <section
      data-testid="settings-timemachine-panel"
      className="flex flex-col gap-sm rounded-lg bg-surface-raised p-md shadow-card"
    >
      <div className="flex items-center justify-between">
        <span className="font-medium text-on-surface">
          瞬时恢复点（写时复制零拷贝）
        </span>
        <button
          type="button"
          data-testid="settings-create-rp"
          onClick={onCreateSnapshot}
          className="tactile-press cursor-pointer rounded-md bg-accent px-sm py-xs font-medium text-on-accent shadow-pill transition-colors hover:bg-accent-hover"
        >
          立即创建恢复点
        </button>
      </div>
      <ul className="flex flex-col gap-xs">
        <Presence initial={false} mode="popLayout">
          {restorePoints.map((rp) => (
            <motion.li
              key={rp.snapshot_id}
              layout="position"
              initial={{ opacity: 0, y: 4 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, scale: 0.98 }}
              transition={SPRING_SNAPPY}
              className="flex items-center justify-between rounded-md bg-surface px-sm py-xs shadow-card"
            >
              <span className="font-mono text-on-surface tabular-nums">
                {rp.created_at} · {rp.profile_count} 环境 · {rp.elapsed_ms}ms
              </span>
              <button
                type="button"
                data-testid={`settings-restore-${rp.snapshot_id}`}
                onClick={() => onRestoreSnapshot(rp.snapshot_id)}
                className="tactile-press cursor-pointer rounded-sm bg-surface-raised px-sm py-xs text-on-surface shadow-card transition-colors hover:bg-surface-hover"
              >
                秒级回退
              </button>
            </motion.li>
          ))}
        </Presence>
      </ul>
    </section>
  );
}
