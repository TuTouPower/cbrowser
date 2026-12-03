/**
 * Clean-slate Environment Guard, Dual-Mode Clone Dialog, Unified Intent Bar,
 * 4-Way Proxy Diagnostic Badge, and CoW Time-Machine Restore Panel.
 *
 * Uses strictly semantic design tokens with zero hardcoded colors.
 */

import { useState } from "react";
import type { RestorePointSummary } from "./api_client";
import { formatSleepDeferBadge, getCloneChoices, type UiLocale } from "./surface_canvas_decoder";

export interface IdentityGuardIssueItem {
  readonly code: string;
  readonly message_zh: string;
  readonly message_en: string;
}

export function IdentityGuardBanner({
  issues,
  locale = "zh",
  onAlignClick,
}: {
  readonly issues: readonly IdentityGuardIssueItem[];
  readonly locale?: UiLocale;
  readonly onAlignClick: () => void;
}) {
  if (issues.length === 0) {
    return null;
  }
  return (
    <div
      role="alert"
      data-testid="env-identity-guard-banner"
      className="flex items-center justify-between gap-md rounded-md border border-outline bg-surface-container px-md py-sm"
    >
      <div className="flex flex-col gap-xs">
        <span className="font-medium text-warning">
          {locale === "zh" ? "检测到跨区身份指纹矛盾" : "Identity Fingerprint Mismatch Detected"}
        </span>
        <ul className="list-disc pl-md text-on-surface-variant">
          {issues.map((item) => (
            <li key={item.code}>{locale === "zh" ? item.message_zh : item.message_en}</li>
          ))}
        </ul>
      </div>
      <button
        type="button"
        data-testid="env-identity-align-btn"
        onClick={onAlignClick}
        className="rounded-sm bg-primary px-md py-xs text-on-primary"
      >
        {locale === "zh" ? "一键对齐地区标准指纹" : "Align to Region Standard"}
      </button>
    </div>
  );
}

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
  const [selectedMode, setSelectedMode] = useState<"template_new_identity" | "stateful_migration">(
    "template_new_identity",
  );
  const [newName, setNewName] = useState<string>(`${sourceName} - Copy`);

  return (
    <div
      role="dialog"
      aria-label={locale === "zh" ? "克隆环境" : "Clone Environment"}
      data-testid="env-dual-clone-dialog"
      className="flex flex-col gap-md rounded-lg border border-outline bg-surface p-md text-on-surface"
    >
      <input
        type="text"
        aria-label="新环境名称"
        data-testid="env-clone-name-input"
        value={newName}
        onChange={(e) => setNewName(e.target.value)}
        className="rounded-sm border border-outline bg-surface-container px-sm py-xs text-on-surface"
      />

      <div className="grid grid-cols-2 gap-sm">
        {choices.map((card) => (
          <button
            key={card.mode}
            type="button"
            data-testid={`env-clone-mode-${card.mode}`}
            aria-pressed={selectedMode === card.mode}
            onClick={() => setSelectedMode(card.mode)}
            className="flex flex-col items-start gap-xs rounded-md border border-outline bg-surface-container p-sm text-left"
          >
            <span className="font-medium text-on-surface">{card.title}</span>
            <span className="text-on-surface-variant">{card.description}</span>
          </button>
        ))}
      </div>

      <div className="flex justify-end">
        <button
          type="button"
          data-testid="env-clone-submit"
          onClick={() => onConfirm(selectedMode, newName)}
          className="rounded-sm bg-primary px-md py-xs text-on-primary"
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
      className="flex items-center justify-between gap-md rounded-md border border-outline bg-surface-container px-md py-xs"
    >
      {total > 0 && (
        <span className="font-mono text-on-surface" data-testid="unified-intent-progress">
          {processed}/{total}
          {failed > 0 ? ` (${failed} failed)` : ""}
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
    return <span className="text-on-surface-variant">{locale === "zh" ? "探测中…" : "Probing…"}</span>;
  }
  if (status === "ok") {
    return <span className="font-mono text-success">{latencyMs != null ? `${latencyMs}ms` : "OK"}</span>;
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
    const text = (failureKind && dict[failureKind]) || (locale === "zh" ? "测速失败" : "Probe Failed");
    return (
      <span className="text-danger" data-testid="proxy-diagnostic-failed">
        {text}
      </span>
    );
  }
  return <span className="text-on-surface-variant">{locale === "zh" ? "未测速" : "Untested"}</span>;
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
      className="flex flex-col gap-sm rounded-md border border-outline bg-surface-container p-md"
    >
      <div className="flex items-center justify-between">
        <span className="font-medium text-on-surface">瞬时恢复点（写时复制零拷贝）</span>
        <button
          type="button"
          data-testid="settings-create-rp"
          onClick={onCreateSnapshot}
          className="rounded-sm bg-primary px-sm py-xs text-on-primary"
        >
          立即创建恢复点
        </button>
      </div>
      <ul className="flex flex-col gap-xs">
        {restorePoints.map((rp) => (
          <li
            key={rp.snapshot_id}
            className="flex items-center justify-between rounded-sm border border-outline bg-surface px-sm py-xs"
          >
            <span className="font-mono text-on-surface">
              {rp.created_at} · {rp.profile_count} 环境 · {rp.elapsed_ms}ms
            </span>
            <button
              type="button"
              data-testid={`settings-restore-${rp.snapshot_id}`}
              onClick={() => onRestoreSnapshot(rp.snapshot_id)}
              className="rounded-sm border border-outline px-sm py-xs text-on-surface"
            >
              秒级回退
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
