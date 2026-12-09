import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router";
import { useAuth } from "../features/auth/useAuth";
import { loginRedirectPath } from "../features/auth/redirect";
import { useI18n } from "../i18n";

export function RequireAuth({ children }: { children: ReactNode }) {
  const { t } = useI18n();
  const { isAuthenticated, isLoading } = useAuth();
  const location = useLocation();

  if (isLoading) {
    return (
      <div
        data-testid="auth-loading"
        className="flex h-dvh items-center justify-center bg-background font-ui text-body-sm text-on-surface-muted"
      >
        {t("loading")}
      </div>
    );
  }

  if (!isAuthenticated) {
    return <Navigate to={loginRedirectPath(location)} replace />;
  }

  return <>{children}</>;
}
