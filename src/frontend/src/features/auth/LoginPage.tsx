import { useState, type FormEvent } from "react";
import { Navigate, useNavigate, useSearchParams } from "react-router";
import { motion } from "motion/react";
import { Lock } from "lucide-react";
import { useAuth } from "./useAuth";
import { sanitizeNextPath } from "./redirect";
import { useI18n } from "../../i18n";
import { ApiError } from "../../shared/api/client";
import {
  Banner,
  Button,
  EASE_OUT_QUINT,
  FieldLabel,
  Input,
  Presence,
  SPRING_GENTLE,
  SmoothHeight,
} from "../../shared/ui";

export function LoginPage() {
  const { t } = useI18n();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const { isAuthenticated, isLoading, login } = useAuth();
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [errorPulse, setErrorPulse] = useState(0);
  const [submitting, setSubmitting] = useState(false);

  const target = sanitizeNextPath(searchParams.get("next")) ?? "/";

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!password) return;
    setSubmitting(true);
    setError(null);

    try {
      await login({ password });
      navigate(target, { replace: true });
    } catch (err: unknown) {
      if (
        err instanceof ApiError &&
        (err.errorCode === "database_busy" ||
          err.errorCode === "database_unavailable")
      ) {
        setError(t("loginDatabaseUnavailable"));
      } else {
        setError(err instanceof Error ? err.message : t("loginFailed"));
      }
      setErrorPulse((n) => n + 1);
    } finally {
      setSubmitting(false);
    }
  };

  if (isLoading) {
    return (
      <div
        data-testid="auth-loading"
        className="flex min-h-dvh items-center justify-center bg-background font-ui text-body-sm text-on-surface-muted"
      >
        {t("loading")}
      </div>
    );
  }

  if (isAuthenticated) {
    return <Navigate to={target} replace />;
  }

  return (
    <div
      data-testid="login-page"
      className="flex min-h-dvh items-center justify-center bg-background px-md"
    >
      <motion.div
        initial={{ opacity: 0, y: 10, scale: 0.98, filter: "blur(4px)" }}
        animate={{
          opacity: 1,
          y: 0,
          scale: 1,
          filter: "blur(0px)",
          x: errorPulse > 0 ? [0, -5, 5, -3, 3, 0] : 0,
        }}
        transition={
          errorPulse > 0
            ? { duration: 0.3, ease: EASE_OUT_QUINT }
            : SPRING_GENTLE
        }
        className="w-full max-w-panel rounded-xl bg-surface p-xl shadow-lg"
      >
        <div className="mb-lg flex flex-col items-center text-center">
          <div className="mb-md flex h-badge w-badge shrink-0 items-center justify-center rounded-full bg-accent-soft text-accent shadow-pill">
            <Lock
              aria-hidden="true"
              className="size-(--component-icon-xl-size) shrink-0"
            />
          </div>
          <h1 className="font-ui text-headline-lg text-balance text-on-surface">
            cbrowser
          </h1>
          <p className="mt-sm font-ui text-body-sm text-pretty text-on-surface-muted">
            {t("enterAccessToken")}
          </p>
        </div>

        <SmoothHeight>
          <Presence initial={false}>
            {error ? (
              <motion.div
                key="login-error"
                initial={{ opacity: 0, y: -4, filter: "blur(3px)" }}
                animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
                exit={{ opacity: 0, y: -4, filter: "blur(2px)" }}
                transition={{ duration: 0.16, ease: EASE_OUT_QUINT }}
                className="pb-md"
              >
                <Banner tone="danger">{error}</Banner>
              </motion.div>
            ) : null}
          </Presence>
        </SmoothHeight>

        <form onSubmit={handleSubmit} className="flex flex-col gap-md">
          <div className="flex flex-col gap-sm">
            <FieldLabel htmlFor="login-password">{t("accessToken")}</FieldLabel>
            <Input
              id="login-password"
              data-testid="login-password"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="••••••••••••"
              disabled={submitting}
              autoFocus
            />
          </div>

          <Button
            data-testid="login-submit"
            type="submit"
            variant="primary"
            disabled={submitting || !password}
          >
            {submitting ? t("authenticating") : t("unlock")}
          </Button>
        </form>
      </motion.div>
    </div>
  );
}
