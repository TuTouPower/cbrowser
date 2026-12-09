import type { ReactNode } from "react";
import { AlertTriangle, CircleX, X } from "lucide-react";
import { cn } from "./cn";

export function Banner({
  tone = "warning",
  children,
  onDismiss,
  testId,
}: {
  tone?: "warning" | "danger";
  children: ReactNode;
  onDismiss?: () => void;
  testId?: string;
}) {
  const Icon = tone === "danger" ? CircleX : AlertTriangle;
  return (
    <div
      data-testid={testId}
      role="alert"
      className={cn(
        "flex items-center gap-md rounded-md border px-md py-sm font-ui text-body-sm shadow-pill",
        tone === "danger"
          ? "border-danger bg-danger-soft text-on-surface"
          : "border-warning bg-warning-soft text-on-surface",
      )}
    >
      <Icon
        aria-hidden="true"
        className="size-(--component-icon-md-size) shrink-0"
      />
      <div className="flex flex-1 flex-wrap items-center justify-between gap-sm text-pretty">
        {children}
      </div>
      {onDismiss && (
        <button
          type="button"
          aria-label="Dismiss"
          onClick={onDismiss}
          className="tactile-press rounded-sm p-xs text-on-surface-muted hover:bg-surface-hover hover:text-on-surface focus-visible:outline-2 focus-visible:outline-focus"
        >
          <X
            aria-hidden="true"
            className="size-(--component-icon-sm-size) shrink-0"
          />
        </button>
      )}
    </div>
  );
}
