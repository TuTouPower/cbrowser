import type { ReactNode } from "react";
import { Navigate } from "react-router";
import { useI18n } from "../../i18n";
import { useDesktopCapabilities } from "./useDesktopCapabilities";

/**
 * Desktop runtimes have no remote display: the `/session` workbench is not a
 * valid surface. Deep links or stale history entries fall back to the
 * environment list instead of showing a dead viewer.
 */
export function DesktopSessionGuard({ children }: { children: ReactNode }) {
  const { t } = useI18n();
  const capabilities = useDesktopCapabilities();
  if (capabilities.loading) {
    return (
      <p className="font-ui text-body-md text-on-surface-muted" data-testid="desktop-session-loading">
        {t("loading")}
      </p>
    );
  }
  if (!capabilities.remote_display_supported) {
    return <Navigate to="/" replace />;
  }
  return <>{children}</>;
}
